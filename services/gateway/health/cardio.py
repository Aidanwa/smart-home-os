"""Cardio fitness without a heart-rate monitor: weekly cardio minutes against a goal, and fitness
tests (an estimate of VO2 max from a timed run). No I/O except the two loaders at the bottom.

Minutes: every cardio and sport entry with a time counts by its effort: 1-2 (a stroll) not at all,
3-6 once, 7-10 ("hard") twice, as the WHO/AHA's 150 moderate or 75 vigorous minutes a week. An entry
with no effort counts once. Strength workouts don't count.

Fitness tests are saved as an ordinary run (exercise "Run" outdoors, "Treadmill" inside) plus a
`vo2max_test` sample keyed `fitness_test:<workout id>` and labelled `<test>:<place>`. The estimate is
worked out again from the run when read, so editing the run's distance or time updates it. The next
test is due in the Monday-Sunday week holding the day TEST_EVERY_DAYS after the last one.
"""
import math
import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from health.store import week_start
from shared.database.models import HealthExercise, HealthSample, HealthWorkout, HealthWorkoutEntry

GOAL_KEY = "cardio_minutes"
DEFAULT_GOAL = 150
HARD_EFFORT = 7
MIN_EFFORT = 3
TEST_EVERY_DAYS = 28
TEST_METRIC = "vo2max_test"
KEY_PREFIX = "fitness_test:"
MILE = 1609.344

# key: (label, what you do, fixed distance in m or None, fixed time in s or None)
TESTS = {
    "cooper_12min": ("12-minute run", "Run as far as you can in 12 minutes.", None, 720),
    "run_1_5mi": ("1.5-mile run", "Run 1.5 miles as fast as you can.", 1.5 * MILE, None),
    "time_trial_5k": ("5 km time trial", "Run 5 km as fast as you can.", 5000.0, None),
}
DEFAULT_TEST = "cooper_12min"
PLACES = {"outdoors": ("Outdoors", "run"), "treadmill": ("Treadmill", "treadmill")}  # key: (label, exercise builtin_key)


def credit(effort: int | None, minutes: float) -> tuple[float, float]:
    """(moderate minutes, hard minutes) an entry adds; hard ones count double towards the goal."""
    if effort is not None and effort < MIN_EFFORT:
        return 0.0, 0.0
    return (minutes, 0.0) if effort is None or effort < HARD_EFFORT else (0.0, minutes)


def total(day: dict) -> float:
    return day.get("moderate", 0.0) + 2 * day.get("hard", 0.0)


# ---------------------------------------------------------------- VO2 max estimates (ml/kg/min)

def daniels(distance_m: float, seconds: float) -> float | None:
    """Jack Daniels and Jimmy Gilbert's formula (VDOT): the oxygen cost of the speed, divided by the
    share of VO2 max a person can hold for that long. Meant for all-out runs of about 3.5 to 60 min."""
    minutes = seconds / 60
    if minutes <= 0 or distance_m <= 0:
        return None
    v = distance_m / minutes  # m/min
    cost = -4.60 + 0.182258 * v + 0.000104 * v * v
    share = 0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)
    return cost / share


def estimate(test: str, distance_m: float | None, seconds: float | None) -> float | None:
    if test == "cooper_12min":  # Cooper (1968)
        return (distance_m - 504.9) / 44.73 if distance_m else None
    if test == "run_1_5mi":  # the 1.5-mile run test (ACSM)
        return 3.5 + 483 / (seconds / 60) if seconds else None
    if test == "time_trial_5k":
        return daniels(distance_m or 5000.0, seconds) if seconds else None
    return None


def next_test(last: date | None, today: date) -> dict | None:
    """When the next test is due: the week holding the day 4 weeks after the last one. status:
    upcoming, due (this week) or overdue (that week has passed)."""
    if last is None:
        return None
    week = week_start(last + timedelta(days=TEST_EVERY_DAYS))
    end = week + timedelta(days=6)
    status = "upcoming" if today < week else "due" if today <= end else "overdue"
    return {"week": week.isoformat(), "due_by": end.isoformat(), "status": status}


# ---------------------------------------------------------------- loaders

async def minutes_by_day(db: AsyncSession, user_id: uuid.UUID, first: date, last: date) -> dict[date, dict]:
    """{day: {"moderate": min, "hard": min}} for days with any counted cardio or sport."""
    rows = (await db.execute(select(HealthWorkout.local_date, HealthWorkoutEntry.effort, HealthWorkoutEntry.duration_s)
                             .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
                             .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
                             .where(HealthWorkout.user_id == user_id, HealthWorkout.local_date.between(first, last),
                                    HealthExercise.kind.in_(("cardio", "sport")), HealthWorkoutEntry.duration_s > 0))).all()
    out: dict[date, dict] = {}
    for day, effort, seconds in rows:
        mod, hard = credit(effort, seconds / 60)
        if mod or hard:
            d = out.setdefault(day, {"moderate": 0.0, "hard": 0.0})
            d["moderate"] += mod
            d["hard"] += hard
    return out


def week_total(by_day: dict[date, dict], monday: date, through: date | None = None) -> float:
    last = monday + timedelta(days=6) if through is None else through
    return sum(total(v) for d, v in by_day.items() if monday <= d <= last)


async def tests(db: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    """Every fitness test, oldest first, with its estimate worked out from the run as it is now.
    A test whose run was deleted is left out."""
    samples = (await db.scalars(select(HealthSample).where(
        HealthSample.user_id == user_id, HealthSample.metric == TEST_METRIC, HealthSample.deleted_at.is_(None))
        .order_by(HealthSample.start_at))).all()
    ids = {}
    for s in samples:
        try:
            ids[s.id] = uuid.UUID((s.dedupe_key or "").removeprefix(KEY_PREFIX))
        except ValueError:
            continue
    runs = {}
    if ids:
        for wid, local, dist, dur in (await db.execute(
                select(HealthWorkout.id, HealthWorkout.local_date, HealthWorkoutEntry.distance_m, HealthWorkoutEntry.duration_s)
                .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
                .where(HealthWorkout.id.in_(set(ids.values())), HealthWorkout.user_id == user_id)
                .order_by(HealthWorkoutEntry.position))).all():
            runs.setdefault(wid, (local, dist, dur))
    out = []
    for s in samples:
        wid = ids.get(s.id)
        if wid not in runs:
            continue
        test, _, place = (s.label or "").partition(":")
        local, dist, dur = runs[wid]
        value = estimate(test, dist, dur)
        out.append({"date": local.isoformat(), "test": test, "place": place or "outdoors", "workout_id": str(wid),
                    "distance_m": dist, "duration_s": dur,
                    "vo2max": round(value, 1) if value is not None else round(s.value, 1)})
    return out
