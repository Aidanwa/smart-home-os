# iPhone Shortcuts: "Hey Siri, ask the house"

The hub accepts a personal API token in place of the browser's sign-in cookie, so an iPhone Shortcut can talk to the agent, run routines or switch devices. It works from the phone, the Apple Watch and CarPlay.

The hub is only reachable on the tailnet, so the phone needs Tailscale connected (the always-on VPN setting, or a "Connect Tailscale" action at the start of the Shortcut).

## 1. Make a token

Settings → Connections → API tokens → name it (e.g. "iPhone Shortcuts") → **Create token**, then copy it. It starts with `shos_` and is shown only once; if you lose it, revoke it and make another.

A token acts as you. It can do anything you can in the app except change your account, manage tokens, or read your health data (not even by asking the assistant: see section 2). One token can serve all your Shortcuts. Revoking it stops them all at once.

## 2. "Ask the house" (talk to the agent)

New Shortcut, named **Ask the house** (Siri runs a Shortcut by its name):

1. **Dictate Text** (Stop Listening: After Pause).
2. **Get Contents of URL**
   - URL: `https://<pi-host>.<tailnet>.ts.net:8000/api/agent/chat`
   - Method: POST
   - Headers: `Authorization` = `Bearer shos_…` (your token)
   - Request Body: JSON, with `text` = *Dictated Text* and `voice` = *true* (Boolean)
3. **Get Dictionary Value**: `response` from *Contents of URL*.
4. **Speak Text**: *Dictionary Value*. (Or **Show Result**, which Siri also reads aloud.)

"Hey Siri, ask the house" then asks what you want to say. With `voice: true` the agent answers in one or two plain sentences. Shortcuts have their own chat history for an hour, so a follow-up ("and the kitchen too") works, but it's kept apart from the app's chat: a token can't see what you said in the app. For the same reason, a token's chat can't read your health data back; if you've let the assistant use your health data, Siri can still log a coffee or a workout.

A reply that uses several tools can take several seconds; the hub waits up to 90 s.

## 3. Instant buttons (no agent)

These call the hub's REST API directly: faster, free and predictable. Use them for widgets, the Action Button, Control Center, Back Tap, a Watch complication or an NFC tag. Each is one **Get Contents of URL** action with the same `Authorization` header.

| What | Method and path | JSON body |
|---|---|---|
| Run a routine now | `POST /api/routines/<id>/run` | none |
| Set a device | `POST /api/devices/<ieee or name>/set` | e.g. `{"state": "OFF"}` or `{"state": "ON", "brightness": 120}` |
| Set a group | `POST /api/groups/<name>/set` | same as a device |

Routine ids are in the routine's URL in the app (`#routines/history/<id>`).

## 4. Arrive / leave home (presence)

Your phone tells the hub when you get home and when you leave. Routines can then start on "someone comes home", "everyone has left" or a person arriving, and check "nobody is home". Settings → Presence shows everyone's state and lets you fix it by hand.

Two automations (Shortcuts → Automation → New):

1. **Arrive** → your home location → **Run Immediately**. One action, **Get Contents of URL**:
   - URL: `https://<pi-host>.<tailnet>.ts.net:8000/api/presence/me`
   - Method: POST, header `Authorization` = `Bearer shos_…`
   - Request Body: JSON, `state` = `home`
2. **Leave** → the same, with `state` = `away`.
3. Optional backup: **Wi-Fi** → joins your home network → the same request as Arrive, with `source` = `wifi` added to the body. Only for arriving: phones drop Wi-Fi when they sleep, so "leaves Wi-Fi" isn't a reliable signal for leaving.

Test each by tapping the automation's play button and watching Settings → Presence. Location automations are the ones iOS is most likely to ask about before running; if yours shows a confirmation, check that **Run Immediately** is selected and **Notify When Run** is off.

How it behaves:
- A repeat of the current state is ignored, so the Wi-Fi backup and the location automation can both fire without running anything twice.
- Only people whose phone reports count towards "anyone" and "everyone". Someone who never set this up isn't treated as away.
- The routine editor waits 5 minutes on "leaves" triggers by default, so a phone briefly crossing the edge of the home zone doesn't fire them.
- If a phone dies, its last state stays. Fix it in Settings → Presence; the phone takes over again on its next report.

## 5. Automations

Shortcuts → Automation can run any of the above with no tap, e.g.:

- **Alarm** "When my alarm is stopped" → run the morning routine.
- **Sleep Focus** turns on → run the bedtime routine.
- **CarPlay** connects → "on my way home" lights.
- **NFC** tag by the bed or door → run a routine.

Set each to **Run Immediately** where iOS offers it. Location (Arrive/Leave) automations are the ones most likely to ask for confirmation; test before relying on one.

## 6. Health data

Health data is private to you. Tokens can **add** readings but never read them back, not even through the assistant; reading needs the app.

**First:** turn on Settings → Account → **Health**. While it's off the hub refuses health data (403 "Health is turned off for this account").

Time outside needs nothing extra: it comes from the Arrive/Leave automations in section 4. Weigh-ins come from the scale (`scale/README.md`).

### Activity from the Health app

One Shortcut sends each day's steps, walking distance, flights climbed, walking speed and step length, and the night that ended that morning. It sends today and yesterday every time, so a run that happens while the phone is locked (when iOS won't let Shortcuts read Health) is made up by the next one. Sending a day again replaces its totals.

New Shortcut, named **Send health to the house**:

1. **Repeat** 2 times. Inside the repeat:
   1. **Calculate**: *Repeat Index* − 1. (0 = today, 1 = yesterday.)
   2. **Adjust Date**: Subtract *Calculation Result* days from *Current Date*.
   3. **Adjust Date**: Get Start of Day of *Adjusted Date*. Rename the result (tap it → Rename) to **Day start**.
   4. **Adjust Date**: Add 1 day to *Day start*. Rename it **Day end**.
   5. **Find Health Samples** where Type is **Steps** and Start Date is between *Day start* and *Day end*. Turn Limit off.
   6. **Calculate Statistics**: Sum of *Health Samples*. Rename it **Steps**.
   7. Repeat steps 5 and 6 for:
      - **Walking + Running Distance** → Sum → **Distance**
      - **Flights Climbed** → Sum → **Flights**
      - **Walking Speed** → Average → **Speed**
      - **Walking Step Length** → Average → **Step length**
   8. Sleep (skip this step, and leave `sleep_start`/`sleep_end` out of the body, if Health has no Sleep data). The iPhone alone no longer records sleep; it needs an Apple Watch or another app that writes Sleep Analysis to Health.
      1. **Adjust Date**: Add 14 hours to *Day start*. Rename it **Sleep cutoff**.
      2. **Find Health Samples** where Type is **Sleep Analysis** and End Date is between *Day start* and *Sleep cutoff*, sorted by Start Date, Oldest First, Limit off. (Mornings only, so an afternoon nap isn't counted as the night.)
      3. **Text** (leave it empty) → **Set Variable** *Sleep start*. Then the same for *Sleep end*. A night with nothing recorded sends these blank, which the hub skips.
      4. **If** *Health Samples* has any value:
         - **Get First Item** from *Health Samples* → **Get Details of Health Sample**: Start Date → **Format Date**: ISO 8601, Include ISO 8601 Time on → **Set Variable** *Sleep start*.
         - **Get Last Item** from *Health Samples* → **Get Details of Health Sample**: End Date → **Format Date**: ISO 8601, Include ISO 8601 Time on → **Set Variable** *Sleep end*.
      5. **End If**.
   9. **Format Date**: *Day start*, Date Format Custom, `yyyy-MM-dd`, no time.
   10. **Get Contents of URL**:
      - URL: `https://<pi-host>.<tailnet>.ts.net:8000/api/health/day`
      - Method: POST, header `Authorization` = `Bearer shos_…`
      - Request Body: JSON, with these fields:

        | Key | Type | Value |
        |---|---|---|
        | `day` | Text | *Formatted Date* |
        | `steps` | Number | *Steps* |
        | `walking_distance` | Number | *Distance* |
        | `distance_unit` | Text | `mi` (or `km`) |
        | `flights` | Number | *Flights* |
        | `walking_speed` | Number | *Speed* |
        | `speed_unit` | Text | `mph` (or `km/h`) |
        | `step_length` | Number | *Step length* |
        | `length_unit` | Text | `in` (or `cm`) |
        | `sleep_start` | Text | *Sleep start* |
        | `sleep_end` | Text | *Sleep end* |

   The units must match what the Health app shows for each (Health → Browse → Activity / Mobility). The hub converts them.

   Sleep is saved as time in bed, from the first sample's start to the last one's end (getting up in the night is included), and counts towards the morning it ends. It shows in Health → Trends. A 422 "it ends on …" means the night picked doesn't end on that day.
2. End Repeat.

Run it once by hand. The reply is `{"day": …, "added": …, "replaced": …}`; a 422 says which value it didn't accept. A day with nothing recorded sends blanks, which the hub skips.

Then two automations (Shortcuts → Automation → New), each running **Send health to the house** with **Run Immediately** on and **Notify When Run** off:
- **Alarm** → "Is Stopped" (any alarm): yesterday's last steps arrive in the morning.
- **Time of Day** → 9:00 PM, daily.

### Quick logs

For a widget, the Action Button or Back Tap. Each is one **Get Contents of URL**, POST `https://<pi-host>.<tailnet>.ts.net:8000/api/health/samples` with the token header and a JSON body:

| Shortcut | JSON body |
|---|---|
| Coffee | `samples` = a list with one dictionary: `metric` = `caffeine`, `value` = `95` (Number, mg), `label` = `coffee` |
| A drink | the same with `metric` = `alcohol`, `value` = `1` (standard drinks), `label` = e.g. `beer` |
| Water | the same with `metric` = `water`, `value` = `1` (8 oz glasses), `label` = e.g. `glass` |
| Creatine | the same with `metric` = `creatine`, `value` = `5` (grams) |
| Protein | the same with `metric` = `protein_intake`, `value` = grams of protein, `label` = e.g. `shake` |
| Check-in | three dictionaries in `samples`, `mood`, `energy` and `stress`, each with a `value` from 1 to 5. Use **Choose from Menu** (1–5) three times, before the request. |
| Screen time | `metric` = `screen_time`, `value` = the day's total in minutes, `key` = `screen_time:` + the date as `yyyy-MM-dd`. Shortcuts can't read Screen Time, so use **Ask for Input** and type the number from Settings → Screen Time. A 10 PM Time of Day automation can start it; it will wait for you to type. |

In Get Contents of URL, `samples` is an **Array** field whose items are **Dictionary**. Or build the body with a **Text** action holding the JSON, then **Get Dictionary from Input**, and pass that as the request body (File).

The general form is `{"samples": [{"metric": "...", "value": 123, "start": "<ISO time>", "label": "...", "key": "..."}]}`. Only `metric` and `value` are required; `start` defaults to now, and a `key` makes a resend replace the earlier value. Units are kg, metres, m/s, mg and minutes. `GET /api/health/metrics` (in the app) lists every metric.

## 7. Calendar

Your calendar syncs with the Calendar app on its own once the account is added (Settings → Connections → **Calendar** → Add to iPhone), so most of it needs no Shortcut: Siri adds events to it like to any other calendar. Tokens can **add** events and birthdays but never read them back.

### Import birthdays from Contacts

Copies every contact's birthday into your **Birthdays** calendar, each as a yearly all-day event with reminders a week before and on the day (at 9:00). Run it again whenever you like: people already there are updated, never duplicated, and their notes and reminders are kept. It never deletes anything.

New Shortcut, named **Send birthdays to the house**:

1. **Find Contacts** where **Birthday** *is after* 1 January 1600, Limit off. This picks only contacts with a birthday, including ones saved without a year, so no If is needed.
2. **Repeat with Each** item in *Contacts*. Inside the repeat:
   1. **Format Date**: *Repeat Item* → Birthday (tap *Repeat Item* and pick Birthday), Date Format Custom, `yyyy-MM-dd`. A contact saved without a year comes through as 1604 or this year; the hub treats both as "year unknown".
   2. **Dictionary** with two Text keys: `name` = *Repeat Item* → Name, `birthday` = *Formatted Date*.
   3. **Add to Variable** *People*.
3. **End Repeat**.
4. **Get Contents of URL**:
   - URL: `https://<pi-host>.<tailnet>.ts.net:8000/api/calendar/birthdays/import`
   - Method: POST, header `Authorization` = `Bearer shos_…`
   - Request Body: JSON, one key `people` (type Text or Array; both work), set to the *People* variable token, not the word "People".
5. **Show Result** (optional): it answers with how many were added, updated and unchanged, and the names whose date couldn't be read.

If the hub answers "No people found… text of 0 characters", *People* was empty: put a **Quick Look** of *People* before step 4 to check, and make sure step 1 found contacts (Shortcuts needs Contacts access). Any capitalisation of `name`/`birthday` works, and so do `full name` and `birthdate`.

The birthday's title is "<name>’s birthday". To change one later, edit it in the Calendar app, or ask the assistant (with Settings → Agent → Calendar on): "Sam's birthday is the 5th, not the 4th", "remember Sam wants a Kindle".

## 8. To-do list

Tokens can **add** to-dos but never read them back. New Shortcut, named **Add to my list**:

1. **Ask for Input** (Text): "What do you need to do?"
2. **Get Contents of URL**: POST `https://<pi-host>.<tailnet>.ts.net:8000/api/todos`, header `Authorization` = `Bearer shos_…`, Request Body JSON with `title` = *Provided Input*. Optional keys: `importance` (`A`–`E`, default `B`), `effort` (`easy`/`medium`/`hard`), `due_date` (`yyyy-MM-dd`), `notes`.

Say "Add to my list" to Siri to run it. Rank it later in the To-do tab. With Settings → Agent → To-do list on, "Ask the house" can also add ("add renew passport, A, due Friday").

## Troubleshooting

- **401 "API token not recognised"**: the token was revoked or mistyped. Check there's exactly one space after `Bearer`.
- **403 "Health is turned off for this account"**: turn it on in Settings → Account.
- **The request hangs or can't connect**: Tailscale isn't connected on the phone.
- **"Agent orchestration container unreachable"**: the agent is restarting (normal for ~40 s after a deploy).
