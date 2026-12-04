"""Owner-selected preferences stored separately from daily log entries."""

from contextlib import closing
import json

from muscle_progress import PRIMARY_MUSCLE_GROUPS


LEGACY_TARGET_LIMITS = {"trainingDaysPerWeek": 7, "dailySteps": 200000, "nightlySleepMinutes": 1440}
TARGET_LIMITS = {**LEGACY_TARGET_LIMITS, "proteinMealsPerDay": 3, "produceMealsPerDay": 3, "weightGrams": 1_000_000}
MUSCLE_SET_TARGET_LIMITS = dict.fromkeys(PRIMARY_MUSCLE_GROUPS, 999)
PREFERENCE_FIELDS = {"targets", "targetChanges", "setupDismissed", "displayUnits", "tracking", "muscleSetTargetChanges"}
TRACKING_FIELDS = {"nutrition", "measurements", "health", "recovery"}


def validate_targets(targets, limits, *, allow_clear=False):
    if not isinstance(targets, dict) or targets.keys() - limits.keys():
        raise ValueError("Unknown progress target.")
    for key, value in targets.items():
        if value is None and allow_clear:
            continue
        if type(value) is not int or not 1 <= value <= limits[key]:
            raise ValueError("Targets must be whole numbers within the stated range.")


def clean_preferences(payload):
    if (not isinstance(payload, dict) or "revision" not in payload
            or payload.keys() - (PREFERENCE_FIELDS | {"revision"})):
        raise ValueError("Send a revision and supported preferences.")
    revision = payload["revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid preferences revision.")
    patch = {key: value for key, value in payload.items() if key != "revision"}
    if "targets" in patch and "targetChanges" in patch:
        raise ValueError("Send either targets or targetChanges.")
    if "targets" in patch:
        validate_targets(patch["targets"], LEGACY_TARGET_LIMITS)
    if "targetChanges" in patch:
        validate_targets(patch["targetChanges"], TARGET_LIMITS, allow_clear=True)
    if "muscleSetTargetChanges" in patch:
        validate_targets(patch["muscleSetTargetChanges"], MUSCLE_SET_TARGET_LIMITS, allow_clear=True)
    if "setupDismissed" in patch and type(patch["setupDismissed"]) is not bool:
        raise ValueError("Getting-started dismissal must be true or false.")
    if patch.get("displayUnits") not in (None, "metric", "imperial"):
        raise ValueError("Display units must be metric, imperial, or null to use the server default.")
    if "tracking" in patch:
        tracking = patch["tracking"]
        if not isinstance(tracking, dict) or tracking.keys() - TRACKING_FIELDS:
            raise ValueError("Send only supported tracking preferences.")
        if any(value is not None and type(value) is not bool for value in tracking.values()):
            raise ValueError("Tracking preferences must be true, false, or null to use the default.")
    return revision, patch


class PreferencesStore:
    """Save owner preferences atomically with a separate compare-and-swap revision."""

    def __init__(self, connect):
        self.connect = connect
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    targets TEXT NOT NULL
                )
            """)
            connection.execute("INSERT OR IGNORE INTO owner_preferences VALUES (1, 0, '{}')")
            # Keep the original table shape readable by earlier server versions.
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_preference_options (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    setup_dismissed INTEGER NOT NULL CHECK (setup_dismissed IN (0, 1)),
                    display_units TEXT CHECK (display_units IS NULL OR display_units IN ('metric', 'imperial'))
                )
            """)
            connection.execute("INSERT OR IGNORE INTO owner_preference_options VALUES (1, 0, NULL)")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_tracking_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    tracking TEXT NOT NULL
                )
            """)
            connection.execute("INSERT OR IGNORE INTO owner_tracking_preferences VALUES (1, '{}')")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_muscle_set_targets (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    muscle_set_targets TEXT NOT NULL
                )
            """)
            connection.execute("INSERT OR IGNORE INTO owner_muscle_set_targets VALUES (1, '{}')")

    @staticmethod
    def _read(connection):
        revision, targets, setup_dismissed, display_units, tracking, muscle_set_targets = connection.execute("""
            SELECT revision, targets, setup_dismissed, display_units, tracking, muscle_set_targets
            FROM owner_preferences
            JOIN owner_preference_options USING (id)
            JOIN owner_tracking_preferences USING (id)
            JOIN owner_muscle_set_targets USING (id)
            WHERE id = 1
        """).fetchone()
        settings = {"revision": revision, "targets": json.loads(targets)}
        if setup_dismissed:
            settings["setupDismissed"] = True
        if display_units is not None:
            settings["displayUnits"] = display_units
        if overrides := json.loads(tracking):
            settings["tracking"] = overrides
        if goals := json.loads(muscle_set_targets):
            settings["muscleSetTargets"] = goals
        return settings

    def read(self):
        with closing(self.connect()) as connection:
            return self._read(connection)

    @staticmethod
    def muscle_targets_in_transaction(connection):
        serialized, = connection.execute("SELECT muscle_set_targets FROM owner_muscle_set_targets WHERE id = 1").fetchone()
        return json.loads(serialized)

    def write(self, payload):
        revision, patch = clean_preferences(payload)
        legacy_targets = patch.pop("targets", None)
        target_changes = patch.pop("targetChanges", {})
        tracking_patch = patch.pop("tracking", {})
        muscle_set_target_changes = patch.pop("muscleSetTargetChanges", {})
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            before = self._read(connection)
            if revision != before["revision"]:
                return None
            after = {**before, **patch}
            if legacy_targets is not None:
                # Older clients replace the targets they know about.
                newer_targets = {key: value for key, value in before["targets"].items() if key not in LEGACY_TARGET_LIMITS}
                after["targets"] = {**newer_targets, **legacy_targets}
            elif target_changes:
                targets = {**before["targets"], **target_changes}
                after["targets"] = {key: value for key, value in targets.items() if value is not None}
            if after.get("setupDismissed") is False:
                del after["setupDismissed"]
            if "displayUnits" in after and after["displayUnits"] is None:
                del after["displayUnits"]
            for field, changes in (("tracking", tracking_patch), ("muscleSetTargets", muscle_set_target_changes)):
                if not changes:
                    continue
                overrides = {**before.get(field, {}), **changes}
                values = {key: value for key, value in sorted(overrides.items()) if value is not None}
                if values:
                    after[field] = values
                else:
                    after.pop(field, None)
            if before == after:
                return before

            after["revision"] += 1
            if before["targets"] != after["targets"]:
                serialized = json.dumps(after["targets"], sort_keys=True, separators=(",", ":"))
                connection.execute(
                    "UPDATE owner_preferences SET revision = ?, targets = ? WHERE id = 1",
                    (after["revision"], serialized),
                )
            else:
                connection.execute("UPDATE owner_preferences SET revision = ? WHERE id = 1", (after["revision"],))
            if any(before.get(key) != after.get(key) for key in ("setupDismissed", "displayUnits")):
                connection.execute(
                    "UPDATE owner_preference_options SET setup_dismissed = ?, display_units = ? WHERE id = 1",
                    (after.get("setupDismissed", False), after.get("displayUnits")),
                )
            if before.get("tracking") != after.get("tracking"):
                serialized = json.dumps(after.get("tracking", {}), sort_keys=True, separators=(",", ":"))
                connection.execute("UPDATE owner_tracking_preferences SET tracking = ? WHERE id = 1", (serialized,))
            if before.get("muscleSetTargets") != after.get("muscleSetTargets"):
                serialized = json.dumps(after.get("muscleSetTargets", {}), sort_keys=True, separators=(",", ":"))
                connection.execute("UPDATE owner_muscle_set_targets SET muscle_set_targets = ? WHERE id = 1", (serialized,))
        return after
