"""Ready-made to-do reminders (To-do → Reminders): a simple form over an ordinary routine, the same
way as health/reminders.py.

Each reminder is one routine (routines.preset = "todo:<key>", one per person): time triggers, to-do
conditions, one notify step to the owner. Only its owner sees it (api/routine_routes.py), and its run
history keeps the message unfilled ({todo:…} placeholders are private). Off = the routine is turned
off, so its times and wording are kept. A routine changed on the Routines page into something this
form can't show reads back as "custom" and is only replaced by an explicit reset.
"""
from scheduler.schema import RoutineSpec

PREFIX = "todo:"
PAUSED_KEY = "todo_reminders_paused"  # ui_settings: reminders turned off because the list was
MAX_TIMES = 3
PLACEHOLDERS = ("todo:frog", "todo:top3", "todo:due_today", "todo:open", "time")

REMINDERS = {
    "frog": {
        "title": "Today's frog",
        "about": "Each morning, the one thing to do first.",
        "times": ["07:30"], "days": None,
        "message": "Eat the frog: {todo:frog}",
        "conditions": [{"type": "todo", "measure": "frog_open", "op": "gt", "value": 0}],
        "url": "/#todo",
    },
    "due": {
        "title": "Due today",
        "about": "In the afternoon, if anything due today or overdue is still open.",
        "times": ["16:00"], "days": None,
        "message": "Still due: {todo:due_today}",
        "conditions": [{"type": "todo", "measure": "due_today", "op": "gt", "value": 0}],
        "url": "/#todo",
    },
    "plan": {
        "title": "Plan tomorrow",
        "about": "In the evening, if you haven't picked tomorrow's frog yet.",
        "times": ["20:30"], "days": ["sun", "mon", "tue", "wed", "thu"],
        "message": "Pick tomorrow's frog. Top of your list: {todo:top3}",
        "conditions": [{"type": "todo", "measure": "open", "op": "gt", "value": 0},
                       {"type": "todo", "measure": "tomorrow_frog", "op": "eq", "value": 0}],
        "url": "/#todo/plan",
    },
}


def preset(key: str) -> str:
    return PREFIX + key


def defaults(key: str) -> dict:
    r = REMINDERS[key]
    return {"times": list(r["times"]), "days": r["days"], "message": r["message"]}


def build(key: str, settings: dict, enabled: bool) -> RoutineSpec:
    """The routine for these settings; raises ValueError (pydantic's) if they aren't valid."""
    r = REMINDERS[key]
    times = sorted(set(settings["times"]))
    if not 1 <= len(times) <= MAX_TIMES:
        raise ValueError(f"pick between 1 and {MAX_TIMES} times")
    days = settings.get("days") or None
    return RoutineSpec.model_validate({
        "name": f"To-do: {r['title']}",
        "description": "Made in To-do → Reminders.",
        "enabled": enabled,
        "mode": "single",
        "grace_minutes": 30,
        "triggers": [{"id": f"t{i + 1}", "type": "time", "at": t, "days": days} for i, t in enumerate(times)],
        "conditions": r["conditions"],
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
