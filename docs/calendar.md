# Calendar

A private calendar per person, hosted on the Pi in [Radicale](https://radicale.org) and synced two-way with the iPhone's own Calendar app (Siri and offline included). The hub reads and writes it for the assistant, routines and birthdays. Built 2026-12-03; open work is under [Later](#later). The rules to keep (access, privacy) are in CLAUDE.md, "Calendar".

Out of scope: two-way sync with Google or iCloud, receiving invites, and a full calendar editor in the web app.

## How it fits together

```
iPhone Calendar ──CalDAV over HTTPS──► gateway :8000 /dav/* ──http──► radicale :5232 (no published port)
                                         │ Basic auth with a calendar password
                                         │ sets X-Remote-User = the person's user id
Agent cal_* tools ──► gateway /api/calendar/* ──plain CalDAV (calendars/radicale.py)──► radicale
Scheduler (calendar triggers and conditions) ────────────────────────────────────────► radicale
```

**Why the gateway sits in front** rather than Radicale having its own port:
- One address and certificate (the app's), so it works wherever the app works.
- Calendar passwords are hub tokens, created and revoked in Settings, with no `htpasswd` to maintain.
- One place for access checks: Radicale trusts the user name the gateway passes (`auth.type = http_x_remote_user`), so only the gateway may reach it, on the internal `calendar_net`.
- Cost: phones can't sync for ~40 s while the gateway restarts. They keep their copy and retry.

The Radicale user name is the hub user's **id**, so renaming an account doesn't move calendars and usernames never appear in paths. `predefined_collections` creates `personal` and `birthdays` for each person. Data, config and upgrades: [radicale/README.md](../radicale/README.md).

## Phones and `/dav` (`api/dav_routes.py`)

- `/.well-known/caldav` → `301 /dav/`; `/dav/{path}` takes every WebDAV method (`OPTIONS PROPFIND PROPPATCH REPORT MKCOL MKCALENDAR GET HEAD PUT DELETE MOVE`). The router is registered before the SPA catch-all.
- **Auth:** Basic, where the password (a `caldav`-scoped API token) alone identifies the person; the user name is a label. Failure is a `401` with `WWW-Authenticate: Basic realm="Calendar"` after a short fixed delay. Cookies and normal API tokens are never accepted here.
- **Forwarding** (`httpx`): bodies are read whole, up to 10 MB, because Radicale's server doesn't take chunked uploads. An allow-list of headers passes both ways (`Depth`, `If-Match`, `If-None-Match`, `Destination`, `Content-Type`, `ETag`, `DAV` and a few more), plus the client's `Host`, which Radicale compares with a MOVE's `Destination`. It sets `X-Remote-User` and `X-Script-Name: /dav`. Paths outside the caller's folder are refused (except `/dav/` itself, for discovery), as are MOVE/COPY destinations outside it, even though Radicale's rights do the same.
- **Setup:** Settings → Connections → Calendar → Add to iPhone creates a calendar password, shows the server, username and password once, and offers a `.mobileconfig` (`com.apple.caldav.account`, unsigned so iOS says "Unverified") from a 5-minute in-memory link. Each person's profile has the same identifier, so a new one replaces the old.

## Events API (`calendars/events.py`, `api/calendar_event_routes.py`) — phase 2

- Plain CalDAV requests as the person; no `caldav` library (it needs lxml, heavy on the Pi). `icalendar` builds and reads events; `recurring-ical-events` expands repeats. A listing asks Radicale for the window (`calendar-query` with `time-range`) and expands only that (max 400 days).
- **Times** are local, in the home profile's zone: `YYYY-MM-DD` for all-day, `YYYY-MM-DDTHH:MM` otherwise. Stored with `TZID` and a `VTIMEZONE`. An all-day `end` is its last day (iCalendar's `DTEND` is the day after).
- **Ids** are UIDs. One occurrence of a repeating event is `UID` + `occurrence` (its original start): changing it writes a `RECURRENCE-ID` override, deleting it adds an `EXDATE`, and an occurrence the rule never produces is refused.
- **Updates** send `If-Match`; on `412` the change is redone once on a fresh read. Moving calendars writes the new file, then deletes the old.
- **Alerts** are `VALARM`s, so phones alert by themselves. An all-day event's alert is at 9:00 on the day, or whole days before.

| Route | Who |
|---|---|
| `GET /api/calendar/calendars` | reader |
| `GET /api/calendar/events?start=&end=&days=&calendar=&q=` | reader; default today + 7 days |
| `POST /api/calendar/events` | adder; `repeat` is an RRULE, `alerts` minutes before |
| `PATCH /api/calendar/events/{uid}` | reader; `occurrence` for one; null fields stay; `repeat: "NONE"` stops repeating |
| `DELETE /api/calendar/events/{uid}?scope=this\|all&occurrence=` | reader |
| `GET /api/calendar/birthdays?days=` | reader |
| `PUT /api/calendar/birthdays` | adder (an API token can't change notes) |
| `POST /api/calendar/birthdays/import` | adder |

**Reader:** the browser session, or the assistant with that person's `calendar_access` on. **Adder:** also an API token, which can't read anything back.

## Assistant (`services/agent/tools/calendar_api.py`)

Offered only while `calendar_access` is on (read for every message).

| Tool | Args |
|---|---|
| `cal_list` | `start`, `end`, `calendar`, `query` (all nullable) |
| `cal_add` | `title`, `start`, `all_day`; nullable `end`, `calendar`, `repeat`, `location`, `notes`, `alert_min` |
| `cal_update` | `id`, nullable `occurrence`, then every `cal_add` field nullable (`alert_min: -1` removes alerts) |
| `cal_delete` | `id`, nullable `occurrence`, `scope` (`this` \| `all`); asks before deleting a whole series |
| `cal_birthday` | `name`, `date` (`MM-DD`), nullable `year`, nullable `notes` (null = unchanged) |

The prompt gets one line of today's events, times and titles only (`GatewayClient.calendar_today`). API-token chats get `cal_add` and `cal_birthday` only, no today line (`TOKEN_HIDDEN_TOOLS`); routine "ask the agent" runs get `cal_list` only (`ROUTINE_RUN_EXCLUDED_TOOLS`).

## Birthdays (`calendars/birthdays.py`) — phase 3

- Yearly all-day events in `birthdays`, titled "<name>’s birthday". The `UID` is `BDAY-` + a hash of the name, so adding someone again updates them. `DTSTART` is last year's date, so this year's always shows. 29 February repeats on the last day of February.
- A known birth year goes in `X-SHOS-BIRTH-YEAR` (listings add `turns`); 1604 (iOS's year-less date) or any year from this year on means unknown.
- Notes hold gift ideas; `cal_birthday`'s `notes` replace them. New birthdays alert a week before and on the day, at 9:00.
- The Contacts import ([iphone-shortcuts.md](iphone-shortcuts.md), section 7) adds and updates, never deletes, never touches existing notes or alerts; at most 2,000 people per run. If the Birthdays calendar was deleted on a phone, adding a birthday recreates it.

## Routines (`scheduler/calendar_watch.py`) — phase 4

- **Trigger** `calendar`: `{edge: "start" | "end", offset_min: -1440…1440, calendar: id or name | null, match: title text | null, all_day: "exclude" (default) | "include" | "only"}`. All-day events start at local midnight. The engine keeps each owner's events from 2 h ago to 48 h ahead, for owners with a calendar trigger, reread every 2 minutes and at once on hub writes. Each tick fires what came due since the last one; a run is recorded under its fire time, so it never repeats, and a restart looks back 2 h (late within grace, else `missed`). An event added on a phone under 2 minutes before its fire time can be missed; the editor says so.
- **Condition** `calendar`: `{when: "now" | "today" | "tomorrow", has: bool, calendar, match, all_day: "include" (default) | "exclude" | "only"}`. Covers "day off" (`match: "day off", when: today, has: false`), "busy now", "nothing tomorrow" and "a birthday today".
- **Condition** `holiday`: `{when: "today" | "tomorrow", is_holiday: bool, country: "US", subdiv: "NY" | null}`, from the offline `holidays` package, validated against its country and region lists.
- **Placeholder** `{calendar:birthdays}` in a notify step: whose birthday it is today, from the owner's `birthdays` calendar ("Mom (57) and Dad"; "nobody" if none). Owner-only like `{health:…}`: the step must go to the owner, and the run history keeps it unfilled. With a time trigger and a "birthday today" condition it makes the morning birthday notification.
- The editor offers the calendar parts only while the owner's calendar is on (holiday always). Only the owner may add or change them (`_check_health_owner` in `api/routine_routes.py`). Runs keep only the event's start time.

## Later

- **Calendar tab:** an agenda list first, perhaps a "Today" strip on Home.
- **Household calendar:** check Radicale 3.9's `[sharing]` first, else one `household` collection linked into each allowed person's folder by the gateway. Either way it needs `from_file` rights instead of `owner_only` and a `calendar` member permission in `core/access.py`. Decide whether it's wanted first.
- **Read-only feeds:** a secret ICS URL (e.g. Google, for invites arriving by Gmail), encrypted in `user_secrets`, polled every 15 min, visible to the assistant and routines, never written.
- **CardDAV contacts** on Radicale would replace iCloud contacts and the Birthdays import. Only if leaving iCloud contacts is a goal.
- **Download my calendar:** a zip of the `.ics` files, like the health export.

## Things to know

- iOS fetches CalDAV on a schedule (Settings → Calendar → Accounts → Fetch), not by push: hub edits reach the phone at the next fetch or when Calendar opens.
- Away from home it needs Tailscale on, like the app; offline edits queue on the phone.
- Some CalDAV clients are picky about redirects, the `/dav` prefix and `401`s. Only iOS Calendar has been tested.
