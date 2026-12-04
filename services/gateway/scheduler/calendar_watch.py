"""Calendar triggers and conditions (scheduler/schema.py CalendarTrigger, CalendarCondition).

The engine keeps each routine owner's next 48 hours of events in memory, read from their own
calendar (calendars/events.py) every 2 minutes, and at once when the hub changes their calendar.
Only owners who have a routine with a calendar trigger are read. A routine never sees anyone
else's calendar.

Never log or store event text: runs keep only the event's start time, because admins can see
every routine's runs.
"""
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from calendars import events, radicale
from shared.database.core import AsyncSessionLocal
from shared.database.models import CalendarProfile

logger = logging.getLogger(__name__)

REFRESH_S = 120
LOOKBACK = timedelta(hours=2)   # read a little of the past too, for end-edge and negative-offset fires
HORIZON = timedelta(hours=48)


def occurrence_times(item: dict, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """An event listing's (start, end) as aware datetimes. All-day: local midnight to the midnight
    after its last day."""
    if item.get("all_day"):
        start = datetime.combine(date.fromisoformat(item["start"]), time.min, tz)
        end = datetime.combine(date.fromisoformat(item["end"]) + timedelta(days=1), time.min, tz)
    else:
        start = datetime.fromisoformat(item["start"]).replace(tzinfo=tz)
        end = datetime.fromisoformat(item["end"]).replace(tzinfo=tz)
    return start, end


def matches(item: dict, calendar: str | None, match: str | None, all_day: str) -> bool:
    if calendar is not None:
        want = calendar.strip().lower()
        if want not in (str(item.get("calendar_id", "")).lower(), str(item.get("calendar", "")).lower()):
            return False
    if match is not None and match.strip().lower() not in str(item.get("title", "")).lower():
        return False
    if all_day == "exclude" and item.get("all_day"):
        return False
    if all_day == "only" and not item.get("all_day"):
        return False
    return True


async def calendar_on(owner_id) -> bool:
    async with AsyncSessionLocal() as db:
        return bool(await db.scalar(select(CalendarProfile.enabled).where(CalendarProfile.user_id == owner_id)))


class CalendarWatch:
    """The cached upcoming events of each owner who has calendar triggers."""

    def __init__(self):
        self._events: dict[str, list[dict]] = {}
        self._next_refresh: datetime | None = None
        self._failing: set[str] = set()

    def due_refresh(self, now: datetime) -> bool:
        return self._next_refresh is None or now >= self._next_refresh

    def request_refresh(self):
        self._next_refresh = None

    def next_refresh(self) -> datetime | None:
        return self._next_refresh

    async def refresh(self, owners: set[str], now: datetime, tz: ZoneInfo):
        """Read each owner's events from LOOKBACK ago to HORIZON ahead. Keeps the last good list
        if the calendar server doesn't answer."""
        self._next_refresh = now + timedelta(seconds=REFRESH_S)
        for gone in set(self._events) - owners:
            del self._events[gone]
        for owner in owners:
            try:
                if not await calendar_on(owner):
                    self._events[owner] = []
                    continue
                self._events[owner] = await events.list_events(owner, tz, now - LOOKBACK, now + HORIZON)
                self._failing.discard(owner)
            except (radicale.Unavailable, events.CalendarError) as e:
                if owner not in self._failing:
                    logger.warning("Couldn't read a routine owner's calendar (%s); using the last list", type(e).__name__)
                    self._failing.add(owner)
            except Exception:
                logger.exception("Calendar refresh failed")

    def fires(self, owner: str, trig, tz: ZoneInfo) -> list[tuple[datetime, dict]]:
        """(fire time, run detail) for each matching event of the owner's."""
        out = []
        for item in self._events.get(owner, []):
            if not matches(item, trig.calendar, trig.match, trig.all_day):
                continue
            start, end = occurrence_times(item, tz)
            at = (start if trig.edge == "start" else end) + timedelta(minutes=trig.offset_min)
            out.append((at, {"edge": trig.edge, "event_start": start.isoformat()}))
        return out


async def check_condition(c, now: datetime, tz: ZoneInfo, owner_id) -> str | None:
    """None if the calendar condition holds. The reason never includes event text."""
    if owner_id is None:
        return "calendar conditions need the routine's owner"
    if not await calendar_on(owner_id):
        return "the calendar is off for the routine's owner"
    local = now.astimezone(tz)
    if c.when == "now":
        start, end = now, now + timedelta(seconds=1)
        when = "now"
    else:
        day = local.date() + timedelta(days=1 if c.when == "tomorrow" else 0)
        start = datetime.combine(day, time.min, tz)
        end = start + timedelta(days=1)
        when = c.when
    try:
        found = await events.list_events(str(owner_id), tz, start, end, calendar=c.calendar)
    except events.NotFound:
        return "the calendar it uses no longer exists"
    except radicale.Unavailable:
        return "the calendar server didn't answer"
    hit = any(matches(item, None, c.match, c.all_day) for item in found)
    if hit == c.has:
        return None
    return f"there's a matching calendar event {when}" if hit else f"no matching calendar event {when}"
