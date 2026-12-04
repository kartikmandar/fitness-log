"""Extend the pinned catalog with open metadata and stable movements."""

from collections import Counter
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote, urlparse


SNAPSHOTS = Path(__file__).resolve().parent / "catalog-sources"
DIFFICULTY_REVIEW = SNAPSHOTS / "difficulty-review.json"
DIFFICULTY_ADDITIONS = SNAPSHOTS / "difficulty-review-additions.json"
DIFFICULTY_VARIANT_REVIEW = SNAPSHOTS / "difficulty-review-variant-checks.json"
DIFFICULTY_EXTENDED_REVIEW = SNAPSHOTS / "difficulty-review-strength-and-mobility.json"
DIFFICULTY_DEMANDS_REVIEW = SNAPSHOTS / "difficulty-review-documented-demands.json"
DIFFICULTY_EQUIPMENT_REVIEW = SNAPSHOTS / "difficulty-review-verified-equipment.json"
DIFFICULTY_GYM_REVIEW = SNAPSHOTS / "difficulty-review-gym-forms.json"
DIFFICULTY_VERIFIED_FORMS = SNAPSHOTS / "difficulty-review-verified-forms.json"
DIFFICULTY_STRENGTH_POWER = SNAPSHOTS / "difficulty-review-strength-and-power.json"
EQUIPMENT_REVIEWS = SNAPSHOTS / "equipment-review-variants.json"
FITNESS_LOG_EXERCISES = SNAPSHOTS / "fitness-log-variants.json"
CATALOG_PROMOTIONS = SNAPSHOTS / "reviewed-catalog-promotions.json"
LEGACY_ACTIVITY_IDS = SNAPSHOTS / "legacy-activity-ids.json"
LEGACY_IMPORTED_IDS = SNAPSHOTS / "legacy-imported-ids.json"
LEGACY_WGER_IDS = SNAPSHOTS / "legacy-wger-ids.json"
DIFFICULTY_REVIEW_ROUNDS = (
    DIFFICULTY_REVIEW, DIFFICULTY_ADDITIONS, DIFFICULTY_VARIANT_REVIEW, DIFFICULTY_EXTENDED_REVIEW,
    DIFFICULTY_DEMANDS_REVIEW, DIFFICULTY_EQUIPMENT_REVIEW, DIFFICULTY_GYM_REVIEW, DIFFICULTY_VERIFIED_FORMS,
    DIFFICULTY_STRENGTH_POWER,
)
ACTIVE_DATA_LICENSE = "CC-BY-SA-4.0"
CATALOG_NOTICES_URL = "./data/CATALOG-LICENSES.txt"
DIFFICULTY_LEVELS = {"beginner", "intermediate", "advanced"}
TRACKING_TYPES = frozenset({"bodyweight_reps", "distance_time", "time", "time_weight", "weight_reps"})
LOAD_MODES = frozenset({"assisted", "bodyweight", "external", "variable"})
FREE_EXERCISE_DB = {
    "name": "Free Exercise DB",
    "url": "https://github.com/yuhonas/free-exercise-db",
    "revision": "b0eed061e1c832b3ed815fbaa4b45b3cdc14df49",
    "upstream_sha256": "d68a817484964095e6af0be2cdcbcc2c2504168d1d190c7d5c725ce52f3ae1f4",
    "snapshot": "free-exercise-db-difficulty-reviewed.json.gz",
    "snapshot_sha256": "e9367b96cfee3179bb5c7e5ac0c299112b0331869586ccbec940c2299180fff5",
    "license": "Unlicense",
}
OPENBODY_FREE_CROSSWALK = {
    "snapshot": "openbody-free-exercise-db-crosswalk.json.gz",
    "snapshot_sha256": "8051e2d279787a1b3a7d1385cb9291253db498e3db51f14b2a33310cfcdff3cb",
}
FREE_EXERCISE_DB_ADDITIONS = {
    "snapshot": "free-exercise-db-difficulty-additions.json.gz",
    "snapshot_sha256": "32d61fba54e2c1f823cb1e6f1a6707961a5d6ab6595b10880a661a67402e4086",
}
FREE_EXERCISE_LEVEL = {"beginner": "beginner", "intermediate": "intermediate", "expert": "advanced"}
FREE_EXERCISE_GEAR = {
    "body only": "bodyweight", "dumbbell": "dumbbell", "barbell": "barbell", "cable": "cable",
    "machine": "machine", "kettlebells": "kettlebell", "bands": "resistance_band", "medicine ball": "medicine_ball",
    "exercise ball": "swiss_ball", "foam roll": "foam_roller", "e-z curl bar": "ez_bar",
}
FREE_EXERCISE_MODALITIES = {
    "strength": {"strength", "plyometric"}, "powerlifting": {"strength"}, "strongman": {"strength"},
    "olympic weightlifting": {"plyometric", "strength"}, "stretching": {"stretch", "mobility"},
    "plyometrics": {"plyometric"}, "cardio": {"cardio"},
}
SOURCE_PROFILES = {
    "openbody": {
        "name": "OpenBody exercise registry",
        "url": "https://github.com/openbody/openbody-registry",
        "revision": "66660efd17364be3e9700997a398a208738403ee",
        "snapshot_sha256": "fb61714017c4f7c722051330695ad392e7fe10782311d4d6768363f70a077117",
        "upstream_sha256": "ca523f84a35849c24d14bd20b1721b6b0568d1ed3eab894ff9c48a2f2cf92b8c",
        "source_file": "data/exercises.json",
        "snapshot": "openbody-reviewed.json.gz",
        "attribution_file": "SOURCES.md",
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    },
    "openyoga": {
        "name": "Open Yoga Poses",
        "url": "https://github.com/syntithenai/open-yoga-poses",
        "revision": "36b699fb4c7b05d707094539077a7270bc07f11e",
        "snapshot_sha256": "ca3e648dc88b5ff8d44ff4098547293ad189c6cf4d46dda8e62a4b7ab6430620",
        "upstream_sha256": "c617498a1da3dca3bf4b6e4b57ac2a18a5f335d94bc1ea5938562bff72e35f16",
        "source_file": "catalog.json",
        "snapshot": "open-yoga-poses.json.gz",
        "attribution_file": "ATTRIBUTION.md",
        "license": "CC-BY-SA-4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    },
    "workoutdb": {
        "name": "Workout Database, including Free Exercise DB lineage",
        "url": "https://github.com/rthepen/workout-database",
        "revision": "ee61c50da94b60fd94b4a8fd5aefcc0fcaae28f7",
        "snapshot_sha256": "60c9a92f35af32e43f773495cc1b3f085c5dd15bec12b005a21b5b668bcdf241",
        "upstream_sha256": "b698953ecf41829a01870c106aebb73045498a3c08fdbc15cfda65ced046a5d6",
        "source_file": "dist/all_exercises.json",
        "snapshot": "workout-database-reviewed.json.gz",
        "attribution_file": "LICENSE",
        "license": "MIT",
        "license_url": "https://opensource.org/license/mit",
    },
}

# Existing records with the same exercise, required equipment, and tracking.
# Canonical IDs use the smaller upstream ID unless another active row has
# the clearer display name. Old IDs continue to resolve through redirects.
BASE_MERGES = {
    "oedb-2452": "oedb-51",
    "oedb-2508": "oedb-1572",
    "oedb-1531": "oedb-95",
    "oedb-1900": "oedb-805",
    "oedb-178": "oedb-2505",
    "oedb-2534": "oedb-265",
    "oedb-979": "oedb-283",
    "oedb-1510": "oedb-1136",
    "oedb-1307": "oedb-458",
    "oedb-1933": "oedb-1772",
    "oedb-1378": "oedb-349",
    "oedb-959": "oedb-674",
    "oedb-1408": "oedb-718",
    "oedb-1702": "oedb-723",
    "oedb-2498": "oedb-454",
    "oedb-76": "oedb-1583",
    "oedb-1090": "oedb-454",
    "oedb-1292": "oedb-152",
    "oedb-1470": "oedb-1719",
    "oedb-507": "oedb-1700",
    "oedb-341": "oedb-1747",
    "oedb-1231": "oedb-1230",
    "oedb-1029": "oedb-1028",
    "oedb-1233": "oedb-1232",
}
BASE_RETIRE = {"oedb-1591", "oedb-1592", "oedb-529"}
# The published English names of 1931 and 1948 conflict with their original wger forms.
# Preserve the shown names and existing logging modes for their saved sets.
BASE_RETIRE_WITH_TRACKING = {"oedb-538", "oedb-1324", "oedb-1931", "oedb-1948"}
BASE_LABELS = {
    "oedb-73": "Flat Barbell Bench Press",
    "oedb-152": "Chin-Up (Underhand)",
    "oedb-615": "Barbell Back Squat",
    "oedb-986": "Side Lunge",
    "oedb-988": "Bodyweight Bulgarian Split Squat",
    "oedb-981": "Chair Step-Up",
    "oedb-983": "In-Place High Knees",
    "oedb-998": "No-Push-Up Jump Burpees",
    "oedb-1004": "Forward Elbow Circles (Hands on Shoulders)",
    "oedb-1005": "Backward Elbow Circles (Hands on Shoulders)",
    "oedb-1008": "Side Neck Stretch",
    "oedb-1011": "Front Neck Stretch with Jaw Movement",
    "oedb-1013": "Levator Scapulae Stretch",
    "oedb-1028": "Quadruped Thoracic Rotation",
    "oedb-1203": "Single-Leg Calf Raise",
    "oedb-1230": "Overhead Triceps Stretch",
    "oedb-1232": "Standing Biceps Stretch",
    "oedb-1388": "Bodyweight Single-Leg Romanian Deadlift",
    "oedb-1583": "Close-Grip Barbell Bench Press",
    "oedb-1700": "Barbell Romanian Deadlift",
    "oedb-1907": "Bodyweight Split Squat",
}
BASE_INCORRECT_ALIASES = {
    "oedb-981": {"仰卧起坐"},
    "oedb-994": {"前臂绕环"},
    "oedb-998": {"Burpees sans saut"},
}

MATERIAL = {
    "none": "bodyweight", "bodyweight": "bodyweight", "bench": "flat_bench",
    "box": "plyo_box", "suspension": "suspension_trainer", "stability-ball": "swiss_ball",
    "parallel-bars": "dip_bars", "heavy-bag": "punching_bag", "plate": "weight_plate",
    "slider": "sliders", "t-bar": "landmine", "battle-rope": "battle_ropes",
    "mat": "mat", "wall": "wall", "implement": "unknown",
}
PORTABLE = set("""
    ab_wheel band_anchor chair dumbbell resistance_band kettlebell medicine_ball jump_rope kickboard
    pullup_bar dip_bars parallettes flat_bench incline_bench decline_bench
    swiss_ball foam_roller sliders plyo_box stretch_strap suspension_trainer weight_plate
    punching_bag sandbag lacrosse_ball towel bicycle wrist_roller hand_gripper partner ankle_straps
    agility_ladder balance_pad bosu_ball cones dowel platform foot_straps stable_support
    slam_ball gymnastic_rings straight_dip_bar
""".split())
FACILITY = set("""
    barbell cambered_barbell cable machine smith_machine ez_bar sled landmine trap_bar cardio_machine
    power_rack squat_rack roman_chair preacher_bench battle_ropes cable_tower
    pool training_board hangboard campus_board yoke mace training_pole climbing_rope
    air_bike atlas_stone chains circus_dumbbell monkey_bars
    ski_ergometer stair_climber sledgehammer tow_harness tow_strap tractor_tire sled_strap
""".split())
GEARLESS = {"bodyweight", "mat", "wall"}
EXTERNAL_LOAD = set("""
    barbell cambered_barbell cable machine smith_machine ez_bar sled landmine trap_bar atlas_stone
    circus_dumbbell dumbbell kettlebell weight_plate medicine_ball sandbag
    resistance_band battle_ropes slam_ball tractor_tire
""".split())
WORKOUT_MATERIAL = {
    "dumbbells": "dumbbell", "kettlebells": "kettlebell", "core_sliders": "sliders",
    "trx_suspension": "suspension_trainer", "deadball": "slam_ball", "exercise_ball": "swiss_ball",
    "battle_rope": "battle_ropes", "cardio_equipment": "cardio_machine",
}

# Reviewed stable crosswalks cover equivalent names that token matching misses.
OPENBODY_MERGES = {
    "back-lever": "oedb-1742",
    "bench-press.barbell.close-grip": "oedb-1583",
    "bench-press.barbell.flat.reverse-grip": "oedb-498",
    "bench-press.barbell.decline": "oedb-185",
    "bench-press.cable.incline": "oedb-1660",
    "bench-press.dumbbell.decline": "oedb-186",
    "bench-press.dumbbell.flat": "oedb-75",
    "bench-press.smith-machine.close-grip": "oedb-598",
    "bench-press.smith-machine.incline": "oedb-539",
    "chest-fly.dumbbell": "oedb-238",
    "chest-fly.dumbbell.incline": "oedb-308",
    "chest-fly.dumbbell.decline": "oedb-239",
    "clean.barbell": "oedb-1438",
    "couch-stretch": "oedb-2525",
    "curl.dumbbell.incline": "oedb-204",
    "cycling": "oedb-177",
    "dip.rings": "oedb-501",
    "dragon-flag": "oedb-1409",
    "elliptical": "oedb-962",
    "front-lever": "oedb-1245",
    "front-lever.tuck": "oedb-1214",
    "hip-thrust.barbell": "oedb-294",
    "jm-press.barbell": "oedb-1302",
    "lat-pulldown.cable.close-grip": "oedb-158",
    "overhead-press.barbell": "oedb-687",
    "plank": "oedb-458",
    "push-up.close-grip": "oedb-1086",
    "push-up.plyo": "oedb-2529",
    "pullover.cable": "oedb-1726",
    "row.barbell.bent-over.reverse-grip": "oedb-84",
    "row.dumbbell.incline": "oedb-310",
    "shoulder-press.dumbbell": "oedb-567",
    "shoulder-press.dumbbell.arnold": "oedb-20",
    "squat.barbell.box": "oedb-977",
    "squat.barbell.front": "oedb-257",
    "squat.barbell.overhead": "oedb-441",
    "squat.dumbbell.goblet": "oedb-203",
    "squat.jump": "oedb-614",
    "squat.kettlebell.double.front": "oedb-1361",
    "split-squat.smith-machine": "oedb-1593",
    "thruster.barbell": "oedb-650",
    "triceps-extension.ez-bar": "oedb-246",
}
OPENBODY_GEAR = {
    "iron-cross": ["gymnastic_rings"],
    "dip.bench.weighted": ["flat_bench", "weight_plate"],
    "l-sit.tuck": ["bodyweight", "parallettes"],
    "bench-press.barbell.bands": ["barbell", "resistance_band", "flat_bench"],
    "bench-press.barbell.chains": ["barbell", "chains", "flat_bench"],
    "bench-press.barbell.guillotine": ["barbell", "flat_bench"],
    "bench-press.dumbbell.flat.neutral-grip": ["dumbbell", "flat_bench"],
    "bench-press.dumbbell.incline": ["dumbbell", "incline_bench"],
    "bench-press.smith-machine": ["smith_machine", "flat_bench"],
    "deadlift.barbell.bands": ["barbell", "resistance_band"],
    "deadlift.barbell.chains": ["barbell", "chains"],
    "deadlift.barbell.sumo.band": ["barbell", "resistance_band"],
    "deadlift.barbell.sumo.chain": ["barbell", "chains"],
    "flip-turn": ["pool"],
    "pull-up.band-assisted": ["bodyweight", "pullup_bar", "resistance_band"],
    "pull-up.weighted": ["pullup_bar", "weight_plate"],
    "swim-kick.dolphin": ["pool"],
    "swim-kick.vertical": ["pool"],
    "treading-water": ["pool"],
    "treading-water.eggbeater": ["pool"],
}
WORKOUT_LABELS = {
    "jump_rope_butt_kicks": "Jump Rope Butt Kicks",
    "jump_rope_high_knees": "Jump Rope High Knees",
    "jump_rope_jumping_jacks": "Jump Rope Jumping Jacks",
    "jump_rope_squat": "Jump Rope Squat Jumps",
    "parallettes_pike_push_up": "Parallette Pike Push-Up",
}
OPENBODY_RETIRE = {"jump-squat.weighted", "sissy-squat.weighted", "squat.weighted"}

OPENBODY_OMIT = {
    "side-bend.dumbbell",
    # Body positions in sports, entire tests, location-only variants, or
    # ambiguous exercise/setup. The activity domain can use some later.
    "sprint", "run", "dip", "muscle-up", "pro-agility-shuttle", "l-sit",
    "push-off.single-leg", "skip.fast", "hop.single-leg", "lunge.sprint",
    "lateral-hop-sprint", "agility-drill.single-cone", "groiners",
    "butt-kick.single-leg", "push-up.feet-elevated", "reverse-hyperextension", "side-plank",
    "childs-pose",
}
YOGA_OMIT = {
    "morning-stretch", "seated-rest", "chair-mountain", "seated-cactus-arms",
    "reclined-bent-knees", "reverse-corpse", "mountain", "tadasana-namaskar",
    "staff", "waterfall", "knee-lift", "side-plank", "childs",
    # The archived IDs in legacy-imported-ids.json have distinct pinned poses.
    "both-feet-behind-the-head-ii",
    "dancer",
    "foot-behind-the-head-ii",
    "head-to-knee-ii",
    "paripurna-bhujangasana",
    "pigeon",
    "standing-half-bound-lotus-forward-bend",
    "supine-hand-to-big-toe",
    "supported-shoulder-stand",
    "vishama-setu-bandha-sarvangasana",
    "vrikshasana-namaskar",
    "wide-legged-forward-bend-ii",
    "wide-legged-forward-bend-iv",
    "wind-removing",
    # Their previous redirects logged repetitions. Keep that format for saved IDs.
    "bird-dog", "side-lunge", "standing-hinge",
}

# These names either describe both Easy Pose variants or a different seated twist.
YOGA_INCORRECT_ALIASES = {
    "parivritta-baddha-sukhasana": {"Revolved Easy Seat", "Twisted Easy Pose"},
    "parivritta-sukhasana": {"Seated Twist Pose", "Twisted Easy Pose"},
}

PLURALS = {
    "dips": "dip", "curls": "curl", "lifts": "lift", "squats": "squat", "presses": "press",
    "lunges": "lunge", "raises": "raise", "knees": "knee", "rows": "row",
    "walks": "walk", "runs": "run", "jumps": "jump", "crunches": "crunch",
    "extensions": "extension", "rotations": "rotation", "hops": "hop",
    "flies": "fly", "flyes": "fly", "holds": "hold", "stretches": "stretch",
    "deadlifts": "deadlift", "dumbbells": "dumbbell", "kettlebells": "kettlebell",
    "biceps": "bicep", "triceps": "tricep", "tire": "tyre", "glutes": "glute",
    "lateral": "side", "inclined": "incline", "declined": "decline",
}
IGNORED = set("a the to from of with on by for in and exercise exercises beginner intermediate advanced version variation left right".split())
NAME_EQUIPMENT = set("dumbbell barbell kettlebell band cable machine sled rope plate medicineball smith bodyweight".split())
AMBIGUOUS_NAME = set("stretch squat row fly pull push plank crunch roll press jump pose yoga advanced intermediate beginner hinge press dips dip uppercut swings raise curl clean snatch extension pushups".split())


def title_tokens(value):
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().casefold()
    plain = plain.replace("-", " ")
    plain = re.sub(r"\b(single|one) (arm|leg|limb)\b", r"single\2", plain)
    plain = re.sub(r"\b(push|pull|chin|sit|step|get)\s*ups?\b", r"\1up", plain)
    plain = re.sub(r"\b(?:medicine ball|body weight|land mine|t bar|ez bar|sissy squat|dead bug)\b",
                   lambda match: match[0].replace(" ", ""), plain)
    return tuple(sorted(PLURALS.get(t, t) for t in re.findall("[a-z0-9]+", plain) if t not in IGNORED))


def match_keys(exercise):
    equipment = set(exercise["equipment"]) - GEARLESS
    if "cable" in equipment:
        equipment.discard("cable_tower")
    material = tuple(sorted(equipment))
    result = set()
    for label in [exercise["name"], *exercise["aliases"]]:
        tokens = title_tokens(label)
        if not tokens or (label != exercise["name"] and len(tokens) == 1 and tokens[0] in AMBIGUOUS_NAME):
            continue
        result.add((tokens, material))
        bare = tuple(t for t in tokens if t not in NAME_EQUIPMENT)
        if bare and bare != tokens:
            result.add((bare, material))
    return result


def stable_id(prefix, origin):
    slug = re.sub(r"[^a-z0-9]+", "-", origin.casefold()).strip("-")
    candidate = f"{prefix}-{slug}"
    if slug != origin or len(candidate) > 48:
        suffix = hashlib.sha256(origin.encode()).hexdigest()[:10]
        candidate = f"{candidate[:37].rstrip('-')}-{suffix}"
    return candidate


def plain_names(values):
    return [
        item.strip() for item in values
        if isinstance(item, str) and item.strip() and not re.search(r"[<>\x00-\x1f\x7f]", item)
    ]


def quantity_tracking(gear, modality):
    if modality in {"balance", "mobility", "stretch", "yoga"}:
        return "time"
    if modality == "cardio":
        return "distance_time"
    return "weight_reps" if set(gear) & EXTERNAL_LOAD else "bodyweight_reps"


def gear_group(equipment):
    items = set(equipment)
    if items & FACILITY:
        return "full_gym"
    if items & PORTABLE:
        return "minimal_equipment"
    return "bodyweight"


def source_record(profile, origin):
    if profile == "fitnesslog":
        return {
            "id": origin, "url": CATALOG_NOTICES_URL, "license": ACTIVE_DATA_LICENSE, "attribution": CATALOG_NOTICES_URL,
        }
    attrs = SOURCE_PROFILES[profile]
    revision = attrs["revision"]
    return {
        "id": origin,
        "url": f"{attrs['url']}/blob/{revision}/{attrs['source_file']}",
        "license": attrs["license"],
        "attribution": f"{attrs['url']}/blob/{revision}/{attrs['attribution_file']}",
    }


def new_record(profile, origin, name, aliases, gear, modality, movement, difficulty, muscles, laterality,
               tracking=None):
    equipment = sorted(set(gear) or {"bodyweight"})
    items = set(equipment)
    if not items <= PORTABLE | FACILITY | GEARLESS:
        raise ValueError(f"{origin}: unclear equipment {sorted(items)}")
    return {
        "id": stable_id(profile, origin),
        "name": name,
        "aliases": sorted(set(plain_names(aliases)) - {name}, key=lambda title: (title.casefold(), title)),
        "equipment": equipment,
        "equipment_group": gear_group(items),
        "difficulty": difficulty,
        "modality": modality,
        "movement_pattern": movement,
        "tracking_type": tracking or quantity_tracking(equipment, modality),
        "load_mode": "external" if items & EXTERNAL_LOAD else "bodyweight",
        "laterality": laterality,
        "muscles": muscles,
        "source": source_record(profile, origin),
    }


def muscle_tags(row):
    return {
        role: sorted({s.replace("-", "_").replace(" ", "_").lower() for s in plain_names(row.get(role, []))})
        for role in ("primary", "secondary")
    }


def openbody_gear(material, origin, name):
    if origin in OPENBODY_GEAR:
        return OPENBODY_GEAR[origin]
    gear = MATERIAL.get(material, material.replace("-", "_"))
    if gear == "bodyweight":
        if any(origin.startswith(family) for family in ("pull-up", "hanging-leg-raise", "dead-hang", "toes-to-bar")):
            return ["pullup_bar"]
        if origin.startswith("swim."):
            return ["pool"]
        if origin in {"inverted-row", "floor-glute-ham-raise"} or "depth jump" in name:
            return []
        if ".chair" in origin:
            return ["bodyweight", "chair"]
        if ".bench" in origin or "flat bench" in name:
            return ["bodyweight", "flat_bench"]
        if origin.startswith("push-up.decline") or origin.startswith("push-up.incline"):
            return ["bodyweight", "flat_bench"]
        if "cone" in origin or "hurdle" in origin:
            return []
    if gear == "flat_bench":
        if "incline" in name:
            return ["incline_bench"]
        if "decline" in name:
            return ["decline_bench"]
    if gear not in PORTABLE | FACILITY | GEARLESS:
        return []
    return [gear]


def openbody_rows(records):
    for row in records:
        origin = row["id"]
        official = row.get("coded", {}).get("wger")
        merge = OPENBODY_MERGES.get(origin) or (f"oedb-{official}" if official else None)
        facets = row["facets"]
        name, *aliases = plain_names(row["names"])
        laterality = facets.get("laterality", "unknown")
        if origin == "curl.dumbbell.concentration":
            aliases.append("Dumbbell Concentration Curl")
            laterality = "unilateral"
        gear = openbody_gear(facets["equipment"], origin, name.casefold())
        if origin in OPENBODY_OMIT | OPENBODY_RETIRE or not gear:
            yield None, merge
            continue
        incoming = facets["modality"]
        modality = {"power": "plyometric", "endurance": "cardio", "flexibility": "stretch",
                    "functional": "strength", "skill": "strength", "stability": "balance",
                    "conditioning": "cardio"}.get(incoming, incoming)
        movement = (facets.get("movementPattern") or "other").replace("-", "_")
        add = new_record(
            "openbody", origin, name, aliases, gear, modality,
            movement,
            "unknown", muscle_tags(facets.get("anatomy") or {}), laterality,
            tracking="time" if movement == "isometric_hold" else None,
        )
        yield add, merge


YOGA_REQUIRED_FIELDS = {"id", "name", "category"}
YOGA_SNAPSHOT_FIELDS = YOGA_REQUIRED_FIELDS | {"sanskrit", "altNames", "difficulty"}
YOGA_LEVELS = {1: "beginner", 2: "beginner", 3: "intermediate", 4: "advanced", 5: "advanced"}


def validate_yoga_snapshot(records):
    # The source archive includes these rows. Keep teaching text and rig data outside it.
    if not isinstance(records, list) or not records:
        raise ValueError("Review Open Yoga Poses snapshot fields")
    seen = set()
    for row in records:
        if (not isinstance(row, dict) or not YOGA_REQUIRED_FIELDS <= row.keys() <= YOGA_SNAPSHOT_FIELDS
                or any(not isinstance(row[field], str) or not row[field].strip() for field in row.keys()
                       if field in YOGA_REQUIRED_FIELDS or field == "sanskrit")
                or ("altNames" in row and (not isinstance(row["altNames"], list)
                    or any(not isinstance(alias, str) or not alias.strip() for alias in row["altNames"])))
                or ("difficulty" in row and (type(row["difficulty"]) is not int or not 1 <= row["difficulty"] <= 5))):
            raise ValueError("Review Open Yoga Poses snapshot fields")
        if row["id"] in seen:
            raise ValueError(f"Duplicate Open Yoga Poses snapshot ID: {row['id']}")
        seen.add(row["id"])
    return records


def yoga_rows(records):
    for row in validate_yoga_snapshot(records):
        origin = row["id"]
        if row["category"] in {"breath", "transition"} or origin in YOGA_OMIT:
            yield None, None
            continue
        gear = ["bodyweight", "chair"] if row["category"] == "chair" else ["bodyweight"]
        if origin == "legs-up-wall":
            gear.append("wall")
        level = YOGA_LEVELS.get(row.get("difficulty"), "unknown")
        excluded_aliases = YOGA_INCORRECT_ALIASES.get(origin, ())
        aliases = [alias for alias in row.get("altNames") or [] if alias not in excluded_aliases]
        add = new_record(
            "openyoga", origin, row["name"], [row.get("sanskrit"), *aliases],
            gear, "yoga", "other", level, {"primary": [], "secondary": []}, "unknown", tracking="time",
        )
        yield add, None


def workoutdb_rows(snapshot):
    if (not isinstance(snapshot, dict) or set(snapshot) != {"approved", "records_total", "rows"}
            or type(snapshot["approved"]) is not int or type(snapshot["records_total"]) is not int
            or not isinstance(snapshot["rows"], list)
            or not 0 <= snapshot["approved"] == len(snapshot["rows"]) <= snapshot["records_total"]):
        raise ValueError("Review the Workout Database snapshot fields")
    text_fields = {"id", "name", "category", "difficulty", "tracking"}
    list_fields = {"aliases", "equipment"}
    fields = text_fields | list_fields | {"muscles"}
    tracking_modes = {
        "reps_only": "bodyweight_reps", "reps_and_weight": "weight_reps",
        "time_only": "time", "distance": "distance_time",
    }
    for row in snapshot["rows"]:
        # The source archive includes this snapshot too. Keep publisher instructions and media outside it.
        if not isinstance(row, dict):
            raise ValueError("Expected Workout Database snapshot row fields")
        muscles = row.get("muscles")
        if (row.keys() - {"review_note"} != fields
                or not isinstance(muscles, dict) or muscles.keys() != {"primary", "secondary"}
                or any(not isinstance(row[key], str) for key in text_fields)
                or not isinstance(row.get("review_note", ""), str)
                or any(not isinstance(values, list) or not all(isinstance(value, str) for value in values)
                       for values in [row[key] for key in list_fields] + list(muscles.values()))):
            raise ValueError(f"Review Workout Database snapshot fields on {row.get('id', '<missing ID>')}")
        origin = row["id"]
        gear = [WORKOUT_MATERIAL.get(material, material) for material in row["equipment"]]
        if not set(gear) <= PORTABLE | FACILITY | GEARLESS:
            yield None, None
            continue
        category = row["category"].casefold()
        tracking = tracking_modes[row["tracking"]]
        if any(term in category for term in ("mobility", "stretch")):
            modality = "mobility"
        elif "plyometric" in category:
            modality = "plyometric"
        elif tracking == "distance_time" or category.startswith("cardio"):
            modality = "cardio"
        else:
            modality = "strength"
        name = WORKOUT_LABELS.get(origin, row["name"])
        yield new_record(
            "workoutdb", origin, name, [row["name"], *row["aliases"]], gear, modality, "other",
            row["difficulty"], muscle_tags(row["muscles"]), "unknown", tracking=tracking,
        ), None


def load_source(profile, *, read_source=Path.read_bytes):
    data = gzip.decompress(read_source(SNAPSHOTS / profile["snapshot"]))
    if hashlib.sha256(data).hexdigest() != profile["snapshot_sha256"]:
        raise ValueError(f"Bad checksum for {profile['snapshot']}")
    return json.loads(data)


def add_source_alias(target, alternate):
    labels = set(target["aliases"]) | set(alternate["aliases"]) | {alternate["name"]}
    labels.discard(target["name"])
    target["aliases"] = sorted(labels, key=lambda title: (title.casefold(), title))
    target.setdefault("source_aliases", []).append(alternate["source"])


def reviewed_crosswalk_ratings(active, openbody_lineage, crosswalk, selections):
    if crosswalk["commit"] != FREE_EXERCISE_DB["revision"] or crosswalk["upstream"] != FREE_EXERCISE_DB["url"]:
        raise ValueError("OpenBody difficulty crosswalk points to a different source revision.")
    mappings = crosswalk["mappings"]
    by_origin = Counter(row["canonical"] for row in mappings)
    by_source = Counter(row["id"] for row in mappings)
    source_pairs = {row["id"]: row for row in mappings}

    def movement_key(name, equipment):
        normalized = unicodedata.normalize("NFKC", name).casefold()
        return tuple(re.findall(r"[^\W_]+", normalized)), tuple(sorted(equipment))

    rated = {}
    for row in active.values():
        if row["difficulty"] != "unknown":
            for name in (row["name"], *row["aliases"]):
                rated.setdefault(movement_key(name, row["equipment"]), set()).add(row["difficulty"])

    rows = []
    for selection in selections:
        expected = {"origin", "id", "name", "equipment", "category", "level"}
        if set(selection) not in (expected, expected | {"setup_equipment"}):
            raise ValueError("Invalid reviewed Free Exercise DB difficulty row.")
        origin, source_id = selection["origin"], selection["id"]
        target = active.get(stable_id("openbody", origin))
        pair = source_pairs.get(source_id)
        if (target is None or target["source"]["id"] != origin or pair is None or pair["canonical"] != origin
                or by_origin[origin] != 1 or by_source[source_id] != 1
                or openbody_lineage.get(origin) != "free-exercise-db"):
            raise ValueError(f"Difficulty review needs a one-to-one pinned OpenBody crosswalk for {origin}.")

        level = FREE_EXERCISE_LEVEL.get(selection["level"])
        gear = FREE_EXERCISE_GEAR.get(selection["equipment"])
        domain = FREE_EXERCISE_MODALITIES.get(selection["category"], set())
        setup = selection.get("setup_equipment", [])
        if (not isinstance(setup, list) or any(not isinstance(item, str) for item in setup)
                or not set(setup) <= PORTABLE | FACILITY | GEARLESS or len(set(setup)) != len(setup) or gear in setup):
            raise ValueError(f"Invalid reviewed Free Exercise DB setup for {origin}.")
        confirmed_bodyweight = selection["equipment"] is None and setup == ["bodyweight"]
        reviewed_gear = setup if confirmed_bodyweight else [gear, *setup]
        move = movement_key(target["name"], target["equipment"])
        if (not level or (not gear and not confirmed_bodyweight) or target["modality"] not in domain
                or selection["name"] != pair["name"] or move != movement_key(selection["name"], reviewed_gear)
                or rated.get(move, {level}) != {level}):
            raise ValueError(f"Difficulty review for {origin} needs a new Free Exercise DB variant check.")

        note = "The reviewed OpenBody crosswalk matches one Free Exercise DB record with the same movement and equipment."
        if confirmed_bodyweight:
            note += " The source instructions confirm bodyweight setup where the equipment field is blank."
        elif setup:
            note += " The matching supports or attachments were verified in the source setup instructions."
        rows.append({
            "id": target["id"], "name": target["name"], "equipment": target["equipment"], "difficulty": level,
            "basis": "reviewed-crosswalk", "publisher": FREE_EXERCISE_DB["name"], "source_id": source_id,
            "url": f"{FREE_EXERCISE_DB['url']}/blob/{FREE_EXERCISE_DB['revision']}/exercises/{quote(source_id, safe='')}.json",
            "note": note,
        })
    return rows


def reviewed_difficulties(active, source_difficulties, review, crosswalk_ratings=()):
    if not isinstance(review, dict) or set(review) != {"schema_version", "reviewed_on", "ratings"}:
        raise ValueError("Invalid difficulty review format.")
    review_date = review["reviewed_on"]
    if (review["schema_version"] != 1 or not isinstance(review_date, str)
            or date.fromisoformat(review_date).isoformat() != review_date
            or not isinstance(review["ratings"], list)):
        raise ValueError("Invalid difficulty review version, date, or ratings.")

    base_fields = {"id", "name", "equipment", "difficulty", "basis", "note"}
    updates = {}
    crosswalk_ids = {row["id"] for row in crosswalk_ratings}
    for row in [*review["ratings"], *crosswalk_ratings]:
        if not isinstance(row, dict) or not base_fields <= row.keys():
            raise ValueError("Difficulty review is missing a target, rating, or evidence note.")
        id_ = row["id"]
        if not isinstance(id_, str) or id_ not in active or id_ in updates:
            raise ValueError(f"Unknown or duplicate difficulty review target: {id_!r}")
        target = active[id_]
        if target["difficulty"] != "unknown":
            raise ValueError(f"Difficulty review would overwrite the existing rating for {id_}.")
        if row["name"] != target["name"] or row["equipment"] != target["equipment"]:
            raise ValueError(f"Difficulty review for {id_} needs a new variant check.")
        level, basis, note = row["difficulty"], row["basis"], row["note"]
        if not isinstance(level, str) or level not in DIFFICULTY_LEVELS or not plain_names([note]):
            raise ValueError(f"Invalid difficulty level or evidence note for {id_}.")
        proof = {"basis": basis}
        if basis == "pinned-alias" and row.keys() == base_fields | {"source_profile", "source_id"}:
            profile, origin = row["source_profile"], row["source_id"]
            if not isinstance(profile, str) or not isinstance(origin, str) or profile not in source_difficulties:
                raise ValueError(f"Invalid pinned difficulty reference for {id_}.")
            source = source_record(profile, origin)
            if source not in target.get("source_aliases", []) or source_difficulties[profile].get(origin) != level:
                raise ValueError(f"Pinned source rating or alias no longer matches {id_}.")
            proof.update(publisher=SOURCE_PROFILES[profile]["name"], url=source["url"], source_id=origin)
        elif (basis == "reviewed-crosswalk" and id_ in crosswalk_ids
              and row.keys() == base_fields | {"publisher", "url", "source_id"}):
            proof.update(publisher=row["publisher"], url=row["url"], source_id=row["source_id"])
        elif basis in ("published-rating", "specialist-skill", "documented-demands") and row.keys() == base_fields | {"publisher", "url"}:
            url = urlparse(row["url"]) if isinstance(row["url"], str) else None
            if not url or url.scheme != "https" or not url.hostname or not plain_names([row["publisher"]]):
                raise ValueError(f"Invalid difficulty evidence source for {id_}.")
            if basis == "specialist-skill" and level != "advanced":
                raise ValueError(f"Specialist skill ratings require an advanced level for {id_}.")
            proof.update(publisher=row["publisher"], url=row["url"])
        else:
            raise ValueError(f"Unsupported difficulty evidence for {id_}.")
        proof["note"] = note
        updates[id_] = (level, proof)

    unknown_before = sum(item["difficulty"] == "unknown" for item in active.values())
    for id_, (level, proof) in updates.items():
        active[id_].update(difficulty=level, difficulty_evidence=proof)
    by_basis = Counter(proof["basis"] for _, proof in updates.values())
    return {
        "reviewed_on": review_date,
        "previously_unclassified": unknown_before,
        "new_ratings": len(updates),
        "remaining_unclassified": unknown_before - len(updates),
        "by_basis": dict(sorted(by_basis.items())),
    }


def apply_equipment_reviews(active, match, *, read_source=Path.read_bytes):
    data = json.loads(read_source(EQUIPMENT_REVIEWS))
    if not isinstance(data, dict) or set(data) != {"schema_version", "rows"} or data["schema_version"] != 1:
        raise ValueError("Unexpected equipment review format.")
    seen = set()
    before_fields = {"equipment", "equipment_group", "tracking_type", "load_mode"}
    for row in data["rows"]:
        id_ = row["id"]
        item = active.get(id_)
        form = {key: row[key] for key in ("movement_pattern", "muscles") if key in row}
        reviewed_fields = before_fields | form.keys()
        if (item is None or id_ in seen or item["name"] != row["name"] or set(row["before"]) != reviewed_fields
                or any(item[key] != value for key, value in row["before"].items())):
            raise ValueError(f"Stale equipment review for {id_}.")
        equipment = row["equipment"]
        preserve_logging = row.get("preserve_logging", False)
        if (not equipment or equipment != sorted(set(equipment)) or set(equipment) - PORTABLE - FACILITY - GEARLESS
                or type(preserve_logging) is not bool
                or plain_names([row["publisher"], row["note"]]) != [row["publisher"], row["note"]]
                or urlparse(row["url"]).scheme != "https" or not urlparse(row["url"]).hostname):
            raise ValueError(f"Invalid reviewed equipment for {id_}.")
        if equipment != item["equipment"]:
            for key in match_keys(item):
                match[key].discard(id_)
                if not match[key]:
                    del match[key]
            item["equipment"] = equipment
            for key in match_keys(item):
                if key in match:
                    raise ValueError(f"Reviewed equipment needs a variant conflict check for {id_}.")
                match[key] = {id_}
        item["equipment_group"] = gear_group(equipment)
        item.update(form)
        if not preserve_logging:
            item["load_mode"] = "external" if set(equipment) & EXTERNAL_LOAD else "bodyweight"
            if item["tracking_type"] in {"bodyweight_reps", "weight_reps"}:
                item["tracking_type"] = "weight_reps" if item["load_mode"] == "external" else "bodyweight_reps"
        seen.add(id_)


def reviewed_rows(data):
    snapshot = json.loads(data)
    if not isinstance(snapshot, dict) or set(snapshot) != {"schema_version", "rows"} or snapshot["schema_version"] != 1:
        raise ValueError("Unexpected reviewed exercise manifest format.")
    rows = snapshot["rows"]
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows
    ):
        raise ValueError("Expected a list of reviewed exercises.")
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate reviewed exercise ID.")
    return rows


def reviewed_record(profile, origin, row):
    fields = {
        "id", "name", "aliases", "equipment", "difficulty", "modality", "movement_pattern", "tracking_type",
        "laterality", "muscles", "evidence",
    }
    assessments = {"documented-demands", "published-rating", "specialist-skill", "verified-form"}
    modalities = {"balance", "cardio", "mobility", "plyometric", "strength", "stretch", "yoga"}
    sides = {"alternating", "bilateral", "unilateral", "unknown"}
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError("Each reviewed exercise needs its movement and source metadata.")
    aliases = row["aliases"]
    evidence = row["evidence"]
    equipment = row["equipment"]
    muscles = row["muscles"]
    if (plain_names([row["name"], row["movement_pattern"]]) != [row["name"], row["movement_pattern"]]
            or not isinstance(aliases, list) or aliases != plain_names(aliases)
            or not isinstance(equipment, list) or not equipment
            or not isinstance(muscles, dict) or set(muscles) != {"primary", "secondary"}
            or any(not isinstance(tags, list) or tags != plain_names(tags) for tags in muscles.values())
            or not all(isinstance(row[key], str) and row[key] in options for key, options in (
                ("difficulty", DIFFICULTY_LEVELS | {"unknown"}), ("modality", modalities),
                ("tracking_type", TRACKING_TYPES), ("laterality", sides),
            ))):
        raise ValueError(f"Invalid Fitness Log movement metadata for {origin}.")
    if (not isinstance(evidence, dict) or set(evidence) != {"basis", "publisher", "url", "note"}
            or not isinstance(evidence["basis"], str) or evidence["basis"] not in assessments
            or (evidence["basis"] == "verified-form") != (row["difficulty"] == "unknown")
            or not plain_names([evidence["publisher"]])
            or not plain_names([evidence["note"]]) or not isinstance(evidence["url"], str)):
        raise ValueError(f"Invalid Fitness Log difficulty assessment for {origin}.")
    reference = urlparse(evidence["url"])
    if reference.scheme != "https" or not reference.hostname:
        raise ValueError(f"Invalid Fitness Log exercise reference for {origin}.")
    item = new_record(
        profile, origin, row["name"], aliases, equipment, row["modality"], row["movement_pattern"],
        row["difficulty"], muscle_tags(muscles), row["laterality"], tracking=row["tracking_type"],
    )
    field = "form_evidence" if row["difficulty"] == "unknown" else "difficulty_evidence"
    item[field] = evidence
    return item


def add_fitness_log_variants(catalog, active, match, *, read_source=Path.read_bytes):
    data = read_source(FITNESS_LOG_EXERCISES)
    rows = reviewed_rows(data)
    for row in rows:
        origin = row["id"]
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", origin) or len(origin) > 36:
            raise ValueError(f"Invalid Fitness Log exercise variant ID: {origin!r}.")
        item = reviewed_record("fitnesslog", origin, row)
        id_ = item["id"]
        keys = match_keys(item)
        if id_ in active or id_ in catalog["redirects"] or any(key in match for key in keys):
            raise ValueError(f"Fitness Log exercise variant already exists: {id_}.")
        active[id_] = item
        for key in keys:
            match[key] = {id_}
    if rows:
        catalog["sources"]["fitnesslog"] = {
            "name": "Fitness Log reviewed exercise variants", "url": CATALOG_NOTICES_URL,
            "attribution": CATALOG_NOTICES_URL, "license": ACTIVE_DATA_LICENSE,
            "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
            "snapshot_sha256": hashlib.sha256(data).hexdigest(),
            "outcomes": {"added": len(rows), "merged": 0, "deferred": 0, "total": len(rows)},
        }


def add_legacy_ids(catalog, active, manifest, id_pattern, *, read_source=Path.read_bytes):
    compatibility = json.loads(read_source(manifest))
    if (not isinstance(compatibility, dict) or set(compatibility) != {"schema_version", "redirects", "retired", "tracking"}
            or compatibility["schema_version"] != 1):
        raise ValueError("Invalid historic exercise compatibility manifest")
    redirects, retired, tracking = compatibility["redirects"], compatibility["retired"], compatibility["tracking"]
    if not all(isinstance(item, dict) for item in (redirects, retired, tracking)):
        raise ValueError("Historical redirects, labels, and tracking must be objects")
    legacy_ids = redirects.keys() | retired.keys()
    known_ids = active.keys() | catalog["redirects"].keys() | catalog["retired"].keys()
    if (
        redirects.keys() & retired.keys()
        or legacy_ids & known_ids
        or any(not re.fullmatch(id_pattern, key) for key in legacy_ids)
        or any(not isinstance(target, str) or target not in active for target in redirects.values())
        or any(not plain_names([title]) or len(title) > 80 for title in retired.values())
    ):
        raise ValueError("Invalid ID, redirect target, or label in historic exercise compatibility manifest")
    if tracking.keys() != retired.keys() or any(
        not isinstance(mode, dict) or set(mode) != {"tracking_type", "load_mode"}
        or not isinstance(mode["tracking_type"], str) or mode["tracking_type"] not in TRACKING_TYPES
        or not isinstance(mode["load_mode"], str) or mode["load_mode"] not in LOAD_MODES
        for mode in tracking.values()
    ):
        raise ValueError("Invalid historic exercise tracking defaults")
    catalog["redirects"].update(redirects)
    catalog["retired"].update(retired)
    catalog.setdefault("retired_tracking", {}).update(tracking)


def grow(catalog, *, apply_review=True, review_rounds=None, read_source=Path.read_bytes):
    active = {item["id"]: item for item in catalog["exercises"]}
    redirects = catalog["redirects"]
    for old, keep in BASE_MERGES.items():
        add_source_alias(active[keep], active.pop(old))
        redirects[old] = keep
    for id_, name in BASE_LABELS.items():
        item = active[id_]
        old = item["name"]
        labels = (set(item["aliases"]) | {old}) - {name}
        item.update(name=name, aliases=sorted(labels, key=lambda title: (title.casefold(), title)))
    for id_, incorrect in BASE_INCORRECT_ALIASES.items():
        item = active[id_]
        item["aliases"] = [alias for alias in item["aliases"] if alias not in incorrect]
    # The two verified records for the behind-the-back form assign different levels.
    active["oedb-1807"].update(difficulty="unknown", form_evidence={
        "basis": "verified-form",
        "publisher": "Major Fitness",
        "url": "https://www.majorfitness.com/blogs/training-tips/cable-lateral-raise",
        "note": "The cable crosses behind the torso during this single-arm raise. The two catalog sources for this form assign different levels.",
    })
    for old, target in list(redirects.items()):
        redirects[old] = BASE_MERGES.get(target, target)
    base_retire = BASE_RETIRE | BASE_RETIRE_WITH_TRACKING
    for archived in sorted(base_retire):
        item = active.pop(archived)
        catalog["retired"][archived] = item["name"]
        if archived in BASE_RETIRE_WITH_TRACKING:
            catalog.setdefault("retired_tracking", {})[archived] = {
                "tracking_type": item["tracking_type"], "load_mode": item["load_mode"],
            }
    catalog["sources"]["openexercisedb"]["outcomes"] = {
        "added": len(active),
        "merged": len(BASE_MERGES),
        "deferred": len(base_retire),
        "total": catalog["sources"]["openexercisedb"]["active_count"],
    }

    # The upstream exercise labels are useful aliases after these requirements
    # are corrected in the canonical records.
    for id_, gear, group in (
        ("oedb-501", ["bodyweight", "gymnastic_rings"], "minimal_equipment"),
        ("oedb-177", ["bicycle"], "minimal_equipment"),
    ):
        active[id_]["equipment"] = gear
        active[id_]["equipment_group"] = group

    match = {}
    for item in active.values():
        for key in match_keys(item):
            match.setdefault(key, set()).add(item["id"])

    source_difficulties = {}
    promotions = {row["id"]: row for row in reviewed_rows(read_source(CATALOG_PROMOTIONS))}
    for source, parse in (
        ("openbody", openbody_rows), ("openyoga", yoga_rows),
        ("workoutdb", workoutdb_rows),
    ):
        profile = SOURCE_PROFILES[source]
        counts = Counter({"added": 0, "merged": 0, "deferred": 0})
        snapshot = load_source(profile, read_source=read_source)
        if source == "workoutdb":
            source_difficulties[source] = {row["id"]: row["difficulty"] for row in snapshot["rows"]}
        if source == "openbody":
            openbody_lineage = {row["id"]: row.get("source") for row in snapshot}
            catalog["retired"].update({
                stable_id("openbody", row["id"]): row["names"][0]
                for row in snapshot
                if row["id"] in OPENBODY_RETIRE
            })
        for row, confirmed in parse(snapshot):
            if row is None:
                counts["deferred"] += 1
                continue
            id_ = row["id"]
            if id_ in active or id_ in redirects:
                raise ValueError(f"Duplicate stable ID {id_}")
            promotion = promotions.pop(id_, None)
            if promotion:
                imported = row
                row = reviewed_record(source, imported["source"]["id"], promotion)
                labels = set(row["aliases"]) | set(imported["aliases"]) | {imported["name"]}
                row["aliases"] = sorted(labels - {row["name"]}, key=lambda title: (title.casefold(), title))
            keys = match_keys(row)
            targets = set().union(*(match.get(key, set()) for key in keys))
            confirmed = redirects.get(confirmed, confirmed)
            if confirmed in active:
                targets = {confirmed}
            if promotion and targets:
                raise ValueError(f"Reviewed promotion {id_} matches another active exercise.")
            if len(targets) > 1:
                counts["deferred"] += 1
                continue
            if targets:
                canonical = targets.pop()
                redirects[id_] = canonical
                add_source_alias(active[canonical], row)
                counts["merged"] += 1
            else:
                canonical = id_
                active[id_] = row
                counts["added"] += 1
            for key in keys:
                match.setdefault(key, set()).add(canonical)
        eligible = len(snapshot["rows"]) if isinstance(snapshot, dict) else len(snapshot)
        total = snapshot.get("records_total", eligible) if isinstance(snapshot, dict) else eligible
        counts["deferred"] += total - eligible
        counts["total"] = total
        public = {key: value for key, value in profile.items() if key != "snapshot"}
        public["attribution"] = f"{profile['url']}/blob/{profile['revision']}/{profile['attribution_file']}"
        public["changes"] = "Movement metadata selected, classified, and deduplicated for Fitness Log."
        public["outcomes"] = dict(counts)
        catalog["sources"][source] = public

    if promotions:
        raise ValueError(f"Unknown reviewed exercise promotions: {', '.join(promotions)}.")
    apply_equipment_reviews(active, match, read_source=read_source)
    if apply_review:
        review_files = DIFFICULTY_REVIEW_ROUNDS[:review_rounds]
        if not review_files:
            raise ValueError("Select at least one difficulty review round.")
        review = json.loads(read_source(review_files[0]))
        selections = load_source(FREE_EXERCISE_DB, read_source=read_source)
        for path in review_files[1:]:
            extra = json.loads(read_source(path))
            if (not isinstance(extra, dict) or set(extra) != set(review) or extra["schema_version"] != review["schema_version"]
                    or not isinstance(extra["ratings"], list)):
                raise ValueError(f"Unexpected difficulty review format in {path.name}.")
            review = dict(review, reviewed_on=extra["reviewed_on"], ratings=review["ratings"] + extra["ratings"])
        if DIFFICULTY_ADDITIONS in review_files:
            selections += load_source(FREE_EXERCISE_DB_ADDITIONS, read_source=read_source)
        crosswalk_ratings = reviewed_crosswalk_ratings(
            active, openbody_lineage, load_source(OPENBODY_FREE_CROSSWALK, read_source=read_source), selections,
        )
        catalog["difficulty_review"] = reviewed_difficulties(active, source_difficulties, review, crosswalk_ratings)
        catalog["difficulty_review"]["crosswalk_source"] = {
            **{key: value for key, value in FREE_EXERCISE_DB.items() if key != "snapshot"},
            "license_url": f"{FREE_EXERCISE_DB['url']}/blob/{FREE_EXERCISE_DB['revision']}/LICENSE.md",
            "crosswalk_url": f"{SOURCE_PROFILES['openbody']['url']}/blob/{SOURCE_PROFILES['openbody']['revision']}/crosswalk/free-exercise-db.json",
            "crosswalk_sha256": OPENBODY_FREE_CROSSWALK["snapshot_sha256"],
        }
        if DIFFICULTY_ADDITIONS in review_files:
            catalog["difficulty_review"]["crosswalk_source"]["additions_sha256"] = FREE_EXERCISE_DB_ADDITIONS["snapshot_sha256"]
    add_fitness_log_variants(catalog, active, match, read_source=read_source)
    add_legacy_ids(catalog, active, LEGACY_ACTIVITY_IDS, r"openactivity-lib-[0-9]{13}-[a-z0-9]{6}", read_source=read_source)
    add_legacy_ids(catalog, active, LEGACY_IMPORTED_IDS, r"(?:openbody|openyoga|workoutdb)-[a-z0-9-]+", read_source=read_source)
    add_legacy_ids(catalog, active, LEGACY_WGER_IDS, r"oedb-[0-9]{1,12}", read_source=read_source)
    catalog["exercises"] = sorted(active.values(), key=lambda row: (row["name"].casefold(), row["id"]))
    if not set(redirects.values()) <= active.keys():
        raise ValueError("A retired alias cannot be used as a canonical exercise.")
    catalog["dataset_license"] = ACTIVE_DATA_LICENSE
    catalog["counts"] = {
        "active": len(active),
        "redirects": len(redirects),
        "retired": len(catalog["retired"]),
        "by_equipment": dict(sorted(Counter(item["equipment_group"] for item in active.values()).items())),
        "by_difficulty": dict(sorted(Counter(item["difficulty"] for item in active.values()).items())),
    }
    return catalog
