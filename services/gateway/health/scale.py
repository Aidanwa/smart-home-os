"""Weigh-ins from the scale service (scale/): who stepped on, and what it works out.

The scale doesn't know who's on it, so:
1. Candidates are people with health on who turned on "I use the scale" (health_profiles.uses_scale), except anyone
   whose phone says they're away (only for weigh-ins that arrive within 10 minutes) and anyone who
   already said "not me" to this one.
2. Each has a range: their typical weight (store.typical_weight) ± their margin (3 kg by default).
3. Exactly one range fits: it's theirs, and they get a notification so they can say "not me".
   None or several: it's unclaimed, and the people who use the scale (and aren't away) are told an
   unclaimed weigh-in is waiting, with its time but never its weight. Unclaimed ones are deleted
   after 7 days.

Saved for a person: a weight sample, plus body composition from health/body_metrics.py when the
scale measured impedance and their profile has height, birth date and sex (BMI alone with only a
height). The raw weigh-in is kept, so a profile change recalculates everything (recalculate()).
"""
import logging
import math
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core import presence
from shared.database.models import HealthProfile, HealthSample, HealthScaleReading, User
from health.body_metrics import BodyMetrics, Sex
from health.metrics import BODY_METRICS
from health.store import local_day, typical_weight, utcnow

logger = logging.getLogger(__name__)

FORMULA = "esf551-ble-0.8.9"  # bump when health/body_metrics.py changes
UNCLAIMED_DAYS = 7
PRESENCE_WINDOW = timedelta(minutes=10)


def age_on(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def body_values(reading: HealthScaleReading, profile: HealthProfile | None, tz: ZoneInfo) -> list[tuple[str, float, str | None]]:
    """(metric, value, formula) for one weigh-in and one person."""
    out: list[tuple[str, float, str | None]] = [("weight", round(reading.weight_kg, 2), None)]
    if not profile or not profile.height_cm:
        return out
    height_m = profile.height_cm / 100
    if reading.impedance and profile.birth_date and profile.sex in ("male", "female"):
        try:
            calc = BodyMetrics(
                weight_kg=reading.weight_kg, height_m=height_m,
                age=age_on(profile.birth_date, local_day(reading.measured_at, tz)),
                sex=Sex.Male if profile.sex == "male" else Sex.Female, impedance=reading.impedance,
            ).as_dict()
        except Exception as e:  # a value the formula can't take (e.g. a child's age): weight only
            logger.warning(f"Body composition couldn't be worked out for a weigh-in ({type(e).__name__})")
            return out
        for name, key in BODY_METRICS.items():
            value = calc.get(name)
            if isinstance(value, (int, float)) and math.isfinite(value):
                out.append((key, round(float(value), 2), FORMULA))
        return out
    out.append(("bmi", round(reading.weight_kg / (height_m * height_m), 2), "bmi"))
    return out


async def write_samples(db: AsyncSession, reading: HealthScaleReading, tz: ZoneInfo) -> None:
    """(Re)write the samples worked out from a weigh-in for its current owner. The caller commits."""
    await db.execute(delete(HealthSample).where(HealthSample.weighin_id == reading.id))
    if reading.user_id is None:
        return
    profile = await db.get(HealthProfile, reading.user_id)
    day = local_day(reading.measured_at, tz)
    for metric, value, formula in body_values(reading, profile, tz):
        await db.execute(pg_insert(HealthSample).values(
            user_id=reading.user_id, metric=metric, start_at=reading.measured_at, value=value, source="scale",
            local_date=day, tz=tz.key, weighin_id=reading.id, formula=formula))


async def assign(db: AsyncSession, reading: HealthScaleReading, user_id: uuid.UUID | None, by: str | None,
                 tz: ZoneInfo) -> None:
    reading.user_id = user_id
    reading.assigned_by = by if user_id else None
    reading.assigned_at = utcnow() if user_id else None
    await db.flush()
    await write_samples(db, reading, tz)


async def candidates(db: AsyncSession, reading: HealthScaleReading, redis, now: datetime) -> list[uuid.UUID]:
    """Who this weigh-in could be (rule 1 and 2 above)."""
    rows = (await db.execute(select(HealthProfile).join(User, User.id == HealthProfile.user_id).where(
        HealthProfile.enabled.is_(True), HealthProfile.uses_scale.is_(True), User.is_active.is_(True)))).scalars().all()
    use_presence = now - reading.measured_at < PRESENCE_WINDOW
    declined = {str(u) for u in reading.declined_by or []}
    out = []
    for p in rows:
        if str(p.user_id) in declined:
            continue
        if use_presence:
            state = await presence.person_state(redis, str(p.user_id))
            if state and state.get("home") is False:
                continue
        center = await typical_weight(db, p.user_id, reading.measured_at, p)
        if center is not None and abs(reading.weight_kg - center) <= p.scale_margin_kg:
            out.append(p.user_id)
    return out


async def scale_users_to_tell(db: AsyncSession, redis) -> list[uuid.UUID]:
    """People who use the scale and aren't away: told about an unclaimed weigh-in."""
    ids = (await db.scalars(select(HealthProfile.user_id).join(User, User.id == HealthProfile.user_id).where(
        HealthProfile.enabled.is_(True), HealthProfile.uses_scale.is_(True), User.is_active.is_(True)))).all()
    out = []
    for uid in ids:
        state = await presence.person_state(redis, str(uid))
        if not (state and state.get("home") is False):
            out.append(uid)
    return out


async def recalculate(db: AsyncSession, user_id: uuid.UUID, tz: ZoneInfo) -> int:
    """Rewrite every weigh-in's samples for this person (their height, birth date or sex changed).
    The caller commits."""
    readings = (await db.scalars(select(HealthScaleReading).where(HealthScaleReading.user_id == user_id))).all()
    for r in readings:
        await write_samples(db, r, tz)
    return len(readings)


def when_text(at: datetime, tz: ZoneInfo, now: datetime | None = None) -> str:
    """'7:42 AM', or 'Tue 7:42 AM' if it wasn't today."""
    local = at.astimezone(tz)
    text = local.strftime("%I:%M %p").lstrip("0")
    if local.date() != (now or datetime.now(timezone.utc)).astimezone(tz).date():
        text = local.strftime("%a ") + text
    return text
