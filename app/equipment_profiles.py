"""Owner-saved equipment profiles with an independent SQLite revision."""

from contextlib import closing
import json
import re


_PROFILE_ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
_MAX_PROFILES = 8
_MAX_NAME_LENGTH = 60

# Concrete catalog tags plus two supports used by the built-in workouts.
# Bodyweight is implicit, and "other" does not identify a usable item.
EQUIPMENT_PROFILE_TAGS = frozenset("""
    ab_wheel agility_ladder air_bike ankle_straps atlas_stone balance_pad band_anchor barbell battle_ropes bicycle
    bosu_ball cable cable_tower cambered_barbell campus_board cardio_machine chains chair circus_dumbbell climbing_rope cones
    decline_bench dip_bars dowel dumbbell ez_bar flat_bench foam_roller foot_straps gymnastic_rings hand_gripper hangboard
    incline_bench jump_rope kettlebell kickboard lacrosse_ball landmine mace machine mat medicine_ball monkey_bars
    parallettes partner platform plyo_box pool power_rack preacher_bench pullup_bar punching_bag resistance_band
    roman_chair sandbag ski_ergometer slam_ball sled sled_strap sledgehammer sliders smith_machine squat_rack
    stable_support stair_climber straight_dip_bar stretch_strap suspension_trainer swiss_ball tow_harness tow_strap towel
    tractor_tire training_board trap_bar wall weight_plate wrist_roller yoke
""".split())


def _serialize(content):
    return json.dumps(content, sort_keys=True, separators=(",", ":"))


def clean_equipment_profiles(payload):
    if not isinstance(payload, dict) or payload.keys() != {"revision", "profiles", "activeId"}:
        raise ValueError("Send a revision, equipment profiles and an active profile ID or null.")
    revision = payload["revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid equipment profiles revision.")
    profiles = payload["profiles"]
    if not isinstance(profiles, list) or len(profiles) > _MAX_PROFILES:
        raise ValueError(f"Send a list of up to {_MAX_PROFILES} equipment profiles.")

    cleaned = []
    profile_ids = set()
    for profile in profiles:
        if not isinstance(profile, dict) or profile.keys() != {"id", "name", "equipment"}:
            raise ValueError("An equipment profile needs its ID, name and equipment list.")
        profile_id = profile["id"]
        if not isinstance(profile_id, str) or not _PROFILE_ID.fullmatch(profile_id):
            raise ValueError("Invalid equipment profile ID.")
        if profile_id in profile_ids:
            raise ValueError("Equipment profile IDs must be unique.")
        profile_ids.add(profile_id)
        name = profile["name"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= _MAX_NAME_LENGTH:
            raise ValueError(f"Profile names must contain 1–{_MAX_NAME_LENGTH} characters.")
        equipment = profile["equipment"]
        if not isinstance(equipment, list) or len(equipment) > len(EQUIPMENT_PROFILE_TAGS):
            raise ValueError("Send a list of supported equipment tags for each profile.")
        if any(not isinstance(tag, str) or tag not in EQUIPMENT_PROFILE_TAGS for tag in equipment):
            raise ValueError("The equipment list contains an unsupported tag.")
        if len(set(equipment)) != len(equipment):
            raise ValueError("Equipment tags in a profile must be unique.")
        cleaned.append({"id": profile_id, "name": name.strip(), "equipment": sorted(equipment)})

    active = payload["activeId"]
    if active is not None and (not isinstance(active, str) or active not in profile_ids):
        raise ValueError("The active equipment profile must exist in the profiles list.")
    return revision, {"profiles": cleaned, "activeId": active}


class EquipmentProfilesStore:
    def __init__(self, connect):
        self.connect = connect
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_equipment_profiles (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    content TEXT NOT NULL
                )
            """)
            connection.execute(
                "INSERT OR IGNORE INTO owner_equipment_profiles VALUES (1, 0, ?)",
                (_serialize({"profiles": [], "activeId": None}),),
            )

    def read(self):
        with closing(self.connect()) as connection:
            revision, serialized = connection.execute(
                "SELECT revision, content FROM owner_equipment_profiles WHERE id = 1"
            ).fetchone()
        return {"revision": revision, **json.loads(serialized)}

    def write(self, payload):
        revision, content = clean_equipment_profiles(payload)
        serialized = _serialize(content)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            latest, before = connection.execute(
                "SELECT revision, content FROM owner_equipment_profiles WHERE id = 1"
            ).fetchone()
            if latest != revision:
                return None
            if serialized != before:
                revision += 1
                connection.execute(
                    "UPDATE owner_equipment_profiles SET revision = ?, content = ? WHERE id = 1",
                    (revision, serialized),
                )
        return {"revision": revision, **content}
