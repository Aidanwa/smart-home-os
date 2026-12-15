"""POST /mcp: the Claude connector's one MCP endpoint (Streamable HTTP, stateless, JSON replies).

The gateway does all the checking, then hands the JSON-RPC body to the agent (services/agent/api/
mcp_routes.py) with a 2-minute internal token naming the person, the connection and its areas.
The agent runs only its allow-listed tools, as that person, through the gateway's normal routes:
the same device grants, routine ownership and per-area checks as anything else.

Checked on every request: a known, unexpired access token; the account active, not signed out
since (session_version), and allowed the assistant; a sane Origin; size and rate limits.
"""
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.access import load_access
from core.security import SECRET_KEY, ALGORITHM
from shared.database.core import get_db
from shared.database.models import McpConnection, User

from connector.core import ACCESS_PREFIX, ALLOWED_ORIGINS, base_url, client_ip, over_limit, sha, strike, strikes

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Claude connector"])

AGENT_MCP = "http://agent:8001/mcp"
MAX_BODY = 512 * 1024
_TOUCH_EVERY = timedelta(minutes=5)
_client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))


def _unauthorized(request: Request, description: str) -> JSONResponse:
    # Points Claude at the sign-in (RFC 9728), so it can start or redo it.
    meta = f"{base_url(request)}/.well-known/oauth-protected-resource"
    return JSONResponse({"error": "invalid_token", "error_description": description}, status_code=401, headers={
        "WWW-Authenticate": f'Bearer resource_metadata="{meta}", error="invalid_token"',
        "Cache-Control": "no-store",
    })


def _rpc_error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": message}},
                        status_code=status, headers={"Cache-Control": "no-store"})


@router.api_route("/mcp", methods=["GET", "DELETE"])
async def mcp_other():
    # No server-sent stream and no sessions: everything is one POST, one JSON reply.
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post("/mcp")
async def mcp(request: Request, db: AsyncSession = Depends(get_db)):
    origin = request.headers.get("origin")
    if origin and origin not in ALLOWED_ORIGINS:
        return _rpc_error(403, "Origin not allowed.")

    ip = client_ip(request)
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token.startswith(ACCESS_PREFIX):
        return _unauthorized(request, "Sign in to connect.")
    # Guessing tokens: 30 wrong ones a minute per address, then nothing is even looked up.
    if await strikes(request, f"mcp:{ip}") >= 30:
        return _rpc_error(429, "Too many requests.")
    conn = await db.scalar(select(McpConnection).where(McpConnection.access_hash == sha(token)))
    now = datetime.now(timezone.utc)
    if conn is None or conn.access_expires_at < now:
        await strike(request, f"mcp:{ip}", 60)
        return _unauthorized(request, "The token is invalid or expired.")
    user = await db.get(User, conn.user_id)
    if user is None or not user.is_active or user.session_version != conn.session_version:
        return _unauthorized(request, "This connection has ended.")
    if not (await load_access(db, user)).can("assistant"):
        return _rpc_error(403, "This account isn't allowed to use the assistant.")
    if await over_limit(request, f"mcp:{conn.id}", 120, 60):
        return _rpc_error(429, "Too many requests. Slow down for a minute.")

    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return _rpc_error(413, "Request too large.")

    if conn.last_used_at is None or now - conn.last_used_at > _TOUCH_EVERY:
        await db.execute(update(McpConnection).where(McpConnection.id == conn.id).values(last_used_at=now))
        await db.commit()

    internal = jwt.encode({
        "sub": str(user.id), "scope": "mcp", "conn": str(conn.id), "areas": list(conn.areas or []),
        "exp": int(time.time()) + 120,
    }, SECRET_KEY, algorithm=ALGORITHM)
    try:
        res = await _client.post(AGENT_MCP, content=body, headers={
            "Authorization": f"Bearer {internal}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
    except httpx.HTTPError as e:
        logger.warning("Claude connector: agent unreachable (%s)", type(e).__name__)
        return _rpc_error(502, "The assistant service is starting or unavailable. Try again shortly.")
    if res.status_code == 202:
        return Response(status_code=202)
    return Response(res.content, status_code=res.status_code,
                    media_type=res.headers.get("content-type", "application/json"),
                    headers={"Cache-Control": "no-store"})
