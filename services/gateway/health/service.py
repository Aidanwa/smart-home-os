"""The gateway's health background work.

- Weigh-ins: the scale service (services/scale) publishes each one to SCALE_TOPIC as
  {"id", "measured_at", "weight_kg", "impedance", "model"}. It's saved (a resend with the same id
  is ignored), matched to a person (health/scale.py), and acknowledged on ACK_TOPIC with {"id"}
  once it's in the database. The scale service keeps resending until it sees the ack, so a
  weigh-in isn't lost while the gateway is down.
- Every 30 minutes, where the scheduler holds its lock: save finished days' time outside, delete
  unclaimed weigh-ins after 7 days and soft-deleted samples after 30, and remove photo files no
  row refers to.

Never log weights or anything else about a person's health.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from core import push
from core.mqtt_bus import AsyncMqttBus
from shared.database.core import AsyncSessionLocal
from shared.database.models import HealthPhoto, HealthSample, HealthScaleReading
from health import outside, photos, scale
from health.store import utcnow

logger = logging.getLogger(__name__)

SCALE_TOPIC = "health/scale/raw"
ACK_TOPIC = "health/scale/ack"
JOB_EVERY_S = 30 * 60
SAMPLE_PURGE_DAYS = 30


def parse_weighin(raw: bytes) -> dict | None:
    """The scale service's message, checked. None if it isn't usable."""
    try:
        data = json.loads(raw)
        rid = uuid.UUID(str(data["id"]))
        weight = float(data["weight_kg"])
    except (ValueError, KeyError, TypeError):
        return None
    if not 2 <= weight <= 400:
        return None
    now = utcnow()
    try:
        at = datetime.fromisoformat(str(data.get("measured_at", "")).replace("Z", "+00:00"))
        if at.tzinfo is None or at > now + timedelta(minutes=5) or at < now - timedelta(days=60):
            at = now
    except ValueError:
        at = now
    imp = data.get("impedance")
    impedance = int(imp) if isinstance(imp, (int, float)) and 0 < imp < 5000 else None
    model = str(data["model"])[:32] if data.get("model") else None
    return {"id": rid, "measured_at": at, "weight_kg": weight, "impedance": impedance, "model": model}


class HealthService:
    def __init__(self, bus: AsyncMqttBus, scheduler):
        self.bus = bus
        self.scheduler = scheduler
        self._tasks: set[asyncio.Task] = set()
        self._loop_task: asyncio.Task | None = None
        self._ingest_lock = asyncio.Lock()

    async def start(self) -> None:
        self.bus.add_topic_handler(SCALE_TOPIC, self._on_scale)
        self._loop_task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self.bus.remove_topic_handler(SCALE_TOPIC)
        if self._loop_task:
            self._loop_task.cancel()
        for t in list(self._tasks) + ([self._loop_task] if self._loop_task else []):
            try:
                await asyncio.wait_for(t, timeout=5)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

    # ------------------------------------------------------------ weigh-ins

    def _on_scale(self, payload: bytes) -> None:
        task = asyncio.create_task(self._ingest(payload))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _ingest(self, payload: bytes) -> None:
        data = parse_weighin(payload)
        if data is None:
            logger.warning("Ignored a scale message that wasn't a usable weigh-in")
            return
        tz = self.scheduler.tz
        notify: tuple[str, list, datetime] | None = None
        try:
            async with self._ingest_lock, AsyncSessionLocal() as db:
                new_id = await db.scalar(pg_insert(HealthScaleReading).values(**data)
                                         .on_conflict_do_nothing(index_elements=["id"]).returning(HealthScaleReading.id))
                if new_id is not None:
                    reading = await db.get(HealthScaleReading, new_id)
                    matches = await scale.candidates(db, reading, self.bus.redis, utcnow())
                    if len(matches) == 1:
                        await scale.assign(db, reading, matches[0], "auto", tz)
                        notify = ("mine", matches, reading.measured_at)
                    else:
                        notify = ("unclaimed", await scale.scale_users_to_tell(db, self.bus.redis), reading.measured_at)
                    logger.info(f"Weigh-in saved: {'matched one person' if len(matches) == 1 else 'unclaimed'}")
                else:
                    logger.info("Weigh-in resent by the scale service; already saved")
                await db.commit()
        except Exception as e:
            logger.error(f"Couldn't save a weigh-in; the scale service will resend it ({type(e).__name__})")
            return
        await self.bus.publish(ACK_TOPIC, {"id": str(data["id"])}, qos=1)
        if notify:
            await self._notify(*notify)

    async def _notify(self, kind: str, user_ids: list, at: datetime) -> None:
        if not user_ids:
            return
        when = scale.when_text(at, self.scheduler.tz)
        try:
            if kind == "mine":
                await push.send(user_ids, "Weigh-in saved",
                                f"Your weigh-in at {when} was saved. If it wasn't you, mark it \"Not me\".",
                                url="/#health", tag="health-weighin")
            else:
                await push.send(user_ids, "Unclaimed weigh-in",
                                f"Someone weighed in at {when} and it didn't match anyone's usual weight. "
                                "If it was you, claim it.", url="/#health", tag="health-weighin-unclaimed")
        except Exception as e:
            logger.warning(f"Weigh-in notification failed ({type(e).__name__})")

    # ------------------------------------------------------------ periodic jobs

    async def _loop(self) -> None:
        await asyncio.sleep(60)  # let startup settle
        while True:
            if self.scheduler.active:
                try:
                    await self.run_jobs()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.error(f"Health housekeeping failed; will retry ({type(e).__name__})")
            await asyncio.sleep(JOB_EVERY_S)

    async def run_jobs(self) -> None:
        now = utcnow()
        async with AsyncSessionLocal() as db:
            saved = await outside.derive(db, self.scheduler.tz)
            gone = await db.execute(delete(HealthScaleReading).where(
                HealthScaleReading.user_id.is_(None),
                HealthScaleReading.received_at < now - timedelta(days=scale.UNCLAIMED_DAYS)))
            purged = await db.execute(delete(HealthSample).where(
                HealthSample.deleted_at < now - timedelta(days=SAMPLE_PURGE_DAYS)))
            await db.commit()
            known = set((await db.scalars(select(HealthPhoto.file_name))).all())
        swept = await asyncio.to_thread(photos.sweep, known)
        if gone.rowcount or purged.rowcount or swept:
            logger.info(f"Health housekeeping: {gone.rowcount} unclaimed weigh-in(s) and {purged.rowcount} deleted "
                        f"reading(s) removed, {swept} orphaned photo file(s); {saved} day(s) of time outside saved")
