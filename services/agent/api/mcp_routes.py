"""MCP for the Claude connector: JSON-RPC behind the gateway's POST /mcp (services/gateway/connector/).

Reachable only on the Docker network (the agent publishes no port), and every request must carry
the gateway's 2-minute token with scope "mcp", naming the person (`sub`), the connection (`conn`)
and the areas it was given. The gateway has already checked the person's token, account and
assistant ability.

Only the tools in MCP_TOOLS exist here, chosen per person exactly like the agent's own chat (Spotify
only if linked; health, calendar and to-do only if the connection was given them *and* they're on
for the person). Tools run as that person through the gateway, whose routes check everything again.
Never logs arguments or results.

Stateless Streamable HTTP: one JSON-RPC message per POST, a JSON reply, no sessions or streams.
"""
import json
import logging
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select

from api.dependencies import TOOL_REGISTRY, gateway_client, spotify_service, weather_service
from core.mcp_context import MCP_CONNECTION
from core.orchestrator import tool_outcome
from shared.database.core import AsyncSessionLocal
from shared.database.models import CalendarProfile, HealthProfile, Home, UserPreference
from shared.security import JWT_SECRET_KEY
from tools.schema import get_agent_tools

logger = logging.getLogger(__name__)
router = APIRouter(tags=["MCP"])

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

# The agent's tools Claude may use. Left out: update_memory (the OpenAI assistant's own memory) and
# health_exercise_save (changes the exercise list). Account, device-management, home-profile and
# history actions aren't tools at all.
MCP_TOOLS = frozenset({
    "set_device_state", "get_weather",
    "spot_play", "spot_ctrl", "spot_info", "spot_search", "spot_queue", "spot_search_playlist",
    "rt_format", "rt_list", "rt_save", "rt_enable", "rt_run", "rt_delete",
    "health_get", "health_log", "health_workout", "health_exercise",
    "cal_list", "cal_add", "cal_update", "cal_delete", "cal_birthday",
    "todo_list", "todo_add", "todo_done", "todo_update",
})
READ_ONLY = frozenset({"get_weather", "spot_info", "spot_search", "spot_search_playlist", "rt_format", "rt_list",
                       "health_get", "health_exercise", "cal_list", "todo_list", "home_overview"})
# Claude's apps ask before these by default.
DESTRUCTIVE = frozenset({"rt_save", "rt_delete", "cal_update", "cal_delete", "todo_update"})

HOME_OVERVIEW = {
    "name": "home_overview",
    "description": "The home right now: local time, every device you can see with its state (use these exact "
                   "names with set_device_state), rooms, who's home, weather, Spotify, and (if allowed) today's "
                   "calendar and top to-do. Call it first.",
    "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
}

INSTRUCTIONS = (
    "This server controls one person's smart home (Zigbee lights, plugs, sensors), their routines and, if "
    "they allowed it, their health log, calendar and to-do list. Call home_overview first and use device "
    "names exactly as it lists them. Temperatures are device-native °C and colour temperature is in mireds "
    "unless a tool says otherwise. Before rt_save, call rt_format. Keep replies short; confirm what changed."
)


class _Caller:
    def __init__(self, user_id: str, conn: str, areas: list[str]):
        self.user_id, self.conn, self.areas = user_id, conn, areas


def _caller(request: Request) -> _Caller | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        claims = jwt.decode(auth[7:], JWT_SECRET_KEY, algorithms=["HS256"])
        uuid.UUID(str(claims.get("sub")))
        uuid.UUID(str(claims.get("conn")))
    except (jwt.PyJWTError, ValueError):
        return None
    if claims.get("scope") != "mcp" or not isinstance(claims.get("areas"), list):
        return None
    return _Caller(str(claims["sub"]), str(claims["conn"]), [a for a in claims["areas"] if isinstance(a, str)])


async def _areas_on(caller: _Caller) -> dict[str, bool]:
    """Each area: given to this connection and turned on for the person."""
    uid = uuid.UUID(caller.user_id)
    async with AsyncSessionLocal() as db:
        health = await db.scalar(select(HealthProfile.enabled).where(HealthProfile.user_id == uid))
        calendar = await db.scalar(select(CalendarProfile.enabled).where(CalendarProfile.user_id == uid))
        ui = await db.scalar(select(UserPreference.ui_settings).where(UserPreference.user_id == uid)) or {}
    return {
        "health": "health" in caller.areas and health is True,
        "calendar": "calendar" in caller.areas and calendar is True,
        "todo": "todo" in caller.areas and ui.get("todo_enabled") is True,
    }


async def _tools(caller: _Caller) -> tuple[list[dict], dict[str, bool]]:
    areas = await _areas_on(caller)
    has_spotify = await spotify_service.check_credentials(caller.user_id)
    schemas = get_agent_tools(has_spotify=has_spotify, health=areas["health"], calendar=areas["calendar"],
                              todo=areas["todo"])
    return [HOME_OVERVIEW] + [t for t in schemas if t["name"] in MCP_TOOLS and t["name"] in TOOL_REGISTRY], areas


def _listing(schema: dict) -> dict:
    name = schema["name"]
    read_only = name in READ_ONLY
    return {
        "name": name,
        "description": schema.get("description", ""),
        "inputSchema": schema.get("parameters") or {"type": "object", "properties": {}},
        "annotations": {
            "readOnlyHint": read_only,
            "destructiveHint": (not read_only) and name in DESTRUCTIVE,
            "openWorldHint": name.startswith("spot_") or name == "get_weather",
        },
    }


def _arguments(schema: dict, given) -> dict | str:
    """Only the schema's own keys (so nothing like user_id can be slipped in). A missing argument
    that may be null is passed as None, as the strict schemas expect; a missing required one is an error."""
    params = schema.get("parameters") or {}
    props: dict = params.get("properties") or {}
    if given is None:
        given = {}
    if not isinstance(given, dict):
        return "arguments must be an object"
    unknown = set(given) - set(props)
    if unknown:
        return f"unknown argument(s): {', '.join(sorted(unknown))}"
    args = dict(given)
    for key in params.get("required") or []:
        if key in args:
            continue
        kind = (props.get(key) or {}).get("type")
        if kind == "null" or (isinstance(kind, list) and "null" in kind):
            args[key] = None
        else:
            return f"missing argument: {key}"
    return args


async def _home_overview(caller: _Caller, areas: dict[str, bool]) -> dict:
    uid = caller.user_id
    async with AsyncSessionLocal() as db:
        home = await db.scalar(select(Home).limit(1))
    try:
        now = datetime.now(ZoneInfo(home.timezone if home and home.timezone else "UTC"))
    except Exception:
        now = datetime.now().astimezone()
    out = {
        "home": home.nickname if home else None,
        "local_time": now.strftime("%A, %B %d, %Y at %I:%M %p %Z"),
        "state": await gateway_client.get_filtered_context(uid),
    }
    weather = await weather_service.get_weather(user_id=uid, type="hourly", time="now", loc="home")
    if weather.get("status") == "success":
        out["weather"] = weather.get("data")
    if await spotify_service.check_credentials(uid):
        out["spotify"] = await spotify_service.get_spotify_context(user_id=uid)
    if areas["calendar"]:
        out["calendar_today"] = await gateway_client.calendar_today(uid) or "Nothing today."
    if areas["todo"]:
        out["todo"] = await gateway_client.todo_today(uid) or "Nothing open."
    return out


def _reply(msg_id, result=None, error: tuple[int, str] | None = None) -> JSONResponse:
    body = {"jsonrpc": "2.0", "id": msg_id}
    if error:
        body["error"] = {"code": error[0], "message": error[1]}
    else:
        body["result"] = result
    return JSONResponse(body)


def _text_result(data, is_error: bool) -> dict:
    text = data if isinstance(data, str) else json.dumps(data, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


@router.post("/mcp")
async def mcp(request: Request):
    caller = _caller(request)
    if caller is None:
        return JSONResponse({"detail": "Not allowed"}, status_code=403)
    try:
        msg = json.loads(await request.body())
    except ValueError:
        return _reply(None, error=(-32700, "Parse error"))
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _reply(None, error=(-32600, "Invalid request (one JSON-RPC message per POST)"))
    method, msg_id, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:
        return Response(status_code=202)  # a notification (e.g. notifications/initialized)
    if not isinstance(params, dict):
        return _reply(msg_id, error=(-32602, "params must be an object"))

    if method == "initialize":
        asked = params.get("protocolVersion")
        return _reply(msg_id, {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "smart-home-os", "title": "Smart home", "version": "1.0.0"},
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return _reply(msg_id, {})
    if method == "tools/list":
        tools, _ = await _tools(caller)
        return _reply(msg_id, {"tools": [_listing(t) for t in tools]})
    if method == "tools/call":
        name = params.get("name")
        tools, areas = await _tools(caller)
        schema = next((t for t in tools if t["name"] == name), None)
        if schema is None:
            return _reply(msg_id, error=(-32602, f"Unknown or unavailable tool: {name}"))
        args = _arguments(schema, params.get("arguments"))
        if isinstance(args, str):
            return _reply(msg_id, _text_result({"error": args}, True))
        token = MCP_CONNECTION.set(caller.conn)
        try:
            if name == "home_overview":
                data = await _home_overview(caller, areas)
            else:
                data = await TOOL_REGISTRY[name](user_id=caller.user_id, **args)
        except Exception as e:
            logger.warning("MCP tool %s failed (%s)", name, type(e).__name__)
            data = {"error": str(e) or type(e).__name__}
        finally:
            MCP_CONNECTION.reset(token)
        logger.info("MCP tool %s", name)
        text = json.dumps(data, default=str)
        ok, _ = tool_outcome(text)
        return _reply(msg_id, _text_result(text, not ok))
    return _reply(msg_id, error=(-32601, f"Method not found: {method}"))
