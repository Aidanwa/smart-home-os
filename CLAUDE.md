# smart-home-os — notes for Claude

Self-hosted smart home: Zigbee devices via Zigbee2MQTT, an LLM agent that controls them, a React dashboard, plus per-person health and calendar. Solo project, developed on Windows (PowerShell / Git Bash).

## Topology

The repo is public. Host-specific values are placeholders (`<pi-host>`, `<tailnet>`, `<pc-host>`, `<user>`, `<mqtt-user>`, `<pc-backup-dir>`); real values are in git-ignored `CLAUDE.local.md`. Never commit hostnames, usernames, local paths or credentials. Secrets go in `.env` or `user_secrets`.

```
Browser / Shortcuts / iPhone Calendar ──HTTPS (Tailscale)──► gateway :8000 (FastAPI + SPA + scheduler + curves + history + health)
   gateway ── /api/agent/* proxied (http/ws), /internal/* from the scheduler ──► agent :8001 (LLM loop; calls back into gateway REST as the user)
   gateway ──► postgres (everything durable)   ──► redis (digital twin + caches)   ──► radicale :5232 (CalDAV, calendar_net only)
   gateway, scale ──MQTT──► Mosquitto :1884 ◄── Zigbee2MQTT   (both host systemd services, not in compose)
```

- **Production** is a Pi 4 (4 GB, SD card, Debian 12) at `<pi-host>.<tailnet>.ts.net`, repo in `~/smart-home-os`, SSH `ssh smarthome-pi`. The PC doesn't run the stack. The Pi also runs Pi-hole, Tailscale, and Spotify Soloist ("Bedroom Speakers", its own project in `~/soloist`; the app sees only a Spotify device).
- Keep it lightweight: agent 1 GB limit, Whisper `tiny.en` int8 on CPU, a small DB pool. No heavy dependencies without reason.
- Only the gateway publishes a port. Compose reaches the broker at `host.docker.internal:1884`. `TLS_HOST` in `.env` picks the cert; `CONTAINER_DNS` is the containers' first DNS server (private, never in tracked files; docs/raspberry-pi.md, "Container DNS").
- Pi setup, backups, restore and cron scripts: [docs/raspberry-pi.md](docs/raspberry-pi.md) and [deploy/pi/](deploy/pi/) (edit there, re-`install` on the Pi). Day-to-day commands: [docs/runningstuff.md](docs/runningstuff.md).

## Repo layout

- uv workspace (Python 3.12): root `pyproject.toml`/`uv.lock`, members `services/gateway`, `services/agent`, `shared` (SQLAlchemy models, async session, Fernet helpers, Alembic). `services/database` is vestigial; the schema comes only from Alembic.
- Frontend: `services/gateway/frontend`.
- `scale/` (smart scale Bluetooth → MQTT, compose profile `scale`) and `radicale/` (CalDAV server) sit outside `services/` so they aren't workspace members; each pins its packages in its own `requirements.txt` (see their READMEs).
- [docs/todo.md](docs/todo.md) is the one list of open work. Remove items when done; never re-propose anything under "Decided against".

## Running and deploying

No hot reload; Docker is the loop. Deploy: push from the PC, then on the Pi `cd ~/smart-home-os && git pull && docker compose up -d --build gateway`.
- **Big SD card writes make Zigbee drop out** for seconds up to ~5 minutes: a build, `docker load`, even copying a 200 MB file (docs/raspberry-pi.md, "Zigbee2MQTT and the SD card"). Warn Aidan before a build, and check `systemctl show zigbee2mqtt -p NRestarts` before and after.
- Build one service at a time (parallel builds time out). `up -d --build agent` also builds the gateway, so use `docker compose build agent && docker compose up -d --no-deps agent`. Agent changes: deploy the agent first, then the gateway.
- If only code or the frontend changed (not `uv.lock`, a `pyproject.toml` or a Dockerfile), skip the full build: `npm run build` on the PC, copy the changed files and `dist` to the Pi, and add them in a one-off `FROM smart-home-os-gateway:prev` + `COPY` build tagged `:latest` (`:prev` is the last full build, so layers don't pile up; include everything changed since it). Pull the repo on the Pi as well.
- Rebuilding the gateway restarts the agent; "agent unreachable" for ~40 s is normal.
- An SSH drop mid-`compose up` can leave a half-renamed container that blocks the next start. Run long deploys detached (`nohup … > /tmp/x.log 2>&1 &`).
- `.env` uses Docker hostnames, so it doesn't work for host processes. [.env.example](.env.example) lists every variable.

**Imports:** `shared` is a namespace package, so the repo root must be on `sys.path` (Dockerfiles set `PYTHONPATH=/app/services/<svc>:/app`). Inside a service, imports are top-level (`from core.mqtt_bus …`). Both services have a package named `api`: never import across services.

**Migrations** (Alembic in `shared/`; Pi migrations need Aidan's OK). Hand-write the revision in `shared/alembic/versions/` after editing `shared/database/models.py`, push, then on the Pi:
1. `docker compose build gateway` (the old container keeps serving).
2. Back up: `docker exec home_postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > ~/home_os_pre_X.sql.gz`.
3. `docker compose run --rm -T --no-deps gateway sh -c "cd /app/shared && uv run --no-sync alembic upgrade head && uv run --no-sync alembic check"` ("No new upgrade operations detected" = migration matches the models).
4. `docker compose up -d gateway`.

Current head: `d2b8f4a6c1e9` (`health_sets.warmup`, applied on the Pi 2026-12-07). Apply a migration before deploying code that needs it (eagerly loaded relations like `Home.residents` break every read, and the scheduler at startup, without their table). `env.py` requires `DATABASE_URL`; Postgres listens only on the Pi's loopback.

**Dependencies:** `uv add <pkg> --package gateway|agent|shared`; `npm install` in the frontend.

## Verifying changes

There are no unit tests.
- Frontend: `npx tsc -b` must pass. `npm run lint` has old errors; don't add new ones.
- Python: `uv run python -m compileall -q services shared`, then rebuild and watch the logs.
- Layout, after deploying frontend changes: `SMARTHOME_HOST=<pi-host>.<tailnet>.ts.net tests/layout/run.sh` ([tests/README.md](tests/README.md)).
- Live checks: `scp` a script to the Pi, `docker cp` it into `home_gateway`, run `docker exec -w /app/services/gateway home_gateway uv run --no-sync python /tmp/x.py`. Mint a short-lived JWT from `shared.security.JWT_SECRET_KEY` and call `https://localhost:8000` with `verify=False`. Print only names and states, never secrets; delete the script afterwards. Name throwaway routines `TEST …` and delete them.
- Anything noisy or that visibly changes lights needs Aidan's OK; prefer re-sending a device's current state. Device changes can fire routines (the bedroom overheads drive the bedside lamp).
- Headless UI: in Rooms View mode a tap on a marker switches a real light. Hit-test with `Konva.stages[0].getIntersection(point)`, only tap `room-bg`, then grep the gateway log for `POST /api/devices`.
- Quoting: PowerShell strips nested quotes in `ssh host '...'`, and quote-heavy heredocs break in the Bash tool. Write scripts to a file first. Don't `pkill -f` over SSH.

## Gateway

- **MQTT bus** ([core/mqtt_bus.py](services/gateway/core/mqtt_bus.py)) keeps Redis:
  - `gateway:digital_twin`: hash **keyed by IEEE**, the last Z2M state plus `friendly_name`/`ieee_address`, `presence_changed_at` when presence/occupancy flips, and `last_motion_at` (the sensor's `last_seen` while it reports presence, so replays don't look like new motion).
  - `gateway:device_exposes` (property metadata for routine pickers; Z2M's `category` groups settings and diagnostics), `gateway:device_settings` ([core/device_settings.py](services/gateway/core/device_settings.py), the drawer's "All settings"/"Details"), `gateway:device_meta` (identity, pairing health, `caps`).
  - `gateway:rooms`: occupancy ([core/rooms.py](services/gateway/core/rooms.py)); occupied while any presence/motion sensor placed in the room says so, `null` = no sensor.
  - `gateway:presence` / `gateway:presence_household`: home/away per person ([core/presence.py](services/gateway/core/presence.py)) from iPhone Arrive/Leave Shortcuts (`POST /api/presence/me`). Only people who have reported count towards anyone/everyone; repeats of the current state are ignored.
  - The listen loop must catch per-message exceptions: an uncaught one kills the listener and the twin goes silently stale.
- **IDs:** the API and frontend use IEEE; Z2M topics use `friendly_name`. Endpoints accept either and translate via `bus._device_registry` and the twin.
- **Device control** ([core/device_control.py](services/gateway/core/device_control.py)): every device/group command goes through it, never `bus.rpc` directly.
  - A device `/set` resolves on that device's next state publish (any source), serialized per device; 5 s timeout → 504. ON/OFF waits for a report with the requested state (`accept=` skips stale or duplicate reports), resends once, then 502. Brightness, colour and TOGGLE can't be matched. Group `/set` is fire-and-forget.
  - It has a command hook and a payload filter (used by day curves).
- **Light capabilities** ([core/device_caps.py](services/gateway/core/device_caps.py)): colour (`color_xy`/`color_hs`), effects and device options per device, served by `GET /api/devices/capabilities` (`lib/lightCaps.ts`). An unsupported colour/effect is a 422 (API) or a failed step (routines). `color` is `{hex}`, `{x,y}` or `{hue,saturation}`, never with `color_temp`. `effect` is write-only. The only device option offered is the default `transition` (`/api/devices/{id}/options` → `bridge/request/device/options`; read back from `gateway:bridge_info`).
  - Groups show what all members share (`components/groups/GroupExtras.tsx`). `GET/POST /api/groups/{name}/settings` merges members' settings (ranges narrowed) and writes each member. Group `/set` refuses a colour/effect any member lacks.
- **Z2M converters:** fields Z2M's definition leaves out are added with an external converter in [deploy/pi/z2m-converters/](deploy/pi/z2m-converters/), not gateway special cases. The Third Reality night light (3RSNL02043Z) has one: it's a light and a motion sensor (`getDeviceKind` = light, own Home section "Night Lights" via `getDeviceCategory`, card shows last motion, counts towards occupancy).
- **Models:** `DeviceState`/`DeviceSetRequest` in `api/models.py` drop unknown fields; a reading or setting the hand-built UI uses must be added there. `WRITE_ONLY_FIELDS` are sent without waiting.
- **Realtime:** `/api/ws` pushes `device_update | groups_update | device_delete | routine_run | room_update | presence_update | curve_update | ota_result`, some re-dispatched as window events (`onGroupsUpdate`, `onRoutineRun`, `onCurveUpdate`, `onPresenceUpdate`, `onRealtimeReconnect`). Both sockets ping after 25 s of quiet; the client reconnects after 60 s of silence.
- **Auth** (`api/auth.py`, `core/security.py`):
  - Browser: HS256 JWT in the HttpOnly cookie `access_token` (30 days) carrying `sv` (`users.session_version`) and a `jti`. `cookie_user` refuses an older `sv` (raised by a password change, Settings → Account → "Other devices", or an admin reset/disable) or a logged-out `jti` (Redis `gateway:revoked_session:<jti>`). Mint cookies only with `create_access_token(id, user.session_version)`.
  - API tokens (`Authorization: Bearer shos_…`, table `api_tokens`, SHA-256 only, [core/api_tokens.py](services/gateway/core/api_tokens.py)) act as their user for iPhone Shortcuts ([docs/iphone-shortcuts.md](docs/iphone-shortcuts.md)). `get_session_user` (cookie only) guards account changes and token management.
  - A cookie's `src` (`token_source`: `agent`, `token`, or none for the browser) may only *refuse* things. The agent's own `src: "agent"` cookies carry no `sv`, so both `/api/agent` proxies check the browser's cookie first; they swap an API token for a 5-minute `src: "token"` cookie.
  - **Rotating `JWT_SECRET_KEY` invalidates every session and every stored secret** (Fernet key = SHA256 of it), plus the health journal and photos.
- **Access** ([core/access.py](services/gateway/core/access.py)): `users.role` is `admin` (everything) or `member`.
  - Members have four abilities in `users.permissions` (`routines` incl. day curves, `assistant`, `devices` = pair/rename/remove/firmware/groups, `home` = rooms and home profile) and device grants in `user_device_access` (scope `all` / `room:<id>` / `device:<ieee>`, level `view` or `control`; highest wins, ungranted = hidden, a group needs the level on every member).
  - Who's home uses the same table (`presence:all` or `presence:<user id>`, view). Members always see themselves, and the household summary only if they can see every other account. A routine whose owner loses sight of a person it uses is skipped.
  - Enforce it with the gateway dependencies (`get_access`, `require_perm`, `require_admin`, `check_device`/`check_group`); any new route that returns or changes devices needs one. The agent calls the gateway as the user, so it inherits the filter; the agent proxy checks `assistant`.
  - `/api/devices` adds `access` per device for members; `/api/ws` is filtered per connection (`api/realtime.py`), reloaded on an `access_update` broadcast.
  - Members see and edit only their own routines. Saving checks every device/room a routine uses, and the runner rechecks the owner's access before each device, notify and agent step.
  - Accounts: Settings → Admin (`api/admin_routes.py`, browser only). `/api/auth/register` works only while there are no accounts (the first becomes admin). There's always at least one active admin.
- **Residents** (`home_residents`, Settings → Home Profile): who lives here, each optionally linked to an account (`ON DELETE SET NULL`). A linked account is named only to viewers who `can_see_person` it; editors can link only accounts they can see and can't re-link or remove one they can't. `PUT /api/home` without `residents` leaves them alone.
- Fixed API paths must be declared before `/{id}` routes.

## Routines (`services/gateway/scheduler/`)

- `schema.py` is the source of truth for routine JSON (`extra=forbid`); `components/routines/types.ts` mirrors it. Keep both in sync.
- In-memory state is rebuilt from Postgres at startup. Only the process holding a Postgres advisory lock schedules (and runs curves, history, health housekeeping). If startup fails, the gateway still serves. Routine routes call `scheduler.reload(id)`; home profile changes call `reload_all()`.
- **Triggers:** time (optional one-time `date`), sun (needs the home location), device (edge-triggered; the first reading only seeds unless `fire_on_start`; `for_s`, `cooldown_s`, `rearm`), room (device trigger on `room:<id>`), presence (`who`: user id, `anyone`, `everyone`; mapped in `presence.target()`), calendar (see Calendar).
- **Conditions:** AND, plus one level of `any`; checked when a trigger fires, skipped by Run now. Health, calendar and to-do conditions use the owner's own data: only the owner may add or change them, and skip reasons never include values or event text (admins see every run). Holiday uses the offline `holidays` package (`country` + optional `subdiv`).
- **Delete when done** (one-time routines only): deleted with its runs once a scheduled run succeeds (or is skipped by conditions) and no times are left. Failed, partial and missed runs keep it. The agent sets it for reminders.
- **Late fires:** a time/sun fire later than `max(grace, 30 s)` is logged `missed`; missed ones are caught up once at startup.
- **Actions:** device, group, delay, fade (native or stepped), Spotify (via the agent's internal endpoint), run routine (loops refused, max depth 5), ask the agent (max 2 per routine per hour), notify (web push).
- **Push retries** ([core/push.py](services/gateway/core/push.py)): when the push service is unreachable or busy, each device's message waits in Redis (`gateway:push_queue`) and retries for up to 2 h, across restarts; one over 2 minutes late says when it's from. A notify step with any `queued` is `partial`, so an undelivered one-time reminder isn't deleted. The test send never retries.
- **Notify placeholders** ([scheduler/templates.py](services/gateway/scheduler/templates.py)): `{Device.property}`, `{trigger}`, `{room:Name}`, `{time}`, and owner-only `{health:open_tasks|workouts|recap}`, `{calendar:birthdays}` and `{todo:frog|top3|due_today|open}` (today's names, with ages when known; run history keeps them unfilled). Filled when sent, in each recipient's temperature unit. Stored with IEEE/room IDs; `routine_routes.py` shows names and converts typed names back on save. An unreadable value sends as "?" and makes the step partial.
- **Units:** values are device-native: °C, and mired for colour temperature (validated only against 50–1000; each bulb's range comes from its exposes). The UI shows each user's temperature unit (`ui_settings.temperature_unit`, "F" default; `lib/tempUnit.ts`) and warmth as % of each bulb's range (`lib/colorTemp.ts`).

## Day curves (`services/gateway/curves/`)

- Lights follow warmth/brightness points (clock time or sunrise/solar noon/sunset ± minutes), linear in between, wrapping at midnight. `schema.py` is mirrored by `components/routines/curves/types.ts`. Tables `light_curves` and `light_curve_members` (IEEE key: one curve per light, lights only).
- The controller (`app.state.curves`, lock holder only) runs every minute: warmth to every follower, on or off (it sets execute-if-off when a light joins); brightness only to lights that are on; one group command when all members want the same values. Its commands are published directly, so they never count as manual changes.
- `device_control`'s payload filter adds the curve's values to a plain `{"state":"ON"}`; a light that reports off → on gets them resent.
- **Pausing** (until the light reports off; Redis `gateway:curve_paused`): warmth, brightness or colour set through the hub (command hook), a report far from what the curve sent (a remote), or a report in `color_mode` xy/hs.

## History (`services/gateway/history/`)

Records what happens in the house. No UI, read API or assistant access yet (docs/todo.md); check it with SQL. Tables `history_*`.
- `fields.py` (what to record), `calc.py` and `causes.py` do no I/O; `recorder.py` takes reports in, `store.py` writes, `rollup.py` summarises and cleans up.
- **It must never break the house.** Lock holder only; reports are handled in memory, and only background tasks and the deletion endpoint touch the database. It stops before the scheduler, within 5 s.
- **Never log values, movements or tokens.** Database errors quote the values, so log them with `_log_error` (type and place only), never `logger.exception`.
- **Live or replay:** a report is live only if it isn't retained, its `last_seen` moved forward, **and** that's within 10 s of now (any Zigbee message moves `last_seen`, so a replay after a Z2M restart can look new). After a command Z2M publishes twice with the same `last_seen` (old values, then new), so a same-`last_seen` report within 2 s of a live one is live too (not `action`, and not across a Zigbee/MQTT outage). Group members published as changed before they answer are held 60 s for a live confirmation, else saved as a baseline. The broadcast's `retained` key is in `INTERNAL_KEYS`.
- **Events** are saved when a value changes (`action`: every live press); `origin` `live` or `baseline`; `contact` true = closed; UUIDs make retries idempotent.
- **Readings:** 5-minute time-weighted buckets, written only if something was reported. A value carries on up to 2 h, never across a gap. Energy is the sum of meter increases, flagged on reset or after a gap. Settings (brightness, warmth) are saved only on change and not summarised; `color_temp_startup` isn't tagged as a setting by Z2M, so `fields.py` skips it.
- **Gaps** (`hub`, `zigbee`, or a device IEEE) mean "unknown", not "unchanged". A sleeping battery device not answering isn't a gap. Per-kind silence limits are in `fields.py` (a bulb: 16 h). A gap found late moves `history_status.hourly_done_to`/`daily_done_to` back (max 7 days) so those summaries are redone.
- **Cause** (`app`, `assistant`, `shortcut` = any API token, `routine`, `unknown`) is a best guess by timing. Routes and routine runs set it with `acting_as` (`core/origin.py`); a new route that sends device, group or home/away commands needs `Depends(get_origin)`. "assistant" comes from the signed `src` claim, which must never affect access. No match is `unknown`, never "wall switch".
- **Kept** (constants in `rollup.py`): 5-minute readings 30 days, a plug's (any device with `power`) 10 days (must outlast `store.REWIND` + the energy lookback); motion, presence and occupancy events 90 days; other events 1 year, keeping each subject/field's latest; summaries, gaps and names forever. Cleanup after 03:45 in small batches; never `VACUUM FULL`. Daily on-time totals are for lights and plugs only.
- **People:** no usernames in these tables. `person_id` cascades on account deletion; `actor_id` is set null. `DELETE /api/history/presence/me` (browser only) deletes your own home/away history, including unsaved events, and starts a new baseline. Every write takes `store.write()`'s lock, so a late save can't bring rows back.
- **A read API must** check current access for every item (`device_level`, `room_level`, `target_level`; household needs `can_see_household()`), after checking the device/room still exists (removed ones are admin-only; a member's `all` grant covers any ID). Only admins and the actor see the actor; members see only their own routines' names. A deleted person's home/away must not be recoverable from household history. Assistant access must be off by default per person (it goes to OpenAI).

## Health (`services/gateway/health/`, `api/health_routes.py`)

Each person's own fitness and wellbeing data: weigh-ins and body composition, activity, workouts, drinks and creatine, check-ins, journal, progress photos, time outside, sleep. The Health tab (`components/health/`, links `#health[/workouts|workouts/new|journal[/<date>]|trends|photos|recap[/<monday>]|settings]`) shows only while it's on. Weights and distances use each person's `ui_settings.weight_unit`/`distance_unit` (`lib/units.ts`, lb and mi by default).
- **A health day runs 04:00 to 04:00** (`health/store.DAY_START`): `local_day`/`day_bounds` put a 1 am drink, workout or check-in on the evening before, and "today" (tasks, measures, time outside) stays that day until 4 am. The Today log filters samples by their `date`.
- **Off by default, per person** (Settings → Account; `health_profiles.enabled`, `GET/PUT /api/health/enabled`, browser only). While off, every health route refuses (except `/enabled`, `/export` and `DELETE /me`), the scale doesn't match that person, time outside isn't saved, the assistant gets no `health_*` tools and health conditions fail. Turning it off keeps the data.
- **Private to each person.** Every query is for the logged-in user; no route takes a user id; admins get nothing extra. Reads need the browser session (`app_only`). Never log values.
  - The assistant gets numbers only, and only when that person turned on `agent_settings.health_access` (Settings → Agent; browser-only, `BROWSER_ONLY_AGENT_SETTINGS`): the routes its tools use take `reader` (`/summary`, `/muscles`, the exercise list and history, adding a workout). Never the journal (not even which days), photos or workout notes. Tools: `health_get` (`muscles: true` = the Muscles page, trimmed), `health_exercise`, `health_log` (every manual metric incl. creatine; sleep as minutes ending at `time`; `rest_day` calls `PUT /rest-day`, which takes `reader`), `health_workout` (strength, cardio, sport; with minutes and no `when` it ended now).
  - API tokens can only add: `POST /samples` and `POST /day` (one day's activity totals in the phone's units, from the Health app Shortcut). Photos, the profile, scale claims and `DELETE /api/health/me` are browser-only.
- **Tables** (`health_*`): `health_samples` holds every simple number; metrics are listed in `health/metrics.py` (one unit each; adding one needs no migration). `dedupe_key` makes a resend replace; `deleted_at` soft-deletes, purged after 30 days. Workouts: `health_workouts` → `health_workout_entries` (exercise, effort 1–10, cardio distance/time) → `health_sets`. Each person's `health_exercises` is copied from `health/exercises.py` on first use. Journal text and photos are encrypted (`health/crypto.py`, key from `JWT_SECRET_KEY`); photos live in `volumes/health_photos`, EXIF stripped.
- **Scale:** `scale/` publishes to `health/scale/raw`; `health/service.py` saves (`health_scale_readings`, idempotent on the scale's id) and acks on `health/scale/ack`. `health/scale.py` matches people with `uses_scale` whose typical weight (2-week median, else latest, else `start_weight_kg`) ± `scale_margin_kg` fits, skipping anyone away. One match → theirs, with a "Not me" notification; otherwise unclaimed (only its time shown), deleted after 7 days. Body composition comes from `health/body_metrics.py` (copied from the scale library), recalculated when height, birth date or sex change.
- **Time outside** (`health/outside.py`) comes from the home/away history: live today, saved per finished day as a derived sample (the events last only 90 days). Deleting home/away history deletes these.
- **Routines:** a `health` condition compares one of the owner's `health/store.py` MEASURES to a value or their goal; offered only to people with health on.
- **Weekly recap** (`health/recap.py`, `api/health_recap_routes.py`): one Monday–Sunday week, computed when asked, never stored (on a Sunday the week ending that day, else the last full week). Lines per person (`ui_settings.health_recap_lines`, presets Minimal/Standard/Everything). A card on Today from Sunday 6 pm to Tuesday. The "Weekly recap" reminder (Sunday 7 pm) pushes the headline and opens the page (notify `url`, in-app `/#…` only), skipping empty weeks (`recap_has_data`).
- **Reminders** (`health/reminders.py`, `api/health_reminder_routes.py`, Health → Settings → Reminders and the bell on Today): ready-made routines with `routines.preset = "health:<key>"` (one per person: tasks still open, behind on workouts, no weigh-in, weekly recap). Shown only to their owner, even to admins (`_private` in `routine_routes.py`, also the live feed); don't need the `routines` ability. Off = routine off, so settings are kept. One edited on the Routines page reads back as "custom" and is only replaced by an explicit reset. Turning health off pauses them (`ui_settings.health_reminders_paused`); deleting health data deletes them.
- **Drinks** (`health/drinks.py`, `health_profiles.drinks`, null = defaults): one-tap caffeine/alcohol/water/creatine/protein (water in 8 oz glasses, creatine and protein in grams; protein's metric is `protein_intake` because `protein` is the scale's body-composition %), one default per kind; a list with no water drinks gets the default Glass and Bottle. A log is a sample of amount × servings, labelled. `POST /samples` returns `ids` for Undo.
- **Daily tasks** (`health/tasks.py`, `health_profiles.daily_tasks`, default journal + check-in; steps/outside/water/creatine/workout need a goal). The workout task is done by a workout or a rest day (`PUT/DELETE /api/health/rest-day`, a `rest_day` sample only that route writes), and is off once the week's goal is met. `GET /today` judges each day: done, missed, `no_data` (nothing arrived; never counted against them), open. Days before `tasks_from` don't count. Today celebrates once per device per day (`localStorage`).
- **Workouts:** exercises are `strength` (sets), `cardio` (distance + time) or `sport` (time + effort: pickleball, hikes, yoga; category `sport`, required `duration_s`, compared by time, "longest session" record). Built-ins added to `health/exercises.py` later are copied into existing lists (by `builtin_key`, skipping a name already used); deleting a built-in hides it. "Log activity" (`components/health/ActivityLog.tsx`, on Today and Workouts) saves a finished one-entry workout. The recap's workouts line adds active minutes (cardio + sport) and sports played. The logger's draft (`components/health/workoutDraft.ts`) stays in `localStorage` until Finish and carries the workout's id, so a retried Finish returns the saved one. Drafts can start from a saved workout (`health/templates.py`, `health_profiles.workout_templates`: exercises and set counts, never weights) or repeat a past one; empty set boxes show last session's numbers. Tapping a set's number marks it a warm-up (`health_sets.warmup`): kept in the log, left out of stats, records (`lifts.stats`), muscle counts and the assistant's set lists. Ticking a set starts the rest timer (`health/rest_timer.py`, in memory), and the hub pushes "Rest over" because iOS pauses the page. `GET /workouts/{id}/analysis` (`health/lifts.py`) compares with earlier sessions (Epley e1RM, top weight, volume, bodyweight reps; cardio pace and distance).
- **Muscles** ([docs/muscles.md](docs/muscles.md)): `health/muscles.py` is the catalogue (groups → muscles → heads; a parent muscle means all its heads) and the counting: a logged strength set is 1 for each primary and 0.5 for each secondary (all halved for an exercise logged at effort ≤ 5), and a group counts each set once at its highest share. Exercises store keys in `primary_muscles`/`secondary_muscles`; old names (before 2026-12) are converted when a list is read (`_upgrade_muscles`, `health/exercises_legacy.py`). `GET /api/health/muscles?days=` feeds the Muscles tab (body map, group bars against targets, times a week, a 12-week chart and "could help" in an opened group, balance pairs, logged exercises with no muscles); targets are `ui_settings.muscle_targets` (default 10–20 sets a week for major groups, 5–10 minor). Cardio and sports aren't counted.
- **Export:** `GET /api/health/export` (browser only, works while off; `health/export.py`) streams a zip with the journal decrypted and the photos, without touching disk.
- **Sleep** arrives through the activity Shortcut (`POST /day`, `sleep_start`/`sleep_end`) as time in bed, counted to the day it ends. The iPhone alone doesn't record sleep, so it's empty for now; the Trends chart hides until there's data.
- Photos are mirrored nightly to `~/backups/health_photos`, not put in the bundle. Housekeeping runs every 30 minutes on the lock holder.

## Calendar (`services/gateway/calendars/`, `api/calendar*_routes.py`, `api/dav_routes.py`)

A private calendar per person in Radicale, synced with the iPhone's Calendar app over CalDAV, with assistant tools, birthdays and routine triggers. Design, routes and tool arguments: [docs/calendar.md](docs/calendar.md). The package is `calendars`, never `calendar` (it would shadow the standard library).
- **Off by default, per person** (Settings → Connections → Calendar; `calendar_profiles.enabled`, browser only). Turning it on creates the Radicale folder `/<user id>/` with `personal` and `birthdays`. Off keeps the events; `/dav` refuses that person.
- **Radicale trusts `X-Remote-User`**, so it sits on `calendar_net` with only the gateway, never the agent. `owner_only` rights. Gateway calls go through `calendars/radicale.py`, acting as the person.
- **Phones** use `https://<pi-host>.<tailnet>.ts.net:8000/dav/` with a **calendar password**: an `api_tokens` row with `scope = "caldav"`, which alone identifies the person. `core/api_tokens.resolve()` refuses scoped tokens, and `/dav` takes nothing else. The gateway drops any client `X-Remote-User`, refuses paths (and MOVE/COPY destinations) outside the caller's folder, and forwards the path still percent-encoded with the client's `Host`.
- **Adding a phone** (`POST /api/calendar/phones`, browser only) shows the password once, plus a 5-minute in-memory link to a `.mobileconfig` that carries it (no login; reusable until it expires, because iOS installs profiles only from Safari and the home-screen app's in-app browser shows a blank page, so the button uses `x-safari-https://`).
- **Who:** reading, changing and deleting need the browser session, or the assistant when that person turned on `agent_settings.calendar_access` (browser-only setting). API tokens can only add (an event, a birthday, the Contacts import). Agent: `cal_list`, `cal_add`, `cal_update`, `cal_delete`, `cal_birthday` (~1,000 tokens per message while on) plus a "Calendar today" prompt line; token chats get only `cal_add`/`cal_birthday`, routine runs only `cal_list`.
- **Routines** (`scheduler/calendar_watch.py`): reads each owner's next 48 h every 2 minutes and at once on hub writes (`Scheduler.calendar_changed`); each fire is recorded under its time, so restarts catch up (2 h back) without repeats. Runs store only the event's start time. Calendar triggers and conditions are owner-only and need the owner's calendar on.
- **Privacy:** never log titles, places, notes or request bodies. Access-log paths hold only user ids and event ids.
- Deleting an account deletes its Radicale folder (best effort; logs the path to remove by hand). The nightly bundle includes the `.ics` files.

## To-do list (`services/gateway/todos/`, `api/todo*_routes.py`, `components/todos/`)

Each person's own running list, ranked "frog first" (*Eat That Frog*). Design, ranking weights, routes and tools: [docs/todos.md](docs/todos.md).
- **Ranking** is `todos/rank.py` (no I/O): importance A–E first, a deadline lifts about one letter, difficulty breaks ties. The hub sorts; the UI shows the order and `reasons`. D/E are listed apart and never frogs. Days run 04:00–04:00 like health.
- **The frog** is `todo_items.frog_day`: reading today's frog (the tab, a condition, `{todo:frog}`) pins the top A–C item for the day if none is marked. `PUT /api/todos/frog` swaps or plans tomorrow's.
- **Off by default, per person** (Settings → Account; `ui_settings.todo_enabled`, changed only by `PUT /api/todos/enabled`, browser only; the generic preferences save refuses it). While off, every other to-do route refuses, the tab is hidden, the assistant gets no `todo_*` tools and to-do conditions fail. Turning it off keeps the list and pauses its reminders (`health.reminders.pause` with the `todo:` prefix, `ui_settings.todo_reminders_paused`).
- **Private to each person**, like Health and Calendar: no route takes a user id, admins get nothing extra, never log titles or notes. Reading/changing needs the browser, or the assistant with `agent_settings.todo_access` (browser-only, off by default); API tokens can only add.
- **Agent:** `todo_list`, `todo_add`, `todo_done`, `todo_update` plus a prompt line with the frog. Token chats get only `todo_add`; routine runs only `todo_list`.
- **Routines:** a `todo` condition and `{todo:frog|top3|due_today|open}` placeholders, both owner-only. Ready-made reminders (`todos/reminders.py`, preset `todo:<key>`) are private like health ones (`PRIVATE_PRESETS` in `routine_routes.py`, `api/realtime.py`) and reuse the `HealthReminders` form.

## Agent (`services/agent`)

- A per-request `SmartHomeOrchestrator` with a per-user provider. Only OpenAI is implemented (Responses API, `store=False`).
- It calls the gateway with a 5-minute user JWT. Up to 5 loop iterations; the system prompt is rebuilt each time from devices (`_HIDDEN_ATTRIBUTES` keeps settings out), rooms, day-curve status, home profile, weather, Spotify and memory facts. It reads Postgres directly only for preferences, memory and secrets, and Redis for the Spotify cache.
- Chat history is in-process (1 h), lost on restart. API-token requests (`src: "token"`, `SmartHomeOrchestrator.for_token`) have their own history and never get the reading tools (`health_get`/`health_exercise`). Long-term facts: `user_preferences.agent_settings.user_memory`.
- **Web search** is OpenAI's built-in `web_search` in the main chat call, not a `TOOL_REGISTRY` tool. Per person, off by default (`agent_settings.web_search`); chat and Siri can use it, routine runs can't (`allow_web_search`); at most `MAX_WEB_CALLS` per response.
  - OpenAI requires clickable sources: the provider adds a "Sources:" line for cited pages the reply doesn't link. Siri replies (`voice: true`) have links removed; chat history keeps them.
  - When a response both searches and calls our tools, its full output (`replay`, incl. encrypted reasoning) is sent back for the rest of that request only. Searches stay in history as display-only `tool_call` items, never sent to the model.
- **Adding a tool:** schema in `tools/schema.py`, register in `TOOL_REGISTRY` (`api/dependencies.py`), method `fn(user_id=..., **args)`. Every schema goes with every message, so keep names (`spot_*`, `rt_*`) and descriptions short and put long text behind a tool (`rt_format`; the `rt_*` schemas already cost ~450 tokens). Strict mode: optional args are `[T, "null"]`, listed in `required`, `additionalProperties: false`, and `None` is ignored in code. Python parameter names must match schema keys exactly (a mismatch lands silently in `**kwargs`).
- `/internal/tools/{name}` and `/internal/agent/run` are for the scheduler only: they need a gateway-minted JWT with `scope: "internal"` and are never proxied. Routine runs are ephemeral and can't use memory or `rt_*` tools.
- Chat WS: text chunks, JSON `tool_call` events, then a literal `[DONE]`; the client sends `[STOP]` to cancel. Each reply runs as its own task, so it lands in history even if the browser leaves.

## Frontend

React 19, Vite, TypeScript, Tailwind v4, shadcn (`src/components/ui`), react-konva for Rooms. `@/` maps to `src/`.
- No router: the tab lives in the URL hash (`App.tsx` reads the part before `/`). Tabs: Home, Agent, Routines, Health, To-do, Settings. The Rooms floor plan is Home's third view (Devices | Groups | Rooms, `localStorage` `home.view`); an old `#rooms` link opens it. Deep links: `#routines/activity`, `#routines/curves`, `#routines/history/<id>`, the `#health/…` ones above.
- `getDeviceKind` in `lib/deviceUtils.ts` decides both a device's Home section and its card.
- Device cards have two looks per user (`lib/cardStyle.ts`, `ui_settings.card_style`): quiet tiles (default: 116 px, two across on a phone, warmth and colour in a dialog) and full cards, both drawn by `BaseDeviceCard`. Tiles don't draw `children`: a card passes `tile` (icon, one status line, one action, one slim footer); anything else goes in the drawer. Keep tiles one fixed height, and check both looks after changing a card.
- `BaseDeviceCard` makes the whole card the on/off button; inner controls need `data-control` or `pointer-events-auto`. Cards list the settings they show in `handledSettings`, so "All settings" skips them.
- Requests go through `request()` in `lib/api.ts`, which toasts the hub's error. Status and errors are toasts, not inline banners (inline only for field validation). `AuthContext` patches `fetch` to log out on a 401.
- Dialogs: `components/ui/dialog.tsx`, and `ConfirmDialog` for yes/no; never `window.confirm` or a hand-rolled overlay. Number inputs: `components/routines/NumberField.tsx`, never a controlled `type="number"`.
- Mobile layout is a priority: check narrow widths.
- The service worker caches only `offline.html`, so deploys need no cache busting. If it ever caches more, bump `CACHE`.
- `npm run dev`'s proxy points at http, but the Docker gateway is https. Use Docker.

## Known issues

- Bulbs ignore warmth while off unless "execute if off" is set (`color_options.execute_if_off`, the drawer's "Remember warmth while off"); both Hue overheads have it. Brightness can't be stored while off: setting it turns the light on.
- Stepped fades can't tell a manual change to a recently passed level from bulb reporting lag.
- Z2M once kept ghost duplicates of a deleted group in `database.db` (removed 2026-11-12). If a phantom group reappears after a restart, `grep -a '"type":"Group"' database.db` should show one line per group; fix with Z2M stopped.
