# services/agent/tools/gateway_api.py
import logging
import os
import httpx
import jwt
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List
import asyncio

from core.mcp_context import MCP_CONNECTION

logger = logging.getLogger(__name__)

# The identical shared secret used by the gateway and routes.py (raises at startup if unset)
from shared.security import JWT_SECRET_KEY
ALGORITHM = "HS256"

# Left out of the agent's home state: identifiers and noise, sensor settings, and a distance that
# changes on every report. presence_changed_at is shown as "(for 25 min)" next to the reading.
_HIDDEN_ATTRIBUTES = {
    'ieee_address', 'linkquality', 'friendly_name', 'update', 'last_seen',
    'absence_delay_timer', 'motion_sensitivity', 'presence_detection_options',
    'detection_range', 'led_disabled_night', 'target_distance', 'pir_detection', 'presence_changed_at', 'last_motion_at',
    'color_options',
}


def _ago(iso: str | None) -> str | None:
    """How long ago an ISO time was: "25 min", "3 h 10 min", "2 days"."""
    if not iso:
        return None
    try:
        s = (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds()
    except ValueError:
        return None
    m = max(0, int(s // 60))
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"{m} min"
    if m < 48 * 60:
        return f"{m // 60} h {m % 60} min" if m % 60 else f"{m // 60} h"
    return f"{m // 1440} days"


class GatewayClient:
    """
    The HTTP client responsible for communicating with the main Gateway Service.
    Acts as the strict boundary between the Agent's reasoning and the home's physical state.
    """
    def __init__(self, base_url: str):
        """
        Initialize with the internal Docker network URL of the Gateway.
        e.g., "https://gateway:8000"
        """
        self.base_url = base_url.rstrip("/")
        # We use a single AsyncClient session for connection pooling and speed
        self.client = httpx.AsyncClient(base_url=self.base_url, timeout=10.0, verify=False)

    async def close(self):
        """Gracefully close the HTTP connection pool."""
        await self.client.aclose()

    def _mint_user_context_cookie(self, user_id: str) -> Dict[str, str]:
        """
        Dynamically generates a short-lived cryptographic token for the target user.
        This allows the Agent to 'impersonate' the user when hitting the Gateway,
        ensuring the Gateway's native RBAC/identity middleware accepts the request.
        """
        expire = datetime.now(timezone.utc) + timedelta(minutes=5)
        payload = {
            "sub": str(user_id),
            "exp": expire,
            # Lets the gateway's history say "assistant"; it never affects access.
            "src": "agent"
        }
        conn = MCP_CONNECTION.get()
        if conn:
            # Answering a Claude connection (/mcp): the gateway then allows health, calendar and
            # to-do only if that connection was given them, and records the cause as "claude".
            payload["conn"] = conn
        token = jwt.encode(payload, JWT_SECRET_KEY, algorithm=ALGORITHM)
        
        # Return in the exact format httpx expects for cookie injection
        return {"access_token": token}

    async def _presence_section(self, user_id: str) -> str:
        """One line of who's home, from their phones (Arrive/Leave Shortcuts). Empty if nobody reports."""
        try:
            res = await self.client.get("/api/presence", cookies=self._mint_user_context_cookie(user_id))
            res.raise_for_status()
            people = res.json().get("people", [])
        except Exception as e:
            logger.warning(f"Couldn't load presence for the prompt: {e}")
            return ""
        parts = []
        for p in people:
            if p.get("home") is None:
                continue
            since = _ago(p.get("since"))
            parts.append(f"{p['username']} {'home' if p['home'] else 'away'}" + (f" (for {since})" if since else ""))
        return f"Presence (from phones): {', '.join(parts)}\n" if parts else ""

    async def calendar_today(self, user_id: str) -> str:
        """One line of today's events for the system prompt (titles and times only, never notes).
        Only called for people who let the assistant use their calendar (Settings → Agent)."""
        try:
            res = await self.client.get("/api/calendar/events", params={"days": 1},
                                        cookies=self._mint_user_context_cookie(user_id))
            if res.status_code != 200:
                return ""
            found = res.json().get("events", [])
        except Exception as e:
            logger.warning(f"Couldn't load today's calendar for the prompt: {type(e).__name__}")
            return ""
        parts = [("all day" if e.get("all_day") else e["start"][11:16]) + " " + e.get("title", "") for e in found[:10]]
        more = f" (+{len(found) - 10} more)" if len(found) > 10 else ""
        return ("Calendar today: " + "; ".join(parts) + more) if parts else "Calendar today: nothing."

    async def todo_today(self, user_id: str) -> str:
        """One line for the system prompt: today's frog and how many to-dos are open or due (titles of
        the frog only). Only called for people who let the assistant use their to-do list."""
        try:
            res = await self.client.get("/api/todos", cookies=self._mint_user_context_cookie(user_id))
            if res.status_code != 200:
                return ""
            data = res.json()
        except Exception as e:
            logger.warning(f"Couldn't load the to-do list for the prompt: {type(e).__name__}")
            return ""
        frog = data.get("frog")
        counts = data.get("counts") or {}
        if frog is None:
            head = "no frog (nothing open)"
        elif frog.get("status") == "done":
            head = f"today's frog \"{frog.get('title', '')}\" is done"
        else:
            head = f"today's frog: \"{frog.get('title', '')}\""
        return (f"To-do list: {head}; {counts.get('open', 0)} open, {counts.get('due_today', 0)} due today or overdue.")

    async def _units_line(self, user_id: str) -> str:
        """Device temperatures are °C (Z2M native); say which unit this user reads (Settings → Account)."""
        try:
            res = await self.client.get("/api/platform/preferences", cookies=self._mint_user_context_cookie(user_id))
            res.raise_for_status()
            unit = "C" if (res.json().get("ui_settings") or {}).get("temperature_unit") == "C" else "F"
        except Exception as e:
            logger.warning(f"Couldn't load the temperature unit for the prompt: {e}")
            unit = "F"
        return f"Temperatures below are °C; the user reads °{unit}" + (", so convert when you mention one.\n" if unit == "F" else ".\n")

    async def _rooms_section(self, user_id: str, devices: dict) -> str:
        """The prompt's Rooms section, from the Rooms floor plan: each room's devices and, where it has a presence
        or motion sensor, whether it's occupied and for how long. Empty if rooms can't be read."""
        try:
            cookies = self._mint_user_context_cookie(user_id)
            occ_res, place_res = await asyncio.gather(
                self.client.get("/api/zones/occupancy", cookies=cookies),
                self.client.get("/api/zones/placements", cookies=cookies),
            )
            occ_res.raise_for_status()
            place_res.raise_for_status()
            rooms, placements = occ_res.json(), place_res.json()
        except Exception as e:
            logger.warning(f"Couldn't load rooms for the prompt: {e}")
            return ""
        members: dict[str, list[str]] = {}
        for p in placements:
            d = devices.get(p.get("ieee_address"))
            if d and p.get("zone_id") in rooms:
                members.setdefault(p["zone_id"], []).append(d.get("friendly_name", p["ieee_address"]))
        lines = []
        for rid, room in sorted(rooms.items(), key=lambda kv: (kv[1].get("floor", 0), kv[1].get("name", ""))):
            if rid not in members:
                continue  # empty rooms (closets, stairs) only cost tokens
            occupied = room.get("occupied")
            if occupied is None:
                status = "no presence sensor"
            else:
                status = "occupied" if occupied else "empty"
                since = _ago(room.get("since"))
                if since:
                    status += f" for {since}"
            names = ", ".join(sorted(members[rid]))
            lines.append(f"- {room.get('name', rid)} ({status}): {names}")
        return "Rooms:\n" + "\n".join(lines) if lines else ""

    # ---------------------------------------------------------
    # Core Context Route
    # ---------------------------------------------------------
    async def _curve_status(self, user_id: str) -> dict:
        """{ieee: status} for lights following a day curve; {} if unavailable."""
        try:
            res = await self.client.get("/api/curves/status", cookies=self._mint_user_context_cookie(user_id))
            return res.json().get("lights", {}) if res.status_code == 200 else {}
        except Exception:
            return {}

    async def _capabilities(self, user_id: str) -> dict:
        """{ieee: {color, effects, ...}} for lights that can show colours or effects; {} if unavailable."""
        try:
            res = await self.client.get("/api/devices/capabilities", cookies=self._mint_user_context_cookie(user_id))
            return res.json() if res.status_code == 200 else {}
        except Exception:
            return {}

    async def get_filtered_context(self, user_id: str) -> str:
        """
        Fetches the current state of the home using an identity-bound request.
        """
        try:
            # FIX: Inject the forged identity cookie into the request
            response = await self.client.get(
                "/api/devices",
                cookies=self._mint_user_context_cookie(user_id)
            )
            response.raise_for_status()
            
            data = response.json()
            devices = data.get("devices", {})

            curves, caps = await asyncio.gather(self._curve_status(user_id), self._capabilities(user_id))
            formatted_lines = []

            for ieee, attributes in devices.items():
                friendly_name = attributes.get('friendly_name', 'UnknownDevice')
                since = _ago(attributes.get('presence_changed_at'))

                attr_list = []
                for k, v in attributes.items():
                    if k in _HIDDEN_ATTRIBUTES:
                        continue
                    if k in ('presence', 'occupancy') and since:
                        v = f"{v} (for {since})"
                    attr_list.append(f"{k}: {v}")

                c = curves.get(ieee)
                if c and c.get("enabled"):
                    # Day curve: the hub sets warmth/brightness on its own; a manual change pauses it
                    attr_list.append(f"day curve: {c.get('curve_name')}" + (" (paused until turned off)" if c.get("paused") else ""))
                cap = caps.get(ieee) or {}
                if cap.get("color"):
                    attr_list.append("can show colours")
                if cap.get("effects"):
                    attr_list.append("effects: " + "/".join(cap["effects"]))
                attributes_string = ", ".join(attr_list)
                formatted_lines.append(f"{friendly_name}: {attributes_string}")

            rooms, people, units = await asyncio.gather(
                self._rooms_section(user_id, devices), self._presence_section(user_id), self._units_line(user_id))
            return people + units + (rooms + "\nDevices:\n" if rooms else "") + "\n".join(formatted_lines)

        except httpx.HTTPStatusError as e:
            logger.error(f"Gateway returned HTTP error {e.response.status_code}: {e.response.text}")
            raise Exception("Failed to fetch context from Gateway.")
        except httpx.RequestError as e:
            logger.error(f"Failed to connect to Gateway: {str(e)}")
            raise Exception("Gateway service is unreachable.")

    # ---------------------------------------------------------
    # LLM Tool Executions
    # ---------------------------------------------------------
    async def set_device_state(self, user_id: str, commands: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Tool: Changes the state of multiple Zigbee devices concurrently with independent payloads.
        Example input: [{"device": "Kitchen_Light", "state": {"state": "ON"}}, {"device": "Living_Room", "state": {"state": "OFF"}}]
        """
        logger.info(f"Agent batch updating {len(commands)} devices for user {user_id}")
        
        # Inner helper function to unpack the dict and handle a single device request
        async def _update_single_device(cmd: Dict[str, Any]) -> Dict[str, Any]:
            device_id = cmd.get("device")
            state_payload = cmd.get("state")
            
            # Guard clause in case the LLM hallucinates the schema slightly
            if not device_id or not state_payload:
                return {"id": str(device_id), "status": "error", "message": "Missing 'device' or 'state' in command object."}
                
            try:
                response = await self.client.post(
                    f"/api/devices/{device_id}/set",
                    json=state_payload,
                    cookies=self._mint_user_context_cookie(user_id)
                )
                response.raise_for_status()
                return {"id": device_id, "status": "success", "data": response.json()}
            except httpx.HTTPStatusError as e:
                return {"id": device_id, "status": "error", "message": f"Gateway rejected: {e.response.text}"}
            except Exception as e:
                return {"id": device_id, "status": "error", "message": f"Network error: {str(e)}"}

        # Fire all commands concurrently
        results = await asyncio.gather(*[_update_single_device(cmd) for cmd in commands])
        
        # Parse the results for actionable LLM feedback
        errors = [r for r in results if r["status"] == "error"]
        successes = [r for r in results if r["status"] == "success"]
        
        if errors and not successes:
            return {
                "status": "error", 
                "message": "Failed to update any devices.", 
                "details": errors
            }
        elif errors:
            return {
                "status": "partial_success", 
                "message": f"Updated {len(successes)} devices, but {len(errors)} failed.", 
                "details": results
            }
        
        return {
            "status": "success", 
            "message": f"Successfully updated {len(successes)} devices.", 
            "data": [r["data"] for r in successes]
        }
