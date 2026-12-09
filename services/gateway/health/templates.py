"""Each person's saved workouts (health_profiles.workout_templates; null = none): a name and a list of
exercises, each with how many set rows to start with. No weights or reps: the logger shows the last
session's numbers for each exercise. There are no built-in ones.

A template is {"id", "name", "exercises": [{"exercise_id", "sets", "superset_next"?}]}; superset_next
links an exercise to the one after it. An exercise that was deleted since is dropped when the list is
read (and a link to it with it).
"""
import re
import uuid

MAX_TEMPLATES = 30
MAX_EXERCISES = 30


def of(profile, known: set[str] | None = None) -> list[dict]:
    """The saved list; with `known` (exercise ids as strings), exercises no longer there are dropped."""
    raw = profile.workout_templates if profile is not None and profile.workout_templates else []
    out = []
    for t in raw:
        ex = [dict(e) for e in t.get("exercises", []) if known is None or e.get("exercise_id") in known]
        if ex and ex[-1].get("superset_next"):
            ex[-1]["superset_next"] = False
        out.append({"id": t["id"], "name": t["name"], "exercises": ex})
    return out


def check(templates: list[dict], known: set[str]) -> list[dict]:
    """A cleaned copy, or ValueError saying what's wrong. known: the person's exercise ids."""
    if len(templates) > MAX_TEMPLATES:
        raise ValueError(f"at most {MAX_TEMPLATES} saved workouts")
    out, ids, names = [], set(), set()
    for t in templates:
        name = str(t.get("name") or "").strip()
        if not 1 <= len(name) <= 40:
            raise ValueError("a saved workout needs a name (up to 40 characters)")
        if name.lower() in names:
            raise ValueError(f"{name!r} is saved twice")
        exercises = t.get("exercises") or []
        if len(exercises) > MAX_EXERCISES:  # empty is allowed: its exercises may have been deleted since
            raise ValueError(f"{name}: at most {MAX_EXERCISES} exercises")
        clean = []
        for e in exercises:
            eid = str(e.get("exercise_id") or "")
            if eid not in known:
                raise ValueError(f"{name}: an exercise isn't in your list")
            sets = e.get("sets")
            sets = 3 if sets is None else int(sets)
            if not 0 <= sets <= 20:
                raise ValueError(f"{name}: sets must be between 0 and 20")
            clean.append({"exercise_id": eid, "sets": sets, **({"superset_next": True} if e.get("superset_next") else {})})
        if clean and clean[-1].get("superset_next"):
            del clean[-1]["superset_next"]
        tid = str(t.get("id") or "")
        if not re.fullmatch(r"[a-z0-9-]{1,40}", tid) or tid in ids:
            tid = uuid.uuid4().hex[:12]
        ids.add(tid)
        names.add(name.lower())
        out.append({"id": tid, "name": name, "exercises": clean})
    return out
