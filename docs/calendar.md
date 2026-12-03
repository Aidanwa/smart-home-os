# Calendar: design plan

Status: **phase 1 deployed** (2026-12-03; not yet tried with a real iPhone). Phases 2–4 are still plans. Day-to-day reference: CLAUDE.md, "Calendar".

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
- Settings → Account → API tokens lists them with a "Calendar" label.

### Turning it on (per person, off by default, like health)

A new table **`calendar_profiles`**: `user_id` (primary key, FK, `ON DELETE CASCADE`), `enabled`, `created_at`.

**Settings → Account → Calendar** (browser session only):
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

### Gateway client (`calendars/client.py`)

The package is `calendars`: a top-level `calendar` package would shadow the standard library's `calendar` module. Phase 1 already has `calendars/radicale.py` (raw requests as a person, setting up and deleting folders).

- Uses the `caldav` library against `RADICALE_URL` with `X-Remote-User` set to the user, so Radicale's rights apply to the hub's own calls too.
- Uses `icalendar` to build and read events, and `recurring-ical-events` to expand repeats. Only a window is ever expanded (at most 400 days), never "all occurrences".
- New dependencies: `uv add caldav icalendar recurring-ical-events --package gateway`.
- **Times:** each event keeps its own `TZID`. The API speaks local ISO times in the home profile's time zone. All-day events are `DATE` values, never midnight.
- **Updates** send `If-Match: <etag>`. On `412` (changed on the phone meanwhile), the client re-reads, re-applies the change and tries once more.
- **Event ids** are the iCalendar `UID`. One occurrence of a repeating event is `UID` + `RECURRENCE-ID`.

### Routes (`api/calendar_routes.py`)

| Route | Who |
|---|---|
| `GET /api/calendar/calendars` | own calendars |
| `GET /api/calendar/events?start=&end=&calendar=&q=` | own events, occurrences in the window |
| `POST /api/calendar/events` | own; `repeat` is an RRULE string, checked by `icalendar` |
| `PATCH /api/calendar/events/{uid}?occurrence=` | only the non-null fields change |
| `DELETE /api/calendar/events/{uid}?scope=this\|all&occurrence=` | |
| `GET/PUT /api/calendar/enabled`, `POST /api/calendar/phones` (built in phase 1) | browser only |

- **Reads** need the browser session or the assistant (when allowed, below).
- **API tokens** can only **add** events, as with health's `POST /samples`. That's enough for a Shortcut.
- **Privacy:** every query is for the logged-in user, no route takes a user id, and admins get nothing extra. Never log titles, locations or notes.

### Assistant

- **Switch:** `agent_settings.calendar_access`, off by default, shown in Settings → Agent only while calendar is on. Add it to `BROWSER_ONLY_AGENT_SETTINGS`. Event text goes to OpenAI, so it's opt-in per person.
- **Tools:** four tools in `tools/schema.py` and `TOOL_REGISTRY`, offered only when the switch is on (the same check as `health_access` in `provider_factory.py`).

| Tool | Args (strict; nullable ones listed as required) |
|---|---|
| `cal_list` | `start`, `end`, `calendar` \| null, `query` \| null |
| `cal_add` | `title`, `start`, `end` \| null, `all_day`, `calendar` \| null, `repeat` \| null, `location` \| null, `notes` \| null, `alert_min` \| null |
| `cal_update` | `id`, `occurrence` \| null, then every `cal_add` field as nullable |
| `cal_delete` | `id`, `occurrence` \| null, `scope` (`this` \| `all`) |

- **Prompt hints:** the system prompt gets one line, today's events as times and titles, or "nothing today". It also gets the local time zone. Descriptions stay short. One prompt rule: confirm before deleting a whole repeating series.
- **API-token chats** (Siri through the hub Shortcut) get `cal_add` only, matching how health keeps reads away from tokens. Revisit if "what's on today" from Siri is missed. The iPhone's own Siri can read the calendar natively anyway.
- **Routine "ask the agent" runs** get `cal_list` only.

## Phase 3: Birthdays

- **Storage:** yearly all-day events (`RRULE:FREQ=YEARLY`) in the "Birthdays" calendar.
  - Known birth year: `DTSTART` is the birth date, so the age can be worked out.
  - Unknown year: `DTSTART` is this year, and `X-SHOS-NO-YEAR:1` is set.
  - Gift ideas and notes go in `DESCRIPTION`. "Remember Sam wants a Kindle" → `cal_update` appends to Sam's notes.
- **Reminders are `VALARM`s, so the iPhone alerts by itself**, even if the hub is down. New birthdays get default alerts (a week before, and 9:00 on the day), which you can change per person. The hub doesn't send its own pushes for them.
- **Contacts import:** an iPhone Shortcut ("Find Contacts where Birthday is not empty", then `POST /api/calendar/birthdays/import` with a list of name and date) adds or updates events.
  - The `UID` is derived from the contact's name, so running it again updates rather than duplicates.
  - It never deletes. That needs an API-token write route (allowed, add-only).
  - Document it in [iphone-shortcuts.md](iphone-shortcuts.md).
- **Assistant:** "whose birthday is next?" is just `cal_list` on the Birthdays calendar.
- **Optional house touch:** a routine condition "a Birthdays event today" plus a colour on a lamp. This comes free with phase 4.

## Phase 4: Routines

- **Trigger** `calendar`:
  - Fields: `{calendar: id | null (any of the owner's), match: text | null (in the title), edge: "start" | "end", offset_min: -1440…1440, all_day: "include" | "exclude" | "only"}`.
  - It fires once per occurrence, keyed by `UID` + occurrence + edge, so restarts don't repeat it.
- **Condition** `calendar`:
  - Fields: `{calendar, match, when: "now" | "today" | "tomorrow", has: true | false}`.
  - This covers "day off" (`match: "Day off", when: today, has: true`), "busy now", "nothing early tomorrow" (combined with a time window) and "a birthday today".
- **Schema:** `scheduler/schema.py` and `components/routines/types.ts` both get these, kept in sync.
- **Access:** only the owner's own calendars. The runner re-checks that the owner still has calendar on, the same as health conditions. Skip reasons never include event text, because admins can see every routine's runs.
- **Upcoming cache:** a poller (only where the scheduler holds its lock) builds an in-memory list of occurrences for the next 48 h, for owners whose routines use calendar triggers or conditions.
  - Every minute it checks each calendar's `getctag` (one small request) and re-reads only the calendars that changed.
  - Writes through the hub refresh it at once.
  - Events added on the phone show up within a minute, so a trigger set less than a minute ahead can be missed. The editor says so.
- **Editor:** calendar trigger and condition pickers, offered only to people with calendar on.

## Later

- **Household calendar:** Radicale 3.9 added a `[sharing]` section; check whether it fits before falling back to the older approach (one `household` collection plus a link to it in each allowed person's folder, managed by the gateway). Either way it needs `from_file` rights instead of `owner_only`, and a new `calendar` member permission in `core/access.py`. Decide whether it's wanted before building it.
- **Read-only feeds:** a secret ICS URL (for example Google, for invites that arrive by Gmail), stored encrypted in `user_secrets`, polled every 15 min. It would be visible to the assistant and routines but never written. This is the one piece that touches a cloud service, and it's optional.
- **Public holidays offline:** the `holidays` Python package with the home profile's country, as a `holiday` condition. No network needed.
- **In the app:** an agenda strip on Home ("Today: 3 events, Sam's birthday"), then a Calendar tab with an agenda list first.
- **Contacts on Radicale (CardDAV):** this would replace the iCloud contacts, so the Birthdays import would no longer be needed. It's a bigger move; only do it if leaving iCloud contacts is a goal.
- **Download my calendar:** a zip of the `.ics` files, like the health export.

## Risks and open questions

- **Pass-through correctness:** some CalDAV clients are picky about redirects, the `/dav` prefix and `401` handling. Test with iOS Calendar first, then macOS if it's used.
- **iOS sync interval:** CalDAV accounts on iOS fetch on a schedule (Settings → Calendar → Accounts → Fetch), not by push. Edits made in the hub reach the phone at the next fetch or when the Calendar app is opened.
- **Away from home:** this needs Tailscale on, like the app. Edits made offline queue on the phone.
- **Radicale upgrades:** the storage format is stable within 3.x. Pin the version and read the changelog before bumping it.
