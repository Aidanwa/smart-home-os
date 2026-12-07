"""Value comparisons, the re-arm (hysteresis) rule, and condition checks."""
import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from core.mqtt_bus import AsyncMqttBus
from core import presence
from core.presence import PRESENCE_PREFIX
from core.rooms import ROOM_PREFIX, room_state
from scheduler.schema import (DAYS, HEALTH_GOALS, AnyCondition, CalendarCondition, DaysCondition, DeviceCondition,
                              HealthCondition, HolidayCondition, PresenceCondition, RoomCondition, SunCondition,
                              TodoCondition,
                              TimeWindowCondition)
from scheduler.timing import Location, local_hhmm, sun_is_up


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compare(op: str, actual, expected) -> bool:
    if op in ("eq", "ne"):
        if _is_number(actual) and _is_number(expected):
            same = float(actual) == float(expected)
        elif isinstance(actual, str) and isinstance(expected, str):
            same = actual.lower() == expected.lower()
        else:
            same = actual == expected
        return same if op == "eq" else not same
    if not (_is_number(actual) and _is_number(expected)):
        return False
    return {"gt": actual > expected, "gte": actual >= expected,
            "lt": actual < expected, "lte": actual <= expected}[op]


def released(op: str, actual, threshold, rearm: float | None) -> bool:
    """Has the value moved back far enough for a matched trigger to re-arm?
    'gt 65, rearm 3' releases at 62 or below; with no margin, as soon as it stops matching."""
    m = rearm or 0
    if op in ("gt", "gte"):
        return not compare(op, actual, threshold - m)
    if op in ("lt", "lte"):
        return not compare(op, actual, threshold + m)
    return not compare(op, actual, threshold)


async def device_reading(bus: AsyncMqttBus, ieee: str) -> dict | None:
    """A device's latest state; for the pseudo-device "room:<id>", {"occupied", "friendly_name"}
    (what room triggers watch)."""
    if ieee.startswith(PRESENCE_PREFIX):
        return await presence.reading(bus.redis, ieee)
    if ieee.startswith(ROOM_PREFIX):
        room = await room_state(bus.redis, ieee[len(ROOM_PREFIX):])
        if room is None or room.get("occupied") is None:
            return None
        return {"occupied": room["occupied"], "friendly_name": room["name"], "since": room.get("since")}
    raw = await bus.redis.hget("gateway:digital_twin", ieee)
    return json.loads(raw) if raw else None


def _minutes(seconds: float) -> str:
    m = round(seconds / 60)
    return f"{m} min" if m < 120 else f"{m / 60:.1f} h"


async def failing_condition(conditions: list, bus: AsyncMqttBus, now: datetime, tz: ZoneInfo, loc: Location,
                            owner_id=None) -> str | None:
    """None if every condition passes, else a readable reason for the first one that doesn't.
    owner_id: the routine's owner, whose own data health conditions read."""
    for i, c in enumerate(conditions, 1):
        reason = await _check(c, bus, now, tz, loc, owner_id)
        if reason:
            return f"Condition {i} not met: {reason}"
    return None


async def _check(c, bus, now, tz, loc, owner_id=None) -> str | None:
    if isinstance(c, AnyCondition):
        reasons = []
        for sub in c.conditions:
            reason = await _check(sub, bus, now, tz, loc, owner_id)
            if reason is None:
                return None
            reasons.append(reason)
        return "none of these were true: " + "; ".join(reasons)
    if isinstance(c, TimeWindowCondition):
        t = local_hhmm(now, tz)
        inside = c.after <= t < c.before if c.after < c.before else (t >= c.after or t < c.before)
        return None if inside else f"it's {t}, outside {c.after}–{c.before}"
    if isinstance(c, DaysCondition):
        today = DAYS[now.astimezone(tz).weekday()]
        return None if today in c.days else f"today is {today}"
    if isinstance(c, SunCondition):
        up = sun_is_up(now, tz, loc)
        if up is None:
            return "no sun times (is the home location set?)"
        return None if (up == (c.state == "up")) else f"the sun is {'up' if up else 'down'}"
    if isinstance(c, DeviceCondition):
        state = await device_reading(bus, c.device)
        if state is None:
            return f"device {c.device} isn't on the network"
        name = state.get("friendly_name", c.device)
        if c.attribute not in state:
            return f"{name} hasn't reported {c.attribute}"
        actual = state[c.attribute]
        return None if compare(c.op, actual, c.value) else f"{name} {c.attribute} is {actual}"
    if isinstance(c, RoomCondition):
        room = await room_state(bus.redis, str(c.room))
        if room is None:
            return "that room no longer exists"
        if room.get("occupied") is None:
            return f"{room['name']} has no presence sensor"
        want = c.state == "occupied"
        if room["occupied"] != want:
            return f"{room['name']} is {'occupied' if room['occupied'] else 'empty'}"
        if c.for_s and room.get("since"):
            held = (now - datetime.fromisoformat(room["since"].replace("Z", "+00:00"))).total_seconds()
            if held < c.for_s:
                return f"{room['name']} has only been {c.state} for {_minutes(held)}"
        return None
    if isinstance(c, PresenceCondition):
        device, attribute, want, since_key = presence.target(c.who, c.state)
        state = await presence.reading(bus.redis, device)
        what = presence.describe(c.who, c.state) if device == presence.HOUSEHOLD_DEVICE else None
        if state is None:
            return "nobody has set up presence yet" if what else "that person hasn't reported home/away yet"
        name = state.get("friendly_name", "someone")
        if state[attribute] != want:
            if what:
                return f"not {what}"
            return f"{name} is {'home' if state[attribute] else 'away'}"
        if c.for_s and state.get(since_key):
            held = (now - datetime.fromisoformat(state[since_key].replace("Z", "+00:00"))).total_seconds()
            if held < c.for_s:
                return f"only {what or f'{name} {c.state}'} for {_minutes(held)}"
        return None
    if isinstance(c, HealthCondition):
        return await _check_health(c, now, tz, owner_id)
    if isinstance(c, CalendarCondition):
        from scheduler.calendar_watch import check_condition
        return await check_condition(c, now, tz, owner_id)
    if isinstance(c, HolidayCondition):
        return _check_holiday(c, now, tz)
    if isinstance(c, TodoCondition):
        return await _check_todo(c, now, tz, owner_id)
    return f"unknown condition type {getattr(c, 'type', '?')}"


@lru_cache(maxsize=32)
def _holidays(country: str, subdiv: str | None, year: int):
    import holidays
    return holidays.country_holidays(country, subdiv=subdiv, years=year)


def holiday_on(country: str, subdiv: str | None, day: date) -> str | None:
    """The public holiday's name on that day, or None."""
    return _holidays(country, subdiv, day.year).get(day)


def _check_holiday(c: HolidayCondition, now: datetime, tz: ZoneInfo) -> str | None:
    day = now.astimezone(tz).date() + timedelta(days=1 if c.when == "tomorrow" else 0)
    name = holiday_on(c.country, c.subdiv, day)
    if (name is not None) == c.is_holiday:
        return None
    return f"{c.when} is {name}" if name else f"{c.when} isn't a public holiday"


async def _check_todo(c: TodoCondition, now: datetime, tz: ZoneInfo, owner_id) -> str | None:
    """The reason never includes the count: an admin can see any routine's runs."""
    if owner_id is None:
        return "to-do conditions need the routine's owner"
    from shared.database.core import AsyncSessionLocal
    from todos.store import enabled, measure
    async with AsyncSessionLocal() as db:
        if not await enabled(db, owner_id):
            return "the routine owner's to-do list is off"
        actual = await measure(db, owner_id, c.measure, now, tz)
    return None if compare(c.op, actual, c.value) else "a to-do condition wasn't met"


async def _check_health(c: HealthCondition, now: datetime, tz: ZoneInfo, owner_id) -> str | None:
    """The reason never includes the value or the goal: an admin can see any routine's runs."""
    if owner_id is None:
        return "health conditions need the routine's owner"
    from shared.database.core import AsyncSessionLocal
    from health.store import get_profile, goals_of, measure
    from shared.database.models import HealthProfile
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        if not await db.scalar(select(HealthProfile.enabled).where(HealthProfile.user_id == owner_id)):
            return "health is off for the routine's owner"
        target = c.value
        if target is None:
            target = goals_of(await get_profile(db, owner_id)).get(HEALTH_GOALS[c.measure])
            if target is None:
                return "the owner hasn't set a goal for it"
        actual = await measure(db, owner_id, c.measure, now, tz)
    return None if compare(c.op, actual, target) else "a health condition wasn't met"
