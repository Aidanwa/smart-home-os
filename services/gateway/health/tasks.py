"""Daily tasks: the goals a person picked to tick off every day (health_profiles.daily_tasks; null =
DEFAULT), and how each day went.

A task on a day is "done", "missed", "no_data" (nothing arrived to judge it by, e.g. steps that never
synced: not held against them), "open" (today, not done yet) or "off" (it needs a goal that isn't
set, or the workout task on a day the week's workout goal was already met). The workout task is done
by a workout that day or by marking the day a rest day (today only); neither by the end of the day
is a skipped day, so missed. A day is "done" (nothing missed or open, something done), "partial" (some done, some missed),
"missed", "open" (today), "none" (nothing to judge) or "before" (before tasks_from).
"""
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from health import outside
from health.store import daily, goals_of, local_day, week_start
from shared.database.models import HealthJournal, HealthProfile, HealthWorkout

# key: (label, the goal it needs or None)
TASKS = {
    "journal": ("Journal", "journal_words"),
    "checkin": ("Check-in", None),
    "steps": ("Steps", "steps"),
    "outside": ("Time outside", "outside_minutes"),
    "weigh_in": ("Weigh-in", None),
    "water": ("Water", "water_glasses"),
    "creatine": ("Creatine", "creatine_grams"),
    "protein": ("Protein", "protein_grams"),
    "workout": ("Workout", "workouts_per_week"),  # or a rest day (PUT /rest-day)
}
METRICS = ["steps", "time_outside", "mood", "energy", "stress", "weight", "water", "creatine", "protein_intake", "rest_day"]
DEFAULT = ["journal", "checkin"]
STREAK_DAYS = 366


def of(profile: HealthProfile | None) -> list[str]:
    keys = profile.daily_tasks if profile is not None and profile.daily_tasks is not None else DEFAULT
    return [k for k in keys if k in TASKS]


def check(keys: list[str], goals: dict) -> list[str]:
    out = []
    for k in keys:
        if k not in TASKS:
            raise ValueError(f"unknown task {k!r}")
        goal = TASKS[k][1]
        if goal and not goals.get(goal):
            raise ValueError(f"set a {TASKS[k][0].lower()} goal before making it a daily task")
        if k not in out:
            out.append(k)
    return out


async def workouts_by_day(db: AsyncSession, user_id: uuid.UUID, first: date, last: date) -> dict[date, int]:
    """How many workouts each day, from the Monday of first's week (the workout task needs the
    week so far) to last."""
    rows = (await db.execute(select(HealthWorkout.local_date, func.count()).where(
        HealthWorkout.user_id == user_id, HealthWorkout.local_date.between(week_start(first), last))
        .group_by(HealthWorkout.local_date))).all()
    return {d: n for d, n in rows}


def _week_before(workouts: dict[date, int], day: date) -> int:
    d, n = week_start(day), 0
    while d < day:
        n += workouts.get(d, 0)
        d += timedelta(days=1)
    return n


def _judge(task: str, day: date, today: date, values: dict, words: int, goals: dict,
           workouts: dict[date, int]) -> tuple[str, float | None, float | None]:
    """(status, value, target)"""
    is_today = day == today
    goal_key = TASKS[task][1]
    target = goals.get(goal_key) if goal_key else None
    if goal_key and not target:
        return "off", None, None
    if task == "workout":  # value: workouts that day; a rest day is done with value 0
        if _week_before(workouts, day) >= target:
            return "off", None, None  # the week's goal was already met: nothing to do today
        value = float(workouts.get(day, 0))
        done = value > 0 or "rest_day" in values
    elif task == "journal":
        value: float | None = words
        done = words >= target
    elif task == "checkin":
        value = 1.0 if any(m in values for m in ("mood", "energy", "stress")) else 0.0
        done = value > 0
    elif task == "weigh_in":
        value = 1.0 if "weight" in values else 0.0
        done = value > 0
    elif task in ("water", "creatine", "protein"):  # logged by hand, so nothing logged is none taken, not missing data
        value = float(values.get("protein_intake" if task == "protein" else task, 0))
        done = value >= target
    else:
        value = values.get("steps" if task == "steps" else "time_outside")
        if value is None:
            return ("open" if is_today else "no_data"), None, target
        done = value >= target
    return ("done" if done else "open" if is_today else "missed"), value, target


def _day_status(statuses: list[str]) -> str:
    judged = [s for s in statuses if s != "off"]
    if not judged or all(s == "no_data" for s in judged):
        return "none"
    if "open" in judged:
        return "open"
    done = judged.count("done")
    if "missed" not in judged:
        return "done"
    return "partial" if done else "missed"


async def status(db: AsyncSession, user_id: uuid.UUID, profile: HealthProfile | None, tz: ZoneInfo,
                 now: datetime, days: int) -> dict:
    today = local_day(now, tz)
    goals = goals_of(profile)
    keys = of(profile)
    since = (profile.tasks_from if profile is not None else None) or today
    first = today - timedelta(days=STREAK_DAYS)
    values = await daily(db, user_id, METRICS, first, today)
    live = await outside.minutes_away(db, user_id, today, tz, now)
    if live is not None:
        values.setdefault(today, {})["time_outside"] = live
    words = dict((await db.execute(select(HealthJournal.local_date, HealthJournal.word_count).where(
        HealthJournal.user_id == user_id, HealthJournal.local_date >= first))).all())
    workouts = await workouts_by_day(db, user_id, first, today)

    def judge_day(day: date) -> dict:
        if day < since:
            return {"date": day.isoformat(), "status": "before", "tasks": {}}
        tasks = {k: _judge(k, day, today, values.get(day, {}), words.get(day, 0), goals, workouts) for k in keys}
        return {"date": day.isoformat(), "status": _day_status([t[0] for t in tasks.values()]),
                "tasks": {k: t[0] for k, t in tasks.items()}}

    recent = [judge_day(today - timedelta(days=i)) for i in range(days - 1, -1, -1)]
    streak, i = 0, 0
    if recent[-1]["status"] != "done":
        i = 1  # today isn't finished yet: count from yesterday
    while i < STREAK_DAYS:
        d = judge_day(today - timedelta(days=i))
        if d["status"] == "done":
            streak += 1
        elif d["status"] != "none":
            break
        i += 1
    today_tasks = []
    for k in keys:
        st, value, target = _judge(k, today, today, values.get(today, {}), words.get(today, 0), goals, workouts)
        today_tasks.append({"key": k, "label": TASKS[k][0], "status": st, "value": value, "target": target,
                            **({"rest_day": "rest_day" in values.get(today, {})} if k == "workout" else {})})
    week_from = week_start(today)
    this_week = sum(n for d, n in workouts.items() if d >= week_from)
    goal = goals.get("workouts_per_week")
    days_left = 7 - (today - week_from).days  # including today
    return {
        "date": today.isoformat(),
        "tasks": today_tasks,
        "all_done": recent[-1]["status"] == "done",
        "days": recent,
        "streak": streak,
        "week": {"workouts": this_week, "goal": goal, "days_left": days_left,
                 "behind": bool(goal) and goal - this_week > days_left},
    }


async def open_today(db: AsyncSession, user_id: uuid.UUID, profile: HealthProfile | None, tz: ZoneInfo,
                     now: datetime) -> list[str]:
    """Labels of today's tasks still to do, for a reminder. Steps or time outside with nothing to
    judge by yet (steps not synced, no home/away) aren't counted: a reminder shouldn't nag about them."""
    today = local_day(now, tz)
    if profile is not None and profile.tasks_from is not None and today < profile.tasks_from:
        return []
    goals = goals_of(profile)
    values = (await daily(db, user_id, METRICS, today, today)).get(today, {})
    live = await outside.minutes_away(db, user_id, today, tz, now)
    if live is not None:
        values["time_outside"] = live
    words = await db.scalar(select(HealthJournal.word_count).where(
        HealthJournal.user_id == user_id, HealthJournal.local_date == today)) or 0
    workouts = await workouts_by_day(db, user_id, today, today)
    out = []
    for k in of(profile):
        st, value, _ = _judge(k, today, today, values, words, goals, workouts)
        if st == "open" and not (k in ("steps", "outside") and value is None):
            out.append(TASKS[k][0])
    return out


def describe_open(labels: list[str]) -> str:
    """'journal', 'journal and check-in', 'journal, steps and check-in'."""
    words = [w.lower() for w in labels]
    if not words:
        return "nothing, all done"
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


async def days_between(db: AsyncSession, user_id: uuid.UUID, profile: HealthProfile | None, tz: ZoneInfo,
                       now: datetime, first: date, last: date) -> list[dict]:
    """Each day's status from first to last (as in status()); days after today are "future"."""
    today = local_day(now, tz)
    goals = goals_of(profile)
    keys = of(profile)
    since = (profile.tasks_from if profile is not None else None) or today
    values = await daily(db, user_id, METRICS, first, last)
    if first <= today <= last:
        live = await outside.minutes_away(db, user_id, today, tz, now)
        if live is not None:
            values.setdefault(today, {})["time_outside"] = live
    words = dict((await db.execute(select(HealthJournal.local_date, HealthJournal.word_count).where(
        HealthJournal.user_id == user_id, HealthJournal.local_date.between(first, last)))).all())
    workouts = await workouts_by_day(db, user_id, first, last)
    out = []
    day = first
    while day <= last:
        if day > today:
            status_ = "future"
        elif day < since:
            status_ = "before"
        else:
            status_ = _day_status([_judge(k, day, today, values.get(day, {}), words.get(day, 0), goals, workouts)[0] for k in keys])
        out.append({"date": day.isoformat(), "status": status_})
        day += timedelta(days=1)
    return out
