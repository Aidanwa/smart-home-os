"""To-do list (/api/todos): each person's own, ranked frog first (docs/todos.md, todos/).

Who may do what (like the calendar):
- Reading, changing and deleting: the browser session, or the assistant when that person turned on
  agent_settings.todo_access (Settings → Agent; off by default, because what it reads goes to OpenAI).
- Adding also accepts an API token (a Siri Shortcut), which can't read anything back.
- Every route works on the caller's own list: none takes a user id, and admins get nothing extra.
- Off by default, per person (ui_settings.todo_enabled, GET/PUT /enabled, browser only). While off every
  other route refuses; turning it off keeps the list and pauses the ready-made reminders.
- Never log titles or notes.
"""
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_current_user, get_session_user
from core.security import token_source
from connector.core import area_granted
from health.store import local_day
from shared.database.core import get_db
from shared.database.models import TodoItem, User, UserPreference
from todos import store

router = APIRouter(prefix="/api/todos", tags=["To-do"])

Importance = Literal["A", "B", "C", "D", "E"]
Effort = Literal["easy", "medium", "hard"]
MAX_OPEN = 500


# ---------------------------------------------------------------- who is asking

@dataclass
class Caller:
    user: User
    via: str  # app | assistant | shortcut

    @property
    def id(self) -> uuid.UUID:
        return self.user.id


OFF = "Your to-do list is off. Turn it on in Settings → Account."


async def _require_on(db: AsyncSession, user: User) -> None:
    if not await store.enabled(db, user.id):
        raise HTTPException(403, OFF)


async def _from_cookie(request: Request, db: AsyncSession, user: User) -> Caller:
    src = token_source(request.cookies.get("access_token", ""))
    if src is None:
        await _require_on(db, user)
        return Caller(user, "app")
    if src != "agent":
        raise HTTPException(403, "Only you can do this, in the app.")
    granted = await area_granted(db, request, user.id, "todo")  # a Claude connection: its own grant
    if granted is False:
        raise HTTPException(403, "This Claude connection wasn't given your to-do list (reconnect to change that).")
    settings = await db.scalar(select(UserPreference.agent_settings).where(UserPreference.user_id == user.id))
    if granted is None and (settings or {}).get("todo_access") is not True:
        raise HTTPException(403, "This person hasn't let the assistant use their to-do list (Settings → Agent).")
    await _require_on(db, user)
    return Caller(user, "assistant")


async def reader(request: Request, db: AsyncSession = Depends(get_db)) -> Caller:
    """The browser session, or the assistant if allowed. Never an API token."""
    return await _from_cookie(request, db, await get_session_user(request, db))


async def adder(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Caller:
    """For adding: also an API token (a Shortcut)."""
    if request.cookies.get("access_token"):
        return await _from_cookie(request, db, user)
    await _require_on(db, user)
    return Caller(user, "shortcut")


async def app_only(caller: Caller = Depends(reader)) -> Caller:
    if caller.via != "app":
        raise HTTPException(403, "Only you can do this, in the app.")
    return caller


def _tz(request: Request):
    return request.app.state.scheduler.tz


def _today(request: Request) -> date:
    return local_day(store.now_utc(), _tz(request))


async def _item(db: AsyncSession, caller: Caller, item_id: uuid.UUID) -> TodoItem:
    item = await store.get_item(db, caller.id, item_id)
    if item is None:
        raise HTTPException(404, "No such to-do")
    return item


# ---------------------------------------------------------------- on/off

class EnabledIn(BaseModel):
    enabled: bool


async def _browser(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    user = await get_session_user(request, db)
    if token_source(request.cookies.get("access_token", "")) is not None:
        raise HTTPException(403, "Only you can do this, in the app.")
    return user


@router.get("/enabled")
async def read_enabled(user: User = Depends(_browser), db: AsyncSession = Depends(get_db)):
    return {"enabled": await store.enabled(db, user.id)}


@router.put("/enabled")
async def write_enabled(body: EnabledIn, request: Request, user: User = Depends(_browser),
                        db: AsyncSession = Depends(get_db)):
    from health.reminders import pause
    from todos.reminders import PAUSED_KEY, PREFIX
    if await store.enabled(db, user.id) == body.enabled:
        return {"enabled": body.enabled}
    prefs = await db.get(UserPreference, user.id)
    if prefs is None:
        prefs = UserPreference(user_id=user.id, ui_settings={}, agent_settings={})
        db.add(prefs)
    prefs.ui_settings = {**(prefs.ui_settings or {}), store.ENABLED_KEY: body.enabled}
    await db.commit()
    await pause(db, request.app.state.scheduler, user.id, body.enabled, prefix=PREFIX, paused_key=PAUSED_KEY)
    return {"enabled": body.enabled}


# ---------------------------------------------------------------- routes

class TodoIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str | None = Field(None, max_length=2000)
    importance: Importance = "B"
    effort: Effort = "medium"
    due_date: date | None = None


class TodoPatch(BaseModel):
    """Only the fields sent change; due_date null clears it, notes "" clears them. An empty body
    just marks the item as looked at (answers "still want this?")."""
    title: str | None = Field(None, min_length=1, max_length=200)
    notes: str | None = Field(None, max_length=2000)
    importance: Importance | None = None
    effort: Effort | None = None
    due_date: date | None = None
    status: Literal["open", "done", "dropped"] | None = None


class FrogIn(BaseModel):
    id: uuid.UUID
    day: Literal["today", "tomorrow"] = "today"


@router.get("")
async def list_todos(request: Request, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    """The frog, the ranked list, D/E items, what's done today, tomorrow's frog if picked, the streak."""
    return await store.view(db, caller.id, _tz(request))


@router.post("")
async def add_todo(body: TodoIn, request: Request, caller: Caller = Depends(adder), db: AsyncSession = Depends(get_db)):
    if len(await store.open_items(db, caller.id)) >= MAX_OPEN:
        raise HTTPException(422, f"That's {MAX_OPEN} open to-dos: finish or drop some first.")
    now = store.now_utc()
    item = TodoItem(user_id=caller.id, title=body.title.strip(), notes=(body.notes or "").strip() or None,
                    importance=body.importance, effort=body.effort, due_date=body.due_date, source=caller.via,
                    created_at=now, updated_at=now)
    if not item.title:
        raise HTTPException(422, "Give it a title")
    db.add(item)
    await db.commit()
    if caller.via == "shortcut":
        return {"status": "added"}  # an API token can't read anything back
    return store.out(item, _today(request), now)


@router.put("/frog")
async def set_frog(body: FrogIn, request: Request, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    """Pick today's frog (a swap) or tomorrow's (the evening plan)."""
    item = await _item(db, caller, body.id)
    if item.status != "open":
        raise HTTPException(422, "Only an open to-do can be the frog")
    today = _today(request)
    await store.set_frog(db, caller.id, item, today + timedelta(days=1 if body.day == "tomorrow" else 0))
    return store.out(item, today, store.now_utc())


@router.patch("/{item_id}")
async def update_todo(item_id: uuid.UUID, body: TodoPatch, request: Request, caller: Caller = Depends(reader),
                      db: AsyncSession = Depends(get_db)):
    item = await _item(db, caller, item_id)
    sent = body.model_fields_set
    now = store.now_utc()
    if "title" in sent:
        if body.title is None or not body.title.strip():
            raise HTTPException(422, "Give it a title")
        item.title = body.title.strip()
    if "notes" in sent:
        item.notes = (body.notes or "").strip() or None
    for field in ("importance", "effort"):
        if field in sent:
            if getattr(body, field) is None:
                raise HTTPException(422, f"{field} can't be empty")
            setattr(item, field, getattr(body, field))
    if "due_date" in sent:
        item.due_date = body.due_date
    if "status" in sent and body.status is not None and body.status != item.status:
        item.status = body.status
        item.done_at = now if body.status == "done" else None
        today = _today(request)
        if body.status == "dropped" and item.frog_day and item.frog_day >= today:
            item.frog_day = None  # a new frog is picked
    item.updated_at = now
    await db.commit()
    return store.out(item, _today(request), now)


@router.delete("/{item_id}")
async def delete_todo(item_id: uuid.UUID, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    item = await _item(db, caller, item_id)
    await db.delete(item)
    await db.commit()
    return {"status": "deleted"}
