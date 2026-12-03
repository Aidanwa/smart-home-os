"""Birthdays (docs/calendar.md, phase 3): yearly all-day events in the person's Birthdays calendar.

- One event per person, found by a UID made from their name, so adding someone again (by the
  assistant, or a second run of the Contacts import) updates them instead of making a copy.
- The phone gives the reminders itself (VALARMs: a week before and on the day, at 9:00), even
  when the hub is down. Gift ideas and other notes are the event's notes.
- A known birth year is kept in X-SHOS-BIRTH-YEAR, so listings can say how old they turn. iOS
  stores year-less contact birthdays as 1604, and Shortcuts may fill in the current year, so a
  year before 1900 or from this year on counts as unknown.
- 29 February repeats on the last day of February, so it isn't skipped in other years.
- Importing only adds and updates: it never deletes, and never touches notes or reminders."""
import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from icalendar import Event

from calendars import events, radicale
from calendars.events import BIRTHDAYS, X_BIRTH_YEAR, Invalid

DEFAULT_ALERTS = [7 * 1440, 0]  # a week before, and on the day (both at 9:00)
MAX_IMPORT = 2000


def birthday_uid(name: str) -> str:
    key = re.sub(r"\s+", " ", name.strip().lower())
    return "BDAY-" + hashlib.sha256(key.encode()).hexdigest()[:24].upper()


def parse_birthday(value: str) -> tuple[int, int, int | None]:
    """(month, day, year or None) from YYYY-MM-DD, --MM-DD or MM-DD."""
    v = (value or "").strip()
    m = re.fullmatch(r"(?:(\d{4})-|--)?(\d{1,2})-(\d{1,2})", v) or re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})T.*", v)
    if not m:
        raise Invalid(f"Couldn't read the birthday '{value}' (use YYYY-MM-DD or MM-DD).")
    year = int(m.group(1)) if m.group(1) else None
    month, day = int(m.group(2)), int(m.group(3))
    try:
        date(2000, month, day)  # a leap year, so 29 February is allowed
    except ValueError:
        raise Invalid(f"'{value}' isn't a real date.")
    # 1604 (iOS) or the current year (Shortcuts, sometimes) means the contact has no year.
    if year is not None and (year < 1900 or year >= date.today().year):
        year = None
    return month, day, year


def _first_date(month: int, day: int, today: date) -> date:
    """A start date in the past, so this year's birthday is always shown."""
    year = today.year - 1
    if (month, day) == (2, 29):
        while True:
            try:
                return date(year, 2, 29)
            except ValueError:
                year -= 1
    return date(year, month, day)


def _rule(month: int, day: int) -> str:
    return "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" if (month, day) == (2, 29) else "FREQ=YEARLY"


async def ensure_calendar(user_id: str) -> None:
    """Make the Birthdays calendar again if it was deleted on a phone."""
    if any(c["id"] == BIRTHDAYS for c in await events.list_calendars(user_id)):
        return
    body = ('<?xml version="1.0" encoding="utf-8"?><C:mkcalendar xmlns:D="DAV:" '
            'xmlns:C="urn:ietf:params:xml:ns:caldav" xmlns:I="http://apple.com/ns/ical/"><D:set><D:prop>'
            '<D:displayname>Birthdays</D:displayname><C:supported-calendar-component-set>'
            '<C:comp name="VEVENT"/></C:supported-calendar-component-set>'
            '<I:calendar-color>#ec4899</I:calendar-color></D:prop></D:set></C:mkcalendar>')
    r = await radicale.send(user_id, "MKCALENDAR", f"/{user_id}/{BIRTHDAYS}/",
                            headers={"Content-Type": "application/xml"}, content=body.encode())
    if r.status_code not in (201, 405):  # 405: it exists
        raise radicale.Unavailable(f"MKCALENDAR {r.status_code}")


async def upsert(user_id: str, tz: ZoneInfo, name: str, birthday: str, *, notes: str | None = None,
                 alerts: list[int] | None = None, ensure: bool = True) -> str:
    """Add or update one person's birthday. Returns "added", "updated" or "unchanged". `notes`
    None leaves the notes alone ("" clears them)."""
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not name or len(name) > 100:
        raise Invalid("Give the person's name (up to 100 characters).")
    month, day, year = parse_birthday(birthday)
    if ensure:
        await ensure_calendar(user_id)
    uid = birthday_uid(name)
    today = datetime.now(tz).date()
    try:
        found = await events.find_event(user_id, uid, calendar=BIRTHDAYS)
    except events.NotFound:
        found = None

    if found is None:
        await events.add_event(
            user_id, tz, title=f"{name}’s birthday", start=_first_date(month, day, today).isoformat(),
            all_day=True, calendar=BIRTHDAYS, repeat=_rule(month, day), notes=notes,
            alerts=DEFAULT_ALERTS if alerts is None else alerts, uid=uid,
            extra={X_BIRTH_YEAR: str(year)} if year else None)
        return "added"

    master: Event = found.master
    start = master.decoded("DTSTART")
    changed = False
    if (start.month, start.day) != (month, day):
        new_start = _first_date(month, day, today)
        events._set(master, "DTSTART", new_start)
        events._set(master, "DTEND", new_start + timedelta(days=1))
        events._set(master, "RRULE", events._rrule(_rule(month, day)))
        master.pop("EXDATE", None)
        found.ical.subcomponents = [c for c in found.ical.subcomponents
                                    if not (c.name == "VEVENT" and c.get("RECURRENCE-ID"))]
        changed = True
    if year and str(master.get(X_BIRTH_YEAR, "")) != str(year):
        events._set(master, X_BIRTH_YEAR, str(year))
        changed = True
    if notes is not None and str(master.get("DESCRIPTION", "")) != notes.strip():
        events._set(master, "DESCRIPTION", notes.strip() or None)
        changed = True
    if alerts is not None:
        events._alarms(master, alerts, all_day=True)
        changed = True
    if not changed:
        return "unchanged"
    events._set(master, "DTSTAMP", datetime.now(timezone.utc))
    await events._put(user_id, found.path, found.ical, found.etag)
    return "updated"


async def import_many(user_id: str, tz: ZoneInfo, people: list[dict]) -> dict:
    """Add or update many birthdays (the Contacts Shortcut). Notes and reminders already there are
    kept. Returns counts, and the names that couldn't be read."""
    if len(people) > MAX_IMPORT:
        raise Invalid(f"At most {MAX_IMPORT} people at a time.")
    await ensure_calendar(user_id)
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    skipped = []
    seen = set()
    for p in people:
        name, when = str(p.get("name") or "").strip(), str(p.get("birthday") or "").strip()
        if not name or not when or birthday_uid(name) in seen:
            continue
        seen.add(birthday_uid(name))
        try:
            counts[await upsert(user_id, tz, name, when, ensure=False)] += 1
        except Invalid:
            skipped.append(name[:100])
    return {**counts, "skipped": skipped}


async def upcoming(user_id: str, tz: ZoneInfo, days: int = 365) -> list[dict]:
    """The next birthdays, soonest first, with how old they turn when known."""
    if not any(c["id"] == BIRTHDAYS for c in await events.list_calendars(user_id)):
        return []
    start = datetime.combine(datetime.now(tz).date(), datetime.min.time(), tz)
    return await events.list_events(user_id, tz, start, start + timedelta(days=max(1, min(days, 400))),
                                    calendar=BIRTHDAYS)
