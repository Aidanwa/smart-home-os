# Calendar: design plan

Status: **phases 1–4 built** (2026-12-03). Still open: a Calendar tab and the household calendar (see Later). Day-to-day reference: CLAUDE.md, "Calendar".

## Goals

- **A calendar that doesn't depend on a cloud service.** It's hosted on the Pi, and the iPhone's own Calendar app is the main way to use it, two-way, including Siri and offline.
- **The hub can read and write it**, for the assistant ("what's on Thursday", "add the dentist"), routines (event triggers, "day off" conditions) and birthdays.
- **Birthdays** with gift notes and reminders, which are the first real use.
- **Lightweight:** one small container, a few MB of files, almost no SD card writes.

Out of scope: two-way sync with Google or iCloud, receiving invites (they go to the email provider's calendar; see "Later"), and a full calendar editor in the web app.

## Architecture

```
iPhone Calendar ──CalDAV over HTTPS──► gateway :8000 /dav/* ──http──► radicale :5232 (no published port)
                                         │ authenticates (Basic, calendar password)
                                         │ sets X-Remote-User
Agent cal_* tools ──► gateway /api/calendar/* ──CalDAV (caldav lib)──► radicale
Scheduler (triggers, conditions) ─────────────────────────────────────► radicale
```

**[Radicale](https://radicale.org)** is a small Python CalDAV/CardDAV server that stores each calendar as a folder of `.ics` files. It runs as a compose service, built from a pinned version (like `scale/`).

**Why the gateway sits in front, rather than Radicale having its own port:**
- **One address and certificate.** It's the same address and Tailscale certificate as the app, so there's no second TLS setup or published port. It works wherever the app works.
- **The hub manages logins.** Calendar passwords are hub tokens, so they're created, listed and revoked in Settings, with no `htpasswd` file to maintain over SSH.
- **One place for access checks.** Radicale trusts the user name the gateway passes it (`auth.type = http_x_remote_user`). The gateway decides who that is, for phones and for its own calls alike.
- **Trade-off:** while the gateway restarts, phones can't sync for ~40 s. They keep their local copy and retry, so this is harmless.

Radicale trusts `X-Remote-User`, so only the gateway may reach it. It goes on its own network (`calendar_net`) that only the gateway and Radicale join, not the agent.

## Phase 1: Radicale and the iPhone

### Compose service

A new top-level folder `radicale/`, outside `services/` like `scale/`, containing:
- **`Dockerfile`:** `python:3.12-alpine`, then `pip install --require-hashes -r requirements.txt` (`radicale==3.9.2`, all pure Python). The entrypoint fixes the data folder's owner once, then runs Radicale as a non-root user.
- **`config`:**
  - `[server] hosts = 0.0.0.0:5232`
  - `[auth] type = http_x_remote_user`
  - `[rights] type = owner_only`: each user reads and writes only their own folder.
  - `[storage] filesystem_folder = /data/collections`, and `predefined_collections` makes `personal` and `birthdays` the first time a person connects.
  - `[web] type = none` (no web UI)
  - `[logging] level = warning`: Radicale logs paths and UIDs, never event text, but keep it quiet anyway.

```yaml
radicale:
  build: { context: ., dockerfile: ./radicale/Dockerfile }
  container_name: home_radicale
  restart: unless-stopped
  volumes:
    - ./volumes/radicale:/data
  networks: [calendar_net]          # internal network, not smarthome_net: the agent mustn't reach it
  deploy: { resources: { limits: { memory: 128M } } }
  logging: { driver: json-file, options: { max-size: "5m", max-file: "2" } }
```

`calendar_net` is `internal: true` (no way out). The gateway also joins it, and compose sets its `RADICALE_URL=http://radicale:5232` (noted in [.env.example](../.env.example)).

The Radicale user name is the hub user's **id** (a UUID), not their username. Renaming an account then doesn't move their calendars, and usernames don't appear in paths.

### Gateway: the `/dav` pass-through (`api/dav_routes.py`)

- **Routes:** `/.well-known/caldav` → `301 /dav/`, and `/dav/{path:path}` for every WebDAV method (`OPTIONS PROPFIND PROPPATCH REPORT MKCOL MKCALENDAR GET HEAD PUT DELETE MOVE`).
  - The router goes before the SPA catch-all, and `/dav` must not fall through to `index.html`.
- **Auth:** Basic, with password = a **calendar password**. The password alone identifies the person; the user name is only a label, so renaming an account doesn't break a phone.
  - The gateway looks up the password, checks the account is active, and checks the person has calendar turned on.
  - On failure it returns `401` with `WWW-Authenticate: Basic realm="Calendar"`, after a short fixed delay so passwords can't be guessed quickly.
  - It never accepts the cookie or a normal API token here.
- **Forwarding:** done with `httpx`. Bodies are read whole, up to 10 MB (Radicale's limit for one event), because Radicale's built-in server doesn't take chunked uploads.
  - It passes an allow-list of headers both ways (`Depth`, `If-Match`, `If-None-Match`, `Destination`, `Content-Type`, `ETag`, `DAV` and a few more), and the client's `Host`, which Radicale compares with a MOVE's `Destination`.
  - It sets `X-Remote-User: <user id>` and `X-Script-Name: /dav`. It never forwards a client's own `X-Remote-User`.
  - The path goes through still percent-encoded, minus `/dav`.
  - A request outside the caller's own folder is refused (`/dav/` itself is allowed for discovery), and so is a MOVE or COPY to outside it. Radicale's rights already do this; checking here too means a config mistake doesn't open the calendars up.
- **Logging:** never bodies or event text. The access log shows paths, which hold only user ids and event ids.

### Calendar passwords

Add a `scope` column to `api_tokens` (`null` = full API access as today, `"caldav"` = calendar only), so calendar passwords reuse the existing hashing, prefix display and revoking.
- `core/api_tokens.resolve()` returns the scope.
- `get_current_user` refuses `caldav` tokens, and `/dav` accepts only `caldav` tokens. Each one is useless in the other's place.
- Settings → Connections → API tokens lists them as "Calendar password".

### Turning it on (per person, off by default, like health)

A new table **`calendar_profiles`**: `user_id` (primary key, FK, `ON DELETE CASCADE`), `enabled`, `created_at`.

**Settings → Connections → Calendar** (browser session only):
- **Turn on:** one request to Radicale as the person, which creates their folder with "Personal" and "Birthdays" (`predefined_collections`). If Radicale doesn't answer, it stays off (503).
- **Add to iPhone** (`POST /api/calendar/phones`):
  1. Creates a calendar password and shows the server (`https://<pi-host>.<tailnet>.ts.net:8000/dav/`, from `TLS_HOST` so it matches the certificate), the username and the password, once.
  2. Also gives a one-time link (`/api/calendar/profile/<code>`) to a **configuration profile** (`.mobileconfig`, payload `com.apple.caldav.account`) with those details. Opened in Safari, it sets up the account in a couple of taps. It's unsigned, so iOS shows "Unverified"; that's fine. Each person's profile has the same identifier, so a new one replaces the old.
  3. The password is in the file, so the file is only kept in memory, for 5 minutes. It can be opened more than once in that time, because iOS installs profiles only from Safari itself: from the home-screen app the button uses `x-safari-https://` (iOS 17+), and an earlier try in the app's in-app browser (a blank page) would otherwise have used it up. The link needs no login (the code is the secret), because Safari may not have the app's cookie.
- **Turn off:** `/dav` and the API refuse that person, and the agent gets no `cal_*` tools. Their files are kept, like health.
- **Account deleted:** the gateway deletes their Radicale folder, and their tokens cascade.

### Backups

- [deploy/pi/smarthome-backup.sh](../deploy/pi/smarthome-backup.sh) adds `volumes/radicale` to the nightly bundle. It's a few hundred small files, so it can go in the tarball, unlike the photos.
- The PC pull picks it up unchanged.
- Restoring means copying the folder back while the container is stopped (add this to docs/raspberry-pi.md).

### Migration

Adds `calendar_profiles` and `api_tokens.scope`. Follow the CLAUDE.md migration steps (needs Aidan's OK on the Pi).

**Done when:** the iPhone adds the account from the profile, an event made on the phone appears as an `.ics` file on the Pi, an event made on the Pi's side appears on the phone, and a revoked password stops syncing.

## Phase 2: Gateway calendar API and assistant tools

Built 2026-12-03.

### Gateway (`calendars/events.py`)

- Talks to Radicale with plain CalDAV requests as the person (`calendars/radicale.py`, `X-Remote-User`), so Radicale's rights apply to the hub's own calls too. No `caldav` library: it pulls in lxml, which is heavy for the Pi.
- `icalendar` builds and reads events, and `recurring-ical-events` expands repeats. A listing asks Radicale for the events in the window (`calendar-query` with a `time-range`), then expands only that window (at most 400 days).
- The package is `calendars`: a top-level `calendar` package would shadow the standard library's `calendar` module.
- **Times:** the API speaks local times in the home profile's time zone: `YYYY-MM-DD` for all-day events, `YYYY-MM-DDTHH:MM` otherwise. Events are stored with a `TZID` and a `VTIMEZONE`. An all-day event's `end` in the API is its last day (iCalendar's `DTEND` is the day after).
- **Event ids** are the iCalendar `UID`, found with a `UID` text-match. One occurrence of a repeating event is `UID` + `occurrence` (its original start). Changing one occurrence writes an override (`RECURRENCE-ID`). Deleting one adds an `EXDATE`. An occurrence the rule never produces is refused, so a typo can't add a stray copy.
- **Updates** send `If-Match: <etag>`. On `412` (changed on a phone meanwhile), it re-reads, redoes the change and tries once more. Moving to another calendar writes the new file, then deletes the old one.
- **Alerts** are `VALARM`s, so the phone gives them itself. For an all-day event, an alert goes off at 9:00 on the day, or whole days before.

### Routes (`api/calendar_event_routes.py`)

| Route | Who |
|---|---|
| `GET /api/calendar/calendars` | reader |
| `GET /api/calendar/events?start=&end=&days=&calendar=&q=` | reader; default today and the next 7 days |
| `POST /api/calendar/events` | adder; `repeat` is an RRULE, `alerts` minutes before |
| `PATCH /api/calendar/events/{uid}` | reader; `occurrence` for one occurrence; null fields stay; `repeat: "NONE"` stops repeating |
| `DELETE /api/calendar/events/{uid}?scope=this\|all&occurrence=` | reader |
| `GET /api/calendar/birthdays?days=` | reader |
| `PUT /api/calendar/birthdays` | adder (an API token can't change notes) |
| `POST /api/calendar/birthdays/import` | adder |

- **Reader:** the browser session, or the assistant when that person turned on `agent_settings.calendar_access` (Settings → Agent, shown only while calendar is on; browser-only, in `BROWSER_ONLY_AGENT_SETTINGS`).
- **Adder:** also an API token, which can't read anything back, like health's `POST /samples`.
- Everything needs calendar on for that person. Every query is for the logged-in user, no route takes a user id, and admins get nothing extra. Never log titles, places or notes.

### Assistant (`services/agent/tools/calendar_api.py`)

Five tools, offered only while `calendar_access` is on (`core/provider_factory.calendar_access`, read for every message):

| Tool | Args |
|---|---|
| `cal_list` | `start`, `end`, `calendar`, `query` (all nullable) |
| `cal_add` | `title`, `start`, `all_day`, then nullable `end`, `calendar`, `repeat`, `location`, `notes`, `alert_min` |
| `cal_update` | `id`, nullable `occurrence`, then every `cal_add` field as nullable (`alert_min: -1` removes alerts) |
| `cal_delete` | `id`, `occurrence` (nullable), `scope` (`this` \| `all`) |
| `cal_birthday` | `name`, `date` (`MM-DD`), `year` (nullable), `notes` (nullable: unchanged) |

- **Prompt:** the system prompt gets one line of today's events, as times and titles only (`GatewayClient.calendar_today`). Everything else comes through `cal_list`. `cal_delete`'s description asks the model to confirm before deleting a whole repeating series.
- **Token cost:** the five schemas add about 1,000 tokens to each message while calendar access is on.
- **API-token chats** (Siri through the hub Shortcut) get `cal_add` and `cal_birthday` only, and no today line (`TOKEN_HIDDEN_TOOLS`). The iPhone's own Siri reads the calendar natively anyway.
- **Routine "ask the agent" runs** get `cal_list` only (`ROUTINE_RUN_EXCLUDED_TOOLS`).

## Phase 3: Birthdays (`calendars/birthdays.py`)

Built 2026-12-03.

- **Storage:** yearly all-day events in the Birthdays calendar, titled "<name>’s birthday".
  - Each one's `UID` comes from the name (`BDAY-` + a hash), so adding someone again, by the assistant or by the Contacts import, updates them instead of making a copy.
  - `DTSTART` is last year's date, so this year's birthday always shows.
  - A known birth year goes in `X-SHOS-BIRTH-YEAR`, and listings then add `turns`. iOS's year-less 1604, and any year from this year on (Shortcuts may fill in the current year), count as unknown.
  - 29 February repeats on the last day of February (`BYMONTH=2;BYMONTHDAY=-1`), so it isn't skipped in other years.
- **Notes** hold gift ideas: `cal_birthday`'s `notes` replace them, and the assistant reads them first with `cal_list`.
- **Reminders are `VALARM`s, so the iPhone alerts by itself**, even if the hub is down. New birthdays get a week before and the day, both at 9:00. They can be changed in the Calendar app.
- **Contacts import:** an iPhone Shortcut ([iphone-shortcuts.md](iphone-shortcuts.md), section 7) sends every contact's name and birthday to `POST /api/calendar/birthdays/import`. It adds and updates, never deletes, and never touches notes or reminders already there. It handles at most 2,000 people per run.
- If the Birthdays calendar was deleted on a phone, adding a birthday makes it again (`MKCALENDAR`).
- **Optional house touch:** a routine condition "a Birthdays event today" plus a colour on a lamp. This comes with phase 4.

## Phase 4: Routines

Built 2026-12-03.

- **Trigger** `calendar` (`scheduler/schema.py` CalendarTrigger):
  - Fields: `{edge: "start" | "end", offset_min: -1440…1440, calendar: id or name | null (any of the owner's), match: text in the title | null, all_day: "exclude" (default) | "include" | "only"}`. All-day events start at local midnight.
  - The engine (`scheduler/calendar_watch.py`, `Scheduler._calendar_tick`) keeps each owner's events from 2 hours ago to 48 hours ahead in memory, for owners who have a calendar trigger. It reads them again every 2 minutes, and at once when the hub writes to that calendar (`Scheduler.calendar_changed`).
  - Each tick fires the occurrences whose time came since the last tick. A run is recorded under its fire time, so it never repeats. After a restart, it looks back 2 hours, like the time triggers' catch-up: late within grace, else `missed`.
  - An event added on a phone less than 2 minutes before its fire time can be missed. The editor says so.
- **Condition** `calendar`:
  - Fields: `{when: "now" | "today" | "tomorrow", has: bool, calendar, match, all_day: "include" (default) | "exclude" | "only"}`.
  - This covers "day off" (`match: "day off", when: today, has: false` on a wake-up), "busy now", "nothing tomorrow" and "a birthday today" (`calendar: "birthdays"`).
- **Condition** `holiday`: `{when: "today" | "tomorrow", is_holiday: bool, country: "US", subdiv: "NY" | null}`, from the offline `holidays` package, validated against its country and region lists.
- **Schema:** `scheduler/schema.py` and `components/routines/types.ts` both have these. The editor offers the calendar ones only while the calendar is on, and holiday always.
- **Access:** only the owner's own calendar. Only the owner may add or change calendar triggers and conditions (`_check_health_owner` in `api/routine_routes.py`), and new ones need the owner's calendar on. Skip reasons and run details never include event text, because admins can see every routine's runs: runs keep only the event's start time.

## Later

- **Household calendar:** Radicale 3.9 added a `[sharing]` section; check whether it fits before falling back to the older approach (one `household` collection plus a link to it in each allowed person's folder, managed by the gateway). Either way it needs `from_file` rights instead of `owner_only`, and a new `calendar` member permission in `core/access.py`. Decide whether it's wanted before building it.
- **Read-only feeds:** a secret ICS URL (for example Google, for invites that arrive by Gmail), stored encrypted in `user_secrets`, polled every 15 min. It would be visible to the assistant and routines but never written. This is the one piece that touches a cloud service, and it's optional.
- **In the app:** a Calendar tab with an agenda list first, and perhaps an agenda strip on Home ("Today: 3 events, Sam's birthday").
- **Contacts on Radicale (CardDAV):** this would replace the iCloud contacts, so the Birthdays import would no longer be needed. It's a bigger move; only do it if leaving iCloud contacts is a goal.
- **Download my calendar:** a zip of the `.ics` files, like the health export.

## Risks and open questions

- **Pass-through correctness:** some CalDAV clients are picky about redirects, the `/dav` prefix and `401` handling. Test with iOS Calendar first, then macOS if it's used.
- **iOS sync interval:** CalDAV accounts on iOS fetch on a schedule (Settings → Calendar → Accounts → Fetch), not by push. Edits made in the hub reach the phone at the next fetch or when the Calendar app is opened.
- **Away from home:** this needs Tailscale on, like the app. Edits made offline queue on the phone.
- **Radicale upgrades:** the storage format is stable within 3.x. Pin the version and read the changelog before bumping it.
