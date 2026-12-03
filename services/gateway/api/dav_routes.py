"""CalDAV for phones: /dav/* is passed through to Radicale (docs/calendar.md, calendars/radicale.py).

- Login is HTTP Basic with a calendar password (an API token with scope "caldav", made in
  Settings → Connections → Calendar). The password alone identifies the person; the user name is only
  a label, so renaming an account doesn't break a phone. Nothing else logs in here: not the
  browser's cookie, not a full API token.
- The person must have calendar turned on (calendar_profiles.enabled).
- Radicale is told who it is (X-Remote-User = user id). Any X-Remote-User the client sends is
  dropped, and a path outside the person's own folder is refused here as well as by Radicale.
- Bodies are calendar data: never log them. Paths hold only user ids and event ids.
"""
import asyncio
import base64
import binascii
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from calendars import radicale
from core.api_tokens import SCOPE_CALDAV, TOKEN_PREFIX, resolve_scoped
from shared.database.core import AsyncSessionLocal
from shared.database.models import CalendarProfile, User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["CalDAV"])

DAV_METHODS = ["OPTIONS", "PROPFIND", "PROPPATCH", "REPORT", "MKCOL", "MKCALENDAR",
               "GET", "HEAD", "PUT", "DELETE", "MOVE", "COPY"]
MAX_BODY = 10_000_000  # Radicale's own limit for one event (max_resource_size)
FAILED_LOGIN_DELAY_S = 1.0

# Passed to Radicale. Not Authorization (the gateway logs in for the person), not X-Remote-User.
FORWARD_REQUEST = ("content-type", "depth", "destination", "overwrite", "if-match", "if-none-match",
                   "if", "prefer", "brief", "accept", "accept-language", "user-agent")
# Passed back. Not Content-Encoding or -Length: httpx has already decompressed the body.
FORWARD_RESPONSE = ("content-type", "etag", "dav", "allow", "last-modified", "cache-control",
                    "location", "preference-applied", "ms-author-via")

CHALLENGE = {"WWW-Authenticate": 'Basic realm="Calendar", charset="UTF-8"'}


def _challenge() -> Response:
    return Response(status_code=401, headers=CHALLENGE, content="Calendar password needed.")


def _password(header: str | None) -> str | None:
    scheme, _, value = (header or "").partition(" ")
    if scheme.lower() != "basic" or not value:
        return None
    try:
        decoded = base64.b64decode(value.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    _, sep, password = decoded.partition(":")
    return password if sep else None


async def _caller(request: Request) -> User | Response:
    """The person this phone signs in as, or the response to send instead."""
    password = _password(request.headers.get("authorization"))
    if password is None:
        return _challenge()  # the first request of a sync usually has no credentials yet
    found = await resolve_scoped(password) if password.startswith(TOKEN_PREFIX) else None
    if found is None or found[1] != SCOPE_CALDAV:
        await asyncio.sleep(FAILED_LOGIN_DELAY_S)
        return _challenge()
    user_id = found[0]
    async with AsyncSessionLocal() as db:
        user = await db.scalar(select(User).where(User.id == user_id, User.is_active == True))  # noqa: E712
        on = await db.scalar(select(CalendarProfile.enabled).where(CalendarProfile.user_id == user_id))
    if user is None:
        await asyncio.sleep(FAILED_LOGIN_DELAY_S)
        return _challenge()
    if not on:
        return Response(status_code=403, content="Calendar is turned off for this account (Settings → Connections).")
    return user


def _own_path(path: str, user_id: str) -> bool:
    """Discovery at the top (/dav/) or anything inside the person's own folder."""
    parts = [p for p in path.split("/") if p]
    if any(p in (".", "..") for p in parts):
        return False
    return not parts or parts[0] == user_id


@router.api_route("/.well-known/caldav", methods=DAV_METHODS, include_in_schema=False)
async def well_known():
    return RedirectResponse("/dav/", status_code=301)


@router.api_route("/dav", methods=DAV_METHODS, include_in_schema=False)
@router.api_route("/dav/{path:path}", methods=DAV_METHODS, include_in_schema=False)
async def dav(request: Request, path: str = ""):
    user = await _caller(request)
    if isinstance(user, Response):
        return user
    user_id = str(user.id)

    if not _own_path(path, user_id):
        return Response(status_code=403)
    destination = request.headers.get("destination")
    if destination is not None:
        # MOVE/COPY: the target must be in the person's folder too.
        dest_path = destination.split("://", 1)[-1].partition("/")[2]
        if not dest_path.startswith("dav/") or not _own_path(dest_path[4:], user_id):
            return Response(status_code=403)

    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY:
        return Response(status_code=413)
    body = await request.body()
    if len(body) > MAX_BODY:
        return Response(status_code=413)

    # Forward the path as the phone sent it (still percent-encoded), minus /dav.
    raw = request.scope.get("raw_path", b"").decode("latin-1") or request.url.path
    target = raw[len(radicale.DAV_PREFIX):] or "/"
    if request.url.query:
        target += "?" + request.url.query

    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_REQUEST}
    try:
        r = await radicale.send(user_id, request.method, target, headers=headers,
                                content=body or None, host=request.headers.get("host"))
    except radicale.Unavailable as e:
        logger.warning("Calendar server unreachable (%s)", e)
        return Response(status_code=503, headers={"Retry-After": "30"}, content="Calendar server unavailable.")

    out = {k: v for k, v in r.headers.items() if k.lower() in FORWARD_RESPONSE}
    return Response(status_code=r.status_code, content=r.content, headers=out)
