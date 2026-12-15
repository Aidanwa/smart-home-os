"""Health API (/api/health): each person's own data only.

Privacy rules (CLAUDE.md, Health):
- Every query is for the logged-in person. No route takes a user id, and admins get nothing extra.
- Reading needs the browser session, or the assistant when that person turned on
  agent_settings.health_access (Settings → Agent). The assistant gets numbers only: never the
  journal (not even which days have one), photos, or workout notes. API tokens can't read anything here.
- Health is off for everyone until they turn it on (Settings → Account, PUT /enabled, browser only).
  While it's off, everything here is refused except /enabled and deleting everything.
- Adding readings (POST /samples) also accepts an API token, which can't read anything back.
- Photos, the profile, scale claims, the export and deleting everything are browser-only.
- Never log values.
"""
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_current_user, get_session_user
from core.security import token_source
from connector.core import area_granted
from health import (cardio, drinks as drink_list, export, lifts, outside, photos, reminders, rest_timer, scale,
                    tasks as daily_tasks, templates as workout_templates)
from health.crypto import decrypt_text, encrypt_text
from health import muscles
from health.exercises import BY_KEY as DEFAULTS_BY_KEY, CATEGORIES, DEFAULTS, EQUIPMENT, KINDS
from health.exercises_legacy import OLD_MUSCLES, REVISED_MUSCLES
from health.metrics import GOALS, METRICS
from health.store import (MEASURES, NewSample, add_samples, daily, day_bounds, get_profile, goals_of, local_day, measure,
                          utcnow, validate, week_start, zone)
from shared.database.core import get_db
from shared.database.models import (HealthExercise, HealthJournal, HealthPhoto, HealthProfile, HealthSample,
                                    HealthScaleReading, HealthSet, HealthWorkout, HealthWorkoutEntry, User,
                                    UserPreference)

router = APIRouter(prefix="/api/health", tags=["Health"])

MAX_DAYS = 400


# ---------------------------------------------------------------- who is asking

@dataclass
class Caller:
    user: User
    via: str  # app | assistant | shortcut

    @property
    def id(self) -> uuid.UUID:
        return self.user.id


async def _agent_settings(db: AsyncSession, user_id: uuid.UUID) -> dict:
    return (await db.scalar(select(UserPreference.agent_settings).where(UserPreference.user_id == user_id))) or {}


HEALTH_OFF = "Health is turned off for this account (Settings → Account)."


async def health_on(db: AsyncSession, user_id: uuid.UUID) -> bool:
    return bool(await db.scalar(select(HealthProfile.enabled).where(HealthProfile.user_id == user_id)))


async def _require_on(db: AsyncSession, user: User) -> None:
    if not await health_on(db, user.id):
        raise HTTPException(403, HEALTH_OFF)


async def _from_cookie(request: Request, db: AsyncSession, user: User) -> Caller:
    await _require_on(db, user)
    src = token_source(request.cookies.get("access_token", ""))
    if src is None:
        return Caller(user, "app")
    if src != "agent":
        raise HTTPException(403, "Only you can do this, in the app.")
    granted = await area_granted(db, request, user.id, "health")  # a Claude connection: its own grant
    if granted is False:
        raise HTTPException(403, "This Claude connection wasn't given your health data (reconnect to change that).")
    if granted is None and (await _agent_settings(db, user.id)).get("health_access") is not True:
        raise HTTPException(403, "This person hasn't let the assistant use their health data (Settings → Agent).")
    return Caller(user, "assistant")


async def reader(request: Request, db: AsyncSession = Depends(get_db)) -> Caller:
    """The browser session, or the assistant if allowed. Never an API token."""
    return await _from_cookie(request, db, await get_session_user(request, db))


async def browser(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """The browser session only (not the assistant), whether or not health is on."""
    user = await get_session_user(request, db)
    if token_source(request.cookies.get("access_token", "")) is not None:
        raise HTTPException(403, "Only you can do this, in the app.")
    return user


async def app_only(caller: Caller = Depends(reader)) -> Caller:
    if caller.via != "app":
        raise HTTPException(403, "Only you can do this, in the app.")
    return caller


async def logger_(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Caller:
    """For adding readings: also an API token (a Shortcut)."""
    if request.cookies.get("access_token"):
        return await _from_cookie(request, db, user)
    await _require_on(db, user)
    return Caller(user, "shortcut")


def _tz(request: Request):
    return request.app.state.scheduler.tz


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _aware(dt: datetime | None, what: str) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        raise HTTPException(422, f"{what} needs a time zone offset (e.g. 2026-12-02T07:42:00-05:00)")
    return dt


def _range(days: int, request: Request, end: date | None = None) -> tuple[date, date]:
    last = end or local_day(utcnow(), _tz(request))
    return last - timedelta(days=days - 1), last


# ---------------------------------------------------------------- on/off

class EnabledIn(BaseModel):
    enabled: bool


@router.get("/enabled")
async def read_enabled(user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    return {"enabled": await health_on(db, user.id)}


@router.put("/enabled")
async def write_enabled(body: EnabledIn, request: Request, user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    """Turn health on or off for yourself. Turning it off keeps your data; nothing reads, adds to or
    matches weigh-ins to it until it's back on."""
    p = await get_profile(db, user.id)
    if p is None:
        p = HealthProfile(user_id=user.id)
        db.add(p)
    changed = p.enabled is not body.enabled
    p.enabled = body.enabled
    if body.enabled and p.tasks_from is None:
        p.tasks_from = local_day(utcnow(), _tz(request))  # earlier days don't count as missed
    await db.commit()
    if changed:
        await reminders.pause(db, request.app.state.scheduler, user.id, body.enabled)
    return {"enabled": body.enabled}


# ---------------------------------------------------------------- catalog

@router.get("/metrics")
async def list_metrics(caller: Caller = Depends(app_only)):
    """What can be recorded, in which unit, and what routine conditions and goals can use."""
    return {
        "metrics": [{"key": m.key, "unit": m.unit, "agg": m.agg, "min": m.lo, "max": m.hi, "manual": m.manual,
                     "integer": m.integer, "needs_end": m.has_end} for m in METRICS.values()],
        "goals": {k: {"min": lo, "max": hi} for k, (lo, hi) in GOALS.items()},
        "measures": {k: {"goal": g} for k, g in MEASURES.items()},
        "exercise_options": {"kinds": KINDS, "categories": CATEGORIES, "equipment": EQUIPMENT, "muscles": muscles.tree()},
    }


# ---------------------------------------------------------------- profile

class ProfileIn(BaseModel):
    height_cm: float | None = Field(None, ge=50, le=250)
    birth_date: date | None = None
    sex: Literal["male", "female"] | None = None
    uses_scale: bool = False
    scale_margin_kg: float = Field(3.0, ge=0.5, le=15)
    start_weight_kg: float | None = Field(None, ge=10, le=400)
    goals: dict[str, float | None] = Field(default_factory=dict)
    daily_tasks: list[str] | None = Field(None, max_length=10)  # None: leave as is

    @field_validator("goals")
    @classmethod
    def _goals(cls, v):
        out = {}
        for k, val in v.items():
            if k not in GOALS:
                raise ValueError(f"unknown goal {k!r}")
            if val is None:
                continue
            lo, hi = GOALS[k]
            if not lo <= val <= hi:
                raise ValueError(f"{k} must be between {lo} and {hi}")
            out[k] = val
        return out

    @field_validator("birth_date")
    @classmethod
    def _birth(cls, v):
        if v and not date(1900, 1, 1) <= v <= date.today():
            raise ValueError("that birth date isn't possible")
        return v


def _profile_out(p: HealthProfile | None) -> dict:
    options = [{"key": k, "label": label, "goal": goal} for k, (label, goal) in daily_tasks.TASKS.items()]
    if p is None:
        return {"exists": False, "height_cm": None, "birth_date": None, "sex": None, "uses_scale": False,
                "scale_margin_kg": 3.0, "start_weight_kg": None, "goals": goals_of(None),
                "daily_tasks": daily_tasks.of(None), "task_options": options}
    return {"exists": True, "height_cm": p.height_cm, "birth_date": p.birth_date.isoformat() if p.birth_date else None,
            "sex": p.sex, "uses_scale": p.uses_scale, "scale_margin_kg": p.scale_margin_kg,
            "start_weight_kg": p.start_weight_kg, "goals": goals_of(p),
            "daily_tasks": daily_tasks.of(p), "task_options": options}


@router.get("/profile")
async def read_profile(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    return _profile_out(await get_profile(db, caller.id))


@router.put("/profile")
async def write_profile(body: ProfileIn, request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Replaces the profile. Changing height, birth date or sex recalculates body composition."""
    p = await get_profile(db, caller.id)
    before = (p.height_cm, p.birth_date, p.sex) if p else (None, None, None)
    if p is None:
        p = HealthProfile(user_id=caller.id)
        db.add(p)
    p.height_cm, p.birth_date, p.sex = body.height_cm, body.birth_date, body.sex
    p.uses_scale, p.scale_margin_kg, p.start_weight_kg = body.uses_scale, body.scale_margin_kg, body.start_weight_kg
    p.goals = body.goals
    if body.daily_tasks is not None:
        try:
            p.daily_tasks = daily_tasks.check(body.daily_tasks, goals_of(p))
        except ValueError as e:
            raise HTTPException(422, str(e))
    else:  # a goal that was removed takes its task with it
        p.daily_tasks = [k for k in daily_tasks.of(p) if not (daily_tasks.TASKS[k][1] and not goals_of(p).get(daily_tasks.TASKS[k][1]))]
    if p.tasks_from is None:
        p.tasks_from = local_day(utcnow(), _tz(request))
    await db.flush()
    redone = 0
    if (p.height_cm, p.birth_date, p.sex) != before:
        redone = await scale.recalculate(db, caller.id, _tz(request))
    await db.commit()
    return {**_profile_out(p), "weighins_recalculated": redone}


# ---------------------------------------------------------------- drinks and daily tasks

class DrinkIn(BaseModel):
    id: str | None = Field(None, max_length=40)
    kind: Literal["caffeine", "alcohol", "water", "creatine", "protein_intake"]
    name: str = Field(min_length=1, max_length=40)
    amount: float
    serving: str | None = Field(None, max_length=20)
    default: bool = False


class DrinksIn(BaseModel):
    drinks: list[DrinkIn] = Field(max_length=drink_list.MAX_DRINKS)


@router.get("/drinks")
async def read_drinks(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Your quick-log drinks: caffeine in mg, alcohol in standard drinks, water in glasses, creatine and protein in grams, per serving."""
    return {"drinks": drink_list.of(await get_profile(db, caller.id))}


@router.put("/drinks")
async def write_drinks(body: DrinksIn, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Replace the list. Each kind keeps exactly one default (the one-tap drink)."""
    try:
        cleaned = drink_list.check([d.model_dump() for d in body.drinks])
    except ValueError as e:
        raise HTTPException(422, str(e))
    p = await get_profile(db, caller.id)
    if p is None:
        p = HealthProfile(user_id=caller.id, enabled=True)
        db.add(p)
    p.drinks = cleaned
    await db.commit()
    return {"drinks": cleaned}


class TemplateExerciseIn(BaseModel):
    exercise_id: uuid.UUID
    sets: int | None = Field(None, ge=0, le=20)
    superset_next: bool = False


class TemplateIn(BaseModel):
    id: str | None = Field(None, max_length=40)
    name: str = Field(min_length=1, max_length=40)
    exercises: list[TemplateExerciseIn] = Field(max_length=workout_templates.MAX_EXERCISES)


class TemplatesIn(BaseModel):
    templates: list[TemplateIn] = Field(max_length=workout_templates.MAX_TEMPLATES)


async def _templates_out(db: AsyncSession, caller: Caller, p: HealthProfile | None) -> dict:
    known = {str(e.id) for e in await _exercises(db, caller.id)}
    return {"templates": workout_templates.of(p, known)}


@router.get("/templates")
async def read_templates(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Your saved workouts: a name and exercises (with how many sets to start with). None built in."""
    return await _templates_out(db, caller, await get_profile(db, caller.id))


@router.put("/templates")
async def write_templates(body: TemplatesIn, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Replace the list."""
    known = {str(e.id) for e in await _exercises(db, caller.id)}
    try:
        cleaned = workout_templates.check([t.model_dump(mode="json") for t in body.templates], known)
    except ValueError as e:
        raise HTTPException(422, str(e))
    p = await get_profile(db, caller.id)
    if p is None:
        p = HealthProfile(user_id=caller.id, enabled=True)
        db.add(p)
    p.workout_templates = cleaned
    await db.commit()
    return await _templates_out(db, caller, p)


@router.get("/today")
async def today_status(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                       days: int = Query(7, ge=1, le=60)):
    """Today's daily tasks, the last few days (done / partial / missed), the streak and this week's
    workouts against the goal."""
    return await daily_tasks.status(db, caller.id, await get_profile(db, caller.id), _tz(request), utcnow(), days)


@router.put("/rest-day")
async def mark_rest_day(request: Request, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    """Mark today a rest day: the workout task counts as done. Only today: a day that ended with
    neither a workout nor a rest day was skipped. The assistant may too (health_log)."""
    tz, now = _tz(request), utcnow()
    today = local_day(now, tz)
    await _clear_rest_day(db, caller.id, today)
    db.add(HealthSample(user_id=caller.id, metric="rest_day", start_at=now, value=1.0, label="Rest day",
                        source=caller.via, tz=tz.key, local_date=today))
    await db.commit()
    return {"date": today.isoformat(), "rest_day": True}


@router.delete("/rest-day")
async def unmark_rest_day(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    today = local_day(utcnow(), _tz(request))
    await _clear_rest_day(db, caller.id, today)
    await db.commit()
    return {"date": today.isoformat(), "rest_day": False}


async def _clear_rest_day(db: AsyncSession, user_id: uuid.UUID, day: date) -> None:
    await db.execute(delete(HealthSample).where(HealthSample.user_id == user_id, HealthSample.metric == "rest_day",
                                                HealthSample.local_date == day))


# ---------------------------------------------------------------- samples

class SampleIn(BaseModel):
    metric: str = Field(min_length=1, max_length=32)
    value: float
    start: datetime | None = None  # default: now
    end: datetime | None = None
    label: str | None = Field(None, max_length=50)
    # Resending the same key replaces the earlier value (e.g. "steps:2026-12-02").
    key: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:\-]+$")
    tz: str | None = Field(None, max_length=50)  # IANA name; default: the home's


class SamplesIn(BaseModel):
    samples: list[SampleIn] = Field(min_length=1, max_length=500)


def _sample_out(s: HealthSample) -> dict:
    return {"id": s.id, "metric": s.metric, "value": s.value, "unit": METRICS[s.metric].unit if s.metric in METRICS else None,
            "start": _iso(s.start_at), "end": _iso(s.end_at), "label": s.label, "source": s.source,
            "date": s.local_date.isoformat(), "key": s.dedupe_key, "weighin_id": str(s.weighin_id) if s.weighin_id else None,
            "deleted": s.deleted_at is not None}


@router.post("/samples")
async def post_samples(body: SamplesIn, request: Request, caller: Caller = Depends(logger_), db: AsyncSession = Depends(get_db)):
    """Add readings. The whole batch is refused if any one is invalid (nothing is saved)."""
    now = utcnow()
    items, problems = [], []
    for i, s in enumerate(body.samples, 1):
        item = NewSample(s.metric, s.value, _aware(s.start, "start") or now, _aware(s.end, "end"),
                         s.label.strip() if s.label else None, s.key, s.tz)
        reason = validate(item, caller.via)
        if reason is None:
            try:
                zone(s.tz, _tz(request))
            except ValueError as e:
                reason = str(e)
        if reason:
            problems.append(f"#{i}: {reason}")
        items.append(item)
    if problems:
        raise HTTPException(422, "; ".join(problems[:10]))
    result = await add_samples(db, caller.id, items, caller.via, _tz(request))
    await db.commit()
    return result


# One day's activity totals from the iPhone Health app, flat so a Shortcut can send it as one
# dictionary in whatever units the phone uses (docs/iphone-shortcuts.md, "Health data").
_UNITS = {
    "walking_distance": {"m": 1, "km": 1000, "mi": 1609.344, "ft": 0.3048, "yd": 0.9144},
    "walking_speed": {"m/s": 1, "mph": 0.44704, "mi/hr": 0.44704, "mi/h": 0.44704,
                      "km/h": 1 / 3.6, "km/hr": 1 / 3.6, "kph": 1 / 3.6},
    "step_length": {"m": 1, "cm": 0.01, "in": 0.0254, "ft": 0.3048},
}
_DAY_METRICS = ("steps", "walking_distance", "flights", "walking_speed", "step_length")


class DayIn(BaseModel):
    day: date | None = None  # default: today, at home
    steps: float | None = None
    walking_distance: float | None = None
    distance_unit: str = "m"
    flights: float | None = None
    walking_speed: float | None = None
    speed_unit: str = "m/s"
    step_length: float | None = None
    length_unit: str = "m"
    # Last night, from the Health app's Sleep data: when it started and ended (ISO 8601 with an
    # offset). Saved as time in bed for the day it ends.
    sleep_start: datetime | None = None
    sleep_end: datetime | None = None

    @field_validator("sleep_start", "sleep_end", mode="before")
    @classmethod
    def _blank_time(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("steps", "walking_distance", "flights", "walking_speed", "step_length", mode="before")
    @classmethod
    def _blank(cls, v):
        # Shortcuts sends "" when the Health app had nothing; a number may arrive as text with commas.
        if isinstance(v, str):
            v = v.replace(",", "").strip()
            return v or None
        return v


@router.post("/day")
async def post_day(body: DayIn, request: Request, caller: Caller = Depends(logger_), db: AsyncSession = Depends(get_db)):
    """Set one day's totals (steps, walking distance, flights, average walking speed and step length)
    and the night that ended that day (sleep_start/sleep_end). Sending the same day again replaces
    them. Missing or blank values are left alone."""
    tz = _tz(request)
    day = body.day or local_day(utcnow(), tz)
    if not (local_day(utcnow(), tz) - timedelta(days=30) <= day <= local_day(utcnow(), tz)):
        raise HTTPException(422, "day must be within the last 30 days")
    start, end = day_bounds(day, tz)
    unit_of = {"walking_distance": body.distance_unit, "walking_speed": body.speed_unit, "step_length": body.length_unit}
    items, problems = [], []
    for metric in _DAY_METRICS:
        value = getattr(body, metric)
        if value is None:
            continue
        if metric in _UNITS:
            unit = unit_of[metric].strip().lower().replace(" ", "")
            factor = _UNITS[metric].get(unit)
            if factor is None:
                problems.append(f"{metric}: unknown unit {unit_of[metric]!r} (use one of {', '.join(_UNITS[metric])})")
                continue
            value = value * factor
        if METRICS[metric].integer:
            value = round(value)
        item = NewSample(metric, value, start, end, None, f"{metric}:{day.isoformat()}", tz.key)
        reason = validate(item, caller.via)
        if reason:
            problems.append(f"{metric}: {reason}")
        items.append(item)
    if (body.sleep_start is None) != (body.sleep_end is None):
        problems.append("sleep: send both sleep_start and sleep_end")
    elif body.sleep_start is not None:
        s_start, s_end = _aware(body.sleep_start, "sleep_start"), _aware(body.sleep_end, "sleep_end")
        minutes = round((s_end - s_start).total_seconds() / 60)
        if not 0 < minutes <= 20 * 60:
            problems.append("sleep: the end must be after the start, and at most 20 hours later")
        elif local_day(s_end, tz) != day:
            problems.append(f"sleep: it ends on {local_day(s_end, tz).isoformat()}, not {day.isoformat()}")
        else:
            item = NewSample("sleep", minutes, s_start, s_end, None, f"sleep:{day.isoformat()}", tz.key)
            reason = validate(item, caller.via)
            if reason:
                problems.append(f"sleep: {reason}")
            items.append(item)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    if not items:
        return {"day": day.isoformat(), "saved": 0}
    result = await add_samples(db, caller.id, items, caller.via, tz)
    await db.commit()
    return {"day": day.isoformat(), **result}


@router.get("/samples")
async def get_samples(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                      metric: str | None = None, start: datetime | None = None, end: datetime | None = None,
                      limit: int = Query(200, ge=1, le=2000), include_deleted: bool = False):
    q = select(HealthSample).where(HealthSample.user_id == caller.id)
    if metric:
        q = q.where(HealthSample.metric.in_(metric.split(",")))
    if start:
        q = q.where(HealthSample.start_at >= _aware(start, "start"))
    if end:
        q = q.where(HealthSample.start_at < _aware(end, "end"))
    if not include_deleted:
        q = q.where(HealthSample.deleted_at.is_(None))
    rows = (await db.scalars(q.order_by(HealthSample.start_at.desc()).limit(limit))).all()
    return [_sample_out(s) for s in rows]


async def _own_sample(db: AsyncSession, caller: Caller, sample_id: int) -> HealthSample:
    s = await db.get(HealthSample, sample_id)
    if s is None or s.user_id != caller.id:
        raise HTTPException(404, "Reading not found.")
    return s


@router.delete("/samples/{sample_id}")
async def delete_sample(sample_id: int, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Soft delete: it can be restored for 30 days. Readings from a weigh-in go with "Not me"."""
    s = await _own_sample(db, caller, sample_id)
    s.deleted_at = s.deleted_at or utcnow()
    await db.commit()
    return _sample_out(s)


@router.post("/samples/{sample_id}/restore")
async def restore_sample(sample_id: int, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    s = await _own_sample(db, caller, sample_id)
    s.deleted_at = None
    await db.commit()
    return _sample_out(s)


@router.get("/daily")
async def get_daily(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                    metrics: str = Query(..., description="comma-separated metric keys"),
                    days: int = Query(30, ge=1, le=MAX_DAYS), end: date | None = None):
    keys = [m for m in metrics.split(",") if m]
    unknown = [m for m in keys if m not in METRICS]
    if unknown:
        raise HTTPException(422, f"Unknown metric(s): {', '.join(unknown)}")
    first, last = _range(days, request, end)
    data = await daily(db, caller.id, keys, first, last)
    return {"from": first.isoformat(), "to": last.isoformat(),
            "days": {d.isoformat(): v for d, v in sorted(data.items())}}


# ---------------------------------------------------------------- scale

@router.get("/scale/unclaimed")
async def unclaimed(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Unclaimed weigh-ins: times only, never weights (it could be someone else's)."""
    p = await get_profile(db, caller.id)
    if not p or not p.uses_scale:
        return []
    rows = (await db.scalars(select(HealthScaleReading).where(
        HealthScaleReading.user_id.is_(None),
        HealthScaleReading.received_at >= utcnow() - timedelta(days=scale.UNCLAIMED_DAYS))
        .order_by(HealthScaleReading.measured_at.desc()))).all()
    me = str(caller.id)
    return [{"id": str(r.id), "measured_at": _iso(r.measured_at)} for r in rows if me not in (r.declined_by or [])]


@router.get("/scale/weighins")
async def my_weighins(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                      days: int = Query(90, ge=1, le=MAX_DAYS)):
    rows = (await db.scalars(select(HealthScaleReading).where(
        HealthScaleReading.user_id == caller.id,
        HealthScaleReading.measured_at >= utcnow() - timedelta(days=days))
        .order_by(HealthScaleReading.measured_at.desc()))).all()
    return [{"id": str(r.id), "measured_at": _iso(r.measured_at), "weight_kg": r.weight_kg,
             "has_impedance": r.impedance is not None, "assigned_by": r.assigned_by} for r in rows]


@router.post("/scale/{reading_id}/claim")
async def claim(reading_id: uuid.UUID, request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    p = await get_profile(db, caller.id)
    if not p or not p.uses_scale:
        raise HTTPException(400, "Turn on \"I use the scale\" in your health profile first.")
    # Only an unclaimed one, claimed in one statement so two people can't both get it.
    res = await db.execute(update(HealthScaleReading).where(
        HealthScaleReading.id == reading_id, HealthScaleReading.user_id.is_(None))
        .values(user_id=caller.id, assigned_by="claim", assigned_at=utcnow()))
    if res.rowcount == 0:
        await db.rollback()
        raise HTTPException(409, "That weigh-in isn't unclaimed any more.")
    reading = await db.get(HealthScaleReading, reading_id)
    await db.refresh(reading)
    await scale.write_samples(db, reading, _tz(request))
    await db.commit()
    return {"id": str(reading.id), "measured_at": _iso(reading.measured_at), "weight_kg": reading.weight_kg}


@router.post("/scale/{reading_id}/not-me")
async def not_me(reading_id: uuid.UUID, request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Give a weigh-in back: it becomes unclaimed (and isn't offered to you again), and the readings
    worked out from it are deleted. On an unclaimed one, it just stops being offered to you."""
    reading = await db.get(HealthScaleReading, reading_id)
    if reading is None or reading.user_id not in (caller.id, None):
        raise HTTPException(404, "Weigh-in not found.")
    reading.declined_by = list({*(reading.declined_by or []), str(caller.id)})
    if reading.user_id is None:
        await db.commit()
        return {"status": "hidden"}
    await scale.assign(db, reading, None, None, _tz(request))
    await db.commit()
    return {"status": "unclaimed"}


# ---------------------------------------------------------------- exercises

class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["strength", "cardio", "sport"] = "strength"
    category: Literal["push", "pull", "legs", "core", "full_body", "cardio", "sport"] | None = None
    equipment: Literal["barbell", "dumbbell", "machine", "cable", "bodyweight", "kettlebell", "band", "other"] | None = None
    primary_muscles: list[str] = Field(default_factory=list, max_length=10)
    secondary_muscles: list[str] = Field(default_factory=list, max_length=10)
    hidden: bool = False

    @field_validator("primary_muscles", "secondary_muscles")
    @classmethod
    def _muscles(cls, v):
        return muscles.check(v)  # health/muscles.py keys; old names are converted


def _exercise_out(e: HealthExercise) -> dict:
    return {"id": str(e.id), "name": e.name, "kind": e.kind, "category": e.category, "equipment": e.equipment,
            "primary_muscles": e.primary_muscles, "secondary_muscles": e.secondary_muscles, "hidden": e.hidden,
            "builtin": e.builtin_key is not None, "builtin_key": e.builtin_key}


def _upgrade_muscles(e: HealthExercise):
    """A built-in still holding an old default (before the muscle catalogue, health/muscles.py, or a
    default revised since) gets the current one; anything else with old names has them converted."""
    pm, sm = list(e.primary_muscles or []), list(e.secondary_muscles or [])
    old = OLD_MUSCLES.get(e.builtin_key), REVISED_MUSCLES.get(e.builtin_key)
    if e.builtin_key in DEFAULTS_BY_KEY and any(o and (pm, sm) == tuple(map(list, o)) for o in old):
        _, _, _, _, _, new_pm, new_sm = DEFAULTS_BY_KEY[e.builtin_key]
        e.primary_muscles, e.secondary_muscles = list(new_pm), [m for m in new_sm if m not in new_pm]
    elif muscles.is_legacy(pm) or muscles.is_legacy(sm):
        e.primary_muscles = muscles.from_legacy(pm)
        e.secondary_muscles = [m for m in muscles.from_legacy(sm) if m not in e.primary_muscles]


async def _exercises(db: AsyncSession, user_id: uuid.UUID) -> list[HealthExercise]:
    """This person's list, with any defaults they don't have yet copied in (all of them the first
    time; built-ins added later, like the sports, on their next visit). A built-in they renamed is
    matched by its key; one whose name they already use for their own exercise is skipped."""
    rows = list((await db.scalars(select(HealthExercise).where(HealthExercise.user_id == user_id))).all())
    for e in rows:
        _upgrade_muscles(e)
    keys = {e.builtin_key for e in rows if e.builtin_key}
    names = {e.name.lower() for e in rows}
    new = [HealthExercise(user_id=user_id, builtin_key=k, name=n, kind=kind, category=cat, equipment=eq,
                          primary_muscles=pm, secondary_muscles=sm)
           for k, n, kind, cat, eq, pm, sm in DEFAULTS if k not in keys and n.lower() not in names]
    if new:
        db.add_all(new)
        await db.flush()  # the caller commits
    return rows + new


@router.get("/exercises")
async def list_exercises(caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db), include_hidden: bool = False):
    rows = await _exercises(db, caller.id)
    await db.commit()
    return [_exercise_out(e) for e in sorted(rows, key=lambda e: (e.kind, e.category or "", e.name.lower()))
            if include_hidden or not e.hidden]


async def _name_free(db: AsyncSession, user_id: uuid.UUID, name: str, skip: uuid.UUID | None = None):
    q = select(HealthExercise.id).where(HealthExercise.user_id == user_id, func.lower(HealthExercise.name) == name.lower())
    found = await db.scalar(q)
    if found and found != skip:
        raise HTTPException(409, f"You already have an exercise called {name!r}.")


@router.post("/exercises", status_code=201)
async def add_exercise(body: ExerciseIn, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    """Also the assistant (health_exercise_save), which can't add a hidden one."""
    await _exercises(db, caller.id)
    name = body.name.strip()
    await _name_free(db, caller.id, name)
    e = HealthExercise(user_id=caller.id, **{**body.model_dump(), "name": name,
                                             **({"hidden": False} if caller.via == "assistant" else {})})
    db.add(e)
    await db.commit()
    return _exercise_out(e)


async def _own_exercise(db: AsyncSession, caller: Caller, exercise_id: uuid.UUID) -> HealthExercise:
    e = await db.get(HealthExercise, exercise_id)
    if e is None or e.user_id != caller.id:
        raise HTTPException(404, "Exercise not found.")
    return e


@router.put("/exercises/{exercise_id}")
async def edit_exercise(exercise_id: uuid.UUID, body: ExerciseIn, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    """Also the assistant (health_exercise_save), which can't hide or unhide one."""
    e = await _own_exercise(db, caller, exercise_id)
    name = body.name.strip()
    await _name_free(db, caller.id, name, skip=e.id)
    for k, v in {**body.model_dump(), "name": name, **({"hidden": e.hidden} if caller.via == "assistant" else {})}.items():
        setattr(e, k, v)
    await db.commit()
    return _exercise_out(e)


@router.get("/exercises/{exercise_id}/history")
async def exercise_history(exercise_id: uuid.UUID, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db),
                           limit: int = Query(5, ge=1, le=50)):
    """Your latest sessions of this exercise, newest first (for "same as last time")."""
    e = await _own_exercise(db, caller, exercise_id)
    sessions = (await lifts.history(db, caller.id, [e.id], None, limit)).get(e.id, [])
    return [{**h, "stats": lifts.stats(e.kind, h["sets"], h["distance_m"], h["duration_s"])} for h in sessions]


@router.delete("/exercises/{exercise_id}", status_code=204)
async def delete_exercise(exercise_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    e = await _own_exercise(db, caller, exercise_id)
    if e.builtin_key:  # deleting would copy it in again next time (_exercises): hide it instead
        e.hidden = True
        await db.commit()
        return
    used = await db.scalar(select(func.count()).select_from(HealthWorkoutEntry).where(HealthWorkoutEntry.exercise_id == e.id))
    if used:
        raise HTTPException(409, "That exercise is in your workouts; hide it instead.")
    await db.delete(e)
    await db.commit()


# ---------------------------------------------------------------- workouts

class SetIn(BaseModel):
    reps: int | None = Field(None, ge=0, le=1000)
    weight_kg: float | None = Field(None, ge=0, le=1000)
    effort: int | None = Field(None, ge=1, le=10)
    warmup: bool = False  # kept in the log, left out of stats, records and muscle counts
    # A drop continuing the set before it: the set and its drops count as one set (drops add to volume only).
    drop: bool = False


class SchemeIn(BaseModel):
    """Shorthand: 3x10 at one weight becomes three sets."""
    sets: int = Field(ge=1, le=20)
    reps: int = Field(ge=0, le=1000)
    weight_kg: float | None = Field(None, ge=0, le=1000)


class EntryIn(BaseModel):
    exercise_id: uuid.UUID | None = None
    exercise: str | None = Field(None, min_length=1, max_length=100)  # a name from your list
    # Only when `exercise` isn't in your list yet: it's added with these.
    new_kind: Literal["strength", "cardio", "sport"] | None = None
    new_category: Literal["push", "pull", "legs", "core", "full_body", "cardio", "sport"] | None = None
    new_primary: list[str] = Field(default_factory=list, max_length=10)  # muscles (health/muscles.py keys), strength only
    new_secondary: list[str] = Field(default_factory=list, max_length=10)
    effort: int | None = Field(None, ge=1, le=10)
    sets: list[SetIn] = Field(default_factory=list, max_length=50)
    scheme: SchemeIn | None = None
    distance_m: float | None = Field(None, ge=0, le=1_000_000)
    duration_s: int | None = Field(None, ge=0, le=86_400)
    incline_pct: float | None = Field(None, ge=0, le=40)  # treadmill only
    superset_next: bool = False  # done as a superset with the next exercise
    notes: str | None = Field(None, max_length=1000)

    @field_validator("new_primary", "new_secondary")
    @classmethod
    def _muscles(cls, v):
        return muscles.check(v)


class WorkoutIn(BaseModel):
    # Made by the app when the workout starts, so sending it again after a lost reply doesn't save
    # it twice: a second POST with the same id returns the saved one.
    id: uuid.UUID | None = None
    started_at: datetime | None = None  # default: now
    ended_at: datetime | None = None
    tz: str | None = Field(None, max_length=50)
    notes: str | None = Field(None, max_length=5000)
    entries: list[EntryIn] = Field(min_length=1, max_length=50)


async def _resolve_exercise(db: AsyncSession, caller: Caller, entry: EntryIn, mine: list[HealthExercise]) -> HealthExercise:
    if entry.exercise_id:
        for e in mine:
            if e.id == entry.exercise_id:
                return e
        raise HTTPException(422, "Unknown exercise id.")
    if not entry.exercise:
        raise HTTPException(422, "Each exercise needs exercise_id or exercise (a name).")
    name = entry.exercise.strip()
    for e in mine:
        if e.name.lower() == name.lower():
            return e
    if entry.new_kind is None:
        raise HTTPException(422, f"{name!r} isn't in your exercise list. Pick one from it, or give new_kind (and "
                                 "new_category) to add it.")
    category = (entry.new_kind if entry.new_kind != "strength"
                else entry.new_category if entry.new_category not in ("cardio", "sport") else None)
    pm = entry.new_primary if entry.new_kind == "strength" else []
    sm = [m for m in entry.new_secondary if m not in pm] if entry.new_kind == "strength" else []
    e = HealthExercise(user_id=caller.id, name=name, kind=entry.new_kind, category=category,
                       primary_muscles=pm, secondary_muscles=sm)
    db.add(e)
    await db.flush()
    mine.append(e)
    return e


async def _fill_workout(db: AsyncSession, caller: Caller, w: HealthWorkout, body: WorkoutIn, request: Request) -> None:
    try:
        tz = zone(body.tz, _tz(request))
    except ValueError as e:
        raise HTTPException(422, str(e))
    w.started_at = _aware(body.started_at, "started_at") or utcnow()
    w.ended_at = _aware(body.ended_at, "ended_at")
    if w.ended_at and w.ended_at < w.started_at:
        raise HTTPException(422, "The workout ends before it starts.")
    w.local_date, w.tz, w.notes = local_day(w.started_at, tz), tz.key, body.notes
    await db.flush()
    await db.execute(delete(HealthWorkoutEntry).where(HealthWorkoutEntry.workout_id == w.id))
    mine = await _exercises(db, caller.id)
    for pos, entry in enumerate(body.entries):
        ex = await _resolve_exercise(db, caller, entry, mine)
        if ex.kind == "sport" and not entry.duration_s:
            raise HTTPException(422, f"{ex.name}: give how long it lasted (duration_s).")
        row = HealthWorkoutEntry(workout_id=w.id, exercise_id=ex.id, position=pos, effort=entry.effort,
                                 distance_m=None if ex.kind == "sport" else entry.distance_m,
                                 duration_s=entry.duration_s, notes=entry.notes,
                                 incline_pct=entry.incline_pct if ex.builtin_key == "treadmill" else None,
                                 superset_next=entry.superset_next and pos < len(body.entries) - 1)
        db.add(row)
        await db.flush()
        sets = entry.sets or ([SetIn(reps=entry.scheme.reps, weight_kg=entry.scheme.weight_kg)] * entry.scheme.sets
                              if entry.scheme else [])
        # A drop needs a set before it to continue; a leading one is saved as an ordinary set.
        db.add_all([HealthSet(entry_id=row.id, position=i, reps=s.reps, weight_kg=s.weight_kg, effort=s.effort,
                              warmup=s.warmup and not (s.drop and i > 0), is_drop=s.drop and i > 0)
                    for i, s in enumerate(sets)])


async def _workouts_out(db: AsyncSession, workouts: list[HealthWorkout], caller: Caller | None = None) -> list[dict]:
    """caller: whoever asked; the assistant gets no notes (free text, like the journal)."""
    if not workouts:
        return []
    private = caller is None or caller.via == "assistant"
    ids = [w.id for w in workouts]
    entries = (await db.execute(select(HealthWorkoutEntry, HealthExercise).join(
        HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
        .where(HealthWorkoutEntry.workout_id.in_(ids)).order_by(HealthWorkoutEntry.position))).all()
    sets = (await db.scalars(select(HealthSet).where(HealthSet.entry_id.in_([e.id for e, _ in entries]))
                             .order_by(HealthSet.position))).all()
    by_entry: dict[uuid.UUID, list] = {}
    for s in sets:
        by_entry.setdefault(s.entry_id, []).append({"reps": s.reps, "weight_kg": s.weight_kg, "effort": s.effort,
                                                    "warmup": s.warmup, "drop": s.is_drop})
    by_workout: dict[uuid.UUID, list] = {}
    for e, ex in entries:
        pace = round(e.duration_s / (e.distance_m / 1000), 1) if e.distance_m and e.duration_s else None
        by_workout.setdefault(e.workout_id, []).append({
            "id": str(e.id), "exercise_id": str(ex.id), "exercise": ex.name, "kind": ex.kind, "category": ex.category,
            "primary_muscles": ex.primary_muscles, "secondary_muscles": ex.secondary_muscles, "effort": e.effort, "sets": by_entry.get(e.id, []),
            "distance_m": e.distance_m, "duration_s": e.duration_s, "pace_s_per_km": pace, "notes": None if private else e.notes,
            "superset_next": e.superset_next, "incline_pct": e.incline_pct, "builtin_key": ex.builtin_key,
        })
    return [{"id": str(w.id), "started_at": _iso(w.started_at), "ended_at": _iso(w.ended_at),
             "date": w.local_date.isoformat(), "notes": None if private else w.notes, "source": w.source,
             "entries": by_workout.get(w.id, [])} for w in workouts]


@router.get("/workouts")
async def list_workouts(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                        days: int = Query(30, ge=1, le=MAX_DAYS)):
    first, _ = _range(days, request)
    rows = (await db.scalars(select(HealthWorkout).where(HealthWorkout.user_id == caller.id, HealthWorkout.local_date >= first)
                             .order_by(HealthWorkout.started_at.desc()))).all()
    return await _workouts_out(db, list(rows), caller)


async def _own_workout(db: AsyncSession, caller: Caller, workout_id: uuid.UUID) -> HealthWorkout:
    w = await db.get(HealthWorkout, workout_id)
    if w is None or w.user_id != caller.id:
        raise HTTPException(404, "Workout not found.")
    return w


@router.post("/workouts", status_code=201)
async def add_workout(body: WorkoutIn, request: Request, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db)):
    if body.id is not None:
        saved = await db.get(HealthWorkout, body.id)
        if saved is not None:
            if saved.user_id != caller.id:
                raise HTTPException(409, "That workout id is taken.")
            return (await _workouts_out(db, [saved], caller))[0]
    w = HealthWorkout(id=body.id or uuid.uuid4(), user_id=caller.id, source=caller.via, started_at=utcnow(),
                      local_date=date.today(), tz="UTC")
    db.add(w)
    try:
        await _fill_workout(db, caller, w, body, request)
        await db.commit()
    except IntegrityError:  # the same workout sent twice at once: the other one saved it
        await db.rollback()
        saved = await db.get(HealthWorkout, body.id) if body.id else None
        if saved is None or saved.user_id != caller.id:
            raise
        return (await _workouts_out(db, [saved], caller))[0]
    return (await _workouts_out(db, [w], caller))[0]


class RestIn(BaseModel):
    seconds: int = Field(ge=rest_timer.MIN_S, le=rest_timer.MAX_S)
    exercise: str | None = Field(None, max_length=100)
    kind: Literal["rest", "test"] = "rest"  # test: the fitness test's countdown ("Time's up")


@router.post("/rest-timer", status_code=204)
async def start_rest(body: RestIn, caller: Caller = Depends(app_only)):
    """Notify your devices when this rest is over. Replaces a running one."""
    rest_timer.start(caller.id, body.seconds, body.exercise, body.kind)


# ---------------------------------------------------------------- cardio and fitness tests (health/cardio.py)

@router.get("/cardio")
async def cardio_overview(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                          weeks: int = Query(12, ge=1, le=104)):
    """Cardio minutes per week (oldest first, this week last), every fitness test and when the next is due."""
    today = local_day(utcnow(), _tz(request))
    monday = week_start(today)
    first = monday - timedelta(days=7 * (weeks - 1))
    by_day = await cardio.minutes_by_day(db, caller.id, first, today)
    goals = goals_of(await get_profile(db, caller.id))
    out = []
    for i in range(weeks):
        w = first + timedelta(days=7 * i)
        out.append({"week": w.isoformat(), "minutes": round(cardio.week_total(by_day, w)),
                    "hard": round(sum(v["hard"] for d, v in by_day.items() if w <= d <= w + timedelta(days=6)))})
    week = await daily_tasks.cardio_week(db, caller.id, today, goals, by_day)
    tests = await cardio.tests(db, caller.id)
    runs = await cardio.hard_runs(db, caller.id, min(first, today - timedelta(days=cardio.ESTIMATE_DAYS)), today,
                                  {t["workout_id"] for t in tests})
    return {"weeks": out, "goal": goals.get("cardio_minutes"), "tests": tests,
            "runs": [r for r in runs if r["date"] >= first.isoformat()],
            "estimate": cardio.headline(runs, tests, today),
            "easy_pace": await cardio.easy_pace(db, caller.id, first, today),
            "next_test": week["next_test"], "this_week": week,
            "test_kinds": [{"key": k, "label": v[0], "about": v[1], "distance_m": v[2], "duration_s": v[3]}
                           for k, v in cardio.TESTS.items()],
            "default_test": cardio.DEFAULT_TEST}


class FitnessTestIn(BaseModel):
    id: uuid.UUID | None = None  # the run's id, made by the app, so a resend doesn't save it twice
    test: Literal["cooper_12min", "run_1_5mi", "time_trial_5k"]
    place: Literal["outdoors", "treadmill"] = "outdoors"
    distance_m: float | None = Field(None, gt=0, le=20_000)  # the 12-minute run
    duration_s: int | None = Field(None, gt=0, le=7200)  # the 1.5-mile run and the 5 km
    ended_at: datetime | None = None  # default: now
    tz: str | None = Field(None, max_length=50)


@router.post("/fitness-test", status_code=201)
async def add_fitness_test(body: FitnessTestIn, request: Request, caller: Caller = Depends(app_only),
                           db: AsyncSession = Depends(get_db)):
    """Save a fitness test: a run (Run outdoors, Treadmill inside) at effort 10, plus its estimate."""
    _, _, fixed_m, fixed_s = cardio.TESTS[body.test]
    dist = body.distance_m if fixed_m is None else fixed_m
    secs = body.duration_s if fixed_s is None else fixed_s
    if dist is None or secs is None:
        raise HTTPException(422, "Give the distance you ran." if fixed_s else "Give the time it took.")
    value = cardio.estimate(body.test, dist, secs)
    if value is None or not 10 <= value <= 95:
        raise HTTPException(422, "That result doesn't look right. Check the distance and time.")
    if body.id is not None:
        saved = await db.get(HealthWorkout, body.id)
        if saved is not None:
            if saved.user_id != caller.id:
                raise HTTPException(409, "That workout id is taken.")
            return {"workout_id": str(saved.id), "vo2max": round(value, 1)}
    try:
        tz = zone(body.tz, _tz(request))
    except ValueError as e:
        raise HTTPException(422, str(e))
    ended = _aware(body.ended_at, "ended_at") or utcnow()
    started = ended - timedelta(seconds=secs)
    builtin = cardio.PLACES[body.place][1]
    mine = await _exercises(db, caller.id)
    ex = next((e for e in mine if e.builtin_key == builtin), None) or next(
        (e for e in mine if e.name.lower() == cardio.PLACES[body.place][0].lower() and e.kind == "cardio"), None)
    if ex is None:
        raise HTTPException(422, f"Your exercise list has no {'Treadmill' if body.place == 'treadmill' else 'Run'}.")
    w = HealthWorkout(id=body.id or uuid.uuid4(), user_id=caller.id, source=caller.via, started_at=started,
                      ended_at=ended, local_date=local_day(started, tz), tz=tz.key)
    db.add(w)
    await db.flush()
    db.add(HealthWorkoutEntry(workout_id=w.id, exercise_id=ex.id, position=0, effort=10, distance_m=dist, duration_s=secs,
                              incline_pct=1.0 if body.place == "treadmill" else None))
    db.add(HealthSample(user_id=caller.id, metric=cardio.TEST_METRIC, start_at=started, end_at=ended, value=round(value, 2),
                        label=f"{body.test}:{body.place}", source=caller.via, tz=tz.key, local_date=w.local_date,
                        dedupe_key=f"{cardio.KEY_PREFIX}{w.id}"))
    try:
        await db.commit()
    except IntegrityError:  # sent twice at once: the other one saved it
        await db.rollback()
    return {"workout_id": str(w.id), "vo2max": round(value, 1)}


@router.delete("/rest-timer", status_code=204)
async def stop_rest(caller: Caller = Depends(app_only)):
    rest_timer.cancel(caller.id)


@router.get("/workouts/{workout_id}")
async def get_workout(workout_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    return (await _workouts_out(db, [await _own_workout(db, caller, workout_id)], caller))[0]


@router.get("/workouts/{workout_id}/analysis")
async def workout_analysis(workout_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Each exercise against your earlier sessions of it: last time, records, and what changed."""
    return await lifts.analyse(db, caller.id, await _own_workout(db, caller, workout_id))


@router.put("/workouts/{workout_id}")
async def replace_workout(workout_id: uuid.UUID, body: WorkoutIn, request: Request, caller: Caller = Depends(app_only),
                          db: AsyncSession = Depends(get_db)):
    w = await _own_workout(db, caller, workout_id)
    await _fill_workout(db, caller, w, body, request)
    await db.commit()
    return (await _workouts_out(db, [w], caller))[0]


@router.delete("/workouts/{workout_id}", status_code=204)
async def delete_workout(workout_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(HealthSample).where(HealthSample.user_id == caller.id,  # a fitness test's estimate
                                                HealthSample.dedupe_key == f"{cardio.KEY_PREFIX}{workout_id}"))
    await db.delete(await _own_workout(db, caller, workout_id))
    await db.commit()


# ---------------------------------------------------------------- journal

class JournalIn(BaseModel):
    text: str = Field(max_length=100_000)


def _words(text: str) -> int:
    return len(text.split())


@router.get("/journal")
async def journal_days(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                       days: int = Query(30, ge=1, le=MAX_DAYS)):
    """Which days have an entry, and how long. No text."""
    first, _ = _range(days, request)
    rows = (await db.execute(select(HealthJournal.local_date, HealthJournal.word_count, HealthJournal.updated_at).where(
        HealthJournal.user_id == caller.id, HealthJournal.local_date >= first).order_by(HealthJournal.local_date.desc()))).all()
    return [{"date": d.isoformat(), "words": n, "updated_at": _iso(u)} for d, n, u in rows]


@router.get("/journal/{day}")
async def read_journal(day: date, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    row = await db.get(HealthJournal, (caller.id, day))
    if row is None:
        raise HTTPException(404, "No entry that day.")
    return {"date": day.isoformat(), "text": decrypt_text(row.body_enc), "words": row.word_count,
            "updated_at": _iso(row.updated_at)}


@router.put("/journal/{day}")
async def write_journal(day: date, body: JournalIn, request: Request, caller: Caller = Depends(app_only),
                        db: AsyncSession = Depends(get_db)):
    """Replace that day's entry (empty text deletes it). Days in the future can't be written."""
    if day > local_day(utcnow(), _tz(request)) + timedelta(days=1):
        raise HTTPException(422, "That day hasn't happened yet.")
    row = await db.get(HealthJournal, (caller.id, day))
    if not body.text.strip():
        if row is not None:
            await db.delete(row)
            await db.commit()
        return {"date": day.isoformat(), "words": 0}
    if row is None:
        row = HealthJournal(user_id=caller.id, local_date=day, body_enc="", word_count=0)
        db.add(row)
    row.body_enc, row.word_count = encrypt_text(body.text), _words(body.text)
    await db.commit()
    return {"date": day.isoformat(), "words": row.word_count}


@router.delete("/journal/{day}", status_code=204)
async def delete_journal(day: date, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(HealthJournal).where(HealthJournal.user_id == caller.id, HealthJournal.local_date == day))
    await db.commit()


# ---------------------------------------------------------------- photos (browser only)

def _photo_out(p: HealthPhoto) -> dict:
    return {"id": str(p.id), "taken_at": _iso(p.taken_at), "date": p.local_date.isoformat(), "angle": p.angle,
            "weighin_id": str(p.weighin_id) if p.weighin_id else None, "size_bytes": p.size_bytes}


@router.get("/photos")
async def list_photos(caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(HealthPhoto).where(HealthPhoto.user_id == caller.id)
                             .order_by(HealthPhoto.taken_at.desc()))).all()
    return [_photo_out(p) for p in rows]


@router.post("/photos", status_code=201)
async def upload_photo(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db),
                       angle: Literal["front", "side", "back", "legs", "other"] | None = None,
                       taken_at: datetime | None = None, weighin_id: uuid.UUID | None = None):
    """The body is the image itself (JPEG or PNG, Content-Type image/...). Metadata such as
    location is removed before it's saved."""
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > photos.MAX_BYTES:
            raise HTTPException(413, f"Photos can be up to {photos.MAX_BYTES // (1024 * 1024)} MB.")
    try:
        clean, kind = photos.clean(data)
    except photos.PhotoError as e:
        raise HTTPException(422, str(e))
    if weighin_id is not None:
        r = await db.get(HealthScaleReading, weighin_id)
        if r is None or r.user_id != caller.id:
            raise HTTPException(404, "Weigh-in not found.")
    at = _aware(taken_at, "taken_at") or utcnow()
    name = photos.save(clean)
    try:
        p = HealthPhoto(user_id=caller.id, taken_at=at, local_date=local_day(at, _tz(request)), angle=angle,
                        weighin_id=weighin_id, content_type=kind, size_bytes=len(clean), file_name=name)
        db.add(p)
        await db.commit()
    except Exception:
        photos.remove(name)
        raise
    return _photo_out(p)


@router.get("/photos/{photo_id}/image")
async def photo_image(photo_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    p = await db.get(HealthPhoto, photo_id)
    if p is None or p.user_id != caller.id:
        raise HTTPException(404, "Photo not found.")
    try:
        data = photos.load(p.file_name)
    except FileNotFoundError:
        raise HTTPException(404, "The photo's file is missing.")
    return Response(content=data, media_type=p.content_type, headers={"Cache-Control": "private, no-store"})


@router.delete("/photos/{photo_id}", status_code=204)
async def delete_photo(photo_id: uuid.UUID, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    p = await db.get(HealthPhoto, photo_id)
    if p is None or p.user_id != caller.id:
        raise HTTPException(404, "Photo not found.")
    name = p.file_name
    await db.delete(p)
    await db.commit()
    photos.remove(name)


# ---------------------------------------------------------------- summary (the assistant, recaps)

@router.get("/summary")
async def summary(request: Request, caller: Caller = Depends(reader), db: AsyncSession = Depends(get_db),
                  days: int = Query(7, ge=1, le=90)):
    """A compact overview for the assistant: daily values, weight trend, workouts (no notes), goals and
    today's progress. Nothing from the journal. Weights in kg, distances in m."""
    tz = _tz(request)
    now = utcnow()
    first, last = _range(days, request)
    keys = [k for k in METRICS if k not in ("bmi", "fat_free_mass", "subcutaneous_fat", "protein", "metabolic_age", "bmr",
                                            "vo2max_test", "rest_day")]
    data = await daily(db, caller.id, keys, first, last)
    today_outside = await outside.minutes_away(db, caller.id, last, tz, now)
    if today_outside is not None:
        data.setdefault(last, {})["time_outside"] = today_outside
    weights = (await db.execute(select(HealthSample.start_at, HealthSample.value).where(
        HealthSample.user_id == caller.id, HealthSample.metric == "weight", HealthSample.deleted_at.is_(None),
        HealthSample.start_at >= now - timedelta(days=max(days, 14) * 2)).order_by(HealthSample.start_at))).all()

    def avg(since: datetime, until: datetime):
        vals = [v for t, v in weights if since <= t < until]
        return round(sum(vals) / len(vals), 2) if vals else None

    span = timedelta(days=7)
    workouts = (await db.scalars(select(HealthWorkout).where(
        HealthWorkout.user_id == caller.id, HealthWorkout.local_date >= first).order_by(HealthWorkout.started_at))).all()
    brief = []
    for w in await _workouts_out(db, list(workouts)):
        items = []
        for e in w["entries"]:
            part = {"exercise": e["exercise"], "category": e["category"]}
            # Working sets; a set's drops ride along as extra [reps, kg] pairs after it.
            work = []
            for s in e["sets"]:
                if s.get("warmup"):
                    continue
                if s.get("drop") and work:
                    work[-1].append([s["reps"], s["weight_kg"]])
                else:
                    work.append([[s["reps"], s["weight_kg"]]])
            if work:
                part["sets"] = [x[0] if len(x) == 1 else x for x in work]
            warm = sum(1 for s in e["sets"] if s.get("warmup"))
            if warm:
                part["warmup_sets"] = warm
            if e.get("superset_next"):
                part["superset_with_next"] = True
            for k in ("effort", "distance_m", "duration_s", "pace_s_per_km", "incline_pct"):
                if e[k] is not None:
                    part[k] = e[k]
            items.append(part)
        brief.append({"date": w["date"], "exercises": items})
    profile = await get_profile(db, caller.id)
    today = {name: await measure(db, caller.id, name, now, tz) for name in MEASURES if "journal" not in name}
    tests = await cardio.tests(db, caller.id)
    return {
        "from": first.isoformat(), "to": last.isoformat(), "timezone": tz.key,
        "units": {k: METRICS[k].unit for k in keys},
        "daily": {d.isoformat(): v for d, v in sorted(data.items())},
        "weight": {"latest_kg": weights[-1][1] if weights else None, "latest_at": _iso(weights[-1][0]) if weights else None,
                   "avg_last_7_days_kg": avg(now - span, now + timedelta(minutes=1)),
                   "avg_previous_7_days_kg": avg(now - 2 * span, now - span)},
        "workouts": brief,
        "workouts_this_week": today["workouts_this_week"],
        # minutes of cardio and sport, effort 7+ counted double, effort 1-2 not at all; goal is per week
        "cardio_minutes_this_week": today["cardio_minutes_this_week"],
        "fitness_tests": [{k: t[k] for k in ("date", "test", "place", "vo2max", "distance_m", "duration_s")}
                          for t in tests[-5:]],  # VO2 max estimates, ml/kg/min
        # best of the last 8 weeks, from a fitness test or a hard run (effort 8+, 6-60 min, a mile or more)
        "vo2max_estimate": cardio.headline(await cardio.hard_runs(db, caller.id, last - timedelta(days=cardio.ESTIMATE_DAYS), last,
                                                                  {t["workout_id"] for t in tests}), tests, last),
        "goals": {k: v for k, v in goals_of(profile).items() if "journal" not in k},
        "today": today,
        "week_starts": week_start(last).isoformat(),
    }


# ---------------------------------------------------------------- everything

@router.get("/export")
async def export_everything(user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    """All of your health data as a zip: readings, weigh-ins, workouts, exercises, the journal (as
    text) and photos. Works while health is off."""
    uid = user.id
    p = await get_profile(db, uid)
    ex = list((await db.scalars(select(HealthExercise).where(HealthExercise.user_id == uid)
                                .order_by(HealthExercise.name))).all())
    names = {str(e.id): e.name for e in ex}
    profile = {k: v for k, v in _profile_out(p).items() if k not in ("exists", "task_options")}
    profile["drinks"] = drink_list.of(p)
    profile["saved_workouts"] = [{"name": t["name"], "exercises": [
        {"exercise": names.get(e["exercise_id"], "?"), "sets": e["sets"]} for e in t["exercises"]]}
        for t in workout_templates.of(p, set(names))]
    workouts = []
    for w in (await db.scalars(select(HealthWorkout).where(HealthWorkout.user_id == uid)
                               .order_by(HealthWorkout.started_at))).all():
        rows = (await db.execute(select(HealthWorkoutEntry, HealthExercise.name, HealthExercise.kind).join(
            HealthExercise, HealthExercise.id == HealthWorkoutEntry.exercise_id)
            .where(HealthWorkoutEntry.workout_id == w.id).order_by(HealthWorkoutEntry.position))).all()
        entries = []
        for e, name, kind in rows:
            sets = (await db.scalars(select(HealthSet).where(HealthSet.entry_id == e.id).order_by(HealthSet.position))).all()
            entries.append((e, name, kind, list(sets)))
        workouts.append((w, entries))
    bundle = export.Bundle(
        profile=profile,
        samples=list((await db.scalars(select(HealthSample).where(
            HealthSample.user_id == uid, HealthSample.deleted_at.is_(None)).order_by(HealthSample.start_at))).all()),
        weighins=list((await db.scalars(select(HealthScaleReading).where(HealthScaleReading.user_id == uid)
                                        .order_by(HealthScaleReading.measured_at))).all()),
        exercises=ex, workouts=workouts,
        journal=list((await db.scalars(select(HealthJournal).where(HealthJournal.user_id == uid)
                                       .order_by(HealthJournal.local_date))).all()),
        photos=list((await db.scalars(select(HealthPhoto).where(HealthPhoto.user_id == uid)
                                      .order_by(HealthPhoto.taken_at))).all()),
    )
    now = utcnow()
    return StreamingResponse(export.stream(bundle, now), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="health-export-{now.date().isoformat()}.zip"',
        "Cache-Control": "private, no-store"})


@router.delete("/me")
async def delete_everything(request: Request, user: User = Depends(browser), db: AsyncSession = Depends(get_db)):
    """Delete all of your health data: readings, weigh-ins, workouts, exercises, journal, photos,
    profile and reminders. Can't be undone. Works while health is off; whether it's on stays as it was."""
    uid = user.id
    await reminders.delete_all(db, request.app.state.scheduler, uid)
    prefs = await db.get(UserPreference, uid)
    if prefs is not None and prefs.ui_settings and "health_recap_lines" in prefs.ui_settings:
        prefs.ui_settings = {k: v for k, v in prefs.ui_settings.items() if k != "health_recap_lines"}
    was_on = await health_on(db, uid)
    names = (await db.scalars(select(HealthPhoto.file_name).where(HealthPhoto.user_id == uid))).all()
    entry_ids = select(HealthWorkoutEntry.id).join(HealthWorkout).where(HealthWorkout.user_id == uid)
    await db.execute(delete(HealthSet).where(HealthSet.entry_id.in_(entry_ids)))
    await db.execute(delete(HealthWorkoutEntry).where(HealthWorkoutEntry.workout_id.in_(
        select(HealthWorkout.id).where(HealthWorkout.user_id == uid))))
    for model in (HealthWorkout, HealthExercise, HealthSample, HealthPhoto, HealthJournal, HealthScaleReading, HealthProfile):
        await db.execute(delete(model).where(model.user_id == uid))
    if was_on:
        db.add(HealthProfile(user_id=uid, enabled=True))
    await db.commit()
    for n in names:
        photos.remove(n)
    return {"status": "deleted"}

