"""Every metric health_samples can hold. Adding one here needs no migration.

Each metric has one stored unit. agg says how a day's readings combine: sum (steps, coffees),
avg (mood, walking speed) or last (weight). manual: may be sent by the app, a Shortcut or the
assistant; the others only come from the scale or are worked out by the hub.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str
    unit: str
    agg: str  # sum | avg | last
    lo: float
    hi: float
    manual: bool = True
    integer: bool = False
    has_end: bool = False  # a span (sleep): end time required


_ALL = [
    # body: weight can also be typed in; the rest come from the scale's impedance (health/scale.py)
    Metric("weight", "kg", "last", 10, 400),
    Metric("bmi", "kg/m2", "last", 5, 100, manual=False),
    Metric("body_fat", "%", "last", 1, 80, manual=False),
    Metric("fat_free_mass", "kg", "last", 5, 300, manual=False),
    Metric("subcutaneous_fat", "%", "last", 0, 80, manual=False),
    Metric("visceral_fat", "level", "last", 0, 60, manual=False),
    Metric("body_water", "%", "last", 10, 90, manual=False),
    Metric("bmr", "kcal", "last", 300, 6000, manual=False),
    Metric("skeletal_muscle", "%", "last", 5, 90, manual=False),
    Metric("muscle_mass", "kg", "last", 5, 300, manual=False),
    Metric("bone_mass", "kg", "last", 0.1, 20, manual=False),
    Metric("protein", "%", "last", 1, 50, manual=False),
    Metric("metabolic_age", "years", "last", 5, 120, manual=False),
    # activity (the iPhone's Health app, sent by a Shortcut as daily totals or averages)
    Metric("steps", "count", "sum", 0, 200_000, integer=True),
    Metric("walking_distance", "m", "sum", 0, 300_000),
    Metric("walking_speed", "m/s", "avg", 0, 5),
    Metric("step_length", "m", "avg", 0, 2.5),
    Metric("flights", "count", "sum", 0, 1000, integer=True),
    # drinks
    Metric("caffeine", "mg", "sum", 0, 2000),
    Metric("alcohol", "drinks", "sum", 0, 50),  # standard drinks (14 g of alcohol)
    Metric("water", "glasses", "sum", 0, 50),  # 8 fl oz (about 240 ml) each
    # supplements, logged like drinks (health/drinks.py)
    Metric("creatine", "g", "sum", 0, 100),
    # protein eaten, logged like drinks; "protein" above is the scale's body composition %
    Metric("protein_intake", "g", "sum", 0, 1000),
    # check-in, 1-5 each
    Metric("mood", "score", "avg", 1, 5, integer=True),
    Metric("energy", "score", "avg", 1, 5, integer=True),
    Metric("stress", "score", "avg", 1, 5, integer=True),
    # time
    Metric("screen_time", "min", "sum", 0, 1440),
    Metric("time_outside", "min", "sum", 0, 1440, manual=False),  # from home/away history (health/outside.py)
    # time in bed from the iPhone's Sleep data (POST /day), counted towards the morning it ends
    Metric("sleep", "min", "sum", 0, 1440, has_end=True),
    # a day marked as a planned rest day (value 1), which ticks off the workout task; only
    # PUT /api/health/rest-day writes it (health/tasks.py)
    Metric("rest_day", "day", "last", 1, 1, manual=False, integer=True),
    # a fitness test's VO2 max estimate, linked to its run (health/cardio.py); only POST /fitness-test writes it
    Metric("vo2max_test", "ml/kg/min", "last", 5, 100, manual=False),
]

METRICS: dict[str, Metric] = {m.key: m for m in _ALL}

# BodyMetrics.as_dict() names (health/body_metrics.py) -> our keys. Its 0-100 "scores" are left out.
BODY_METRICS = {
    "body_mass_index": "bmi",
    "body_fat_percentage": "body_fat",
    "fat_free_weight": "fat_free_mass",
    "subcutaneous_fat_percentage": "subcutaneous_fat",
    "visceral_fat_value": "visceral_fat",
    "body_water_percentage": "body_water",
    "basal_metabolic_rate": "bmr",
    "skeletal_muscle_percentage": "skeletal_muscle",
    "muscle_mass": "muscle_mass",
    "bone_mass": "bone_mass",
    "protein_percentage": "protein",
    "metabolic_age": "metabolic_age",
}

# Goals a person can set (health_profiles.goals), and what routine conditions can compare to them.
GOALS = {
    "journal_words": (1, 10_000),       # words per day; one handwritten page is about 250
    "workouts_per_week": (1, 21),
    "outside_minutes": (1, 1440),       # per day
    "steps": (1, 100_000),              # per day
    "water_glasses": (1, 40),           # per day
    "creatine_grams": (1, 50),          # per day
    "protein_grams": (1, 500),          # per day
    "cardio_minutes": (1, 2000),        # per week, hard minutes counted double (health/cardio.py)
}
DEFAULT_GOALS = {"journal_words": 250, "cardio_minutes": 150}

SOURCES = ("scale", "shortcut", "app", "assistant", "derived")


def check_value(metric: Metric, value: float) -> str | None:
    """None if the value is allowed, else why not."""
    if not metric.lo <= value <= metric.hi:
        return f"{metric.key} must be between {metric.lo:g} and {metric.hi:g} {metric.unit}"
    if metric.integer and value != int(value):
        return f"{metric.key} must be a whole number"
    return None
