"""Settings → Admin: accounts, roles, member abilities and device access (core/access.py).

Admin-only, and only with the browser session (never a personal API token), like account
changes. There must always be at least one active admin.
"""
import logging
import re
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_session_user
from calendars import radicale
from core.access import PERMISSIONS, broadcast_access_changed
from core.security import hash_password
from shared.database.core import get_db
from shared.database.models import LogicalZone, Routine, User, UserDeviceAccess, UserPreference

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["Admin"])

IEEE_RE = re.compile(r"^0x[0-9a-fA-F]{16}$")


async def admin_session(user: User = Depends(get_session_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can manage accounts.")
    return user


class Permissions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    routines: bool = False
    assistant: bool = False
    devices: bool = False
    home: bool = False


class CreateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["admin", "member"] = "member"
    permissions: Permissions = Permissions()


class UpdateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str | None = Field(default=None, min_length=3, max_length=50)
    password: str | None = Field(default=None, min_length=8, max_length=200)
    role: Literal["admin", "member"] | None = None
    is_active: bool | None = None
    permissions: Permissions | None = None


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(min_length=3, max_length=100)
    level: Literal["view", "control"]


class SetAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grants: list[Grant] = Field(max_length=500)


async def _active_admins(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active == True))  # noqa: E712


async def _get(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return user


async def _out(db: AsyncSession, u: User, routine_counts: dict | None = None) -> dict:
    grants = (await db.execute(select(UserDeviceAccess).where(UserDeviceAccess.user_id == u.id))).scalars().all()
    if routine_counts is None:
        routine_counts = {u.id: await db.scalar(select(func.count()).select_from(Routine).where(Routine.owner_user_id == u.id))}
    return {
        "id": str(u.id),
        "username": u.username,
        "role": u.role,
        "is_active": bool(u.is_active),
        "created_at": u.created_at.isoformat() if isinstance(u.created_at, datetime) else None,
        "permissions": {p: bool((u.permissions or {}).get(p)) for p in PERMISSIONS},
        "grants": sorted(({"scope": g.scope, "level": g.level} for g in grants), key=lambda g: g["scope"]),
        "routine_count": routine_counts.get(u.id, 0),
    }


def _changed(request: Request, user_id: uuid.UUID):
    broadcast_access_changed(getattr(request.app.state, "bus", None), user_id)


@router.get("/users")
async def list_users(db: AsyncSession = Depends(get_db), _: User = Depends(admin_session)):
    users = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    counts = dict((await db.execute(
        select(Routine.owner_user_id, func.count()).group_by(Routine.owner_user_id))).all())
    return [await _out(db, u, counts) for u in users]


@router.post("/users", status_code=201)
async def create_user(body: CreateUser, db: AsyncSession = Depends(get_db), admin: User = Depends(admin_session)):
    username = body.username.strip()
    if len(username) < 3:
        raise HTTPException(status_code=422, detail="Username must be at least 3 characters.")
    if await db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status_code=400, detail="That username is already taken.")
    user = User(username=username, hashed_password=hash_password(body.password), role=body.role,
                permissions=body.permissions.model_dump() if body.role == "member" else {})
    db.add(user)
    await db.flush()
    db.add(UserPreference(user_id=user.id, ui_settings={}, agent_settings={}))
    await db.commit()
    await db.refresh(user)
    logger.info("Admin %s created account %s (%s)", admin.username, user.username, user.role)
    return await _out(db, user)


@router.patch("/users/{user_id}")
async def update_user(user_id: uuid.UUID, body: UpdateUser, request: Request,
                      db: AsyncSession = Depends(get_db), admin: User = Depends(admin_session)):
    user = await _get(db, user_id)
    loses_admin = user.role == "admin" and user.is_active and (
        body.role == "member" or body.is_active is False)
    if loses_admin and await _active_admins(db) <= 1:
        raise HTTPException(status_code=400, detail="There has to be at least one active admin.")

    if body.username is not None and body.username.strip() != user.username:
        name = body.username.strip()
        if len(name) < 3:
            raise HTTPException(status_code=422, detail="Username must be at least 3 characters.")
        if await db.scalar(select(User).where(User.username == name, User.id != user.id)):
            raise HTTPException(status_code=400, detail="That username is already taken.")
        user.username = name
    if body.password:
        user.hashed_password = hash_password(body.password)
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password or body.is_active is False:
        # Their existing logins stop working, and stay dead if the account is turned back on.
        user.session_version += 1
    if body.permissions is not None:
        user.permissions = body.permissions.model_dump()
    await db.commit()
    await db.refresh(user)
    logger.info("Admin %s updated account %s", admin.username, user.username)
    _changed(request, user.id)
    await _reload_scheduler(request)
    return await _out(db, user)


@router.put("/users/{user_id}/access")
async def set_access(user_id: uuid.UUID, body: SetAccess, request: Request,
                     db: AsyncSession = Depends(get_db), admin: User = Depends(admin_session)):
    user = await _get(db, user_id)
    zone_ids = {str(z) for z in (await db.execute(select(LogicalZone.id))).scalars()}
    user_ids = {str(u) for u in (await db.execute(select(User.id))).scalars()}
    rows: dict[str, str] = {}
    for g in body.grants:
        scope = g.scope.strip()
        if scope == "all":
            pass
        elif scope.startswith("room:"):
            if scope[5:] not in zone_ids:
                raise HTTPException(status_code=422, detail="One of those rooms doesn't exist any more.")
        elif scope.startswith("presence:"):
            who = scope[len("presence:"):]
            if who != "all" and who not in user_ids:
                raise HTTPException(status_code=422, detail="One of those people doesn't have an account any more.")
            if who == str(user.id):
                continue  # everyone sees themselves
            g = Grant(scope=scope, level="view")
        elif scope.startswith("device:"):
            if not IEEE_RE.match(scope[7:]):
                raise HTTPException(status_code=422, detail=f"'{scope[7:]}' isn't a device address.")
            scope = "device:" + scope[7:].lower()
        else:
            raise HTTPException(status_code=422, detail=f"Unknown access scope '{scope}'.")
        rows[scope] = g.level  # a repeated scope keeps the last level
    await db.execute(delete(UserDeviceAccess).where(UserDeviceAccess.user_id == user.id))
    db.add_all(UserDeviceAccess(user_id=user.id, scope=s, level=lvl) for s, lvl in rows.items())
    await db.commit()
    logger.info("Admin %s set %d access grant(s) for %s", admin.username, len(rows), user.username)
    _changed(request, user.id)
    await _reload_scheduler(request)
    return await _out(db, user)


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: uuid.UUID, request: Request,
                      db: AsyncSession = Depends(get_db), admin: User = Depends(admin_session)):
    user = await _get(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Delete your own account from Settings → Account.")
    if user.role == "admin" and user.is_active and await _active_admins(db) <= 1:
        raise HTTPException(status_code=400, detail="There has to be at least one active admin.")
    await db.delete(user)  # cascades: preferences, secrets, tokens, push subscriptions, routines and runs
    await db.commit()
    logger.info("Admin %s deleted account %s", admin.username, user.username)
    await radicale.delete_user(str(user_id))
    _changed(request, user.id)
    await _reload_scheduler(request)


async def _reload_scheduler(request: Request):
    """Their routines may have gone (deleted account) or lost devices; rebuild the schedule."""
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        return
    try:
        await scheduler.reload_all()
    except Exception:
        logger.exception("Scheduler reload after an account change failed")

