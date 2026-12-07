"""The default exercise list, copied into each person's own list (health_exercises) the first time
they use it. They can rename, recategorise, change the muscles of and hide them, and add their own.

kind: strength (sets), cardio (distance and time) or sport (time and effort: games, classes, hikes).
category: push | pull | legs | core | full_body | cardio | sport.
Muscles are health/muscles.py keys: primary = the main movers, secondary = they help. A parent
muscle (biceps_brachii, quadriceps, ...) means all its heads; a head is listed when the exercise
favours it (incline curl: long head; preacher curl: short head). Strength sets count towards the
Muscles page; cardio and sports don't (their muscles are shown, not counted).
Built-ins added here later reach existing lists too (missing builtin keys are copied in). Never
change a key: stored rows and past workouts point at it.
"""
from health.muscles import KEYS as _MUSCLE_KEYS

KINDS = ("strength", "cardio", "sport")
CATEGORIES = ("push", "pull", "legs", "core", "full_body", "cardio", "sport")
EQUIPMENT = ("barbell", "dumbbell", "machine", "cable", "bodyweight", "kettlebell", "band", "other")

# Short names for the lists below.
CHEST, UPPER_CHEST, LOWER_CHEST, SERRATUS = "pec_major", "pec_clavicular", "pec_sternal", "serratus_anterior"
FRONT_DELT, SIDE_DELT, REAR_DELT, CUFF = "delt_front", "delt_side", "delt_rear", "rotator_cuff"
LATS, TERES, RHOMBOIDS = "lats", "teres_major", "rhomboids"
UPPER_TRAPS, MID_TRAPS, LOWER_TRAPS = "traps_upper", "traps_mid", "traps_lower"
BICEPS, BI_LONG, BI_SHORT, BRACHIALIS = "biceps_brachii", "biceps_long", "biceps_short", "brachialis"
TRICEPS, TRI_LONG, TRI_LAT, TRI_MED = "triceps_brachii", "triceps_long", "triceps_lateral", "triceps_medial"
BRACHIORAD, GRIP, WRIST_EXT = "brachioradialis", "wrist_flexors", "wrist_extensors"
LOWER_BACK = "erector_spinae"
ABS, OBLIQUES, DEEP_CORE = "rectus_abdominis", "obliques", "transverse_abdominis"
GLUTES, SIDE_GLUTES, HIP_FLEXORS, ADDUCTORS = "glute_max", "glute_med", "hip_flexors", "adductors"
QUADS, RECTUS_FEM = "quadriceps", "rectus_femoris"
HAMSTRINGS = "hamstrings"
GASTROC, SOLEUS, TIBIALIS = "gastrocnemius", "soleus", "tibialis_anterior"

S, C, SP = "strength", "cardio", "sport"

# (key, name, kind, category, equipment, primary muscles, secondary muscles)
DEFAULTS = [
    # ---- chest
    ("bench_barbell", "Flat bench barbell press", S, "push", "barbell", [CHEST], [FRONT_DELT, TRICEPS]),
    ("incline_bench_barbell", "Incline bench barbell press", S, "push", "barbell", [UPPER_CHEST, FRONT_DELT], [LOWER_CHEST, TRICEPS]),
    ("decline_bench_barbell", "Decline bench press", S, "push", "barbell", [LOWER_CHEST], [TRICEPS, FRONT_DELT]),
    ("close_grip_bench", "Close-grip bench press", S, "push", "barbell", [TRICEPS, CHEST], [FRONT_DELT]),
    ("bench_dumbbell", "Flat bench dumbbell press", S, "push", "dumbbell", [CHEST], [FRONT_DELT, TRICEPS]),
    ("incline_bench_dumbbell", "Incline dumbbell press", S, "push", "dumbbell", [UPPER_CHEST, FRONT_DELT], [LOWER_CHEST, TRICEPS]),
    ("smith_bench", "Smith machine bench press", S, "push", "machine", [CHEST], [FRONT_DELT, TRICEPS]),
    ("smith_incline_press", "Smith machine incline press", S, "push", "machine", [UPPER_CHEST, FRONT_DELT], [TRICEPS]),
    ("machine_chest_press", "Machine chest press", S, "push", "machine", [CHEST], [FRONT_DELT, TRICEPS]),
    ("incline_machine_press", "Incline machine press", S, "push", "machine", [UPPER_CHEST], [FRONT_DELT, TRICEPS]),
    ("chest_fly_cable", "Cable chest fly", S, "push", "cable", [CHEST], [FRONT_DELT]),
    ("cable_fly_low_high", "Low-to-high cable fly", S, "push", "cable", [UPPER_CHEST], [FRONT_DELT]),
    ("cable_fly_high_low", "High-to-low cable fly", S, "push", "cable", [LOWER_CHEST], [FRONT_DELT]),
    ("dumbbell_fly", "Dumbbell fly", S, "push", "dumbbell", [CHEST], [FRONT_DELT]),
    ("incline_dumbbell_fly", "Incline dumbbell fly", S, "push", "dumbbell", [UPPER_CHEST], [FRONT_DELT]),
    ("pec_deck", "Pec deck (machine fly)", S, "push", "machine", [CHEST], [FRONT_DELT]),
    ("dips", "Dips", S, "push", "bodyweight", [LOWER_CHEST, TRICEPS], [FRONT_DELT]),
    ("push_up", "Push-up", S, "push", "bodyweight", [CHEST], [FRONT_DELT, TRICEPS, SERRATUS, ABS]),
    ("decline_push_up", "Decline push-up (feet raised)", S, "push", "bodyweight", [UPPER_CHEST], [FRONT_DELT, TRICEPS, SERRATUS]),
    ("diamond_push_up", "Diamond push-up", S, "push", "bodyweight", [TRICEPS], [CHEST, FRONT_DELT]),
    ("landmine_press", "Landmine press", S, "push", "barbell", [UPPER_CHEST, FRONT_DELT], [TRICEPS, SERRATUS]),
    # ---- shoulders
    ("overhead_press_barbell", "Overhead barbell press", S, "push", "barbell", [FRONT_DELT], [SIDE_DELT, TRICEPS, UPPER_TRAPS, SERRATUS]),
    ("shoulder_press_dumbbell", "Seated dumbbell shoulder press", S, "push", "dumbbell", [FRONT_DELT], [SIDE_DELT, TRICEPS, UPPER_TRAPS]),
    ("machine_shoulder_press", "Machine shoulder press", S, "push", "machine", [FRONT_DELT], [SIDE_DELT, TRICEPS]),
    ("arnold_press", "Arnold press", S, "push", "dumbbell", [FRONT_DELT], [SIDE_DELT, TRICEPS]),
    ("push_press", "Push press", S, "push", "barbell", [FRONT_DELT, TRICEPS], [SIDE_DELT, UPPER_TRAPS, QUADS, GLUTES]),
    ("lateral_raise", "Dumbbell lateral raise", S, "push", "dumbbell", [SIDE_DELT], [UPPER_TRAPS, FRONT_DELT]),
    ("cable_lateral_raise", "Cable lateral raise", S, "push", "cable", [SIDE_DELT], [UPPER_TRAPS]),
    ("machine_lateral_raise", "Machine lateral raise", S, "push", "machine", [SIDE_DELT], [UPPER_TRAPS]),
    ("front_raise", "Dumbbell front raise", S, "push", "dumbbell", [FRONT_DELT], [UPPER_CHEST, SIDE_DELT]),
    ("upright_row", "Upright row", S, "pull", "barbell", [SIDE_DELT, UPPER_TRAPS], [FRONT_DELT, BRACHIALIS]),
    ("rear_delt_fly", "Rear delt fly (dumbbell)", S, "pull", "dumbbell", [REAR_DELT], [MID_TRAPS, RHOMBOIDS, CUFF]),
    ("reverse_pec_deck", "Reverse pec deck", S, "pull", "machine", [REAR_DELT], [MID_TRAPS, RHOMBOIDS]),
    ("face_pull", "Face pull", S, "pull", "cable", [REAR_DELT], [MID_TRAPS, RHOMBOIDS, CUFF]),
    ("external_rotation", "Cable external rotation", S, "pull", "cable", [CUFF], [REAR_DELT]),
    # ---- triceps
    ("triceps_pushdown", "Triceps pushdown", S, "push", "cable", [TRI_LAT, TRI_MED], [TRI_LONG]),
    ("overhead_triceps_cable", "Overhead cable triceps extension", S, "push", "cable", [TRI_LONG], [TRI_LAT, TRI_MED]),
    ("overhead_triceps_dumbbell", "Overhead dumbbell triceps extension", S, "push", "dumbbell", [TRI_LONG], [TRI_LAT, TRI_MED]),
    ("skull_crusher", "Skull crusher", S, "push", "barbell", [TRICEPS], []),
    ("triceps_kickback", "Dumbbell triceps kickback", S, "push", "dumbbell", [TRI_LAT, TRI_MED], [TRI_LONG]),
    ("bench_dip", "Bench dip", S, "push", "bodyweight", [TRICEPS], [FRONT_DELT, LOWER_CHEST]),
    # ---- back
    ("deadlift", "Deadlift", S, "pull", "barbell", [GLUTES, HAMSTRINGS, LOWER_BACK], [QUADS, ADDUCTORS, UPPER_TRAPS, MID_TRAPS, LATS, GRIP]),
    ("rack_pull", "Rack pull", S, "pull", "barbell", [LOWER_BACK, UPPER_TRAPS, GLUTES], [HAMSTRINGS, MID_TRAPS, LATS, GRIP]),
    ("pull_up", "Pull-up", S, "pull", "bodyweight", [LATS], [BICEPS, BRACHIALIS, TERES, RHOMBOIDS, LOWER_TRAPS, GRIP]),
    ("chin_up", "Chin-up", S, "pull", "bodyweight", [LATS, BICEPS], [BRACHIALIS, TERES, RHOMBOIDS, LOWER_TRAPS]),
    ("assisted_pull_up", "Assisted pull-up (machine)", S, "pull", "machine", [LATS], [BICEPS, BRACHIALIS, TERES, RHOMBOIDS]),
    ("lat_pulldown", "Lat pulldown", S, "pull", "cable", [LATS], [BICEPS, BRACHIALIS, TERES, RHOMBOIDS, LOWER_TRAPS]),
    ("close_grip_pulldown", "Close-grip lat pulldown", S, "pull", "cable", [LATS], [BICEPS, BRACHIALIS, TERES, RHOMBOIDS]),
    ("straight_arm_pulldown", "Straight-arm pulldown", S, "pull", "cable", [LATS], [TERES, TRI_LONG]),
    ("row_barbell", "Barbell row", S, "pull", "barbell", [LATS, RHOMBOIDS, MID_TRAPS], [REAR_DELT, BICEPS, BRACHIALIS, LOWER_BACK, TERES]),
    ("t_bar_row", "T-bar row", S, "pull", "barbell", [LATS, RHOMBOIDS, MID_TRAPS], [REAR_DELT, BICEPS, BRACHIALIS, LOWER_BACK]),
    ("row_dumbbell", "One-arm dumbbell row", S, "pull", "dumbbell", [LATS], [RHOMBOIDS, MID_TRAPS, REAR_DELT, BICEPS, TERES]),
    ("row_cable", "Seated cable row", S, "pull", "cable", [RHOMBOIDS, MID_TRAPS, LATS], [REAR_DELT, BICEPS, BRACHIALIS]),
    ("chest_supported_row", "Chest-supported row", S, "pull", "dumbbell", [RHOMBOIDS, MID_TRAPS, LATS], [REAR_DELT, BICEPS]),
    ("machine_row", "Machine row", S, "pull", "machine", [RHOMBOIDS, MID_TRAPS, LATS], [REAR_DELT, BICEPS]),
    ("inverted_row", "Inverted row", S, "pull", "bodyweight", [RHOMBOIDS, MID_TRAPS, LATS], [REAR_DELT, BICEPS]),
    ("dumbbell_pullover", "Dumbbell pullover", S, "pull", "dumbbell", [LATS, LOWER_CHEST], [TRI_LONG, TERES, SERRATUS]),
    ("shrug", "Shrug", S, "pull", "dumbbell", [UPPER_TRAPS], [GRIP]),
    ("back_extension", "Back extension", S, "pull", "bodyweight", [LOWER_BACK, GLUTES], [HAMSTRINGS]),
    # ---- biceps and forearms
    ("curl_barbell", "Barbell curl", S, "pull", "barbell", [BICEPS], [BRACHIALIS, BRACHIORAD]),
    ("ez_bar_curl", "EZ-bar curl", S, "pull", "barbell", [BICEPS], [BRACHIALIS, BRACHIORAD]),
    ("curl_dumbbell", "Dumbbell curl", S, "pull", "dumbbell", [BICEPS], [BRACHIALIS, BRACHIORAD]),
    ("incline_curl", "Incline dumbbell curl", S, "pull", "dumbbell", [BI_LONG], [BI_SHORT, BRACHIALIS]),
    ("bayesian_curl", "Bayesian cable curl", S, "pull", "cable", [BI_LONG], [BI_SHORT, BRACHIALIS]),
    ("preacher_curl", "Preacher curl", S, "pull", "barbell", [BI_SHORT, BRACHIALIS], [BI_LONG]),
    ("spider_curl", "Spider curl", S, "pull", "dumbbell", [BI_SHORT], [BI_LONG, BRACHIALIS]),
    ("concentration_curl", "Concentration curl", S, "pull", "dumbbell", [BI_SHORT], [BI_LONG, BRACHIALIS]),
    ("cable_curl", "Cable curl", S, "pull", "cable", [BICEPS], [BRACHIALIS, BRACHIORAD]),
    ("hammer_curl", "Hammer curl", S, "pull", "dumbbell", [BRACHIALIS, BRACHIORAD], [BICEPS]),
    ("reverse_curl", "Reverse-grip curl", S, "pull", "barbell", [BRACHIORAD, BRACHIALIS], [WRIST_EXT, BICEPS]),
    ("wrist_curl", "Wrist curl", S, "pull", "dumbbell", [GRIP], []),
    ("reverse_wrist_curl", "Reverse wrist curl", S, "pull", "dumbbell", [WRIST_EXT], []),
    ("dead_hang", "Dead hang", S, "pull", "bodyweight", [GRIP], [LATS]),
    # ---- legs
    ("squat_barbell", "Back squat", S, "legs", "barbell", [QUADS, GLUTES], [ADDUCTORS, LOWER_BACK]),
    ("front_squat", "Front squat", S, "legs", "barbell", [QUADS], [GLUTES, ADDUCTORS, ABS, LOWER_BACK]),
    ("goblet_squat", "Goblet squat", S, "legs", "dumbbell", [QUADS, GLUTES], [ADDUCTORS, ABS]),
    ("smith_squat", "Smith machine squat", S, "legs", "machine", [QUADS, GLUTES], [ADDUCTORS]),
    ("hack_squat", "Hack squat", S, "legs", "machine", [QUADS], [GLUTES, ADDUCTORS]),
    ("leg_press", "Leg press", S, "legs", "machine", [QUADS, GLUTES], [ADDUCTORS]),
    ("lunge_dumbbell", "Dumbbell lunge", S, "legs", "dumbbell", [QUADS, GLUTES], [ADDUCTORS, SIDE_GLUTES]),
    ("walking_lunge", "Walking lunge", S, "legs", "dumbbell", [QUADS, GLUTES], [ADDUCTORS, SIDE_GLUTES, HAMSTRINGS]),
    ("reverse_lunge", "Reverse lunge", S, "legs", "dumbbell", [GLUTES, QUADS], [ADDUCTORS, SIDE_GLUTES]),
    ("bulgarian_split_squat", "Bulgarian split squat", S, "legs", "dumbbell", [QUADS, GLUTES], [ADDUCTORS, SIDE_GLUTES]),
    ("step_up", "Step-up", S, "legs", "dumbbell", [QUADS, GLUTES], [SIDE_GLUTES]),
    ("leg_extension", "Leg extension", S, "legs", "machine", [QUADS], []),
    ("romanian_deadlift", "Romanian deadlift", S, "legs", "barbell", [HAMSTRINGS, GLUTES], [LOWER_BACK, ADDUCTORS, GRIP]),
    ("romanian_deadlift_dumbbell", "Dumbbell Romanian deadlift", S, "legs", "dumbbell", [HAMSTRINGS, GLUTES], [LOWER_BACK, ADDUCTORS, GRIP]),
    ("sumo_deadlift", "Sumo deadlift", S, "legs", "barbell", [GLUTES, QUADS, ADDUCTORS], [HAMSTRINGS, LOWER_BACK, UPPER_TRAPS, GRIP]),
    ("trap_bar_deadlift", "Trap bar deadlift", S, "legs", "barbell", [QUADS, GLUTES], [HAMSTRINGS, LOWER_BACK, UPPER_TRAPS, GRIP]),
    ("good_morning", "Good morning", S, "legs", "barbell", [HAMSTRINGS, LOWER_BACK], [GLUTES]),
    ("leg_curl", "Leg curl", S, "legs", "machine", [HAMSTRINGS], [GASTROC]),
    ("seated_leg_curl", "Seated leg curl", S, "legs", "machine", [HAMSTRINGS], [GASTROC]),
    ("nordic_curl", "Nordic hamstring curl", S, "legs", "bodyweight", [HAMSTRINGS], [GASTROC, GLUTES]),
    ("hip_thrust", "Hip thrust", S, "legs", "barbell", [GLUTES], [HAMSTRINGS, ADDUCTORS]),
    ("glute_bridge", "Glute bridge", S, "legs", "bodyweight", [GLUTES], [HAMSTRINGS]),
    ("cable_kickback", "Cable glute kickback", S, "legs", "cable", [GLUTES], [HAMSTRINGS]),
    ("hip_abduction", "Hip abduction machine", S, "legs", "machine", [SIDE_GLUTES], [GLUTES]),
    ("hip_adduction", "Hip adduction machine", S, "legs", "machine", [ADDUCTORS], []),
    ("calf_raise", "Calf raise", S, "legs", "machine", [GASTROC], [SOLEUS]),
    ("seated_calf_raise", "Seated calf raise", S, "legs", "machine", [SOLEUS], [GASTROC]),
    ("tibialis_raise", "Tibialis raise", S, "legs", "bodyweight", [TIBIALIS], []),
    # ---- core
    ("plank", "Plank", S, "core", "bodyweight", [ABS, DEEP_CORE], [OBLIQUES, SERRATUS]),
    ("side_plank", "Side plank", S, "core", "bodyweight", [OBLIQUES], [SIDE_GLUTES, DEEP_CORE]),
    ("hanging_leg_raise", "Hanging leg raise", S, "core", "bodyweight", [ABS, HIP_FLEXORS], [OBLIQUES, GRIP]),
    ("lying_leg_raise", "Lying leg raise", S, "core", "bodyweight", [ABS, HIP_FLEXORS], []),
    ("cable_crunch", "Cable crunch", S, "core", "cable", [ABS], [OBLIQUES]),
    ("crunch", "Crunch", S, "core", "bodyweight", [ABS], [OBLIQUES]),
    ("sit_up", "Sit-up", S, "core", "bodyweight", [ABS, HIP_FLEXORS], [OBLIQUES]),
    ("russian_twist", "Russian twist", S, "core", "bodyweight", [OBLIQUES], [ABS, HIP_FLEXORS]),
    ("ab_wheel", "Ab wheel rollout", S, "core", "other", [ABS], [DEEP_CORE, OBLIQUES, LATS, SERRATUS]),
    ("dead_bug", "Dead bug", S, "core", "bodyweight", [DEEP_CORE, ABS], [HIP_FLEXORS]),
    ("pallof_press", "Pallof press", S, "core", "cable", [OBLIQUES, DEEP_CORE], [ABS]),
    ("cable_woodchop", "Cable woodchop", S, "core", "cable", [OBLIQUES], [ABS]),
    ("mountain_climber", "Mountain climber", S, "core", "bodyweight", [ABS, HIP_FLEXORS], [FRONT_DELT, QUADS]),
    # ---- full body
    ("kettlebell_swing", "Kettlebell swing", S, "full_body", "kettlebell", [GLUTES, HAMSTRINGS], [LOWER_BACK, FRONT_DELT, GRIP]),
    ("burpee", "Burpee", S, "full_body", "bodyweight", [QUADS, CHEST], [FRONT_DELT, TRICEPS, ABS, GLUTES]),
    ("power_clean", "Power clean", S, "full_body", "barbell", [GLUTES, HAMSTRINGS, QUADS, UPPER_TRAPS], [LOWER_BACK, FRONT_DELT, GASTROC, GRIP]),
    ("thruster", "Thruster", S, "full_body", "barbell", [QUADS, FRONT_DELT], [GLUTES, TRICEPS, SIDE_DELT]),
    ("turkish_get_up", "Turkish get-up", S, "full_body", "kettlebell", [FRONT_DELT, OBLIQUES], [GLUTES, TRICEPS, CUFF]),
    ("farmers_carry", "Farmer's carry", S, "full_body", "dumbbell", [GRIP, UPPER_TRAPS], [OBLIQUES, DEEP_CORE, SIDE_GLUTES, LOWER_BACK]),
    ("sled_push", "Sled push", S, "full_body", "other", [QUADS, GLUTES], [GASTROC, FRONT_DELT, TRICEPS]),
    ("box_jump", "Box jump", S, "full_body", "bodyweight", [QUADS, GLUTES], [GASTROC, HAMSTRINGS]),
    # ---- cardio (distance and time; not counted as sets)
    ("walk", "Walk", C, "cardio", None, [], [QUADS, GLUTES, GASTROC]),
    ("run", "Run", C, "cardio", None, [QUADS, GASTROC], [HAMSTRINGS, GLUTES, SOLEUS, HIP_FLEXORS]),
    ("bike", "Bike", C, "cardio", None, [QUADS], [GLUTES, HAMSTRINGS, GASTROC]),
    ("treadmill", "Treadmill", C, "cardio", "machine", [], [QUADS, GLUTES, GASTROC]),
    ("rowing_machine", "Rowing machine", C, "cardio", "machine", [QUADS, LATS], [RHOMBOIDS, GLUTES, HAMSTRINGS, BICEPS, LOWER_BACK]),
    ("elliptical", "Elliptical", C, "cardio", "machine", [], [QUADS, GLUTES]),
    ("stair_climber", "Stair climber", C, "cardio", "machine", [QUADS, GLUTES], [GASTROC]),
    # ---- sports and activities (time and effort; not counted as sets)
    ("pickleball", "Pickleball", SP, "sport", None, [], [QUADS, GASTROC, FRONT_DELT, GRIP]),
    ("tennis", "Tennis", SP, "sport", None, [], [QUADS, GASTROC, FRONT_DELT, GRIP, OBLIQUES]),
    ("basketball", "Basketball", SP, "sport", None, [], [QUADS, GASTROC, GLUTES]),
    ("spikeball", "Spikeball", SP, "sport", None, [], [QUADS, GASTROC, FRONT_DELT]),
    ("soccer", "Soccer", SP, "sport", None, [], [QUADS, HAMSTRINGS, GASTROC, GLUTES, ADDUCTORS]),
    ("volleyball", "Volleyball", SP, "sport", None, [], [QUADS, GASTROC, FRONT_DELT]),
    ("golf", "Golf", SP, "sport", None, [OBLIQUES], [GRIP, GLUTES]),
    ("disc_golf", "Disc golf", SP, "sport", None, [OBLIQUES], [FRONT_DELT]),
    ("hiking", "Hiking", SP, "sport", None, [], [QUADS, GLUTES, GASTROC]),
    ("swimming", "Swimming", SP, "sport", None, [], [LATS, FRONT_DELT, TRICEPS]),
    ("yoga", "Yoga", SP, "sport", None, [], [ABS, HAMSTRINGS, LOWER_BACK, GLUTES]),
    ("climbing", "Climbing", SP, "sport", None, [LATS, GRIP], [BICEPS, BRACHIALIS, RHOMBOIDS, ABS]),
    ("dancing", "Dancing", SP, "sport", None, [], [GASTROC, QUADS, GLUTES]),
    ("jump_rope", "Jump rope", SP, "sport", None, [GASTROC], [SOLEUS, QUADS]),
]
BY_KEY = {d[0]: d for d in DEFAULTS}

assert len(BY_KEY) == len(DEFAULTS), "duplicate exercise key"
assert len({d[1].lower() for d in DEFAULTS}) == len(DEFAULTS), "duplicate exercise name"
assert all(m in _MUSCLE_KEYS for d in DEFAULTS for m in d[5] + d[6]), "unknown muscle in DEFAULTS"
