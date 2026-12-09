"""Rest timers between sets (and the fitness test's 12-minute countdown): a push to the person's devices when the rest is over.

The phone's own countdown stops while the app is in the background (iOS pauses it), so the hub
sends the "rest over" notification. One timer per person, kept in memory: starting a new one
replaces it, and a restart loses it (the app's countdown still shows).
"""
import asyncio
import logging
import uuid

from core import push

logger = logging.getLogger(__name__)

MIN_S, MAX_S = 10, 900
_timers: dict[uuid.UUID, asyncio.Task] = {}


async def _ring(user_id: uuid.UUID, seconds: int, what: str | None, kind: str) -> None:
    try:
        await asyncio.sleep(seconds)
        if kind == "test":  # the 12-minute fitness test's countdown
            await push.send([user_id], "Time's up", "Stop and note the distance.",
                            url="/#health/workouts/test", tag="health-rest", urgency="high", retry=False)
        else:
            await push.send([user_id], "Rest over", f"Time for your next set{' of ' + what if what else ''}.",
                            url="/#health/workouts/new", tag="health-rest", urgency="high", retry=False)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # never the values; only that it failed
        logger.warning(f"Rest timer push failed: {type(e).__name__}")
    finally:
        if _timers.get(user_id) is asyncio.current_task():
            _timers.pop(user_id, None)


def start(user_id: uuid.UUID, seconds: int, what: str | None, kind: str = "rest") -> None:
    cancel(user_id)
    _timers[user_id] = asyncio.create_task(_ring(user_id, seconds, what, kind))


def cancel(user_id: uuid.UUID) -> bool:
    task = _timers.pop(user_id, None)
    if task is None:
        return False
    task.cancel()
    return True
