"""Which of a device's properties the history records, and as what. No I/O here."""
import math
from dataclasses import dataclass, field

# Recorded on every change. Alarms count even when Z2M marks them as diagnostics.
EVENT_FIELDS = {"contact", "occupancy", "presence", "pir_detection"}
ALARM_FIELDS = {"tamper", "water_leak", "smoke", "gas", "carbon_monoxide"}
ACTION = "action"
STATE = "state"
# Sent by some devices without being in their exposes. Unknown keys are otherwise never recorded.
EXTRA_EVENT_FIELDS = {"tamper"}

SETTING_FIELDS = {"brightness", "color_temp"}
# Settings that Z2M doesn't mark as config (they sit inside the light's own group).
SKIPPED = {"color_temp_startup"}
BATTERY_VOLTAGE_UNIT = "mV"   # plugs report mains voltage in V
LINKQUALITY = "linkquality"

# No report for this long means a gap. Intervals measured 2026-11-30 over about 26 hours: plugs at
# most 0.1 h, battery devices 2 h, bulbs 16 h (one nobody changes may say nothing for that long).
SILENT_PLUG_S = 2 * 3600
SILENT_BATTERY_S = 26 * 3600
SILENT_OTHER_S = 48 * 3600


@dataclass
class DeviceFields:
    events: set[str] = field(default_factory=set)           # everything but action
    action: bool = False
    series: dict[str, tuple[str, str | None]] = field(default_factory=dict)  # property -> (kind, unit)
    battery: bool = False
    on_time: bool = False                                   # a light or plug: gets daily on-time totals
    silent_s: int = SILENT_OTHER_S


def number(value) -> float | None:
    """A finite number, or None. Booleans are ints in Python, so they're refused by name."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def choose(exposes: list[dict], power_source: str | None = None) -> DeviceFields:
    """The fields to record for one device, from its gateway:device_exposes entry."""
    out = DeviceFields(events=set(EXTRA_EVENT_FIELDS))
    out.series[LINKQUALITY] = ("hourly", None)
    names = {p.get("property") for p in exposes}
    out.battery = "battery" in names or (power_source or "").lower().startswith("battery")

    for p in exposes:
        name, kind, unit, category = p.get("property"), p.get("type"), p.get("unit"), p.get("category")
        if not name or category == "config" or name in SKIPPED or name == LINKQUALITY:
            continue
        if name == ACTION:
            out.action = True
        elif kind == "binary":
            if name in ALARM_FIELDS or (category != "diagnostic" and name in EVENT_FIELDS):
                out.events.add(name)
            elif name == STATE and category != "diagnostic" and p.get("value_on", "ON") == "ON":
                out.events.add(name)
                # A battery-powered switch has a `state` too, but isn't something that's "on".
                out.on_time = not out.battery
        elif kind == "numeric":
            if name == "battery" or (name == "voltage" and unit == BATTERY_VOLTAGE_UNIT):
                out.series[name] = ("daily", unit)
            elif category == "diagnostic":
                continue
            elif name in SETTING_FIELDS:
                out.series[name] = ("setting", unit)
            elif name == "energy" and unit == "kWh":
                out.series[name] = ("counter", unit)
            else:
                out.series[name] = ("gauge", unit)

    if out.battery:
        out.silent_s = SILENT_BATTERY_S
    elif "power" in out.series:
        out.silent_s = SILENT_PLUG_S
    return out
