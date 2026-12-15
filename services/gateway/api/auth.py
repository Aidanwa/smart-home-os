import logging
import time
import uuid
from fastapi import Request, HTTPException, status, Depends, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from shared.database.core import get_db, AsyncSessionLocal
from shared.database.models import User
from core.origin import Origin
from core.security import create_access_token, decode_claims as decode_access_claims, token_source
from core.api_tokens import bearer_from_header, resolve as resolve_api_token

logger = logging.getLogger(__name__)

async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """
    HTTP route dependency ensuring incoming cookie payloads resolve
    to an active relational User record.
    Also accepts a personal API token (`Authorization: Bearer shos_…`, see core/api_tokens.py).
    """
    if not request.cookies.get("access_token"):
        bearer = bearer_from_header(request.headers.get("authorization"))
        if bearer:
            user_uuid = await resolve_api_token(bearer)
            if user_uuid is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API token not recognised (revoked?).")
            return await _active_user(db, user_uuid)
    return await get_session_user(request, db)


async def get_origin(request: Request, user: User = Depends(get_current_user)) -> Origin:
    """Who is making this request and how, for the history only (core/origin.py). Like
    get_current_user, the cookie wins over an API token. "shortcut" means any API token, "claude" the
    Claude connector."""
    cookie = request.cookies.get("access_token")
    if cookie:
        claims = decode_access_claims(cookie) or {}
        if claims.get("src") == "agent":
            # The agent acting for a Claude connection (/mcp) marks its cookie with `conn`.
            cause = "claude" if claims.get("conn") else "assistant"
        else:
            cause = "app"
    else:
        cause = "shortcut"
    return Origin(cause, actor_id=str(user.id))


async def agent_cookie_for(request: Request) -> str | None:
    """For the /api/agent proxy: the Cookie header to forward. The browser's own cookie passes
    through; a personal API token is swapped for a 5-minute session JWT, because the agent only
    reads the cookie (and the token itself never leaves the gateway). None: no usable login."""
    raw_cookie = request.headers.get("cookie")
    if request.cookies.get("access_token"):
        return raw_cookie
    bearer = bearer_from_header(request.headers.get("authorization"))
    if not bearer:
        return raw_cookie
    user_uuid = await resolve_api_token(bearer)
    if user_uuid is None:
        return None
    async with AsyncSessionLocal() as db:
        try:
            user = await _active_user(db, user_uuid)
        except HTTPException:
            return None
    # src="token": the agent then keeps this chat apart and offers no health reading (core/security.py).
    token = create_access_token(str(user_uuid), user.session_version, minutes=5, src="token")
    return f"access_token={token}"


async def get_session_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """Like get_current_user, but only the browser's session cookie counts, never an API token.
    For account changes and token management, so a leaked token can't mint more tokens, change
    the password or delete the account."""
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session context missing. Authentication required."
        )
    user = await cookie_user(request.app, db, token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired or was signed out."
        )
    return user


REVOKED_PREFIX = "gateway:revoked_session:"  # + a cookie's jti, kept until the cookie would expire


async def cookie_user(app, db: AsyncSession, token: str) -> User | None:
    """The active user a login cookie belongs to, or None if it's invalid, expired or revoked:
    made before the user's session_version was raised, or logged out (its jti is in Redis)."""
    claims = decode_access_claims(token)
    if claims is None:
        return None
    try:
        user_uuid = uuid.UUID(str(claims.get("sub")))
    except ValueError:
        return None
    user = (await db.execute(select(User).where(User.id == user_uuid, User.is_active == True))).scalar_one_or_none()  # noqa: E712
    if user is None or not _current(user, claims) or await _logged_out(app, claims):
        return None
    return user


def _current(user: User, claims: dict) -> bool:
    # The agent's own 5-minute cookies (src "agent", services/agent/tools/gateway_api.py) carry no
    # version. It makes them only while answering someone the gateway has just let in (the
    # /api/agent proxy checks the browser's cookie here), and nothing else can reach the agent.
    # A cookie from before versions existed has none either: it counts as 0.
    if claims.get("src") == "agent":
        return True
    return claims.get("sv", 0) == user.session_version


async def _logged_out(app, claims: dict) -> bool:
    jti = claims.get("jti")
    bus = getattr(app.state, "bus", None)
    if not jti or bus is None:
        return False
    try:
        return bool(await bus.redis.exists(REVOKED_PREFIX + str(jti)))
    except Exception as e:
        # The cookie is already gone from the browser that logged out; don't lock the house out.
        logger.warning("Couldn't check for a logged-out session (%s)", type(e).__name__)
        return False


async def revoke_cookie(app, token: str) -> bool:
    """Log out this one cookie. False if it has no jti (made before they existed): then only
    raising the user's session_version can revoke it."""
    claims = decode_access_claims(token)
    if claims is None:
        return True  # already useless
    jti, ttl = claims.get("jti"), int(claims.get("exp", 0) - time.time())
    if not jti:
        return False
    if ttl > 0:
        await app.state.bus.redis.set(REVOKED_PREFIX + str(jti), "1", ex=ttl)
    return True


async def _active_user(db: AsyncSession, user_uuid: uuid.UUID) -> User:
    result = await db.execute(select(User).where(User.id == user_uuid, User.is_active == True))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated context matches an inactive or non-existent profile."
        )
    return user

async def get_ws_authenticated_user(websocket: WebSocket) -> User | None:
    """The user of a WebSocket's login cookie, or None (same checks as get_session_user)."""
    token = websocket.cookies.get("access_token")
    if not token:
        return None
    try:
        # WebSockets hold connections outside route lifetimes; execute an isolated session query
        async with AsyncSessionLocal() as session:
            return await cookie_user(websocket.app, session, token)
    except Exception:
        return None
