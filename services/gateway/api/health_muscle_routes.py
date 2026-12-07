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


def _r(x: float) -> float:
    return round(x, 1)


@router.get("")
async def read_muscles(request: Request, days: int = Query(7, ge=1, le=365), caller: Caller = Depends(reader),
                       db: AsyncSession = Depends(get_db)):
    tz = request.app.state.scheduler.tz
    today = local_day(utcnow(), tz)
    first = today - timedelta(days=days - 1)
    start, _ = day_bounds(first, tz)
    _, end = day_bounds(today, tz)
    await _exercises(db, caller.id)  # converts lists stored with the old muscle names
    await db.commit()

    sets_per_entry = (select(HealthSet.entry_id, func.count().label("n"))
                      .where(HealthSet.reps > 0).group_by(HealthSet.entry_id).subquery())
    rows = (await db.execute(
        select(HealthWorkout.started_at, HealthExercise.name, HealthExercise.kind, HealthExercise.category,
               HealthExercise.primary_muscles, HealthExercise.secondary_muscles,
               func.coalesce(sets_per_entry.c.n, 0), HealthWorkoutEntry.duration_s)
        .join(HealthWorkoutEntry, HealthWorkoutEntry.workout_id == HealthWorkout.id)
        .join(HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .outerjoin(sets_per_entry, sets_per_entry.c.entry_id == HealthWorkoutEntry.id)
        .where(HealthWorkout.user_id == caller.id, HealthWorkout.started_at >= start, HealthWorkout.started_at < end)
    )).all()

    strength, active_s, by_cat, sessions = [], 0, {}, set()
    for started, name, kind, cat, pm, sm, n, dur in rows:
        day = local_day(started, tz)
        if kind == "strength":
            if n:
                strength.append((day, name, muscles.from_legacy(pm), muscles.from_legacy(sm), int(n)))
                by_cat[cat or "full_body"] = by_cat.get(cat or "full_body", 0) + int(n)
                sessions.add(day)
        elif dur:
            active_s += dur
    t = muscles.tally(strength)
    weeks = days / 7
    bands = muscles.targets(await prefs(db, caller.id))

    def last(key: str):
        d = t.last.get(key)
        return {"last": d.isoformat() if d else None, "days_since": (today - d).days if d else None}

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
                **last(m.key),
                "heads": [{"key": h, "name": muscles.BY_KEY[h].name, "anatomy": muscles.BY_KEY[h].anatomy,
                           "sets": _r(t.leaf.get(h, 0.0)), "per_week": _r(t.leaf.get(h, 0.0) / weeks), **last(h)}
                          for h in heads],
            })
        groups.append({
            "key": g, "name": gname, "major": major, "sets": _r(sets), "per_week": _r(per_week),
            "target": bands[g], "status": muscles.status(per_week, bands[g]), **last(g),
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
        "sessions": len(sessions), "strength_sets": sum(e[4] for e in strength), "active_minutes": round(active_s / 60),
        "groups": groups, "ratios": ratios,
        # Every head and headless muscle, for the body map.
        "leaves": {k: {"per_week": _r(t.leaf.get(k, 0.0) / weeks), "group": muscles.BY_KEY[k].group}
                   for k in muscles.KEYS if k not in muscles.CHILDREN},
        "limits": {"ratio": muscles.RATIO_LIMIT, "primary": muscles.PRIMARY, "secondary": muscles.SECONDARY},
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
