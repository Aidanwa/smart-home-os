# smart-home-os — notes for Claude

Self-hosted smart home: Zigbee devices via Zigbee2MQTT, an LLM agent that controls them, a React dashboard. Solo project, developed on Windows (PowerShell / Git Bash).

## Topology

The repo is public. Host-specific values are placeholders (`<pi-host>`, `<tailnet>`, `<pc-host>`, `<user>`, `<mqtt-user>`, `<pc-backup-dir>`); real values are in git-ignored `CLAUDE.local.md`. Never commit hostnames, usernames, local paths or credentials. Secrets go in `.env` or `user_secrets`.

```
Browser ──HTTPS──► gateway :8000 (FastAPI + React SPA + routine scheduler + day curves + history)
                     │  /api/agent/* ── proxied (http/ws) ──► agent :8001 (LLM loop; calls back into gateway REST)
                     │  scheduler ── /internal/* (Spotify tools, "ask the agent") ──► agent
                     ├─► postgres (users, prefs, secrets, rooms, home profile, routines, curves, history)
                     ├─► redis (digital twin of device state + caches)
                     └─► Mosquitto (:1884, auth) + Zigbee2MQTT: host systemd services, not in compose
```

- **Production** is a Pi 4 (4 GB, SD card, Debian 12) at `<pi-host>.<tailnet>.ts.net`, repo in `~/smart-home-os`. The PC no longer runs the stack. SSH: `ssh smarthome-pi`. The Pi also runs Pi-hole, Tailscale, and Spotify Soloist ("Bedroom Speakers", its own project in `~/soloist`, seen by the app only as a Spotify device).
- Keep it lightweight: the agent has an enforced 1G memory limit, Whisper is `tiny.en` int8 on CPU, the DB pool is small. No heavy dependencies without reason.
- Compose reaches the broker at `host.docker.internal:1884`. Only the gateway publishes a port. `TLS_HOST` in `.env` picks the cert, and `CONTAINER_DNS` is the gateway's and agent's first DNS server (private, so never in tracked files; docs/raspberry-pi.md, "Container DNS"). Backups, restore and cron scripts: [docs/raspberry-pi.md](docs/raspberry-pi.md), [deploy/pi/](deploy/pi/) (edit there, re-`install` on the Pi).

## Repo layout

- uv workspace (Python 3.12): root `pyproject.toml`/`uv.lock`, members `services/gateway`, `services/agent`, `shared` (SQLAlchemy models, async session, Fernet helpers, Alembic). `services/database` is vestigial; the schema comes only from Alembic.
- Frontend: `services/gateway/frontend`.
- `scale/`: the smart scale's Bluetooth → MQTT service (compose profile `scale`; [scale/README.md](scale/README.md)). Outside `services/` so it isn't a uv workspace member: its packages are pinned in its own `requirements.txt`.
- `radicale/`: the calendar's CalDAV server (compose service `radicale`; [radicale/README.md](radicale/README.md)). Pinned the same way.
- [docs/todo.md](docs/todo.md) is the one list of open work. Remove items when done; never re-propose anything under "Decided against".

## Running and deploying

No hot reload; Docker is the loop. Deploy: push from the PC, then on the Pi `cd ~/smart-home-os && git pull && docker compose up -d --build gateway` (or `agent`).
- **Big SD card writes make Zigbee drop out**, for seconds up to nearly 5 minutes: a build, `docker load`, even copying a 200 MB file. The card is very slow, and the likely cause is Z2M stuck on its own disk write until its stick drops the link (docs/raspberry-pi.md, "Zigbee2MQTT and the SD card"). Priority settings didn't stop it. Warn Aidan before a build, and check `systemctl show zigbee2mqtt -p NRestarts` before and after.
- `docker compose up -d --build agent` builds the gateway too (the agent depends on it), which is a parallel build. Use `docker compose build agent && docker compose up -d --no-deps agent`.
- If only code or the frontend changed (not `uv.lock`, a `pyproject.toml` or a Dockerfile), avoid the build: run `npm run build` on the PC, then copy the changed files and `dist` to the Pi and add them in a one-off `FROM smart-home-os-gateway:prev` + `COPY` build tagged `:latest` (`:prev` is the last full build, so layers don't pile up; include everything changed since it). Pull the repo on the Pi as well.
- Build one service at a time (parallel builds time out). Agent changes: deploy the agent first, then the gateway.
- Rebuilding the gateway restarts the agent; "agent unreachable" for ~40 s afterwards is normal.
- An SSH drop mid-`compose up` can leave a half-renamed container that blocks the next start. Run long deploys detached on the Pi (`nohup … > /tmp/x.log 2>&1 &`).
- `.env` uses Docker hostnames, so it doesn't work for host processes. [.env.example](.env.example) lists every variable.

**Imports:** `shared` is a namespace package, so the repo root must be on `sys.path` (Dockerfiles set `PYTHONPATH=/app/services/<svc>:/app`). Inside a service, imports are top-level (`from core.mqtt_bus …`). Both services have a package named `api`: never import across services.

**Migrations** (Alembic in `shared/`; Pi migrations need Aidan's OK). Hand-write the revision in `shared/alembic/versions/` after editing `shared/database/models.py`, push, then on the Pi:
1. `docker compose build gateway` (the old container keeps serving).
2. Back up: `docker exec home_postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > ~/home_os_pre_X.sql.gz`.
3. `docker compose run --rm -T --no-deps gateway sh -c "cd /app/shared && uv run --no-sync alembic upgrade head && uv run --no-sync alembic check"`. "No new upgrade operations detected" means the migration matches the models.
4. `docker compose up -d gateway`.

The current head is `c4e8a2f6d1b3` (`users.session_version`). Apply a migration before deploying code whose models need it: `Home.residents` is loaded eagerly, so the code running without its table broke every home profile read and stopped the scheduler at startup. `env.py` requires `DATABASE_URL`; Postgres listens only on the Pi's loopback.

**Dependencies:** `uv add <pkg> --package gateway|agent|shared`; `npm install` in the frontend.

## Verifying changes

There are no tests.
- Frontend: `npx tsc -b` must pass. `npm run lint` has old errors, so just don't add new ones.
- Python: `uv run python -m compileall -q services shared`, then rebuild and watch the logs.
- Layout, after deploying frontend changes: `SMARTHOME_HOST=<pi-host>.<tailnet>.ts.net tests/layout/run.sh` (headless Chrome at phone and desktop sizes; fails on sideways overflow). See [tests/README.md](tests/README.md).
- Live checks: `scp` a script to the Pi, `docker cp` it into `home_gateway`, run it with `docker exec -w /app/services/gateway home_gateway uv run --no-sync python /tmp/x.py`. Mint a short-lived JWT from `shared.security.JWT_SECRET_KEY` and call `https://localhost:8000` with `verify=False`.
  - Print only names and states, never secrets. Delete the script afterwards.
  - Name throwaway routines `TEST …` and delete them.
  - Anything noisy or that visibly changes lights needs Aidan's OK; prefer re-sending a device's current state. Device changes can fire routines (the bedroom overheads drive the bedside lamp).
- Headless UI: in Rooms View mode a tap on a marker switches a real light. Hit-test with `Konva.stages[0].getIntersection(point)` and only tap `room-bg`, then grep the gateway log for `POST /api/devices`.
- Quoting: PowerShell strips nested quotes in `ssh host '...'`, and quote-heavy heredocs break in the Bash tool. Write scripts to a file first. Don't `pkill -f` over SSH.

## Gateway

- **MQTT bus** ([core/mqtt_bus.py](services/gateway/core/mqtt_bus.py)) keeps Redis:
  - `gateway:digital_twin`: a hash **keyed by IEEE**, the last Z2M state plus `friendly_name`/`ieee_address`.
  - `gateway:device_exposes`: property metadata for routine pickers. Z2M's `category` puts settings and diagnostics in their own groups.
  - `gateway:device_settings`: [core/device_settings.py](services/gateway/core/device_settings.py), for the drawer's generic "All settings" and "Details".
  - `gateway:device_meta`: identity and pairing health.
  - `gateway:rooms`: occupancy from [core/rooms.py](services/gateway/core/rooms.py). A room is occupied while any presence/motion sensor placed in it says so; `null` means no sensor.
  - `gateway:presence` / `gateway:presence_household`: home/away per person from [core/presence.py](services/gateway/core/presence.py), set by iPhone Arrive/Leave Shortcuts (`POST /api/presence/me`). Only people who have reported count towards anyone/everyone home; repeats of the current state are ignored.
  - It also adds `presence_changed_at` when presence/occupancy flips, and `last_motion_at` (the sensor's `last_seen` while it says someone's there, so replayed states don't look like new motion).
  - The listen loop must catch per-message exceptions: an uncaught one kills the listener and the twin goes silently stale.
- **IDs:** the API and frontend use IEEE; Z2M topics use `friendly_name`. Endpoints accept either and translate via `bus._device_registry` and the twin.
- **Device control** ([core/device_control.py](services/gateway/core/device_control.py)): all device/group commands go through it, not `bus.rpc` directly.
  - A device `/set` RPC resolves on that device's next state publish (any source), serialized per device. Timeout 5 s → 504.
  - ON/OFF waits for a report with the requested state (`accept=` skips stale or duplicate reports), resends once, then 502 on mismatch. Brightness, colour and TOGGLE can't be matched.
  - Group `/set` is fire-and-forget.
  - It has a command hook and a payload filter (used by day curves).
- **Light capabilities** ([core/device_caps.py](services/gateway/core/device_caps.py)): colour (`color_xy`/`color_hs`), effects and Z2M device options per device, kept in `gateway:device_meta` as `caps`, served by `GET /api/devices/capabilities` (frontend `lib/lightCaps.ts`). A colour or effect a device doesn't list is a 422 (API) or a failed step (routines). `color` is `{hex}`, `{x,y}` or `{hue,saturation}`, never with `color_temp`. `effect` is write-only. The only device option offered is the default `transition` (`/api/devices/{id}/options`, via `bridge/request/device/options`; read back from `gateway:bridge_info`).
  - Groups show what all members share (`components/groups/GroupExtras.tsx`): warmth/colour on the card, and effects, execute-if-off, default fade and the Z2M settings every member has in the sheet. `GET/POST /api/groups/{name}/settings` merges members' settings (ranges narrowed) and writes each member. Group `/set` refuses a colour/effect any member lacks.
- **Z2M converters:** fields Z2M's own definition leaves out are added with an external converter in [deploy/pi/z2m-converters/](deploy/pi/z2m-converters/) (install: docs/raspberry-pi.md), not with gateway special cases; the generic settings then pick them up. The Third Reality night light (3RSNL02043Z) has one. It's a light and a motion sensor: `getDeviceKind` says light, `getDeviceCategory` gives it its own Home section (Night Lights), its card shows the last motion, and it counts towards room occupancy.
- **Models:** `DeviceState`/`DeviceSetRequest` in `api/models.py` drop unknown fields. A new reading or setting the hand-built UI uses must be added there (the generic settings endpoint doesn't need it). `WRITE_ONLY_FIELDS` are sent without waiting.
- **Realtime:** `/api/ws` pushes `device_update | groups_update | device_delete | routine_run | room_update | presence_update | curve_update | ota_result`. The frontend re-dispatches some as window events (`onGroupsUpdate`, `onRoutineRun`, `onCurveUpdate`, `onPresenceUpdate`, `onRealtimeReconnect`). Both sockets ping after 25 s of quiet; the client reconnects after 60 s of silence.
- **Auth:** HS256 JWT in the HttpOnly cookie `access_token` (30 days); `get_current_user` in `api/auth.py`. A cookie carries `sv` (`users.session_version`) and its own `jti`; `cookie_user` refuses one with an older `sv` (raised by a password change, Settings → Account → "Other devices", or an admin resetting the password or disabling the account) or a logged-out `jti` (Redis `gateway:revoked_session:<jti>` until it would expire). The agent's own `src: "agent"` cookies carry no `sv`, so the gateway must check the browser's cookie before anything reaches the agent (both `/api/agent` proxies do). Mint cookies only with `create_access_token(id, user.session_version)`. Personal API tokens (`Authorization: Bearer shos_…`, table `api_tokens`, SHA-256 only, [core/api_tokens.py](services/gateway/core/api_tokens.py)) act as their user for iPhone Shortcuts ([docs/iphone-shortcuts.md](docs/iphone-shortcuts.md)); `get_session_user` (cookie only) guards account changes and token management. The agent proxy swaps a token for a 5-minute cookie JWT with `src: "token"`. A cookie's `src` (`core/security.token_source`: `agent`, `token`, or none for the browser) may only *refuse* things: browser-only actions need none. **Rotating `JWT_SECRET_KEY` invalidates every session and every stored secret** (Fernet key = SHA256 of it).
- **Access** ([core/access.py](services/gateway/core/access.py)): `users.role` is `admin` (everything) or `member`. Members have four abilities in `users.permissions` (`routines` incl. day curves, `assistant`, `devices` = pair/rename/remove/firmware/groups, `home` = rooms and home profile) and device grants in `user_device_access` (scope `all` / `room:<id>` / `device:<ieee>`, level `view` or `control`; highest wins, ungranted = hidden, a group needs the level on every member)). Who's home uses the same table: `presence:all` or `presence:<user id>` (view); members always see themselves, and see the household anyone/everyone summary only if they can see every other account. A routine whose owner loses sight of a person it uses is skipped.
  - Enforce it in the gateway with the dependencies there (`get_access`, `require_perm`, `require_admin`, `check_device`/`check_group`); a new route that returns or changes devices needs one. The agent calls the gateway as the user, so it inherits the filter; the agent proxy checks `assistant`.
  - `/api/devices` adds `access` per device for members (the UI hides controls). `/api/ws` is filtered per connection (`api/realtime.py`); an `access_update` broadcast reloads it.
  - Members see and edit only their own routines. Saving checks every device/room a routine uses, and the runner checks the owner's access again before each device, notify and agent step (revoked = that step fails).
  - Accounts: Settings → Admin (`api/admin_routes.py`, browser session only). `/api/auth/register` only works while there are no accounts (that one becomes admin). There's always at least one active admin.
- **Residents** (`home_residents`, Settings → Home Profile, `api/home_routes.py`): who lives here (the count is the number of rows), each optionally linked to one account (`ON DELETE SET NULL`). A linked account is named only to viewers who `can_see_person` it; an editor can link only accounts they can see (`GET /api/home/accounts`), and can't re-link or remove a resident linked to one they can't. `PUT /api/home` without `residents` leaves them alone.
- Fixed API paths must be declared before `/{id}` routes.

## Routines (`services/gateway/scheduler/`)

- `schema.py` is the source of truth for routine JSON (`extra=forbid`). The frontend's `components/routines/types.ts` mirrors it; keep both in sync.
- In-memory state is derived and rebuilt from Postgres at startup. Only the process holding a Postgres advisory lock schedules. If startup fails, the gateway still serves.
- Routes that change a routine call `scheduler.reload(id)`; home profile changes call `reload_all()`.
- **Triggers:** time (optionally a one-time `date`), sun (needs the home location), device (edge-triggered; the first reading only seeds unless `fire_on_start`; `for_s`, `cooldown_s`, `rearm`), room (a device trigger on the pseudo-device `room:<id>`), presence (`who`: a user id, `anyone` or `everyone`; watches `presence:<user id>` or `presence:household`, mapped in `presence.target()`), and calendar (a set time before/after the start or end of matching events in the owner's own calendar; `scheduler/calendar_watch.py`).
- **Conditions:** AND, plus one level of `any`. Checked when a trigger fires; Run now skips them. Besides the device/time ones: health and calendar (the owner's own data; only the owner may add or change them, and skip reasons never include values or event text) and holiday (the offline `holidays` package; `country` + optional `subdiv`).
- **Delete when done** (`delete_when_done`, one-time routines only): the engine deletes the routine, runs and all, once a scheduled run succeeds (or its conditions skip it) and no times are left. Failed, partial and missed runs keep it. The agent sets it for simple reminders.
- **Late fires:** a time/sun fire later than `max(grace, 30 s)` is logged `missed`; missed ones are caught up once at startup.
- **Actions:** device, group, delay, fade (native or stepped), Spotify (via the agent's internal endpoint), run routine (loops refused, max depth 5), ask the agent (max 2 per routine per hour), notify (web push).
- **Notification retries** ([core/push.py](services/gateway/core/push.py)): when the push service can't be reached or is busy, each device's message waits in Redis (`gateway:push_queue`) and is retried for up to 2 h, including after a restart. One sent over 2 minutes late says when it's from. `push.send` returns `queued`; a notify step with any queued is `partial`, so a one-time reminder that may not arrive isn't deleted. The test send never retries.
- **Notify placeholders** ([scheduler/templates.py](services/gateway/scheduler/templates.py)): `{Device.property}`, `{trigger}`, `{room:Name}`, `{time}`, and the owner's own `{health:open_tasks}`/`{health:workouts}`/`{health:recap}` (owner-only messages; the run history keeps them unfilled) in the title/message, filled in when sent, per recipient's temperature unit. Stored with IEEE/room IDs; `routine_routes.py` shows names and turns typed names back into IDs on save. A value that can't be read sends as "?" and makes the step partial.
- **Units:** values are device-native: °C, and mired for colour temperature (validated only against 50–1000; each bulb's own range comes from its exposes). Temperatures are shown in each user's unit (`ui_settings.temperature_unit`, "F" default, Settings → Account; `lib/tempUnit.ts`), and warmth as % of each bulb's own range (`lib/colorTemp.ts`).

## Day curves (`services/gateway/curves/`)

- Lights follow warmth/brightness points (clock time or sunrise/solar noon/sunset ± minutes), linear in between, wrapping at midnight. Warmth is a % of each bulb's range.
- `schema.py` is mirrored by `components/routines/curves/types.ts`.
- Tables `light_curves` and `light_curve_members` (IEEE primary key: one curve per light, lights only).
- The controller (`app.state.curves`) runs only where the scheduler holds its lock. Every minute:
  - warmth goes to followers, on or off (it sets execute-if-off when a light joins);
  - brightness goes only to lights that are on;
  - a group gets one command when all its members want the same values;
  - its own commands are published directly, so they never count as manual changes.
- `device_control`'s payload filter adds the curve's values to a plain `{"state":"ON"}`. A light that reports off → on gets them resent.
- **Pausing:** warmth, brightness or a colour set through the hub (command hook), a report far from what the curve sent (a remote), or a report in a colour mode (`color_mode` xy/hs) pauses that light until it reports off. Pauses are in Redis `gateway:curve_paused`.

## History (`services/gateway/history/`)

Records what happens in the house. There's no UI, read API or assistant access yet (docs/todo.md); check it with SQL. Tables are `history_*` in `models.py`.
- **Files:** `fields.py` (what to record), `calc.py` (arithmetic) and `causes.py` do no I/O. `recorder.py` takes reports in, `store.py` writes, `rollup.py` summarises and cleans up.
- **It must never break the house.** It only runs where the scheduler holds its lock. Reports are handled in memory, and only background tasks and the deletion endpoint use the database. It stops before the scheduler, within 5 s.
- **Never log values, movements or tokens.** Database errors quote the values being saved, so log them with `_log_error` (type and place only), never `logger.exception`.
- **Live or replay:** a device report is live only if it isn't retained, its `last_seen` moved forward, **and** that's within 10 s of now. A moved `last_seen` isn't enough, because any Zigbee message moves it, so a replay after a Z2M restart can look new. After a command, Z2M publishes twice with the same `last_seen`: the device's answer with the old values, then the new values. So a report with the same `last_seen` within 2 s of a live one is live too (except `action`, and not after Zigbee or MQTT goes down or comes back). Z2M also publishes group members as changed before they answer, with their old `last_seen`: such a change is held for 60 s until a live report confirms it, or saved as a baseline. Z2M never caches `action`. The broadcast's `retained` key is in `INTERNAL_KEYS`, so browsers don't get it.
- **Events** are saved when a value changes (`action`: every live press). `origin` is `live`, or `baseline` for first seen or changed while nothing was listening. `contact` true means closed. Each event has a UUID, so retries don't duplicate.
- **Readings:** 5-minute buckets, averaged by time and only written if something was reported. A value carries on for up to 2 h, never across a gap. Energy use is the sum of the meter's increases, and flags mark a reset or use after a gap. Settings (brightness, warmth) are saved only when they change and aren't summarised. `color_temp_startup` isn't tagged as a setting by Z2M, so `fields.py` skips it.
- **Gaps** (`hub`, `zigbee`, or a device's IEEE) mean "unknown", not "unchanged". A battery device not answering a command isn't a gap, because it sleeps. The limits for "too long without a report" are in `fields.py`: a bulb can go 16 h. A gap found late moves `history_status.hourly_done_to`/`daily_done_to` back (at most 7 days), and those summaries are redone.
- **Cause** (`app`, `assistant`, `shortcut` = any API token, `routine`, `unknown`) is a best guess by timing, not an audit log. Routes and routine runs set it with `acting_as` (`core/origin.py`); a new route that sends device, group or home/away commands needs it too (`Depends(get_origin)`). "assistant" comes from the signed `src` claim in the agent's cookies, which must never affect access. No match is `unknown`, never "wall switch".
- **Kept** (constants in `rollup.py`): 5-minute readings 30 days; motion, presence and room occupancy events 90 days; other events 1 year, always keeping each subject and field's latest before the cutoff; summaries, gaps and names permanently. Cleanup runs after 03:45 in small batches. Never `VACUUM FULL`. Daily on-time totals are for lights and plugs only, never people, rooms or motion.
- **People:** no usernames in these tables. `person_id` (who it's about) cascades when an account is deleted; `actor_id` (who did it) is set to null. `DELETE /api/history/presence/me` (browser session only) deletes your own home/away history, including unsaved events, then starts again from a new baseline. Every history write takes `store.write()`'s lock, so a late save can't bring rows back.
- **A read API must** check current access for every item (`device_level`, `room_level`, `target_level`; household needs `can_see_household()`). First check that the device or room still exists: removed ones are admin-only, and a member's `all` grant covers any ID. Only admins and the actor may see the actor, and members only their own routines' names. A deleted person's home/away must not be recoverable from household history. Assistant access must be off by default for each person, because what it reads goes to OpenAI.

## Health (`services/gateway/health/`, `api/health_routes.py`)

Each person's own fitness and wellbeing data: weigh-ins, body composition, steps, workouts, caffeine, alcohol, check-ins, journal, progress photos, time outside. The Health tab (`components/health/`, links `#health[/workouts|workouts/new|journal[/<date>]|trends|photos|settings]`) shows only while it's on; weights and distances are shown in each person's `ui_settings.weight_unit`/`distance_unit` (`lib/units.ts`, lb and mi by default).
- **Off by default, per person:** Settings → Account (`health_profiles.enabled`, `GET/PUT /api/health/enabled`, browser only; `lib/health.ts`). While it's off every health route refuses (except `/enabled` and `DELETE /me`), the scale doesn't match that person, time outside isn't saved, the assistant gets no `health_*` tools and a health condition fails. Turning it off keeps the data.
- **Private to each person.** Every query is for the logged-in user; no route takes a user id and admins get nothing extra. Reads need the browser session (`app_only`). The assistant gets numbers only, when that person turned on `agent_settings.health_access` (Settings → Agent, shown only while health is on; browser-only, `BROWSER_ONLY_AGENT_SETTINGS`): just the routes its tools use take `reader` (`/summary`, the exercise list and history, adding a workout), and it never gets the journal (not even which days), photos or workout notes. The agent offers its `health_*` tools only then (`health_get`, `health_exercise`, `health_log`, `health_workout`). API tokens can only add readings (`POST /samples`, and `POST /day`, one day's flat activity totals in the phone's units for the Health app Shortcut). Photos, the profile, scale claims and `DELETE /api/health/me` are browser-only. Never log values.
- **Tables** (`health_*` in `models.py`): `health_samples` holds every simple number. Metrics are listed in `health/metrics.py` (one unit each; adding one needs no migration). A sample's `dedupe_key` makes a resend replace it; `deleted_at` is a soft delete, purged after 30 days. Workouts are `health_workouts` → `health_workout_entries` (one exercise, effort 1-10, distance/time for cardio) → `health_sets`. Each person's exercise list (`health_exercises`) is copied from `health/exercises.py` on first use. Journal text and photo files are encrypted (`health/crypto.py`, a key derived from `JWT_SECRET_KEY`: rotating it makes them unreadable); photos are files in `volumes/health_photos`, stripped of EXIF.
- **Scale:** `scale/` publishes weigh-ins to `health/scale/raw`; `health/service.py` saves them (`health_scale_readings`, idempotent on the scale's id), then acks on `health/scale/ack`. `health/scale.py` matches them: people with `uses_scale` whose typical weight (median of 2 weeks, else latest, else `start_weight_kg`) ± `scale_margin_kg` fits, skipping anyone away. One match → theirs, with a "Not me" notification; otherwise unclaimed (only its time is shown), deleted after 7 days. Body composition comes from `health/body_metrics.py` (copied from the scale library) and is recalculated when height, birth date or sex change.
- **Time outside** (`health/outside.py`) comes from the home/away history: live for today, saved per finished day as a derived sample (the events are only kept 90 days). Deleting your home/away history deletes these.
- **Routines:** a `health` condition compares one of the owner's own measures (`health/store.py` MEASURES) to a value or their goal. Only the owner may add or change one (or a `{health:…}` placeholder), and the skip reason never includes the value, because admins can see every routine's runs. The editor offers it only to people with health on.
- **Weekly recap** (`health/recap.py`, `api/health_recap_routes.py`, `#health/recap[/<monday>]`, a card on Today from Sunday 6 pm through Tuesday, a link in Trends): one Monday–Sunday week from the person's own data, worked out when asked, never stored. On a Sunday it's the week ending that day, otherwise the last full week. Each person picks its lines (`ui_settings.health_recap_lines`, presets Minimal/Standard/Everything); the page can show the rest for one viewing. The "Weekly recap" reminder (Sunday 7 pm) pushes the one-line headline and opens the page (notify `url`, in-app `/#…` only); it skips a week with nothing logged (`recap_has_data`).
- **Reminders** (`health/reminders.py`, `api/health_reminder_routes.py`, Health → Settings → Reminders, and the bell on Today): ready-made ones (today's tasks still open, behind on workouts, no weigh-in, the weekly recap) edited with a simple form; each is a routine with `routines.preset = "health:<key>"` (one per person). Those routines are shown only to their owner, even to admins (`_private` in `routine_routes.py`, also the live feed). Doesn't need the `routines` ability. Off = the routine is off, so settings are kept; one changed on the Routines page reads back as "custom" and is only replaced by an explicit reset. Turning health off turns them off and back on again (`ui_settings.health_reminders_paused`); deleting health data deletes them.
- **Drinks** (`health/drinks.py`, `health_profiles.drinks`, null = defaults): one-tap caffeine/alcohol/water logging (water in 8 oz glasses; a saved list with no water drinks gets the default Glass and Bottle), one default per kind; a log is a sample of amount × servings labelled with the drink. `POST /samples` returns the new `ids` for Undo.
- **Daily tasks** (`health/tasks.py`, `health_profiles.daily_tasks`, default journal + check-in; steps/outside/water/workout need a goal). The workout task is done by a workout that day or by marking today a rest day (`PUT/DELETE /api/health/rest-day`, a `rest_day` sample only that route writes); it's off on days the week's workout goal was already met before them, and neither by the end of the day is missed. `GET /today` judges each day: done, missed, `no_data` (nothing arrived, e.g. steps never synced: never counted against them), open (today). Days before `tasks_from` (set when health is turned on) don't count. Today celebrates once per device per day (`localStorage`).
- **Workouts:** the logger keeps its draft (`components/health/workoutDraft.ts`) in `localStorage` until Finish (confirmed). The draft carries the workout's id, so a Finish retried after a lost reply returns the saved one instead of saving twice. A draft can start from a saved workout (`health/templates.py`, `health_profiles.workout_templates`: exercises and set counts, never weights; none built in) or repeat a past one; empty set boxes show last session's numbers and take them when ticked. Ticking a set starts the rest timer (`health/rest_timer.py`, in memory): the hub pushes "Rest over", because iOS pauses the page's own countdown. `GET /workouts/{id}/analysis` (`health/lifts.py`) compares each exercise with earlier sessions: last time, records (Epley e1RM, top weight, volume, reps for bodyweight; pace and distance for cardio).
- **Export:** `GET /api/health/export` (browser only, works while off; `health/export.py`) streams a zip of everything, with the journal decrypted and the photos, without writing to disk. Health settings → Download my data.
- **Sleep** comes from the Health app's Sleep data through the activity Shortcut (`POST /day`, `sleep_start`/`sleep_end`): time in bed, counted towards the day it ends (a span's `local_date` comes from its end). The iPhone alone no longer records sleep (needs a watch), so it's empty for now; the Trends chart hides until there's data.
- **Backups:** photos are mirrored nightly to `~/backups/health_photos` (deploy/pi/smarthome-backup.sh), not put in the bundle.
- Housekeeping runs every 30 minutes where the scheduler holds its lock.

## Calendar (`services/gateway/calendars/`, `api/calendar_routes.py`, `api/dav_routes.py`)

A private calendar per person, kept in Radicale on the Pi and synced with the iPhone's own Calendar app over CalDAV, with assistant tools and birthdays. Design, and phase 4 (routine triggers): [docs/calendar.md](docs/calendar.md). The package is `calendars`, never `calendar` (it would shadow the standard library module).
- **Off by default, per person:** Settings → Connections → Calendar (`calendar_profiles.enabled`, `GET/PUT /api/calendar/enabled`, browser only). Turning it on makes the person's Radicale folder `/<user id>/`, with `personal` and `birthdays` (Radicale's `predefined_collections`). Turning it off keeps the events; `/dav` refuses that person.
- **Radicale** (compose service `radicale`, `radicale/config`) has no published port and is on `calendar_net` with only the gateway, because it trusts `X-Remote-User`. `owner_only` rights: each person only sees their own folder. Calls from the gateway go through `calendars/radicale.py`, acting as the person.
- **Phones** reach it at `https://<pi-host>.<tailnet>.ts.net:8000/dav/` (`/.well-known/caldav` redirects there). `api/dav_routes.py` checks HTTP Basic with a **calendar password**: an `api_tokens` row with `scope = "caldav"`. The password alone identifies the person (the user name is a label). `core/api_tokens.resolve()` refuses scoped tokens, so a calendar password works nowhere else, and `/dav` takes nothing but one. The gateway drops any client `X-Remote-User`, refuses paths (and MOVE/COPY destinations) outside the caller's folder, and forwards the path still percent-encoded and the client's `Host` (Radicale compares it with a MOVE's `Destination`).
- **Adding a phone** (`POST /api/calendar/phones`, browser only) shows the password once, plus a link (`/api/calendar/profile/<code>`, 5 minutes, in memory, no login, reusable until it expires) to an iPhone setup profile (`.mobileconfig`, `com.apple.caldav.account`) that carries it. iOS installs profiles only from Safari itself: the home-screen app's in-app browser shows a blank page, so from there the button uses `x-safari-https://` (iOS 17+), with a copyable link as the fallback. Calendar passwords are listed and revoked with the API tokens.
- **Events** (`calendars/events.py`, `api/calendar_event_routes.py`): plain CalDAV requests plus `icalendar` and `recurring-ical-events` (no `caldav` library: it needs lxml). The API speaks local times in the home's zone (`YYYY-MM-DD` all-day, `YYYY-MM-DDTHH:MM`), an all-day `end` is its last day, ids are UIDs, and one occurrence of a repeating event is `occurrence` (its original start; changing it writes a `RECURRENCE-ID` override, deleting it an `EXDATE`). Writes use `If-Match` and redo the change once on 412. Alerts are `VALARM`s, so phones alert by themselves.
- **Who:** reading, changing and deleting need the browser session, or the assistant when that person turned on `agent_settings.calendar_access` (Settings → Agent, shown only while calendar is on; browser-only). API tokens can only add (an event, a birthday, the Contacts import). Never log titles, places or notes.
- **Birthdays** (`calendars/birthdays.py`): yearly all-day events in `birthdays`, one per person with a UID from the name (`BDAY-…`), so adding again updates. A known birth year is `X-SHOS-BIRTH-YEAR` (listings add `turns`); 1604 or this year means unknown. Default alerts a week before and on the day at 9:00. The Contacts Shortcut ([docs/iphone-shortcuts.md](docs/iphone-shortcuts.md), section 7) posts to `/api/calendar/birthdays/import`: adds and updates, never deletes, never touches notes.
- **Agent tools** (`tools/calendar_api.py`): `cal_list`, `cal_add`, `cal_update`, `cal_delete`, `cal_birthday` (about 1,000 tokens per message while on), plus a "Calendar today" line in the prompt. API-token chats get only `cal_add`/`cal_birthday` and no today line; routine runs get only `cal_list`.
- **Routines** (`scheduler/calendar_watch.py`): a calendar trigger fires a set time before/after the start or end of each matching event (calendar, title text, all-day include/exclude/only). The engine reads each owner's next 48 h every 2 minutes, and at once when the hub writes to their calendar (`Scheduler.calendar_changed`); each fire is recorded under its time, so a restart catches up (looking back 2 h) without repeating. An event added less than 2 minutes before its fire time can be missed. The calendar condition checks now/today/tomorrow. Runs store only the event's start time, never its title. New or changed calendar parts need the owner's calendar on.
- **Deleting an account** deletes its Radicale folder (best effort; logs the path to remove by hand).
- **Privacy:** never log event text or request bodies. The access log shows paths, which hold only user ids and event ids.
- **Backups:** the nightly bundle includes the `.ics` files (`radicale/`), without Radicale's cache.
- **Deploying it the first time:** `docker compose build radicale && docker compose up -d radicale`, then the gateway (its networks changed, so it's recreated).

## Agent (`services/agent`)

- A per-request `SmartHomeOrchestrator` with a per-user provider. Only OpenAI is implemented (Responses API, `store=False`).
- To call the gateway it mints a 5-minute user JWT. The loop runs up to 5 iterations; the system prompt is rebuilt each time from devices (`_HIDDEN_ATTRIBUTES` keeps settings out), rooms, day-curve status, home profile, weather, Spotify and memory facts.
- Chat history is in-process (1 h) and lost on restart. A request made with an API token (`src: "token"`, `SmartHomeOrchestrator.for_token`) has its own history, apart from the app's, and never gets the reading tools (`health_get`/`health_exercise`). Long-term facts are in `user_preferences.agent_settings.user_memory`.
- **Web search** is OpenAI's built-in `web_search` tool in the main chat call, not a `TOOL_REGISTRY` tool. Each person turns it on in Settings → Agent (`agent_settings.web_search`, off by default, read for every message). Chat and Siri can use it, but routine runs can't (`allow_web_search`). At most `MAX_WEB_CALLS` searches and opened pages per response.
  - OpenAI requires clickable sources: the provider adds a "Sources:" line for cited pages the reply doesn't link to. Siri replies (`voice: true`) have links removed; the chat history keeps them.
  - When a response searches and also calls our tools, its full output (`replay`, including encrypted reasoning) is sent back for the rest of that request only. Searches stay in chat history as display-only `tool_call` items, which are never sent to the model.
- **Adding a tool:**
  1. Add its schema in `tools/schema.py`.
  2. Register it in `TOOL_REGISTRY` (`api/dependencies.py`).
  3. Write the method as `fn(user_id=..., **args)`.

  Every schema is sent with every message, so keep names (`spot_*`, `rt_*`) and descriptions short and put long text behind a tool (`rt_format`). Strict mode means the model fills every property: optional args are `[T, "null"]`, listed in `required`, with `additionalProperties: false`, and `None` is ignored in code. Python parameter names must match schema keys exactly (a mismatch lands silently in `**kwargs`).
- `/internal/tools/{name}` and `/internal/agent/run` are for the scheduler only: they need a gateway-minted JWT with `scope: "internal"` and are never proxied. Routine runs are ephemeral and can't use memory or `rt_*` tools.
- Chat WS: text chunks, JSON `tool_call` events, then a literal `[DONE]`. The client sends `[STOP]` to cancel. Each reply runs as its own task, so it lands in history even if the browser leaves.

## Frontend

React 19, Vite, TypeScript, Tailwind v4, shadcn (`src/components/ui`), react-konva for Rooms. `@/` maps to `src/`.
- No router: the tab lives in the URL hash (`#routines`; `App.tsx` reads the part before `/`). Deep links: `#routines/activity`, `#routines/curves`, `#routines/history/<id>`.
- `getDeviceKind` in `lib/deviceUtils.ts` decides both a device's Home section and its card; change it there.
- Device cards have two looks, per user (`lib/cardStyle.ts`, `ui_settings.card_style`, Settings → Account): quiet tiles (default: 116 px, two across on a phone, warmth and colour in a dialog) and full cards. `BaseDeviceCard` draws both. Tiles don't draw `children`: a card passes `tile` (icon, one status line, one action, one slim footer), and readings that don't fit go in the drawer. Keep tiles one fixed height. Check both looks after changing a card.
- `BaseDeviceCard` makes the whole card the on/off button. Inner controls need `data-control` or `pointer-events-auto`. Cards list the settings they show themselves in `handledSettings`, so "All settings" skips them.
- Requests go through `request()` in `lib/api.ts`, which toasts the hub's error. Status and errors are toasts, not inline banners (inline only for field validation). `AuthContext` patches `fetch` to log out on a 401.
- Dialogs: use `components/ui/dialog.tsx`, and `ConfirmDialog` for yes/no. Never `window.confirm` or a hand-rolled overlay. Number inputs: `components/routines/NumberField.tsx`, never a controlled `type="number"`.
- Mobile layout is a priority: check narrow widths.
- The service worker caches only `offline.html`, so deploys need no cache busting. If it ever caches more, bump `CACHE`.
- `npm run dev`'s proxy points at http; the Docker gateway is https. Use Docker.

## Known issues

- Z2M's `database.db` had ten duplicate Group records for groupID 2. Herdsman keeps one per groupID in memory, so deleting the group left the rest on disk, and Z2M re-added a ghost group "2" on every restart. They were removed 2026-11-12, with Z2M stopped; backup in `~/z2m-backup-20261112-precleanup` on the Pi. To check again: `grep -a '"type":"Group"' database.db` should show one line per group.
- Bulbs ignore warmth while off unless "execute if off" is set (`color_options.execute_if_off`, the drawer's "Remember warmth while off"). Both Hue overheads have it. Brightness can't be stored while off: setting it turns the light on.
- Stepped fades can't tell a manual change to a recently passed level from bulb reporting lag.
- The `rt_*` tool schemas cost about 450 tokens per chat message.
