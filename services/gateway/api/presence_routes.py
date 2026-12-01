"""Home / away (core/presence.py).

POST /api/presence/me is what the iPhone Shortcuts automations call (Bearer API token).
The others are for Settings → Presence: everyone's state, a manual override, stop tracking."""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from shared.database.models import User
from api.auth import get_current_user, get_origin
from core import presence
from core.access import Access, get_access
from core.origin import Origin, acting_as

router = APIRouter(prefix="/api/presence", tags=["Presence"])


class PresenceRequest(BaseModel):
    state: Literal["home", "away"]
    # Where the report came from, shown in Settings ("shortcut", "wifi", "app").
    source: str = "shortcut"


def _own_or_admin(user: User, target: uuid.UUID) -> None:
    if user.id != target and user.role != "admin":
        raise HTTPException(403, "Only admins can change someone else's presence.")


async def _set(request: Request, user_id, req: PresenceRequest, origin: Origin) -> dict:
    try:
        with acting_as(origin):
            state = await presence.set_presence(request.app.state.bus, user_id, req.state == "home", req.source[:20] or "shortcut")
    except KeyError:
        raise HTTPException(404, "No such user.")
    return {"status": "success", **state}


@router.get("")
async def get_presence(request: Request, access: Access = Depends(get_access)):
    """Everyone this user may see (an admin decides per member, core/access.py)."""
    return access.filter_presence(await presence.snapshot(request.app.state.bus.redis))


# Fixed path before /{user_id}.
@router.post("/me")
async def set_my_presence(req: PresenceRequest, request: Request, current_user: User = Depends(get_current_user),
                          origin: Origin = Depends(get_origin)):
    return await _set(request, current_user.id, req, origin)


@router.post("/{user_id}")
async def set_presence_for(user_id: uuid.UUID, req: PresenceRequest, request: Request,
                           current_user: User = Depends(get_current_user), origin: Origin = Depends(get_origin)):
    """Manual override (a phone died, someone forgot it): yourself, or anyone if you're an admin."""
    _own_or_admin(current_user, user_id)
    return await _set(request, user_id, req, origin)


@router.delete("/{user_id}")
async def stop_tracking(user_id: uuid.UUID, request: Request, current_user: User = Depends(get_current_user),
                        origin: Origin = Depends(get_origin)):
    _own_or_admin(current_user, user_id)
    with acting_as(origin):
        await presence.forget(request.app.state.bus, user_id)
    return {"status": "success"}
