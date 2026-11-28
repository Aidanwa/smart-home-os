"""What a light can do beyond on/off/brightness/warmth, from Z2M's device definitions:
colour, light effects, and which Z2M device options (e.g. a default transition) it takes.

Kept in Redis `gateway:device_meta` per device (core/mqtt_bus.summarize_device_meta), served by
GET /api/devices/capabilities, and checked before a colour or effect is sent, so a bulb that
can't do it gets a clear 422 instead of a 5 s wait for a report that never comes.
"""
import json


def _walk(exposes):
    for e in exposes or []:
        if isinstance(e, dict):
            yield e
            yield from _walk(e.get("features"))


def summarize_caps(definition: dict) -> dict:
    """{color, color_modes, effects, options} for one Z2M definition."""
    exposes = list(_walk(definition.get("exposes")))
    modes = [m for m, name in (("xy", "color_xy"), ("hs", "color_hs")) if any(e.get("name") == name for e in exposes)]
    effect = next((e for e in exposes if e.get("property") == "effect" and e.get("type") == "enum"), None)
    return {
        "color": bool(modes),
        "color_modes": modes,
        "effects": list(effect.get("values") or []) if effect else [],
        "options": sorted({o.get("name") for o in definition.get("options") or [] if isinstance(o, dict) and o.get("name")}),
    }


async def caps_for(bus, ieee: str) -> dict | None:
    raw = await bus.redis.get("gateway:device_meta")
    meta = (json.loads(raw) if raw else {}).get(ieee)
    return (meta or {}).get("caps") if meta else None


async def unsupported(bus, ieee: str, payload: dict) -> str | None:
    """Why this device can't take this colour/effect payload, or None. Unknown devices (meta not
    synced yet) pass, and Z2M is left to judge."""
    if "color" not in payload and "effect" not in payload:
        return None
    caps = await caps_for(bus, ieee)
    if caps is None:
        return None
    if "color" in payload and not caps.get("color"):
        return "This light can't change colour (only warmth and brightness)."
    effect = payload.get("effect")
    if effect is not None and effect not in (caps.get("effects") or []):
        listed = ", ".join(caps.get("effects") or [])
        return f"This light has no effect '{effect}'." + (f" It has: {listed}." if listed else " It has none.")
    return None
