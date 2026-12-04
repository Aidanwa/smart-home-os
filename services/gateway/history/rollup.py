"""Hourly summaries, daily on-time totals and cleanup. Each step can safely run again.

The recorder calls these with its save lock held, and only when nothing is waiting to be saved.
"""
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from history import store
from history.calc import (ENERGY_LOOKBACK, FRESH, HOUR, BUCKET, Row, day_bounds, energy_used, on_time, summarise_hour)
from shared.database.core import AsyncSessionLocal
from shared.database.models import (HistoryDeviceDaily, HistoryEvent, HistoryGap, HistoryHourly, HistoryReading,
                                    HistorySeries, HistoryStatus, HistorySubject)

logger = logging.getLogger(__name__)

# How long things are kept. Full detail goes early; hourly and daily summaries, gaps and names stay.
# Both must be well over store.REWIND.
READINGS_KEPT = timedelta(days=30)
# Plugs report every few seconds and have six series each, most of all the 5-minute rows. Their hourly
# summaries (average, min and max power, energy used) are kept, so their detail goes sooner. Must stay
# over store.REWIND + ENERGY_LOOKBACK, because redoing an hour reads these rows.
PLUG_READINGS_KEPT = timedelta(days=10)
PLUG_PROPERTY = "power"                   # a device with a power reading counts as a plug
assert PLUG_READINGS_KEPT > store.REWIND + ENERGY_LOOKBACK, "plug detail must outlive a rewind"
BUSY_EVENTS_KEPT = timedelta(days=90)     # motion, presence and room occupancy: by far the most events
EVENTS_KEPT = timedelta(days=365)
BUSY_FIELDS = ("occupancy", "presence", "pir_detection", "occupied")

DAY_SETTLE = timedelta(minutes=10)        # wait this long after midnight before totalling a day
DELETE_BATCH = 5000
DELETE_PAUSE_S = 2


async def _gaps(db, scopes: list[str], start: datetime, end: datetime) -> dict[str, list]:
    out: dict[str, list] = {s: [] for s in scopes}
    rows = await db.execute(select(HistoryGap.scope, HistoryGap.started_at, HistoryGap.ended_at).where(
        HistoryGap.scope.in_(scopes), HistoryGap.started_at < end,
        or_(HistoryGap.ended_at.is_(None), HistoryGap.ended_at > start)))
    for scope, s, e in rows.all():
        out[scope].append((s, e))
    return out


# ------------------------------------------------------------------ hourly

async def next_hour(saved_to: datetime) -> bool:
    """Summarise one finished hour whose buckets are all saved. False when there's nothing to do."""
    async with store.write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        if status is None or status.hourly_done_to + HOUR > saved_to:
            return False
        hour = status.hourly_done_to
        series = (await db.execute(
            select(HistorySeries).where(HistorySeries.kind.in_(("gauge", "counter"))))).scalars().all()
        counters = [s.id for s in series if s.kind == "counter"]
        gauges = [s.id for s in series if s.kind == "gauge"]
        # Back to the start of the bucket that could still be fresh when the hour begins.
        counter_from, gauge_from = hour - ENERGY_LOOKBACK, hour - FRESH - BUCKET

        rows: dict[int, list[Row]] = {}
        for ids, since in ((gauges, gauge_from), (counters, counter_from)):
            if not ids:
                continue
            found = await db.execute(
                select(HistoryReading.series_id, HistoryReading.bucket_start, HistoryReading.avg, HistoryReading.min,
                       HistoryReading.max, HistoryReading.last, HistoryReading.covered_s)
                .where(HistoryReading.series_id.in_(ids), HistoryReading.bucket_start >= since,
                       HistoryReading.bucket_start < hour + HOUR))
            for sid, *rest in found.all():
                rows.setdefault(sid, []).append(Row(*rest))

        bases: dict[int, tuple[datetime, float]] = {}
        for sid in counters:
            base = (await db.execute(
                select(HistoryHourly.hour, HistoryHourly.last)
                .where(HistoryHourly.series_id == sid, HistoryHourly.hour < counter_from)
                .order_by(HistoryHourly.hour.desc()).limit(1))).first()
            if base:
                bases[sid] = (base[0], base[1])

        oldest = min([counter_from, *(b[0] for b in bases.values())])
        gaps = await _gaps(db, [store.HUB, store.ZIGBEE, *{s.ieee for s in series}], oldest, hour + HOUR)
        shared = gaps[store.HUB] + gaps[store.ZIGBEE]

        out = []
        for s in series:
            mine = rows.get(s.id, [])
            cuts = shared + gaps[s.ieee]
            summary = summarise_hour(mine, hour, cuts)
            if summary is None:
                continue
            if s.kind == "counter":
                summary.avg = None  # means nothing for a running total
                summary.delta, summary.flags = energy_used(mine, bases.get(s.id), hour, cuts)
            out.append({"series_id": s.id, "hour": hour, "avg": summary.avg, "min": summary.min, "max": summary.max,
                        "last": summary.last, "covered_s": summary.covered_s, "delta": summary.delta,
                        "flags": summary.flags})

        # Replace rather than update, so redoing an hour also drops rows that no longer apply.
        # (linkquality's hourly rows belong to the recorder and aren't touched.)
        await db.execute(delete(HistoryHourly).where(HistoryHourly.hour == hour,
                                                     HistoryHourly.series_id.in_(gauges + counters)))
        if out:
            await db.execute(insert(HistoryHourly).values(out))
        status.hourly_done_to = hour + HOUR
    return True


# ------------------------------------------------------------------ daily

async def next_day(now: datetime, tz: ZoneInfo) -> bool:
    """Total one finished local day. False when there's nothing to do."""
    async with store.write() as db:
        status = await db.get(HistoryStatus, 1, with_for_update=True)
        if status is None:
            return False
        day: date = status.daily_done_to
        start, end = day_bounds(day, tz)
        if now < end + DAY_SETTLE:
            return False
        devices = (await db.execute(select(HistorySubject.subject).where(
            HistorySubject.on_time == True,  # noqa: E712
            or_(HistorySubject.removed_at.is_(None), HistorySubject.removed_at > start)))).scalars().all()
        gaps = await _gaps(db, [store.HUB, store.ZIGBEE, *devices], start, end)
        out = []
        for ieee in devices:
            mine = (HistoryEvent.subject == ieee, HistoryEvent.field == "state")
            before = (await db.execute(
                select(HistoryEvent.value).where(*mine, HistoryEvent.at < start)
                .order_by(HistoryEvent.at.desc(), HistoryEvent.id.desc()).limit(1))).first()
            events = (await db.execute(
                select(HistoryEvent.at, HistoryEvent.value, HistoryEvent.origin)
                .where(*mine, HistoryEvent.at >= start, HistoryEvent.at < end)
                .order_by(HistoryEvent.at, HistoryEvent.id))).all()
            total = on_time(start, end, None if before is None else before[0] == "ON",
                            [(at, value == "ON") for at, value, _ in events],
                            gaps[store.HUB] + gaps[store.ZIGBEE] + gaps[ieee])
            if total is not None:
                out.append({"ieee": ieee, "day": day, "on_s": total[0], "unknown_s": total[1],
                            "changes": sum(1 for e in events if e.origin == "live")})
        if out:
            stmt = insert(HistoryDeviceDaily).values(out)
            await db.execute(stmt.on_conflict_do_update(index_elements=["ieee", "day"], set_={
                "on_s": stmt.excluded.on_s, "unknown_s": stmt.excluded.unknown_s, "changes": stmt.excluded.changes}))
        status.daily_done_to = day + timedelta(days=1)
    return True


# ------------------------------------------------------------------ cleanup

_DELETE_READINGS = text("""
    DELETE FROM history_readings WHERE ctid = ANY(ARRAY(
        SELECT ctid FROM history_readings WHERE bucket_start < :before LIMIT :n))""")

# A plug's gauges and energy (not its brightness-style settings, which aren't summarised).
_DELETE_PLUG_READINGS = text("""
    DELETE FROM history_readings WHERE ctid = ANY(ARRAY(
        SELECT r.ctid FROM history_readings r JOIN history_series s ON s.id = r.series_id
        WHERE r.bucket_start < :before AND s.kind IN ('gauge', 'counter')
          AND s.ieee IN (SELECT ieee FROM history_series WHERE property = :plug)
        LIMIT :n))""")

# Keeps each subject and field's latest event before the cutoff, so there's always a known state
# from the cutoff on (and the overall latest event is never deleted).
_DELETE_EVENTS = text("""
    DELETE FROM history_events WHERE id IN (
        SELECT e.id FROM history_events e
        WHERE e.at < :before AND (e.field = ANY(:busy)) = :is_busy AND EXISTS (
            SELECT 1 FROM history_events n
            WHERE n.subject = e.subject AND n.field = e.field AND n.at < :before AND (n.at, n.id) > (e.at, e.id))
        LIMIT :n)""")


async def _in_batches(statement, params: dict, lock: asyncio.Lock) -> int:
    total = 0
    while True:
        async with lock:
            async with store.write() as db:
                n = (await db.execute(statement, {**params, "n": DELETE_BATCH})).rowcount
        total += n
        if n < DELETE_BATCH:
            return total
        await asyncio.sleep(DELETE_PAUSE_S)


async def cleanup(now: datetime, tz: ZoneInfo, lock: asyncio.Lock) -> None:
    """Delete what's past its time, in small batches with pauses (big writes make Zigbee drop out;
    never VACUUM FULL). Only what the summaries no longer need. Takes `lock` for each batch."""
    async with AsyncSessionLocal() as db:
        status = await db.get(HistoryStatus, 1)
    if status is None:
        return
    summarised = status.hourly_done_to - ENERGY_LOOKBACK
    readings = await _in_batches(_DELETE_READINGS, {"before": min(now - READINGS_KEPT, summarised)}, lock)
    readings += await _in_batches(_DELETE_PLUG_READINGS, {
        "before": min(now - PLUG_READINGS_KEPT, summarised), "plug": PLUG_PROPERTY}, lock)
    totalled = day_bounds(status.daily_done_to, tz)[0].astimezone(timezone.utc)
    events = 0
    for is_busy, kept in ((True, BUSY_EVENTS_KEPT), (False, EVENTS_KEPT)):
        events += await _in_batches(_DELETE_EVENTS, {
            "before": min(now - kept, totalled), "busy": list(BUSY_FIELDS), "is_busy": is_busy}, lock)
    if readings or events:
        logger.info(f"History cleanup: deleted {readings} readings and {events} events")
