"""Expose a small Fitness Log API projection over local MCP stdio."""

from datetime import date as calendar_date, timedelta
from decimal import Decimal
from math import floor
import sys
from types import NoneType
from typing import Annotated, Generic, Literal, TypeVar, get_args
from urllib.parse import urlsplit
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from .transport import ApiClient, ApiError, ConfigurationError, Route

EquipmentGroup = Literal["bodyweight", "minimal_equipment", "full_gym"]
EquipmentTag = Annotated[str, Field(strict=True, min_length=1, max_length=48, pattern=r"^[a-z][a-z0-9_]*$")]
Difficulty = Literal["beginner", "intermediate", "advanced", "unknown"]
BodyweightOrBand = Literal["bodyweight", "band-1", "band-2", "band-3", "band-4", "band-5"]
Resistance = Literal[BodyweightOrBand, "external-load"]
SetType = Literal["warm-up", "work", "drop", "failure"]
Side = Literal["left", "right"]
HistorySide = Literal["left", "right", "unlabelled"]
RecordedSetType = Literal["warm-up", "drop", "failure"]
Unit = Literal["kg", "lb"]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Day = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
ScheduleSource = Literal["override", "program", "rotation", "weekly"]
ScheduleStatus = Literal["scheduled", "rest", "skipped", "conditional", "completed"]
EARLIEST_TRAINING_DATE = calendar_date(1901, 1, 1)
ScheduleDays = Annotated[int, Field(strict=True, ge=1, le=28)]
ExerciseId = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[a-z][a-z0-9-]*$")]
Reps = Annotated[int, Field(strict=True, ge=1, le=99)]
Sets = Annotated[int, Field(strict=True, ge=1, le=8)]
Load = Annotated[float, Field(strict=True, ge=0, le=2500, allow_inf_nan=False)]
DurationSeconds = Annotated[int, Field(strict=True, ge=1, le=86_400)]
RoutineDurationSeconds = Annotated[int, Field(strict=True, ge=1, le=600)]
RoutineRestSeconds = Annotated[int, Field(strict=True, ge=0, le=600)]
DistanceMeters = Annotated[float, Field(strict=True, ge=0.1, le=1_000_000, allow_inf_nan=False)]
Rpe = Annotated[float, Field(strict=True, ge=1, le=10, multiple_of=0.5, allow_inf_nan=False)]
Rir = Annotated[int, Field(strict=True, ge=0, le=10,
                          description="Estimated additional reps at the end of a set. Requires recorded reps.")]
PlanRevision = Annotated[int, Field(strict=True, ge=0, le=9_007_199_254_740_991)]
SetNumber = Annotated[int, Field(strict=True, ge=1, le=8)]
MealCount = Annotated[int, Field(strict=True, ge=0, le=3)]
WeightKg = Annotated[float, Field(strict=True, ge=0.1, le=1000, allow_inf_nan=False)]
WaistCm = Annotated[float, Field(strict=True, ge=0.1, le=2000, allow_inf_nan=False)]
WorkoutSnapshot = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
LoadStep = Annotated[float, Field(strict=True, gt=0, le=2500, allow_inf_nan=False,
                                 description="Positive load increase with at most two decimal places.")]


def is_absent(value):
    return value is None


def require_supplied_value(value):
    if value is None:
        raise ValueError("Omit unused optional fields.")
    return value


Value = TypeVar("Value")
Omittable = Annotated[Value | SkipJsonSchema[None], BeforeValidator(require_supplied_value)]


def distinct_supplemental_ids(ids):
    if len(set(ids)) != len(ids):
        raise ValueError("Supply each completed exercise ID at most once.")
    return ids


SupplementalIds = Annotated[
    list[ExerciseId], Field(strict=True, max_length=16, json_schema_extra={"uniqueItems": True}),
    AfterValidator(distinct_supplemental_ids),
]
SupplementalExerciseName = Annotated[str, Field(strict=True, min_length=1)]
SupplementalRoutineName = Annotated[str, Field(strict=True, min_length=1, max_length=80)]


class Exercise(BaseModel):
    id: ExerciseId
    name: str
    equipmentGroup: EquipmentGroup
    difficulty: Difficulty


class ExerciseDetails(BaseModel):
    equipment: list[EquipmentTag]
    trackingType: Literal["bodyweight_reps", "weight_reps", "time", "time_weight", "distance_time"]
    loadMode: Literal["assisted", "bodyweight", "external", "variable"]


class ExerciseSearchResult(Exercise):
    details: Omittable[ExerciseDetails] = Field(default_factory=NoneType, exclude_if=is_absent)


class ExerciseGuidance(BaseModel):
    writtenGuide: Annotated[bool, Field(strict=True)]
    detailed3D: Annotated[bool, Field(strict=True)]


GuideCue = Annotated[str, Field(strict=True, min_length=1, max_length=320)]


class ExerciseFormGuide(BaseModel):
    setup: GuideCue
    movement: GuideCue
    check: GuideCue
    publisher: Annotated[str, Field(strict=True, min_length=1, max_length=120)]
    url: Annotated[str, Field(strict=True, min_length=1, max_length=2048)]

    @field_validator("setup", "movement", "check", "publisher")
    @classmethod
    def validate_text(cls, value):
        if not value.isprintable() or value != value.strip():
            raise ValueError("Guide text must be printable and trimmed.")
        return value

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        invalid = "The form reference must use HTTPS without credentials."
        if (not value.startswith("https://") or not value.isprintable() or "\\" in value
                or any(character.isspace() for character in value)):
            raise ValueError(invalid)
        try:
            url = urlsplit(value)
            _ = url.port  # Accessing the port validates its numeric range.
        except ValueError:
            raise ValueError(invalid) from None
        if not url.hostname or "@" in url.netloc or "%" in url.netloc:
            raise ValueError(invalid)
        return value


class CatalogExerciseDetails(ExerciseSearchResult):
    guidance: ExerciseGuidance
    formGuide: Omittable[ExerciseFormGuide] = Field(default_factory=NoneType, exclude_if=is_absent)

    @model_validator(mode="after")
    def validate_guide_availability(self):
        if self.guidance.writtenGuide != (self.formGuide is not None):
            raise ValueError("Written guide availability must match the form guide.")
        return self


ExerciseItem = TypeVar("ExerciseItem", bound=Exercise)


class ExercisePage(BaseModel, Generic[ExerciseItem]):
    items: Annotated[list[ExerciseItem], Field(max_length=50)]
    nextCursor: str | None


class ExerciseVariations(BaseModel):
    exerciseId: ExerciseId
    easier: list[Exercise]
    harder: list[Exercise]
    alternatives: list[Exercise]


class ActiveEquipment(BaseModel):
    equipment: list[EquipmentTag]


class Progression(BaseModel):
    model_config = ConfigDict(
        hide_input_in_errors=True,
        json_schema_extra={"dependentRequired": {"loadStep": ["loadUnit"], "loadUnit": ["loadStep"]}},
    )

    minReps: Reps
    maxReps: Reps
    loadStep: Omittable[LoadStep] = Field(default_factory=NoneType, exclude_if=is_absent)
    loadUnit: Omittable[Unit] = Field(default_factory=NoneType, exclude_if=is_absent)

    @model_validator(mode="after")
    def validate_progression(self):
        if self.minReps > self.maxReps:
            raise ValueError("Minimum reps must be at most maximum reps.")
        if (self.loadStep is None) != (self.loadUnit is None):
            raise ValueError("Supply both a load step and unit, or omit both.")
        if self.loadStep is not None and Decimal(str(self.loadStep)) % Decimal("0.01"):
            raise ValueError("Use at most two decimal places for the load step.")
        return self


class BodyweightOrBandTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    resistance: BodyweightOrBand


class ExternalLoadTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    resistance: Literal["external-load"]
    load: Annotated[Load, Field(description="External load with at most two decimal places.")]
    unit: Unit

    @model_validator(mode="after")
    def validate_load_precision(self):
        if self.load != round(self.load, 2):
            raise ValueError("Use at most two decimal places for the target load.")
        return self


TargetResistance = Annotated[BodyweightOrBandTarget | ExternalLoadTarget, Field(discriminator="resistance")]


class RoutineSetTarget(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True,
        json_schema_extra={"anyOf": [{"required": [name]} for name in ("reps", "durationSeconds", "targetResistance")]},
    )

    setNumber: SetNumber
    reps: Omittable[Reps] = Field(default_factory=NoneType, exclude_if=is_absent)
    durationSeconds: Omittable[RoutineDurationSeconds] = Field(default_factory=NoneType, exclude_if=is_absent)
    targetResistance: Omittable[TargetResistance] = Field(default_factory=NoneType, exclude_if=is_absent)

    @model_validator(mode="after")
    def require_overrides(self):
        if self.reps is None and self.durationSeconds is None and self.targetResistance is None:
            raise ValueError("A set target needs a rep, duration, or resistance override.")
        return self


class ExerciseSetTargets(BaseModel):
    sets: Sets
    setTargets: Omittable[Annotated[list[RoutineSetTarget], Field(strict=True, min_length=1, max_length=8)]] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description=("Optional overrides by one-based set number. Each set number must be unique and at most sets. "
                     "Missing rows and fields inherit the exercise defaults. Returned in set order."),
    )

    @model_validator(mode="after")
    def validate_set_targets(self):
        if self.setTargets is not None:
            numbers = {target.setNumber for target in self.setTargets}
            if len(numbers) != len(self.setTargets) or max(numbers) > self.sets:
                raise ValueError("Set targets need unique set numbers within the exercise's set count.")
            self.setTargets = sorted(self.setTargets, key=lambda target: target.setNumber)
        return self


class PlannedExercise(ExerciseSetTargets):
    exerciseId: ExerciseId
    reps: Reps
    durationSeconds: Omittable[RoutineDurationSeconds] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Optional timed exercise target in seconds. Omit to use the routine or browser timing default.",
    )
    restSeconds: Omittable[RoutineRestSeconds] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Rest target for this exercise. Zero skips the timed rest. Omit to use the routine or browser default.",
    )
    targetResistance: Omittable[TargetResistance] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Optional planned resistance. Performed sets record their own resistance and load separately.",
    )
    pairedWithNext: bool = Field(
        default=False,
        strict=True,
        description="Pair this exercise with the next exercise in a superset. Leave false on the final exercise.",
        exclude_if=lambda value: value is False,
    )
    progression: Omittable[Progression] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Opt-in rep range and optional load step. Omit for manual progression.",
    )


class IntervalTiming(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    workSeconds: Annotated[int, Field(strict=True, ge=1, le=600)]
    restSeconds: RoutineRestSeconds


class Routine(BaseModel):
    id: str
    name: str
    exercises: list[PlannedExercise]
    intervals: Omittable[IntervalTiming] = Field(default_factory=NoneType, exclude_if=is_absent)


class Routines(BaseModel):
    revision: PlanRevision
    items: Annotated[list[Routine], Field(max_length=50)]
    schedule: dict[Weekday, str]
    nextOffset: Annotated[int, Field(ge=1, le=199)] | None


class PlannedProgramWeek(BaseModel):
    week: Annotated[int, Field(strict=True, ge=1, le=16)]
    totalWeeks: Annotated[int, Field(strict=True, ge=1, le=16)]


class PlannedRotationStatus(BaseModel):
    ordinal: Annotated[int, Field(strict=True, ge=0, le=3_000_000)]
    completed: Annotated[bool, Field(strict=True)]


class PlannedWorkout(BaseModel):
    date: Day
    weekday: Weekday
    source: ScheduleSource
    planRevision: PlanRevision
    journalRevision: PlanRevision
    routine: Routine | None
    program: Omittable[PlannedProgramWeek] = Field(default_factory=NoneType, exclude_if=is_absent)
    rotation: Omittable[PlannedRotationStatus] = Field(default_factory=NoneType, exclude_if=is_absent)


class ScheduledRoutine(BaseModel):
    id: ExerciseId
    name: Annotated[str, Field(min_length=1, max_length=80)]


class WorkoutScheduleDay(BaseModel):
    date: Day
    weekday: Weekday
    source: ScheduleSource
    status: ScheduleStatus
    routine: ScheduledRoutine | None
    program: Omittable[PlannedProgramWeek] = Field(default_factory=NoneType, exclude_if=is_absent)


class WorkoutSchedule(BaseModel):
    from_date: Day = Field(alias="from")
    through: Day
    today: Day
    planRevision: PlanRevision
    journalRevision: PlanRevision
    items: Annotated[list[WorkoutScheduleDay], Field(min_length=1, max_length=28)]

    @model_validator(mode="after")
    def validate_range(self):
        first = calendar_date.fromisoformat(self.from_date)
        last = calendar_date.fromisoformat(self.through)
        today = calendar_date.fromisoformat(self.today)
        if first < today or (last - first).days + 1 != len(self.items):
            raise ValueError("The schedule needs a current or future consecutive range.")
        for offset, item in enumerate(self.items):
            day = first + timedelta(days=offset)
            if item.date != day.isoformat() or item.weekday != get_args(Weekday)[day.weekday()]:
                raise ValueError("Schedule dates and weekdays must follow the requested range.")
            if (item.routine is not None) != (item.status in ("scheduled", "completed")):
                raise ValueError("Only scheduled or completed dates have a routine.")
            if (item.source == "rotation" and day > today) != (item.status == "conditional"):
                raise ValueError("Only future rotation dates are conditional.")
        return self


class TrainingWeekAssignment(BaseModel):
    status: ScheduleStatus
    routine: ScheduledRoutine | None

    @model_validator(mode="after")
    def validate_routine_status(self):
        if (self.routine is not None) != (self.status in ("scheduled", "completed")):
            raise ValueError("Only scheduled or completed dates have a routine.")
        return self


class TrainingWeekDay(BaseModel):
    date: Day
    logged: Annotated[bool, Field(strict=True)]
    schedule: TrainingWeekAssignment | None


class TrainingWeekReport(BaseModel):
    week: Day
    today: Day
    planRevision: PlanRevision
    journalRevision: PlanRevision
    items: Annotated[list[TrainingWeekDay], Field(min_length=1, max_length=7)]

    @model_validator(mode="after")
    def validate_week(self):
        week = calendar_date.fromisoformat(self.week)
        today = calendar_date.fromisoformat(self.today)
        earliest_week = EARLIEST_TRAINING_DATE - timedelta(days=EARLIEST_TRAINING_DATE.weekday())
        if week < earliest_week or week.weekday() != 0 or today < EARLIEST_TRAINING_DATE:
            raise ValueError("The week and today must be in the supported reporting window.")
        first = max(week, EARLIEST_TRAINING_DATE)
        last = week + timedelta(days=min(6, (calendar_date.max - week).days))
        if len(self.items) != (last - first).days + 1:
            raise ValueError("The training week must cover every supported date of the selected week.")
        for offset, item in enumerate(self.items):
            day = first + timedelta(days=offset)
            if item.date != day.isoformat() or (item.schedule is None) != (day < today):
                raise ValueError("Training week dates must be consecutive and only past dates omit the schedule.")
            if day > today and item.logged:
                raise ValueError("Future training dates cannot be logged.")
            if item.schedule is not None:
                if item.schedule.status == "conditional" and day <= today:
                    raise ValueError("Only future assignments can be conditional.")
                if item.schedule.status == "completed" and not (day == today and item.logged):
                    raise ValueError("A completed assignment must be logged today.")
        return self


class SupplementalRepRange(BaseModel):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    minReps: Reps
    maxReps: Reps

    @model_validator(mode="after")
    def validate_range(self):
        if self.minReps > self.maxReps:
            raise ValueError("Minimum reps must be at most maximum reps.")
        return self


class SupplementalExercise(ExerciseSetTargets):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    exerciseId: ExerciseId
    name: Omittable[SupplementalExerciseName] = Field(default_factory=NoneType, exclude_if=is_absent)
    reps: Reps
    durationSeconds: Omittable[RoutineDurationSeconds] = Field(default_factory=NoneType, exclude_if=is_absent)
    restSeconds: Omittable[RoutineRestSeconds] = Field(default_factory=NoneType, exclude_if=is_absent)
    targetResistance: Omittable[TargetResistance] = Field(default_factory=NoneType, exclude_if=is_absent)
    progression: Omittable[SupplementalRepRange] = Field(default_factory=NoneType, exclude_if=is_absent)


class SupplementalRoutine(BaseModel):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    id: ExerciseId
    name: SupplementalRoutineName
    exercises: Annotated[list[SupplementalExercise], Field(strict=True, min_length=1, max_length=16)]

    @model_validator(mode="after")
    def validate_exercises(self):
        if len({item.exerciseId for item in self.exercises}) != len(self.exercises):
            raise ValueError("A supplemental routine must contain distinct exercises.")
        return self


class SupplementalCompletion(BaseModel):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    date: Day
    completed: SupplementalIds
    saved: Annotated[bool, Field(strict=True)]
    snapshot: WorkoutSnapshot | None

    @model_validator(mode="after")
    def validate_completed(self):
        calendar_date.fromisoformat(self.date)
        if self.completed and not self.saved:
            raise ValueError("An unsaved checklist cannot contain saved completions.")
        return self


class SupplementalWorkout(SupplementalCompletion):
    routine: SupplementalRoutine | None

    @model_validator(mode="after")
    def validate_checklist(self):
        if self.routine is None:
            if self.saved or self.snapshot is not None:
                raise ValueError("A missing checklist cannot have a saved entry or snapshot.")
        elif set(self.completed) - {item.exerciseId for item in self.routine.exercises}:
            raise ValueError("Completed exercises must belong to the checklist.")
        return self


class SupplementalWriteReceipt(SupplementalCompletion):
    snapshot: WorkoutSnapshot


class ProposedProgression(Progression):
    model_config = ConfigDict(extra="forbid")


class ProposedExercise(PlannedExercise):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    progression: Omittable[ProposedProgression] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Opt-in rep range and optional load step. Omit for manual progression.",
    )


class ProposedIntervalTiming(IntervalTiming):
    model_config = ConfigDict(extra="forbid")


class ProposedRoutine(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    id: ExerciseId
    name: Annotated[str, Field(min_length=1, max_length=80)]
    exercises: Annotated[list[ProposedExercise], Field(min_length=1, max_length=16)]
    intervals: Omittable[ProposedIntervalTiming] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Work and rest seconds for the routine. Omit to use the browser's interval timing defaults.",
    )


class RoutineDraft(BaseModel):
    draftId: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    status: Literal["pending"]
    baseRevision: PlanRevision
    reviewPath: Annotated[str, Field(pattern=r"^/#routine-drafts(?:/[0-9a-f]{32})?$")]

    @model_validator(mode="after")
    def check_review_target(self):
        if self.reviewPath not in ("/#routine-drafts", f"/#routine-drafts/{self.draftId}"):
            raise ValueError("The review link does not match the proposal.")
        return self


class WorkoutSwapDraft(BaseModel):
    id: Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{32}$")]
    status: Literal["pending", "applied", "dismissed"]
    date: Day
    slot: Weekday
    sourceExerciseId: ExerciseId
    replacementExerciseId: ExerciseId
    beforeReplacementId: Omittable[ExerciseId] = Field(default_factory=NoneType, exclude_if=is_absent)
    basePlanRevision: PlanRevision
    reviewPath: Annotated[str, Field(strict=True, pattern=r"^/#workout-swap-drafts/[0-9a-f]{32}$")]
    replayed: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def check_review_target(self):
        if self.reviewPath != f"/#workout-swap-drafts/{self.id}":
            raise ValueError("The review link does not match the proposal.")
        if not self.replayed and self.status != "pending":
            raise ValueError("A new proposal must be pending owner review.")
        return self


class WorkoutSetLocation(BaseModel):
    date: Day
    weekday: Weekday
    exerciseId: ExerciseId


class RecordedSet(WorkoutSetLocation):
    setNumber: SetNumber
    plannedSetNumber: Omittable[SetNumber] = Field(
        default_factory=NoneType, exclude_if=is_absent,
        description="Workout row for a saved planned set. Use setNumber to address the recorded set.",
    )
    resistance: Resistance
    reps: Reps | None = Field(default=None, exclude_if=is_absent)
    durationSeconds: DurationSeconds | None = Field(default=None, exclude_if=is_absent)
    distanceMeters: DistanceMeters | None = Field(default=None, exclude_if=is_absent)
    load: Load | None = Field(default=None, exclude_if=is_absent)
    unit: Unit | None = Field(default=None, exclude_if=is_absent)
    setType: RecordedSetType | None = Field(default=None, exclude_if=is_absent)
    side: Omittable[Side] = Field(default_factory=NoneType, exclude_if=is_absent)
    rpe: Rpe | None = Field(default=None, exclude_if=is_absent)
    rir: Rir | None = Field(default=None, exclude_if=is_absent)


class WorkoutSets(WorkoutSetLocation):
    snapshot: WorkoutSnapshot
    sets: Annotated[list[RecordedSet], Field(max_length=8)]


class WorkoutSetBatchReceipt(WorkoutSetLocation):
    sets: Annotated[list[RecordedSet], Field(min_length=1, max_length=8)]


class WorkoutSetRemovalReceipt(WorkoutSetLocation):
    setNumber: SetNumber
    remainingSets: Annotated[int, Field(strict=True, ge=0, le=7)]


class ExerciseHistorySession(BaseModel):
    date: Day
    weekday: Weekday
    sets: Annotated[list[RecordedSet], Field(min_length=1, max_length=8)]


class ExerciseHistory(BaseModel):
    exerciseId: ExerciseId
    through: Day
    sessions: Annotated[list[ExerciseHistorySession], Field(max_length=12)]


class WorkoutDayExercise(BaseModel):
    exerciseId: ExerciseId
    setCount: Sets


class WorkoutDay(BaseModel):
    date: Day
    revision: PlanRevision
    slots: Annotated[
        dict[Weekday, Annotated[list[WorkoutDayExercise], Field(min_length=1, max_length=16)]],
        Field(max_length=7),
    ]


class SavedWorkoutSession(BaseModel):
    date: Day
    weekday: Weekday
    kind: Literal["quick", "standard"]
    exerciseCount: Annotated[int, Field(strict=True, ge=1, le=16)]
    setCount: Annotated[int, Field(strict=True, ge=1, le=128)]


class SavedWorkoutSessions(BaseModel):
    from_date: Day = Field(alias="from")
    through: Day
    revision: PlanRevision
    sessions: Annotated[list[SavedWorkoutSession], Field(max_length=392)]


class WorkoutAdjustments(BaseModel):
    date: Day
    revision: PlanRevision
    exerciseSwaps: dict[Weekday, Annotated[dict[ExerciseId, ExerciseId], Field(max_length=16)]]


class NewSetValues(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True,
        json_schema_extra={
            "anyOf": [{"required": [name]} for name in ("reps", "durationSeconds", "distanceMeters")],
            "dependentRequired": {"rir": ["reps"], "load": ["unit"], "unit": ["load"]},
        },
    )

    resistance: Resistance
    reps: Omittable[Reps] = Field(default_factory=NoneType, exclude_if=is_absent)
    durationSeconds: Omittable[DurationSeconds] = Field(default_factory=NoneType, exclude_if=is_absent)
    distanceMeters: Omittable[DistanceMeters] = Field(default_factory=NoneType, exclude_if=is_absent)
    load: Omittable[Load] = Field(default_factory=NoneType, exclude_if=is_absent)
    unit: Omittable[Unit] = Field(default_factory=NoneType, exclude_if=is_absent)
    setType: Omittable[SetType] = Field(default_factory=NoneType, exclude_if=is_absent)
    rpe: Omittable[Rpe] = Field(default_factory=NoneType, exclude_if=is_absent)
    rir: Omittable[Rir] = Field(default_factory=NoneType, exclude_if=is_absent)


class BatchSet(NewSetValues):
    side: Omittable[Side] = Field(default_factory=NoneType, exclude_if=is_absent)


class ReplacementSet(NewSetValues):
    load: Load | None = Field(
        default_factory=NoneType, description="For a bodyweight or band set, send null with null unit to clear the load.",
    )
    unit: Unit | None = Field(default_factory=NoneType, description="Unit for load. Send both fields together.")
    side: Side | None = Field(default_factory=NoneType, description="Omit to keep the saved side label. Send null to clear it.")


class TrainingWeek(BaseModel):
    weekStart: Day
    sessions: int
    sets: int
    reps: int
    resistanceVolumeKg: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class WeeklyProgress(BaseModel):
    items: Annotated[list[TrainingWeek], Field(max_length=16)]


def require_duration_window_integer(value):
    if type(value) is not int:
        raise ValueError("Choose 4, 8, 12, or 26 weeks as a whole number.")
    return value


DurationWindow = Annotated[Literal[4, 8, 12, 26], BeforeValidator(require_duration_window_integer)]
DurationCount = Annotated[int, Field(strict=True, ge=0)]
DurationDate = Annotated[Day, AfterValidator(lambda value: calendar_date.fromisoformat(value).isoformat())]


class ActiveWorkoutContext(BaseModel):
    date: DurationDate
    slot: Weekday
    status: Literal["running", "paused"]
    elapsedSeconds: DurationCount


class ActiveWorkoutSample(BaseModel):
    serverNow: Annotated[int, Field(strict=True)]
    today: DurationDate
    active: ActiveWorkoutContext | None


WorkoutTimerId = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{32}$")]
WorkoutTimerRevision = Annotated[int, Field(strict=True, ge=1, le=9_007_199_254_740_991)]
WorkoutTimerAction = Literal["start", "pause", "resume", "finish"]


class WorkoutTimerStart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["start"]
    date: DurationDate
    slot: Weekday


class WorkoutTimerTransition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["pause", "resume", "finish"]
    id: WorkoutTimerId
    revision: WorkoutTimerRevision


WorkoutTimerChange = Annotated[WorkoutTimerStart | WorkoutTimerTransition, Field(discriminator="action")]


class WorkoutTimerState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: WorkoutTimerId
    date: DurationDate
    slot: Weekday
    revision: WorkoutTimerRevision
    status: Literal["running", "paused", "finished"]
    elapsedSeconds: DurationCount


class RunningWorkoutTimer(WorkoutTimerState):
    status: Literal["running", "paused"]


class WorkoutTimerSample(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    serverNow: DurationCount
    today: DurationDate
    active: RunningWorkoutTimer | None


class WorkoutTimerReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: WorkoutTimerAction
    serverNow: DurationCount
    timer: WorkoutTimerState


class WorkoutDurationWeek(BaseModel):
    week: DurationDate
    seconds: DurationCount | None
    sessions: DurationCount
    days: Annotated[int, Field(strict=True, ge=0, le=7)]


class WorkoutDurationComparison(WorkoutDurationWeek):
    through: DurationDate


class WorkoutDurationDay(BaseModel):
    date: DurationDate
    seconds: DurationCount
    sessions: Annotated[int, Field(strict=True, gt=0)]


class WorkoutDurationProgress(BaseModel):
    week: DurationDate
    today: DurationDate
    weeks: Annotated[list[WorkoutDurationWeek], Field(min_length=4, max_length=26)]
    comparison: WorkoutDurationComparison
    daily: Annotated[list[WorkoutDurationDay], Field(max_length=7)]


MuscleGroup = Literal[
    "abdominals", "biceps", "calves", "chest", "core", "deltoids", "forearms", "glutes", "hamstrings",
    "hip_adductors", "hip_flexors", "lats", "lower_back", "neck", "obliques", "quadriceps", "rotator_cuff",
    "serratus_anterior", "teres_major", "tibialis", "triceps", "upper_back",
]
WorkSetCount = Annotated[int, Field(strict=True, ge=0)]
MuscleTargetSetCount = Annotated[int, Field(strict=True, ge=1, le=999)]
# Validate the key structure without requiring a local copy of the IANA database on Windows.
ReportingTimezone = Annotated[str, Field(strict=True, max_length=128, pattern=r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$")]


class MuscleWorkSets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    muscle: MuscleGroup
    sets: Annotated[int, Field(strict=True, gt=0)]


class MuscleProgressWeek(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weekStart: Day
    weekEnd: Day
    totalWorkSets: WorkSetCount | None
    classifiedSets: WorkSetCount
    unclassifiedSets: WorkSetCount
    byMuscle: Annotated[list[MuscleWorkSets], Field(max_length=22)]

    @model_validator(mode="after")
    def validate_counts(self):
        muscle_ids = [entry.muscle for entry in self.byMuscle]
        if (len(muscle_ids) != len(set(muscle_ids))
                or self.classifiedSets + self.unclassifiedSets != (self.totalWorkSets or 0)
                or any(entry.sets > self.classifiedSets for entry in self.byMuscle)
                or sum(entry.sets for entry in self.byMuscle) < self.classifiedSets):
            raise ValueError("Muscle counts must be distinct and consistent with the number of classified sets.")
        return self


class MuscleProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: Day
    timezone: ReportingTimezone
    current: MuscleProgressWeek
    previous: MuscleProgressWeek
    targets: Omittable[dict[MuscleGroup, MuscleTargetSetCount]] = Field(default_factory=NoneType, exclude_if=is_absent)

    @model_validator(mode="after")
    def validate_weeks(self):
        selected = calendar_date.fromisoformat(self.date)
        start = calendar_date.fromisoformat(self.current.weekStart)
        end = calendar_date.fromisoformat(self.current.weekEnd)
        previous_start = calendar_date.fromisoformat(self.previous.weekStart)
        previous_end = calendar_date.fromisoformat(self.previous.weekEnd)
        if (start.weekday() != 0 or not start <= selected <= end or not 0 <= (end - start).days <= 6
                or (start - previous_start).days != 7 or (end - previous_end).days != 7):
            raise ValueError("Muscle progress requires two matching Monday-based reporting windows.")
        return self


PositiveCount = Annotated[int, Field(strict=True, gt=0)]
WeeklySetCount = Annotated[int, Field(strict=True, ge=1, le=392)]
ProgressOffset = Annotated[int, Field(strict=True, ge=0, le=6272)]


class IntegerProgressTotal(BaseModel):
    total: PositiveCount
    sets: WeeklySetCount


class DistanceProgressTotal(BaseModel):
    total: Annotated[float, Field(strict=True, ge=0.1, allow_inf_nan=False)]
    sets: WeeklySetCount


class ExerciseProgressWeek(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "anyOf": [{"required": [name]} for name in ("reps", "durationSeconds", "distanceMeters")],
    })

    weekStart: Day
    sets: WeeklySetCount
    reps: Omittable[IntegerProgressTotal] = Field(default_factory=NoneType, exclude_if=is_absent)
    durationSeconds: Omittable[IntegerProgressTotal] = Field(default_factory=NoneType, exclude_if=is_absent)
    distanceMeters: Omittable[DistanceProgressTotal] = Field(default_factory=NoneType, exclude_if=is_absent)

    @model_validator(mode="after")
    def validate_counts(self):
        observed = [metric for metric in (self.reps, self.durationSeconds, self.distanceMeters) if metric is not None]
        if not observed or any(metric.sets > self.sets for metric in observed):
            raise ValueError("Weekly totals require measured sets within the weekly set count.")
        return self


class ExerciseProgressGroup(BaseModel):
    model_config = ConfigDict(json_schema_extra={"dependentRequired": {"load": ["unit"], "unit": ["load"]}})

    group: Annotated[int, Field(strict=True, ge=1, le=6272)]
    resistance: Resistance
    side: HistorySide
    load: Omittable[Load] = Field(default_factory=NoneType, exclude_if=is_absent)
    unit: Omittable[Unit] = Field(default_factory=NoneType, exclude_if=is_absent)
    weeks: Annotated[list[ExerciseProgressWeek], Field(min_length=1, max_length=16)]

    @model_validator(mode="after")
    def validate_load(self):
        if (self.load is None) != (self.unit is None) or (self.resistance == "external-load" and self.load is None):
            raise ValueError("A recorded load needs both the value and the unit.")
        return self


class ExerciseProgress(BaseModel):
    exerciseId: ExerciseId
    through: Day
    revision: PlanRevision
    weekStarts: Annotated[list[Day], Field(min_length=1, max_length=16)]
    items: Annotated[list[ExerciseProgressGroup], Field(max_length=24)]
    nextOffset: ProgressOffset | None

    @model_validator(mode="after")
    def validate_weeks(self):
        through = calendar_date.fromisoformat(self.through)
        starts = [calendar_date.fromisoformat(day) for day in self.weekStarts]
        if (starts[-1].weekday() != 0 or not 0 <= (through - starts[-1]).days <= 6
                or any((later - earlier).days != 7 for earlier, later in zip(starts, starts[1:]))):
            raise ValueError("Week starts must be consecutive Mondays through the reporting week.")
        anchors = set(self.weekStarts)
        for group in self.items:
            group_starts = [week.weekStart for week in group.weeks]
            if group_starts != sorted(set(group_starts)) or not anchors.issuperset(group_starts):
                raise ValueError("Group weeks must appear in ascending order within the reporting window.")
        return self


class FoodHabits(BaseModel):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    date: Day
    proteinMeals: Omittable[MealCount] = Field(default_factory=NoneType, exclude_if=is_absent)
    produceMeals: Omittable[MealCount] = Field(default_factory=NoneType, exclude_if=is_absent)


class FoodHabitExpectations(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, json_schema_extra={"minProperties": 1})

    proteinMeals: MealCount | None = Field(default_factory=NoneType)
    produceMeals: MealCount | None = Field(default_factory=NoneType)


def measurement_tenth(value):
    return floor(value * 10 + 0.5) / 10


def require_saved_measurement(value):
    if value != measurement_tenth(value):
        raise ValueError("Use the saved measurement to the nearest tenth.")
    return value


SavedWeightKg = Annotated[WeightKg, AfterValidator(require_saved_measurement)]
SavedWaistCm = Annotated[WaistCm, AfterValidator(require_saved_measurement)]


class BodyMeasurements(BaseModel):
    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})

    date: Day
    weightKg: Omittable[SavedWeightKg] = Field(default_factory=NoneType, exclude_if=is_absent)
    waistCm: Omittable[SavedWaistCm] = Field(default_factory=NoneType, exclude_if=is_absent)


class BodyMeasurementExpectations(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, json_schema_extra={"minProperties": 1})

    weightKg: SavedWeightKg | None = Field(default_factory=NoneType)
    waistCm: SavedWaistCm | None = Field(default_factory=NoneType)


FOOD_UPDATE_ARGUMENTS = {"protein_meals", "produce_meals"}
MEASUREMENT_UPDATE_ARGUMENTS = {"weight_kg", "waist_cm"}
STRICT_TOOL_ARGUMENTS = {
    "get_exercise_details": {"exercise_id"},
    "get_exercise_variations": {"exercise_id"},
    "get_muscle_progress": {"date", "include_custom", "include_targets"},
    "get_workout_duration": {"week", "weeks"},
    "get_active_workout": set(),
    "get_workout_timer": set(),
    "change_workout_timer": {"change", "idempotency_key"},
    "get_workout_schedule": {"date", "days"},
    "get_training_week": {"date"},
    "get_food_habits": {"date"},
    "log_food_habits": {"date", "idempotency_key", "expected"} | FOOD_UPDATE_ARGUMENTS,
    "get_body_measurements": {"date"},
    "log_body_measurements": {"date", "idempotency_key", "expected"} | MEASUREMENT_UPDATE_ARGUMENTS,
    "draft_routine": {"base_revision", "routine", "idempotency_key", "schedule_date"},
    "propose_workout_swap": {
        "date", "source_exercise_id", "replacement_exercise_id", "base_plan_revision", "idempotency_key",
    },
    "remove_workout_set": {"date", "weekday", "exercise_id", "set_number", "snapshot", "idempotency_key", "include_custom"},
    "get_supplemental_workout": {"date"},
    "log_supplemental_completion": {"date", "snapshot", "completed", "idempotency_key"},
}
PARTIAL_UPDATE_ARGUMENTS = {
    "log_food_habits": FOOD_UPDATE_ARGUMENTS,
    "log_body_measurements": MEASUREMENT_UPDATE_ARGUMENTS,
}


class FitnessLogServer(MCPServer):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            if tool.name in STRICT_TOOL_ARGUMENTS:
                schema = {**tool.input_schema, "additionalProperties": False}
                if tool.name in PARTIAL_UPDATE_ARGUMENTS:
                    schema["anyOf"] = [{"required": [name]} for name in sorted(PARTIAL_UPDATE_ARGUMENTS[tool.name])]
                tool.input_schema = schema
        return tools

    async def call_tool(self, name, arguments, context=None):
        # The SDK normally drops unknown keywords and accepts JSON-encoded objects in string parameters.
        if name in STRICT_TOOL_ARGUMENTS and arguments.keys() - STRICT_TOOL_ARGUMENTS[name]:
            raise ToolError("Use only the arguments listed for this tool.")
        if name == "log_food_habits" and "expected" in arguments and not isinstance(arguments["expected"], dict):
            raise ToolError("Supply expected as an object keyed by the meal counts you are updating.")
        if name == "log_body_measurements" and "expected" in arguments and not isinstance(arguments["expected"], dict):
            raise ToolError("Supply expected as an object keyed by the measurements you are updating.")
        if name == "log_supplemental_completion" and "completed" in arguments and not isinstance(arguments["completed"], list):
            raise ToolError("Supply completed as an array of exercise IDs.")
        if name == "change_workout_timer" and "change" in arguments and not isinstance(arguments["change"], dict):
            raise ToolError("Supply change as an object with the fields for one timer action.")
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as error:
            # The SDK's argument errors can echo supplied proposal values.
            if name == "draft_routine" and isinstance(error.__cause__, ValidationError):
                raise ToolError("Check the routine proposal and set targets against the tool schema.") from None
            if name == "propose_workout_swap" and isinstance(error.__cause__, ValidationError):
                raise ToolError("Check the exercise swap proposal against the tool schema.") from None
            if name == "change_workout_timer" and isinstance(error.__cause__, ValidationError):
                raise ToolError("Check the timer action and idempotency key against the tool schema.") from None
            raise


def read_response(api, route, shape, **request):
    try:
        # Project responses through explicit field models. New private fields from the API
        # stay in Fitness Log until the adapter deliberately adds them to its contract.
        return shape.model_validate(api.request(route, **request))
    except ApiError as error:
        raise ToolError(str(error)) from None
    except ValidationError:
        raise ToolError("Fitness Log returned an unexpected response.") from None


def day_string(value):
    try:
        return calendar_date.fromisoformat(value).isoformat()
    except ValueError:
        raise ToolError("Use a valid calendar date in YYYY-MM-DD format.") from None


def validate_set_values(values, *, correction=False):
    if not values.keys() & {"reps", "durationSeconds", "distanceMeters"}:
        raise ToolError("A completed set needs reps, duration in seconds, or distance in meters.")
    if "rir" in values and "reps" not in values:
        raise ToolError("Reps in reserve requires logged reps.")
    load_fields = values.keys() & {"load", "unit"}
    load, unit = values.get("load"), values.get("unit")
    if values["resistance"] == "external-load":
        if load is None or unit is None:
            raise ToolError("An external-load set needs both a load and a unit (kg or lb).")
    elif load_fields and (load is None or unit is None):
        if correction and len(load_fields) == 2 and load is None and unit is None:
            return
        if correction:
            raise ToolError("Supply both a load and a unit, or set both to null to clear the load.")
        raise ToolError("Supply both a load and a unit (kg or lb).")


def build_server(api):
    server = FitnessLogServer(
        "Fitness Log",
        version="0.1.0",
        instructions=(
            "Use records only for the user’s request. Search exercises before logging a movement "
            "when the exact ID is uncertain. Log only facts supplied by the user. Reuse the same "
            "idempotency key and payload when checking a write after a timeout. Routine drafts "
            "await owner approval in the Fitness Log app."
        ),
        subscriptions=False,
        log_level="WARNING",
    )
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=read_only)
    def search_exercises(
        q: Annotated[str, Field(max_length=120)] = "",
        equipment: EquipmentGroup | None = None,
        difficulty: Difficulty | None = None,
        cursor: Annotated[str, Field(max_length=512)] | None = None,
        limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20,
        include_custom: Annotated[bool, Field(strict=True)] = False,
        include_details: Annotated[bool, Field(strict=True)] = False,
        available_only: Annotated[bool, Field(strict=True)] = False,
    ) -> ExercisePage[ExerciseSearchResult]:
        """Find exercises and opt into public equipment and logging details where available.

        Set available_only to use the active equipment profile (requires equipment:read).
        Custom results also require routines:read. Reuse cursors with the same filters and active gear.
        """
        page = read_response(
            api,
            Route.EXERCISES,
            ExercisePage[ExerciseSearchResult] if include_details else ExercisePage[Exercise],
            query={
                "q": q or None, "equipment": equipment, "difficulty": difficulty,
                "cursor": cursor, "limit": limit, "includeCustom": "true" if include_custom else None,
                "includeDetails": "true" if include_details else None,
                "availableOnly": "true" if available_only else None,
            },
        )
        return page if include_details else ExercisePage[ExerciseSearchResult].model_validate(page.model_dump())

    @server.tool(annotations=read_only)
    def get_exercise_details(exercise_id: ExerciseId) -> CatalogExerciseDetails:
        """Read public details, form cues with their source, and demo availability for one exact exercise ID.

        Requires catalog:read. Fitness Log returns its bundled cues and reference.
        """
        result = read_response(api, Route.EXERCISE_DETAILS, CatalogExerciseDetails, query={"exerciseId": exercise_id})
        if result.id != exercise_id:
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_exercise_variations(exercise_id: ExerciseId) -> ExerciseVariations:
        """Find curated easier, harder and alternative catalog exercises for a public exercise ID."""
        result = read_response(api, Route.EXERCISE_VARIATIONS, ExerciseVariations, query={"exerciseId": exercise_id})
        if result.exerciseId != exercise_id:
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_active_equipment() -> ActiveEquipment:
        """Read the owner's active equipment tags for planning. An empty list means no equipment is reported."""
        return read_response(api, Route.ACTIVE_EQUIPMENT, ActiveEquipment)

    @server.tool(annotations=read_only)
    def list_routines(
        offset: Annotated[int, Field(strict=True, ge=0, le=199)] = 0,
        limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20,
    ) -> Routines:
        """Read the plan revision, routines and weekday assignments.

        limit is a maximum. A large page may return fewer routines. Use nextOffset to continue.
        """
        return read_response(api, Route.ROUTINES, Routines, query={"offset": offset, "limit": limit})

    @server.tool(annotations=read_only)
    def get_planned_workout(
        date: Omittable[Day] = Field(default_factory=NoneType, description="Reporting date. Omit for today."),
    ) -> PlannedWorkout:
        """Find the base workout scheduled for a date, including future previews.

        Requires routines:read and workouts:read. Per-set targets override exercise defaults for their listed ordinals.
        Use get_workout_day for saved sets and get_workout_adjustments for dated exercise replacements.
        """
        day = day_string(date) if date is not None else None
        result = read_response(api, Route.PLANNED_WORKOUT, PlannedWorkout, query={"date": day})
        if day is not None and result.date != day:
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_workout_schedule(
        date: Omittable[Day] = Field(default_factory=NoneType, description="Inclusive reporting start date. Defaults to today."),
        days: ScheduleDays = 7,
    ) -> WorkoutSchedule:
        """Read the upcoming workout schedule for 1 to 28 reporting days. Requires routines:read and workouts:read.

        Each item gives the source, status, and routine name and ID when assigned. Future rotation
        dates are conditional until journal progress is known. Use get_planned_workout for exercise targets.
        """
        first = day_string(date) if date is not None else None
        result = read_response(api, Route.WORKOUT_SCHEDULE, WorkoutSchedule, query={"date": first, "days": days})
        if result.from_date != (first or result.today) or len(result.items) != days:
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_training_week(
        date: Omittable[Day] = Field(default_factory=NoneType, description="Any reporting date in the week. Defaults to today."),
    ) -> TrainingWeekReport:
        """See logged workout days and the current schedule for a calendar week. Requires routines:read and workouts:read.

        Weeks start Monday. Past dates show recorded workout flags only. Current and future dates also show
        their current assignment, with future rotation dates marked conditional. Private journal fields are omitted.
        """
        selected = day_string(date) if date is not None else None
        if selected is not None and selected < EARLIEST_TRAINING_DATE.isoformat():
            raise ToolError("Use a reporting date from 1901 through 9999.")
        result = read_response(api, Route.TRAINING_WEEK, TrainingWeekReport, query={"date": selected})
        day = calendar_date.fromisoformat(selected or result.today)
        if result.week != (day - timedelta(days=day.weekday())).isoformat():
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_supplemental_workout(
        date: Omittable[Day] = Field(default_factory=NoneType, description="Reporting date. Omit for today."),
    ) -> SupplementalWorkout:
        """Read one day's supplemental checklist and saved completions. Requires supplemental:read.

        A null routine means there is no checklist. A null snapshot means the date cannot be written.
        """
        day = day_string(date) if date is not None else None
        result = read_response(api, Route.SUPPLEMENTAL_WORKOUT, SupplementalWorkout, query={"date": day})
        if day is not None and result.date != day:
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def log_supplemental_completion(
        date: Day,
        snapshot: Annotated[WorkoutSnapshot, Field(description="Current write snapshot from get_supplemental_workout.")],
        completed: Annotated[SupplementalIds, Field(
            description="Complete replacement list of checked exercise IDs. An empty list clears all checks.",
        )],
        idempotency_key: UUID,
    ) -> SupplementalWriteReceipt:
        """Replace one dated supplemental checklist's completed exercises with the owner's reported choices.

        Requires supplemental:read and supplemental:write. Read the current checklist and preserve existing
        checks unless the owner asks to remove them. Reuse the same UUID, snapshot and values on retries.
        """
        day = day_string(date)
        payload = {"date": day, "snapshot": snapshot, "completed": completed}
        result = read_response(api, Route.SUPPLEMENTAL_UPDATES, SupplementalWriteReceipt,
                               payload=payload, key=idempotency_key)
        if result.date != day or set(result.completed) != set(completed):
            raise ToolError("Fitness Log returned an unexpected response. Check the checklist or retry with the same idempotency key.")
        return result

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ))
    def draft_routine(
        base_revision: PlanRevision,
        routine: ProposedRoutine,
        idempotency_key: UUID,
        schedule_date: Omittable[Day] = Field(
            default_factory=NoneType, description="Optional calendar assignment today or later. Owner review is required.",
        ),
    ) -> RoutineDraft:
        """Propose a routine and optionally assign it to one date, after owner review.

        Include every setTargets override to retain in a replacement. Missing rows and fields inherit exercise defaults.
        Requires routines:draft and routines:read. For a calendar assignment, also grant workouts:read.
        """
        payload = {"baseRevision": base_revision, "routine": routine.model_dump()}
        if schedule_date is not None:
            payload["scheduleDate"] = day_string(schedule_date)
        return read_response(api, Route.ROUTINE_DRAFTS, RoutineDraft, payload=payload, key=idempotency_key)

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ))
    def propose_workout_swap(
        date: Day,
        source_exercise_id: Annotated[ExerciseId, Field(description="Exact ID of the exercise in the base prescription.")],
        replacement_exercise_id: ExerciseId,
        base_plan_revision: Annotated[PlanRevision, Field(description="Plan revision from get_planned_workout.")],
        idempotency_key: UUID,
    ) -> WorkoutSwapDraft:
        """Propose one exercise replacement on a reporting date for the owner to review in Fitness Log.

        Requires routines:draft, routines:read, and workouts:read. Check get_planned_workout and any saved
        substitutions first. The owner applies or dismisses the proposal in the app. Reuse the same UUID
        and inputs when retrying the same proposal.
        """
        day = day_string(date)
        reporting_day = calendar_date.fromisoformat(day)
        if reporting_day < EARLIEST_TRAINING_DATE:
            raise ToolError("Use a reporting date from 1901 through 9999.")
        if source_exercise_id == replacement_exercise_id:
            raise ToolError("Choose a different replacement exercise.")
        slot = get_args(Weekday)[reporting_day.weekday()]
        payload = {
            "date": day, "sourceExerciseId": source_exercise_id, "replacementExerciseId": replacement_exercise_id,
            "basePlanRevision": base_plan_revision,
        }
        result = read_response(api, Route.WORKOUT_SWAP_DRAFTS, WorkoutSwapDraft,
                               payload=payload, key=idempotency_key)
        if (result.date, result.slot, result.sourceExerciseId, result.replacementExerciseId, result.basePlanRevision) != (
            day, slot, source_exercise_id, replacement_exercise_id, base_plan_revision,
        ):
            raise ToolError("Fitness Log returned an unexpected response. Retry with the same idempotency key.")
        return result

    @server.tool(annotations=read_only)
    def get_weekly_progress(
        from_date: Day | None = None,
        weeks: Annotated[int, Field(strict=True, ge=1, le=16)] = 4,
    ) -> WeeklyProgress:
        """Read weekly session, set, rep, and comparable external-load volume totals."""
        first_day = day_string(from_date) if from_date is not None else None
        return read_response(
            api, Route.WEEKLY_PROGRESS, WeeklyProgress, query={"from": first_day, "weeks": weeks}
        )

    @server.tool(annotations=read_only)
    def get_active_workout() -> ActiveWorkoutSample:
        """Find the workout currently running or paused. Requires workouts:read.

        Use its stored date and slot to locate the journal, including after midnight. Elapsed
        time is sampled by the server, and active is null when no timer is running or paused.
        """
        return read_response(api, Route.ACTIVE_WORKOUT, ActiveWorkoutSample)

    @server.tool(annotations=read_only)
    def get_workout_timer() -> WorkoutTimerSample:
        """Read the shared workout timer, including its ID and current revision.

        Requires workout-timer:write. The active timer can belong to an earlier reporting date.
        elapsedSeconds is sampled at serverNow. Use today's reporting date when starting a timer.
        """
        return read_response(api, Route.WORKOUT_TIMER, WorkoutTimerSample)

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def change_workout_timer(change: WorkoutTimerChange, idempotency_key: UUID) -> WorkoutTimerReceipt:
        """Start, pause, resume, or finish the shared workout timer. Requires workout-timer:write.

        Start with the reporting date and selected workout slot. Read the timer's current ID
        and revision before pausing, resuming, or finishing. Finish records elapsed workout time.
        Reuse the same UUID and action object on retries. Choose a new UUID for a new action.
        """
        result = read_response(api, Route.WORKOUT_TIMER_ACTIONS, WorkoutTimerReceipt,
                               payload=change.model_dump(), key=idempotency_key)
        expected_status = {"start": "running", "pause": "paused", "resume": "running", "finish": "finished"}
        timer = result.timer
        if isinstance(change, WorkoutTimerStart):
            matches = (timer.id, timer.revision, timer.date, timer.slot) == (
                idempotency_key.hex, 1, change.date, change.slot,
            )
        else:
            matches = timer.id == change.id and timer.revision == change.revision + 1
        if not matches or result.action != change.action or timer.status != expected_status[change.action]:
            raise ToolError("Fitness Log returned an unexpected response. Check the timer or retry with the same idempotency key.")
        return result

    @server.tool(annotations=read_only)
    def get_workout_duration(week: Day | None = None, weeks: DurationWindow = 4) -> WorkoutDurationProgress:
        """Read aggregate workout duration with workouts:read.

        Totals use the current seconds from completed stopwatches and owner-entered durations, with
        corrections and exclusions applied. A recorded zero counts. Null means no included entries.
        Only the owner can add, correct, or exclude duration entries in the Fitness Log app.

        Choose a Monday in YYYY-MM-DD or omit week for the current reporting week. Requests for a future
        week use the current week. The comparison uses matched weekdays for the current week and the
        whole previous week for a historical selection.
        """
        selected = calendar_date.fromisoformat(day_string(week)) if week is not None else None
        if selected is not None and (selected < calendar_date(1900, 12, 31) or selected.weekday() != 0):
            raise ToolError("Choose a Monday on or after 1900-12-31.")
        duration = read_response(api, Route.WORKOUT_DURATION, WorkoutDurationProgress, query={"week": week, "weeks": weeks})
        today = calendar_date.fromisoformat(duration.today)
        effective = min(selected, today) if selected is not None else today
        monday = effective - timedelta(days=effective.weekday())
        if duration.week != monday.isoformat() or len(duration.weeks) != weeks:
            raise ToolError("Fitness Log returned an unexpected response.")
        return duration

    @server.tool(annotations=read_only)
    def get_muscle_progress(
        date: Omittable[Day] = Field(default_factory=NoneType, description="A date in the reporting week. Defaults to today."),
        include_custom: Annotated[bool, Field(strict=True)] = False,
        include_targets: Annotated[bool, Field(strict=True)] = False,
    ) -> MuscleProgress:
        """Compare work sets by primary muscle for a week and matched weekdays in the previous week.

        Requires workouts:read. Warm-ups are excluded. Custom exercises additionally require routines:read.
        Request weekly goals with include_targets and targets:read. Only the current reporting week shows goals.
        """
        selected = day_string(date) if date is not None else None
        query = {"date": selected, "includeCustom": "true" if include_custom else None,
                 "includeTargets": "true" if include_targets else None}
        progress = read_response(api, Route.MUSCLE_PROGRESS, MuscleProgress, query=query)
        if (selected is not None and progress.date != selected) or (not include_targets and progress.targets is not None):
            raise ToolError("Fitness Log returned an unexpected response.")
        return progress

    @server.tool(annotations=read_only)
    def get_exercise_progress(
        exercise_id: ExerciseId,
        through: Omittable[Day] = Field(default_factory=NoneType, description="Inclusive reporting date in YYYY-MM-DD format."),
        weeks: Annotated[int, Field(strict=True, ge=1, le=16)] = 8,
        side: Omittable[HistorySide] = Field(default_factory=NoneType, description="Omit to see separate groups for all sides."),
        include_custom: Annotated[bool, Field(strict=True)] = False,
        offset: ProgressOffset = 0,
        limit: Annotated[int, Field(strict=True, ge=1, le=24)] = 12,
        revision: Omittable[PlanRevision] = Field(default_factory=NoneType, description="Use the revision from the first page."),
    ) -> ExerciseProgress:
        """Read weekly working-set totals for one exact exercise ID with workouts:read.

        Custom exercises also require routines:read. Warm-ups are excluded. Compare group numbers only
        within the same query and revision. Continue with nextOffset and the returned through and revision.
        """
        if offset and (through is None or revision is None):
            raise ToolError("A later page requires the through date and revision from the first page.")
        day = day_string(through) if through is not None else None
        query = {"exerciseId": exercise_id, "through": day, "weeks": weeks, "side": side,
                 "includeCustom": "true" if include_custom else None, "offset": offset, "limit": limit, "revision": revision}
        page = read_response(api, Route.EXERCISE_PROGRESS, ExerciseProgress, query=query)
        if (
            page.exerciseId != exercise_id
            or (day is not None and page.through != day)
            or (revision is not None and page.revision != revision)
            or len(page.weekStarts) > weeks
            or len(page.items) > limit
            or (side is not None and any(group.side != side for group in page.items))
            or any(group.group != index for index, group in enumerate(page.items, offset + 1))
            or (page.nextOffset is not None and (len(page.items) != limit or page.nextOffset != offset + limit))
        ):
            raise ToolError("Fitness Log returned an unexpected response.")
        return page

    @server.tool(annotations=read_only)
    def get_food_habits(date: Day) -> FoodHabits:
        """Read meals with protein and meals with fruit or vegetables for one date.

        Requires food:read. An omitted count is unrecorded.
        """
        day = day_string(date)
        recorded = read_response(api, Route.FOOD_HABITS, FoodHabits, query={"date": day})
        if recorded.date != day:
            raise ToolError("Fitness Log returned an unexpected response.")
        return recorded

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def log_food_habits(
        date: Day,
        idempotency_key: UUID,
        expected: Annotated[FoodHabitExpectations, Field(
            description="Current value for each updated field, keyed by proteinMeals or produceMeals. Use null for an unrecorded count.",
        )],
        protein_meals: Omittable[MealCount] = Field(default_factory=NoneType),
        produce_meals: Omittable[MealCount] = Field(default_factory=NoneType),
    ) -> FoodHabits:
        """Record one or both meal counts supplied by the user. Requires food:write.

        Use food:read as well to replace a recorded count. Reuse the UUID and the same inputs on retries.
        """
        values = {"proteinMeals": protein_meals, "produceMeals": produce_meals}
        supplied = {field: value for field, value in values.items() if value is not None}
        if not supplied:
            raise ToolError("Supply at least one meal count from 0 to 3.")
        prior = expected.model_dump(exclude_unset=True)
        if prior.keys() != supplied.keys():
            raise ToolError("Supply expected values for exactly the meal counts being updated.")
        day = day_string(date)
        payload = {"date": day, "expected": prior, **supplied}
        recorded = read_response(api, Route.FOOD_HABIT_UPDATES, FoodHabits, payload=payload, key=idempotency_key)
        if recorded.date != day or any(getattr(recorded, field) != value for field, value in supplied.items()):
            raise ToolError("Fitness Log returned an unexpected response. Check the result or retry with the same idempotency key.")
        return FoodHabits.model_validate(recorded.model_dump(include={"date", *supplied}))

    @server.tool(annotations=read_only)
    def get_body_measurements(
        date: Omittable[Day] = Field(default_factory=NoneType, description="Reporting date. Omit for today."),
    ) -> BodyMeasurements:
        """Read manually logged body weight in kg and waist circumference in cm for one date.

        Requires measurements:read. An omitted measurement is unrecorded.
        """
        day = day_string(date) if date is not None else None
        query = {"date": day} if day is not None else None
        recorded = read_response(api, Route.BODY_MEASUREMENTS, BodyMeasurements, query=query)
        if day is not None and recorded.date != day:
            raise ToolError("Fitness Log returned an unexpected response.")
        return recorded

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def log_body_measurements(
        idempotency_key: UUID,
        expected: Annotated[BodyMeasurementExpectations, Field(
            description="Saved value for each updated field, keyed by weightKg or waistCm. Use null for an unrecorded value.",
        )],
        date: Omittable[Day] = Field(default_factory=NoneType, description="Reporting date. Omit for today."),
        weight_kg: Omittable[WeightKg] = Field(default_factory=NoneType, description="Measured body weight in kg."),
        waist_cm: Omittable[WaistCm] = Field(default_factory=NoneType, description="Measured waist circumference in cm."),
    ) -> BodyMeasurements:
        """Record actual weight or waist values explicitly supplied by the user. Requires measurements:write.

        A correction needs measurements:read as well. Measurements are saved to the nearest tenth.
        Reuse the UUID and the same inputs on retries.
        """
        values = {"weightKg": weight_kg, "waistCm": waist_cm}
        supplied = {field: value for field, value in values.items() if value is not None}
        if not supplied:
            raise ToolError("Supply at least one measurement.")
        prior = expected.model_dump(exclude_unset=True)
        if prior.keys() != supplied.keys():
            raise ToolError("Supply expected values for exactly the measurements being updated.")
        day = day_string(date) if date is not None else None
        payload = {"expected": prior, **supplied}
        if day is not None:
            payload["date"] = day
        recorded = read_response(api, Route.BODY_MEASUREMENT_UPDATES, BodyMeasurements,
                                 payload=payload, key=idempotency_key)
        if (
            (day is not None and recorded.date != day)
            or any(getattr(recorded, field) != measurement_tenth(value) for field, value in supplied.items())
        ):
            raise ToolError("Fitness Log returned an unexpected response. Check the result or retry with the same idempotency key.")
        return BodyMeasurements.model_validate(recorded.model_dump(include={"date", *supplied}))

    @server.tool(annotations=read_only)
    def get_workout_day(
        date: Day, include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> WorkoutDay:
        """Find saved slots and exercise IDs for a date. Custom results also require routines:read."""
        query = {"date": day_string(date), "includeCustom": "true" if include_custom else None}
        return read_response(api, Route.WORKOUT_DAY, WorkoutDay, query=query)

    @server.tool(annotations=read_only)
    def list_workout_sessions(
        from_date: Omittable[Day] = Field(default_factory=NoneType, description="Inclusive first reporting date."),
        through: Omittable[Day] = Field(default_factory=NoneType, description="Inclusive last reporting date. Defaults to today."),
        include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> SavedWorkoutSessions:
        """Find recent saved sessions and count visible exercises and sets. Requires workouts:read.

        Defaults to 14 reporting days and accepts an inclusive range of up to 56 days. Custom
        exercise counts require routines:read as well. Call get_workout_day for exact exercise IDs.
        """
        first = day_string(from_date) if from_date is not None else None
        last = day_string(through) if through is not None else None
        result = read_response(api, Route.WORKOUT_SESSIONS, SavedWorkoutSessions, query={
            "from": first, "through": last, "includeCustom": "true" if include_custom else None,
        })
        if (
            (first is not None and result.from_date != first)
            or (last is not None and result.through != last)
            or any(not result.from_date <= item.date <= result.through for item in result.sessions)
        ):
            raise ToolError("Fitness Log returned an unexpected response.")
        return result

    @server.tool(annotations=read_only)
    def get_workout_sets(
        date: Day, weekday: Weekday, exercise_id: ExerciseId,
        include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> WorkoutSets:
        """Read numbered sets and their correction snapshot for an exact date, slot, and exercise ID.

        For a custom exercise, pass include_custom=true and use a credential with routines:read.
        """
        query = {"date": day_string(date), "weekday": weekday, "exerciseId": exercise_id,
                 "includeCustom": "true" if include_custom else None}
        return read_response(api, Route.WORKOUT_SETS_BY_EXERCISE, WorkoutSets, query=query)

    @server.tool(annotations=read_only)
    def get_exercise_history(
        exercise_id: ExerciseId,
        through: Omittable[Day] = Field(
            default_factory=NoneType, description="Inclusive reporting date in YYYY-MM-DD format.",
        ),
        limit: Annotated[int, Field(strict=True, ge=1, le=12)] = 8,
        side: Omittable[HistorySide] = Field(default_factory=NoneType, description="Omit to include all recorded sides."),
        include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> ExerciseHistory:
        """Read recent sets for one exact exercise ID. Custom history also requires routines:read.

        Set numbers remain the stored ordinals after filtering. Call get_workout_sets before correcting a set.
        """
        query = {
            "exerciseId": exercise_id, "through": day_string(through) if through is not None else None,
            "limit": limit, "side": side, "includeCustom": "true" if include_custom else None,
        }
        return read_response(api, Route.EXERCISE_HISTORY, ExerciseHistory, query=query)

    @server.tool(annotations=read_only)
    def get_workout_adjustments(
        date: Day, include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> WorkoutAdjustments:
        """Read substitutions from planned exercise IDs to replacement IDs for one reporting date.

        To include substitutions involving custom exercises, pass include_custom=true with routines:read.
        """
        query = {"date": day_string(date), "includeCustom": "true" if include_custom else None}
        return read_response(api, Route.WORKOUT_ADJUSTMENTS, WorkoutAdjustments, query=query)

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ))
    def log_workout_set(
        date: Day,
        exercise_id: ExerciseId,
        resistance: Resistance,
        idempotency_key: UUID,
        reps: Reps | None = None,
        duration_seconds: DurationSeconds | None = None,
        distance_meters: DistanceMeters | None = None,
        load: Load | None = Field(default=None, description="Measured load. Supply it with unit."),
        unit: Unit | None = Field(default=None, description="Unit for a measured load. Supply it with load."),
        set_type: SetType | None = None,
        rpe: Rpe | None = None,
        rir: Rir | None = None,
        side: Omittable[Side] = Field(default_factory=NoneType),
    ) -> RecordedSet:
        """Record a completed set with an optional side, set type, RPE or reps in reserve.

        Supply a measured load and unit together for any resistance. External-load requires both.
        For bodyweight or band work without a measured load, omit both or send both as null.
        Keep the reported resistance and reuse the UUID on retries.
        """
        values = {"resistance": resistance, "reps": reps, "durationSeconds": duration_seconds,
                  "distanceMeters": distance_meters, "load": load, "unit": unit, "setType": set_type,
                  "rpe": rpe, "rir": rir, "side": side}
        supplied = {field: value for field, value in values.items() if value is not None}
        validate_set_values(supplied)
        payload = {"date": day_string(date), "exerciseId": exercise_id, **supplied}
        return read_response(api, Route.WORKOUT_SETS, RecordedSet, payload=payload, key=idempotency_key)

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ))
    def log_workout_sets(
        date: Day,
        weekday: Weekday,
        exercise_id: ExerciseId,
        snapshot: WorkoutSnapshot,
        sets: Annotated[list[BatchSet], Field(min_length=1, max_length=8)],
        idempotency_key: UUID,
    ) -> WorkoutSetBatchReceipt:
        """Append completed sets for one exact exercise and saved workout slot as one transaction.

        Requires workouts:read and workouts:write. Get a fresh snapshot with get_workout_sets before a new
        batch, and reuse the original snapshot, key, and values on retries. Supply any measured load with its unit.
        """
        day = day_string(date)
        added = [item.model_dump(exclude_unset=True) for item in sets]
        for item in added:
            validate_set_values(item)
        payload = {"date": day, "weekday": weekday, "exerciseId": exercise_id, "snapshot": snapshot, "sets": added}
        receipt = read_response(api, Route.WORKOUT_SET_BATCHES, WorkoutSetBatchReceipt, payload=payload, key=idempotency_key)
        first = receipt.sets[0].setNumber
        if (
            (receipt.date, receipt.weekday, receipt.exerciseId) != (day, weekday, exercise_id)
            or len(receipt.sets) != len(added)
            or any((item.date, item.weekday, item.exerciseId, item.setNumber) != (day, weekday, exercise_id, number)
                   for number, item in enumerate(receipt.sets, first))
        ):
            raise ToolError("Fitness Log returned an unexpected response. Check the result or retry with the same idempotency key.")
        return receipt

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def replace_workout_set(
        date: Day,
        weekday: Weekday,
        exercise_id: ExerciseId,
        set_number: SetNumber,
        snapshot: WorkoutSnapshot,
        replacement: ReplacementSet,
        idempotency_key: UUID,
        include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> RecordedSet:
        """Correct one numbered set using a current get_workout_sets snapshot.

        Supply the complete corrected set measurements. Omit side to preserve its label, or send null to clear it.
        For bodyweight or band sets, omit load and unit to retain the saved load when resistance is unchanged.
        Supply both fields to set a load, or send both as null to clear it. External-load sets need a numeric load and unit.
        For a custom exercise, pass include_custom=true and use a credential with routines:read.
        """
        corrected = replacement.model_dump(exclude_unset=True)
        validate_set_values(corrected, correction=True)
        payload = {"date": day_string(date), "weekday": weekday, "exerciseId": exercise_id, "setNumber": set_number,
                   "snapshot": snapshot, "replacement": corrected}
        if include_custom:
            payload["includeCustom"] = True
        return read_response(api, Route.WORKOUT_SET_CORRECTIONS, RecordedSet, payload=payload, key=idempotency_key)

    @server.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    ))
    def remove_workout_set(
        date: Day,
        weekday: Weekday,
        exercise_id: ExerciseId,
        set_number: SetNumber,
        snapshot: WorkoutSnapshot,
        idempotency_key: UUID,
        include_custom: Annotated[bool, Field(strict=True)] = False,
    ) -> WorkoutSetRemovalReceipt:
        """Remove one numbered set only when the user explicitly asks to remove that exact set.

        Requires workouts:read and workouts:delete. Use the exact saved slot, exercise ID, one-based set number,
        and current snapshot from get_workout_sets. After removal, fetch a fresh snapshot because later set
        numbers shift. For a retry of the same removal, reuse the original snapshot, key, and values.
        For a custom exercise, pass include_custom=true and use a credential with routines:read.
        """
        day = day_string(date)
        payload = {"date": day, "weekday": weekday, "exerciseId": exercise_id, "setNumber": set_number,
                   "snapshot": snapshot}
        if include_custom:
            payload["includeCustom"] = True
        receipt = read_response(api, Route.WORKOUT_SET_REMOVALS, WorkoutSetRemovalReceipt,
                                payload=payload, key=idempotency_key)
        if (receipt.date, receipt.weekday, receipt.exerciseId, receipt.setNumber) != (day, weekday, exercise_id, set_number):
            raise ToolError("Fitness Log returned an unexpected response. Check the result or retry with the same idempotency key.")
        return receipt

    return server


def main():
    try:
        api = ApiClient.from_environment()
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2
    build_server(api).run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
