"""Web push: notifications on the installed app (iOS 16.4+ home-screen app, or any browser).

Each phone that turns notifications on gives us a subscription (a push-service URL plus keys,
stored in push_subscriptions). To notify, the message is encrypted for that phone (RFC 8291,
aes128gcm, via http_ece) and POSTed to the URL, signed with our VAPID key (RFC 8292, an ES256
JWT). The push service (Apple, Google, Mozilla) can't read it; the app's service worker (sw.js)
shows it.

Config (.env): VAPID_PRIVATE_KEY is the base64url raw 32-byte P-256 private key (see
docs/runningstuff.md for the one-liner that makes it). VAPID_SUBJECT defaults to
https://<TLS_HOST>. Without a key, push is off and the API says so.

Retries: if the push service can't be reached, or answers "try later" (408, 425, 429, 5xx), the
message is kept in Redis (QUEUE_KEY), one entry per device, and retried for up to RETRY_FOR_S,
including after a restart. Each device has its own backoff and gets its messages in order. One sent
late says when it's from. Entries never change: they're only added and removed.
"""
import asyncio
import base64
import json
import logging
import os
import random
import time
import uuid
from datetime import datetime, timezone, tzinfo
from functools import lru_cache
from typing import Callable
from urllib.parse import urlsplit

import http_ece
import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import delete, select, update

from shared.database.core import AsyncSessionLocal
from shared.database.models import PushSubscription

logger = logging.getLogger(__name__)

TTL_S = 24 * 3600  # how long the push service keeps trying a phone that's off
TIMEOUT_S = 10

QUEUE_KEY = "gateway:push_queue"  # hash: message id -> {sub, user, msg, urgency, at}
RETRY_FOR_S = 2 * 3600
RETRY_DELAYS_S = (15, 30, 60, 120)  # then every 120 s
RETRY_AFTER_MAX_S = 900             # the longest wait a push service can ask for
LATE_S = 120                        # older than this when sent: say when it's from
MAX_QUEUED = 20                     # per device; the oldest go first

_redis = None
_tz: Callable[[], tzinfo] = lambda: timezone.utc
_worker: asyncio.Task | None = None
_wake = asyncio.Event()
_backoff: dict[str, tuple[int, float]] = {}  # subscription id -> (failures in a row, time.monotonic() of the next try)


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


@lru_cache(maxsize=1)
def _vapid() -> tuple[ec.EllipticCurvePrivateKey, str] | None:
    raw = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    if not raw:
        return None
    try:
        key = ec.derive_private_key(int.from_bytes(_b64d(raw), "big"), ec.SECP256R1())
    except Exception:
        logger.error("VAPID_PRIVATE_KEY is set but isn't a valid base64url P-256 key; push is off")
        return None
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return key, _b64e(public)


def public_key() -> str | None:
    """The applicationServerKey the browser subscribes with, or None if push isn't configured."""
    v = _vapid()
    return v[1] if v else None


def _subject() -> str:
    s = os.environ.get("VAPID_SUBJECT", "").strip()
    if s:
        return s
    host = os.environ.get("TLS_HOST", "").strip()
    return f"https://{host}" if host else "mailto:admin@localhost"


def _auth_header(endpoint: str) -> str:
    key, public = _vapid()
    parts = urlsplit(endpoint)
    # Apple refuses tokens valid for more than an hour.
    token = jwt.encode({"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 3600,
                        "sub": _subject()}, key, algorithm="ES256")
    return f"vapid t={token}, k={public}"


def _encrypt(sub: PushSubscription, payload: bytes) -> bytes:
    return http_ece.encrypt(
        payload,
        salt=os.urandom(16),
        private_key=ec.generate_private_key(ec.SECP256R1()),  # fresh per message
        dh=_b64d(sub.p256dh),
        auth_secret=_b64d(sub.auth),
        version="aes128gcm",
    )


def _retry_after(res: httpx.Response) -> int:
    """Seconds from a Retry-After header (its date form is ignored), 0 if there's none."""
    v = res.headers.get("retry-after", "").strip()
    return min(int(v), RETRY_AFTER_MAX_S) if v.isascii() and v.isdigit() else 0


async def _send_one(client: httpx.AsyncClient, sub: PushSubscription, msg: dict, urgency: str) -> tuple[str, int]:
    """(outcome, seconds the push service asked us to wait). Outcomes: 'ok'; 'gone' (the phone
    unsubscribed or the app was removed); 'retry' (unreachable or busy); 'denied' (our signature was
    refused: a wrong key, or the Pi's clock is still wrong after a power cut); 'refused'."""
    host = urlsplit(sub.endpoint).netloc
    payload = json.dumps(msg).encode()
    try:
        res = await client.post(sub.endpoint, content=_encrypt(sub, payload), headers={
            "Authorization": _auth_header(sub.endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL_S),
            "Urgency": urgency,
        })
    except httpx.HTTPError as e:
        logger.warning(f"Push to {host} failed: {e!r}")
        return "retry", 0
    except Exception:  # bad keys or endpoint: one device mustn't stop the others
        logger.exception(f"Push to {host} couldn't be sent")
        return "refused", 0
    if res.status_code in (200, 201, 202):
        return "ok", 0
    if res.status_code in (404, 410):
        return "gone", 0
    logger.warning(f"Push to {host} refused: {res.status_code} {res.text[:200]}")
    if res.status_code in (408, 425, 429) or res.status_code >= 500:
        return "retry", _retry_after(res)
    return ("denied" if res.status_code in (401, 403) else "refused"), 0


async def _record(ok: list, gone: list) -> None:
    """Save what the push service said about these subscription ids."""
    if not ok and not gone:
        return
    async with AsyncSessionLocal() as s:
        if ok:
            await s.execute(update(PushSubscription).where(PushSubscription.id.in_(ok))
                            .values(last_ok_at=datetime.now(timezone.utc)))
        if gone:
            await s.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
            logger.info(f"Removed {len(gone)} push subscription(s) the push service says are gone")
        await s.commit()


async def send(user_ids: list, title: str, body: str, url: str = "/", tag: str | None = None,
               urgency: str = "normal", retry: bool = True) -> dict:
    """Notify every subscribed device of these users. Returns {devices, sent, queued, failed};
    queued ones couldn't be sent now and will be retried (never with retry=False).
    `tag` replaces an earlier notification with the same tag instead of stacking a new one."""
    none = {"devices": 0, "sent": 0, "queued": 0, "failed": 0}
    if not _vapid() or not user_ids:
        return none
    async with AsyncSessionLocal() as s:
        subs = list((await s.scalars(select(PushSubscription).where(
            PushSubscription.user_id.in_([uuid.UUID(str(u)) for u in user_ids])))).all())
    if not subs:
        return none

    created = time.time()
    # Every message has a tag: if one arrived but we never heard back, the retry replaces it on the
    # phone instead of showing it twice.
    msg = {"title": title[:120], "body": body[:500], "url": url, "tag": tag or f"m-{uuid.uuid4().hex}"}
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        results = await asyncio.gather(*(_send_one(client, sub, msg, urgency) for sub in subs))

    ok = [sub for sub, (r, _) in zip(subs, results) if r == "ok"]
    waiting = [(sub, wait) for sub, (r, wait) in zip(subs, results) if r == "retry"] if retry else []
    queued = await _update_queue(ok, waiting, msg, urgency, created, replaces=tag)
    await _record([sub.id for sub in ok], [sub.id for sub, (r, _) in zip(subs, results) if r == "gone"])
    return {"devices": len(subs), "sent": len(ok), "queued": queued, "failed": len(subs) - len(ok) - queued}


# ------------------------------------------------------------------ retries

async def start(redis, tz: Callable[[], tzinfo]) -> None:
    """Start retrying, beginning with anything left from before a restart. `tz` gives the home's
    timezone."""
    global _redis, _tz, _worker
    _redis, _tz = redis, tz
    _worker = asyncio.create_task(_retry_loop())


async def stop() -> None:
    global _worker
    if _worker:
        _worker.cancel()
        await asyncio.gather(_worker, return_exceptions=True)
        _worker = None


async def _load_queue() -> list[tuple[str, dict]]:
    """(message id, entry), oldest first."""
    items = [(k, json.loads(v)) for k, v in (await _redis.hgetall(QUEUE_KEY)).items()]
    return sorted(items, key=lambda kv: kv[1]["at"])


def _back_off(sub_id: str, wait: int) -> None:
    fails = _backoff.get(sub_id, (0, 0.0))[0]
    delay = RETRY_DELAYS_S[min(fails, len(RETRY_DELAYS_S) - 1)] * random.uniform(0.9, 1.1)
    _backoff[sub_id] = (fails + 1, time.monotonic() + max(delay, wait))


async def _update_queue(ok: list, waiting: list, msg: dict, urgency: str, created: float, replaces: str | None) -> int:
    """After a send: drop queued messages this one replaces, keep it for the devices in `waiting`,
    and retry the rest now for devices that just worked. Returns how many were kept. Never raises:
    the notification may already be out."""
    if _redis is None or not (ok or waiting):
        return 0
    try:
        queue = await _load_queue()
        if not queue and not waiting:
            return 0
        reached = {str(sub.id) for sub in ok} | {str(sub.id) for sub, _ in waiting}
        drop = [k for k, e in queue if replaces and e["sub"] in reached and e["msg"]["tag"] == replaces]
        add = {}
        for sub, wait in waiting:
            sid = str(sub.id)
            add[uuid.uuid4().hex] = json.dumps(
                {"sub": sid, "user": str(sub.user_id), "msg": msg, "urgency": urgency, "at": created})
            left = [k for k, e in queue if e["sub"] == sid and k not in drop]
            extra = left[:max(0, len(left) + 1 - MAX_QUEUED)]
            if extra:
                logger.warning(f"Too many notifications waiting for one device; dropped the oldest {len(extra)}")
                drop += extra
            if sid not in _backoff or wait:
                _back_off(sid, wait)
        async with _redis.pipeline(transaction=True) as pipe:
            if drop:
                pipe.hdel(QUEUE_KEY, *drop)
            if add:
                pipe.hset(QUEUE_KEY, mapping=add)
            await pipe.execute()
    except Exception:
        logger.exception("Couldn't update the notification retry queue")
        return 0
    if add:
        logger.info(f"Notification kept for {len(add)} device(s), retrying for up to {RETRY_FOR_S // 60} min")
        try:
            await _redis.bgsave()  # a power cut before Redis's next scheduled save would lose it
        except Exception as e:
            logger.info(f"Redis didn't start a save for the notification queue: {e}")  # e.g. one is running
    for sub in ok:
        _backoff.pop(str(sub.id), None)
    _wake.set()
    return len(add)


async def _retry_loop() -> None:
    while True:
        _wake.clear()
        try:
            wait = await _retry_due()
        except Exception:
            logger.exception("Retrying notifications failed")
            wait = 60
        try:
            await asyncio.wait_for(_wake.wait(), wait)
        except asyncio.TimeoutError:
            pass


async def _retry_due() -> float | None:
    """Retry what's due. Returns the seconds until the next try, or None if nothing is waiting."""
    queue = await _load_queue()
    if not queue:
        _backoff.clear()
        return None
    ids = {uuid.UUID(e["sub"]) for _, e in queue}
    async with AsyncSessionLocal() as s:
        subs = {str(x.id): x for x in await s.scalars(select(PushSubscription).where(PushSubscription.id.in_(ids)))}

    by_sub: dict[str, list[tuple[str, dict]]] = {}
    for key, e in queue:
        sub = subs.get(e["sub"])
        if sub is None or str(sub.user_id) != e["user"]:  # turned off, or someone else uses the phone now
            await _redis.hdel(QUEUE_KEY, key)
        elif time.time() - e["at"] > RETRY_FOR_S:
            logger.warning(f"Gave up on a notification after {RETRY_FOR_S // 60} min of retries")
            await _redis.hdel(QUEUE_KEY, key)
        else:
            by_sub.setdefault(e["sub"], []).append((key, e))

    now = time.monotonic()
    due = [sid for sid in by_sub if _backoff.get(sid, (0, 0.0))[1] <= now]
    if due:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            await asyncio.gather(*(_retry_device(client, subs[sid], by_sub[sid]) for sid in due))
    if not await _redis.hlen(QUEUE_KEY):
        _backoff.clear()
        return None
    nexts = [_backoff[sid][1] for sid in by_sub if sid in _backoff]
    return max(1.0, min(nexts) - time.monotonic()) if nexts else 1.0


async def _retry_device(client: httpx.AsyncClient, sub: PushSubscription, items: list[tuple[str, dict]]) -> None:
    """Send one device its messages in order, stopping at the first that still can't be sent."""
    sid = str(sub.id)
    for key, e in items:
        if not await _redis.hexists(QUEUE_KEY, key):  # replaced or dropped meanwhile
            continue
        msg = e["msg"]
        age = time.time() - e["at"]
        if age >= LATE_S:
            when = datetime.fromtimestamp(e["at"], _tz()).strftime("%I:%M %p").lstrip("0")
            note = f"(Delayed: this is from {when}.)"
            msg = {**msg, "body": f"{msg['body'][:500 - len(note) - 1]} {note}".strip()}
        outcome, wait = await _send_one(client, sub, msg, e["urgency"])
        if outcome in ("retry", "denied"):
            _back_off(sid, wait)
            return
        await _redis.hdel(QUEUE_KEY, key)
        if outcome == "gone":
            await _record([], [sub.id])  # the next pass drops the rest
            return
        _backoff.pop(sid, None)
        if outcome == "ok":
            logger.info(f"Delayed notification sent, {age:.0f} s late")
            await _record([sub.id], [])


async def users_with_devices() -> list[uuid.UUID]:
    async with AsyncSessionLocal() as s:
        return list((await s.scalars(select(PushSubscription.user_id).distinct())).all())
