"""Device and group control shared by the HTTP routes and (later) the routine scheduler.

Raises plain exceptions; callers map them to HTTP codes or run-log results.
"""
import json
import logging
import time
from typing import Awaitable, Callable

from core.mqtt_bus import AsyncMqttBus

logger = logging.getLogger(__name__)


# Called with (IEEE addresses, payload) before a device or group command is sent from the app, a
# routine or the agent. The day-curve controller uses it to pause lights someone set by hand
# (curves/controller.py). Its own commands are published directly, so they never come through here.
CommandHook = Callable[[list[str], dict], Awaitable[None]]
_command_hooks: list[CommandHook] = []


def add_command_hook(fn: CommandHook) -> None:
    _command_hooks.append(fn)


def remove_command_hook(fn: CommandHook) -> None:
    if fn in _command_hooks:
        _command_hooks.remove(fn)


# Called with (IEEE addresses, payload) after the hooks above; returns the payload to send. The
# day-curve controller adds its brightness and warmth to a plain "on", so lights come on at them.
PayloadFilter = Callable[[list[str], dict], Awaitable[dict]]
_payload_filters: list[PayloadFilter] = []


def add_payload_filter(fn: PayloadFilter) -> None:
    _payload_filters.append(fn)


def remove_payload_filter(fn: PayloadFilter) -> None:
    if fn in _payload_filters:
        _payload_filters.remove(fn)


# Called with (IEEE addresses, the payload object the command hooks got, error, monotonic start time)
# when a command fails for good, just before the error goes back to the caller. Must not block.
FailureHook = Callable[[list[str], dict, Exception, float], None]
_failure_hooks: list[FailureHook] = []


def add_failure_hook(fn: FailureHook) -> None:
    _failure_hooks.append(fn)


def remove_failure_hook(fn: FailureHook) -> None:
    if fn in _failure_hooks:
        _failure_hooks.remove(fn)


def _failed(ieees: list[str], payload: dict, error: Exception, started: float) -> None:
    for fn in list(_failure_hooks):
        try:
            fn(ieees, payload, error, started)
        except Exception:
            logger.exception("Device failure hook failed; continuing")


async def _filter(ieees: list[str], payload: dict) -> dict:
    for fn in list(_payload_filters):
        try:
            payload = await fn(ieees, payload)
        except Exception:
            logger.exception("Device payload filter failed; sending the command as it was")
    return payload


async def _notify(ieees: list[str], payload: dict) -> None:
    for fn in list(_command_hooks):
        try:
            await fn(ieees, payload)
        except Exception:
            logger.exception("Device command hook failed; sending anyway")


async def group_members(bus, group_name: str) -> list[str]:
    """IEEE addresses of a Z2M group's members (by group friendly_name or id)."""
    raw = await bus.redis.get("gateway:groups")
    for g in (json.loads(raw) if raw else []):
        if isinstance(g, dict) and (g.get("friendly_name") == group_name or str(g.get("id")) == str(group_name)):
            return [m.get("ieee_address") for m in g.get("members") or [] if m.get("ieee_address")]
    return []


class MqttDisconnected(RuntimeError):
    """The bus has no live MQTT client right now."""


class DeviceStateMismatch(RuntimeError):
    """The device replied, but its reported on/off state isn't the one requested."""


async def resolve_friendly_name(bus: AsyncMqttBus, device_id: str) -> str:
    """Accepts an IEEE address or a friendly_name and returns the friendly_name Z2M routes on."""
    target_ieee = bus._device_registry.get(device_id, device_id)
    raw_state_str = await bus.redis.hget("gateway:digital_twin", target_ieee)
    if raw_state_str:
        return json.loads(raw_state_str).get("friendly_name", device_id)
    return device_id


def _state_matches(requested: str | None, reply: dict) -> bool:
    """Only an explicit ON/OFF can be checked. TOGGLE, brightness and colour can't be matched
    reliably, and a reply that doesn't report `state` at all is given the benefit of the doubt."""
    if requested not in ("ON", "OFF"):
        return True
    reported = reply.get("state")
    return reported is None or str(reported).upper() == requested


async def set_device(bus: AsyncMqttBus, device_id: str, payload: dict, verify_state: bool = True) -> dict:
    """Publish a state change and return the device's confirmed state.

    The RPC resolves on the device's state publishes from any source. For an ON/OFF request it
    waits for a report with the requested state and skips the others: stale ones (a bulb's
    late report of the previous change, duplicated frames from the adapter, a wall-switch press)
    otherwise made a quick on-then-off look like a failure. With no matching report in time the
    command is sent once more; if that also times out and the device reports the other state,
    DeviceStateMismatch is raised.
    Raises TimeoutError if the device doesn't answer, MqttDisconnected if MQTT is down.
    verify_state=False skips the ON/OFF check (a long fade-to-off can still report ON mid-transition).
    """
    if not bus.client:
        raise MqttDisconnected("MQTT Bus is disconnected")

    friendly_name = await resolve_friendly_name(bus, device_id)
    ieee = bus._device_registry.get(friendly_name, device_id)
    await _notify([ieee], payload)
    started = time.monotonic()
    try:
        return await _send_and_confirm(bus, friendly_name, await _filter([ieee], payload), verify_state)
    except Exception as e:
        _failed([ieee], payload, e, started)
        raise


async def _send_and_confirm(bus: AsyncMqttBus, friendly_name: str, payload: dict, verify_state: bool) -> dict:
    topic = f"{bus.z2m_base}/{friendly_name}/set"
    requested = payload.get("state") if verify_state else None
    if requested not in ("ON", "OFF"):
        return await bus.rpc(topic, dict(payload))

    accept = lambda reply: _state_matches(requested, reply)  # noqa: E731
    try:
        return await bus.rpc(topic, dict(payload), accept=accept)
    except TimeoutError:
        logger.warning(f"'{friendly_name}' didn't report {requested} in time; sending once more")
    try:
        return await bus.rpc(topic, dict(payload), accept=accept)
    except TimeoutError:
        raw = await bus.redis.hget("gateway:digital_twin", bus._device_registry.get(friendly_name, friendly_name))
        reported = (json.loads(raw) if raw else {}).get("state")
        if reported is not None and str(reported).upper() != requested:
            raise DeviceStateMismatch(
                f"Device '{friendly_name}' reports state {reported} after being asked for {requested}."
            )
        raise


async def send_device(bus: AsyncMqttBus, device_id: str, payload: dict) -> None:
    """Fire-and-forget device command, for write-only settings the device never reports back."""
    if not bus.client:
        raise MqttDisconnected("MQTT Bus is disconnected")
    friendly_name = await resolve_friendly_name(bus, device_id)
    await bus.client.publish(f"{bus.z2m_base}/{friendly_name}/set", json.dumps(payload))


async def send_device_get(bus: AsyncMqttBus, device_id: str, payload: dict) -> None:
    """Ask a device to report these properties (Z2M /get); the answers arrive as state updates."""
    if not bus.client:
        raise MqttDisconnected("MQTT Bus is disconnected")
    friendly_name = await resolve_friendly_name(bus, device_id)
    await bus.client.publish(f"{bus.z2m_base}/{friendly_name}/get", json.dumps(payload))


async def set_group(bus: AsyncMqttBus, group_name: str, payload: dict) -> None:
    """Fire-and-forget group command; member updates trickle into the twin."""
    if not bus.client:
        raise MqttDisconnected("MQTT Bus is disconnected")
    members = await group_members(bus, group_name)
    await _notify(members, payload)
    started = time.monotonic()
    try:
        filtered = await _filter(members, payload)
        await bus.client.publish(f"{bus.z2m_base}/{group_name}/set", json.dumps(filtered))
    except Exception as e:
        _failed(members, payload, e, started)
        raise
