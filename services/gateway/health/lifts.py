"""How a workout compares with earlier ones, exercise by exercise: last time, best before, and
personal records. Weights in kg, distances in m, pace in seconds per km.

Estimated one-rep max uses Epley (weight × (1 + reps / 30)); it's only an estimate, and the least
reliable above about 12 reps.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models import HealthExercise, HealthSet, HealthWorkout, HealthWorkoutEntry


def _e1rm(weight: float | None, reps: int | None) -> float | None:
    if not weight or not reps:
        return None
    return weight if reps == 1 else weight * (1 + reps / 30)


def stats(kind: str, sets: list[dict], distance_m: float | None, duration_s: int | None) -> dict:
    if kind == "sport":
        return {"duration_s": duration_s}
    if kind == "cardio":
        pace = duration_s / (distance_m / 1000) if distance_m and duration_s else None
        return {"distance_m": distance_m, "duration_s": duration_s, "pace_s_per_km": round(pace, 1) if pace else None}
    warmups = sum(1 for s in sets if s.get("warmup"))
    work = [s for s in sets if not s.get("warmup")]  # warm-ups never count towards stats or records
    drops = [s for s in work if s.get("drop")]
    sets = [s for s in work if not s.get("drop")]  # a set and its drops are one set; drops add only to volume
    weights = [s["weight_kg"] for s in sets if s.get("weight_kg")]
    reps = [s["reps"] or 0 for s in sets]
    e1rms = [e for e in (_e1rm(s.get("weight_kg"), s.get("reps")) for s in sets) if e]
    return {
        "sets": len(sets),
        "warmup_sets": warmups,
        "drop_sets": len(drops),
        "reps": sum(reps),
        "top_weight_kg": max(weights) if weights else None,
        "best_set_reps": max(reps) if reps else None,
        "volume_kg": round(sum((s.get("weight_kg") or 0) * (s.get("reps") or 0) for s in work), 1),
        "e1rm_kg": round(max(e1rms), 1) if e1rms else None,
    }


def _pct(now: float | None, before: float | None) -> float | None:
    if not now or not before:
        return None
    return round((now - before) / before * 100, 1)


def compare(kind: str, now: dict, history: list[dict]) -> dict:
    """history: earlier sessions of this exercise, newest first, each {"date", **stats}."""
    if not history:
        return {"first_time": True, "last": None, "prs": [], "changes": {}}
    last = history[0]
    prs, changes = [], {}
    if kind == "sport":
        longest = max((h["duration_s"] for h in history if h.get("duration_s")), default=None)
        if now.get("duration_s") and longest and now["duration_s"] > longest:
            prs.append("duration")
        changes = {"duration_pct": _pct(now.get("duration_s"), last.get("duration_s"))}
    elif kind == "cardio":
        paces = [h["pace_s_per_km"] for h in history if h.get("pace_s_per_km")]
        dists = [h["distance_m"] for h in history if h.get("distance_m")]
        if now.get("pace_s_per_km") and paces and now["pace_s_per_km"] < min(paces):
            prs.append("pace")
        if now.get("distance_m") and dists and now["distance_m"] > max(dists):
            prs.append("distance")
        changes = {"pace_s_per_km": (round(now["pace_s_per_km"] - last["pace_s_per_km"], 1)
                                     if now.get("pace_s_per_km") and last.get("pace_s_per_km") else None),
                   "distance_pct": _pct(now.get("distance_m"), last.get("distance_m"))}
    else:
        def best(key):
            vals = [h[key] for h in history if h.get(key)]
            return max(vals) if vals else None
        for key, name in (("e1rm_kg", "e1rm"), ("top_weight_kg", "top_weight"), ("volume_kg", "volume")):
            b = best(key)
            if now.get(key) and b and now[key] > b + 1e-6:
                prs.append(name)
        if not now.get("top_weight_kg"):  # bodyweight: more reps is the record
            b = best("best_set_reps")
            if now.get("best_set_reps") and b and now["best_set_reps"] > b:
                prs.append("reps")
        changes = {"volume_pct": _pct(now.get("volume_kg"), last.get("volume_kg")),
                   "e1rm_pct": _pct(now.get("e1rm_kg"), last.get("e1rm_kg")),
                   "top_weight_kg": (round(now["top_weight_kg"] - last["top_weight_kg"], 2)
                                     if now.get("top_weight_kg") and last.get("top_weight_kg") else None),
                   "reps": (now.get("reps") or 0) - (last.get("reps") or 0)}
    return {"first_time": False, "last": last, "prs": prs, "changes": changes}


async def _sets(db: AsyncSession, entry_ids: list) -> dict:
    out: dict = {}
    if not entry_ids:
        return out
    for s in (await db.scalars(select(HealthSet).where(HealthSet.entry_id.in_(entry_ids)).order_by(HealthSet.position))).all():
        out.setdefault(s.entry_id, []).append({"reps": s.reps, "weight_kg": s.weight_kg, "effort": s.effort,
                                               "warmup": s.warmup, "drop": s.is_drop})
    return out


async def history(db: AsyncSession, user_id: uuid.UUID, exercise_ids: list, before, limit: int | None = None) -> dict:
    """Earlier sessions per exercise (newest first): {exercise_id: [{"date", "workout_id", "sets",
    "effort", "distance_m", "duration_s", "incline_pct"}]}. before: only workouts that started earlier (None: all)."""
    q = (select(HealthWorkoutEntry, HealthWorkout).join(HealthWorkout, HealthWorkout.id == HealthWorkoutEntry.workout_id)
         .where(HealthWorkout.user_id == user_id, HealthWorkoutEntry.exercise_id.in_(exercise_ids))
         .order_by(HealthWorkout.started_at.desc(), HealthWorkoutEntry.position))
    if before is not None:
        q = q.where(HealthWorkout.started_at < before)
    rows = (await db.execute(q)).all()
    sets = await _sets(db, [e.id for e, _ in rows])
    out: dict = {}
    for e, w in rows:
        lst = out.setdefault(e.exercise_id, [])
        if limit is not None and len(lst) >= limit:
            continue
        lst.append({"date": w.local_date.isoformat(), "workout_id": str(w.id), "sets": sets.get(e.id, []),
                    "effort": e.effort, "distance_m": e.distance_m, "duration_s": e.duration_s, "incline_pct": e.incline_pct})
    return out


async def analyse(db: AsyncSession, user_id: uuid.UUID, workout: HealthWorkout) -> dict:
    entries = (await db.execute(select(HealthWorkoutEntry, HealthExercise).join(
        HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .where(HealthWorkoutEntry.workout_id == workout.id).order_by(HealthWorkoutEntry.position))).all()
    sets = await _sets(db, [e.id for e, _ in entries])
    past = await history(db, user_id, [ex.id for _, ex in entries], workout.started_at)
    out, total_volume, prs, improved = [], 0.0, 0, 0
    for e, ex in entries:
        now = stats(ex.kind, sets.get(e.id, []), e.distance_m, e.duration_s)
        hist = [{"date": h["date"], **stats(ex.kind, h["sets"], h["distance_m"], h["duration_s"])}
                for h in past.get(ex.id, [])]
        cmp = compare(ex.kind, now, hist)
        total_volume += now.get("volume_kg") or 0
        prs += len(cmp["prs"])
        ch = cmp["changes"]
        if (ch.get("e1rm_pct") or 0) > 0 or (ch.get("volume_pct") or 0) > 0 or (ch.get("pace_s_per_km") or 0) < 0:
            improved += 1
        out.append({"exercise": ex.name, "exercise_id": str(ex.id), "kind": ex.kind, "category": ex.category,
                    "now": now, "sessions_before": len(hist), **cmp})
    return {"workout_id": str(workout.id), "date": workout.local_date.isoformat(),
            "duration_s": int((workout.ended_at - workout.started_at).total_seconds()) if workout.ended_at else None,
            "total_volume_kg": round(total_volume, 1), "prs": prs, "improved": improved, "entries": out}
