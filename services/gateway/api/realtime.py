"""/api/ws for one user: the bus's broadcasts, filtered by that user's access (core/access.py).

An `access_update` broadcast (an admin changed this user, or the floor plan moved devices between
rooms) reloads the filter; if the account was disabled or deleted, or the cookie revoked, the
socket closes.
"""
import asyncio
import logging
import uuid

from fastapi import WebSocket, WebSocketDisconnect, status
from sqlalchemy import select

from shared.database.core import AsyncSessionLocal
from shared.database.models import Routine, User
from api.auth import cookie_user
from core.access import Access, VIEW, load_access
from core.mqtt_bus import INTERNAL_KEYS

logger = logging.getLogger(__name__)

DEVICE_TYPES = {"device_update", "device_delete", "ota_result", "curve_update"}


async def _reload(app, token: str) -> Access | None:
    """The access of the cookie this socket opened with, or None once the account is disabled or
    deleted, or that cookie was revoked (logged out, password changed, signed out elsewhere)."""
    async with AsyncSessionLocal() as db:
        user = await cookie_user(app, db, token)
        return await load_access(db, user) if user else None


class _RoutineOwners:
    """routine id -> (owner id, private), looked up once per routine (members only see their own
    runs; a health reminder's runs only its owner, api/routine_routes.py _private)."""

    def __init__(self):
        self._owner: dict[str, tuple[str | None, bool]] = {}

    async def lookup(self, routine_id: str) -> tuple[str | None, bool]:
        if routine_id not in self._owner:
            try:
                async with AsyncSessionLocal() as db:
                    row = (await db.execute(
                        select(Routine.owner_user_id, Routine.preset).where(Routine.id == uuid.UUID(routine_id))
                    )).one_or_none()
                self._owner[routine_id] = ((str(row[0]), bool(row[1] and row[1].startswith(("health:", "todo:"))))
                                           if row else (None, False))
            except ValueError:
                self._owner[routine_id] = (None, False)
        return self._owner[routine_id]


async def _visible(access: Access, msg: dict, owners: _RoutineOwners) -> dict | None:
    """The message as this user may see it, or None to drop it."""
    kind = msg.get("type")
    if kind == "routine_run" and msg.get("status") != "deleted":
        owner, private = await owners.lookup(str(msg.get("routine_id")))
        if owner != str(access.user_id) and (private or not access.is_admin):
            return None
        return msg
    if access.is_admin:
        return msg
    if kind in DEVICE_TYPES:
        return msg if access.device_level(str(msg.get("device"))) >= VIEW else None
    if kind == "groups_update":
        return {**msg, "groups": access.filter_groups(msg.get("groups") or [])}
    if kind == "room_update":
        return msg if access.room_level(str(msg.get("room"))) else None
    if kind == "presence_update":
        return msg if access.target_level(str(msg.get("device"))) >= VIEW else None
    if kind == "routine_run":
        return msg  # deleted: just an id; the routine is gone either way
    return msg  # anything new that isn't about a device or a person


async def filtered_stream(websocket: WebSocket, user: User, token: str, keepalive_s: float, keepalive_msg: str) -> None:
    bus = websocket.app.state.bus
    async with AsyncSessionLocal() as db:
        access = await load_access(db, user)
    owners = _RoutineOwners()
    queue = bus.subscribe()
    try:
        while True:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=keepalive_s)
            except asyncio.TimeoutError:
                # Quiet house: send a keepalive so the browser can tell a live socket from a
                # half-open one (phone slept, network changed) and reconnect. A failed send
                # here also drops a dead client's subscriber queue.
                await websocket.send_text(keepalive_msg)
                continue
            if msg.get("type") == "access_update":
                if msg.get("user") in (None, str(user.id)):
                    new = await _reload(websocket.app, token)
                    if new is None:
                        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                        return
                    access = new
                    if msg.get("user"):
                        # Tell this user's browser to refetch what it shows.
                        await websocket.send_json({"type": "access_update"})
                continue
            out = await _visible(access, msg, owners)
            if out is not None:
                await websocket.send_json({k: v for k, v in out.items() if k not in INTERNAL_KEYS})
    except WebSocketDisconnect:
        pass
    except asyncio.CancelledError:
        raise
    finally:
        bus.unsubscribe(queue)
