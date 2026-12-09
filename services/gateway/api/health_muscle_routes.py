"""The Muscles page (/api/health/muscles, health/muscles.py): sets per muscle group, muscle and head
over a range, against each group's weekly target, plus a few balance pairs. Your own data only.
Reading takes the browser session or the assistant with health access (numbers and exercise names
only: the agent's health_get with muscles); changing targets is browser only. Targets live in
ui_settings.muscle_targets.
"""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.health_routes import Caller, _exercises, app_only, reader
from health import muscles
from health.recap import prefs
from health.store import day_bounds, local_day, utcnow
from shared.database.core import get_db
from shared.database.models import HealthExercise, HealthSet, HealthWorkout, HealthWorkoutEntry, UserPreference

router = APIRouter(prefix="/api/health/muscles", tags=["Health"])

SETTING = "muscle_targets"
HISTORY_WEEKS = 12  # the weekly chart in an opened group
SUGGESTIONS = 5     # "could help" exercises under a group that's behind


def _r(x: float) -> float:
    return round(x, 1)


@router.get("")
async def read_muscles(request: Request, days: int = Query(7, ge=1, le=365), caller: Caller = Depends(reader),
                       db: AsyncSession = Depends(get_db)):
    tz = request.app.state.scheduler.tz
    today = local_day(utcnow(), tz)
    first = today - timedelta(days=days - 1)
    oldest = min(first, today - timedelta(days=7 * HISTORY_WEEKS - 1))  # the weekly charts need 12 weeks
    start, _ = day_bounds(oldest, tz)
    _, end = day_bounds(today, tz)
    mine = await _exercises(db, caller.id)  # also converts lists stored with the old muscle names
    await db.commit()

    sets_per_entry = (select(HealthSet.entry_id, func.count().label("n"))
                      .where(HealthSet.reps > 0, HealthSet.warmup.is_(False), HealthSet.is_drop.is_(False)).group_by(HealthSet.entry_id).subquery())
    rows = (await db.execute(
        select(HealthWorkout.started_at, HealthExercise.id, HealthExercise.name, HealthExercise.kind,
               HealthExercise.category, HealthExercise.primary_muscles, HealthExercise.secondary_muscles,
               func.coalesce(sets_per_entry.c.n, 0), HealthWorkoutEntry.duration_s, HealthWorkoutEntry.effort)
        .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
        .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .outerjoin(sets_per_entry, sets_per_entry.c.entry_id == HealthWorkoutEntry.id)
        .where(HealthWorkout.user_id == caller.id, HealthWorkout.started_at >= start, HealthWorkout.started_at < end)
    )).all()

    strength, every, active_s, by_cat, sessions, easy_sets = [], [], 0, {}, set(), 0
    times_done: dict = {}       # exercise id -> entries over the 12 weeks, for ranking suggestions
    unset: dict = {}            # exercise id -> [name, sets]: logged in range but no muscles set
    for started, ex_id, name, kind, cat, pm, sm, n, dur, effort in rows:
        day = local_day(started, tz)
        in_range = day >= first
        if kind == "strength":
            if not n:
                continue
            times_done[ex_id] = times_done.get(ex_id, 0) + 1
            pm, sm = muscles.from_legacy(pm), muscles.from_legacy(sm)
            row = (day, name, pm, sm, int(n), effort)
            every.append(row)
            if not in_range:
                continue
            if not pm and not sm:
                unset.setdefault(ex_id, [name, 0])[1] += int(n)
            strength.append(row)
            by_cat[cat or "full_body"] = by_cat.get(cat or "full_body", 0) + int(n) * muscles.set_factor(effort)
            sessions.add(day)
            if muscles.set_factor(effort) < 1:
                easy_sets += int(n)
        elif dur and in_range:
            active_s += dur
    t = muscles.tally(strength)
    hist = muscles.tally(every)
    weeks = days / 7
    bands = muscles.targets(await prefs(db, caller.id))

    def weekly(g: str) -> list[float]:
        """Sets in each of the last HISTORY_WEEKS 7-day windows ending today, oldest first."""
        per_day = hist.days.get(g, {})
        out = []
        for k in range(HISTORY_WEEKS - 1, -1, -1):
            hi = today - timedelta(days=7 * k)
            out.append(_r(sum(v for d, v in per_day.items() if hi - timedelta(days=6) <= d <= hi)))
        return out

    def could_help(g: str) -> list[dict]:
        """The person's own exercises that work this group: main movers first, then the ones they
        do most, then by name."""
        found = []
        for e in mine:
            if e.kind != "strength" or e.hidden:
                continue
            pm, sm = e.primary_muscles or [], e.secondary_muscles or []
            if any(muscles.BY_KEY[m].group == g or any(muscles.BY_KEY[h].group == g for h in muscles.leaves(m)) for m in pm):
                role = "main"
            elif any(muscles.BY_KEY[m].group == g or any(muscles.BY_KEY[h].group == g for h in muscles.leaves(m)) for m in sm):
                role = "helps"
            else:
                continue
            found.append({"name": e.name, "role": role, "times": times_done.get(e.id, 0)})
        found.sort(key=lambda x: (x["role"] != "main", -x["times"], x["name"].lower()))
        return found[:SUGGESTIONS]

    def last(key: str):
        d = t.last.get(key)
        return {"last": d.isoformat() if d else None, "days_since": (today - d).days if d else None}

    def sources(key: str) -> list[dict]:
        """Every exercise that gave this head or muscle sets in the range, most first."""
        rows = sorted(t.sources.get(key, {}).items(), key=lambda kv: (-kv[1][0], kv[0].lower()))
        return [{"name": n, "sets": _r(v[0]), "role": "main" if v[1] >= muscles.PRIMARY else "helps", "easy_sets": v[2]}
                for n, v in rows]

    groups = []
    for g, gname, major in muscles.GROUPS:
        sets = t.group.get(g, 0.0)
        per_week = sets / weeks
        top = sorted(t.exercises.get(g, {}).items(), key=lambda kv: -kv[1])[:5]
        parts = []
        for m in muscles.CATALOGUE:
            if m.group != g or (m.parent and muscles.BY_KEY[m.parent].group == g):
                continue
            heads = [h for h in muscles.CHILDREN.get(m.key, []) if muscles.BY_KEY[h].group == g]
            total = t.muscle.get(m.key, 0.0) if heads else t.leaf.get(m.key, 0.0)
            parts.append({
                "key": m.key, "name": m.name, "anatomy": m.anatomy, "sets": _r(total), "per_week": _r(total / weeks),
                **last(m.key), "exercises": sources(m.key),
                "heads": [{"key": h, "name": muscles.BY_KEY[h].name, "anatomy": muscles.BY_KEY[h].anatomy,
                           "sets": _r(t.leaf.get(h, 0.0)), "per_week": _r(t.leaf.get(h, 0.0) / weeks), **last(h),
                           "exercises": sources(h)}
                          for h in heads],
            })
        status = muscles.status(per_week, bands[g])
        groups.append({
            "key": g, "name": gname, "major": major, "sets": _r(sets), "per_week": _r(per_week),
            "target": bands[g], "status": status, **last(g),
            "times_per_week": _r(t.hit_days(g) / weeks), "easy_sets": t.easy.get(g, 0),
            "weekly": weekly(g), "could_help": could_help(g) if status == "under" else [],
            "muscles": parts, "exercises": [{"name": n, "sets": _r(v)} for n, v in top],
        })

    def side(ref: str) -> float:
        if ref.startswith("cat:"):
            return by_cat.get(ref[4:], 0) / weeks
        if ref.startswith("m:"):
            return t.leaf.get(ref[2:], 0.0) / weeks
        return t.group.get(ref, 0.0) / weeks

    ratios = []
    for key, name, (a_name, a_ref), (b_name, b_ref) in muscles.RATIOS:
        a, b = side(a_ref), side(b_ref)
        if a + b < muscles.RATIO_MIN_SETS:
            state = "too_little"
        elif b == 0 or a / b > muscles.RATIO_LIMIT:
            state = "a_heavy"
        elif a == 0 or b / a > muscles.RATIO_LIMIT:
            state = "b_heavy"
        else:
            state = "balanced"
        ratios.append({"key": key, "name": name, "a": {"name": a_name, "per_week": _r(a)},
                       "b": {"name": b_name, "per_week": _r(b)}, "status": state})

    return {
        "days": days, "from": first.isoformat(), "to": today.isoformat(),
        "sessions": len(sessions), "strength_sets": sum(e[4] for e in strength), "easy_sets": easy_sets,
        "active_minutes": round(active_s / 60),
        "unset": [{"id": str(i), "name": v[0], "sets": v[1]} for i, v in unset.items()],
        "groups": groups, "ratios": ratios,
        # Every head and headless muscle, for the body map.
        "leaves": {k: {"per_week": _r(t.leaf.get(k, 0.0) / weeks), "group": muscles.BY_KEY[k].group}
                   for k in muscles.KEYS if k not in muscles.CHILDREN},
        "limits": {"ratio": muscles.RATIO_LIMIT, "primary": muscles.PRIMARY, "secondary": muscles.SECONDARY,
                   "easy_effort": muscles.EASY_EFFORT, "easy_factor": muscles.EASY_FACTOR, "hit_sets": muscles.HIT_SETS},
    }


class TargetIn(BaseModel):
    min: float = Field(ge=0, le=60)
    max: float = Field(ge=0, le=60)
    ignored: bool = False


class TargetsIn(BaseModel):
    targets: dict[str, TargetIn | None] = Field(description="By group; null resets that group to the default")


@router.put("/targets")
async def write_targets(body: TargetsIn, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    unknown = [g for g in body.targets if g not in muscles.GROUP_NAMES]
    if unknown:
        raise HTTPException(422, f"Unknown muscle group(s): {', '.join(unknown)}")
    prefs_row = await db.get(UserPreference, caller.id)
    if prefs_row is None:
        prefs_row = UserPreference(user_id=caller.id, ui_settings={}, agent_settings={})
        db.add(prefs_row)
    saved = dict((prefs_row.ui_settings or {}).get(SETTING) or {})
    for g, t in body.targets.items():
        if t is None:
            saved.pop(g, None)
        elif t.max < t.min:
            raise HTTPException(422, f"{muscles.GROUP_NAMES[g]}: the most can't be below the least")
        else:
            saved[g] = {"min": t.min, "max": t.max, "ignored": t.ignored}
    prefs_row.ui_settings = {**(prefs_row.ui_settings or {}), SETTING: saved}
    await db.commit()
    return {"targets": muscles.targets(prefs_row.ui_settings)}
