# Muscles worked

Status: **built** (2026-12-07): the catalogue, 143 default exercises with reviewed muscles, the muscle picker (Workouts → Exercises), and the Muscles page (`#health/muscles`) with the body map, targets and balance pairs. Still open: the ideas under "Feature ideas".

Goal: every exercise records which muscles it works, down to the head or part a lift targets
(lateral raise → shoulders → lateral deltoid), and the Health tab shows how much each muscle got over
a week or a month against a target, so gaps and overdone muscles stand out.

## Where it lives

- `health/muscles.py`: the catalogue (groups → muscles → heads), the old-name aliases, counting
  (`set_shares`, `tally`), targets and the balance pairs. No I/O.
- `health/exercises.py`: the 143 defaults with their muscles. `health/exercises_legacy.py`: the
  lists the built-ins had before, for converting stored rows.
- `api/health_routes.py`: `ExerciseIn` validates muscles (`muscles.check`), `/metrics` serves the
  tree as `exercise_options.muscles`, `_upgrade_muscles` converts old rows when a list is read.
- `api/health_muscle_routes.py`: `GET /api/health/muscles?days=` (browser, or the assistant with health
  access) and `PUT /api/health/muscles/targets` (browser only).
- Assistant: `health_get` with `muscles: true` returns the report trimmed (per group: sets a week,
  target, status, days since, per-head split, top exercises; the balance pairs), so "what have I
  been neglecting this month?" works. `health_exercise` lists the exercise's muscles,
  `health_exercise_save` adds an exercise or changes one (muscles included; it can't hide or delete), and
  `health_workout` can give a new exercise its muscles (`main`/`helps`, keys listed in
  `MUSCLE_KEYS` in the agent's `tools/health_api.py`: keep in step with the catalogue).

## On the page

- **Missing muscles:** strength exercises logged in the range with no muscles set are listed at the
  top (`unset`); tapping one opens the muscle picker. Past sets count once saved.
- **Easy sets:** an exercise logged at effort 5 or below (`EASY_EFFORT`) counts half
  (`EASY_FACTOR`); effort is per exercise in a workout, so all its sets do. No effort counts in
  full. Each group says how many of its sets were easy, and the summary line gives the total.
  Balance pairs use the same weighting.
- **Times a week:** days a week a group got at least 1 set (`HIT_SETS`, so a single helper set
  doesn't count as training it).
- **Where the sets came from:** in an opened group, each muscle and head opens to the exercises that
  gave it sets in the range (`Tally.sources`): sets credited, main or helping, and how many were
  easy. "Rotator cuff 1.5" → "Face pull, helps, 1.5 sets".
- **Weekly chart** (only in an opened group): sets in each of the last 12 seven-day windows ending
  today, against the target band; the newest bar is the 7-day number.
- **Could help** (only in an opened group that's under): up to 5 of the person's own exercises that
  work it, main movers first, then the ones done most in the last 12 weeks. Just a list; nothing
  starts a workout.
- **Warm-ups** don't count: a set marked warm-up in the logger (tap its number) is left out.
- **Drop sets** count once: a set and its drops (the ↓ rows) are one set.
- Frontend: `components/health/muscles.ts` (types, the tree), `MusclePicker.tsx` (in Workouts →
  Exercises), `MusclesView.tsx` and `BodyMap.tsx` (the Muscles tab).

The data stays in `health_exercises.primary_muscles` / `secondary_muscles` (JSONB lists): no new table.

## Two separate ideas: where, and how much

- **Where** (the hierarchy you described: major = group, minor = head). Stored as the most
  specific name; the group comes from the catalogue. "Biceps brachii" on its own means both heads.
- **How much** (already there: primary = the main mover, secondary = helps). A lateral raise is
  *primary* lateral deltoid, *secondary* upper trapezius and anterior deltoid.

Both together: an exercise lists muscles at whatever depth is right, each as primary or secondary.

## The catalogue (`health/muscles.py`, new)

Each entry: key, common name, anatomical name, group, parent (for heads). The UI shows the common
name with the anatomical one underneath ("Side delts · lateral deltoid").

| Group | Muscle | Heads / parts |
|---|---|---|
| Chest | Pectoralis major | Clavicular head (upper chest), sternocostal head (mid and lower chest) |
| Shoulders | Deltoid | Anterior (front), lateral (side), posterior (rear) |
| Shoulders | Rotator cuff | (one entry: infraspinatus, teres minor, supraspinatus, subscapularis) |
| Arms | Biceps brachii | Long head, short head |
| Arms | Brachialis | |
| Arms | Triceps brachii | Long head, lateral head, medial head |
| Forearms | Brachioradialis | |
| Forearms | Wrist flexors, wrist extensors | |
| Back | Latissimus dorsi (lats) | |
| Back | Trapezius | Upper, middle, lower |
| Back | Rhomboids | |
| Back | Teres major | |
| Back | Erector spinae (lower back) | |
| Core | Rectus abdominis (abs) | |
| Core | Obliques | |
| Core | Transverse abdominis | |
| Hips | Gluteus maximus | |
| Hips | Gluteus medius and minimus | (one entry: the side of the hip; abduction) |
| Hips | Hip flexors (iliopsoas) | |
| Hips | Adductors | |
| Thighs | Quadriceps | Rectus femoris, vastus lateralis, vastus medialis, vastus intermedius |
| Thighs | Hamstrings | Biceps femoris, semitendinosus, semimembranosus |
| Lower legs | Calves | Gastrocnemius, soleus |
| Lower legs | Tibialis anterior | |

About 45 entries in 11 groups. Neck is left out (add later if wanted). `cardio` stops being a muscle:
`kind = "cardio"` already says it.

### Examples (the new defaults)

| Exercise | Primary | Secondary |
|---|---|---|
| Dumbbell curl | Biceps brachii (both heads) | Brachialis, brachioradialis |
| Incline dumbbell curl *(new)* | Biceps long head | Brachialis |
| Preacher curl *(new)* | Biceps short head | Brachialis |
| Hammer curl | Brachialis, brachioradialis | Biceps brachii |
| Lateral raise | Lateral deltoid | Upper trapezius, anterior deltoid |
| Face pull | Posterior deltoid | Middle trapezius, rhomboids, rotator cuff |
| Incline barbell press | Pec clavicular head, anterior deltoid | Triceps brachii |
| Flat bench press | Pectoralis major (sternocostal head) | Anterior deltoid, triceps brachii |
| Overhead triceps extension *(new)* | Triceps long head | |
| Triceps pushdown | Triceps lateral and medial heads | |
| Leg extension | Quadriceps (all four) | |
| Back squat | Quadriceps, gluteus maximus | Adductors, erector spinae |
| Romanian deadlift | Hamstrings, gluteus maximus | Erector spinae, wrist flexors |
| Standing calf raise | Gastrocnemius | Soleus |
| Seated calf raise *(new)* | Soleus | Gastrocnemius |

Every default gets reviewed this way when it's built. Where an exercise splits its work between
heads only slightly, it lists the parent muscle, not a guess at a head.

## Counting (`health/muscle_volume.py`, new)

- The unit is **sets**, not weight × reps: tonnage can't be compared between a leg press and a
  lateral raise.
- A logged strength set (one with reps) counts **1 for each primary muscle and 0.5 for each
  secondary** ("fractional sets", the usual way to count indirect work).
- A parent muscle counts for every head under it: a curl set is 1 for the long head and 1 for the short head.
- A **group's** total counts each set once, at its highest role. A set that hits the long head and the
  brachialis is 1 for Arms, not 2.
- Cardio entries don't count towards sets. They're shown separately as minutes, for the legs.
- Not counted: sets with no reps, warm-up sets (`health_sets.warmup`, also kept out of records), and
  drops (`health_sets.is_drop`): a set with its drops counts as one set. Drops add to volume but not
  to records (e1RM, top weight, best reps).

## Coverage view

`GET /api/health/muscles?days=7|28|90`. Health on, browser session or the assistant with health
access (numbers only). For each group and muscle, it returns:
- sets per week (averaged over the range);
- days since it was last trained;
- the target band;
- the status: `under`, `in range`, `over`, or `ignored`.

**Targets.** The default is 10–20 sets a week for the six major groups (chest, shoulders, back,
glutes, quads, hamstrings) and 5–10 for the minor ones, from the 10–20 range usually quoted for
building muscle. Heads have no target of their own: they're shown as a split of the group ("Shoulders 14
sets: front 8, side 4, rear 2"), which is where an imbalance shows. Each person can change a group's
band or ignore it (`ui_settings.muscle_targets`, so no migration). An ignored group isn't flagged.

**Balance ratios**, a few pairs worth flagging when they drift past about 1.5 : 1:
- push vs pull sets;
- quads vs hamstrings;
- front vs rear delts;
- chest vs upper back (rhomboids, middle trapezius and lats).

**Where it shows:** a "Muscles" page (`#health/muscles`), linked from Trends and the Workouts tab.
- **First version:** a list of groups as bars against their target band (under / in range / over
  colours), each opening to show its heads and last-trained dates. A 7 / 28 / 90-day switch.
- **Second version:** a front and back body map (our own SVG, no library) shaded by sets, tap a muscle
  for its numbers and the exercises that hit it.

## Changing the stored names

The old names in existing rows are converted in code, the next time a person's exercise list is
read (`_upgrade_muscles`; no migration):
- Built-in exercises (`builtin_key` set) whose muscles still equal the old defaults are rewritten with
  the new detailed defaults.
- Anything else (custom exercises, or edited ones) maps name by name to the parent muscle:
  - `chest` → pectoralis major;
  - `front_delts` / `side_delts` / `rear_delts` → the deltoid heads;
  - `upper_back` → rhomboids + middle trapezius;
  - `traps` → trapezius;
  - `lower_back` → erector spinae;
  - `glutes` → gluteus maximus;
  - `cardio` → dropped.
- New default exercises (incline curl, preacher curl, overhead extension, seated calf raise, and a
  few others found while reviewing) are added to existing lists by `builtin_key`, as new defaults
  are today.

The API keeps accepting the old names as aliases for a while, so nothing sending them breaks.

## Phases

1. **Catalogue and data** (built).
2. **Editor** (built): the muscle picker in Workouts → Exercises, the main muscles under each name.
   Not yet: a muscle filter in the logger's exercise picker.
3. **Coverage** (built): the Muscles tab, with the body map, targets, ignores and balance pairs.
4. **More** (each optional; see ideas below).

## Feature ideas

- **Body map** heat map, front and back (the second version above).
- **Days since:** a "ready to train" list built from last-trained dates ("Legs: 6 days").
- **Template and workout preview:** before starting a saved workout, the muscles it covers. After
  finishing, the analysis lists the sets per muscle this session.
- **Weekly recap lines** (`health_recap_lines`): "Most trained: chest (16 sets)", "Behind:
  hamstrings (4 of 10)".
- **Reminder** (a `health:` preset): "You haven't trained legs in 7 days".
- **Routine condition:** a new health measure, "sets for a muscle group this week", so the existing
  health condition can use it.
- **Unilateral and per-side:** a later idea if left/right imbalance matters (it needs a per-side flag on sets).

## Decided (2026-12-04)

- Targets: 10–20 sets a week for major groups, 5–10 for minor ones; adjusted per person from there.
- A secondary muscle counts half a set.
- The body map came with the Muscles page.
