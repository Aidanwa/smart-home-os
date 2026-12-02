"""The default exercise list, copied into each person's own list (health_exercises) the first time
they use it. They can rename, recategorise and hide them, and add their own.

category: push | pull | legs | core | full_body | cardio. Muscles use the names in MUSCLES.
"""
KINDS = ("strength", "cardio")
CATEGORIES = ("push", "pull", "legs", "core", "full_body", "cardio")
EQUIPMENT = ("barbell", "dumbbell", "machine", "cable", "bodyweight", "kettlebell", "band", "other")
MUSCLES = (
    "chest", "front_delts", "side_delts", "rear_delts", "triceps", "biceps", "forearms", "lats", "upper_back",
    "traps", "lower_back", "abs", "obliques", "glutes", "quads", "hamstrings", "adductors", "calves", "cardio",
)

# (key, name, kind, category, equipment, primary muscles, secondary muscles)
DEFAULTS = [
    # push
    ("bench_barbell", "Flat bench barbell press", "strength", "push", "barbell", ["chest"], ["front_delts", "triceps"]),
    ("incline_bench_barbell", "Incline bench barbell press", "strength", "push", "barbell", ["chest", "front_delts"], ["triceps"]),
    ("bench_dumbbell", "Flat bench dumbbell press", "strength", "push", "dumbbell", ["chest"], ["front_delts", "triceps"]),
    ("incline_bench_dumbbell", "Incline dumbbell press", "strength", "push", "dumbbell", ["chest", "front_delts"], ["triceps"]),
    ("overhead_press_barbell", "Overhead barbell press", "strength", "push", "barbell", ["front_delts"], ["side_delts", "triceps"]),
    ("shoulder_press_dumbbell", "Seated dumbbell shoulder press", "strength", "push", "dumbbell", ["front_delts"], ["side_delts", "triceps"]),
    ("lateral_raise", "Dumbbell lateral raise", "strength", "push", "dumbbell", ["side_delts"], []),
    ("chest_fly_cable", "Cable chest fly", "strength", "push", "cable", ["chest"], ["front_delts"]),
    ("dips", "Dips", "strength", "push", "bodyweight", ["chest", "triceps"], ["front_delts"]),
    ("push_up", "Push-up", "strength", "push", "bodyweight", ["chest"], ["front_delts", "triceps", "abs"]),
    ("triceps_pushdown", "Triceps pushdown", "strength", "push", "cable", ["triceps"], []),
    ("skull_crusher", "Skull crusher", "strength", "push", "barbell", ["triceps"], []),
    # pull
    ("deadlift", "Deadlift", "strength", "pull", "barbell", ["hamstrings", "glutes", "lower_back"], ["upper_back", "traps", "forearms", "quads"]),
    ("pull_up", "Pull-up", "strength", "pull", "bodyweight", ["lats"], ["biceps", "upper_back"]),
    ("chin_up", "Chin-up", "strength", "pull", "bodyweight", ["lats", "biceps"], ["upper_back"]),
    ("lat_pulldown", "Lat pulldown", "strength", "pull", "cable", ["lats"], ["biceps", "upper_back"]),
    ("row_barbell", "Barbell row", "strength", "pull", "barbell", ["upper_back", "lats"], ["biceps", "rear_delts", "lower_back"]),
    ("row_dumbbell", "One-arm dumbbell row", "strength", "pull", "dumbbell", ["lats", "upper_back"], ["biceps", "rear_delts"]),
    ("row_cable", "Seated cable row", "strength", "pull", "cable", ["upper_back", "lats"], ["biceps", "rear_delts"]),
    ("face_pull", "Face pull", "strength", "pull", "cable", ["rear_delts"], ["upper_back", "traps"]),
    ("shrug", "Shrug", "strength", "pull", "dumbbell", ["traps"], ["forearms"]),
    ("curl_barbell", "Barbell curl", "strength", "pull", "barbell", ["biceps"], ["forearms"]),
    ("curl_dumbbell", "Dumbbell curl", "strength", "pull", "dumbbell", ["biceps"], ["forearms"]),
    ("hammer_curl", "Hammer curl", "strength", "pull", "dumbbell", ["biceps", "forearms"], []),
    # legs
    ("squat_barbell", "Back squat", "strength", "legs", "barbell", ["quads", "glutes"], ["adductors", "lower_back", "hamstrings"]),
    ("front_squat", "Front squat", "strength", "legs", "barbell", ["quads"], ["glutes", "abs", "upper_back"]),
    ("goblet_squat", "Goblet squat", "strength", "legs", "dumbbell", ["quads", "glutes"], ["abs"]),
    ("leg_press", "Leg press", "strength", "legs", "machine", ["quads", "glutes"], ["adductors"]),
    ("romanian_deadlift", "Romanian deadlift", "strength", "legs", "barbell", ["hamstrings", "glutes"], ["lower_back", "forearms"]),
    ("lunge_dumbbell", "Dumbbell lunge", "strength", "legs", "dumbbell", ["quads", "glutes"], ["hamstrings", "adductors"]),
    ("bulgarian_split_squat", "Bulgarian split squat", "strength", "legs", "dumbbell", ["quads", "glutes"], ["adductors"]),
    ("hip_thrust", "Hip thrust", "strength", "legs", "barbell", ["glutes"], ["hamstrings"]),
    ("leg_extension", "Leg extension", "strength", "legs", "machine", ["quads"], []),
    ("leg_curl", "Leg curl", "strength", "legs", "machine", ["hamstrings"], ["calves"]),
    ("calf_raise", "Calf raise", "strength", "legs", "machine", ["calves"], []),
    # core
    ("plank", "Plank", "strength", "core", "bodyweight", ["abs"], ["obliques"]),
    ("hanging_leg_raise", "Hanging leg raise", "strength", "core", "bodyweight", ["abs"], ["obliques", "forearms"]),
    ("cable_crunch", "Cable crunch", "strength", "core", "cable", ["abs"], []),
    ("russian_twist", "Russian twist", "strength", "core", "bodyweight", ["obliques"], ["abs"]),
    # full body
    ("kettlebell_swing", "Kettlebell swing", "strength", "full_body", "kettlebell", ["glutes", "hamstrings"], ["lower_back", "abs", "front_delts"]),
    ("burpee", "Burpee", "strength", "full_body", "bodyweight", ["quads", "chest"], ["abs", "cardio"]),
    # cardio (distance and time)
    ("walk", "Walk", "cardio", "cardio", None, ["cardio"], ["calves"]),
    ("run", "Run", "cardio", "cardio", None, ["cardio"], ["quads", "calves", "hamstrings"]),
    ("bike", "Bike", "cardio", "cardio", None, ["cardio"], ["quads", "glutes"]),
    ("treadmill", "Treadmill", "cardio", "cardio", "machine", ["cardio"], ["calves"]),
    ("rowing_machine", "Rowing machine", "cardio", "cardio", "machine", ["cardio"], ["upper_back", "quads"]),
    ("elliptical", "Elliptical", "cardio", "cardio", "machine", ["cardio"], ["quads"]),
    ("stair_climber", "Stair climber", "cardio", "cardio", "machine", ["cardio"], ["glutes", "quads"]),
]
