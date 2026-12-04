"""Validate workout rotation completions against a saved plan and journal."""

from datetime import date


EARLIEST_ROTATION_DATE = date(1901, 1, 1)


class RotationConflict(ValueError):
    """The requested completion no longer fits the saved rotation."""


def reporting_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed >= EARLIEST_ROTATION_DATE and parsed.isoformat() == value else None


def completed_rotation(rotation, records):
    if not rotation:
        return {}
    markers = {
        day: marker for day, entry in records.items()
        if isinstance(marker := entry.get("rotationCompletion"), dict) and marker.get("rotationId") == rotation["id"]
    }
    routine_ids = rotation["routineIds"]
    completed = {}
    for day, marker in sorted(markers.items()):
        ordinal = len(completed)
        recorded_ordinal = marker.get("ordinal")
        if (day >= rotation["startDate"] and reporting_date(day) is not None
                and type(recorded_ordinal) is int and recorded_ordinal == ordinal
                and marker.get("routineId") == routine_ids[ordinal % len(routine_ids)]):
            completed[day] = marker
    return completed


def active_program_week(plan, parsed):
    active = plan.get("activeProgram")
    if active is None:
        return None
    index = (parsed - date.fromisoformat(active["startDate"])).days // 7
    program = next((item for item in plan.get("programs", []) if item["id"] == active["programId"]), None)
    return (program, index) if program is not None and 0 <= index < len(program["weeks"]) else None


def blocked_by_schedule(plan, day, parsed):
    return day in plan.get("dateOverrides", {}) or active_program_week(plan, parsed) is not None


def scheduled_workout(plan, day, weekday, records, *, rotation_completions=None):
    """Resolve the same dated assignment as FitnessLibrary.planned in the owner app."""
    day_key = day.isoformat()
    context = {}
    program_week = active_program_week(plan, day)
    if program_week is not None:
        program, index = program_week
        context["program"] = {"week": index + 1, "totalWeeks": len(program["weeks"])}

    overrides = plan.get("dateOverrides", {})
    if day_key in overrides:
        return overrides[day_key], {"source": "override", **context}
    if program_week is not None:
        return program["weeks"][index].get(weekday), {"source": "program", **context}
    rotation = plan.get("rotation")
    if rotation is not None and day_key >= rotation["startDate"]:
        completions = completed_rotation(rotation, records) if rotation_completions is None else rotation_completions
        ordinal = sum(completed_day < day_key for completed_day in completions)
        return rotation["routineIds"][ordinal % len(rotation["routineIds"])], {
            "source": "rotation", "rotation": {"ordinal": ordinal, "completed": day_key in completions},
        }
    return plan["schedule"].get(weekday), {"source": "weekly"}


def merge_history(saved, proposed):
    """Keep saved completion records while applying a whole-journal edit."""
    additions = {day: marker for day, entry in proposed.items() if (marker := entry.get("rotationCompletion"))}
    for day, previous in saved.items():
        marker = previous.get("rotationCompletion")
        if marker is None:
            continue
        if additions.pop(day, marker) != marker:
            raise RotationConflict("This date already has a saved rotation completion.")
        proposed.setdefault(day, {})["rotationCompletion"] = marker
    return additions


def validate_completions(plan, saved, proposed, additions, today, *, restore=False):
    rotation = plan.get("rotation")
    active_additions = set()
    for day, marker in additions.items():
        parsed = reporting_date(day)
        if parsed is None or parsed > today:
            raise RotationConflict("A rotation completion needs a valid reporting date through today.")
        current = rotation is not None and rotation["id"] == marker["rotationId"]
        if restore and not current:
            continue
        if not current:
            raise RotationConflict("The saved rotation changed. Refresh before completing this workout.")
        if not restore and blocked_by_schedule(plan, day, parsed):
            raise RotationConflict("A date override or active program is scheduled for this date.")
        active_additions.add(day)
    if active_additions:
        accepted = completed_rotation(rotation, proposed)
        if not (active_additions | completed_rotation(rotation, saved).keys()) <= accepted.keys():
            raise RotationConflict("The saved rotation progress changed. Refresh before completing this workout.")


def offline_progress(plan, records, first, last):
    rotation = plan.get("rotation")
    if rotation is None:
        return None
    completed = completed_rotation(rotation, records)
    return {
        "rotationId": rotation["id"],
        "priorCount": sum(day < first for day in completed),
        "completions": {day: marker for day, marker in completed.items() if first <= day <= last},
    }
