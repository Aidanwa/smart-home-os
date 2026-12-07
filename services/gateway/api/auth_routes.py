from collections import deque
import time

from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from pydantic import BaseModel, Field
import uuid
from typing import Dict, Any
import logging

from shared.database.core import get_db
from shared.database.models import User, UserPreference, UserSecret, LogicalZone, DevicePlacement
from api.auth import cookie_user, get_current_user, get_session_user, revoke_cookie
from calendars import radicale
from core.access import Access, broadcast_access_changed, get_access, require_perm
from core.security import hash_password, verify_password, create_access_token, token_source
from shared.security import encrypt_secret

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/api/auth", tags=["Identity"])
platform_router = APIRouter(prefix="/api/platform", tags=["Platform Config"])

# --- Schemas ---
class UserAuthRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8)

class UserUpdateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str | None = Field(default=None, min_length=8)

class PreferenceUpdateRequest(BaseModel):
    ui_settings: dict | None = None
    agent_settings: dict | None = None

class SecretSaveRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=50)
    credentials: str

class ZoneCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    zone_type: str = "room"
    display_order: int = 0

class PlacementUpdateRequest(BaseModel):
    zone_id: uuid.UUID | None = None
    pos_x: float = 0.0
    pos_y: float = 0.0
    pos_z: float = 0.0

# ====================================================================================
# Identity Routes
# ====================================================================================

@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(request: UserAuthRequest, db: AsyncSession = Depends(get_db)):
    """Only for setting up a new hub: works while there are no accounts, and that first account
    is the admin. After that, admins create accounts (Settings → Admin, api/admin_routes.py)."""
    if await db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(status_code=403, detail="Sign-up is closed. Ask an admin to create an account for you.")

    new_user = User(username=request.username, hashed_password=hash_password(request.password),
                    role="admin", permissions={})
    db.add(new_user)
    await db.flush()  # Extract the newly generated UUID safely before committing
    
    # Guarantee that unstructured document bags are cleanly prepared
    default_prefs = UserPreference(user_id=new_user.id, ui_settings={}, agent_settings={})
    db.add(default_prefs)
    
    await db.commit()
    logger.info(f"New user registered with username: {request.username} and ID: {new_user.id}")
    return {"status": "success", "message": f"Identity '{request.username}' initialized successfully."}

LOGIN_RATE_LIMIT = 10        # attempts...
LOGIN_RATE_WINDOW = 60.0     # ...per this many seconds, per client IP
_login_attempts: dict[str, deque[float]] = {}

def _check_login_rate(client_ip: str) -> None:
    """Sliding-window limiter, in memory (single uvicorn worker). Counts every
    attempt, successful or not. Resets on gateway restart, which is acceptable."""
    now = time.monotonic()
    cutoff = now - LOGIN_RATE_WINDOW

    # Drop IPs whose window has fully expired so the dict can't grow unbounded.
    for ip in [ip for ip, q in _login_attempts.items() if q[-1] < cutoff]:
        del _login_attempts[ip]

    attempts = _login_attempts.setdefault(client_ip, deque())
    while attempts and attempts[0] < cutoff:
        attempts.popleft()

    if len(attempts) >= LOGIN_RATE_LIMIT:
        retry_after = int(attempts[0] + LOGIN_RATE_WINDOW - now) + 1
        logger.warning(f"Login rate limit hit for {client_ip}")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Try again in a minute.",
            headers={"Retry-After": str(retry_after)},
        )
    attempts.append(now)

@auth_router.get("/setup")
async def setup_status(db: AsyncSession = Depends(get_db)):
    """Lets the login screen offer "Create the first account" on a hub with no accounts yet."""
    return {"needs_first_account": not await db.scalar(select(func.count()).select_from(User))}


@auth_router.post("/login")
async def login_user(request: UserAuthRequest, response: Response, http_request: Request, db: AsyncSession = Depends(get_db)):
    _check_login_rate(http_request.client.host if http_request.client else "unknown")
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()
    
    if not user or not verify_password(request.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credential combination.")
        
    if not user.is_active:
        raise HTTPException(status_code=401, detail="This account profile is currently disabled.")
        
    _set_login_cookie(response, user)
    logger.info(f"User '{user.username}' authenticated successfully. Access token issued.")
    return {"status": "success", "username": user.username}


def _set_login_cookie(response: Response, user: User) -> None:
    response.set_cookie(
        key="access_token",
        value=create_access_token(str(user.id), user.session_version),
        httponly=True,
        samesite="strict",
        secure=True,  # Gateway is HTTPS-only (Tailscale cert); browsers also accept this on http://localhost
        max_age=60 * 24 * 30 * 60,  # 30-day duration matching access token expiry configurations
        path="/",
    )


async def _sign_out_everywhere_else(request: Request, response: Response, db: AsyncSession, user: User) -> None:
    """Revoke every login cookie this account has (raise session_version), then give this browser
    a new one. Open live-update sockets on other devices close (api/realtime.py)."""
    user.session_version += 1
    await db.commit()
    _set_login_cookie(response, user)
    broadcast_access_changed(getattr(request.app.state, "bus", None), user.id)


@auth_router.post("/logout")
async def logout_user(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Revokes this browser's login cookie, not just deletes it, so a copy of it stops working too."""
    token = request.cookies.get("access_token")
    try:
        revoked = not token or await revoke_cookie(request.app, token)
    except Exception as e:  # Redis unreachable: fall back to signing out everywhere
        logger.warning("Couldn't record the logout (%s)", type(e).__name__)
        revoked = False
    if not revoked:
        # A cookie from before per-cookie logout: only signing out everywhere revokes it.
        user = await cookie_user(request.app, db, token)
        if user is not None:
            user.session_version += 1
            await db.commit()
            broadcast_access_changed(getattr(request.app.state, "bus", None), user.id)
    response.delete_cookie(key="access_token", samesite="strict", httponly=True, secure=True, path="/")
    logger.info(f"User logged out successfully.")

    return {"status": "success", "message": "Active session cleared successfully."}


@auth_router.post("/sign-out-others")
async def sign_out_other_devices(request: Request, response: Response,
                                 user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    """Settings → Account: every other browser (and any copied cookie) has to log in again. Only the
    browser itself, not the assistant."""
    if token_source(request.cookies.get("access_token", "")) is not None:
        raise HTTPException(status_code=403, detail="Only you can do this, in the app.")
    await _sign_out_everywhere_else(request, response, db, user)
    logger.info(f"User {user.id} signed out their other devices.")
    return {"status": "success"}

@auth_router.get("/me")
async def get_current_identity(current_user: User = Depends(get_current_user), access: Access = Depends(get_access)):
    """The signed-in user, with their role and abilities (the frontend hides what they can't use)."""
    return {
        "status": "success",
        "user": {
            "id": str(current_user.id),
            "username": current_user.username,
            **access.public(),
        }
    }

@auth_router.put("/me")
async def update_current_identity(
    request: UserUpdateRequest,
    http: Request,
    response: Response,
    current_user: User = Depends(get_session_user),
    db: AsyncSession = Depends(get_db)
):
    """Update the signed-in user's username and/or password. A new password signs out every other
    browser; this one gets a new cookie and stays signed in."""
    new_username = request.username.strip()
    if len(new_username) < 3:
        raise HTTPException(status_code=422, detail="Username must be at least 3 characters.")

    if new_username != current_user.username:
        result = await db.execute(select(User).where(User.username == new_username, User.id != current_user.id))
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="That username is already taken.")
        current_user.username = new_username

    if request.password:
        current_user.hashed_password = hash_password(request.password)
        await _sign_out_everywhere_else(http, response, db, current_user)
    else:
        await db.commit()
    logger.info(f"User {current_user.id} updated account details.")
    return {
        "status": "success",
        "user": {"id": str(current_user.id), "username": current_user.username}
    }

@auth_router.delete("/me")
async def delete_account(
    response: Response,
    user = Depends(get_session_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Permanently deletes the user account.
    SQLAlchemy cascades will wipe their preferences and secrets automatically.
    """
    if user.role == "admin" and await _admin_count(db) <= 1:
        raise HTTPException(status_code=400, detail="You're the only admin. Make someone else an admin first.")
    try:
        user_id = str(user.id)
        await db.delete(user)
        await db.commit()
        await radicale.delete_user(user_id)  # best effort: logs if it can't

        # Clear the ambient auth cookie
        response.delete_cookie(
            key="access_token",
            path="/",
            httponly=True,
            samesite="strict",
            secure=True,
        )
        
        return {"status": "success", "message": "Account permanently deleted."}
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete account: {str(e)}")

async def _admin_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active == True))  # noqa: E712

# ====================================================================================
# User Preferences & Cryptographic Vault Management
# ====================================================================================

@platform_router.get("/preferences")
async def get_preferences(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(UserPreference).where(UserPreference.user_id == current_user.id))
    prefs = result.scalar_one_or_none()
    return prefs or {"ui_settings": {}, "agent_settings": {}}

# Whether the assistant may use your health numbers, calendar or to-do list: only you, in the browser,
# can change it (not an API token, and not the assistant itself). api/health_routes.py,
# api/calendar_event_routes.py and api/todo_routes.py enforce it.
BROWSER_ONLY_AGENT_SETTINGS = ("health_access", "calendar_access", "todo_access")
# Kept by their own routes (browser only, and they pause reminders): api/todo_routes.py.
OWN_ROUTE_UI_SETTINGS = ("todo_enabled", "todo_reminders_paused")


@platform_router.put("/preferences")
async def update_preferences(request: PreferenceUpdateRequest, http: Request, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if request.agent_settings and any(k in request.agent_settings for k in BROWSER_ONLY_AGENT_SETTINGS):
        cookie = http.cookies.get("access_token")
        if not cookie or token_source(cookie) is not None:
            raise HTTPException(status_code=403, detail="The assistant's access to your health, calendar and to-do list can only be changed in the app.")
    if request.ui_settings and any(k in request.ui_settings for k in OWN_ROUTE_UI_SETTINGS):
        raise HTTPException(status_code=400, detail="Turn the to-do list on or off with /api/todos/enabled.")
    result = await db.execute(select(UserPreference).where(UserPreference.user_id == current_user.id))
    prefs = result.scalar_one()
    
    if request.ui_settings is not None:
        prefs.ui_settings = {**prefs.ui_settings, **request.ui_settings}
    if request.agent_settings is not None:
        prefs.agent_settings = {**prefs.agent_settings, **request.agent_settings}
        
    await db.commit()
    return {"status": "success", "message": "User options saved to document bag."}

@platform_router.post("/secrets")
async def save_integration_secret(request: SecretSaveRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # Look for existing provider row to execute clean overwrites
    result = await db.execute(select(UserSecret).where(UserSecret.user_id == current_user.id, UserSecret.provider == request.provider))
    existing_secret = result.scalar_one_or_none()
    
    # Agent's provider_factory calls decrypt_secret() on this value, so it must be Fernet-encrypted
    encrypted_payload = encrypt_secret(request.credentials)

    if existing_secret:
        existing_secret.encrypted_credentials = encrypted_payload
    else:
        new_secret = UserSecret(user_id=current_user.id, provider=request.provider, encrypted_credentials=encrypted_payload)
        db.add(new_secret)
        
    await db.commit()
    logger.info(f"User '{current_user.username}' updated credentials for integration provider: '{request.provider}'")

    return {"status": "success", "message": f"Credentials for integration '{request.provider}' updated."}

# ====================================================================================
# Topology & Layout Engine Nodes
# ====================================================================================

@platform_router.post("/zones")
async def create_zone(request: ZoneCreateRequest, current_user=Depends(require_perm("home")), db: AsyncSession = Depends(get_db)):
    new_zone = LogicalZone(name=request.name, zone_type=request.zone_type, display_order=request.display_order)
    db.add(new_zone)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Zone name naming constraint error or collision.")
    return new_zone

@platform_router.put("/placements/{ieee_address}")
async def update_device_placement(ieee_address: str, request: PlacementUpdateRequest, current_user=Depends(require_perm("home")), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DevicePlacement).where(DevicePlacement.ieee_address == ieee_address))
    placement = result.scalar_one_or_none()
    
    if not placement:
        placement = DevicePlacement(ieee_address=ieee_address)
        db.add(placement)
        
    placement.zone_id = request.zone_id
    placement.pos_x = request.pos_x
    placement.pos_y = request.pos_y
    placement.pos_z = request.pos_z
    
    await db.commit()
    return {"status": "success", "message": f"Topology coordinates updated for standard ID: {ieee_address}"}


