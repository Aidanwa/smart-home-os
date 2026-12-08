# To-do list

A running to-do list for each person, ranked "frog first" after Brian Tracy's *Eat That Frog*, with a To-do tab, assistant tools, a Siri Shortcut for adding, and ready-made reminders. Phases 1–3 built 2026-12-07; open work is under [Later](#later). The rules to keep (access, privacy) are in CLAUDE.md, "To-do list".

## The idea

- **The frog** is the most important task, usually the one you're most likely to put off. Do it first. With two frogs, eat the uglier one first.
- **ABCDE:** A = must do (serious consequences), B = should do (mild), C = nice to do, D = delegate, E = drop. Never do a B while an A is open.
- **Plan the night before:** pick tomorrow's frog in the evening.

So importance comes first, a deadline lifts an item by up to about one and a half letters, and difficulty breaks ties.

## Ranking (`services/gateway/todos/rank.py`, no I/O)

`score = importance + deadline + difficulty`; equal scores go by the closest due date (undated last), then the oldest first:

| | |
|---|---|
| Importance | A 100 · B 70 · C 40 · D 10 · E 0 |
| Deadline | overdue +50 · today +45 · tomorrow +20 · within 7 days +10 · later or none 0 |
| Difficulty | hard +8 · medium +4 · easy 0 |

A B due today or overdue beats an A with no deadline; a C never beats an A. The hub sorts and sends `reasons` ("A", "due today", "hard"). D/E are listed apart ("Delegate or drop") and are never frogs. A C or D item with no date, untouched for 30 days, is `stale` and asks "Still want this?" (Keep = an empty PATCH, which touches `updated_at`).

**Days** run 04:00 to 04:00 in the home's zone (`health.store.local_day`), like health days.

## Data (`todo_items`, migration `a9d4e7f2c816`)

`id`, `user_id` (cascade), `title` (≤200), `notes` (≤2000), `importance` A–E, `effort` easy/medium/hard, `due_date`, `status` open/done/dropped, `frog_day`, `source` app/assistant/shortcut, `created_at`, `updated_at`, `done_at`. Done and dropped items are kept (no purge yet).

**The frog** is stored on the item: `frog_day` = the day it's (or was) that day's frog. `todos/store.todays_frog` returns the item marked for today, else pins the top-ranked open A–C item for the rest of the day (anything already picked for a later day is skipped). Once eaten it stays today's frog (shown as eaten); the next one isn't promoted. Dropping today's frog clears its `frog_day`, so a new one is picked. The **streak** counts days in a row whose frog was done on or before its day.

## API (`api/todo_routes.py`, `api/todo_reminder_routes.py`)

| Route | Who |
|---|---|
| `GET/PUT /api/todos/enabled` | browser only: `{enabled}` |
| `GET /api/todos` | reader: `day`, `frog`, `tomorrow_frog`, `items` (A–C ranked, without the frog), `later` (D/E), `done_today`, `streak`, `counts` |
| `POST /api/todos` | adder: `title`, optional `notes`, `importance` (B), `effort` (medium), `due_date`. An API token gets only `{"status": "added"}` back |
| `PATCH /api/todos/{id}` | reader: any field; `status` done/dropped/open (open = undo); `due_date: null` clears |
| `DELETE /api/todos/{id}` | reader |
| `PUT /api/todos/frog` | reader: `{id, day: "today"\|"tomorrow"}` |
| `GET/PUT /api/todos/reminders[/{key}]`, `POST …/{key}/test` | browser only |

**On/off:** per person, off by default (Settings → Account → To-do list; `ui_settings.todo_enabled` via `GET/PUT /api/todos/enabled`, browser only). While off, every other route refuses, the tab and the routine options are hidden, the assistant gets no tools, and to-do conditions and placeholders fail. Turning it off keeps the list and pauses the ready-made reminders (restored when it's turned back on).

**Reader:** the browser session, or the assistant when that person turned on `agent_settings.todo_access` (Settings → Agent, off by default, browser-only). **Adder:** also an API token. Max 500 open items.

## UI (`components/todos/`, `#todo`, `#todo/plan`, `#todo/reminders`)

- **Quick add:** a title and Enter; importance, due (Today / Tomorrow / This week = the coming Friday / a date) and effort chips appear once there's text.
- **Today's frog** card: Eat it (done) or Swap (pick another A–C item). Eating it celebrates once per device per day (`localStorage` `todo-frog-celebrated`) and shows the streak.
- **Up next** (ranked), **Delegate or drop** and **Done today** (collapsed). Tap the circle to tick off (Undo toast); tap the row for the edit dialog (fields, notes, make today's frog, drop/reopen, delete).
- **Plan tomorrow** (moon icon): pick tomorrow's frog from the top 12, and add things.
- **Reminders** (bell icon): the Health reminder form (`HealthReminders` with `base="/api/todos/reminders"`).
- The list reloads when the app becomes visible again, so items added by Siri or the assistant appear.

## Assistant (`services/agent/tools/todo_api.py`)

Offered only while `todo_access` is on (read for every message). The prompt gets one line: today's frog and the open/due counts.

| Tool | Args |
|---|---|
| `todo_list` | `include_done` |
| `todo_add` | `title`; nullable `importance`, `effort`, `due_date`, `notes` |
| `todo_done` | `id` |
| `todo_update` | `id`; nullable `title`, `importance`, `effort`, `due_date` (`NONE` clears), `notes`, `status` (dropped = remove), `frog` (today/tomorrow) |

Token chats (Siri via "Ask the house") get only `todo_add`; routine runs only `todo_list`.

## Routines and reminders

- **Condition** `{"type": "todo", "measure": "open"|"due_today"|"overdue"|"frog_open"|"tomorrow_frog", "op", "value"}` (the frog ones are 1/0; `due_today` includes overdue). Owner-only, like health conditions; skip reasons never include the count. Editor: "My to-do list".
- **Placeholders** (owner-only, kept unfilled in run history): `{todo:frog}`, `{todo:top3}`, `{todo:due_today}`, `{todo:open}`.
- **Ready-made reminders** (`todos/reminders.py`, `routines.preset = "todo:<key>"`, private to their owner like health ones):
  - *Today's frog*, 07:30 daily: "Eat the frog: {todo:frog}", if the frog is still open.
  - *Due today*, 16:00 daily: "Still due: {todo:due_today}", if anything is due or overdue.
  - *Plan tomorrow*, 20:30 Sun–Thu: "Pick tomorrow's frog. Top of your list: {todo:top3}", if anything's open and tomorrow's frog isn't picked. Opens `#todo/plan`.

Reading a condition or `{todo:frog}` pins today's frog, so the 07:30 reminder fixes the day's frog.

## Siri

"Add to my list" Shortcut: [iphone-shortcuts.md](iphone-shortcuts.md#8-to-do-list).

## Later

- Repeating to-dos ("pay rent" monthly).
- A shared Household list (groceries), separate from the private lists.
- One-way export to Reminders or the calendar (CalDAV `VTODO`), and an optional due time.
- Subtasks.
- A weekly "frogs eaten" line in the health recap, and a frog history view.
- Purging old done/dropped items, if the table ever grows large.
