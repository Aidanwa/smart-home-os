"""The device drawer's "All settings": every setting a device exposes, generically.

/api/groups/{name}/settings does the same for a group: the settings every member has (same
property and type, ranges narrowed to what they all accept), set on each member in turn.

GET lists them with their current values; POST sets one and waits for the device to report it;
POST .../read asks the device to report values the hub hasn't seen yet. The list comes from
Z2M's exposes (core/device_settings.py), so any property Z2M doesn't mark as a setting is refused.
"""
import asyncio
import json
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from api.auth import get_current_user
from api.dependencies import get_mqtt_bus
from core.access import Access, get_access, check_device, check_group, resolve_ieee, VIEW, CONTROL
from core import device_control
from core.device_settings import SETTING_TIMEOUT_S, check_value, same_value
from core.mqtt_bus import AsyncMqttBus

router = APIRouter(prefix="/api/devices", tags=["Device settings"], dependencies=[Depends(get_current_user)])
group_router = APIRouter(prefix="/api/groups", tags=["Device settings"], dependencies=[Depends(get_current_user)])


class SettingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    property: str = Field(min_length=1, max_length=100)
    value: Any


class SettingRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    properties: List[str] = Field(min_length=1, max_length=50)


async def _load(bus: AsyncMqttBus, device_id: str) -> tuple[str, list, dict, dict]:
    """(ieee, items, raw twin state, meta) or 404/503."""
    raw = await bus.redis.get("gateway:device_settings")
    if raw is None:
        raise HTTPException(status_code=503, detail="Device settings are still syncing from the hub.")
    ieee = bus._device_registry.get(device_id, device_id)
    twin = await bus.redis.hget("gateway:digital_twin", ieee)
    if twin is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found.")
    meta_raw = await bus.redis.get("gateway:device_meta")
    meta = (json.loads(meta_raw) if meta_raw else {}).get(ieee) or {}
    return ieee, json.loads(raw).get(ieee, []), json.loads(twin), meta


def _asleep_hint(meta: dict) -> str:
    if (meta.get("power_source") or "").lower().startswith("battery"):
        return " It runs on battery and is probably asleep: press its button to wake it, then try again."
    return " It might be offline."


@router.get("/{device_id}/settings")
async def list_settings(device_id: str, bus: AsyncMqttBus = Depends(get_mqtt_bus), access: Access = Depends(get_access)):
    check_device(access, resolve_ieee(bus, device_id), VIEW)
    _, items, state, meta = await _load(bus, device_id)
    with_values = [{**i, "value": state.get(i["property"])} for i in items]
    return {
        "battery_powered": (meta.get("power_source") or "").lower().startswith("battery"),
        "settings": [i for i in with_values if i["kind"] == "setting"],
        "details": [i for i in with_values if i["kind"] == "detail"],
    }


@router.post("/{device_id}/settings")
async def write_setting(device_id: str, body: SettingWrite, bus: AsyncMqttBus = Depends(get_mqtt_bus),
                        access: Access = Depends(get_access)):
    check_device(access, resolve_ieee(bus, device_id), CONTROL)
    ieee, items, _, meta = await _load(bus, device_id)
    item = next((i for i in items if i["property"] == body.property and i["kind"] == "setting"), None)
    if item is None:
        raise HTTPException(status_code=422, detail=f"'{body.property}' isn't a setting of this device.")
    try:
        value = check_value(item, body.value)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"{item.get('label') or body.property} {e}.")
    return await _write_one(bus, ieee, item, value, meta)


async def _write_one(bus: AsyncMqttBus, ieee: str, item: dict, value: Any, meta: dict) -> dict:
    """Send one checked setting to one device and wait for it to report it (504 if it doesn't)."""
    if not bus.client:
        raise HTTPException(status_code=503, detail="MQTT Bus is disconnected")
    prop = item["property"]
    name = await device_control.resolve_friendly_name(bus, ieee)
    try:
        reply = await bus.rpc(f"{bus.z2m_base}/{name}/set", {prop: value}, timeout=SETTING_TIMEOUT_S,
                              accept=lambda r: prop in r and same_value(item, r[prop], value))
        return {"status": "success", "value": reply.get(prop)}
    except TimeoutError:
        # Some converters don't publish after a write; a later report may still carry the value.
        twin = await bus.redis.hget("gateway:digital_twin", ieee)
        now = (json.loads(twin) if twin else {}).get(prop)
        if same_value(item, now, value):
            return {"status": "success", "value": now}
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                            detail=f"{name} didn't confirm the change." + _asleep_hint(meta))


@router.post("/{device_id}/settings/read")
async def read_settings(device_id: str, body: SettingRead, bus: AsyncMqttBus = Depends(get_mqtt_bus), access: Access = Depends(get_access)):
    """Ask the device to report these values (Z2M /get). The answers arrive as normal state updates."""
    check_device(access, resolve_ieee(bus, device_id), VIEW)
    ieee, items, _, _ = await _load(bus, device_id)
    readable = {i["property"] for i in items if i.get("access", 0) & 4}
    props = [p for p in body.properties if p in readable]
    if not props:
        raise HTTPException(status_code=422, detail="None of those values can be read from this device.")
    await device_control.send_device_get(bus, ieee, {p: "" for p in props})
    return {"status": "sent", "properties": props}


# ------------------------------------------------------------------ groups

def _merge(items: list[dict]) -> dict | None:
    """One setting as every member has it, or None when they don't agree on what it is."""
    first = items[0]
    if any(i.get("type") != first.get("type") for i in items):
        return None
    out = dict(first)
    kind = first.get("type")
    if kind == "binary":
        if any((i.get("value_on", True), i.get("value_off", False)) != (first.get("value_on", True), first.get("value_off", False)) for i in items):
            return None
    elif kind == "enum":
        values = [v for v in first.get("values") or [] if all(v in (i.get("values") or []) for i in items)]
        if len(values) < 2:
            return None
        out["values"] = values
    elif kind == "numeric":
        lows = [i["value_min"] for i in items if i.get("value_min") is not None]
        highs = [i["value_max"] for i in items if i.get("value_max") is not None]
        if lows:
            out["value_min"] = max(lows)
        if highs:
            out["value_max"] = min(highs)
        if lows and highs and out["value_min"] > out["value_max"]:
            return None
        if first.get("presets"):
            keys = [{(p.get("name"), p.get("value")) for p in i.get("presets") or [] if isinstance(p, dict)} for i in items]
            out["presets"] = [p for p in first["presets"] if all((p.get("name"), p.get("value")) in k for k in keys)]
            if not out["presets"]:
                out.pop("presets")
    elif kind != "text":
        return None
    out["access"] = min(i.get("access", 1) for i in items)
    return out


async def _group_settings(bus: AsyncMqttBus, name: str) -> tuple[list[str], list[dict], dict, dict]:
    """(member IEEEs, shared settings, {ieee: twin state}, {ieee: meta})."""
    raw = await bus.redis.get("gateway:device_settings")
    if raw is None:
        raise HTTPException(status_code=503, detail="Device settings are still syncing from the hub.")
    members = await device_control.group_members(bus, name)
    if not members:
        raise HTTPException(status_code=404, detail=f"Group '{name}' not found or empty.")
    per_device = json.loads(raw)
    states, metas = {}, {}
    meta_raw = await bus.redis.get("gateway:device_meta")
    all_meta = json.loads(meta_raw) if meta_raw else {}
    for ieee in members:
        twin = await bus.redis.hget("gateway:digital_twin", ieee)
        states[ieee] = json.loads(twin) if twin else {}
        metas[ieee] = all_meta.get(ieee) or {}
    lists = [[i for i in per_device.get(ieee, []) if i["kind"] == "setting"] for ieee in members]
    shared = []
    for item in lists[0]:
        same = [next((i for i in lst if i["property"] == item["property"]), None) for lst in lists]
        if all(same) and (merged := _merge(same)):
            shared.append(merged)
    return members, shared, states, metas


@group_router.get("/{group_name}/settings")
async def list_group_settings(group_name: str, bus: AsyncMqttBus = Depends(get_mqtt_bus), access: Access = Depends(get_access)):
    """Settings every member has, each with its value if they all agree (else null and mixed)."""
    await check_group(access, bus, group_name, VIEW)
    members, shared, states, metas = await _group_settings(bus, group_name)
    out = []
    for item in shared:
        values = [states[m].get(item["property"]) for m in members]
        agree = all(v == values[0] for v in values)
        out.append({**item, "value": values[0] if agree else None, "mixed": not agree})
    return {
        "members": len(members),
        "battery_powered": any((metas[m].get("power_source") or "").lower().startswith("battery") for m in members),
        "settings": out,
    }


@group_router.post("/{group_name}/settings")
async def write_group_setting(group_name: str, body: SettingWrite, bus: AsyncMqttBus = Depends(get_mqtt_bus),
                              access: Access = Depends(get_access)):
    """Set one shared setting on every member (at once), waiting for each to report it."""
    await check_group(access, bus, group_name, CONTROL)
    members, shared, _, metas = await _group_settings(bus, group_name)
    item = next((i for i in shared if i["property"] == body.property), None)
    if item is None:
        raise HTTPException(status_code=422, detail=f"'{body.property}' isn't a setting every device in this group has.")
    try:
        value = check_value(item, body.value)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"{item.get('label') or body.property} {e}.")
    results = await asyncio.gather(*(_write_one(bus, m, item, value, metas[m]) for m in members), return_exceptions=True)
    failed = [r for r in results if isinstance(r, BaseException)]
    if failed:
        reasons = " ".join(sorted({r.detail if isinstance(r, HTTPException) else str(r) for r in failed}))
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Changed on {len(members) - len(failed)} of {len(members)}. {reasons}")
    return {"status": "success", "value": value, "members": len(members)}
