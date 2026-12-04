"""Reading and writing one person's events in Radicale (docs/calendar.md, phase 2).

Times in and out are local to the home's time zone: "YYYY-MM-DD" for all-day events,
"YYYY-MM-DDTHH:MM" otherwise. An all-day event's `end` is its last day (iCalendar's DTEND is the day
after; that's handled here). Repeating events are listed as their occurrences in the window, and
one occurrence is named by `id` (the event's UID) plus `occurrence` (its original start).

Never log event text: errors here carry status codes and ids only."""
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import unquote
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import recurring_ical_events
from icalendar import Alarm, Calendar, Event, vRecur

from calendars import radicale

PERSONAL = "personal"
BIRTHDAYS = "birthdays"
X_BIRTH_YEAR = "X-SHOS-BIRTH-YEAR"  # on birthday events whose year is known (calendars/birthdays.py)
PRODID = "-//smart-home-os//hub calendar//EN"
MAX_WINDOW_DAYS = 400
ALL_DAY_ALERT_HOUR = 9  # an all-day event's alert goes off at 9:00 on its day (or N days before)

NS = {"D": "DAV:", "C": "urn:ietf:params:xml:ns:caldav", "I": "http://apple.com/ns/ical/"}
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,200}$")


class CalendarError(Exception):
    status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(CalendarError):
    status = 404


class Invalid(CalendarError):
    status = 422


class Conflict(CalendarError):
    status = 409


# ---------------------------------------------------------------- time

def parse_time(value: str, tz: ZoneInfo, all_day: bool) -> date | datetime:
    """Local "YYYY-MM-DD" (all-day) or "YYYY-MM-DDTHH:MM" (an offset is converted to local)."""
    value = (value or "").strip()
    try:
        if all_day:
            return date.fromisoformat(value[:10])
        if len(value) == 10:
            raise Invalid(f"'{value}' has no time: give one (YYYY-MM-DDTHH:MM) or make it all-day.")
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise Invalid(f"Couldn't read the time '{value}' (use YYYY-MM-DD or YYYY-MM-DDTHH:MM).")
    return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)


def _out(value: date | datetime, tz: ZoneInfo) -> str:
    if isinstance(value, datetime):
        local = value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)
        return local.strftime("%Y-%m-%dT%H:%M")
    return value.isoformat()


def _same(a: date | datetime, b: date | datetime) -> bool:
    """Equal as instants (datetimes) or days (dates)."""
    if isinstance(a, datetime) != isinstance(b, datetime):
        return False
    if isinstance(a, datetime):
        utc = lambda d: d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)  # noqa: E731
        return utc(a) == utc(b)
    return a == b


def window(start: str | None, end: str | None, tz: ZoneInfo, days: int | None = None) -> tuple[datetime, datetime]:
    """A listing window: start defaults to today 00:00, end to `days` (default 7) after start."""
    def edge(v: str) -> datetime:
        p = parse_time(v, tz, all_day=len(v.strip()) == 10)
        return p if isinstance(p, datetime) else datetime.combine(p, time.min, tz)
    s = edge(start) if start else datetime.combine(datetime.now(tz).date(), time.min, tz)
    e = edge(end) if end else s + timedelta(days=days or 7)
    if end and len(end.strip()) == 10:
        e += timedelta(days=1)  # an end date includes that day
    if e <= s:
        raise Invalid("The end is before the start.")
    if e - s > timedelta(days=MAX_WINDOW_DAYS):
        raise Invalid(f"At most {MAX_WINDOW_DAYS} days at a time.")
    return s, e


# ---------------------------------------------------------------- Radicale requests

def _xml(text: bytes) -> ET.Element:
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise radicale.Unavailable("unreadable reply")


def _radicale_path(href: str) -> str:
    href = unquote(href)
    return href[len(radicale.DAV_PREFIX):] if href.startswith(radicale.DAV_PREFIX + "/") else href


async def list_calendars(user_id: str) -> list[dict]:
    """The person's calendars that hold events: [{id, name, color}]."""
    body = ('<?xml version="1.0" encoding="utf-8"?><D:propfind xmlns:D="DAV:" '
            'xmlns:C="urn:ietf:params:xml:ns:caldav" xmlns:I="http://apple.com/ns/ical/"><D:prop>'
            '<D:resourcetype/><D:displayname/><C:supported-calendar-component-set/><I:calendar-color/>'
            '</D:prop></D:propfind>')
    r = await radicale.send(user_id, "PROPFIND", radicale.principal(user_id),
                            headers={"Depth": "1", "Content-Type": "application/xml"}, content=body.encode())
    if r.status_code != 207:
        raise radicale.Unavailable(f"PROPFIND {r.status_code}")
    out = []
    for resp in _xml(r.content).findall("D:response", NS):
        prop = resp.find("D:propstat/D:prop", NS)
        if prop is None or prop.find("D:resourcetype/C:calendar", NS) is None:
            continue
        comps = [c.get("name") for c in prop.findall("C:supported-calendar-component-set/C:comp", NS)]
        if comps and "VEVENT" not in comps:
            continue  # a reminders list
        slug = _radicale_path(resp.findtext("D:href", "", NS)).rstrip("/").rsplit("/", 1)[-1]
        out.append({"id": slug, "name": prop.findtext("D:displayname", "", NS) or slug,
                    "color": (prop.findtext("I:calendar-color", "", NS) or None)})
    return out


async def resolve_calendar(user_id: str, name: str | None) -> dict:
    """A calendar by id or (case-insensitive) name; Personal when None."""
    cals = await list_calendars(user_id)
    want = (name or PERSONAL).strip().lower()
    for c in cals:
        if c["id"].lower() == want or c["name"].lower() == want:
            return c
    if name is None and cals:
        return cals[0]
    raise NotFound(f"No calendar called '{name}'. Calendars: {', '.join(c['name'] for c in cals) or 'none'}.")


async def _report(user_id: str, slug: str, inner: str) -> list[tuple[str, str, str]]:
    """(Radicale path, etag, iCalendar text) of the events in one calendar matching `inner`."""
    body = ('<?xml version="1.0" encoding="utf-8"?><C:calendar-query xmlns:D="DAV:" '
            'xmlns:C="urn:ietf:params:xml:ns:caldav"><D:prop><D:getetag/><C:calendar-data/></D:prop>'
            '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT">'
            f'{inner}</C:comp-filter></C:comp-filter></C:filter></C:calendar-query>')
    r = await radicale.send(user_id, "REPORT", f"/{user_id}/{slug}/",
                            headers={"Depth": "1", "Content-Type": "application/xml"}, content=body.encode())
    if r.status_code == 404:
        return []
    if r.status_code != 207:
        raise radicale.Unavailable(f"REPORT {r.status_code}")
    out = []
    for resp in _xml(r.content).findall("D:response", NS):
        data = resp.findtext("D:propstat/D:prop/C:calendar-data", None, NS)
        if data:
            out.append((_radicale_path(resp.findtext("D:href", "", NS)),
                        resp.findtext("D:propstat/D:prop/D:getetag", "", NS), data))
    return out


def _utc_stamp(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _parse(text: str) -> Calendar | None:
    try:
        return Calendar.from_ical(text)
    except Exception:
        return None  # one unreadable event shouldn't hide the rest


# ---------------------------------------------------------------- reading

def _occurrence_out(o: Event, cal: dict, tz: ZoneInfo, masters: dict) -> dict:
    start = o.decoded("DTSTART")
    all_day = not isinstance(start, datetime)
    end = o.decoded("DTEND") if o.get("DTEND") else None
    if end is None:
        end = start + (o.decoded("DURATION") if o.get("DURATION") else (timedelta(days=1) if all_day else timedelta(0)))
    if all_day:
        end = max(start, end - timedelta(days=1))  # shown as the last day
    uid = str(o.get("UID", ""))
    master = masters.get(uid)
    out = {
        "id": uid,
        "calendar": cal["name"],
        "calendar_id": cal["id"],
        "title": str(o.get("SUMMARY", "")),
        "start": _out(start, tz),
        "end": _out(end, tz),
        "all_day": all_day,
    }
    if master is not None and master.get("RRULE"):
        rid = o.decoded("RECURRENCE-ID") if o.get("RECURRENCE-ID") else start
        out["occurrence"] = _out(rid, tz)
        out["repeat"] = master["RRULE"].to_ical().decode()
    for key, prop in (("location", "LOCATION"), ("notes", "DESCRIPTION")):
        if o.get(prop):
            out[key] = str(o.get(prop))
    year = (master if master is not None else o).get(X_BIRTH_YEAR)
    if year and str(year).isdigit():
        out["turns"] = start.year - int(str(year))
    return out


async def list_events(user_id: str, tz: ZoneInfo, start: datetime, end: datetime,
                      calendar: str | None = None, query: str | None = None) -> list[dict]:
    cals = [await resolve_calendar(user_id, calendar)] if calendar else await list_calendars(user_id)
    rng = f'<C:time-range start="{_utc_stamp(start)}" end="{_utc_stamp(end)}"/>'
    q = (query or "").strip().lower()
    out = []
    for cal in cals:
        for _path, _etag, text in await _report(user_id, cal["id"], rng):
            parsed = _parse(text)
            if parsed is None:
                continue
            masters = {str(e.get("UID")): e for e in parsed.walk("VEVENT") if not e.get("RECURRENCE-ID")}
            try:
                occurrences = recurring_ical_events.of(parsed).between(start, end)
            except Exception:
                continue
            for o in occurrences:
                item = _occurrence_out(o, cal, tz, masters)
                if q and q not in " ".join((item["title"], item.get("location", ""), item.get("notes", ""))).lower():
                    continue
                out.append(item)
    out.sort(key=lambda x: (x["start"], x["title"]))
    return out


class Found:
    """One event's file: where it is, its etag, and its parsed contents."""

    def __init__(self, cal: dict, path: str, etag: str, ical: Calendar):
        self.cal, self.path, self.etag, self.ical = cal, path, etag, ical

    @property
    def master(self) -> Event:
        for e in self.ical.walk("VEVENT"):
            if not e.get("RECURRENCE-ID"):
                return e
        return self.ical.walk("VEVENT")[0]

    def override(self, rid) -> Event | None:
        for e in self.ical.walk("VEVENT"):
            if e.get("RECURRENCE-ID") and _same(e.decoded("RECURRENCE-ID"), rid):
                return e
        return None


async def find_event(user_id: str, uid: str, calendar: str | None = None) -> Found:
    uid = (uid or "").strip()
    if not uid:
        raise Invalid("Which event? Give its id from the list.")
    inner = f'<C:prop-filter name="UID"><C:text-match collation="i;octet">{escape(uid)}</C:text-match></C:prop-filter>'
    cals = [await resolve_calendar(user_id, calendar)] if calendar else await list_calendars(user_id)
    for cal in cals:
        for path, etag, text in await _report(user_id, cal["id"], inner):
            parsed = _parse(text)
            if parsed is not None and any(str(e.get("UID")) == uid for e in parsed.walk("VEVENT")):
                return Found(cal, path, etag, parsed)
    raise NotFound("No event with that id (it may have been deleted).")


# ---------------------------------------------------------------- writing

def _set(comp, name: str, value) -> None:
    comp.pop(name, None)
    if value is not None and value != "":
        comp.add(name, value)


def _alarms(event: Event, minutes: list[int], all_day: bool) -> None:
    event.subcomponents = [c for c in event.subcomponents if c.name != "VALARM"]
    for m in minutes:
        a = Alarm()
        a.add("ACTION", "DISPLAY")
        a.add("DESCRIPTION", str(event.get("SUMMARY", "Reminder")))
        if all_day:
            a.add("TRIGGER", timedelta(hours=ALL_DAY_ALERT_HOUR) - timedelta(days=round(m / 1440)))
        else:
            a.add("TRIGGER", -timedelta(minutes=m))
        event.add_component(a)


def _rrule(repeat: str) -> vRecur:
    text = repeat.strip()
    if text.upper().startswith("RRULE:"):
        text = text[6:]
    try:
        rule = vRecur.from_ical(text)
        if "FREQ" not in rule:
            raise ValueError
        return rule
    except Exception:
        raise Invalid(f"Couldn't read the repeat rule '{repeat}' (e.g. FREQ=WEEKLY;BYDAY=TU or FREQ=YEARLY).")


def _times(event: Event, tz: ZoneInfo, start: str | None, end: str | None, all_day: bool | None) -> None:
    """Change DTSTART/DTEND. A new start without an end keeps the length."""
    old_start = event.decoded("DTSTART") if event.get("DTSTART") else None
    old_all_day = old_start is not None and not isinstance(old_start, datetime)
    whole = old_all_day if all_day is None else all_day
    if old_start is not None and event.get("DTEND"):
        length = event.decoded("DTEND") - old_start
    elif old_start is not None and event.get("DURATION"):
        length = event.decoded("DURATION")
    else:
        length = timedelta(days=1) if whole else timedelta(hours=1)
    if whole != old_all_day:
        length = timedelta(days=1) if whole else timedelta(hours=1)
    if start is not None:
        new_start = parse_time(start, tz, whole)
    elif old_start is not None and whole != old_all_day:
        new_start = old_start.date() if whole else datetime.combine(old_start, time(9), tz)
    else:
        new_start = old_start
    if new_start is None:
        raise Invalid("The event needs a start.")
    if end is not None:
        new_end = parse_time(end, tz, whole)
        if whole:
            new_end += timedelta(days=1)  # DTEND is the day after the last day
    else:
        new_end = new_start + length
    if new_end < new_start or (new_end == new_start and whole):
        raise Invalid("The end is before the start.")
    event.pop("DURATION", None)
    _set(event, "DTSTART", new_start)
    _set(event, "DTEND", new_end)


async def _put(user_id: str, path: str, ical: Calendar, etag: str | None) -> None:
    ical.add_missing_timezones()
    headers = {"Content-Type": "text/calendar; charset=utf-8"}
    if etag:
        headers["If-Match"] = etag
    else:
        headers["If-None-Match"] = "*"
    r = await radicale.send(user_id, "PUT", path, headers=headers, content=ical.to_ical())
    if r.status_code == 412:
        raise Conflict("The event changed meanwhile (on a phone?). Try again.")
    if r.status_code not in (200, 201, 204):
        raise radicale.Unavailable(f"PUT {r.status_code}")


def new_calendar_file() -> Calendar:
    cal = Calendar()
    cal.add("PRODID", PRODID)
    cal.add("VERSION", "2.0")
    return cal


async def add_event(user_id: str, tz: ZoneInfo, *, title: str, start: str, end: str | None = None,
                    all_day: bool = False, calendar: str | None = None, repeat: str | None = None,
                    location: str | None = None, notes: str | None = None, alerts: list[int] | None = None,
                    uid: str | None = None, extra: dict | None = None) -> dict:
    if not (title or "").strip():
        raise Invalid("The event needs a title.")
    cal = await resolve_calendar(user_id, calendar)
    uid = uid or str(uuid.uuid4()).upper()
    event = Event()
    event.add("UID", uid)
    event.add("DTSTAMP", datetime.now(timezone.utc))
    event.add("SUMMARY", title.strip())
    _times(event, tz, start, end, all_day)
    if repeat:
        event.add("RRULE", _rrule(repeat))
    _set(event, "LOCATION", (location or "").strip() or None)
    _set(event, "DESCRIPTION", (notes or "").strip() or None)
    for k, v in (extra or {}).items():
        event.add(k, v)
    _alarms(event, alerts or [], all_day)
    ical = new_calendar_file()
    ical.add_component(event)
    name = uid if _SAFE_NAME.match(uid) else uuid.uuid4().hex
    await _put(user_id, f"/{user_id}/{cal['id']}/{name}.ics", ical, None)
    return {"id": uid, "calendar": cal["name"], "title": title.strip(), "start": _out(event.decoded("DTSTART"), tz),
            "all_day": all_day, **({"repeat": event["RRULE"].to_ical().decode()} if repeat else {})}


def _occurrence_value(master: Event, occurrence: str, tz: ZoneInfo):
    """The occurrence's original start, typed like the master's DTSTART."""
    base = master.decoded("DTSTART")
    if not isinstance(base, datetime):
        return parse_time(occurrence, tz, all_day=True)
    when = parse_time(occurrence, tz, all_day=False)
    return when.astimezone(base.tzinfo) if base.tzinfo else when.replace(tzinfo=None)


def _check_occurs(master: Event, rid, tz: ZoneInfo) -> None:
    """Refuse an occurrence the rule never produces (a typo would otherwise add a stray copy)."""
    cal = new_calendar_file()
    cal.add_component(master)
    day = rid if not isinstance(rid, datetime) else rid.astimezone(tz).date()
    lo = datetime.combine(day, time.min, tz)
    for o in recurring_ical_events.of(cal).between(lo, lo + timedelta(days=1)):
        if _same(o.decoded("RECURRENCE-ID") if o.get("RECURRENCE-ID") else o.decoded("DTSTART"), rid):
            return
    raise NotFound("That event doesn't happen at that time. Use an occurrence value from the list.")


async def update_event(user_id: str, tz: ZoneInfo, uid: str, *, occurrence: str | None = None,
                       title: str | None = None, start: str | None = None, end: str | None = None,
                       all_day: bool | None = None, calendar: str | None = None, repeat: str | None = None,
                       location: str | None = None, notes: str | None = None,
                       alerts: list[int] | None = None) -> dict:
    """Change the given fields (None = unchanged; "" clears location or notes; repeat "NONE" stops
    repeating). With `occurrence`, only that occurrence of a repeating event changes."""
    for attempt in range(2):
        found = await find_event(user_id, uid)
        master = found.master
        target = master
        if occurrence and master.get("RRULE"):
            if repeat is not None or calendar is not None:
                raise Invalid("Repeat and calendar apply to the whole event, not one occurrence.")
            rid = _occurrence_value(master, occurrence, tz)
            target = found.override(rid)
            if target is None:
                _check_occurs(master, rid, tz)
                target = Event()
                for key, value in master.property_items(recursive=False):
                    if key not in ("BEGIN", "END", "RRULE", "RDATE", "EXDATE", "DTSTART", "DTEND", "DURATION"):
                        target.add(key, value)
                length = (master.decoded("DTEND") - master.decoded("DTSTART")) if master.get("DTEND") else (
                    master.decoded("DURATION") if master.get("DURATION") else timedelta(0))
                target.add("RECURRENCE-ID", rid)
                target.add("DTSTART", rid)
                target.add("DTEND", rid + length)
                for alarm in master.walk("VALARM"):
                    target.add_component(alarm)
                found.ical.add_component(target)
        if title is not None:
            if not title.strip():
                raise Invalid("The title can't be empty.")
            _set(target, "SUMMARY", title.strip())
        if start is not None or end is not None or all_day is not None:
            _times(target, tz, start, end, all_day)
        if location is not None:
            _set(target, "LOCATION", location.strip() or None)
        if notes is not None:
            _set(target, "DESCRIPTION", notes.strip() or None)
        if repeat is not None:
            if repeat.strip().upper() in ("", "NONE"):
                for key in ("RRULE", "RDATE", "EXDATE"):
                    master.pop(key, None)
                found.ical.subcomponents = [c for c in found.ical.subcomponents
                                            if not (c.name == "VEVENT" and c.get("RECURRENCE-ID"))]
            else:
                _set(master, "RRULE", _rrule(repeat))
        if alerts is not None:
            _alarms(target, alerts, not isinstance(target.decoded("DTSTART"), datetime))
        for e in found.ical.walk("VEVENT"):
            _set(e, "DTSTAMP", datetime.now(timezone.utc))
            seq = int(str(e.get("SEQUENCE", 0)) or 0)
            _set(e, "SEQUENCE", seq + 1)

        move_to = await resolve_calendar(user_id, calendar) if calendar is not None else found.cal
        try:
            if move_to["id"] != found.cal["id"]:
                new_path = f"/{user_id}/{move_to['id']}/{found.path.rsplit('/', 1)[-1]}"
                await _put(user_id, new_path, found.ical, None)
                r = await radicale.send(user_id, "DELETE", found.path, headers={"If-Match": found.etag})
                if r.status_code not in (200, 204, 404):
                    raise radicale.Unavailable(f"DELETE {r.status_code}")
            else:
                await _put(user_id, found.path, found.ical, found.etag)
        except Conflict:
            if attempt == 0:
                continue  # changed on a phone meanwhile: read it again and redo the change
            raise
        return {"id": uid, "calendar": move_to["name"], "title": str(target.get("SUMMARY", "")),
                "start": _out(target.decoded("DTSTART"), tz),
                **({"occurrence": occurrence} if target is not master else {})}
    raise Conflict("The event keeps changing. Try again.")


async def delete_event(user_id: str, tz: ZoneInfo, uid: str, *, occurrence: str | None = None,
                       scope: str = "all") -> dict:
    """Delete the event, or with scope "this" just one occurrence of a repeating event."""
    for attempt in range(2):
        found = await find_event(user_id, uid)
        master = found.master
        title = str(master.get("SUMMARY", ""))
        if scope == "this" and master.get("RRULE"):
            if not occurrence:
                raise Invalid("Which occurrence? Give its occurrence value from the list.")
            rid = _occurrence_value(master, occurrence, tz)
            if found.override(rid) is None:
                _check_occurs(master, rid, tz)
            found.ical.subcomponents = [c for c in found.ical.subcomponents if not (
                c.name == "VEVENT" and c.get("RECURRENCE-ID") and _same(c.decoded("RECURRENCE-ID"), rid))]
            master.add("EXDATE", rid)
            try:
                await _put(user_id, found.path, found.ical, found.etag)
            except Conflict:
                if attempt == 0:
                    continue
                raise
            return {"deleted": "one occurrence", "title": title, "occurrence": occurrence}
        r = await radicale.send(user_id, "DELETE", found.path, headers={"If-Match": found.etag})
        if r.status_code == 412 and attempt == 0:
            continue
        if r.status_code not in (200, 204, 404):
            raise radicale.Unavailable(f"DELETE {r.status_code}")
        return {"deleted": "event", "title": title}
    raise Conflict("The event keeps changing. Try again.")
