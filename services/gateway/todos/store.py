"""To-do queries (docs/todos.md): the ranked list, the day's frog, and measures for routines.

A day runs 04:00 to 04:00 in the home's zone (health.store.local_day), so ticking something off at
1 am counts towards the evening before. Every function works on one person's own items.
Never log titles or notes.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from health.store import day_bounds, local_day
from shared.database.models import TodoItem
from todos import rank

MEASURES = ("open", "due_today", "overdue", "frog_open", "tomorrow_frog")
STREAK_LOOKBACK_DAYS = 120


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def out(item: TodoItem, today: date, now: datetime) -> dict:
    s, reasons = rank.score(item.importance, item.effort, item.due_date, today)
    return {
        "id": str(item.id), "title": item.title, "notes": item.notes or "", "importance": item.importance,
        "effort": item.effort, "due_date": item.due_date.isoformat() if item.due_date else None,
        "status": item.status, "frog_day": item.frog_day.isoformat() if item.frog_day else None,
        "source": item.source, "created_at": item.created_at.isoformat() if item.created_at else None,
        "done_at": item.done_at.isoformat() if item.done_at else None,
        "score": s, "reasons": reasons, "stale": item.status == "open" and rank.is_stale(item, now),
        "overdue": item.status == "open" and item.due_date is not None and item.due_date < today,
    }


async def open_items(db: AsyncSession, user_id: uuid.UUID) -> list[TodoItem]:
    return list((await db.scalars(select(TodoItem).where(TodoItem.user_id == user_id,
                                                         TodoItem.status == "open"))).all())


async def get_item(db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID) -> TodoItem | None:
    return await db.scalar(select(TodoItem).where(TodoItem.id == item_id, TodoItem.user_id == user_id))


async def frog_on(db: AsyncSession, user_id: uuid.UUID, day: date) -> TodoItem | None:
    """The item marked as that day's frog (open or already eaten), if any."""
    return await db.scalar(select(TodoItem).where(TodoItem.user_id == user_id, TodoItem.frog_day == day,
                                                  TodoItem.status != "dropped")
                           .order_by(TodoItem.updated_at.desc()).limit(1))


async def todays_frog(db: AsyncSession, user_id: uuid.UUID, today: date, items: list[TodoItem] | None = None,
                      pin: bool = True) -> TodoItem | None:
    """Today's frog: the one picked for today (it stays all day, even once eaten), else the
    top-ranked A-C item, which is then pinned for the rest of the day. Commits when it pins."""
    found = await frog_on(db, user_id, today)
    if found is not None:
        return found
    if items is None:
        items = await open_items(db, user_id)
    # Skip anything already picked for a later day (tonight's plan for tomorrow).
    candidates = [i for i in rank.ranked(items, today)
                  if i.importance in rank.FROG_IMPORTANCE and not (i.frog_day and i.frog_day > today)]
    if not candidates:
        return None
    frog = candidates[0]
    if pin:
        frog.frog_day = today
        await db.commit()
    return frog


async def set_frog(db: AsyncSession, user_id: uuid.UUID, item: TodoItem, day: date) -> None:
    """Make this item that day's frog (replacing any other). Commits."""
    await db.execute(update(TodoItem).where(TodoItem.user_id == user_id, TodoItem.frog_day == day,
                                            TodoItem.id != item.id).values(frog_day=None))
    item.frog_day = day
    item.updated_at = now_utc()
    await db.commit()


async def frog_streak(db: AsyncSession, user_id: uuid.UUID, today: date, tz: ZoneInfo) -> int:
    """Days in a row (back from today, or yesterday if today's isn't eaten yet) whose frog was
    done on or before its day."""
    rows = (await db.execute(select(TodoItem.frog_day, TodoItem.done_at).where(
        TodoItem.user_id == user_id, TodoItem.status == "done", TodoItem.frog_day.is_not(None),
        TodoItem.frog_day >= today - timedelta(days=STREAK_LOOKBACK_DAYS)))).all()
    eaten = {fd for fd, done in rows if done is not None and local_day(done, tz) <= fd}
    day = today if today in eaten else today - timedelta(days=1)
    n = 0
    while day in eaten:
        n += 1
        day -= timedelta(days=1)
    return n


async def view(db: AsyncSession, user_id: uuid.UUID, tz: ZoneInfo, now: datetime | None = None) -> dict:
    """Everything the To-do tab shows."""
    now = now or now_utc()
    today = local_day(now, tz)
    items = await open_items(db, user_id)
    frog = await todays_frog(db, user_id, today, items)
    tomorrow = await frog_on(db, user_id, today + timedelta(days=1))
    ordered = rank.ranked(items, today)
    main = [i for i in ordered if i.importance in ("A", "B", "C") and (frog is None or i.id != frog.id)]
    later = [i for i in ordered if i.importance in ("D", "E") and (frog is None or i.id != frog.id)]
    start = day_bounds(today, tz)[0]
    done_today = (await db.scalars(select(TodoItem).where(
        TodoItem.user_id == user_id, TodoItem.status == "done", TodoItem.done_at >= start)
        .order_by(TodoItem.done_at.desc()))).all()
    return {
        "day": today.isoformat(),
        "frog": out(frog, today, now) if frog else None,
        "tomorrow_frog": out(tomorrow, today, now) if tomorrow and tomorrow.status == "open" else None,
        "items": [out(i, today, now) for i in main],
        "later": [out(i, today, now) for i in later],
        "done_today": [out(i, today, now) for i in done_today],
        "streak": await frog_streak(db, user_id, today, tz),
        "counts": {"open": len(items), "due_today": sum(1 for i in items if i.due_date and i.due_date <= today),
                   "overdue": sum(1 for i in items if i.due_date and i.due_date < today)},
    }


async def measure(db: AsyncSession, user_id: uuid.UUID, name: str, now: datetime, tz: ZoneInfo) -> float:
    """A number for routine conditions (scheduler/schema.py TodoCondition)."""
    today = local_day(now, tz)
    items = await open_items(db, user_id)
    if name == "open":
        return float(sum(1 for i in items if i.importance != "E"))
    if name == "due_today":
        return float(sum(1 for i in items if i.due_date and i.due_date <= today))
    if name == "overdue":
        return float(sum(1 for i in items if i.due_date and i.due_date < today))
    if name == "frog_open":
        frog = await todays_frog(db, user_id, today, items)
        return 1.0 if frog is not None and frog.status == "open" else 0.0
    if name == "tomorrow_frog":
        frog = await frog_on(db, user_id, today + timedelta(days=1))
        return 1.0 if frog is not None and frog.status == "open" else 0.0
    raise ValueError(f"unknown to-do measure {name}")


def join(titles: list[str]) -> str:
    if len(titles) <= 2:
        return " and ".join(titles)
    return ", ".join(titles[:-1]) + " and " + titles[-1]


async def placeholders(db: AsyncSession, user_id: uuid.UUID, now: datetime, tz: ZoneInfo) -> dict[str, str]:
    """Values for {todo:…} in notifications (scheduler/templates.py). Owner only."""
    today = local_day(now, tz)
    items = await open_items(db, user_id)
    ordered = [i for i in rank.ranked(items, today) if i.importance != "E"]
    frog = await todays_frog(db, user_id, today, items)
    due = [i.title for i in ordered if i.due_date and i.due_date <= today]
    return {
        "frog": frog.title if frog is not None and frog.status == "open" else "nothing left",
        "top3": join([i.title for i in ordered[:3]]) or "nothing",
        "due_today": join(due[:5]) + (f" (+{len(due) - 5} more)" if len(due) > 5 else "") if due else "nothing",
        "open": str(len(ordered)),
    }


ENABLED_KEY = "todo_enabled"  # ui_settings; off by default, changed only through PUT /api/todos/enabled


async def enabled(db: AsyncSession, user_id) -> bool:
    """Whether this person turned the to-do list on (Settings → Account)."""
    from shared.database.models import UserPreference
    ui = await db.scalar(select(UserPreference.ui_settings).where(UserPreference.user_id == user_id))
    return (ui or {}).get(ENABLED_KEY) is True
