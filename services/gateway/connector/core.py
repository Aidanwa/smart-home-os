"""Shared pieces of the Claude connector: addresses, tokens, rate limits, the areas a connection can
be given, and the per-call area check the health, calendar and to-do routes make.

Tokens are 256 random bits; only their SHA-256 is stored (like core/api_tokens.py). Their prefixes
differ from an API token's `shos_`, so the rest of the API never accepts them
(core/api_tokens.bearer_from_header). Never log a token, a code or a password.
"""
import hashlib
import hmac
import logging
import os
import secrets
import uuid
from datetime import timedelta
from ipaddress import ip_address

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import decode_claims
from shared.database.models import McpConnection

logger = logging.getLogger(__name__)

ACCESS_PREFIX = "shmcp_a_"
REFRESH_PREFIX = "shmcp_r_"
CODE_PREFIX = "shmcp_c_"
CLIENT_PREFIX = "shc_"
SECRET_PREFIX = "shcs_"

ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)  # from its last use: a connection unused for 30 days ends
CODE_TTL_S = 120
APPROVAL_TTL_S = 600  # how long the approval page stays valid
MAX_CONNECTIONS = 10  # per person
UNUSED_CLIENT_AGE = timedelta(days=1)

# What a connection can be given on top of the house itself. Off unless ticked when approving, and
# still only while that area is on for the person (health and to-do: Settings → Account; calendar: Connections).
AREAS = {
    "health": "Health numbers (never the journal or photos)",
    "calendar": "Calendar",
    "todo": "To-do list",
}

# Claude's OAuth callbacks (Anthropic says it may move from claude.ai to claude.com).
CLAUDE_CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
# Browsers that may call /mcp: none (Claude calls it from its servers) or Claude's own sites.
ALLOWED_ORIGINS = {"https://claude.ai", "https://claude.com"}


def new_secret(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def hub_url() -> str:
    """The hub's tailnet address (where the approval page lives)."""
    explicit = os.getenv("HUB_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    host = os.getenv("TLS_HOST", "").strip()
    return f"https://{host}:8000" if host else "https://localhost:8000"


def public_url() -> str | None:
    """The Funnel address (e.g. https://<pi-host>.<tailnet>.ts.net:8443), or None while the
    connector isn't on the internet. Setting it also starts the public listener (connector/public.py)."""
    return os.getenv("MCP_PUBLIC_URL", "").strip().rstrip("/") or None


def base_url(request: Request) -> str:
    """This listener's own address: the issuer and resource it describes."""
    return getattr(request.app.state, "connector_base", None) or hub_url()


def is_public(request: Request) -> bool:
    return bool(getattr(request.app.state, "connector_public", False))


def client_ip(request: Request) -> str:
    """Behind Funnel, every request comes from Tailscale on the Pi itself; Tailscale appends the
    real address to X-Forwarded-For. Only the public listener (bound to the Pi's loopback, so only
    Tailscale can reach it) trusts that header."""
    peer = request.client.host if request.client else "unknown"
    if is_public(request):
        fwd = request.headers.get("x-forwarded-for", "")
        last = fwd.split(",")[-1].strip() if fwd else ""
        try:
            return str(ip_address(last))
        except ValueError:
            return peer
    return peer


async def over_limit(request: Request, key: str, limit: int, window_s: int) -> bool:
    """Fixed-window counter in Redis. True once `limit` is passed. Fails closed if Redis is down."""
    redis = request.app.state.bus.redis
    name = f"gateway:connector_rate:{key}"
    try:
        n = await redis.incr(name)
        if n == 1:
            await redis.expire(name, window_s)
        return n > limit
    except Exception as e:
        logger.warning("Connector rate limit unavailable (%s); refusing", type(e).__name__)
        return True


async def strikes(request: Request, key: str) -> int:
    """Failures counted by `strike` (bad tokens). Fails closed (a large number) if Redis is down."""
    try:
        return int(await request.app.state.bus.redis.get(f"gateway:connector_strike:{key}") or 0)
    except Exception:
        return 1_000_000


async def strike(request: Request, key: str, window_s: int) -> None:
    redis = request.app.state.bus.redis
    name = f"gateway:connector_strike:{key}"
    try:
        if await redis.incr(name) == 1:
            await redis.expire(name, window_s)
    except Exception:
        pass


# ------------------------------------------------------------- the per-call area check

def connection_of(request: Request) -> str | None:
    """The Claude connection behind this request, if it's the agent calling for /mcp: its 5-minute
    cookie carries `conn` next to `src: "agent"` (services/agent/tools/gateway_api.py)."""
    claims = decode_claims(request.cookies.get("access_token", "")) or {}
    if claims.get("src") != "agent":
        return None
    conn = claims.get("conn")
    return str(conn) if conn else None


async def area_granted(db: AsyncSession, request: Request, user_id: uuid.UUID, area: str) -> bool | None:
    """None: not a Claude connection (the caller applies its usual rule). Otherwise whether the
    connection still exists, belongs to this person and was given `area`. Read on every call, so
    revoking takes effect at once."""
    conn = connection_of(request)
    if conn is None:
        return None
    try:
        row = await db.get(McpConnection, uuid.UUID(conn))
    except ValueError:
        return False
    return row is not None and row.user_id == user_id and area in (row.areas or [])
