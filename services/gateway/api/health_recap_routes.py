"""The weekly recap (/api/health/recap, health/recap.py): one week's summary of your own data, and
which lines you want in it. Browser session only, like the rest of the Health tab.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.health_routes import Caller, app_only
from health import recap
from health.store import local_day, utcnow
from shared.database.core import get_db
from shared.database.models import UserPreference

router = APIRouter(prefix="/api/health/recap", tags=["Health"])


class LinesIn(BaseModel):
    lines: list[str] = Field(max_length=len(recap.LINES))


@router.get("")
async def read_recap(request: Request, week: date | None = None, caller: Caller = Depends(app_only),
                     db: AsyncSession = Depends(get_db)):
    """The recap of the week containing `week` (default: the one a recap is about today)."""
    tz = request.app.state.scheduler.tz
    now = utcnow()
    today = local_day(now, tz)
    start = recap.default_week(today) if week is None else week
    if start > today:
        raise HTTPException(422, "That week hasn't started yet")
    ui = await recap.prefs(db, caller.id)
    lines = recap.lines_of(ui)
    r = await recap.week(db, caller.id, start, tz, now)
    return {**r, "lines": lines, "headline": recap.headline(r, lines, ui),
            "options": [{"key": k, "label": v} for k, v in recap.LINES.items()],
            "presets": {"minimal": recap.MINIMAL, "standard": recap.DEFAULT, "everything": list(recap.LINES)}}


@router.put("/lines")
async def write_lines(body: LinesIn, caller: Caller = Depends(app_only), db: AsyncSession = Depends(get_db)):
    try:
        lines = recap.check_lines(body.lines)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not lines:
        raise HTTPException(422, "Pick at least one thing to show")
    prefs = await db.get(UserPreference, caller.id)
    if prefs is None:
        prefs = UserPreference(user_id=caller.id, ui_settings={}, agent_settings={})
        db.add(prefs)
    prefs.ui_settings = {**(prefs.ui_settings or {}), recap.SETTING: lines}
    await db.commit()
    return {"lines": lines}
