"""Calendar settings (/api/calendar): the per-person switch and setting up a phone (docs/calendar.md).

- Off for everyone until they turn it on (Settings → Connections). Turning it on makes their folder in
  Radicale, with Personal and Birthdays calendars. Turning it off keeps their events; phones stop
  syncing until it's back on.
- Everything here is browser-only: not the assistant, not an API token.
- A phone signs in with a calendar password: an API token with scope "caldav", which only /dav
  accepts (api/dav_routes.py). It's shown once, and listed and revoked with the other tokens.
- The iPhone setup profile (.mobileconfig) carries that password, so it's never stored: it's kept
  in memory for a few minutes under a random code, for the phone to open in Safari. It can be
  opened again until it expires, because a first try in the wrong place (the home-screen app's
  in-app browser can't install profiles) would otherwise use it up.
"""
import os
import plistlib
import secrets
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_session_user
from api.token_routes import MAX_TOKENS_PER_USER
from calendars import radicale
from core.api_tokens import SCOPE_CALDAV, hash_token, new_token
from core.security import token_source
from shared.database.core import get_db
from shared.database.models import ApiToken, CalendarProfile, User

router = APIRouter(prefix="/api/calendar", tags=["Calendar"])

CALENDAR_OFF = "Calendar is turned off for this account (Settings → Connections)."
PROFILE_TTL_S = 300
_profiles: dict[str, tuple[float, bytes]] = {}  # code → (expires, .mobileconfig)


async def browser(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """The browser session only (not the assistant)."""
    user = await get_session_user(request, db)
    if token_source(request.cookies.get("access_token", "")) is not None:
        raise HTTPException(403, "Only you can do this, in the app.")
    return user


async def calendar_on(db: AsyncSession, user_id: uuid.UUID) -> bool:
    return bool(await db.scalar(select(CalendarProfile.enabled).where(CalendarProfile.user_id == user_id)))


# ---------------------------------------------------------------- on/off

class EnabledIn(BaseModel):
    enabled: bool


@router.get("/enabled")
async def read_enabled(user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    return {"enabled": await calendar_on(db, user.id)}


@router.put("/enabled")
async def write_enabled(body: EnabledIn, user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    if body.enabled:
        try:
            await radicale.provision(str(user.id))
        except radicale.Unavailable:
            raise HTTPException(503, "The calendar server isn't answering. Try again in a minute.")
    p = await db.get(CalendarProfile, user.id)
    if p is None:
        p = CalendarProfile(user_id=user.id)
        db.add(p)
    p.enabled = body.enabled
    await db.commit()
    return {"enabled": body.enabled}


# ---------------------------------------------------------------- phones

class PhoneIn(BaseModel):
    name: str = Field(default="iPhone calendar", min_length=1, max_length=100)


def _server(request: Request) -> tuple[str, int]:
    """The name phones should use: the Tailscale certificate's (TLS_HOST), not whatever address
    this browser happens to use, which may not match the certificate."""
    host = os.environ.get("TLS_HOST", "").strip() or request.url.hostname or "localhost"
    return host, request.url.port or 8000


def _mobileconfig(host: str, port: int, username: str, password: str, user_id: str) -> bytes:
    # The same identifier for the same person, so installing a new profile replaces the old one.
    ident = f"os.smarthome.calendar.{user_id}"
    account = {
        "PayloadType": "com.apple.caldav.account",
        "PayloadVersion": 1,
        "PayloadIdentifier": f"{ident}.account",
        "PayloadUUID": str(uuid.uuid4()).upper(),
        "PayloadDisplayName": "Home calendar",
        "CalDAVAccountDescription": "Home",
        "CalDAVHostName": host,
        "CalDAVPort": port,
        "CalDAVUseSSL": True,
        "CalDAVPrincipalURL": f"https://{host}:{port}{radicale.DAV_PREFIX}/{user_id}/",
        "CalDAVUsername": username,
        "CalDAVPassword": password,
    }
    return plistlib.dumps({
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": ident,
        "PayloadUUID": str(uuid.uuid4()).upper(),
        "PayloadDisplayName": "Home calendar",
        "PayloadDescription": "Adds your calendar on the home hub to the Calendar app.",
        "PayloadRemovalDisallowed": False,
        "PayloadContent": [account],
    })


def _keep_profile(data: bytes) -> str:
    now = time.monotonic()
    for code in [c for c, (exp, _) in _profiles.items() if exp < now]:
        del _profiles[code]
    code = secrets.token_urlsafe(24)
    _profiles[code] = (now + PROFILE_TTL_S, data)
    return code


@router.post("/phones")
async def add_phone(body: PhoneIn, request: Request, user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    """A new calendar password, returned once, with the server details and a short-lived link to
    the iPhone setup profile."""
    if not await calendar_on(db, user.id):
        raise HTTPException(403, CALENDAR_OFF)
    count = await db.scalar(select(func.count()).select_from(ApiToken).where(ApiToken.user_id == user.id))
    if count >= MAX_TOKENS_PER_USER:
        raise HTTPException(400, f"You already have {MAX_TOKENS_PER_USER} tokens and calendar passwords; revoke one first.")
    password = new_token()
    db.add(ApiToken(user_id=user.id, name=body.name.strip(), token_hash=hash_token(password),
                    prefix=password[:9], scope=SCOPE_CALDAV))
    await db.commit()

    host, port = _server(request)
    code = _keep_profile(_mobileconfig(host, port, user.username, password, str(user.id)))
    return {
        "server": f"https://{host}:{port}{radicale.DAV_PREFIX}/",
        "username": user.username,
        "password": password,
        "profile_url": f"/api/calendar/profile/{code}",
        "profile_expires_s": PROFILE_TTL_S,
    }


@router.get("/profile/{code}")
async def download_profile(code: str):
    """The iPhone setup profile. No login: the code is the secret, and it's opened in Safari (which
    may not have the app's cookie). It expires after a few minutes."""
    found = _profiles.get(code)
    if found is None or found[0] < time.monotonic():
        _profiles.pop(code, None)
        raise HTTPException(404, "This setup link has expired. Make a new one in Settings → Connections → Calendar.")
    return Response(content=found[1], media_type="application/x-apple-aspen-config",
                    headers={"Content-Disposition": 'attachment; filename="Home calendar.mobileconfig"',
                             "Cache-Control": "no-store"})
