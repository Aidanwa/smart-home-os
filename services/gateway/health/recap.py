"""The weekly recap: a plain summary of one Monday–Sunday week from the person's own data (no
assistant, no OpenAI). Worked out when asked, never stored, so every past week is available.

Which week by default: on a Sunday, the week ending that day (Sunday still in progress); on any
other day, the last full week. Each person picks which lines they see (ui_settings
health_recap_lines; null = DEFAULT). Weights in kg, distances in m, times in minutes.
"""
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from health import cardio, lifts, tasks
from health.store import daily, get_profile, goals_of, local_day, week_start
from shared.database.models import HealthExercise, HealthWorkout, HealthWorkoutEntry, UserPreference

LINES = {  # key: label (in the order they're shown)
    "workouts": "Workouts",
    "cardio": "Cardio",
    "records": "New records",
    "weight": "Weight",
    "tasks": "Daily tasks",
    "caffeine": "Caffeine",
    "alcohol": "Alcohol",
    "water": "Water",
    "steps": "Steps",
    "outside": "Time outside",
    "mood": "Mood",
    "sleep": "Sleep",
}
DEFAULT = ["workouts", "cardio", "records", "weight", "tasks", "caffeine", "alcohol"]
MINIMAL = ["workouts", "weight", "tasks"]
SETTING = "health_recap_lines"
MAX_RECORDS = 5
KG_PER_LB = 0.45359237
M_PER_MI = 1609.344


def default_week(today: date) -> date:
    """Monday of the week a recap is about today."""
    start = week_start(today)
    return start if today.weekday() == 6 else start - timedelta(days=7)


def check_lines(keys: list[str]) -> list[str]:
    unknown = [k for k in keys if k not in LINES]
    if unknown:
        raise ValueError(f"unknown recap line {unknown[0]!r}")
    return [k for k in LINES if k in keys]  # dedupe, standard order


async def prefs(db: AsyncSession, user_id: uuid.UUID) -> dict:
    return (await db.scalar(select(UserPreference.ui_settings).where(UserPreference.user_id == user_id))) or {}


def lines_of(ui: dict) -> list[str]:
    keys = ui.get(SETTING)
    return [k for k in LINES if k in keys] if isinstance(keys, list) else list(DEFAULT)


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _per_day(data: dict, metric: str, first: date, last: date) -> list[float]:
    return [v[metric] for d, v in data.items() if first <= d <= last and metric in v]


async def _records(db: AsyncSession, user_id: uuid.UUID, workouts: list[HealthWorkout]) -> list[dict]:
    """The week's personal records, one per exercise (its last session that set one)."""
    best: dict[str, dict] = {}
    for w in workouts:  # oldest first, so a later record replaces an earlier one
        a = await lifts.analyse(db, user_id, w)
        for e in a["entries"]:
            if e["prs"]:
                now = e["now"]
                best[e["exercise_id"]] = {
                    "exercise": e["exercise"], "kind": e["kind"], "prs": e["prs"], "workout_id": a["workout_id"],
                    "date": a["date"], "top_weight_kg": now.get("top_weight_kg"), "best_set_reps": now.get("best_set_reps"),
                    "e1rm_kg": now.get("e1rm_kg"), "distance_m": now.get("distance_m"), "pace_s_per_km": now.get("pace_s_per_km"),
                    "duration_s": now.get("duration_s"),
                }
    return sorted(best.values(), key=lambda r: r["date"], reverse=True)[:MAX_RECORDS]


async def _moving(db: AsyncSession, workout_ids: list) -> dict:
    """Cardio distance (m), minutes of cardio and sports, and each sport played: {name, times, min}."""
    out = {"cardio_m": 0.0, "active_min": 0.0, "sports": []}
    if not workout_ids:
        return out
    rows = (await db.execute(select(HealthExercise.name, HealthExercise.kind, HealthWorkoutEntry.distance_m,
                                    HealthWorkoutEntry.duration_s)
                             .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
                             .where(HealthWorkoutEntry.workout_id.in_(workout_ids),
                                    HealthExercise.kind.in_(("cardio", "sport"))))).all()
    sports: dict[str, dict] = {}
    for name, kind, dist, dur in rows:
        out["active_min"] += (dur or 0) / 60
        if kind == "cardio":
            out["cardio_m"] += dist or 0
        else:
            sp = sports.setdefault(name, {"name": name, "times": 0, "min": 0.0})
            sp["times"] += 1
            sp["min"] += (dur or 0) / 60
    out["cardio_m"], out["active_min"] = round(out["cardio_m"], 1), round(out["active_min"])
    out["sports"] = sorted(({**sp, "min": round(sp["min"])} for sp in sports.values()), key=lambda sp: -sp["min"])
    return out


async def week(db: AsyncSession, user_id: uuid.UUID, start: date, tz: ZoneInfo, now: datetime) -> dict:
    """Everything a recap can show for the week starting `start` (a Monday), each part null when
    there's nothing for it. Compared with the week before where that means something."""
    start = week_start(start)
    end = start + timedelta(days=6)
    prev = start - timedelta(days=7)
    today = local_day(now, tz)
    profile = await get_profile(db, user_id)
    goals = goals_of(profile)
    data = await daily(db, user_id, ["weight", "caffeine", "alcohol", "water", "steps", "time_outside", "mood", "sleep"], prev, end)
    this = (start, end)
    before = (prev, start - timedelta(days=1))

    ws = (await db.scalars(select(HealthWorkout).where(HealthWorkout.user_id == user_id,
                                                       HealthWorkout.local_date.between(prev, end))
                           .order_by(HealthWorkout.started_at))).all()
    now_w = [w for w in ws if w.local_date >= start]
    prev_w = [w for w in ws if w.local_date < start]
    out: dict = {"week": start.isoformat(), "end": end.isoformat(), "in_progress": start <= today <= end,
                 "prev_week": prev.isoformat(),
                 "next_week": (start + timedelta(days=7)).isoformat() if start + timedelta(days=7) <= week_start(today) else None}

    mov, mov_prev = await _moving(db, [w.id for w in now_w]), await _moving(db, [w.id for w in prev_w])
    out["workouts"] = ({"count": len(now_w), "goal": goals.get("workouts_per_week"), "prev": len(prev_w),
                        "cardio_m": mov["cardio_m"], "prev_cardio_m": mov_prev["cardio_m"],
                        "active_min": mov["active_min"], "prev_active_min": mov_prev["active_min"],
                        "sports": mov["sports"]}
                       if now_w or prev_w or goals.get("workouts_per_week") else None)
    by_day = await cardio.minutes_by_day(db, user_id, prev, end)
    mins = cardio.week_total(by_day, start)
    hard = sum(v["hard"] for d, v in by_day.items() if d >= start)
    out["cardio"] = ({"min": round(mins), "hard_min": round(hard), "goal": goals.get("cardio_minutes"),
                      "prev": round(cardio.week_total(by_day, prev))} if mins or cardio.week_total(by_day, prev) else None)
    recs = await _records(db, user_id, now_w)
    out["records"] = recs or None

    wt, wt_prev = _per_day(data, "weight", *this), _per_day(data, "weight", *before)
    out["weight"] = {"avg_kg": _avg(wt), "days": len(wt), "prev_avg_kg": _avg(wt_prev)} if wt else None

    days = await tasks.days_between(db, user_id, profile, tz, now, start, end)
    judged = [d for d in days if d["status"] in ("done", "partial", "missed", "open")]
    out["tasks"] = ({"days": days, "done": sum(d["status"] == "done" for d in days), "judged": len(judged),
                     "missed": sum(d["status"] == "missed" for d in days)} if judged else None)

    caf = _per_day(data, "caffeine", *this)
    out["caffeine"] = ({"avg_mg": _avg(caf), "days": len(caf), "prev_avg_mg": _avg(_per_day(data, "caffeine", *before))}
                       if caf else None)

    alc, alc_prev = _per_day(data, "alcohol", *this), _per_day(data, "alcohol", *before)
    elapsed = min(7, (min(today, end) - start).days + 1) if today >= start else 0
    drinking_days = sum(1 for v in alc if v > 0)
    out["alcohol"] = ({"total": round(sum(alc), 1), "free_days": max(0, elapsed - drinking_days),
                       "prev_total": round(sum(alc_prev), 1) if alc_prev else 0} if alc or alc_prev else None)

    wat = _per_day(data, "water", *this)
    out["water"] = ({"avg": _avg(wat), "days": len(wat), "goal": goals.get("water_glasses"),
                     "goal_days": sum(1 for v in wat if goals.get("water_glasses") and v >= goals["water_glasses"]),
                     "prev": _avg(_per_day(data, "water", *before))} if wat else None)

    for key, metric, field in (("steps", "steps", "avg"), ("outside", "time_outside", "avg_min"),
                               ("mood", "mood", "avg"), ("sleep", "sleep", "avg_min")):
        vals = _per_day(data, metric, *this)
        out[key] = {field: _avg(vals), "days": len(vals), "prev": _avg(_per_day(data, metric, *before))} if vals else None

    out["has_data"] = any(out[k] for k in LINES if k not in ("workouts", "tasks", "cardio")) or bool(now_w) or bool(
        out["tasks"] and out["tasks"]["done"])
    return out


def _signed(v: float, places: int = 1) -> str:
    r = round(v, places)
    return ("+" if r > 0 else "−" if r < 0 else "±") + f"{abs(r):g}"


def headline(r: dict, lines: list[str], ui: dict) -> str:
    """One line for the card and the push, from the chosen lines that have something to say."""
    lb = ui.get("weight_unit") != "kg"
    parts = []
    for key in lines:
        v = r.get(key)
        if not v:
            continue
        if key == "workouts":
            parts.append(f"{v['count']} workout{'' if v['count'] == 1 else 's'}" + (f" of {int(v['goal'])}" if v["goal"] else ""))
        elif key == "cardio":
            parts.append(f"{v['min']}" + (f" of {int(v['goal'])}" if v["goal"] else "") + " cardio min")
        elif key == "records":
            parts.append(f"{len(v)} new record{'' if len(v) == 1 else 's'}")
        elif key == "weight" and v["prev_avg_kg"]:
            diff = v["avg_kg"] - v["prev_avg_kg"]
            parts.append(f"{_signed(diff / KG_PER_LB if lb else diff)} {'lb' if lb else 'kg'}")
        elif key == "tasks":
            parts.append(f"{v['done']} of {v['judged']} day{'' if v['judged'] == 1 else 's'} done")
        elif key == "caffeine":
            parts.append(f"{round(v['avg_mg'])} mg caffeine a day")
        elif key == "alcohol":
            parts.append(f"{v['total']:g} drink{'' if v['total'] == 1 else 's'}")
        elif key == "water":
            parts.append(f"{v['avg']:.1f} glasses of water a day")
        elif key == "steps":
            parts.append(f"{round(v['avg']):,} steps a day")
        elif key == "outside":
            parts.append(f"{round(v['avg_min'])} min outside a day")
        elif key == "mood":
            parts.append(f"mood {v['avg']:.1f}/5")
        elif key == "sleep":
            parts.append(f"{v['avg_min'] / 60:.1f} h sleep")
    return " · ".join(parts) if parts else "A quiet week: nothing logged."


async def for_owner(db: AsyncSession, user_id: uuid.UUID, tz: ZoneInfo, now: datetime) -> tuple[dict, str]:
    """This person's default recap and its headline, with their chosen lines and units."""
    ui = await prefs(db, user_id)
    r = await week(db, user_id, default_week(local_day(now, tz)), tz, now)
    return r, headline(r, lines_of(ui), ui)
