# Roadmap and known issues

The one list of open work: features, bugs, and testing gaps. Finished work isn't kept here; git history has it

Items marked **(migration)** need a database schema change, which needs Aidan's OK before it's applied on the Pi.

## Up next

### 1. Routine tags or folders (migration)

User-made labels for grouping routines beyond the built-in "when it runs" and "room" groupings, e.g. "Morning", "Away", "Kids". Needs a new column on `routines`, the list's group-by dropdown gaining "Tag", and a tag field in the editor (and in the agent's `rt_save`).

## Not yet confirmed working

Built, but nobody has seen it work for real yet:

- **Health, added 2026-12-02:** the rest timer's "Rest over" push on the iPhone (with the app in the background), Download my data on the iPhone, saved workouts and Do again, and the first nightly mirror of health photos (`~/backups/health_photos` on the Pi, `health_photos\` in the PC backup folder).
- **Health reminders, added 2026-12-03** (Health → Settings → Reminders): a real reminder arriving on the iPhone at its time, the "Still open: …" wording, and pausing them by turning health off and on. The weekly recap: its Sunday push opening the recap page, and the card on Today with a real week of data.

- **Notifications, the untested parts.** Confirmed so far: turning them on in the iPhone app, the test send, the Notify action, and Ask the agent replies. Not yet seen: the routine failed/missed/partial alerts, tapping one to open that routine's history, and one-time reminders made by the agent ("remind me at 6 to take the bins out").
- **Web search in the agent** (OpenAI's built-in tool, Settings → Agent). Confirmed 2026-11-30 with real OpenAI calls on all three models in Settings, using a fake lamp tool: searching, links in plain search replies, and searching then calling a tool and finishing the reply. Not yet seen: the toggle and search chips in the app, a real device action after a search, and a Siri answer without links. **Known gap:** a reply after a search and then a tool call can have no source links (seen on gpt-5.4-mini), because the citations only come with text written in the same response as the search. OpenAI requires links, so keep the sources from the search and add them to the final reply.

## Testing

- **`tests/ui`:** turn the throwaway headless-Chrome driver from 2026-11-09 into a checked-in test that opens each dialog, checks Escape and Cancel, and measures touch targets. It must never tap a device. In Rooms' View mode a tap on a marker switches a real light (and routines can chain off it), so hit-test first: `Konva.stages[0].getIntersection(point).name() === 'room-bg'`.
- **The `tests/layout` overflow blind spot:** any `overflow: auto` box counts as a deliberate sideways scroller, and each tab's main area is one, so a row wider than the screen *inside* a tab passes. That's how the Routines long-name overflow got through. Only exempt boxes that are meant to scroll sideways.

## Later, by area

### Routines

Ideas considered but not built:
- a stale-sensor guard ("no report from X for N hours");
- rate-of-change triggers ("humidity +10 in 10 min");
- webhook triggers (home/away has its own endpoint already, `POST /api/presence/me`);
- colour (`xy`/`hue`) in device actions;
- a run-as switch in the editor;
- a leaving-home / bedtime check: push "3 lights and the space heater are still on" (presence triggers exist: "Everyone has left" → check → notify);
- **Vacation mode** (Aidan, 2026-12-03): one switch that pauses everything home-related while away: routines about the house (lights, schedules, room/motion triggers) and their notifications, so nothing fires or pings for an empty home. Things that aren't about the house (health reminders, birthdays) keep going. To decide: which routines count as "home" (all but `health:*` presets? a per-routine opt-out?), whether it's per person or household, an end date that turns it off by itself, and whether "system down" and security-type alerts should still come through. Optionally, lights on and off at randomized times around sunset so the house looks lived in (build on the "Nobody is home" condition).

### Sensor history

The gateway has recorded since 2026-11-30 (CLAUDE.md, "History"), but nothing reads it yet. What's there (2026-12-03): plug power, energy, voltage, current, frequency and power factor (4 plugs), temperature, humidity, light level, battery, signal strength, brightness and warmth; on/off, doors, motion, presence, room occupancy, home/away and button presses, most with a cause (app, routine, Shortcut); daily on-time per light and plug; and gaps (hub restarts, Zigbee outages, devices not answering).

**Check first:**
- **Size:** about 7,800 readings and 1.6 MB a day after 3 days, above the rough estimate of 7,200 and 1 MB; the plugs write about 6,900 of them. Their 5-minute rows are now kept 10 days instead of 30 (hourly summaries of power and energy stay), which cuts the readings kept from about 230,000 to about 95,000. Check the first cleanups: plug rows from about 2026-12-11 (deployed with the next gateway image), everything else from about 2026-12-31.
- **Unclean shutdowns:** 14 hub gaps say `crashed` and 8 `stopped`. Probably deploys where shutdown takes longer than Docker's 10 s stop timeout, so the gateway is killed before history saves its stop time. Find out why (or raise `stop_grace_period`); crashes are recorded correctly either way, but a real crash should stand out.
- Not seen yet: a change caused by the assistant.

**1. Read API (needed by everything below).** Read-only routes under `/api/history`, following "A read API must" in CLAUDE.md: current access for every item, removed devices admin-only, actors and routine names only to those allowed. Readings by series and range, picking 5-minute rows, hourly or daily summaries by span; events by subject/room with causes; gaps; daily on-time and energy. Gaps must show as gaps, never as flat lines.

**2. In the app:**
- **Device drawer charts:** temperature, humidity and light level; a plug's power and daily energy; a light's on-time per day; battery over months, with "about N weeks left" from the trend; signal strength for debugging.
- **Energy:** kWh per plug per day/week/month, with an optional price per kWh in the home profile for a cost estimate, and standby use (the lowest power while "on").
- **Timeline:** what happened in a room or the house ("Bedroom Overhead on, routine Bedtime, 22:31"; doors, motion, home/away), filtered by device, room or cause. Also answers "why did that light come on?", and routine run history can link to the changes a run made.
- **Settings → Account:** a button for `DELETE /api/history/presence/me` (the endpoint exists).
- **Home recap,** like the health one: lights left on in empty rooms, energy used, most-used devices, the week's outages.

**3. Assistant access** (Settings → Agent, off by default for each person, because what it reads goes to OpenAI): a small `hist_*` set of tools for "when did I get home yesterday?", "how long was the heater on today?", "what's the basement humidity been this week?", returning summaries rather than raw rows. Not in API-token chats or routine runs at first.

**4. Routines and alerts:**
- The stale-sensor guard and rate-of-change triggers (under Routines above) can use the history instead of their own state.
- Conditions on history: "on for more than 2 h", "door opened in the last 10 min", "more than N kWh today".
- Alerts: a device that stopped reporting (open device gap), a plug drawing power for unusually long (space heater left on), a door left open, a battery that will run out soon, a weak signal getting worse.

**5. Zigbee reliability:** a page or report of gaps per device and Z2M outages over time, to see whether the SD card dropouts (docs/raspberry-pi.md) get better after the SSD move, and which devices lose the link most.

**6. Later ideas:** suggest routines from habits (lights always turned on at the same time, rooms used at set times); tune day curves from when lights are actually used; room temperature and humidity next to sleep, once there's sleep data (Health).

### Notifications

- The app icon badge (`setAppBadge`) for unseen routine problems.
- **Tell me when the system goes down.** The hub can't send a push while it's offline (Pi off, power out, network down), so this has three parts:
  - *Fully down:* an outside "dead man's switch". The Pi pings a service such as healthchecks.io (free tier) every few minutes from cron; if the pings stop, that service alerts by email, ntfy or Pushover. The PC isn't always on, so it can't be the watcher. The ping URL is a secret and stays out of the repo. Worth doing before the first trip away; at home you notice an outage yourself within minutes. About 15 minutes, all outside the repo:
    1. healthchecks.io: one check, 5 min period, 10 min grace. Email alerts are on by default; add ntfy or Pushover for a phone push.
    2. On the Pi, `crontab -e`: `*/5 * * * * curl -fsS -m 10 --retry 3 https://hc-ping.com/<uuid> > /dev/null` (`-m` stops a hung network stacking up curls; `--retry` rides out blips).
    3. Test: comment the line out, wait past the grace period, confirm the alert arrives, restore it.
    - Optional stricter version: a `deploy/pi/heartbeat.sh` that checks `https://localhost:8000/api/system/status` first and pings `<url>/fail` if it's bad, with the URL in `/etc/smarthome-os.conf`. That overlaps with the partly-down push below; prefer the plain ping and leave gateway-level checks to the push.
  - *Partly down* (Zigbee2MQTT or MQTT stopped, agent unreachable, scheduler not running, no device reports for N minutes): the gateway is still up, so it can send a normal web push. `/api/system/status` already checks most of this. Alert after it's been bad for a few minutes, and again when it recovers.
  - *Back up:* on startup, push "Hub was offline from 02:10 to 02:45", using a last-alive timestamp written every minute (Redis or a small file).
- Note: iOS web push has no action buttons, so a tap (deep link) is the only interaction; don't design around buttons.

### Assistant (agent)

- More LLM providers: Claude, Gemini, local Ollama (only OpenAI exists; `core/provider_factory.py`).
- Token tracking with cost analytics, and prices shown next to each model in Settings.
- Better prompting in general.

### Voice

**Parked (2026-11-30).** Don't run more voice tests, or any live OpenAI test, unless Aidan asks. The goal is a cheap speaker in several rooms, with a reliable wake word and spoken replies. Nothing is built, and no speaker has been tested. Prices and firmware notes are from 2026-11-30, so recheck them.

- **Pi 4 speed, using computer-generated test clips (about 3 s each, 16 clips per condition).** Errors are wrong words for clear / noise / echo + noise, and include formatting such as "6.30" for "six thirty". Real voices and real mics weren't tested. The app was nearly idle, and Zigbee2MQTT didn't restart.
  - Whisper `tiny.en` (used now): 2.3–2.7 s, 1% / 4% / 6%, 345 MB. It sometimes changed the meaning ("dimmer" became "different").
  - `base.en`: 4.5–4.6 s, 3% / 3% / 2%, 463 MB. `small.en`: 14–15 s, 955 MB, no errors, but only 4 clips per condition. Both are too slow.
  - Piper TTS (1.8.0, GPL-3.0): the first audio was ready in 0.3–0.8 s, using about 265 MB. Each second of speech took 0.36 s to make with `en_US-lessac-medium` and 0.26 s with `en_US-amy-low`. Loading takes about 6 s, so keep it loaded. Not done: choose a voice, check its license, and time the FLAC conversion.
  - Total: about 3.4–4.3 s, including an assumed 0.8 s to notice the end of speech, plus the assistant and network. The assistant's delay **wasn't measured** because OpenAI had no credits.
- **Make replies faster first** (goal: 3–4 s in total). Try speech-to-text made for short commands (goal: under 1 s), handle simple device commands without the LLM, and start speaking once the first sentence is ready. Cloud speech-to-text would send recordings off the network, so it needs Aidan's OK. Faster voice input over a WebSocket, instead of one upload per recording, would also help.
- **Speakers, in the order to try them.** Buy one returnable unit first.
  1. **Waveshare ESP32-S3-AUDIO-Board-EN** (no battery, $16–18 plus shipping). Owners report that it comes with a speaker, and one says a case too, but the package list doesn't mention either. Use [jyoushiki's firmware](https://github.com/jyoushiki/esphome-waveshare-esp32-s3-audio-va), which has echo cancellation and four wake words, and start with only "OK Nabu". Mute is software only. Owner reports are mixed (quiet mic, trouble with music, crashes on some firmware). The ready-made firmware has no API encryption, no update password was found, and its `start_va` action can turn on the mic. For daily use, build our own on the PC with a key and update password for each board and without that action.
  2. **Home Assistant Voice Preview Edition** ($59–69; ameriDroid had it on preorder with no date). It has an XMOS audio chip, a physical mic mute and an encrypted API. Its wake word isn't perfect either. One reviewer, without giving a test method, reported missing under 5% at 3 m in a quiet room and 20–25% with a range hood on.
  3. **Pi Zero 2 W** with a mic and speaker, running openWakeWord. This gives the most control and takes the most setup.
  - **Not PineVoice** ($50) for wake words. It uses Wyoming, which is simpler to connect but has no login or encryption. No echo cancellation was found, one owner's wake word never worked, and reports conflict on whether retail units can be reflashed. It could still work as a push-to-talk speaker.
- **Home Assistant probably isn't needed** for the first two. Both use ESPHome's native API (port 6053), which `aioesphomeapi` can use, and it can also set the Voice Preview Edition's encryption key. [voice-esp32-openclaw](https://github.com/darrenjrobinson/voice-esp32-openclaw) (MIT) does this on an ESP32-S3-BOX-3, but no example was found for either of these two. Only one voice client can connect to a speaker at a time. On the Waveshare and Voice Preview Edition, wake words start only once one connects, so they stop working if the hub is down.
- **What we'd build:** a separate voice service with CPU and memory limits. It would:
  - reconnect to speakers, notice the end of speech and limit recording length;
  - handle STT and TTS, and reuse the agent's `voice=true` reply mode if it fits;
  - serve replies as 48 kHz mono FLAC with a `Content-Length` (the example's speaker rejected chunked responses), using short-lived random links on a LAN-only port. Only the gateway publishes a port today, so this needs Aidan's OK;
  - know each speaker's room, and choose one when several hear the wake word (owners report 2–4 answering at once);
  - use a limited account with no access to fitness data or personal memory, and confirm sensitive actions. Keep speakers on a trusted network with no internet access.
- **Before buying more,** suggested targets for one speaker:
  - Wake word: at least 18 of 20 tries at 3, 6 and 10 ft in a quiet room, and 16 of 20 with music or TV on. Test music from the speaker itself and from another speaker separately, because echo cancellation only removes its own sound.
  - At most one false alarm a day, over several days with normal TV use.
  - 20 replies in a row without cutting out, freezing or setting off its own wake word.
  - Reconnects after the Wi-Fi, hub or speaker restarts, and runs for several days without crashing. Then test two speakers together.

### Devices and Zigbee

- Zigbee binding: pair a remote straight to a bulb so it works even if the hub is down.
- Scenes for groups and rooms.
- Power-on behaviour per bulb (what it does when power comes back). The old chips were removed because they did nothing; this would make them real.
- Automatic or scheduled firmware updates. Manual install from the device drawer already works.
- Device options in the drawer: render each device's `definition.options` from `bridge/devices` as inputs (plugs: `power_calibration`, `*_precision`, `state_action`; Hue bulbs: `transition`, `color_sync`; thermometer: `temperature_calibration` (in °F in the UI); Hue dimmer: `simulated_brightness`). Current values are in `bridge/info` → `config.devices[ieee]`; save with `bridge/request/device/options`.
- A collapsed "Zigbee details" section in the drawer, for debugging: network address, endpoints with input/output clusters, bindings, and configured reporting intervals (all in `bridge/devices` → `endpoints`; the gateway drops them today).
- Mesh info: a device's parent router and its neighbours' link LQI, from `bridge/request/networkmap`. It's slow (tens of seconds), so a "Scan network" button, not something that loads with the drawer.

- New device kinds in `getDeviceKind` and the routine editor, for when the hardware arrives: **cover** (blind/curtain motors: open, close, position) and **lock** (state, battery; unlocking from the agent or a routine must ask for confirmation, never happen silently).
- Buying note: IKEA's 2026 range is Matter over Thread, which Zigbee2MQTT can't pair. Some SONOFF plugs are Matter over Wi-Fi, which can't join either; their Zigbee models have "ZB" in the name. Check models on zigbee2mqtt.io before buying.

### Connections

- NWS active weather alerts → push to everyone (the home profile already stores the NWS grid).
- Calendar (phases 1–4 built: Radicale synced with the iPhone, assistant tools, birthdays, routine triggers/conditions). Still open, details under "Later" in [calendar.md](calendar.md):
  - **A Calendar tab**: an agenda list first, perhaps a "Today" strip on Home.
  - **A household calendar**: one calendar the whole household shares (Radicale's `[sharing]` or a linked collection, `from_file` rights, a `calendar` member permission). Decide whether it's wanted first.
- Wake-on-LAN: "turn on my PC" from the agent or a routine.
- Pi-hole (already on the Pi): "pause ad blocking for 5 minutes" as an agent tool, plus blocked-query stats.

### To-do list

- **A running to-do list in the app** (Aidan, 2026-12-03): add items quickly, tick them off, and let the assistant add, list, complete and remove them ("add milk to my list", "what's on my list?"). To decide: per person or shared, and whether to keep it in Radicale as CalDAV `VTODO`s, which the iPhone's Reminders app can sync like the calendar does, instead of a new table (a new table needs a migration). Agent tools would follow the calendar's pattern: a short `todo_*` set, with API-token chats only able to add.

### Digital wardrobe

- A wardrobe table, filled one item at a time in the UI or in bulk from a CSV import.

## On hold

Waiting on something outside the code:

- Roku (ECP) playback triggers: put the stick's play/pause/app state in the twin as `roku:<serial>` so device triggers can dim lights on play and raise them on pause. Small: a poller, `ROKU_HOST` in `.env`, and a picker entry. No card, agent tool or routine action, because the stick can't control TV power or volume and its remote already covers navigation. **On hold because there's no TV room with lights set up yet.**
- Health (CLAUDE.md, Health). The backend and the Health tab are deployed (2026-12-02). No watch for now (dropped 2026-12-02); sleep has a metric and the activity Shortcut can send it, but the iPhone alone no longer records sleep (2026-12-03), so nothing fills it without a watch.
  1. **Scale:** set up and running on the Pi since 2026-12-03 ([scale/README.md](../scale/README.md)); the first test weigh-ins were matched, with body composition, and Zigbee and Wi-Fi weren't affected. Keep it returnable until it has worked for several days, watching `docker logs home_scale` and Z2M's `NRestarts`. A "device not found" connect error right after a wake-up is harmless (the next advertisement gets through).
  2. iPhone activity Shortcut ([docs/iphone-shortcuts.md](iphone-shortcuts.md), section 6): steps and walking metrics verified 2026-12-03 (manual run, today and yesterday). Still to check: the alarm and 9 PM automations.

## Decided against

Dropped on purpose (2026-11-09), so they don't come back:

- Chat suggestion chips in the empty chat.
- An offline badge on device cards (the low-battery badge stays).
- Placing devices in Rooms by dragging or with a room picker (the select-room-then-tap flow is fine).
- An accessibility pass: focus rings, `aria-label`s, touch tooltips, Rooms toolbar sizes.
- Classifying remotes that have never been pressed.
- Warmth % in the agent's prompt.
- A confirmation on chat's clear-history button.
