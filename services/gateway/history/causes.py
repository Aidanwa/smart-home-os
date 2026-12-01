"""Best guess at what switched a device: remember recent commands, then match them to on/off reports
by timing. Kept in memory only. Not an audit log. No I/O here.

A command never creates an event, and no match means "unknown", not "wall switch"."""
from dataclasses import dataclass

from core.origin import UNKNOWN, Origin

MATCH_S = 15          # plus the transition: a fade to off is only reported once it ends
MAX_PER_DEVICE = 30


def expected_state(payload: dict) -> str | None:
    """"ON", "OFF" or "TOGGLE" if this command can switch a device, else None."""
    state = str(payload.get("state") or "").upper()
    if state in ("ON", "OFF", "TOGGLE"):
        return state
    brightness = payload.get("brightness")
    if isinstance(brightness, (int, float)) and not isinstance(brightness, bool):
        return "ON" if brightness > 0 else "OFF"
    return None


@dataclass
class _Command:
    expected: str
    origin: Origin
    sent: float        # monotonic
    expires: float
    payload: dict      # the caller's own object, to find this command again if sending fails


class CauseMatcher:
    def __init__(self):
        self._commands: dict[str, list[_Command]] = {}

    def command(self, ieees: list[str], payload: dict, origin: Origin, now: float,
                default_transitions: dict[str, float] | None = None) -> None:
        expected = expected_state(payload)
        if expected is None:
            return
        for ieee in ieees:
            transition = payload.get("transition")
            if not isinstance(transition, (int, float)):
                transition = (default_transitions or {}).get(ieee) or 0
            live = [c for c in self._commands.get(ieee, []) if c.expires >= now]
            live.append(_Command(expected, origin, now, now + MATCH_S + max(0, transition), payload))
            self._commands[ieee] = live[-MAX_PER_DEVICE:]

    def discard(self, ieees: list[str], payload: dict) -> None:
        """The command never went out (MQTT was down)."""
        for ieee in ieees:
            self._commands[ieee] = [c for c in self._commands.get(ieee, []) if c.payload is not payload]

    def match(self, ieee: str, value, at: float) -> Origin:
        """The origin of a new on/off change first seen at `at` (monotonic). Uses up what it matches,
        and anything older: reports arrive in order."""
        commands = [c for c in self._commands.get(ieee, []) if c.expires >= at]
        wanted = str(value).upper()
        fits = [c for c in commands if c.sent <= at and c.expected in (wanted, "TOGGLE")]
        if not fits:
            self._commands[ieee] = commands
            return UNKNOWN
        same = all(c.origin == fits[0].origin for c in fits)
        # One source: use its oldest command, so quick on-off-on presses each get theirs.
        used_up_to = commands.index(fits[0] if same else fits[-1])
        self._commands[ieee] = commands[used_up_to + 1:]
        return fits[0].origin if same else UNKNOWN

    def clear(self) -> None:
        self._commands.clear()
