"""Live values in notification text: "Freezer is {Freezer sensor.temperature}".

Placeholders, in a notify action's title or message:
  {<device>.<property>}  the device's latest reading, formatted for the reader (temperature in their unit)
  {trigger}              what fired the run: a device reading, "occupied"/"empty", or "Aidan came home"
  {room:<room>}          "occupied" / "empty"
  {time}                 the time it's sent, in the home's timezone
  {health:open_tasks}    the owner's daily tasks still open ("journal and check-in"); owner only
  {health:workouts}      the owner's workouts this week ("1 of 3", or "1" with no goal); owner only
  {health:cardio}        the owner's cardio minutes this week ("92 of 150"); owner only
  {health:recap}         the owner's weekly recap in one line (health/recap.py), their lines and units; owner only
  {calendar:birthdays}   whose birthday it is today in the owner's calendar ("Mom (57) and Sam"); owner only
  {todo:frog}            today's frog from the owner's to-do list (todos/store.py); owner only
  {todo:top3}            the owner's top three open to-dos; owner only
  {todo:due_today}       the owner's open to-dos due today or overdue; owner only
  {todo:open}            how many to-dos the owner has open; owner only

{health:…}, {calendar:…} and {todo:…} values are private: the notify step sends them only to the owner and keeps the unfilled
text in the run history (admins can see any routine's runs).

Stored with IDs ({0x00158d….temperature}, {room:<uuid>}) so renaming a device or room doesn't break
the message; the routine API shows and accepts names (to_ids / to_names). A value that can't be read
renders as "?" and is reported, so the notification still goes out.
"""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from shared.database.core import AsyncSessionLocal
from shared.database.models import UserPreference
from core.rooms import all_rooms

TOKEN = re.compile(r"\{([^{}]+)\}")
ROOM = "room:"
HEALTH = "health:"
HEALTH_TOKENS = ("open_tasks", "workouts", "recap", "cardio")
CALENDAR = "calendar:"
CALENDAR_TOKENS = ("birthdays",)
TODO = "todo:"
TODO_TOKENS = ("frog", "top3", "due_today", "open")
MISSING = "?"

TempUnit = str  # "F" | "C"

# Readable words for common binary readings (Z2M: contact true = closed).
_BOOL_WORDS = {
    "contact": ("closed", "open"), "occupancy": ("occupied", "clear"), "presence": ("present", "clear"),
    "water_leak": ("leak", "dry"), "smoke": ("smoke", "clear"), "tamper": ("tampered", "ok"),
    "battery_low": ("low", "ok"), "vibration": ("vibrating", "still"),
}


def has_tokens(text: str | None) -> bool:
    return bool(text and TOKEN.search(text))


def has_health(text: str | None) -> bool:
    return any(m.group(1).strip().lower().startswith(HEALTH) for m in TOKEN.finditer(text or ""))


def has_calendar(text: str | None) -> bool:
    return any(m.group(1).strip().lower().startswith(CALENDAR) for m in TOKEN.finditer(text or ""))


def has_todo(text: str | None) -> bool:
    return any(m.group(1).strip().lower().startswith(TODO) for m in TOKEN.finditer(text or ""))


def has_private(text: str | None) -> bool:
    """Placeholders that read the owner's own data: sent only to the owner, never kept filled in."""
    return has_health(text) or has_calendar(text) or has_todo(text)


def join_names(names: list[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _split(body: str) -> tuple[str, str] | None:
    """'Freezer sensor.temperature' -> ('Freezer sensor', 'temperature'); the last dot splits."""
    dev, dot, prop = body.strip().rpartition(".")
    return (dev.strip(), prop.strip()) if dot and dev.strip() and prop.strip() else None


async def name_maps(redis) -> tuple[dict, dict]:
    """({ieee: friendly_name}, {room_id: name}) for translating placeholders."""
    devices = {}
    for ieee, raw in (await redis.hgetall("gateway:digital_twin")).items():
        try:
            devices[ieee] = json.loads(raw).get("friendly_name") or ieee
        except (ValueError, AttributeError):
            continue
    rooms = {rid: r.get("name") or rid for rid, r in (await all_rooms(redis)).items()}
    return devices, rooms


def to_ids(text: str | None, devices: dict, rooms: dict) -> tuple[str | None, list[str]]:
    """Names -> IDs. Returns the text and the placeholders that don't match anything (left as typed)."""
    if not text:
        return text, []
    dev_by_name = {n.lower(): i for i, n in devices.items()}
    room_by_name = {n.lower(): i for i, n in rooms.items()}
    problems: list[str] = []

    def sub(m: re.Match) -> str:
        body = m.group(1).strip()
        low = body.lower()
        if low in ("trigger", "time"):
            return "{" + low + "}"
        if low.startswith(HEALTH):
            what = low[len(HEALTH):].strip()
            if what in HEALTH_TOKENS:
                return "{" + HEALTH + what + "}"
            problems.append(f"{{{body}}}: use {{health:open_tasks}}, {{health:workouts}}, {{health:cardio}} or {{health:recap}}")
            return m.group(0)
        if low.startswith(CALENDAR):
            what = low[len(CALENDAR):].strip()
            if what in CALENDAR_TOKENS:
                return "{" + CALENDAR + what + "}"
            problems.append(f"{{{body}}}: use {{calendar:birthdays}}")
            return m.group(0)
        if low.startswith(TODO):
            what = low[len(TODO):].strip()
            if what in TODO_TOKENS:
                return "{" + TODO + what + "}"
            problems.append(f"{{{body}}}: use {{todo:frog}}, {{todo:top3}}, {{todo:due_today}} or {{todo:open}}")
            return m.group(0)
        if low.startswith(ROOM):
            room = body[len(ROOM):].strip()
            if room in rooms:
                return m.group(0)
            if room.lower() in room_by_name:
                return "{" + ROOM + room_by_name[room.lower()] + "}"
            problems.append(f"{{{body}}}: no room called '{room}'")
            return m.group(0)
        parts = _split(body)
        if parts is None:
            problems.append(f"{{{body}}}: use {{device name.reading}}, {{room:name}}, {{health:open_tasks}}, {{trigger}} or {{time}}")
            return m.group(0)
        dev, prop = parts
        if dev in devices:
            return "{" + f"{dev}.{prop}" + "}"
        if dev.lower() in dev_by_name:
            return "{" + f"{dev_by_name[dev.lower()]}.{prop}" + "}"
        problems.append(f"{{{body}}}: no device called '{dev}'")
        return m.group(0)

    return TOKEN.sub(sub, text), problems


def to_names(text: str | None, devices: dict, rooms: dict) -> str | None:
    """IDs -> names, for showing a stored message. Unknown IDs are left alone."""
    if not text:
        return text

    def sub(m: re.Match) -> str:
        body = m.group(1)
        if body.startswith(ROOM) and body[len(ROOM):] in rooms:
            return "{" + ROOM + rooms[body[len(ROOM):]] + "}"
        parts = _split(body)
        if parts and parts[0] in devices:
            return "{" + f"{devices[parts[0]]}.{parts[1]}" + "}"
        return m.group(0)

    return TOKEN.sub(sub, text)


def device_refs(text: str | None) -> set[str]:
    """IEEE addresses that stored-form placeholders read ({0x….temperature})."""
    out = set()
    for m in TOKEN.finditer(text or ""):
        parts = _split(m.group(1))
        if parts and parts[0].startswith("0x"):
            out.add(parts[0])
    return out


def room_refs(text: str | None) -> set[str]:
    """Room ids that stored-form {room:<id>} placeholders read."""
    return {m.group(1)[len(ROOM):] for m in TOKEN.finditer(text or "") if m.group(1).startswith(ROOM)}


def check_readings(text: str | None, twin: dict) -> list[str]:
    """Stored-form placeholders whose device hasn't reported that reading (for save warnings)."""
    out = []
    for m in TOKEN.finditer(text or ""):
        parts = _split(m.group(1))
        if parts and parts[0] in twin and parts[1] not in twin[parts[0]]:
            name = twin[parts[0]].get("friendly_name", parts[0])
            out.append(f"{{{name}.{parts[1]}}}: {name} hasn't reported '{parts[1]}'")
    return out


# ------------------------------------------------------------------ formatting

def _num(v: float, places: int = 1) -> str:
    r = round(float(v), places)
    return str(int(r)) if r == int(r) else str(r)


def format_value(value, prop: str, unit: str | None, temp_unit: TempUnit) -> str:
    if value is None:
        return MISSING
    if isinstance(value, bool):
        on, off = _BOOL_WORDS.get(prop, ("yes", "no"))
        return on if value else off
    if isinstance(value, (int, float)):
        if unit == "°C" or (unit is None and prop in ("temperature", "local_temperature", "device_temperature")):
            if temp_unit == "F":
                return f"{_num(value * 9 / 5 + 32)}°F"
            return f"{_num(value)}°C"
        if unit == "%":
            return f"{_num(value)}%"
        return f"{_num(value)} {unit}" if unit else _num(value, 2)
    if isinstance(value, str):
        return value.lower() if value in ("ON", "OFF") else value
    return MISSING


async def temp_units(user_ids) -> dict[str, TempUnit]:
    """Each user's temperature unit (Settings → Account), default °F."""
    ids = [u for u in user_ids]
    if not ids:
        return {}
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(select(UserPreference.user_id, UserPreference.ui_settings)
                                .where(UserPreference.user_id.in_(ids)))).all()
    found = {str(uid): ("C" if (ui or {}).get("temperature_unit") == "C" else "F") for uid, ui in rows}
    return {str(u): found.get(str(u), "F") for u in ids}


class Renderer:
    """Renders placeholders against live state. Readings are fetched once per run step and reused
    for each recipient's unit."""

    def __init__(self, redis, tz: ZoneInfo, trigger: dict | None, owner_id=None):
        self.redis = redis
        self.tz = tz
        self.trigger = trigger or {}
        self.owner_id = owner_id
        self._health: dict | None = None
        self._calendar: dict | None = None
        self._todo: dict | None = None
        self._twin: dict | None = None
        self._exposes: dict | None = None
        self._rooms: dict | None = None
        self.missing: list[str] = []

    async def _load(self):
        if self._twin is None:
            self._twin = {k: json.loads(v) for k, v in (await self.redis.hgetall("gateway:digital_twin")).items()}
            raw = await self.redis.get("gateway:device_exposes")
            self._exposes = json.loads(raw) if raw else {}
            self._rooms = await all_rooms(self.redis)

    def _unit(self, ieee: str | None, prop: str) -> str | None:
        for p in (self._exposes or {}).get(ieee or "", []):
            if p.get("property") == prop:
                return p.get("unit")
        return None

    def _trigger_text(self, temp_unit: TempUnit) -> str | None:
        t = self.trigger
        if "presence" in t:
            return str(t["presence"])
        if "room" in t:
            return "occupied" if t.get("occupied") else "empty"
        if "attribute" in t:
            ieee = next((i for i, s in (self._twin or {}).items() if s.get("friendly_name") == t.get("device")), None)
            return format_value(t.get("value"), t["attribute"], self._unit(ieee, t["attribute"]), temp_unit)
        return None

    async def _load_health(self) -> dict:
        """The owner's {health:…} values, read once. Empty when health is off (they show as "?")."""
        if self._health is None:
            self._health = {}
            if self.owner_id is not None:
                import uuid
                from health import tasks
                from health.store import get_profile, goals_of, measure
                owner = uuid.UUID(str(self.owner_id))
                async with AsyncSessionLocal() as db:
                    p = await get_profile(db, owner)
                    if p is not None and p.enabled:
                        now = datetime.now(self.tz)
                        self._health["open_tasks"] = tasks.describe_open(await tasks.open_today(db, owner, p, self.tz, now))
                        done = int(await measure(db, owner, "workouts_this_week", now, self.tz))
                        goal = goals_of(p).get("workouts_per_week")
                        self._health["workouts"] = f"{done} of {int(goal)}" if goal else str(done)
                        mins = int(await measure(db, owner, "cardio_minutes_this_week", now, self.tz))
                        cgoal = goals_of(p).get("cardio_minutes")
                        self._health["cardio"] = f"{mins} of {int(cgoal)}" if cgoal else str(mins)
                        from health import recap
                        self._health["recap"] = (await recap.for_owner(db, owner, self.tz, now))[1]
        return self._health

    async def _load_calendar(self) -> dict:
        """The owner's {calendar:…} values, read once. Empty when their calendar is off or doesn't
        answer (they show as "?")."""
        if self._calendar is None:
            self._calendar = {}
            if self.owner_id is not None:
                from datetime import time, timedelta
                from calendars import events, radicale
                from scheduler.calendar_watch import calendar_on
                if await calendar_on(self.owner_id):
                    start = datetime.combine(datetime.now(self.tz).date(), time.min, self.tz)
                    try:
                        found = await events.list_events(str(self.owner_id), self.tz, start,
                                                         start + timedelta(days=1), calendar=events.BIRTHDAYS)
                    except (events.CalendarError, radicale.Unavailable):
                        return self._calendar
                    names = []
                    for item in found:
                        if not item.get("all_day"):
                            continue
                        name = re.sub(r"[’']s birthday$", "", item.get("title", "").strip(), flags=re.I) or "someone"
                        names.append(f"{name} ({item['turns']})" if item.get("turns") else name)
                    self._calendar["birthdays"] = join_names(names) if names else "nobody"
        return self._calendar

    async def _load_todo(self) -> dict:
        """The owner's {todo:…} values, read once (todos/store.py)."""
        if self._todo is None:
            self._todo = {}
            if self.owner_id is not None:
                import uuid
                from todos.store import enabled, placeholders
                owner = uuid.UUID(str(self.owner_id))
                async with AsyncSessionLocal() as db:
                    if await enabled(db, owner):
                        self._todo = await placeholders(db, owner, datetime.now(self.tz), self.tz)
        return self._todo

    async def render(self, text: str | None, temp_unit: TempUnit) -> str | None:
        if not has_tokens(text):
            return text
        await self._load()
        health = await self._load_health() if has_health(text) else {}
        calendar = await self._load_calendar() if has_calendar(text) else {}
        todo = await self._load_todo() if has_todo(text) else {}

        def sub(m: re.Match) -> str:
            body = m.group(1).strip()
            if body == "time":
                return datetime.now(self.tz).strftime("%I:%M %p").lstrip("0")
            if body == "trigger":
                out = self._trigger_text(temp_unit)
                return self._miss("{trigger}: this run wasn't started by a device, room or presence change") if out is None else out
            if body.lower().startswith(HEALTH):
                what = body[len(HEALTH):].strip().lower()
                if what not in HEALTH_TOKENS:
                    return self._miss(f"{{{body}}}: not a health placeholder")
                if what not in health:
                    return self._miss(f"{{{body}}}: health is off for the routine's owner")
                return health[what]
            if body.lower().startswith(CALENDAR):
                what = body[len(CALENDAR):].strip().lower()
                if what not in CALENDAR_TOKENS:
                    return self._miss(f"{{{body}}}: not a calendar placeholder")
                if what not in calendar:
                    return self._miss(f"{{{body}}}: the routine owner's calendar is off or didn't answer")
                return calendar[what]
            if body.lower().startswith(TODO):
                what = body[len(TODO):].strip().lower()
                if what not in TODO_TOKENS:
                    return self._miss(f"{{{body}}}: not a to-do placeholder")
                if what not in todo:
                    return self._miss(f"{{{body}}}: the routine has no owner, or their to-do list is off")
                return todo[what]
            if body.startswith(ROOM):
                room = self._rooms.get(body[len(ROOM):])
                if room is None:
                    return self._miss(f"{{{body}}}: that room no longer exists")
                if room.get("occupied") is None:
                    return self._miss(f"{{{body}}}: {room.get('name')} has no presence or motion sensor")
                return "occupied" if room["occupied"] else "empty"
            parts = _split(body)
            if parts is None:
                return self._miss(f"{{{body}}}: not a placeholder this hub understands")
            dev, prop = parts
            state = self._twin.get(dev)
            if state is None:  # a name typed straight into the stored JSON still works
                state = next((s for s in self._twin.values() if str(s.get("friendly_name", "")).lower() == dev.lower()), None)
            if state is None:
                return self._miss(f"{{{body}}}: device not found")
            if state.get(prop) is None:
                return self._miss(f"{{{state.get('friendly_name', dev)}.{prop}}}: no reading yet")
            return format_value(state[prop], prop, self._unit(state.get("ieee_address", dev), prop), temp_unit)

        return TOKEN.sub(sub, text)

    def _miss(self, why: str) -> str:
        if why not in self.missing:
            self.missing.append(why)
        return MISSING
