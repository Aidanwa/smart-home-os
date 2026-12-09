"""Cardio fitness without a heart-rate monitor: weekly cardio minutes against a goal, and fitness
tests (an estimate of VO2 max from a timed run). No I/O except the two loaders at the bottom.

Minutes: every cardio and sport entry with a time counts by its effort: 1-2 (a stroll) not at all,
3-6 once, 7-10 ("hard") twice, as the WHO/AHA's 150 moderate or 75 vigorous minutes a week. An entry
with no effort counts once. Strength workouts don't count.

Fitness tests are saved as an ordinary run (exercise "Run" outdoors, "Treadmill" inside) plus a
`vo2max_test` sample keyed `fitness_test:<workout id>` and labelled `<test>:<place>`. The estimate is
worked out again from the run when read, so editing the run's distance or time updates it. The next
test is due in the Monday-Sunday week holding the day TEST_EVERY_DAYS after the last one.

Hard runs also give an estimate: a Run or Treadmill entry at effort HARD_RUN or more, 6 to 60
minutes and at least a mile, through Daniels' formula. A treadmill run's incline above 1% (1% stands
in for the wind outside; none given = 1%) adds the climbing cost from the ACSM running equation
(0.9 ml/kg/min per m/min of vertical speed). The headline is the best of the last ESTIMATE_DAYS, from
runs and tests alike. Easy pace: the weekly median pace of cardio entries at effort 4-5, per exercise
(the treadmill is its own line), shown once an exercise has MIN_EASY such sessions.
"""
import math
import statistics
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
RUNS = {"run": "outdoors", "treadmill": "treadmill"}  # exercise builtin_key: place
HARD_RUN = 8
RUN_SECONDS = (360, 3600)
ESTIMATE_DAYS = 56
EASY_EFFORT = (4, 5)
MIN_EASY = 3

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

def daniels(distance_m: float, seconds: float, grade: float = 0.0) -> float | None:
    """Jack Daniels and Jimmy Gilbert's formula (VDOT): the oxygen cost of the speed, divided by the
    share of VO2 max a person can hold for that long. Meant for all-out runs of about 3.5 to 60 min.
    grade: extra climbing (0.02 = 2% uphill), added at the ACSM's 0.9 per m/min climbed."""
    minutes = seconds / 60
    if minutes <= 0 or distance_m <= 0:
        return None
    v = distance_m / minutes  # m/min
    cost = -4.60 + 0.182258 * v + 0.000104 * v * v + 0.9 * v * max(0.0, grade)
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


def run_estimate(distance_m: float | None, seconds: float | None, place: str, incline_pct: float | None) -> float | None:
    """A hard run's estimate. A treadmill at 0-1% counts as flat ground outside."""
    if not distance_m or not seconds:
        return None
    grade = max(0.0, (incline_pct or 0) - 1) / 100 if place == "treadmill" else 0.0
    return daniels(distance_m, seconds, grade)


def qualifies(effort: int | None, distance_m: float | None, seconds: float | None) -> bool:
    return (effort or 0) >= HARD_RUN and (distance_m or 0) >= MILE and RUN_SECONDS[0] <= (seconds or 0) <= RUN_SECONDS[1]


def headline(runs: list[dict], tests: list[dict], today: date) -> dict | None:
    """The best estimate of the last ESTIMATE_DAYS, from a hard run or a test."""
    since = (today - timedelta(days=ESTIMATE_DAYS)).isoformat()
    pool = [(r["vo2max"], r["date"], "run") for r in runs if r["date"] >= since] + \
           [(t["vo2max"], t["date"], "test") for t in tests if t["date"] >= since]
    if not pool:
        return None
    value, day, source = max(pool)
    return {"vo2max": value, "date": day, "source": source, "days": ESTIMATE_DAYS}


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


async def hard_runs(db: AsyncSession, user_id: uuid.UUID, first: date, last: date, skip: set[str] = frozenset()) -> list[dict]:
    """Every run that gives an estimate, oldest first. skip: workout ids of fitness tests (they have their own)."""
    rows = (await db.execute(
        select(HealthWorkout.id, HealthWorkout.local_date, HealthExercise.builtin_key, HealthWorkoutEntry.effort,
               HealthWorkoutEntry.distance_m, HealthWorkoutEntry.duration_s, HealthWorkoutEntry.incline_pct)
        .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
        .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .where(HealthWorkout.user_id == user_id, HealthWorkout.local_date.between(first, last),
               HealthExercise.builtin_key.in_(tuple(RUNS)), HealthWorkoutEntry.effort >= HARD_RUN)
        .order_by(HealthWorkout.started_at))).all()
    out = []
    for wid, day, key, effort, dist, dur, incline in rows:
        if str(wid) in skip or not qualifies(effort, dist, dur):
            continue
        value = run_estimate(dist, dur, RUNS[key], incline)
        if value is not None and 10 <= value <= 95:
            out.append({"date": day.isoformat(), "workout_id": str(wid), "place": RUNS[key], "effort": effort,
                        "distance_m": dist, "duration_s": dur, "incline_pct": incline, "vo2max": round(value, 1)})
    return out


async def easy_pace(db: AsyncSession, user_id: uuid.UUID, first: date, last: date) -> list[dict]:
    """Per cardio exercise with at least MIN_EASY easy sessions: the weekly median pace (s/km)."""
    rows = (await db.execute(
        select(HealthExercise.id, HealthExercise.name, HealthWorkout.local_date,
               HealthWorkoutEntry.distance_m, HealthWorkoutEntry.duration_s)
        .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
        .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .where(HealthWorkout.user_id == user_id, HealthWorkout.local_date.between(first, last),
               HealthExercise.kind == "cardio", HealthWorkoutEntry.effort.between(*EASY_EFFORT),
               HealthWorkoutEntry.distance_m > 0, HealthWorkoutEntry.duration_s > 0))).all()
    by_ex: dict[uuid.UUID, dict] = {}
    for ex_id, name, day, dist, dur in rows:
        e = by_ex.setdefault(ex_id, {"exercise_id": str(ex_id), "exercise": name, "n": 0, "weeks": {}})
        e["n"] += 1
        e["weeks"].setdefault(week_start(day), []).append(dur / (dist / 1000))
    out = []
    for e in by_ex.values():
        if e["n"] < MIN_EASY:
            continue
        weeks = sorted(e["weeks"].items())
        out.append({**e, "weeks": [{"week": w.isoformat(), "pace_s_per_km": round(statistics.median(v), 1), "n": len(v)}
                                   for w, v in weeks]})
    return sorted(out, key=lambda e: -e["n"])
