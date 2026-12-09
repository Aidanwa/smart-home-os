"""Ready-made health reminders (/api/health/reminders): the simple form over each person's own
reminder routines (health/reminders.py). Browser session only, like the rest of health settings.
Doesn't need the "routines" ability: a reminder only ever notifies the person who set it.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.health_routes import Caller, app_only
from health import reminders
from health.store import get_profile, goals_of
from scheduler import templates
from scheduler.schema import HHMM, Day
from shared.database.core import get_db
from shared.database.models import PushSubscription, Routine

router = APIRouter(prefix="/api/health/reminders", tags=["Health"])


class ReminderIn(BaseModel):
    enabled: bool
    times: list[HHMM] = Field(min_length=1, max_length=reminders.MAX_TIMES)
    days: list[Day] | None = None  # None = every day
    message: str = Field("", max_length=300)
    reset: bool = False  # replace a routine that was changed on the Routines page


def _sched(request: Request):
    return request.app.state.scheduler


async def _mine(db: AsyncSession, caller: Caller) -> dict[str, Routine]:
    rows = (await db.scalars(select(Routine).where(Routine.owner_user_id == caller.id,
                                                   Routine.preset.startswith(reminders.PREFIX)))).all()
    return {r.preset[len(reminders.PREFIX):]: r for r in rows}


def _out(key: str, r: Routine | None, goals: dict, sched) -> dict:
    info = reminders.REMINDERS[key]
    settings = reminders.read(key, r) if r is not None else None
    state = "off" if r is None else "custom" if settings is None else "on" if r.enabled else "off"
    nxt = sched.next_fire_at(r.id) if r is not None and r.enabled else None
    return {
        "key": key, "title": info["title"], "about": info["about"], "needs": reminders.needs(key, goals),
        "state": state, "enabled": bool(r and r.enabled), "routine_id": str(r.id) if r else None,
        "settings": settings or reminders.defaults(key), "defaults": reminders.defaults(key),
        "next_at": nxt.isoformat() if nxt else None,
    }


@router.get("")
async def list_reminders(request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    mine = await _mine(db, caller)
    goals = goals_of(await get_profile(db, caller.id))
    devices = await db.scalar(select(func.count()).select_from(PushSubscription).where(PushSubscription.user_id == caller.id))
    return {"devices": devices or 0,
            "reminders": [_out(k, mine.get(k), goals, _sched(request)) for k in reminders.REMINDERS]}


def _key(key: str) -> str:
    if key not in reminders.REMINDERS:
        raise HTTPException(404, "No such reminder")
    return key


@router.put("/{key}")
async def save_reminder(key: str, body: ReminderIn, request: Request, caller: Caller = Depends(app_only),
                        db: AsyncSession = Depends(get_db)):
    key = _key(key)
    goals = goals_of(await get_profile(db, caller.id))
    why = reminders.needs(key, goals)
    if body.enabled and why:
        raise HTTPException(422, why)
    r = (await _mine(db, caller)).get(key)
    if r is not None and not body.reset and reminders.read(key, r) is None:
        raise HTTPException(409, "This reminder was changed on the Routines page. Edit it there, or reset it here.")
    for m in templates.TOKEN.finditer(body.message):
        if m.group(1).strip().lower() not in ("health:open_tasks", "health:workouts", "health:cardio", "health:recap", "time"):
            raise HTTPException(422, f"{{{m.group(1)}}}: a reminder can use {{health:open_tasks}}, {{health:workouts}}, {{health:cardio}}, {{health:recap}} or {{time}}"
                                     " (other placeholders: edit it on the Routines page)")
    try:
        spec = reminders.build(key, body.model_dump(), body.enabled)
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0].get("msg", "Not a valid reminder"))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if r is None:
        r = Routine(owner_user_id=caller.id, preset=reminders.preset(key))
        db.add(r)
    data = spec.model_dump(mode="json")
    for field in ("name", "description", "enabled", "mode", "grace_minutes", "delete_when_done", "triggers",
                  "conditions", "actions"):
        setattr(r, field, data[field])
    await db.commit()
    await db.refresh(r)
    await _sched(request).reload(r.id)
    return _out(key, r, goals, _sched(request))


@router.post("/{key}/test", status_code=202)
async def test_reminder(key: str, request: Request, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    """Send it now, whatever the condition says (like Run now). It shows in the routine's history."""
    r = (await _mine(db, caller)).get(_key(key))
    if r is None:
        raise HTTPException(404, "Turn this reminder on first")
    try:
        run_id = await _sched(request).run_now(r.id)
    except LookupError as e:
        raise HTTPException(422, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    if run_id is None:
        raise HTTPException(409, "It's sending already")
    return {"run_id": str(run_id)}
