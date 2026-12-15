"""Calendar events and birthdays (/api/calendar): each person's own, in Radicale (docs/calendar.md).

Who may do what (like health):
- Everything needs calendar on for that person (Settings → Connections).
- Reading, changing and deleting: the browser session, or the assistant when that person turned on
  agent_settings.calendar_access (Settings → Agent; off by default, because what it reads goes to
  OpenAI).
- Adding (an event, a birthday, the Contacts import) also accepts an API token, which can't read
  anything back.
- Every route works on the caller's own calendars: none takes a user id, and admins get nothing extra.
- Never log event text.
"""
import json
import logging
import re
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_current_user, get_session_user
from api.calendar_routes import CALENDAR_OFF, calendar_on
from calendars import birthdays, events, radicale
from core.security import token_source
from connector.core import area_granted
from shared.database.core import get_db
from shared.database.models import User, UserPreference

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/calendar", tags=["Calendar"])


# ---------------------------------------------------------------- who is asking

@dataclass
class Caller:
    user: User
    via: str  # app | assistant | shortcut

    @property
    def uid(self) -> str:
        return str(self.user.id)


async def _assistant_allowed(db: AsyncSession, user_id: uuid.UUID) -> bool:
    settings = await db.scalar(select(UserPreference.agent_settings).where(UserPreference.user_id == user_id))
    return (settings or {}).get("calendar_access") is True


async def _from_cookie(request: Request, db: AsyncSession, user: User) -> Caller:
    if not await calendar_on(db, user.id):
        raise HTTPException(403, CALENDAR_OFF)
    src = token_source(request.cookies.get("access_token", ""))
    if src is None:
        return Caller(user, "app")
    if src != "agent":
        raise HTTPException(403, "Only you can do this, in the app.")
    granted = await area_granted(db, request, user.id, "calendar")  # a Claude connection: its own grant
    if granted is False:
        raise HTTPException(403, "This Claude connection wasn't given your calendar (reconnect to change that).")
    if granted is None and not await _assistant_allowed(db, user.id):
        raise HTTPException(403, "This person hasn't let the assistant use their calendar (Settings → Agent).")
    return Caller(user, "assistant")


async def reader(request: Request, db: AsyncSession = Depends(get_db)) -> Caller:
    """The browser session, or the assistant if allowed. Never an API token."""
    return await _from_cookie(request, db, await get_session_user(request, db))


async def adder(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Caller:
    """For adding: also an API token (a Shortcut)."""
    if request.cookies.get("access_token"):
        return await _from_cookie(request, db, user)
    if not await calendar_on(db, user.id):
        raise HTTPException(403, CALENDAR_OFF)
    return Caller(user, "shortcut")


def _tz(request: Request) -> ZoneInfo:
    return request.app.state.scheduler.tz


def _changed(request: Request, result):
    """Calendar triggers should see the change now, not at the next 2-minute refresh."""
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is not None and hasattr(scheduler, "calendar_changed"):
        scheduler.calendar_changed()
    return result


async def _run(coro):
    try:
        return await coro
    except events.CalendarError as e:
        raise HTTPException(e.status, e.message)
    except radicale.Unavailable:
        raise HTTPException(503, "The calendar server isn't answering. Try again in a minute.")


# ---------------------------------------------------------------- calendars and events

@router.get("/calendars")
async def get_calendars(caller: Caller = Depends(reader)):
    return {"calendars": await _run(events.list_calendars(caller.uid))}


@router.get("/events")
async def get_events(request: Request, caller: Caller = Depends(reader),
                     start: str | None = Query(None, description="YYYY-MM-DD or YYYY-MM-DDTHH:MM, local; default today"),
                     end: str | None = Query(None, description="Default 7 days after start; a date includes that day"),
                     days: int | None = Query(None, ge=1, le=events.MAX_WINDOW_DAYS, description="Instead of end"),
                     calendar: str | None = None, q: str | None = Query(None, max_length=100)):
    tz = _tz(request)
    try:
        s, e = events.window(start, end, tz, days)
    except events.CalendarError as err:
        raise HTTPException(err.status, err.message)
    found = await _run(events.list_events(caller.uid, tz, s, e, calendar=calendar, query=q))
    return {"time_zone": str(tz), "from": s.strftime("%Y-%m-%dT%H:%M"), "to": e.strftime("%Y-%m-%dT%H:%M"),
            "events": found}


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: str = Field(max_length=40)
    end: str | None = Field(None, max_length=40)
    all_day: bool = False
    calendar: str | None = Field(None, max_length=100)
    repeat: str | None = Field(None, max_length=300)
    location: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=5000)
    alerts: list[int] | None = Field(None, max_length=5, description="Minutes before the start")


def _alerts(values: list[int] | None) -> list[int] | None:
    if values is None:
        return None
    if any(v < 0 or v > 60 * 24 * 60 for v in values):
        raise HTTPException(422, "Alerts are minutes before the start, up to 60 days.")
    return values


@router.post("/events")
async def add_event(body: EventIn, request: Request, caller: Caller = Depends(adder)):
    return _changed(request, await _run(events.add_event(
        caller.uid, _tz(request), title=body.title, start=body.start, end=body.end, all_day=body.all_day,
        calendar=body.calendar, repeat=body.repeat, location=body.location, notes=body.notes,
        alerts=_alerts(body.alerts))))


class EventPatch(BaseModel):
    occurrence: str | None = Field(None, max_length=40, description="Only this occurrence of a repeating event")
    title: str | None = Field(None, max_length=300)
    start: str | None = Field(None, max_length=40)
    end: str | None = Field(None, max_length=40)
    all_day: bool | None = None
    calendar: str | None = Field(None, max_length=100)
    repeat: str | None = Field(None, max_length=300, description='"NONE" stops repeating')
    location: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=5000)
    alerts: list[int] | None = Field(None, max_length=5)


@router.patch("/events/{uid}")
async def update_event(uid: str, body: EventPatch, request: Request, caller: Caller = Depends(reader)):
    return _changed(request, await _run(events.update_event(
        caller.uid, _tz(request), uid, occurrence=body.occurrence, title=body.title, start=body.start,
        end=body.end, all_day=body.all_day, calendar=body.calendar, repeat=body.repeat,
        location=body.location, notes=body.notes, alerts=_alerts(body.alerts))))


@router.delete("/events/{uid}")
async def delete_event(uid: str, request: Request, caller: Caller = Depends(reader),
                       occurrence: str | None = Query(None, max_length=40),
                       scope: str = Query("all", pattern="^(this|all)$")):
    return _changed(request, await _run(events.delete_event(caller.uid, _tz(request), uid, occurrence=occurrence, scope=scope)))


# ---------------------------------------------------------------- birthdays

@router.get("/birthdays")
async def get_birthdays(request: Request, caller: Caller = Depends(reader), days: int = Query(365, ge=1, le=400)):
    return {"birthdays": await _run(birthdays.upcoming(caller.uid, _tz(request), days))}


class BirthdayIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    birthday: str = Field(max_length=40, description="YYYY-MM-DD, or MM-DD when the year isn't known")
    notes: str | None = Field(None, max_length=5000, description="Replaces the notes; null leaves them")


@router.put("/birthdays")
async def put_birthday(body: BirthdayIn, request: Request, caller: Caller = Depends(adder)):
    """Add or update one birthday, found by name. An API token may add but not change notes."""
    notes = body.notes if caller.via != "shortcut" else None
    result = await _run(birthdays.upsert(caller.uid, _tz(request), body.name, body.birthday, notes=notes))
    return {"result": result, "name": body.name.strip()}


NAME_KEYS = ("name", "full name", "fullname", "contact", "person")
DATE_KEYS = ("birthday", "birthdate", "birth date", "date of birth", "bday", "date")


def _person(d: dict) -> dict | None:
    """{name, birthday} from a dictionary whose keys may be spelled or capitalised differently."""
    keys = {str(k).strip().lower(): v for k, v in d.items()}
    name = next((keys[k] for k in NAME_KEYS if keys.get(k) not in (None, "")), None)
    when = next((keys[k] for k in DATE_KEYS if keys.get(k) not in (None, "")), None)
    if name is None and when is None:
        return None
    return {"name": name, "birthday": when}


def _people(raw, depth: int = 0) -> list[dict]:
    """The people in an import, in whatever shape iPhone Shortcuts sent them: a list of
    {name, birthday}, a list inside a list, one dictionary, a JSON string, or dictionaries as text,
    one per line (what a Shortcuts list of dictionaries can turn into in a JSON body)."""
    if depth > 4:
        return []
    if isinstance(raw, dict):
        one = _person(raw)
        if one is not None:
            return [one]
        # A dictionary of dictionaries ({"0": {...}, "1": {...}}).
        return [p for v in raw.values() if isinstance(v, (dict, list, str)) for p in _people(v, depth + 1)]
    if isinstance(raw, list):
        return [p for item in raw for p in _people(item, depth + 1)]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            return _people(json.loads(text), depth + 1)
        except ValueError:
            pass
        out = []
        for line in text.splitlines():
            try:
                out.extend(_people(json.loads(line), depth + 1))
            except ValueError:
                continue
        if not out and text.startswith("{"):
            try:  # dictionaries run together: {..}{..}
                out = _people(json.loads("[" + re.sub(r"}\s*{", "},{", text) + "]"), depth + 1)
            except ValueError:
                pass
        return out
    return []


def _shape(raw, depth: int = 0) -> str:
    """What arrived, without any names or dates: types, counts, dictionary keys and how text starts."""
    if depth > 2:
        return "…"
    if isinstance(raw, dict):
        keys = ", ".join(str(k)[:30] for k in list(raw)[:8])
        inner = ""
        first = next(iter(raw.values()), None)
        if first is not None:
            inner = f", first value {_shape(first, depth + 1)}"
        return f"a dictionary with keys [{keys}]{inner}"
    if isinstance(raw, list):
        return f"a list of {len(raw)}" + (f", the first {_shape(raw[0], depth + 1)}" if raw else "")
    if isinstance(raw, str):
        t = raw.strip()
        start = t[:1] if t[:1] in "{[\"" else ("a letter" if t[:1].isalpha() else (t[:1] or "nothing"))
        return f"text of {len(t)} characters in {len(t.splitlines())} lines, starting with {start}"
    return type(raw).__name__


@router.post("/birthdays/import")
async def import_birthdays(request: Request, caller: Caller = Depends(adder)):
    """From the Contacts Shortcut (docs/iphone-shortcuts.md): adds and updates, never deletes.
    Body: {"people": [{"name": ..., "birthday": "YYYY-MM-DD"}, ...]} (other shapes Shortcuts makes
    are accepted too; see _people)."""
    try:
        raw = await request.json()
    except ValueError:
        raise HTTPException(422, 'Send JSON: {"people": [{"name": ..., "birthday": "YYYY-MM-DD"}, ...]}.')
    found = _people(raw.get("people") if isinstance(raw, dict) and "people" in raw else raw)
    if not found:
        shape = _shape(raw)
        logger.warning("Birthday import found nobody; it got %s", shape)  # structure only, never names or dates
        raise HTTPException(422, f"No people found in what was sent. It got {shape}. "
                                 'Expected {"people": [{"name": ..., "birthday": "YYYY-MM-DD"}, ...]}.')
    if len(found) > birthdays.MAX_IMPORT:
        raise HTTPException(422, f"At most {birthdays.MAX_IMPORT} people at a time.")
    people = [{"name": str(p.get("name") or "")[:200], "birthday": str(p.get("birthday") or "")[:40]} for p in found]
    return await _run(birthdays.import_many(caller.uid, _tz(request), people))
