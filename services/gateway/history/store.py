"""Database access for the history recorder. Every write can safely be repeated."""
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert

from history.calc import Row, floor_bucket, floor_hour, subtract
from shared.database.core import AsyncSessionLocal
from shared.database.models import (HistoryDailyValue, HistoryEvent, HistoryGap, HistoryHourly, HistoryReading,
                                    HistorySeries, HistoryStatus, HistorySubject, LogicalZone, User)

# Saves and deletions take this lock, so a save whose connection dropped partway can't finish after
# a deletion and bring rows back.
WRITE_LOCK_KEY = 7_142_813_002
# A gap found late redoes summaries at most this far back (5-minute rows and events are kept longer).
REWIND = timedelta(days=7)
# Readings further than this behind the summaries come from a wrong clock and aren't saved.
MAX_LATE = timedelta(days=2)

HUB = "hub"
ZIGBEE = "zigbee"


@dataclass(frozen=True)
class GapOp:
    """kind: open (start) | close (end) | add (start, end)."""
    kind: str
    scope: str
    start: datetime | None = None
    end: datetime | None = None
    reason: str = ""


@dataclass
class Loaded:
    """What the recorder needs to carry on after a restart."""
    last: dict[tuple[str, str], object]
    open_gaps: set[str]
    users: set[str]


@asynccontextmanager
async def write(durable: bool = False):
    """One locked transaction. Not durable: the commit doesn't wait for the SD card, so a crash can
    lose the latest rows (but never corrupt anything). Use durable for deletions people ask for."""
    async with AsyncSessionLocal() as db:
        async with db.begin():
            await db.execute(text("SET LOCAL statement_timeout = '60s'"))
            if not durable:
                await db.execute(text("SET LOCAL synchronous_commit = off"))
            await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": WRITE_LOCK_KEY})
            yield db


# ------------------------------------------------------------------ startup and shutdown

async def begin(now: datetime, tz: ZoneInfo) -> None:
    """Start recording: save the time since the last run as a gap. Nothing to save the first time."""
    async with write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        today = now.astimezone(tz).date()
        if status is None:
            db.add(HistoryStatus(id=1, last_alive=now, hourly_done_to=floor_hour(now), daily_done_to=today,
                                 daily_floor=today, timezone=tz.key))
            return
        _fix_future(status, now, tz)
        since = status.stopped_at or status.last_alive
        reason = "stopped" if status.stopped_at else "crashed"
        status.last_alive, status.stopped_at = now, None
        await db.flush()
        if since < now:
            await _apply(db, GapOp("add", HUB, since, now, reason))


async def last_alive() -> datetime | None:
    async with AsyncSessionLocal() as db:
        status = await db.get(HistoryStatus, 1)
        return (status.stopped_at or status.last_alive) if status else None


async def load() -> Loaded:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(HistoryEvent.subject, HistoryEvent.field, HistoryEvent.value)
            .distinct(HistoryEvent.subject, HistoryEvent.field)
            .order_by(HistoryEvent.subject, HistoryEvent.field, HistoryEvent.at.desc(), HistoryEvent.id.desc())
        )).all()
        gaps = (await db.execute(select(HistoryGap.scope).where(HistoryGap.ended_at.is_(None)))).scalars().all()
        users = (await db.execute(select(User.id))).scalars().all()
    return Loaded({(s, f): v for s, f, v in rows}, set(gaps), {str(u) for u in users})


async def load_bucket(bucket: datetime) -> dict[tuple[str, str], Row]:
    """Rows already saved for a bucket (a restart partway through it)."""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(HistorySeries.ieee, HistorySeries.property, HistoryReading)
            .join(HistoryReading, HistoryReading.series_id == HistorySeries.id)
            .where(HistoryReading.bucket_start == bucket)
        )).all()
    return {(i, p): Row(r.bucket_start, r.avg, r.min, r.max, r.last, r.covered_s) for i, p, r in rows}


async def load_settings() -> dict[tuple[str, str], float]:
    """The last saved value of each brightness/warmth series."""
    out = {}
    async with AsyncSessionLocal() as db:
        for s in (await db.execute(select(HistorySeries).where(HistorySeries.kind == "setting"))).scalars().all():
            last = await db.scalar(select(HistoryReading.last).where(HistoryReading.series_id == s.id)
                                   .order_by(HistoryReading.bucket_start.desc()).limit(1))
            if last is not None:
                out[(s.ieee, s.property)] = last
    return out


async def stopped(at: datetime) -> None:
    async with write() as db:
        await db.execute(update(HistoryStatus).where(HistoryStatus.id == 1).values(last_alive=at, stopped_at=at))


# ------------------------------------------------------------------ events and gaps

async def save_events(events: list[dict], ops: list[GapOp]) -> None:
    async with write() as db:
        if events:
            # Lock the accounts these mention, so one can't be deleted between this check and the
            # insert. Someone deleted loses their events; a deleted actor is just left out.
            ids = {e[k] for e in events for k in ("person_id", "actor_id") if e[k] is not None}
            known = set()
            if ids:
                known = set((await db.execute(
                    select(User.id).where(User.id.in_(ids)).order_by(User.id).with_for_update(read=True, key_share=True)
                )).scalars().all())
            rows = [{**e, "actor_id": e["actor_id"] if e["actor_id"] in known else None}
                    for e in events if e["person_id"] is None or e["person_id"] in known]
            if rows:
                await db.execute(insert(HistoryEvent).values(rows).on_conflict_do_nothing(index_elements=["event_uuid"]))
        for op in ops:
            await _apply(db, op)


async def _apply(db, op: GapOp) -> None:
    if op.kind == "close":
        gap = await db.scalar(select(HistoryGap).where(HistoryGap.scope == op.scope, HistoryGap.ended_at.is_(None)))
        if gap is not None:
            if op.end > gap.started_at:
                gap.ended_at = op.end
            else:
                await db.delete(gap)
            await db.flush()
        return

    if op.kind == "open":
        if await db.scalar(select(HistoryGap.id).where(HistoryGap.scope == op.scope, HistoryGap.ended_at.is_(None))):
            return
        ended = await db.scalar(select(func.max(HistoryGap.ended_at)).where(HistoryGap.scope == op.scope))
        parts = [(max(op.start, ended) if ended else op.start, None)]
    else:
        near = (await db.execute(select(HistoryGap.started_at, HistoryGap.ended_at).where(
            HistoryGap.scope == op.scope, HistoryGap.started_at < op.end,
            or_(HistoryGap.ended_at.is_(None), HistoryGap.ended_at > op.start)))).all()
        parts = subtract(op.start, op.end, [(s, e) for s, e in near])
    for start, end in parts:
        db.add(HistoryGap(scope=op.scope, started_at=start, ended_at=end, reason=op.reason))
        await db.flush()
        await _rewind(db, start)


async def _rewind(db, at: datetime) -> None:
    """Something changed at `at`: redo the summaries from there."""
    status = await db.get(HistoryStatus, 1, with_for_update=True)
    if status is None:
        return
    hour = floor_hour(max(at, status.hourly_done_to - REWIND))
    if hour < status.hourly_done_to:
        status.hourly_done_to = hour
    day = max(at.astimezone(ZoneInfo(status.timezone)).date(), status.daily_done_to - REWIND, status.daily_floor)
    if day < status.daily_done_to:
        status.daily_done_to = day
    await db.flush()


def _fix_future(status: HistoryStatus, now: datetime, tz: ZoneInfo) -> None:
    """The clock was ahead before: don't wait for it to catch up with the summaries."""
    if status.hourly_done_to > now + timedelta(hours=1):
        status.hourly_done_to = floor_hour(now)
    today = now.astimezone(tz).date()
    if status.daily_done_to > today:
        status.daily_done_to = today
    if status.daily_floor > status.daily_done_to:
        status.daily_floor = status.daily_done_to


async def clock_changed(now: datetime, tz: ZoneInfo) -> None:
    async with write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        if status is not None:
            _fix_future(status, now, tz)


async def set_timezone(tz: ZoneInfo) -> None:
    """After a change of home timezone, days already summarised keep the old one."""
    async with write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        if status is not None and status.timezone != tz.key:
            status.timezone, status.daily_floor = tz.key, status.daily_done_to


# ------------------------------------------------------------------ readings

_series_ids: dict[tuple[str, str], int] = {}


async def _series(db, keys: dict[tuple[str, str], tuple[str, str | None]]) -> dict[tuple[str, str], int]:
    """Series ids for {(ieee, property): (kind, unit)}. New ids are cached only by the caller, once
    the transaction is saved."""
    out = {k: _series_ids[k] for k in keys if k in _series_ids}
    missing = [k for k in keys if k not in out]
    if missing:
        ieees = {i for i, _ in missing}
        for s in (await db.execute(select(HistorySeries).where(HistorySeries.ieee.in_(ieees)))).scalars().all():
            if (s.ieee, s.property) in keys:
                out[(s.ieee, s.property)] = s.id
        for k in missing:
            if k not in out:
                s = HistorySeries(ieee=k[0], property=k[1], kind=keys[k][0], unit=keys[k][1])
                db.add(s)
                await db.flush()
                out[k] = s.id
    return out


async def save_readings(now: datetime, kinds: dict[tuple[str, str], tuple[str, str | None]],
                        rows: dict[tuple[str, str, datetime], Row],
                        hourly: dict[tuple[str, str, datetime], float],
                        daily: dict[tuple[str, str, date], float]) -> None:
    """Everything due at a 5-minute boundary, in one transaction, plus the time (so a crash's gap can
    start from here). `kinds` covers every series mentioned."""
    async with write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        done_to = status.hourly_done_to if status else now
        rows = {k: r for k, r in rows.items() if k[2] >= done_to - MAX_LATE}
        used = {(k[0], k[1]) for k in (*rows, *hourly, *daily)}
        ids = await _series(db, {k: kinds[k] for k in used})

        if rows:
            stmt = insert(HistoryReading).values([
                {"series_id": ids[(i, p)], "bucket_start": b, "avg": r.avg, "min": r.min, "max": r.max,
                 "last": r.last, "covered_s": r.covered_s} for (i, p, b), r in rows.items()])
            new = stmt.excluded
            await db.execute(stmt.on_conflict_do_update(
                index_elements=["series_id", "bucket_start"],
                set_={"avg": new.avg, "min": new.min, "max": new.max, "last": new.last, "covered_s": new.covered_s},
                # A restart carries on with the saved bucket, so its version always covers as much.
                where=new.covered_s >= HistoryReading.covered_s))
            first = min(b for _, _, b in rows)
            if first < done_to:
                await _rewind(db, first)
        if hourly:
            stmt = insert(HistoryHourly).values([
                {"series_id": ids[(i, p)], "hour": h, "last": v} for (i, p, h), v in hourly.items()])
            await db.execute(stmt.on_conflict_do_update(
                index_elements=["series_id", "hour"], set_={"last": stmt.excluded.last}))
        if daily:
            stmt = insert(HistoryDailyValue).values([
                {"series_id": ids[(i, p)], "day": d, "last": v} for (i, p, d), v in daily.items()])
            await db.execute(stmt.on_conflict_do_update(
                index_elements=["series_id", "day"], set_={"last": stmt.excluded.last}))
        if status is not None:
            status.last_alive = now
    _series_ids.update(ids)


# ------------------------------------------------------------------ names

async def room_names() -> dict[str, str]:
    async with AsyncSessionLocal() as db:
        return {str(i): n for i, n in (await db.execute(select(LogicalZone.id, LogicalZone.name))).all()}


async def save_subjects(now: datetime, current: dict[str, tuple[str, bool]], complete: set[str]) -> set[str]:
    """Update names. `current` is {subject: (name, on_time)}. `complete` says which kinds ("device",
    "room") it lists in full: a saved subject of such a kind that's missing has been removed.
    Returns the devices newly removed."""
    async with AsyncSessionLocal() as db:
        saved = {s.subject: (s.name, s.on_time, s.removed_at) for s in
                 (await db.execute(select(HistorySubject))).scalars().all()}
    changed = {s: v for s, v in current.items() if saved.get(s) != (v[0], v[1], None)}
    gone = {s for s, (_, _, removed) in saved.items() if removed is None and s not in current
            and ("room" if s.startswith("room:") else "device") in complete}
    if not changed and not gone:
        return set()
    async with write() as db:
        if changed:
            stmt = insert(HistorySubject).values(
                [{"subject": s, "name": n[:255], "on_time": o, "removed_at": None} for s, (n, o) in changed.items()])
            await db.execute(stmt.on_conflict_do_update(index_elements=["subject"], set_={
                "name": stmt.excluded.name, "on_time": stmt.excluded.on_time, "removed_at": None}))
        if gone:
            await db.execute(update(HistorySubject).where(HistorySubject.subject.in_(gone)).values(removed_at=now))
            for s in sorted(gone):
                if not s.startswith("room:"):
                    await _apply(db, GapOp("open", s, now, reason="removed"))
    return {s for s in gone if not s.startswith("room:")}


# ------------------------------------------------------------------ deletion

async def delete_person(user_id: uuid.UUID) -> int:
    async with write(durable=True) as db:
        return (await db.execute(delete(HistoryEvent).where(HistoryEvent.person_id == user_id))).rowcount
