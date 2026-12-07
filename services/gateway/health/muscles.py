"""Muscles: the catalogue exercises use, and the weekly set counts behind the Muscles page.

Three levels (docs/muscles.md):
  group   what people train and set targets for (Chest, Shoulders, Biceps, ...); major or minor
  muscle  an entry an exercise can list (Deltoid, Lats, Gluteus maximus, ...)
  head    a part of a muscle (the deltoid's front, side and rear heads), listed on its own when an
          exercise favours it. Listing the parent muscle means all of its heads.

An exercise lists entries as primary (the main movers) or secondary (they help). A logged strength
set counts 1 for each primary and 0.5 for each secondary ("fractional sets"), credited to every head
the entry covers. A group's count takes each set once, at its highest share, so a curl isn't counted
twice for Biceps because it lists both the biceps and the brachialis.

Pure: no I/O. api/health_muscle_routes.py reads the workouts and the person's targets.
"""
from dataclasses import dataclass, field
from datetime import date

PRIMARY = 1.0
SECONDARY = 0.5

# (key, name, major). Default weekly targets: major 10-20 sets, minor 5-10 (each person can change
# them or ignore a group: ui_settings.muscle_targets).
GROUPS = [
    ("chest", "Chest", True),
    ("shoulders", "Shoulders", True),
    ("back", "Back", True),
    ("glutes", "Glutes", True),
    ("quads", "Quads", True),
    ("hamstrings", "Hamstrings", True),
    ("biceps", "Biceps", False),
    ("triceps", "Triceps", False),
    ("forearms", "Forearms", False),
    ("traps", "Traps", False),
    ("lower_back", "Lower back", False),
    ("core", "Core", False),
    ("hips", "Hips and adductors", False),
    ("calves", "Calves and shins", False),
]
GROUP_NAMES = {k: n for k, n, _ in GROUPS}
MAJOR = {k for k, _, major in GROUPS if major}
DEFAULT_TARGET = {True: (10, 20), False: (5, 10)}


@dataclass(frozen=True)
class Muscle:
    key: str
    name: str        # what people call it
    anatomy: str     # the anatomical name
    group: str
    parent: str | None = None


_M = Muscle
CATALOGUE: list[Muscle] = [
    _M("pec_major", "Chest", "Pectoralis major", "chest"),
    _M("pec_clavicular", "Upper chest", "Clavicular head", "chest", "pec_major"),
    _M("pec_sternal", "Mid and lower chest", "Sternocostal head", "chest", "pec_major"),
    _M("serratus_anterior", "Serratus", "Serratus anterior", "chest"),

    _M("deltoid", "Delts", "Deltoid", "shoulders"),
    _M("delt_front", "Front delts", "Anterior deltoid", "shoulders", "deltoid"),
    _M("delt_side", "Side delts", "Lateral deltoid", "shoulders", "deltoid"),
    _M("delt_rear", "Rear delts", "Posterior deltoid", "shoulders", "deltoid"),
    _M("rotator_cuff", "Rotator cuff", "Infraspinatus, teres minor, supraspinatus, subscapularis", "shoulders"),

    _M("lats", "Lats", "Latissimus dorsi", "back"),
    _M("teres_major", "Teres major", "Teres major", "back"),
    _M("rhomboids", "Rhomboids", "Rhomboid major and minor", "back"),
    _M("trapezius", "Traps", "Trapezius", "traps"),
    _M("traps_upper", "Upper traps", "Upper trapezius", "traps", "trapezius"),
    _M("traps_mid", "Middle traps", "Middle trapezius", "back", "trapezius"),
    _M("traps_lower", "Lower traps", "Lower trapezius", "back", "trapezius"),

    _M("biceps_brachii", "Biceps", "Biceps brachii", "biceps"),
    _M("biceps_long", "Biceps long head", "Long head (outer)", "biceps", "biceps_brachii"),
    _M("biceps_short", "Biceps short head", "Short head (inner)", "biceps", "biceps_brachii"),
    _M("brachialis", "Brachialis", "Brachialis", "biceps"),

    _M("triceps_brachii", "Triceps", "Triceps brachii", "triceps"),
    _M("triceps_long", "Triceps long head", "Long head", "triceps", "triceps_brachii"),
    _M("triceps_lateral", "Triceps lateral head", "Lateral head", "triceps", "triceps_brachii"),
    _M("triceps_medial", "Triceps medial head", "Medial head", "triceps", "triceps_brachii"),

    _M("brachioradialis", "Brachioradialis", "Brachioradialis", "forearms"),
    _M("wrist_flexors", "Forearm flexors (grip)", "Wrist and finger flexors", "forearms"),
    _M("wrist_extensors", "Forearm extensors", "Wrist and finger extensors", "forearms"),

    _M("erector_spinae", "Lower back", "Erector spinae", "lower_back"),

    _M("rectus_abdominis", "Abs", "Rectus abdominis", "core"),
    _M("obliques", "Obliques", "External and internal obliques", "core"),
    _M("transverse_abdominis", "Deep core", "Transverse abdominis", "core"),

    _M("glute_max", "Glutes", "Gluteus maximus", "glutes"),
    _M("glute_med", "Side glutes", "Gluteus medius and minimus", "glutes"),

    _M("hip_flexors", "Hip flexors", "Iliopsoas", "hips"),
    _M("adductors", "Inner thighs", "Adductors", "hips"),

    _M("quadriceps", "Quads", "Quadriceps", "quads"),
    _M("rectus_femoris", "Rectus femoris", "Rectus femoris (centre)", "quads", "quadriceps"),
    _M("vastus_lateralis", "Outer quad", "Vastus lateralis", "quads", "quadriceps"),
    _M("vastus_medialis", "Inner quad (teardrop)", "Vastus medialis", "quads", "quadriceps"),
    _M("vastus_intermedius", "Deep quad", "Vastus intermedius", "quads", "quadriceps"),

    _M("hamstrings", "Hamstrings", "Hamstrings", "hamstrings"),
    _M("biceps_femoris", "Outer hamstring", "Biceps femoris", "hamstrings", "hamstrings"),
    _M("semitendinosus", "Inner hamstring", "Semitendinosus", "hamstrings", "hamstrings"),
    _M("semimembranosus", "Deep inner hamstring", "Semimembranosus", "hamstrings", "hamstrings"),

    _M("gastrocnemius", "Calves", "Gastrocnemius", "calves"),
    _M("soleus", "Lower calves", "Soleus", "calves"),
    _M("tibialis_anterior", "Shins", "Tibialis anterior", "calves"),
]
BY_KEY = {m.key: m for m in CATALOGUE}
KEYS = tuple(BY_KEY)
CHILDREN: dict[str, list[str]] = {}
for _m in CATALOGUE:
    if _m.parent:
        CHILDREN.setdefault(_m.parent, []).append(_m.key)


def leaves(key: str) -> list[str]:
    """The entries a listed muscle stands for: its heads, or itself if it has none."""
    return CHILDREN.get(key) or [key]


def tree() -> list[dict]:
    """The catalogue for pickers: groups, each with its muscles and their heads."""
    out = []
    for g, name, major in GROUPS:
        muscles = [m for m in CATALOGUE if m.group == g and m.parent is None]
        # A head in another group than its parent (the middle and lower traps are Back) is listed
        # under its own group too, so every group shows what it covers.
        stray = [m for m in CATALOGUE if m.group == g and m.parent and BY_KEY[m.parent].group != g]
        out.append({
            "key": g, "name": name, "major": major,
            "muscles": [{"key": m.key, "name": m.name, "anatomy": m.anatomy,
                         "heads": [{"key": h, "name": BY_KEY[h].name, "anatomy": BY_KEY[h].anatomy}
                                   for h in CHILDREN.get(m.key, []) if BY_KEY[h].group == g]}
                        for m in muscles]
                       + [{"key": m.key, "name": m.name, "anatomy": m.anatomy, "heads": []} for m in stray],
        })
    return out


# ------------------------------------------------------------------ old names

# The names used before the catalogue (2026-12). Stored rows that still use them are converted when
# a person's exercise list is next read (api/health_routes._exercises).
LEGACY_ALIASES: dict[str, list[str]] = {
    "chest": ["pec_major"], "front_delts": ["delt_front"], "side_delts": ["delt_side"], "rear_delts": ["delt_rear"],
    "triceps": ["triceps_brachii"], "biceps": ["biceps_brachii"], "forearms": ["wrist_flexors"], "lats": ["lats"],
    "upper_back": ["rhomboids", "traps_mid"], "traps": ["traps_upper"], "lower_back": ["erector_spinae"],
    "abs": ["rectus_abdominis"], "obliques": ["obliques"], "glutes": ["glute_max"], "quads": ["quadriceps"],
    "hamstrings": ["hamstrings"], "adductors": ["adductors"], "calves": ["gastrocnemius", "soleus"], "cardio": [],
}


def from_legacy(names: list[str]) -> list[str]:
    """New keys for a list that may hold old names; unknown names are dropped."""
    out: list[str] = []
    for n in names or []:
        for k in (LEGACY_ALIASES[n] if n in LEGACY_ALIASES and n not in BY_KEY else [n] if n in BY_KEY else []):
            if k not in out:
                out.append(k)
    return out


def is_legacy(names: list[str]) -> bool:
    return any(n not in BY_KEY for n in names or [])


def check(names: list[str]) -> list[str]:
    """Validated, de-duplicated keys; old names are accepted and converted. Raises ValueError."""
    bad = [n for n in names if n not in BY_KEY and n not in LEGACY_ALIASES]
    if bad:
        raise ValueError(f"unknown muscle(s): {', '.join(bad)}")
    return from_legacy(names)


# ------------------------------------------------------------------ counting

def set_shares(primary: list[str], secondary: list[str]) -> dict[str, float]:
    """One set's share for each head (or headless muscle): 1 primary, 0.5 secondary, the higher wins."""
    out: dict[str, float] = {}
    for names, share in ((secondary, SECONDARY), (primary, PRIMARY)):
        for n in names or []:
            for leaf in leaves(n):
                out[leaf] = max(out.get(leaf, 0.0), share)
    return out


# An exercise logged at this effort (1-10) or lower counts half: easy sets build less. Effort is
# recorded per exercise in a workout, so all its sets count the same. No effort counts in full.
EASY_EFFORT = 5
EASY_FACTOR = 0.5
HIT_SETS = 1.0  # a day counts towards "times a week" for a group once it got this many sets


def set_factor(effort: int | None) -> float:
    return EASY_FACTOR if effort is not None and effort <= EASY_EFFORT else 1.0


@dataclass
class Tally:
    """Sets per head, per parent muscle and per group over a range, plus the last day each was hit,
    the exercises behind each group, the sets each group got per day, and its easy sets."""
    leaf: dict[str, float]
    muscle: dict[str, float]
    group: dict[str, float]
    last: dict[str, date]          # any key (leaf, parent or group) -> last day it got a share
    exercises: dict[str, dict[str, float]]  # group -> exercise name -> sets credited
    days: dict[str, dict[date, float]] = field(default_factory=dict)  # group -> day -> sets credited
    easy: dict[str, int] = field(default_factory=dict)  # group -> logged sets that counted at EASY_FACTOR
    # head or muscle key -> exercise name -> [sets credited, biggest share (1 main, 0.5 helps), easy sets]
    sources: dict[str, dict[str, list]] = field(default_factory=dict)

    def _source(self, key: str, name: str, share: float, credited: float, easy: int):
        row = self.sources.setdefault(key, {}).setdefault(name, [0.0, 0.0, 0])
        row[0] += credited
        row[1] = max(row[1], share)
        row[2] += easy

    def hit_days(self, group: str) -> int:
        return sum(1 for v in self.days.get(group, {}).values() if v >= HIT_SETS)


def tally(entries: list[tuple]) -> Tally:
    """entries: (day, exercise name, primary, secondary, logged sets[, effort]) for strength
    exercises. An easy exercise's sets count EASY_FACTOR each."""
    t = Tally({}, {}, {}, {}, {})

    def seen(key: str, day: date):
        if key not in t.last or t.last[key] < day:
            t.last[key] = day

    for day, name, primary, secondary, sets, *rest in entries:
        if sets <= 0:
            continue
        factor = set_factor(rest[0] if rest else None)
        n = sets * factor
        easy = sets if factor < 1 else 0
        shares = set_shares(primary, secondary)
        parents: dict[str, float] = {}
        groups: dict[str, float] = {}
        for leaf, share in shares.items():
            m = BY_KEY[leaf]
            t.leaf[leaf] = t.leaf.get(leaf, 0.0) + share * n
            t._source(leaf, name, share, share * n, easy)
            seen(leaf, day)
            if m.parent:
                parents[m.parent] = max(parents.get(m.parent, 0.0), share)
            groups[m.group] = max(groups.get(m.group, 0.0), share)
        for p, share in parents.items():
            t.muscle[p] = t.muscle.get(p, 0.0) + share * n
            t._source(p, name, share, share * n, easy)
            seen(p, day)
        for g, share in groups.items():
            t.group[g] = t.group.get(g, 0.0) + share * n
            seen(g, day)
            by_ex = t.exercises.setdefault(g, {})
            by_ex[name] = by_ex.get(name, 0.0) + share * n
            by_day = t.days.setdefault(g, {})
            by_day[day] = by_day.get(day, 0.0) + share * n
            if factor < 1:
                t.easy[g] = t.easy.get(g, 0) + sets
    return t


def targets(ui: dict) -> dict[str, dict]:
    """Each group's weekly band and whether it's ignored, from ui_settings.muscle_targets."""
    saved = ui.get("muscle_targets") if isinstance(ui.get("muscle_targets"), dict) else {}
    out = {}
    for g, _, major in GROUPS:
        lo, hi = DEFAULT_TARGET[major]
        s = saved.get(g) if isinstance(saved.get(g), dict) else {}
        try:
            lo = float(s.get("min", lo))
            hi = float(s.get("max", hi))
        except (TypeError, ValueError):
            pass
        out[g] = {"min": lo, "max": max(lo, hi), "ignored": s.get("ignored") is True,
                  "custom": bool(s) and (s.get("min"), s.get("max")) != (None, None)}
    return out


def status(per_week: float, band: dict) -> str:
    if band["ignored"]:
        return "ignored"
    if per_week < band["min"]:
        return "under"
    if per_week > band["max"]:
        return "over"
    return "ok"


# Pairs that are worth keeping roughly even. (key, name, side A, side B); a side is a group, or a
# head or muscle key prefixed with "m:", or "cat:<category>" for exercise categories.
RATIOS = [
    ("push_pull", "Push vs pull", ("Push", "cat:push"), ("Pull", "cat:pull")),
    ("chest_back", "Chest vs back", ("Chest", "chest"), ("Back", "back")),
    ("quads_hamstrings", "Quads vs hamstrings", ("Quads", "quads"), ("Hamstrings", "hamstrings")),
    ("front_rear_delts", "Front vs rear delts", ("Front delts", "m:delt_front"), ("Rear delts", "m:delt_rear")),
    ("biceps_triceps", "Biceps vs triceps", ("Biceps", "biceps"), ("Triceps", "triceps")),
]
RATIO_LIMIT = 1.5
RATIO_MIN_SETS = 4  # per week, both sides together: below this there's too little to judge
