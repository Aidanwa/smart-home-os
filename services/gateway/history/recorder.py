"""Records what happens in the house (tables in shared/database/models.py, "history_*").

Reports are handled in memory, without waiting for anything; separate tasks save them. Nothing here
may break device control, routines or broadcasts, so errors are logged and skipped. Never log
values, people's movements or tokens.

Runs only where the scheduler holds its lock. See "History" in CLAUDE.md.
"""
import asyncio
import json
import logging
import time
import traceback
import uuid
from collections import deque
from datetime import date, datetime, timedelta, timezone

from core import device_control, origin, presence
from core.origin import UNKNOWN, Origin
from core.presence import PRESENCE_PREFIX
from core.rooms import ROOM_PREFIX, all_rooms
from history import rollup, store
from history.calc import BUCKET, Accumulator, Row, floor_bucket, floor_hour
from history.causes import CauseMatcher
from history.fields import ACTION, LINKQUALITY, STATE, DeviceFields, choose, number
from history.store import HUB, ZIGBEE, GapOp

logger = logging.getLogger(__name__)

SAVE_DELAY_S = 1.0            # events are saved together, within about 2 seconds
SAVE_BATCH = 500
RETRY_MAX_S = 60
MAX_EVENTS = 5000             # waiting to be saved; then the oldest are dropped and a gap recorded
MAX_GAP_OPS = 1000
MAX_WAITING_BUCKETS = 24      # 2 hours of readings
MAX_STARTUP_MESSAGES = 5000

TICK_S = 10
STARTUP_RETRY_S = 30
STOP_TIMEOUT_S = 5
CLOCK_JUMP_S = 2              # the wall clock and the monotonic clock disagree by more than this
CLOCK_WAIT_S = 600            # at startup, wait this long for a clock that's behind the last run
CLEANUP_AFTER = (3, 45)       # local time; the nightly backup starts at 03:00
CLEANUP_SETTLE_S = 3600       # not soon after starting or a clock jump, in case the clock is wrong

# A live report arrives within moments of the device's last_seen. Replays don't, even when Z2M has
# moved last_seen on since the last state it published (any message from the device does that).
LIVE_S = 10
# After a command, Z2M publishes the device's answer (new last_seen, old values) and then the new values
# with the same last_seen. A report this soon after a live one with the same last_seen is live too.
SAME_REPORT_S = 2
# Z2M publishes a group's members as changed before they've answered, with their old last_seen. Such
# a change is held this long for a live report to confirm it; otherwise it's saved as a baseline.
CONFIRM_S = 60
# After a Zigbee outage, a device's first report within this time may show a change from during it.
AFTER_OUTAGE_S = 600
BRIDGE_STATE_WAIT_S = 30      # after MQTT reconnects, how long to wait for Z2M's own status


def _parse(iso) -> datetime | None:
    if not isinstance(iso, str):
        return None
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def _same(a, b) -> bool:
    return type(a) is type(b) and a == b


def _log_error(what: str, error: BaseException):
    """Only the error's type and where it happened: database errors quote the values being saved."""
    frames = traceback.extract_tb(error.__traceback__)
    ours = [f for f in frames if "history" in f.filename] or frames
    where = f" at {ours[-1].filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{ours[-1].lineno}" if ours else ""
    logger.error(f"{what} ({type(error).__name__}{where})")


class HistoryRecorder:
    def __init__(self, bus, scheduler):
        self.bus = bus
        self.scheduler = scheduler
        self.active = False           # this process records
        self._ready = False           # startup finished; messages are handled as they arrive
        self._stopping = False
        self._tasks: list[asyncio.Task] = []
        self._queue: asyncio.Queue | None = None
        self._waiting: deque = deque()         # (time, monotonic, message) until ready
        self._waiting_lost = False

        self._wake = asyncio.Event()
        self._save_lock = asyncio.Lock()       # held for every history write
        self._events: dict[uuid.UUID, dict] = {}                       # waiting to be saved, oldest first
        self._ops: list[GapOp] = []
        self._rows: dict[tuple[str, str, datetime], Row] = {}
        self._hourly: dict[tuple[str, str, datetime], float] = {}      # linkquality
        self._daily: dict[tuple[str, str, date], float] = {}           # battery
        self._lost: tuple[datetime, datetime] | None = None            # dropped while the database was down

        self._set_clock()
        self._bucket = floor_bucket(self._now())
        self._saved_bucket: datetime | None = None   # readings are saved up to the start of this one
        self._steady_since = time.monotonic()  # no clock jump since
        self._cleanup_day: date | None = None

        self._fields: dict[str, DeviceFields] = {}
        self._transitions: dict[str, float] = {}                       # default transition per device
        self._last: dict[tuple[str, str], object] = {}                 # (subject, field) -> last saved value
        self._last_seen: dict[str, datetime] = {}
        self._live_report: dict[str, tuple[datetime, float]] = {}      # last newer live one: (last_seen, monotonic)
        self._unconfirmed: dict[tuple[str, str], tuple[object, float]] = {}  # -> (value, first seen, monotonic)
        self._series: dict[tuple[str, str], Accumulator] = {}
        self._settings: dict[tuple[str, str], float] = {}              # last saved
        self._new_settings: dict[tuple[str, str], float] = {}
        self._kinds: dict[tuple[str, str], tuple[str, str | None]] = {}
        self._users: set[str] = set()
        self._causes = CauseMatcher()

        self._device_gaps: set[str] = set()
        self._zigbee_gap = False
        self._mqtt_up = False
        self._z2m_up: bool | None = None
        self._mqtt_since = time.monotonic()
        self._zigbee_changed = float("-inf")   # monotonic: last time Zigbee went down or came back
        self._listening_since = self._now()
        self._not_heard: set[str] = set()      # devices with no live report since the last outage
        self._starting: set[str] = set()       # devices whose first report arrived during startup

    # ------------------------------------------------------------ clock

    def _set_clock(self):
        self._wall0, self._mono0 = datetime.now(timezone.utc), time.monotonic()

    def _now(self) -> datetime:
        """UTC, moved on by the monotonic clock, so it never goes backwards between clock jumps."""
        return self._wall0 + timedelta(seconds=time.monotonic() - self._mono0)

    def _check_clock(self):
        """The Pi has no clock battery: after a power cut the time is wrong until it syncs."""
        old, new = self._now(), datetime.now(timezone.utc)
        jump = (new - old).total_seconds()
        if abs(jump) <= CLOCK_JUMP_S:
            return
        logger.warning(f"The clock jumped by {jump:.0f} s; history starts a new bucket")
        if self._ready:
            self._roll(old, partial=True)
        self._set_clock()
        self._steady_since = time.monotonic()
        self._bucket = floor_bucket(new)
        self._listening_since = new
        # Otherwise a last_seen from when the clock was ahead would make every report look old.
        self._last_seen = {k: min(v, new) for k, v in self._last_seen.items()}
        self._live_report.clear()
        self._series = {}
        for (ieee, prop, bucket), row in self._rows.items():
            if bucket == self._bucket and row.avg is not None:
                self._series[(ieee, prop)] = Accumulator(new)
                self._series[(ieee, prop)].seed(row)
        if self._ready:
            if jump > 0:
                self._gap(GapOp("add", HUB, old, new, "clock"))
            elif -jump <= 3600:
                self._gap(GapOp("add", HUB, new, old, "clock"))
            else:  # those times are nowhere near right, so just mark the break
                self._gap(GapOp("add", HUB, new, new + timedelta(minutes=1), "clock"))
            if jump < 0:
                self._spawn(self._fix_summaries(new))

    async def _fix_summaries(self, now: datetime):
        try:
            async with self._save_lock:
                await store.clock_changed(now, self.scheduler.tz)
        except Exception as e:
            _log_error("History couldn't adjust to the clock change", e)

    def _spawn(self, coro):
        self._tasks = [t for t in self._tasks if not t.done()]
        self._tasks.append(asyncio.create_task(coro))

    # ------------------------------------------------------------ lifecycle

    async def start(self):
        """Never raises. Does nothing unless this process runs the scheduler."""
        if not self.scheduler.active:
            logger.warning("History isn't recording here: the scheduler isn't running in this process")
            return
        try:
            self.active = True
            self._queue = self.bus.subscribe()   # first, so nothing is missed while loading
            self._mqtt_up, self._z2m_up = self.bus.client is not None, self.bus.z2m_online
            self.bus.add_status_listener(self._on_status)
            presence.add_change_hook(self._on_presence)
            device_control.add_command_hook(self._on_command)
            device_control.add_failure_hook(self._on_failure)
            self._spawn(self._listen())
            self._spawn(self._run())
        except Exception as e:
            _log_error("History failed to start; nothing will be recorded until the gateway restarts", e)
            self._detach()
            self.active = False

    def _detach(self):
        self.bus.remove_status_listener(self._on_status)
        presence.remove_change_hook(self._on_presence)
        device_control.remove_command_hook(self._on_command)
        device_control.remove_failure_hook(self._on_failure)
        if self._queue is not None:
            self.bus.unsubscribe(self._queue)

    async def stop(self):
        """Save everything and the stop time. Never raises, and never holds up shutdown for long."""
        if not self.active:
            return
        self._stopping = True
        try:
            self._detach()
            task = asyncio.create_task(self._finish())
            done, _ = await asyncio.wait({task}, timeout=STOP_TIMEOUT_S)
            if not done:
                task.cancel()
                logger.warning("History couldn't save everything in time; the next start records a gap")
            elif task.exception():
                _log_error("History couldn't save at shutdown", task.exception())
        except Exception as e:
            _log_error("History shutdown failed", e)
        self.active = False

    async def _finish(self):
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if not self._ready:
            return  # nothing was recorded, so the gap continues
        while not self._queue.empty():
            self._handle(self._now(), time.monotonic(), self._queue.get_nowait())
        now = self._now()
        self._check_unconfirmed(everything=True)
        self._roll(now, partial=True)
        async with self._save_lock:
            while self._events or self._ops or self._lost:
                await self._save_events()
            await self._save_readings(now, final=True)
            await store.stopped(now)

    async def _run(self):
        while not self._ready:
            try:
                await self._begin()
            except Exception as e:
                _log_error(f"History couldn't start recording; trying again in {STARTUP_RETRY_S} s", e)
                await asyncio.sleep(STARTUP_RETRY_S)
        self._spawn(self._save_loop())
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self._tick()
            except Exception as e:
                _log_error("History update failed; continuing", e)

    async def _begin(self):
        """Compare the house now with what was last saved, then handle what arrived meanwhile."""
        waited = time.monotonic()
        while (last := await store.last_alive()) and datetime.now(timezone.utc) < last - timedelta(seconds=CLOCK_JUMP_S):
            if time.monotonic() - waited > CLOCK_WAIT_S:
                logger.warning("The clock is still behind the last recorded time; history is starting anyway")
                break
            await asyncio.sleep(TICK_S)
        self._check_clock()

        loaded = await store.load()
        settings = await store.load_settings()
        await self._load_fields()
        tz = self.scheduler.tz
        await store.set_timezone(tz)
        saved = await store.load_bucket(floor_bucket(self._now()))
        twin = await self.bus.get_digital_twin()
        rooms = await all_rooms(self.bus.redis)
        people = {u: await presence.person_state(self.bus.redis, u) for u in loaded.users}
        async with self._save_lock:
            await store.begin(self._now(), tz)

        # No awaits from here on, so nothing else can arrive in between.
        now = self._now()
        if self._waiting_lost:  # too much came in to keep; the snapshot above has the states
            logger.warning("History dropped some messages while starting")
            self._gap(GapOp("add", HUB, self._waiting[0][0] - timedelta(seconds=1), now, "overflow"))
        self._last, self._settings, self._users = loaded.last, settings, loaded.users
        self._device_gaps = loaded.open_gaps - {HUB, ZIGBEE}
        self._zigbee_gap = ZIGBEE in loaded.open_gaps
        self._bucket = floor_bucket(now)
        self._listening_since = now
        for key, row in saved.items():
            if self._kinds.get(key, ("",))[0] in ("gauge", "counter") and row.start == self._bucket:
                self._series[key] = Accumulator(now)
                self._series[key].seed(row)

        # A live report still waiting may already be in the snapshot. Such a device starts from that
        # report instead (as a baseline), so its states stay in order and its readings and any
        # button press still count as new.
        overlapping: dict[str, datetime] = {}
        for at, _, msg in self._waiting:
            if msg.get("type") == "device_update" and not msg.get("retained"):
                seen = _parse((msg.get("state") or {}).get("last_seen"))
                if seen and abs((at - seen).total_seconds()) <= LIVE_S:
                    overlapping.setdefault(str(msg.get("device")), seen)
        for ieee, state in twin.items():
            seen = _parse(state.get("last_seen"))
            if seen:
                first = overlapping.get(ieee)
                self._last_seen[ieee] = min(seen, first - timedelta(milliseconds=1)) if first else min(seen, now)
                if first:
                    self._starting.add(ieee)
                    continue
            for field in self._fields[ieee].events if ieee in self._fields else ():
                self._baseline(ieee, field, state.get(field), now)
        for rid, room in rooms.items():
            self._change(ROOM_PREFIX + rid, "occupied", room.get("occupied"), now, "baseline", allow_null=True)
        changed_meanwhile = {m["user_id"] for _, _, m in self._waiting if m.get("type") == "_presence"}
        for uid, state in people.items():
            if uid not in changed_meanwhile and (state or (PRESENCE_PREFIX + uid, "home") in self._last):
                self._person(uid, state["home"] if state else None, state.get("source") if state else None,
                             UNKNOWN, now, "baseline")

        self._ready = True
        self._update_zigbee()
        while self._waiting:
            self._handle(*self._waiting.popleft())
        self._wake.set()
        kinds = [k for k, _ in self._kinds.values()]
        logger.info(f"History recording: {len(self._fields)} devices, {kinds.count('gauge') + kinds.count('counter')} "
                    f"regular series, {kinds.count('setting')} settings")

    async def _load_fields(self):
        exposes = json.loads(await self.bus.redis.get("gateway:device_exposes") or "{}")
        meta = json.loads(await self.bus.redis.get("gateway:device_meta") or "{}")
        info = json.loads(await self.bus.redis.get("gateway:bridge_info") or "{}")
        self._fields = {i: choose(props, (meta.get(i) or {}).get("power_source")) for i, props in exposes.items()}
        for ieee, f in self._fields.items():
            for prop, kind in f.series.items():
                self._kinds[(ieee, prop)] = kind
        options = (info.get("config") or {}).get("devices") or {}
        self._transitions = {i: o["transition"] for i, o in options.items()
                             if isinstance(o, dict) and number(o.get("transition")) is not None}

    # ------------------------------------------------------------ incoming

    async def _listen(self):
        while True:
            msg = await self._queue.get()
            if msg.get("type") in ("device_update", "room_update"):
                self._intake(msg)

    def _intake(self, msg: dict):
        try:
            self._check_clock()
            item = (self._now(), time.monotonic(), msg)
            if self._ready:
                self._handle(*item)
                return
            self._waiting.append(item)
            if len(self._waiting) > MAX_STARTUP_MESSAGES:
                self._waiting.popleft()
                self._waiting_lost = True
        except Exception as e:
            _log_error("History skipped a message", e)

    def _handle(self, now: datetime, mono: float, msg: dict):
        try:
            kind, state = msg.get("type"), msg.get("state") or {}
            if kind == "device_update":
                self._roll(now)
                # Before its IEEE is known, a device is keyed by name; never save history under that.
                if msg.get("device") == state.get("ieee_address"):
                    self._on_device(msg["device"], state, bool(msg.get("retained")), now, mono)
            elif kind == "room_update":
                subject, value = msg["device"], state.get("occupied")
                seen_before = (subject, "occupied") in self._last
                self._change(subject, "occupied", value, _parse(state.get("since")) or now if seen_before else now,
                             "live" if seen_before else "baseline", allow_null=True)
            elif kind == "_presence":
                self._person(msg["user_id"], msg["home"], msg["source"], msg["origin"],
                             _parse(msg["since"]) or now, "live")
        except Exception as e:
            _log_error("History skipped a message", e)

    def _on_device(self, ieee: str, state: dict, retained: bool, now: datetime, mono: float):
        fields = self._fields.get(ieee)
        if fields is None:
            return  # new: picked up by the next refresh
        seen, before = _parse(state.get("last_seen")), self._last_seen.get(ieee)
        newer = seen is not None and (before is None or seen > before)
        live = newer and not retained and abs((now - seen).total_seconds()) <= LIVE_S
        if newer:
            self._last_seen[ieee] = min(seen, now + timedelta(seconds=LIVE_S))
            if live:
                self._live_report[ieee] = (seen, mono)
            else:
                self._live_report.pop(ieee, None)
        elif not retained and ieee in self._live_report:
            live_seen, live_mono = self._live_report[ieee]
            live = seen == live_seen and mono - live_mono <= SAME_REPORT_S

        if not live:
            for field in fields.events:
                value = state.get(field)
                if retained:
                    self._baseline(ieee, field, value, now)
                elif value is None or _same(self._last.get((ieee, field)), value):
                    self._unconfirmed.pop((ieee, field), None)
                else:
                    held = self._unconfirmed.get((ieee, field))
                    if held is None or not _same(held[0], value):
                        self._unconfirmed[(ieee, field)] = (value, mono)
            return

        # May show a change from while it couldn't be heard.
        unsure = ieee in self._device_gaps or ieee in self._starting or (
            ieee in self._not_heard and mono - self._zigbee_changed <= AFTER_OUTAGE_S)
        self._starting.discard(ieee)
        self._not_heard.discard(ieee)
        if ieee in self._device_gaps:
            self._device_gaps.discard(ieee)
            self._gap(GapOp("close", ieee, end=now))

        for field in fields.events:
            value = state.get(field)
            held = self._unconfirmed.pop((ieee, field), None)
            if value is None or _same(self._last.get((ieee, field)), value):
                continue
            cause = UNKNOWN
            if field == STATE:
                first_seen = held[1] if held and _same(held[0], value) else mono
                cause = self._causes.match(ieee, value, first_seen)
            known = (ieee, field) in self._last and (not unsure or cause != UNKNOWN)
            self._change(ieee, field, value, now, "live" if known else "baseline", cause if known else UNKNOWN)

        action = state.get(ACTION)
        if newer and fields.action and isinstance(action, str) and action:  # newer: never the same press twice
            self._add_event(ieee, ACTION, action, self._last.get((ieee, ACTION)), now, "live")
            self._last[(ieee, ACTION)] = action

        for prop, (kind, _) in fields.series.items():
            value = number(state.get(prop))
            if value is None:
                continue
            key = (ieee, prop)
            if kind == "setting":
                self._new_settings[key] = value
            elif kind == "hourly":
                self._hourly[(ieee, prop, floor_hour(now))] = value
            elif kind == "daily":
                self._daily[(ieee, prop, now.astimezone(self.scheduler.tz).date())] = value
            else:
                if key not in self._series:
                    self._series[key] = Accumulator(now)
                self._series[key].report(now, value)

    def _on_presence(self, user_id: str, home: bool | None, since: str, source: str | None):
        """core.presence hook: someone's state changed, or (home None) tracking stopped."""
        self._intake({"type": "_presence", "user_id": user_id, "home": home, "since": since, "source": source,
                      "origin": origin.current()})

    async def _on_command(self, ieees: list[str], payload: dict):
        self._causes.command(ieees, payload, origin.current(), time.monotonic(), self._transitions)

    def _on_failure(self, ieees: list[str], payload: dict, error: Exception, started: float):
        """device_control hook: a command failed for good. `started` is monotonic."""
        if not isinstance(error, (TimeoutError, device_control.DeviceStateMismatch)):
            self._causes.discard(ieees, payload)
            return
        if not self._ready or self._zigbee_down() or self._zigbee_changed >= started:
            return
        began = self._now() - timedelta(seconds=time.monotonic() - started)
        for ieee in ieees:
            fields, seen = self._fields.get(ieee), self._last_seen.get(ieee)
            # Battery devices sleep, so not answering is normal. One heard from since the command
            # is there, whatever it answered.
            if fields and not fields.battery and seen and seen < began:
                self._device_gap(ieee, seen, "no_answer")

    # ------------------------------------------------------------ events

    def _baseline(self, subject: str, field: str, value, now: datetime):
        self._unconfirmed.pop((subject, field), None)
        self._change(subject, field, value, now, "baseline")

    def _change(self, subject: str, field: str, value, at: datetime, origin_: str, cause: Origin = UNKNOWN,
                allow_null: bool = False):
        """Save an event if the value differs from the last one."""
        key = (subject, field)
        if (value is None and not allow_null) or not isinstance(value, (bool, str, type(None))):
            return
        if key in self._last and _same(self._last[key], value):
            return
        self._add_event(subject, field, value, self._last.get(key), at, origin_, cause)
        self._last[key] = value

    def _person(self, user_id: str, home: bool | None, source: str | None, cause: Origin, at: datetime, origin_: str):
        key = (PRESENCE_PREFIX + user_id, "home")
        if key in self._last and _same(self._last[key], home):
            return
        self._add_event(key[0], key[1], home, self._last.get(key), at, origin_, cause, user_id, source)
        self._last[key] = home

    def _add_event(self, subject: str, field: str, value, prev, at: datetime, origin_: str, cause: Origin = UNKNOWN,
                   person_id: str | None = None, source: str | None = None):
        event_uuid = uuid.uuid4()
        self._events[event_uuid] = {
            "event_uuid": event_uuid, "at": at, "subject": subject,
            "person_id": uuid.UUID(person_id) if person_id else None, "field": field, "value": value, "prev": prev,
            "origin": origin_, "cause": cause.cause, "source": source[:20] if source else None,
            "actor_id": uuid.UUID(cause.actor_id) if cause.actor_id else None,
            "routine_id": uuid.UUID(cause.routine_id) if cause.routine_id else None,
            "routine_name": cause.routine_name[:100] if cause.routine_name else None,
        }
        if len(self._events) > MAX_EVENTS:
            dropped = self._events.pop(next(iter(self._events)))
            self._lose(dropped["at"], self._now())
        self._wake.set()

    def _lose(self, start: datetime, end: datetime):
        """Something was dropped unsaved: a gap covers it once the database works again."""
        end = max(end, start + timedelta(seconds=1))  # an empty gap wouldn't be saved
        if self._lost is None:
            logger.error("History is dropping data: the database has been unavailable for too long")
            self._lost = (start, end)
        else:
            self._lost = (min(self._lost[0], start), max(self._lost[1], end))

    def _check_unconfirmed(self, everything: bool = False):
        mono = time.monotonic()
        for (subject, field), (value, first_seen) in list(self._unconfirmed.items()):
            if everything or mono - first_seen > CONFIRM_S:
                self._baseline(subject, field, value, self._now())

    # ------------------------------------------------------------ gaps

    def _gap(self, op: GapOp):
        self._ops.append(op)
        if len(self._ops) > MAX_GAP_OPS:
            dropped = self._ops.pop(0)
            self._lose(dropped.start or dropped.end, self._now())
        self._wake.set()

    def _device_gap(self, ieee: str, start: datetime, reason: str):
        if ieee in self._device_gaps:
            return
        self._device_gaps.add(ieee)
        self._gap(GapOp("open", ieee, start, reason=reason))
        for (i, _), series in self._series.items():
            if i == ieee:
                series.forget(self._now())

    def _on_status(self, source: str, up: bool):
        """Bus hook. source: "mqtt" (the gateway's connection) or "z2m" (its bridge/state)."""
        self._check_clock()
        self._live_report.clear()  # what comes next may be a replay
        if source == "mqtt":
            if up and not self._mqtt_up:
                self._z2m_up = None  # its retained status is on its way
                self._mqtt_since = time.monotonic()
            self._mqtt_up = up
        else:
            self._z2m_up = up
        if self._ready:
            self._update_zigbee()

    def _zigbee_down(self) -> bool:
        return not self._mqtt_up or self._z2m_up is False

    def _update_zigbee(self):
        now = self._now()
        if self._zigbee_down():
            if not self._zigbee_gap:
                self._zigbee_gap = True
                self._zigbee_changed = time.monotonic()
                self._gap(GapOp("open", ZIGBEE, now, reason="z2m_offline" if self._mqtt_up else "mqtt_down"))
                self._roll(now)
                for series in self._series.values():
                    series.forget(now)
        elif self._zigbee_gap and self._z2m_up:
            self._zigbee_gap = False
            self._zigbee_changed = time.monotonic()
            self._listening_since = now
            self._not_heard = set(self._fields)
            self._gap(GapOp("close", ZIGBEE, end=now))

    def _check_silent(self):
        if self._zigbee_down() or self._zigbee_gap:
            return
        now, present = self._now(), set(self.bus._device_registry.values())
        for ieee, fields in self._fields.items():
            seen = self._last_seen.get(ieee)
            if seen and ieee in present and ieee not in self._device_gaps:
                if (now - max(seen, self._listening_since)).total_seconds() > fields.silent_s:
                    self._device_gap(ieee, seen, "silent")

    # ------------------------------------------------------------ saving

    def _roll(self, now: datetime, partial: bool = False):
        """Finish the current bucket if it's over (or now, if partial)."""
        end = self._bucket + BUCKET
        if now < end and not partial:
            return
        current = floor_bucket(now)
        for (ieee, prop), series in self._series.items():
            row = series.close(self._bucket, min(end, max(now, self._bucket)), now if partial else current)
            if row is not None:
                self._rows[(ieee, prop, self._bucket)] = row
        for (ieee, prop), value in self._new_settings.items():
            if self._settings.get((ieee, prop)) != value:
                self._rows[(ieee, prop, self._bucket)] = Row(self._bucket, None, None, None, value, 0)
                self._settings[(ieee, prop)] = value
        self._new_settings = {}
        self._bucket = current
        buckets = sorted({b for _, _, b in self._rows})
        if len(buckets) > MAX_WAITING_BUCKETS:
            self._lose(buckets[0], buckets[0] + BUCKET)
            self._rows = {k: r for k, r in self._rows.items() if k[2] != buckets[0]}
        self._hourly = {k: v for k, v in self._hourly.items() if k[2] > now - timedelta(days=1)}

    async def _save_loop(self):
        wait = 0
        while True:
            await self._wake.wait()
            await asyncio.sleep(SAVE_DELAY_S)
            self._wake.clear()
            try:
                async with self._save_lock:
                    while self._events or self._ops or self._lost:
                        await self._save_events()
                wait = 0
            except Exception as e:
                wait = min(RETRY_MAX_S, max(2, wait * 2))
                _log_error(f"History couldn't save events; trying again in {wait} s", e)
                await asyncio.sleep(wait)
                self._wake.set()

    async def _save_events(self):
        """Save one batch. Caller holds _save_lock. Nothing is removed until it's saved."""
        ids = list(self._events)[:SAVE_BATCH]
        ops, lost = list(self._ops), self._lost
        extra = [GapOp("add", HUB, lost[0], lost[1], "overflow")] if lost else []
        await store.save_events([self._events[i] for i in ids], ops + extra)
        for i in ids:
            self._events.pop(i, None)
        done = {id(op) for op in ops}
        self._ops = [op for op in self._ops if id(op) not in done]
        if self._lost == lost:
            self._lost = None

    async def _save_readings(self, now: datetime, final: bool = False):
        """Caller holds _save_lock. Link quality and battery wait for the end of the hour."""
        rows, hour = dict(self._rows), floor_hour(now)
        hourly = {k: v for k, v in self._hourly.items() if final or k[2] < hour}
        daily = dict(self._daily) if hourly or final else {}
        await store.save_readings(now, self._kinds, rows, hourly, daily)
        for mine, saved in ((self._rows, rows), (self._hourly, hourly), (self._daily, daily)):
            for k, v in saved.items():
                if mine.get(k) == v:
                    del mine[k]

    async def _tick(self):
        self._check_clock()
        self._check_unconfirmed()
        if (not self._z2m_up and self._z2m_up is not False and self._mqtt_up
                and time.monotonic() - self._mqtt_since > BRIDGE_STATE_WAIT_S):
            self._z2m_up = True  # Z2M hasn't said it's offline
            self._update_zigbee()
        self._roll(self._now())
        if self._bucket != self._saved_bucket or self._rows:
            self._check_silent()
            await self._maintain()

    async def _maintain(self):
        """Every 5 minutes: save readings, refresh names and fields, then summaries and cleanup."""
        now, saved_to = self._now(), self._bucket
        async with self._save_lock:
            await self._save_readings(now)
        self._saved_bucket = saved_to
        await self._refresh(now)

        def settled() -> bool:
            return not (self._events or self._ops or self._lost or any(k[2] < saved_to for k in self._rows))

        tz = self.scheduler.tz
        await store.set_timezone(tz)
        for step in (lambda: rollup.next_hour(saved_to), lambda: rollup.next_day(now, tz)):
            more = True
            while more:
                async with self._save_lock:
                    # Checked with the lock held: summaries only use what's saved.
                    more = settled() and await step()
                await asyncio.sleep(0.05)

        local = now.astimezone(tz)
        if (self._cleanup_day != local.date() and (local.hour, local.minute) >= CLEANUP_AFTER
                and time.monotonic() - self._steady_since > CLEANUP_SETTLE_S):
            await rollup.cleanup(now, tz, self._save_lock)
            self._cleanup_day = local.date()

    async def _refresh(self, now: datetime):
        """Pick up new, renamed and removed devices and rooms."""
        known = set(self._fields)
        await self._load_fields()
        registry = {ieee: name for name, ieee in self.bus._device_registry.items()}
        current = {i: (n, self._fields[i].on_time if i in self._fields else False) for i, n in registry.items()}
        rooms = await store.room_names()
        current |= {ROOM_PREFIX + i: (n, False) for i, n in rooms.items()}
        # An empty registry means Z2M's device list hasn't arrived, not that everything is gone.
        complete = {"room", "device"} if registry else {"room"}
        async with self._save_lock:
            removed = await store.save_subjects(now, current, complete)
        self._device_gaps |= removed
        self._series = {k: s for k, s in self._series.items() if k[0] not in removed}
        if new := set(self._fields) - known:
            twin = await self.bus.get_digital_twin()
            for ieee in new:
                state = twin.get(ieee) or {}
                for field in self._fields[ieee].events:
                    if (ieee, field) not in self._last:
                        self._baseline(ieee, field, state.get(field), self._now())

    # ------------------------------------------------------------ deletion

    async def delete_person(self, user_id: uuid.UUID) -> int:
        """Delete someone's home/away history, saved or not. Tracking goes on: if they're still
        tracked, a new baseline starts now. Raises if the database can't delete it."""
        uid = str(user_id)
        key = (PRESENCE_PREFIX + uid, "home")
        async with self._save_lock:  # waits for a save in progress, and holds off the next one
            unsaved = [i for i, e in self._events.items() if e["person_id"] == user_id]
            for i in unsaved:
                del self._events[i]
            self._waiting = deque(w for w in self._waiting
                                  if not (w[2].get("type") == "_presence" and w[2]["user_id"] == uid))
            # Forget the old state too, or the next event would save it as its previous value.
            had, old = key in self._last, self._last.pop(key, None)
            try:
                deleted = await store.delete_person(user_id)
            except BaseException:
                if had and key not in self._last:
                    self._last[key] = old
                raise
            if self._ready:
                state = await presence.person_state(self.bus.redis, uid)
                if state and key not in self._last:
                    self._person(uid, state["home"], None, UNKNOWN, self._now(), "baseline")
        return deleted + len(unsaved)
