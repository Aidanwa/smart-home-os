"""Frog-first ranking for to-dos (docs/todos.md), after Brian Tracy's "Eat That Frog". No I/O.

Importance (ABCDE) comes first: a deadline lifts an item by up to about one and a half letters, and difficulty breaks
ties ("if you have to eat two frogs, eat the ugliest one first"). Equal scores go by the closest due
date (undated last), then the oldest goes first.
D (delegate) and E (eliminate) are never frogs; E items are kept out of the main list.
"""
from datetime import date, datetime

IMPORTANCE = {"A": 100, "B": 70, "C": 40, "D": 10, "E": 0}
IMPORTANCE_TEXT = {"A": "must do", "B": "should do", "C": "nice to do", "D": "delegate", "E": "drop"}
EFFORT = {"hard": 8, "medium": 4, "easy": 0}
FROG_IMPORTANCE = ("A", "B", "C")
STALE_DAYS = 30  # C/D items untouched this long ask "still want this?"


def deadline_points(due: date | None, today: date) -> tuple[int, str | None]:
    """Points for how soon it's due, and the label shown for it."""
    if due is None:
        return 0, None
    days = (due - today).days
    if days < 0:
        return 50, "overdue"
    if days == 0:
        return 45, "due today"
    if days == 1:
        return 20, "due tomorrow"
    if days <= 7:
        return 10, f"due {due.strftime('%a')}"
    return 0, f"due {due.strftime('%b')} {due.day}"


def score(importance: str, effort: str, due: date | None, today: date) -> tuple[int, list[str]]:
    """The item's score and its reasons ("A", "due today", "hard")."""
    points, label = deadline_points(due, today)
    reasons = [importance] + ([label] if label else []) + ([effort] if effort != "medium" else [])
    return IMPORTANCE.get(importance, 0) + points + EFFORT.get(effort, 0), reasons


def sort_key(item, today: date):
    """For sorted(): highest score first, then the closest due date (undated last), then the oldest."""
    s, _ = score(item.importance, item.effort, item.due_date, today)
    due = item.due_date.toordinal() if item.due_date else float("inf")
    return (-s, due, item.created_at.timestamp() if item.created_at else 0.0)


def ranked(items: list, today: date) -> list:
    return sorted(items, key=lambda i: sort_key(i, today))


def is_stale(item, now: datetime) -> bool:
    """A C or D item nobody has touched for STALE_DAYS: worth asking whether it's still wanted."""
    if item.importance not in ("C", "D") or item.due_date is not None or item.updated_at is None:
        return False
    return (now - item.updated_at).days >= STALE_DAYS
