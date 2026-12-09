"""Database helpers for health data. Every function takes the person's own user id: nothing here
reads across people (scale matching in health/scale.py is the one exception, and only reads weights
to decide whose a weigh-in is).

Never log values from here: weights, scores and journal sizes are private.
"""
import statistics
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import aggregate_order_by, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models import HealthJournal, HealthProfile, HealthSample, HealthWorkout
from health.metrics import DEFAULT_GOALS, METRICS, check_value


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def zone(name: str | None, fallback: ZoneInfo) -> ZoneInfo:
    """The named IANA time zone, or the fallback (the home's) if none was given. Raises ValueError
    for a name that doesn't exist."""
    if not name:
        return fallback
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unknown time zone {name!r}")


# A health day runs from 04:00 to 04:00 local time: a drink at 1 am, a late workout or a check-in
# before bed still counts towards the evening before, and "today" stays that day until 4 am.
DAY_START = time(4)


def local_day(at: datetime, tz: ZoneInfo) -> date:
    """The health day a moment counts towards (see DAY_START)."""
    local = at.astimezone(tz)
    return local.date() - timedelta(days=1) if local.time() < DAY_START else local.date()


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC start and end of a health day, 04:00 to 04:00 local (23-25 h around DST changes)."""
    start = datetime.combine(day, DAY_START, tz)
    end = datetime.combine(day + timedelta(days=1), DAY_START, tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())  # Monday


# ------------------------------------------------------------------ samples

@dataclass
class NewSample:
    metric: str
    value: float
    start: datetime
    end: datetime | None = None
    label: str | None = None
    key: str | None = None
    tz: str | None = None


def validate(s: NewSample, source: str) -> str | None:
    """None if the sample may be saved by this source, else why not."""
    m = METRICS.get(s.metric)
    if m is None:
        return f"unknown metric {s.metric!r}"
    if not m.manual and source not in ("scale", "derived"):
        return f"{s.metric} is worked out by the hub and can't be sent"
    if s.start.tzinfo is None or (s.end is not None and s.end.tzinfo is None):
        return "times need a time zone offset"
    if s.start > utcnow() + timedelta(minutes=10):
        return "that's in the future"
    if m.has_end and s.end is None:
        return f"{s.metric} needs an end time"
    if s.end is not None and s.end < s.start:
        return "the end is before the start"
    return check_value(m, s.value)


async def add_samples(db: AsyncSession, user_id: uuid.UUID, samples: list[NewSample], source: str,
                      home_tz: ZoneInfo) -> dict:
    """Save validated samples. One with a key replaces the value already saved under that key (and
    keeps it deleted if it was). Returns {"added", "replaced", "ids"} (ids in the order given, so the
    app can offer Undo); the caller commits."""
    added = replaced = 0
    ids: list[int] = []
    for s in samples:
        tz = zone(s.tz, home_tz)
        row = {
            "user_id": user_id, "metric": s.metric, "start_at": s.start, "end_at": s.end, "value": float(s.value),
            "label": s.label, "source": source, "tz": tz.key,
            # a span (sleep) counts towards the day it ends: the night before Tuesday is Tuesday's sleep
            "local_date": local_day(s.end if METRICS[s.metric].has_end and s.end else s.start, tz),
            "dedupe_key": s.key,
        }
        if s.key is None:
            ids.append((await db.execute(pg_insert(HealthSample).values(**row).returning(HealthSample.id))).scalar_one())
            added += 1
            continue
        stmt = pg_insert(HealthSample).values(**row)
        stmt = stmt.on_conflict_do_update(
            index_elements=["user_id", "dedupe_key"], index_where=HealthSample.dedupe_key.isnot(None),
            set_={k: stmt.excluded[k] for k in ("metric", "start_at", "end_at", "value", "label", "source",
                                                "local_date", "tz")} | {"updated_at": func.now()},
        ).returning(HealthSample.id, literal_column("(xmax = 0)"))  # true when this inserted a new row
        sid, inserted = (await db.execute(stmt)).one()
        ids.append(sid)
        if inserted:
            added += 1
        else:
            replaced += 1
    return {"added": added, "replaced": replaced, "ids": ids}


async def daily(db: AsyncSession, user_id: uuid.UUID, metrics: list[str], first: date, last: date) -> dict[date, dict[str, float]]:
    """Each day's value of each metric, combined by its agg (sum, avg, last)."""
    newest_first = func.array_agg(aggregate_order_by(HealthSample.value, HealthSample.start_at.desc()))
    q = (select(HealthSample.local_date, HealthSample.metric, func.sum(HealthSample.value), func.avg(HealthSample.value), newest_first)
         .where(HealthSample.user_id == user_id, HealthSample.deleted_at.is_(None),
                HealthSample.metric.in_(metrics), HealthSample.local_date.between(first, last))
         .group_by(HealthSample.local_date, HealthSample.metric))
    out: dict[date, dict[str, float]] = {}
    for day, metric, total, avg, vals in (await db.execute(q)).all():
        agg = METRICS[metric].agg if metric in METRICS else "last"
        value = total if agg == "sum" else avg if agg == "avg" else (vals[0] if vals else None)
        if value is not None:
            out.setdefault(day, {})[metric] = round(float(value), 3)
    return out


# ------------------------------------------------------------------ profile and goals

async def get_profile(db: AsyncSession, user_id: uuid.UUID) -> HealthProfile | None:
    return await db.get(HealthProfile, user_id)


def goals_of(profile: HealthProfile | None) -> dict:
    return {**DEFAULT_GOALS, **((profile.goals if profile else None) or {})}


# ------------------------------------------------------------------ weight

async def typical_weight(db: AsyncSession, user_id: uuid.UUID, before: datetime,
                         profile: HealthProfile | None = None) -> float | None:
    """The middle of the last 2 weeks' weights, else the latest within 90 days, else the starting
    weight from the profile. What scale matching compares a weigh-in to."""
    recent = (await db.scalars(select(HealthSample.value).where(
        HealthSample.user_id == user_id, HealthSample.metric == "weight", HealthSample.deleted_at.is_(None),
        HealthSample.start_at <= before, HealthSample.start_at > before - timedelta(days=14)))).all()
    if recent:
        return statistics.median(recent)
    latest = await db.scalar(select(HealthSample.value).where(
        HealthSample.user_id == user_id, HealthSample.metric == "weight", HealthSample.deleted_at.is_(None),
        HealthSample.start_at <= before, HealthSample.start_at > before - timedelta(days=90))
        .order_by(HealthSample.start_at.desc()).limit(1))
    if latest is not None:
        return latest
    if profile is None:
        profile = await get_profile(db, user_id)
    return profile.start_weight_kg if profile else None


# ------------------------------------------------------------------ measures (routine conditions, summaries)

MEASURES = {
    # name: (goal it can be compared to, or None)
    "journal_words_today": "journal_words",
    "checkins_today": None,
    "workouts_this_week": "workouts_per_week",
    "outside_minutes_today": "outside_minutes",
    "steps_today": "steps",
    "caffeine_mg_today": None,
    "alcohol_drinks_today": None,
    "water_glasses_today": "water_glasses",
    "creatine_grams_today": "creatine_grams",
    "protein_grams_today": "protein_grams",
    "weighins_today": None,
    "open_tasks_today": None,
    "recap_has_data": None,  # 1 when the weekly recap (health/recap.py) has something to say
    "cardio_minutes_this_week": "cardio_minutes",  # hard minutes counted double (health/cardio.py)
    "fitness_test_due": None,  # 1 when the next fitness test is due this week or overdue
}


async def measure(db: AsyncSession, user_id: uuid.UUID, name: str, now: datetime, tz: ZoneInfo) -> float:
    """The current value of a measure for this person (0 when there's nothing yet)."""
    today = local_day(now, tz)
    if name == "journal_words_today":
        return float(await db.scalar(select(HealthJournal.word_count).where(
            HealthJournal.user_id == user_id, HealthJournal.local_date == today)) or 0)
    if name == "checkins_today":
        return float(await db.scalar(select(func.count()).select_from(HealthSample).where(
            HealthSample.user_id == user_id, HealthSample.metric == "mood", HealthSample.deleted_at.is_(None),
            HealthSample.local_date == today)) or 0)
    if name == "workouts_this_week":
        return float(await db.scalar(select(func.count()).select_from(HealthWorkout).where(
            HealthWorkout.user_id == user_id, HealthWorkout.local_date >= week_start(today),
            HealthWorkout.local_date <= today)) or 0)
    if name == "outside_minutes_today":
        from health.outside import minutes_away
        return float(await minutes_away(db, user_id, today, tz, now) or 0)
    if name == "weighins_today":  # the scale's or typed in
        return float(await db.scalar(select(func.count()).select_from(HealthSample).where(
            HealthSample.user_id == user_id, HealthSample.metric == "weight", HealthSample.deleted_at.is_(None),
            HealthSample.local_date == today)) or 0)
    if name == "recap_has_data":
        from health import recap
        r = await recap.week(db, user_id, recap.default_week(today), tz, now)
        return 1.0 if r["has_data"] else 0.0
    if name == "cardio_minutes_this_week":
        from health import cardio
        monday = week_start(today)
        return float(round(cardio.week_total(await cardio.minutes_by_day(db, user_id, monday, today), monday)))
    if name == "fitness_test_due":
        from health import cardio
        tests = await cardio.tests(db, user_id)
        nxt = cardio.next_test(date.fromisoformat(tests[-1]["date"]) if tests else None, today)
        return 1.0 if nxt and nxt["status"] in ("due", "overdue") else 0.0
    if name == "open_tasks_today":
        from health.tasks import open_today
        return float(len(await open_today(db, user_id, await get_profile(db, user_id), tz, now)))
    metric = {"steps_today": "steps", "caffeine_mg_today": "caffeine", "alcohol_drinks_today": "alcohol",
              "water_glasses_today": "water", "creatine_grams_today": "creatine",
              "protein_grams_today": "protein_intake"}.get(name)
    if metric is None:
        raise ValueError(f"unknown measure {name!r}")
    return float((await daily(db, user_id, [metric], today, today)).get(today, {}).get(metric, 0))
