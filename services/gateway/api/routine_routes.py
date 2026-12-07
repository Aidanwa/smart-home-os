"""Routines CRUD, enable/disable, run-now, run history and a preview for the editor.

Admins see and manage every routine; a member sees only their own, needs the "routines" ability
to change them, and can only use devices they have access to (view for triggers, conditions and
notification readings, control for actions; core/access.py). The creator is the run-as owner
(whose Spotify/LLM credentials and device access the runs use).
"""
import asyncio
import json
import uuid
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.core import get_db
from shared.database.models import Routine, RoutineRun, User, UserPreference
from api.auth import get_current_user
from core.access import CONTROL, VIEW, Access, get_access, require_perm
from scheduler.engine import Scheduler
from scheduler import agent_client, templates
from api.calendar_routes import calendar_on
from scheduler.schema import (AgentAction, DeviceAction, DeviceCondition, DeviceTrigger, FadeAction, GroupAction, HealthCondition, NotifyAction,
                              PresenceCondition, PresenceTrigger, RoomCondition, RoomTrigger, RoutineAction, RoutineSpec,
                              SpotifyCtrlAction, SpotifyPlayAction, TodoCondition, is_one_time, leaf_conditions)
from core import presence, push
from core.rooms import all_rooms
from scheduler.timing import upcoming

ALERT_STATUSES = ("failed", "partial", "missed", "interrupted")

router = APIRouter(prefix="/api/routines", tags=["Routines"])


def get_scheduler(request: Request) -> Scheduler:
    return request.app.state.scheduler


async def get_name_maps(request: Request, access: Access = Depends(get_access)) -> tuple[dict, dict]:
    """({ieee: name}, {room id: name}) for showing and saving notification placeholders by name.
    A member's maps hold only what they can see, so a hidden device's name matches nothing."""
    devices, rooms = await templates.name_maps(request.app.state.bus.redis)
    if not access.is_admin:
        devices = {k: v for k, v in devices.items() if access.device_level(k) >= VIEW}
        rooms = {k: v for k, v in rooms.items() if access.room_level(k)}
    return devices, rooms


PRIVATE_PRESETS = ("health:", "todo:")


def _private(preset: str | None) -> bool:
    """Made from a health or to-do reminder (health/reminders.py, todos/reminders.py): only its owner
    sees it, not even admins."""
    return bool(preset and preset.startswith(PRIVATE_PRESETS))


def _mine(r: Routine, access: Access) -> bool:
    return r.owner_user_id == access.user_id or (access.is_admin and not _private(r.preset))


def _visible_clause(access: Access):
    """SQL filter on Routine for what this user may see (the same rule as _mine)."""
    if not access.is_admin:
        return Routine.owner_user_id == access.user_id
    return or_(Routine.owner_user_id == access.user_id, Routine.preset.is_(None),
               ~or_(*(Routine.preset.startswith(p) for p in PRIVATE_PRESETS)))


async def _check_refs(request: Request, spec: RoutineSpec, access: Access) -> None:
    """403 listing every device, group or room the routine uses that its owner may not."""
    if access.is_admin:
        return
    bus = request.app.state.bus
    names: dict[str, str] = {}

    async def name(ieee: str) -> str:
        if not access.device_level(ieee):
            return "a device you don't have access to"
        if ieee not in names:
            raw = await bus.redis.hget("gateway:digital_twin", ieee)
            names[ieee] = (json.loads(raw) if raw else {}).get("friendly_name", ieee)
        return names[ieee]

    problems = []
    for t in spec.triggers:
        if isinstance(t, DeviceTrigger) and access.target_level(t.device) < VIEW:
            problems.append(f"Trigger {t.id}: {await name(t.device)}")
        if isinstance(t, RoomTrigger) and not access.room_level(str(t.room)):
            problems.append(f"Trigger {t.id}: a room you don't have access to")
    for i, c in enumerate(leaf_conditions(spec.conditions), 1):
        if isinstance(c, DeviceCondition) and access.target_level(c.device) < VIEW:
            problems.append(f"Condition {i}: {await name(c.device)}")
        if isinstance(c, RoomCondition) and not access.room_level(str(c.room)):
            problems.append(f"Condition {i}: a room you don't have access to")
    presence_refs = [(f"Trigger {t.id}", t.who) for t in spec.triggers if isinstance(t, PresenceTrigger)]
    presence_refs += [(f"Condition {i}", c.who) for i, c in enumerate(leaf_conditions(spec.conditions), 1)
                      if isinstance(c, PresenceCondition)]
    for label, who in presence_refs:
        if access.target_level(presence.target(who, "home")[0]) < VIEW:
            problems.append(f"{label}: " + ("the whole household's home/away" if who in ("anyone", "everyone")
                                            else "someone whose home/away you can't see"))
    groups = None
    for a in spec.actions:
        device = getattr(a, "device", None) if isinstance(a, (DeviceAction, FadeAction)) else None
        group = getattr(a, "group", None) if isinstance(a, (GroupAction, FadeAction)) else None
        if device and access.device_level(device) < CONTROL:
            problems.append(f"Action {a.id}: {await name(device)} (needs control)")
        if group is not None:
            if groups is None:
                raw = await bus.redis.get("gateway:groups")
                groups = {g.get("id"): g for g in (json.loads(raw) if raw else []) if isinstance(g, dict)}
            g = groups.get(group)
            if g is not None and access.group_level(g) < CONTROL:
                problems.append(f"Action {a.id}: a group with lights you can't control")
        if isinstance(a, NotifyAction):
            text = f"{a.title or ''} {a.message}"
            if any(access.device_level(d) < VIEW for d in templates.device_refs(text)) or                     any(not access.room_level(r) for r in templates.room_refs(text)):
                problems.append(f"Action {a.id}: the message reads a device or room you don't have access to")
        if isinstance(a, AgentAction) and not access.can("assistant"):
            problems.append(f"Action {a.id}: your account can't use the assistant")
    if problems:
        raise HTTPException(status_code=403, detail="Your account can't use: " + "; ".join(problems))


def _actions_out(actions: list | None, maps: tuple[dict, dict] | None) -> list | None:
    """Stored notify placeholders hold IDs; show them with names."""
    if not maps or not actions:
        return actions
    out = []
    for a in actions:
        if isinstance(a, dict) and a.get("type") == "notify":
            a = {**a, "title": templates.to_names(a.get("title"), *maps),
                 "message": templates.to_names(a.get("message"), *maps)}
        out.append(a)
    return out


def _actions_in(spec: RoutineSpec, maps: tuple[dict, dict]) -> list[str]:
    """Notify placeholders typed with names -> IDs, in place. Returns the ones that match nothing."""
    problems = []
    for a in spec.actions:
        if isinstance(a, NotifyAction):
            a.title, p1 = templates.to_ids(a.title, *maps)
            a.message, p2 = templates.to_ids(a.message, *maps)
            problems += [f"Action {a.id}: {p}" for p in p1 + p2]
    return problems


class EnabledRequest(BaseModel):
    enabled: bool


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _reminder_done(r: Routine, sched: Scheduler) -> bool:
    """A one-time routine whose every date/time is in the past (whether or not it's enabled)."""
    if not is_one_time(r.triggers or []):
        return False
    now = datetime.now(timezone.utc)
    for t in r.triggers:
        hh, mm = map(int, t["at"].split(":"))
        if datetime.combine(date.fromisoformat(t["date"]), time(hh, mm), tzinfo=sched.tz) > now:
            return False
    return True


def _out(r: Routine, sched: Scheduler, owner_name: str | None = None, reviewed: dict | None = None,
         maps: tuple[dict, dict] | None = None) -> dict:
    return {
        "id": str(r.id), "name": r.name, "description": r.description, "enabled": r.enabled,
        "mode": r.mode, "grace_minutes": r.grace_minutes, "delete_when_done": r.delete_when_done,
        "triggers": r.triggers, "conditions": r.conditions, "actions": _actions_out(r.actions, maps),
        "owner_user_id": str(r.owner_user_id), "owner_username": owner_name, "preset": r.preset,
        "last_run_at": _iso(r.last_run_at), "last_run_status": r.last_run_status,
        "next_fire_at": _iso(sched.next_fire_at(r.id)), "running": sched.is_running(r.id),
        "one_time": is_one_time(r.triggers or []), "done": _reminder_done(r, sched),
        "created_at": _iso(r.created_at), "updated_at": _iso(r.updated_at),
        # This user marked the latest problem run as reviewed (a newer run clears it).
        "reviewed": bool(reviewed and r.last_run_at and reviewed.get(str(r.id)) == _iso(r.last_run_at)),
    }


def _run_out(run: RoutineRun) -> dict:
    return {
        "id": str(run.id), "trigger_id": run.trigger_id, "trigger_type": run.trigger_type,
        "scheduled_for": _iso(run.scheduled_for), "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at), "status": run.status, "late_seconds": run.late_seconds,
        "trigger_detail": run.trigger_detail, "steps": run.steps, "error": run.error,
    }


def _apply(r: Routine, spec: RoutineSpec):
    data = spec.model_dump(mode="json")
    for field in ("name", "description", "enabled", "mode", "grace_minutes", "delete_when_done", "triggers",
                  "conditions", "actions"):
        setattr(r, field, data[field])


def _health_conditions(conditions: list) -> list[str]:
    """The health conditions in stored (JSON) conditions, normalised for comparing."""
    out = []
    for c in conditions or []:
        for leaf in (c.get("conditions", []) if c.get("type") == "any" else [c]):
            if leaf.get("type") == "health":
                out.append(json.dumps(HealthCondition.model_validate(leaf).model_dump(mode="json"), sort_keys=True))
            elif leaf.get("type") == "todo":
                out.append(json.dumps(TodoCondition.model_validate(leaf).model_dump(mode="json"), sort_keys=True))
    return sorted(out)


def _health_texts(actions: list) -> list[str]:
    """Notify texts (stored JSON) that use {health:…} or {calendar:…} placeholders."""
    return sorted(t for a in actions or [] if a.get("type") == "notify"
                  for t in (a.get("title") or "", a.get("message") or "") if templates.has_private(t))


def _calendar_parts(triggers: list, conditions: list) -> list[str]:
    """Calendar triggers and conditions in stored (JSON) form, normalised for comparing."""
    out = [json.dumps({k: v for k, v in t.items() if k != "id"}, sort_keys=True)
           for t in triggers or [] if t.get("type") == "calendar"]
    for c in conditions or []:
        for leaf in (c.get("conditions", []) if c.get("type") == "any" else [c]):
            if leaf.get("type") == "calendar":
                out.append(json.dumps(leaf, sort_keys=True))
    return sorted(out)


def _check_health_owner(r: Routine, spec: RoutineSpec, access: Access):
    """Health and calendar conditions, calendar triggers and {health:…} placeholders read the owner's
    own data, so only the owner may add or change them (an admin editing someone else's routine could
    otherwise probe their health data or calendar)."""
    if r.owner_user_id == access.user_id:
        return
    data = spec.model_dump(mode="json")
    if (_health_conditions(data["conditions"]) != _health_conditions(r.conditions)
            or _health_texts(data["actions"]) != _health_texts(r.actions)):
        raise HTTPException(status_code=403, detail="Only the routine's owner can add or change its health or to-do conditions or {health:…}/{calendar:…}/{todo:…} placeholders.")
    if _calendar_parts(data["triggers"], data["conditions"]) != _calendar_parts(r.triggers, r.conditions):
        raise HTTPException(status_code=403, detail="Only the routine's owner can add or change its calendar triggers or conditions.")


async def _require_calendar(db: AsyncSession, owner_id, spec: RoutineSpec, before: Routine | None = None):
    """New or changed calendar triggers/conditions need the owner's calendar on (Settings → Connections)."""
    data = spec.model_dump(mode="json")
    parts = _calendar_parts(data["triggers"], data["conditions"])
    if not parts or (before is not None and parts == _calendar_parts(before.triggers, before.conditions)):
        return
    if not await calendar_on(db, owner_id):
        raise HTTPException(status_code=422, detail="Turn on your calendar first (Settings → Connections → Calendar).")


def _require_location_for_sun(spec: RoutineSpec, sched: Scheduler):
    if spec.uses_sun() and sched.active and sched.loc is None:
        raise HTTPException(status_code=422, detail="Sunrise/sunset needs the home location: set your address in Settings → Home first.")


def _called(actions) -> list[str]:
    """Routine ids that a routine's actions start (parsed actions or the stored JSON)."""
    out = []
    for a in actions or []:
        kind, target = (a.get("type"), a.get("routine")) if isinstance(a, dict) else (a.type, getattr(a, "routine", None))
        if kind == "routine" and target:
            out.append(str(target))
    return out


async def _check_calls(db: AsyncSession, spec: RoutineSpec, routine_id: uuid.UUID | None, access: Access | None = None):
    """Routine actions must name existing routines (a member: their own) and must not lead back to this one."""
    targets = _called(spec.actions)
    if not targets:
        return
    rows = (await db.execute(select(Routine.id, Routine.name, Routine.actions, Routine.owner_user_id, Routine.preset))).all()
    names = {str(i): n for i, n, _, _, _ in rows}
    calls = {str(i): _called(acts) for i, _, acts, _, _ in rows}
    owners = {str(i): o for i, _, _, o, _ in rows}
    private = {str(i) for i, _, _, _, p in rows if _private(p)}
    me = str(routine_id) if routine_id else None
    for t in targets:
        if t not in names or (access is not None and owners[t] != access.user_id
                              and (not access.is_admin or t in private)):
            raise HTTPException(status_code=422, detail=f"A 'run routine' action names a routine that doesn't exist ({t})")
    if me is None:
        return  # a new routine: nothing can call it yet
    calls[me] = targets
    names[me] = spec.name

    def path_back(node: str, seen: list[str]) -> list[str] | None:
        for nxt in calls.get(node, []):
            if nxt == me:
                return seen + [nxt]
            if nxt not in seen:
                found = path_back(nxt, seen + [nxt])
                if found:
                    return found
        return None

    loop = path_back(me, [me])
    if loop:
        chain = " → ".join(names.get(i, i) for i in loop)
        raise HTTPException(status_code=422, detail=f"Routines can't call each other in a loop: {chain}")


async def _get_or_404(db: AsyncSession, routine_id: uuid.UUID, access: Access) -> Routine:
    """The routine, if this user may see it (a member: only their own)."""
    r = await db.get(Routine, routine_id)
    if not r or not _mine(r, access):
        raise HTTPException(status_code=404, detail="Routine not found")
    return r


@router.get("")
async def list_routines(db: AsyncSession = Depends(get_db), user=Depends(get_current_user),
                        sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                        access: Access = Depends(get_access)):
    q = (select(Routine, User.username).join(User, User.id == Routine.owner_user_id)
         .where(_visible_clause(access)).order_by(Routine.name))
    rows = (await db.execute(q)).all()
    prefs = await db.get(UserPreference, user.id)
    reviewed = (prefs.ui_settings or {}).get("routines_reviewed", {}) if prefs else {}
    return {
        "timezone": sched.tz.key,
        "scheduler_active": sched.active,
        "routines": [_out(r, sched, name, reviewed, maps) for r, name in rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_routine(spec: RoutineSpec, request: Request, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                         access: Access = Depends(require_perm("routines"))):
    _require_location_for_sun(spec, sched)
    await _require_calendar(db, user.id, spec)
    await _check_calls(db, spec, None, access)
    _actions_in(spec, maps)
    await _check_refs(request, spec, access)
    r = Routine(owner_user_id=user.id)
    _apply(r, spec)
    db.add(r)
    await db.commit()
    await db.refresh(r)
    await sched.reload(r.id)
    return _out(r, sched, user.username, maps=maps)


@router.post("/preview")
async def preview_routine(spec: RoutineSpec, request: Request, routine_id: uuid.UUID | None = None,
                          db: AsyncSession = Depends(get_db), user=Depends(get_current_user),
                          sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                          access: Access = Depends(get_access)):
    """Validates a draft (422 on errors, 403 for devices the user can't use) and returns upcoming
    fire times plus non-fatal warnings.
    `routine_id`: the routine being edited, so routine actions that would loop are caught."""
    bus = request.app.state.bus
    await _check_calls(db, spec, routine_id, access)
    warnings = _actions_in(spec, maps)
    await _check_refs(request, spec, access)
    if _called(spec.actions):
        off = {str(i): n for i, n in (await db.execute(select(Routine.id, Routine.name).where(Routine.enabled.is_(False)))).all()}
        for a in spec.actions:
            if isinstance(a, RoutineAction) and str(a.routine) in off:
                warnings.append(f"Action {a.id}: {off[str(a.routine)]} is turned off, so it won't run")
    raw_groups = await bus.redis.get("gateway:groups")
    group_ids = {g.get("id") for g in json.loads(raw_groups)} if raw_groups else set()
    twin = {k: json.loads(v) for k, v in (await bus.redis.hgetall("gateway:digital_twin")).items()}
    for a in spec.actions:
        device = getattr(a, "device", None) if isinstance(a, (DeviceAction, FadeAction)) else None
        group = getattr(a, "group", None) if isinstance(a, (GroupAction, FadeAction)) else None
        if device is not None and device not in twin:
            warnings.append(f"Action {a.id}: device {device} isn't on the network")
        if group is not None and group not in group_ids:
            warnings.append(f"Action {a.id}: group {group} doesn't exist")
        if isinstance(a, NotifyAction):
            warnings += [f"Action {a.id}: {w}" for w in templates.check_readings(f"{a.title or ''} {a.message}", twin)]
    speakers = {a.speaker for a in spec.actions if isinstance(a, (SpotifyPlayAction, SpotifyCtrlAction)) and a.speaker}
    if speakers:
        try:
            found = [d["name"].lower() for d in (await agent_client.call_tool(user.id, "spot_devices")).get("data", [])]
            for sp in sorted(speakers):
                if not any(sp.lower() in name for name in found):
                    warnings.append(f"Spotify speaker '{sp}' isn't available right now")
        except agent_client.AgentError as e:
            warnings.append(f"Couldn't check Spotify: {e}")
    watched = [(f"Trigger {t.id}", t) for t in spec.triggers if isinstance(t, DeviceTrigger)]
    watched += [(f"Condition {i}", c) for i, c in enumerate(leaf_conditions(spec.conditions), 1) if isinstance(c, DeviceCondition)]
    for label, item in watched:
        if item.device not in twin:
            warnings.append(f"{label}: device {item.device} isn't on the network")
        elif item.attribute not in twin[item.device]:
            name = twin[item.device].get("friendly_name", item.device)
            warnings.append(f"{label}: {name} hasn't reported '{item.attribute}' yet")
    room_refs = [(f"Trigger {t.id}", t.room) for t in spec.triggers if isinstance(t, RoomTrigger)]
    room_refs += [(f"Condition {i}", c.room) for i, c in enumerate(leaf_conditions(spec.conditions), 1) if isinstance(c, RoomCondition)]
    if room_refs:
        rooms = await all_rooms(bus.redis)
        for label, room_id in room_refs:
            room = rooms.get(str(room_id))
            if room is None:
                warnings.append(f"{label}: that room no longer exists")
            elif room.get("occupied") is None:
                warnings.append(f"{label}: {room['name']} has no presence or motion sensor (place one there in Rooms)")
    presence_refs = [(f"Trigger {t.id}", t.who) for t in spec.triggers if isinstance(t, PresenceTrigger)]
    presence_refs += [(f"Condition {i}", c.who) for i, c in enumerate(leaf_conditions(spec.conditions), 1) if isinstance(c, PresenceCondition)]
    if presence_refs:
        snap = await presence.snapshot(bus.redis)
        people = {p["user_id"]: p for p in snap["people"]}
        for label, who in presence_refs:
            if who in ("anyone", "everyone"):
                if not any(p["home"] is not None for p in people.values()):
                    warnings.append(f"{label}: nobody reports home/away yet (Settings → Presence)")
            elif str(who) not in people:
                warnings.append(f"{label}: that person no longer has an account")
            elif people[str(who)]["home"] is None:
                warnings.append(f"{label}: {people[str(who)]['username']} doesn't report home/away yet (Settings → Presence)")
    if spec.uses_sun() and sched.loc is None:
        warnings.append("Sunrise/sunset needs the home location (Settings → Home)")
    if not spec.triggers:
        warnings.append("No triggers: this routine only runs when you press Run now")
    if not sched.active:
        warnings.append("The scheduler isn't running on this gateway; see the gateway logs")
    if any(isinstance(a, NotifyAction) for a in spec.actions):
        if not push.public_key():
            warnings.append("Notifications aren't set up on the hub, so notify steps will fail")
        elif not await push.users_with_devices():
            warnings.append("No one has notifications turned on yet (Settings → Notifications on the phone)")
    fires = upcoming(spec.triggers, datetime.now(timezone.utc), sched.tz, sched.loc) if spec.enabled else []
    if spec.is_one_time() and spec.enabled and not fires:
        warnings.append("That time has already passed, so this won't run")
    return {"timezone": sched.tz.key, "next_fires": [_iso(t) for t in fires], "warnings": warnings}


@router.get("/attributes")
async def device_attributes(request: Request, access: Access = Depends(get_access)):
    """What each device reports, for the trigger/condition pickers: Z2M's exposes metadata where
    known (type, unit, allowed values), else guessed from the device's current reading."""
    bus = request.app.state.bus
    raw = await bus.redis.get("gateway:device_exposes")
    exposes = json.loads(raw) if raw else {}
    twin = access.filter_twin({k: json.loads(v) for k, v in (await bus.redis.hgetall("gateway:digital_twin")).items()})
    skip = {"ieee_address", "friendly_name", "linkquality", "last_seen", "update"}
    out = {}
    for ieee, state in twin.items():
        props = exposes.get(ieee)
        if props is None:
            props = []
            for k, v in state.items():
                if k in skip or isinstance(v, (dict, list)):
                    continue
                if isinstance(v, bool):
                    props.append({"property": k, "type": "binary", "value_on": True, "value_off": False})
                elif isinstance(v, (int, float)):
                    props.append({"property": k, "type": "numeric"})
                else:
                    props.append({"property": k, "type": "text"})
        out[ieee] = {"friendly_name": state.get("friendly_name", ieee), "properties": props,
                     "current": {p["property"]: state.get(p["property"]) for p in props}}
    return out


@router.get("/spotify/devices")
async def spotify_devices(user: User = Depends(get_current_user)):
    """Speakers on the current user's Spotify account (for the editor's speaker picker)."""
    try:
        return (await agent_client.call_tool(user.id, "spot_devices")).get("data", [])
    except agent_client.AgentError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/spotify/search")
async def spotify_search(q: str, user: User = Depends(get_current_user)):
    """Music picker: the user's own playlists first, then Spotify's catalogue."""
    q = q.strip()
    if len(q) < 2:
        return []
    mine, catalog = await asyncio.gather(
        agent_client.call_tool(user.id, "spot_search_playlist", query=q),
        agent_client.call_tool(user.id, "spot_search", q=q, types=["playlist", "album", "artist", "track"], limit=4),
        return_exceptions=True,
    )
    if isinstance(mine, Exception) and isinstance(catalog, Exception):
        raise HTTPException(status_code=502, detail=str(catalog))
    out, seen = [], set()

    def add(kind, name, subtitle, uri):
        if uri and name and uri not in seen:
            seen.add(uri)
            out.append({"kind": kind, "name": name, "subtitle": subtitle, "uri": uri})

    if not isinstance(mine, Exception):
        for p in mine.get("data") or []:
            add("playlist", p.get("name"), "Your playlist", p.get("uri"))
    if not isinstance(catalog, Exception):
        data = catalog.get("data") or {}
        for p in data.get("playlists", []):
            add("playlist", p.get("name"), f"Playlist · {p.get('owner')}", p.get("uri"))
        for a in data.get("albums", []):
            add("album", a.get("name"), f"Album · {', '.join(a.get('artists') or [])}", a.get("uri"))
        for a in data.get("artists", []):
            add("artist", a.get("name"), "Artist", a.get("uri"))
        for t in data.get("tracks", []):
            add("track", t.get("name"), f"Song · {', '.join(t.get('artists') or [])}", t.get("uri"))
    return out


@router.get("/alerts")
async def alerts(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
                 access: Access = Depends(get_access)):
    """Failed/partial/missed/interrupted runs since this user last opened the Routines tab."""
    prefs = await db.get(UserPreference, user.id)
    seen = (prefs.ui_settings or {}).get("routines_seen_at") if prefs else None
    since = datetime.fromisoformat(seen) if seen else datetime.now(timezone.utc) - timedelta(days=7)
    q = (select(func.count()).select_from(RoutineRun).join(Routine, Routine.id == RoutineRun.routine_id)
         .where(RoutineRun.status.in_(ALERT_STATUSES), RoutineRun.started_at > since, _visible_clause(access)))
    count = await db.scalar(q)
    return {"count": count or 0, "since": since.isoformat()}


@router.post("/alerts/seen")
async def alerts_seen(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    prefs = await db.get(UserPreference, user.id)
    if prefs is None:
        prefs = UserPreference(user_id=user.id, ui_settings={}, agent_settings={})
        db.add(prefs)
    prefs.ui_settings = {**(prefs.ui_settings or {}), "routines_seen_at": datetime.now(timezone.utc).isoformat()}
    await db.commit()
    return {"count": 0}


@router.get("/activity")
async def activity(before: datetime | None = None, limit: int = 50, problems: bool = False,
                   db: AsyncSession = Depends(get_db), user=Depends(get_current_user),
                   access: Access = Depends(get_access)):
    """Every routine's runs (a member: their own routines'), newest first, a page at a time: pass the last row's started_at as
    `before` for the next page. `problems` keeps only failed/partial/missed/interrupted."""
    q = (select(RoutineRun, Routine.name).join(Routine, Routine.id == RoutineRun.routine_id)
         .order_by(RoutineRun.started_at.desc()).limit(max(1, min(limit, 100))))
    if before:
        q = q.where(RoutineRun.started_at < before)
    if problems:
        q = q.where(RoutineRun.status.in_(ALERT_STATUSES))
    q = q.where(_visible_clause(access))
    rows = (await db.execute(q)).all()
    return [{**_run_out(run), "routine_id": str(run.routine_id), "routine_name": name} for run, name in rows]


@router.get("/upcoming")
async def upcoming_runs(days: int = 7, user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler),
                        access: Access = Depends(get_access), db: AsyncSession = Depends(get_db)):
    """Scheduled (time/sun) fires of enabled routines over the next `days` days, soonest first."""
    until = datetime.now(timezone.utc) + timedelta(days=max(1, min(days, 14)))
    fires = sched.upcoming_all(until)
    seen = {str(i) for i in (await db.scalars(select(Routine.id).where(_visible_clause(access)))).all()}
    fires = [f for f in fires if f["routine_id"] in seen]
    return {"timezone": sched.tz.key, "scheduler_active": sched.active,
            "fires": [{**f, "at": _iso(f["at"])} for f in fires]}


@router.get("/{routine_id}")
async def get_routine(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                      user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                      access: Access = Depends(get_access)):
    return _out(await _get_or_404(db, routine_id, access), sched, maps=maps)


@router.put("/{routine_id}")
async def update_routine(routine_id: uuid.UUID, spec: RoutineSpec, request: Request, db: AsyncSession = Depends(get_db),
                         user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                         access: Access = Depends(require_perm("routines"))):
    r = await _get_or_404(db, routine_id, access)
    _check_health_owner(r, spec, access)
    await _require_calendar(db, r.owner_user_id, spec, r)
    _require_location_for_sun(spec, sched)
    await _check_calls(db, spec, routine_id, access)
    _actions_in(spec, maps)
    await _check_refs(request, spec, access)
    _apply(r, spec)
    await db.commit()
    await db.refresh(r)
    await sched.reload(r.id)
    return _out(r, sched, maps=maps)


@router.delete("/{routine_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_routine(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                         user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler),
                         access: Access = Depends(require_perm("routines"))):
    r = await _get_or_404(db, routine_id, access)
    await db.delete(r)
    await db.commit()
    await sched.reload(routine_id)
    return None


@router.post("/{routine_id}/enabled")
async def set_enabled(routine_id: uuid.UUID, body: EnabledRequest, db: AsyncSession = Depends(get_db),
                      user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                      access: Access = Depends(require_perm("routines"))):
    r = await _get_or_404(db, routine_id, access)
    r.enabled = body.enabled
    await db.commit()
    await db.refresh(r)
    await sched.reload(r.id)
    return _out(r, sched, maps=maps)


async def _set_reviewed(db: AsyncSession, user: User, routine_id: str, value: str | None):
    prefs = await db.get(UserPreference, user.id)
    if prefs is None:
        prefs = UserPreference(user_id=user.id, ui_settings={}, agent_settings={})
        db.add(prefs)
    ui = dict(prefs.ui_settings or {})
    marks = dict(ui.get("routines_reviewed") or {})
    # Drop marks for routines that no longer exist.
    live = {str(i) for i in (await db.scalars(select(Routine.id))).all()}
    marks = {k: v for k, v in marks.items() if k in live}
    if value:
        marks[routine_id] = value
    else:
        marks.pop(routine_id, None)
    ui["routines_reviewed"] = marks
    prefs.ui_settings = ui
    await db.commit()


@router.post("/{routine_id}/reviewed")
async def mark_reviewed(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                        access: Access = Depends(get_access)):
    """Take a routine out of this user's "Needs attention" until its next run."""
    r = await _get_or_404(db, routine_id, access)
    if r.last_run_at is None:
        raise HTTPException(status_code=409, detail="This routine hasn't run yet")
    await _set_reviewed(db, user, str(r.id), _iso(r.last_run_at))
    return _out(r, sched, reviewed={str(r.id): _iso(r.last_run_at)}, maps=maps)


@router.delete("/{routine_id}/reviewed")
async def unmark_reviewed(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                          access: Access = Depends(get_access)):
    r = await _get_or_404(db, routine_id, access)
    await _set_reviewed(db, user, str(r.id), None)
    return _out(r, sched, maps=maps)


@router.post("/{routine_id}/duplicate", status_code=status.HTTP_201_CREATED)
async def duplicate_routine(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                            user: User = Depends(get_current_user), sched: Scheduler = Depends(get_scheduler), maps: tuple = Depends(get_name_maps),
                            access: Access = Depends(require_perm("routines"))):
    """Copy a routine: disabled (so it can't double-fire next to the original), no run history,
    run-as the person copying it."""
    src = await _get_or_404(db, routine_id, access)
    name = f"{src.name} (copy)"
    copy = Routine(
        owner_user_id=user.id, name=name[:100], description=src.description, enabled=False, mode=src.mode,
        grace_minutes=src.grace_minutes, delete_when_done=src.delete_when_done, triggers=src.triggers, conditions=src.conditions, actions=src.actions,
        schema_version=src.schema_version,
    )
    db.add(copy)
    await db.commit()
    await db.refresh(copy)
    await sched.reload(copy.id)
    return _out(copy, sched, user.username, maps=maps)


@router.post("/{routine_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run_now(routine_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                  user=Depends(get_current_user), sched: Scheduler = Depends(get_scheduler),
                  access: Access = Depends(get_access)):
    await _get_or_404(db, routine_id, access)
    try:
        run_id = await sched.run_now(routine_id)
    except LookupError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    if run_id is None:
        raise HTTPException(status_code=409, detail="This routine is already running (mode: single)")
    return {"run_id": str(run_id)}


@router.get("/{routine_id}/runs")
async def list_runs(routine_id: uuid.UUID, limit: int = 20, db: AsyncSession = Depends(get_db),
                    user=Depends(get_current_user), access: Access = Depends(get_access)):
    await _get_or_404(db, routine_id, access)
    runs = (await db.scalars(
        select(RoutineRun).where(RoutineRun.routine_id == routine_id)
        .order_by(RoutineRun.started_at.desc()).limit(max(1, min(limit, 100)))
    )).all()
    return [_run_out(run) for run in runs]
