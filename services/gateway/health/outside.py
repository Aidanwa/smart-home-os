"""Time outside the house, from the home/away history (history_events, subject presence:<user id>,
field "home": true, false, or null when tracking stopped).

Today's figure is worked out live. Each finished day is also saved as a time_outside sample
(source "derived", key "time_outside:<date>"), because home/away events are only kept 90 days.
Deleting your home/away history (DELETE /api/history/presence/me) deletes these too.
"""
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, distinct, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models import HealthProfile, HealthSample, HistoryEvent
from health.store import NewSample, add_samples, day_bounds, local_day, utcnow

DERIVE_DAYS = 3  # finished days redone each pass, so a late event still counts


async def minutes_away(db: AsyncSession, user_id: uuid.UUID, day: date, tz: ZoneInfo, now: datetime) -> float | None:
    """Minutes this person was away from home on that local day (up to now, for today). None if
    their home/away wasn't known at any point that day."""
    start, end = day_bounds(day, tz)
    end = min(end, now)
    if end <= start:
        return None
    subject = f"presence:{user_id}"
    before = await db.scalar(select(HistoryEvent.value).where(
        HistoryEvent.subject == subject, HistoryEvent.field == "home", HistoryEvent.at < start)
        .order_by(HistoryEvent.at.desc()).limit(1))
    events = (await db.execute(select(HistoryEvent.at, HistoryEvent.value).where(
        HistoryEvent.subject == subject, HistoryEvent.field == "home",
        HistoryEvent.at >= start, HistoryEvent.at < end).order_by(HistoryEvent.at))).all()
    state, since, known, away_s = before, start, before is not None, 0.0
    for at, value in events:
        if state is False:
            away_s += (at - since).total_seconds()
        state, since = value, at
        known = known or value is not None
    if state is False:
        away_s += (end - since).total_seconds()
    return round(away_s / 60, 1) if known else None


async def derive(db: AsyncSession, home_tz: ZoneInfo) -> int:
    """Save the last few finished days for everyone with health on and home/away history. Returns how many."""
    now = utcnow()
    today = local_day(now, home_tz)
    since, _ = day_bounds(today - timedelta(days=DERIVE_DAYS + 1), home_tz)
    on = select(HealthProfile.user_id).where(HealthProfile.enabled.is_(True))
    people = (await db.scalars(select(distinct(HistoryEvent.person_id)).where(
        HistoryEvent.person_id.in_(on), HistoryEvent.field == "home", HistoryEvent.at >= since))).all()
    saved = 0
    for person in people:
        samples = []
        for back in range(1, DERIVE_DAYS + 1):
            day = today - timedelta(days=back)
            minutes = await minutes_away(db, person, day, home_tz, now)
            if minutes is None:
                continue
            start, end = day_bounds(day, home_tz)
            samples.append(NewSample("time_outside", minutes, start, end, key=f"time_outside:{day.isoformat()}",
                                     tz=home_tz.key))
        if samples:
            await add_samples(db, person, samples, "derived", home_tz)
            saved += len(samples)
    return saved


async def forget(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Remove the saved daily totals (their home/away history was deleted). The caller commits."""
    await db.execute(delete(HealthSample).where(HealthSample.user_id == user_id, HealthSample.metric == "time_outside"))
