"""Ready-made health reminders (Health → Settings → Reminders): a simple form over an ordinary routine.

Each reminder is one routine (routines.preset = "health:<key>", one per person): time triggers, one
health condition, one notify step to the owner. The routine is shown only to its owner (not even
admins; api/routine_routes.py) and its run history keeps the message unfilled (scheduler/actions.py).

Off = the routine is turned off, so its times and wording are kept. A routine changed on the
Routines page into something this form can't show reads back as "custom" and is never overwritten
without an explicit reset.
"""
from scheduler.schema import RoutineSpec

PREFIX = "health:"
MAX_TIMES = 3

# key: what it is, its defaults, and the health condition it sends on
REMINDERS = {
    "tasks": {
        "title": "Today's tasks",
        "about": "If anything on Today is still open, with what's left.",
        "times": ["21:00"], "days": None,
        "message": "Still open: {health:open_tasks}",
        "condition": {"type": "health", "measure": "open_tasks_today", "op": "gt", "value": 0},
    },
    "workouts": {
        "title": "Workouts",
        "about": "If you're behind your weekly workout goal.",
        "times": ["18:00"], "days": ["wed", "sat"],
        "message": "{health:workouts} workouts so far this week.",
        "condition": {"type": "health", "measure": "workouts_this_week", "op": "lt", "value": None},
        "needs_goal": "workouts_per_week",
    },
    "cardio": {
        "title": "Cardio",
        "about": "If you're short of your weekly cardio minutes.",
        "times": ["18:00"], "days": ["thu", "sat"],
        "message": "{health:cardio} cardio minutes so far this week.",
        "condition": {"type": "health", "measure": "cardio_minutes_this_week", "op": "lt", "value": None},
        "needs_goal": "cardio_minutes",
    },
    "fitness_test": {
        "title": "Fitness test",
        "about": "On the morning of the week your next fitness test is due (every 4 weeks), and while it's overdue.",
        "times": ["08:00"], "days": ["mon"],
        "message": "Your fitness test is due this week.",
        "condition": {"type": "health", "measure": "fitness_test_due", "op": "gt", "value": 0},
        "url": "/#health/workouts/test",
    },
    "weigh_in": {
        "title": "Weigh-in",
        "about": "If you haven't weighed in today.",
        "times": ["08:00"], "days": ["mon", "tue", "wed", "thu", "fri"],
        "message": "Time to step on the scale.",
        "condition": {"type": "health", "measure": "weighins_today", "op": "eq", "value": 0},
    },
    "recap": {
        "title": "Weekly recap",
        "about": "Your week in one line; tap it for the full recap.",
        "times": ["19:00"], "days": ["sun"],
        "message": "{health:recap}",
        "condition": {"type": "health", "measure": "recap_has_data", "op": "gt", "value": 0},
        "url": "/#health/recap",
    },
}


def preset(key: str) -> str:
    return PREFIX + key


def defaults(key: str) -> dict:
    r = REMINDERS[key]
    return {"times": list(r["times"]), "days": r["days"], "message": r["message"]}


def needs(key: str, goals: dict) -> str | None:
    """Why it can't be turned on yet, or None."""
    goal = REMINDERS[key].get("needs_goal")
    if goal and not goals.get(goal):
        return "Set a cardio-minutes goal first." if goal == "cardio_minutes" else "Set a workouts-per-week goal first."
    return None


def build(key: str, settings: dict, enabled: bool) -> RoutineSpec:
    """The routine for these settings; raises ValueError (pydantic's) if they aren't valid."""
    r = REMINDERS[key]
    times = sorted(set(settings["times"]))
    if not 1 <= len(times) <= MAX_TIMES:
        raise ValueError(f"pick between 1 and {MAX_TIMES} times")
    days = settings.get("days") or None
    return RoutineSpec.model_validate({
        "name": f"Health: {r['title']}",
        "description": "Made in Health → Settings → Reminders.",
        "enabled": enabled,
        "mode": "single",
        "grace_minutes": 30,
        "triggers": [{"id": f"t{i + 1}", "type": "time", "at": t, "days": days} for i, t in enumerate(times)],
        "conditions": [r["condition"]],
        "actions": [{"id": "notify", "type": "notify", "title": r["title"],
                     "message": (settings.get("message") or "").strip() or r["message"], "to": "owner",
                     "url": r.get("url")}],
    })


def _shape(spec: RoutineSpec) -> dict:
    """What has to match for the simple form to show a routine (not its name or ids)."""
    d = spec.model_dump(mode="json")
    return {"mode": d["mode"], "delete_when_done": d["delete_when_done"],
            "triggers": [{k: v for k, v in t.items() if k != "id"} for t in d["triggers"]],
            "conditions": d["conditions"],
            "actions": [{k: v for k, v in a.items() if k != "id"} for a in d["actions"]]}


def read(key: str, routine) -> dict | None:
    """The simple settings of this reminder's routine, or None if it was changed into something the
    form can't show."""
    try:
        triggers = routine.triggers or []
        actions = routine.actions or []
        if not triggers or any(t.get("type") != "time" or t.get("date") for t in triggers) or len(actions) != 1:
            return None
        days = {tuple(t.get("days") or ()) for t in triggers}
        if len(days) != 1:
            return None
        settings = {"times": sorted({t["at"] for t in triggers}), "days": list(days.pop()) or None,
                    "message": actions[0].get("message") or ""}
        spec = RoutineSpec.model_validate({"name": routine.name, "mode": routine.mode,
                                           "delete_when_done": routine.delete_when_done, "triggers": triggers,
                                           "conditions": routine.conditions or [], "actions": actions})
        return settings if _shape(spec) == _shape(build(key, settings, True)) else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


PAUSED_KEY = "health_reminders_paused"  # ui_settings: reminders turned off because health was


async def pause(db, sched, user_id, health_on: bool, prefix: str = PREFIX, paused_key: str = PAUSED_KEY) -> None:
    """Turning health off turns this person's reminders off (instead of a skipped run every day);
    turning it back on restores the ones that were on. Commits. The to-do list uses it too, with its
    own prefix and key (api/todo_routes.py)."""
    from sqlalchemy import select
    from shared.database.models import Routine, UserPreference
    rows = (await db.scalars(select(Routine).where(Routine.owner_user_id == user_id,
                                                   Routine.preset.startswith(prefix)))).all()
    prefs = await db.get(UserPreference, user_id)
    if prefs is None:
        prefs = UserPreference(user_id=user_id, ui_settings={}, agent_settings={})
        db.add(prefs)
    ui = dict(prefs.ui_settings or {})
    changed = []
    if health_on:
        paused = set(ui.pop(paused_key, None) or [])
        for r in rows:
            if r.preset in paused and not r.enabled:
                r.enabled = True
                changed.append(r.id)
    else:
        on = [r for r in rows if r.enabled]
        for r in on:
            r.enabled = False
            changed.append(r.id)
        if on:
            ui[paused_key] = sorted({*(ui.get(paused_key) or []), *(r.preset for r in on)})
    prefs.ui_settings = ui
    await db.commit()
    for rid in changed:
        await sched.reload(rid)


async def delete_all(db, sched, user_id) -> None:
    """Delete this person's reminders (with their health data). Commits."""
    from sqlalchemy import select
    from shared.database.models import Routine
    rows = (await db.scalars(select(Routine).where(Routine.owner_user_id == user_id,
                                                   Routine.preset.startswith(PREFIX)))).all()
    for r in rows:
        await db.delete(r)
    await db.commit()
    for r in rows:
        await sched.reload(r.id)
