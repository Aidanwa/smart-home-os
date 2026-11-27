"""Who can do what. Admins can do everything. Members have:
- abilities (`users.permissions`, each a bool): routines (routines and day curves), assistant
  (Agent tab and voice), devices (pair, rename, remove, firmware, groups: changes to the Zigbee
  network), home (rooms, floor plan, home profile);
- device access (`user_device_access`): scope "all", "room:<zone id>" or "device:<ieee>", each
  "view" (state and readings) or "control" (also commands and the device's settings). A device's
  level is the highest grant covering it; none = hidden.
- who's home (same table, level "view"): scope "presence:all" (everyone) or "presence:<user id>".
  A member always sees their own. The household summary (anyone/everyone home) is visible only to
  someone who can see every other active account, since it gives the others away.

Derived levels: a group needs that level on every member (an empty group is admin-only); a room's
occupancy (`room:<id>`) needs the room or "all". Enforced in the gateway only: the agent calls the gateway as the chatting user, so it
inherits the same view, and the scheduler checks a routine owner's access before each device step.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.core import get_db
from shared.database.models import DevicePlacement, User, UserDeviceAccess

PERMISSIONS = ("routines", "assistant", "devices", "home")
ROLES = ("admin", "member")
NONE, VIEW, CONTROL = 0, 1, 2
LEVELS = {"view": VIEW, "control": CONTROL}
LEVEL_NAMES = {NONE: "none", VIEW: "view", CONTROL: "control"}
PERM_LABELS = {
    "routines": "edit routines and day curves",
    "assistant": "use the assistant",
    "devices": "manage devices",
    "home": "edit rooms and the home profile",
}


@dataclass
class Access:
    user_id: uuid.UUID
    is_admin: bool
    perms: dict = field(default_factory=dict)
    grants: dict[str, int] = field(default_factory=dict)      # scope -> level
    placements: dict[str, str] = field(default_factory=dict)  # ieee -> zone id
    others: set[str] = field(default_factory=set)              # other active users' ids (members only)

    def can(self, perm: str) -> bool:
        return self.is_admin or bool(self.perms.get(perm))

    def device_level(self, ieee: str) -> int:
        if self.is_admin:
            return CONTROL
        best = max(self.grants.get("all", NONE), self.grants.get(f"device:{ieee}", NONE))
        zone = self.placements.get(ieee)
        if zone:
            best = max(best, self.grants.get(f"room:{zone}", NONE))
        return best

    def room_level(self, zone_id: str) -> int:
        if self.is_admin:
            return CONTROL
        return max(self.grants.get("all", NONE), self.grants.get(f"room:{zone_id}", NONE))

    def target_level(self, key: str) -> int:
        """A routine trigger/condition key: an IEEE, `room:<id>` or `presence:<…>`."""
        if key.startswith("room:"):
            return VIEW if self.room_level(key[5:]) else NONE
        if key.startswith("presence:"):
            who = key[len("presence:"):]
            ok = self.can_see_household() if who == "household" else self.can_see_person(who)
            return VIEW if ok else NONE
        return self.device_level(key)

    def can_see_person(self, user_id: str) -> bool:
        return (self.is_admin or str(user_id) == str(self.user_id)
                or "presence:all" in self.grants or f"presence:{user_id}" in self.grants)

    def can_see_household(self) -> bool:
        return self.is_admin or "presence:all" in self.grants or all(self.can_see_person(u) for u in self.others)

    def filter_presence(self, snap: dict) -> dict:
        """GET /api/presence for this user: the people they may see, and the household summary
        only if they may see everyone."""
        visible = self.can_see_household()
        if self.is_admin:
            return {**snap, "household_visible": True}
        return {
            "people": [p for p in snap.get("people") or [] if self.can_see_person(p.get("user_id"))],
            "household": snap.get("household") if visible else None,
            "household_visible": visible,
        }

    def group_level(self, group: dict) -> int:
        if self.is_admin:
            return CONTROL
        members = [m.get("ieee_address") for m in group.get("members") or [] if m.get("ieee_address")]
        if not members:
            return NONE
        return min(self.device_level(m) for m in members)

    # --- filters for lists the API returns -----------------------------------------------

    def filter_twin(self, twin: dict) -> dict:
        if self.is_admin:
            return twin
        return {k: v for k, v in twin.items() if self.device_level(k) >= VIEW}

    def annotate_twin(self, twin: dict) -> dict:
        """filter_twin, plus each device's level as `access` (members only), for the UI."""
        if self.is_admin:
            return twin
        return {k: {**v, "access": LEVEL_NAMES[lvl]} for k, v in twin.items()
                if isinstance(v, dict) and (lvl := self.device_level(k)) >= VIEW}

    def filter_groups(self, groups: list) -> list:
        if self.is_admin or not isinstance(groups, list):
            return groups
        return [g for g in groups if isinstance(g, dict) and self.group_level(g) >= VIEW]

    def filter_rooms(self, rooms: dict) -> dict:
        if self.is_admin:
            return rooms
        out = {}
        for rid, room in rooms.items():
            if self.room_level(rid):
                out[rid] = room
            elif isinstance(room, dict) and self.has_device_in(rid):
                # Only some of its devices are granted: the name (devices are shown by room), but
                # not who's in there.
                out[rid] = {**room, "occupied": None, "sensors": []}
        return out

    def has_device_in(self, zone_id: str) -> bool:
        return any(z == zone_id and self.device_level(i) for i, z in self.placements.items())

    def public(self) -> dict:
        """What /api/auth/me tells the frontend (it hides what the member can't use)."""
        return {
            "role": "admin" if self.is_admin else "member",
            "permissions": {p: self.can(p) for p in PERMISSIONS},
        }


def admin_access(user_id: uuid.UUID) -> Access:
    return Access(user_id=user_id, is_admin=True)


async def load_access(db: AsyncSession, user: User) -> Access:
    if user.role == "admin":
        return admin_access(user.id)
    grants = {
        row.scope: LEVELS.get(row.level, NONE)
        for row in (await db.execute(select(UserDeviceAccess).where(UserDeviceAccess.user_id == user.id))).scalars()
    }
    rows = await db.execute(select(DevicePlacement.ieee_address, DevicePlacement.zone_id)
                            .where(DevicePlacement.zone_id.is_not(None)))
    placements = {ieee: str(zone) for ieee, zone in rows.all()}
    others = {str(i) for i in (await db.execute(
        select(User.id).where(User.is_active == True, User.id != user.id))).scalars()}  # noqa: E712
    return Access(user_id=user.id, is_admin=False, perms=dict(user.permissions or {}),
                  grants=grants, placements=placements, others=others)


async def load_access_for(db: AsyncSession, user_id: uuid.UUID) -> Access | None:
    """For code with no request (the scheduler). None: no such active user."""
    user = (await db.execute(select(User).where(User.id == user_id, User.is_active == True))).scalar_one_or_none()  # noqa: E712
    return await load_access(db, user) if user else None


# --- FastAPI dependencies ------------------------------------------------------------------

async def get_access(request: Request, db: AsyncSession = Depends(get_db)) -> Access:
    # Imported here: api.auth imports nothing from core.access, but keep the edge one-way.
    from api.auth import get_current_user
    cached = getattr(request.state, "access", None)
    if cached is not None:
        return cached
    user = await get_current_user(request, db)
    access = await load_access(db, user)
    request.state.access = access
    return access


def forbidden(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Your account isn't allowed to {what}.")


async def require_admin(access: Access = Depends(get_access)) -> Access:
    if not access.is_admin:
        raise forbidden("manage accounts")
    return access


def require_perm(perm: str):
    async def dep(access: Access = Depends(get_access)) -> Access:
        if not access.can(perm):
            raise forbidden(PERM_LABELS.get(perm, perm))
        return access
    return dep


# --- device and group checks -----------------------------------------------------------------

def resolve_ieee(bus, device_id: str) -> str:
    return bus._device_registry.get(device_id, device_id)


def check_device(access: Access, ieee: str, need: int) -> None:
    """404 when the member can't see the device (so hidden devices stay hidden), 403 when they
    can see it but need control."""
    level = access.device_level(ieee)
    if level >= need:
        return
    if level == NONE:
        raise HTTPException(status_code=404, detail="Device not found.")
    raise forbidden("control this device")


async def groups_from_redis(bus) -> list:
    raw = await bus.redis.get("gateway:groups")
    try:
        groups = json.loads(raw) if raw else []
    except ValueError:
        groups = []
    return groups if isinstance(groups, list) else []


async def check_group(access: Access, bus, name: str, need: int) -> None:
    if access.is_admin:
        return
    group = next((g for g in await groups_from_redis(bus) if g.get("friendly_name") == name), None)
    level = access.group_level(group) if group else NONE
    if level >= need:
        return
    if level == NONE:
        raise HTTPException(status_code=404, detail="Group not found.")
    raise forbidden("control this group")


def broadcast_access_changed(bus, user_id: uuid.UUID | None = None) -> None:
    """Tell open /api/ws sockets to reload their filter (None: everyone's, e.g. placements moved)."""
    if bus is not None:
        bus.broadcast({"type": "access_update", "user": str(user_id) if user_id else None})
