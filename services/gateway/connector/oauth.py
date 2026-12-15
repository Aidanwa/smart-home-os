"""OAuth 2.1 for the Claude connector (authorization code + PKCE S256, refresh-token rotation).

- `public_router` (discovery, registration, token exchange) is on both listeners: the tailnet one
  (port 8000) and, once MCP_PUBLIC_URL is set, the internet-facing one behind Tailscale Funnel
  (connector/public.py). None of it can sign anyone in by itself.
- `tailnet_router` (the approval page, and the Connections list in Settings) is on the tailnet
  listener only, so the hub's password form never faces the internet. Claude only sends your
  browser there, and your phone and computer are on the tailnet.

Rules that keep it safe (docs/claude-connector.md):
- Registering grants nothing; redirect addresses are limited to Claude's callback (plus this
  computer's loopback, for Claude Code, and only when registering over the tailnet), and must match
  exactly at every step. An unknown client or redirect gets an error page, never a redirect.
- Codes are single-use (Redis GETDEL), live 2 minutes, and are bound to the client, the redirect and
  the PKCE challenge. Tokens are stored only as SHA-256; a reused refresh token ends the connection.
- A connection carries the user's session_version: "sign out other devices" and disabling the
  account end it. Members need the `assistant` ability. Health, calendar and to-do are off unless
  ticked on the approval page.
- Never log tokens, codes, secrets, passwords or usernames typed into the form.
"""
import base64
import hashlib
import html
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_session_user
from core.access import load_access
from core.security import SECRET_KEY, ALGORITHM, hash_password, token_source, verify_password
from shared.database.core import get_db
from shared.database.models import McpConnection, OAuthClient, User

from connector.core import (ACCESS_PREFIX, ACCESS_TTL, AREAS, APPROVAL_TTL_S, CLAUDE_CALLBACKS, CLIENT_PREFIX,
                            CODE_PREFIX, CODE_TTL_S, MAX_CONNECTIONS, REFRESH_PREFIX, REFRESH_TTL, SECRET_PREFIX,
                            UNUSED_CLIENT_AGE, base_url, client_ip, hub_url, is_public, new_secret, over_limit,
                            public_url, same, sha)

logger = logging.getLogger(__name__)

public_router = APIRouter(tags=["Claude connector"])
tailnet_router = APIRouter(tags=["Claude connector"])

CODE_KEY = "gateway:oauth_code:"  # + sha(code)
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_PKCE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_FORM = 8 * 1024
MAX_REGISTRATION = 16 * 1024


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- discovery

def _resource_metadata(request: Request) -> dict:
    base = base_url(request)
    return {
        "resource": f"{base}/mcp",
        "authorization_servers": [base],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["home"],
        "resource_name": "Smart home",
    }


@public_router.get("/.well-known/oauth-protected-resource")
@public_router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource(request: Request):
    return JSONResponse(_resource_metadata(request))


@public_router.get("/.well-known/oauth-authorization-server")
@public_router.get("/.well-known/oauth-authorization-server/mcp")
async def authorization_server(request: Request):
    base = base_url(request)
    return JSONResponse({
        "issuer": base,
        # Always the tailnet address: the approval page is never on the internet.
        "authorization_endpoint": f"{hub_url()}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "scopes_supported": ["home"],
    })


# ---------------------------------------------------------------- registration

def _redirect_allowed(uri: str, public: bool) -> bool:
    """Claude's callback, exactly; or (tailnet only, for Claude Code) a loopback address on this
    computer. Nothing else, so a registered client can't send a code anywhere a stranger controls."""
    if uri in CLAUDE_CALLBACKS:
        return True
    if public or len(uri) > 300:
        return False
    try:
        u = urlsplit(uri)
        port = u.port
    except ValueError:
        return False
    return (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1") and port is not None
            and not u.username and not u.password and not u.fragment)


def _oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": error, "error_description": description}, status_code=status, headers=NO_STORE)


async def _housekeeping(db: AsyncSession) -> None:
    """Drop expired connections, and registrations nobody approved within a day."""
    now = _now()
    await db.execute(delete(McpConnection).where(McpConnection.refresh_expires_at < now))
    used = select(McpConnection.client_id)
    await db.execute(delete(OAuthClient).where(OAuthClient.created_at < now - UNUSED_CLIENT_AGE,
                                               OAuthClient.id.not_in(used)))


async def _read_body(request: Request, limit: int) -> bytes | None:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return body


@public_router.post("/oauth/register")
async def register(request: Request, db: AsyncSession = Depends(get_db)):
    ip = client_ip(request)
    if await over_limit(request, f"register:{ip}", 10, 3600) or await over_limit(request, "register:all", 60, 3600):
        return _oauth_error("too_many_requests", "Too many registrations. Try again later.", 429)
    raw = await _read_body(request, MAX_REGISTRATION)
    if raw is None:
        return _oauth_error("invalid_client_metadata", "Too large.")
    try:
        meta = json.loads(raw or b"{}")
    except ValueError:
        return _oauth_error("invalid_client_metadata", "Not JSON.")
    if not isinstance(meta, dict):
        return _oauth_error("invalid_client_metadata", "Not a JSON object.")

    uris = meta.get("redirect_uris")
    if not isinstance(uris, list) or not 1 <= len(uris) <= 5 or not all(isinstance(u, str) for u in uris):
        return _oauth_error("invalid_redirect_uri", "Give one to five redirect_uris.")
    public = is_public(request)
    if not all(_redirect_allowed(u, public) for u in uris):
        return _oauth_error("invalid_redirect_uri", "This hub only accepts Claude's own callback address.")
    grants = meta.get("grant_types") or ["authorization_code"]
    responses = meta.get("response_types") or ["code"]
    if not isinstance(grants, list) or not set(grants) <= {"authorization_code", "refresh_token"}:
        return _oauth_error("invalid_client_metadata", "Unsupported grant_types.")
    if not isinstance(responses, list) or set(responses) != {"code"}:
        return _oauth_error("invalid_client_metadata", "Only response_type code.")
    method = meta.get("token_endpoint_auth_method") or "client_secret_basic"  # RFC 7591's default
    if method not in ("none", "client_secret_post", "client_secret_basic"):
        return _oauth_error("invalid_client_metadata", "Unsupported token_endpoint_auth_method.")
    name = meta.get("client_name") if isinstance(meta.get("client_name"), str) else ""
    name = _CONTROL.sub("", name).strip()[:60] or "Claude"

    await _housekeeping(db)
    client_id = new_secret(CLIENT_PREFIX)
    secret = new_secret(SECRET_PREFIX) if method != "none" else None
    db.add(OAuthClient(id=client_id, name=name, redirect_uris=list(dict.fromkeys(uris)),
                       secret_hash=sha(secret) if secret else None))
    await db.commit()
    logger.info("Claude connector: a client registered (%s)", "internet" if public else "tailnet")
    out = {
        "client_id": client_id,
        "client_id_issued_at": int(time.time()),
        "client_name": name,
        "redirect_uris": uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": method,
    }
    if secret:
        out.update(client_secret=secret, client_secret_expires_at=0)
    return JSONResponse(out, status_code=201, headers=NO_STORE)


# ---------------------------------------------------------------- the approval page (tailnet only)

def _connection_name(client: OAuthClient, redirect_uri: str) -> str:
    if redirect_uri in CLAUDE_CALLBACKS:
        return "Claude"
    return f"{client.name} (this computer)"[:80]


def _page(title: str, body: str, redirect_origin: str | None = None, status: int = 200) -> HTMLResponse:
    form_to = "'self'" + (f" {redirect_origin}" if redirect_origin else "")
    headers = {
        **NO_STORE,
        # No scripts at all; the form may only go here (and on to the client's callback).
        "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; form-action {form_to}; "
                                   "frame-ancestors 'none'; base-uri 'none'",
        "X-Frame-Options": "DENY",
        # Not no-referrer: under it a browser sends "Origin: null" on the form POST, and _same_origin refuses it.
        "Referrer-Policy": "same-origin",
        "X-Content-Type-Options": "nosniff",
    }
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>
body{{margin:0;background:#0a0a0a;color:#e5e5e5;font:16px/1.5 system-ui,-apple-system,sans-serif}}
main{{max-width:26rem;margin:2rem auto;padding:1.5rem;background:#171717;border:1px solid #262626;border-radius:1rem}}
h1{{font-size:1.25rem;margin:0 0 .75rem}} p{{margin:.5rem 0;color:#a3a3a3}} .warn{{color:#fbbf24}}
label{{display:block;margin:.6rem 0}} input[type=text],input[type=password]{{width:100%;box-sizing:border-box;
padding:.6rem;border-radius:.5rem;border:1px solid #404040;background:#0a0a0a;color:#e5e5e5;font-size:16px}}
fieldset{{border:1px solid #262626;border-radius:.75rem;margin:1rem 0;padding:.5rem 1rem}}
legend{{color:#a3a3a3;font-size:.9rem;padding:0 .25rem}}
.row{{display:flex;gap:.75rem;margin-top:1.25rem}} button{{flex:1;min-height:2.75rem;border-radius:.6rem;border:0;
font-size:1rem;font-weight:600}} .ok{{background:#e5e5e5;color:#0a0a0a}} .no{{background:#262626;color:#e5e5e5}}
ul{{color:#a3a3a3;padding-left:1.2rem;margin:.5rem 0}}
</style></head><body><main>{body}</main></body></html>"""
    return HTMLResponse(doc, status_code=status, headers=headers)


def _error_page(message: str, status: int = 400) -> HTMLResponse:
    return _page("Can't connect", f"<h1>Can't connect</h1><p>{html.escape(message)}</p>", status=status)


def _approval_token(client_id: str, redirect_uri: str, challenge: str, state: str | None) -> str:
    return jwt.encode({
        "scope": "oauth_approve", "client_id": client_id, "redirect_uri": redirect_uri,
        "challenge": challenge, "state": state, "exp": int(time.time()) + APPROVAL_TTL_S,
    }, SECRET_KEY, algorithm=ALGORITHM)


def _read_approval(token: str) -> dict | None:
    try:
        claims = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    return claims if claims.get("scope") == "oauth_approve" else None


def _origin_of(uri: str) -> str:
    u = urlsplit(uri)
    return f"{u.scheme}://{u.netloc}"


def _with_params(uri: str, params: dict) -> str:
    return uri + ("&" if urlsplit(uri).query else "?") + urlencode({k: v for k, v in params.items() if v is not None})


def _approval_form(client: OAuthClient, redirect_uri: str, approval: str, message: str | None = None) -> HTMLResponse:
    """Always asks for the password, even if this browser is signed in to the hub: approving is rare,
    and it shouldn't be one tap on an unlocked phone or on a link someone sent."""
    name = _connection_name(client, redirect_uri)
    where = ("Claude's servers (claude.ai, the Claude apps)" if redirect_uri in CLAUDE_CALLBACKS
             else "a program on the computer you're using now")
    areas = "".join(
        f'<label><input type="checkbox" name="area" value="{key}"> {html.escape(label)}</label>'
        for key, label in AREAS.items())
    body = f"""<h1>Connect {html.escape(name)} to your smart home?</h1>
<p>It will act as you, through {html.escape(where)}, with what your account can see and control:</p>
<ul><li>see and control your devices, rooms and who's home</li><li>list, run, change and delete your routines</li>
<li>play music on Spotify (if you've linked it)</li></ul>
<p>It can't manage accounts, pair or remove devices, or change the home profile. Anything it reads is kept in your
Claude chats.</p>
<p class="warn">Only connect if you started this yourself, just now, from your own Claude account. If someone sent you
this link, press Cancel: connecting would give their Claude your house.</p>
{f'<p class="warn"><b>{html.escape(message)}</b></p>' if message else ''}
<form method="post" action="/oauth/authorize" autocomplete="off">
<input type="hidden" name="approval" value="{html.escape(approval)}">
<fieldset><legend>Also let it use (off unless ticked)</legend>{areas}</fieldset>
<p>Sign in with your hub account to approve.</p>
<label>Username<input type="text" name="username" autocapitalize="none" spellcheck="false"></label>
<label>Password<input type="password" name="password"></label>
<div class="row"><button class="no" name="action" value="deny">Cancel</button>
<button class="ok" name="action" value="allow">Connect</button></div>
</form>
<p>You can end it any time in Settings → Connections → Claude.</p>"""
    return _page(f"Connect {name}", body, redirect_origin=_origin_of(redirect_uri))


@tailnet_router.get("/oauth/authorize")
async def authorize(request: Request, db: AsyncSession = Depends(get_db)):
    q = request.query_params
    client = await db.get(OAuthClient, q.get("client_id", "")) if q.get("client_id") else None
    if client is None:
        return _error_page("This connection request isn't from a program registered with this hub. Start again from Claude.")
    redirect_uri = q.get("redirect_uri") or (client.redirect_uris[0] if len(client.redirect_uris) == 1 else "")
    if redirect_uri not in client.redirect_uris:
        return _error_page("The return address doesn't match the one registered. Start again from Claude.")
    # From here on, errors may go back to the (verified) client.
    state = q.get("state")
    if state is not None and len(state) > 1000:
        return _error_page("The request is malformed.")

    def back(error: str, description: str) -> RedirectResponse:
        return RedirectResponse(_with_params(redirect_uri, {"error": error, "error_description": description,
                                                            "state": state}), status_code=303)

    if q.get("response_type") != "code":
        return back("unsupported_response_type", "Only response_type=code.")
    challenge = q.get("code_challenge", "")
    if q.get("code_challenge_method") != "S256" or not _PKCE.match(challenge):
        return back("invalid_request", "PKCE with S256 is required.")
    approval = _approval_token(client.id, redirect_uri, challenge, state)
    return _approval_form(client, redirect_uri, approval)


_DUMMY: list[str] = []


def _dummy_hash() -> str:
    if not _DUMMY:
        _DUMMY.append(hash_password("not anyone's password"))
    return _DUMMY[0]


def _same_origin(request: Request) -> bool:
    """The approval form posts to itself; a browser always sends Origin on a form POST, and another
    site can't fake it. (The login cookie is SameSite=strict as well.)"""
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    return bool(origin and host) and origin == f"{request.url.scheme}://{host}"


@tailnet_router.post("/oauth/authorize")
async def approve(request: Request, db: AsyncSession = Depends(get_db)):
    if not _same_origin(request):
        return _error_page("This form has to be sent from the hub's own page.", 403)
    raw = await _read_body(request, MAX_FORM)
    if raw is None:
        return _error_page("The form is too large.")
    form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
    field = lambda k: (form.get(k) or [""])[0]  # noqa: E731

    claims = _read_approval(field("approval"))
    if claims is None:
        return _error_page("This page has expired. Start again from Claude.")
    client = await db.get(OAuthClient, claims["client_id"])
    if client is None or claims["redirect_uri"] not in client.redirect_uris:
        return _error_page("This connection request is no longer valid. Start again from Claude.")
    redirect_uri, state = claims["redirect_uri"], claims.get("state")

    if field("action") != "allow":
        return RedirectResponse(_with_params(redirect_uri, {"error": "access_denied", "state": state}), status_code=303)

    retry = lambda msg: _approval_form(client, redirect_uri, field("approval"), msg)  # noqa: E731
    from api.auth_routes import _check_login_rate  # the same limit as the app's login
    try:
        _check_login_rate(client_ip(request))
    except HTTPException as e:
        return retry(str(e.detail))
    username, password = field("username").strip(), field("password")
    user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none() if username else None
    # A wrong username takes as long as a wrong password, so timing doesn't tell which accounts exist.
    ok = verify_password(password or "-", user.hashed_password if user else _dummy_hash())
    if user is None or not password or not ok or not user.is_active:
        return retry("That username and password didn't work.")

    access = await load_access(db, user)
    if not access.can("assistant"):
        return retry("Your account isn't allowed to use the assistant, so it can't connect Claude. An admin can "
                     "turn that on in Settings → Admin.")
    count = await db.scalar(select(func.count()).select_from(McpConnection).where(McpConnection.user_id == user.id))
    if count >= MAX_CONNECTIONS:
        return retry(f"You already have {MAX_CONNECTIONS} Claude connections. End one in Settings → Connections first.")

    areas = [a for a in dict.fromkeys(form.get("area", [])) if a in AREAS]
    code = new_secret(CODE_PREFIX)
    await request.app.state.bus.redis.set(CODE_KEY + sha(code), json.dumps({
        "user_id": str(user.id), "sv": user.session_version, "client_id": client.id,
        "redirect_uri": redirect_uri, "challenge": claims["challenge"], "areas": areas,
        "name": _connection_name(client, redirect_uri),
    }), ex=CODE_TTL_S)
    logger.info("Claude connector: a connection was approved (%d extra areas)", len(areas))
    return RedirectResponse(_with_params(redirect_uri, {"code": code, "state": state}), status_code=303)


# ---------------------------------------------------------------- token exchange

def _client_credentials(request: Request, form: dict) -> tuple[str, str | None]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            cid, _, secret = base64.b64decode(auth[6:]).decode().partition(":")
            from urllib.parse import unquote
            return unquote(cid), unquote(secret)
        except Exception:
            return "", None
    return (form.get("client_id") or [""])[0], (form.get("client_secret") or [None])[0]


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not _PKCE.match(verifier):
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return same(digest, challenge)


async def _usable_user(db: AsyncSession, user_id: uuid.UUID, sv: int) -> User | None:
    user = await db.get(User, user_id)
    if user is None or not user.is_active or user.session_version != sv:
        return None
    return user if (await load_access(db, user)).can("assistant") else None


def _issue(conn: McpConnection) -> dict:
    access, refresh = new_secret(ACCESS_PREFIX), new_secret(REFRESH_PREFIX)
    now = _now()
    conn.access_hash, conn.access_expires_at = sha(access), now + ACCESS_TTL
    conn.refresh_hash, conn.refresh_expires_at = sha(refresh), now + REFRESH_TTL
    return {
        "access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
        "refresh_token": refresh, "scope": " ".join(["home", *conn.areas]),
    }


@public_router.post("/oauth/token")
async def token(request: Request, db: AsyncSession = Depends(get_db)):
    if await over_limit(request, f"token:{client_ip(request)}", 30, 60):
        return _oauth_error("too_many_requests", "Too many requests. Try again in a minute.", 429)
    raw = await _read_body(request, MAX_FORM)
    if raw is None:
        return _oauth_error("invalid_request", "Too large.")
    form = parse_qs(raw.decode("utf-8", "replace"))
    field = lambda k: (form.get(k) or [""])[0]  # noqa: E731

    client_id, secret = _client_credentials(request, form)
    client = await db.get(OAuthClient, client_id) if client_id else None
    if client is None:
        return _oauth_error("invalid_client", "Unknown client.", 401)
    if client.secret_hash and not (secret and same(sha(secret), client.secret_hash)):
        return _oauth_error("invalid_client", "Client authentication failed.", 401)

    grant = field("grant_type")
    if grant == "authorization_code":
        raw_code = await request.app.state.bus.redis.getdel(CODE_KEY + sha(field("code")))  # single use
        if not raw_code:
            return _oauth_error("invalid_grant", "The code is invalid, expired or already used.")
        data = json.loads(raw_code)
        if data["client_id"] != client.id or data["redirect_uri"] != field("redirect_uri") \
                or not _pkce_ok(field("code_verifier"), data["challenge"]):
            return _oauth_error("invalid_grant", "The code doesn't match this request.")
        user = await _usable_user(db, uuid.UUID(data["user_id"]), data["sv"])
        if user is None:
            return _oauth_error("invalid_grant", "This account can't connect Claude right now.")
        count = await db.scalar(select(func.count()).select_from(McpConnection).where(McpConnection.user_id == user.id))
        if count >= MAX_CONNECTIONS:
            return _oauth_error("invalid_grant", "Too many Claude connections on this account.")
        await _housekeeping(db)
        conn = McpConnection(user_id=user.id, client_id=client.id, name=data["name"], areas=data["areas"],
                             session_version=user.session_version)
        out = _issue(conn)
        db.add(conn)
        await db.commit()
        logger.info("Claude connector: connection %s started", conn.id)
        return JSONResponse(out, headers=NO_STORE)

    if grant == "refresh_token":
        presented = sha(field("refresh_token"))
        conn = await db.scalar(select(McpConnection).where(McpConnection.refresh_hash == presented))
        if conn is None:
            stolen = await db.scalar(select(McpConnection).where(McpConnection.prev_refresh_hash == presented))
            if stolen is not None:
                # An old refresh token came back: someone else has a copy. End the connection.
                await db.delete(stolen)
                await db.commit()
                logger.warning("Claude connector: a used refresh token came back; connection %s ended", stolen.id)
            return _oauth_error("invalid_grant", "The refresh token is invalid.")
        if conn.client_id != client.id or conn.refresh_expires_at < _now():
            return _oauth_error("invalid_grant", "The refresh token is invalid or expired.")
        if await _usable_user(db, conn.user_id, conn.session_version) is None:
            await db.delete(conn)
            await db.commit()
            return _oauth_error("invalid_grant", "This connection has ended.")
        conn.prev_refresh_hash = conn.refresh_hash
        out = _issue(conn)
        await db.commit()
        return JSONResponse(out, headers=NO_STORE)

    return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")


# ---------------------------------------------------------------- Settings → Connections → Claude (browser only)

async def _browser_only(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    user = await get_session_user(request, db)
    if token_source(request.cookies.get("access_token", "")) is not None:
        raise HTTPException(403, "Only you can do this, in the app.")
    return user


@tailnet_router.get("/api/connector/connections")
async def list_connections(user: User = Depends(_browser_only), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(McpConnection).where(McpConnection.user_id == user.id)
                             .order_by(McpConnection.created_at))).scalars().all()
    live = []
    for c in rows:
        if c.session_version != user.session_version or c.refresh_expires_at < _now():
            await db.delete(c)  # already unusable: signed out everywhere, or unused for 30 days
        else:
            live.append(c)
    await db.commit()
    pub = public_url()
    return {
        "tailnet_url": f"{hub_url()}/mcp",
        "public_url": f"{pub}/mcp" if pub else None,
        "areas": AREAS,
        "connections": [{
            "id": str(c.id), "name": c.name, "areas": c.areas,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
        } for c in live],
    }


@tailnet_router.delete("/api/connector/connections/{conn_id}")
async def revoke_connection(conn_id: uuid.UUID, user: User = Depends(_browser_only), db: AsyncSession = Depends(get_db)):
    conn = await db.get(McpConnection, conn_id)
    if conn is None or conn.user_id != user.id:
        raise HTTPException(404, "No such connection.")
    await db.delete(conn)
    await db.commit()
    logger.info("Claude connector: connection %s revoked", conn_id)
    return Response(status_code=204)
