"""Who or what is behind the command being handled, for the history only (never for access checks).

Routes and routine runs set it around their device, group and home/away changes. New tasks copy
the context they're created in, so a routine started by another one sets its own.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Origin:
    cause: str = "unknown"            # app | assistant | claude (connector) | shortcut (any API token) | routine | unknown
    actor_id: str | None = None       # the user, for app / assistant / shortcut
    routine_id: str | None = None
    routine_name: str | None = None   # its name at the time


UNKNOWN = Origin()
_current: ContextVar[Origin] = ContextVar("command_origin", default=UNKNOWN)


def current() -> Origin:
    return _current.get()


@contextmanager
def acting_as(origin: Origin):
    token = _current.set(origin)
    try:
        yield
    finally:
        _current.reset(token)
