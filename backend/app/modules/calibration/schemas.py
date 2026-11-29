"""Strict TSS-free API contracts for zone setup and calibration."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from app.core.i18n import LocalizedText, current_language
from app.modules.calibration.domain import (
    Confidence,
    DataQuality,
    EvaluationStatus,
    GuidanceMode,
    NumericZoneVisibility,
    ProtocolReviewStatus,
    ProtocolType,
    SetupRoute,
    SteadyExecution,
    TestSchedulingMode,
    ThresholdStatus,
    ZoneStatus,
)
from app.modules.physiology.models import Discipline
from app.modules.physiology.zones import ZoneMetricKind
from app.modules.planning.schemas import WeeklyPlanProposalResponse


class CalibrationPublicModel(BaseModel):
    """Reject accidental private fields on every public contract."""

    model_config = ConfigDict(extra="forbid")


class KnownThresholdInput(CalibrationPublicModel):
    """One athlete-supplied threshold without a validation claim."""

    metric_kind: ZoneMetricKind
    value: Decimal = Field(gt=0)


class KnownBoundaryInput(CalibrationPublicModel):
    """One optional athlete-supplied canonical zone boundary."""

    zone_number: int = Field(ge=1, le=5)
    lower_value: Decimal = Field(ge=0)
    upper_value: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def validate_width(self) -> "KnownBoundaryInput":
        if self.upper_value <= self.lower_value:
            raise ValueError("upper_value must exceed lower_value")
        return self


class KnownZoneProfileInput(CalibrationPublicModel):
    """Optional complete athlete-supplied Zone 1-5 profile for one metric."""

    metric_kind: ZoneMetricKind
    boundaries: tuple[KnownBoundaryInput, ...] = Field(min_length=5, max_length=5)


class KnownValuesSetup(CalibrationPublicModel):
    """Partial known values; zone profiles are optional."""

    setup_route: Literal[SetupRoute.KNOWN_VALUES]
    guidance_mode: GuidanceMode
    source_quality: Literal["athlete_entered", "measured_lab"] = "athlete_entered"
    thresholds: tuple[KnownThresholdInput, ...] = Field(default=(), max_length=2)
    zone_profiles: tuple[KnownZoneProfileInput, ...] = Field(default=(), max_length=2)
    pool_length_meters: Literal[25, 50] | None = None

    @model_validator(mode="after")
    def require_at_least_one_value(self) -> "KnownValuesSetup":
        if not self.thresholds and not self.zone_profiles:
            raise ValueError("known_values requires a threshold or zone profile")
        return self


class FieldTestSetup(CalibrationPublicModel):
    """Selection of one reviewed field-test protocol."""

    setup_route: Literal[SetupRoute.FIELD_TEST]
    guidance_mode: GuidanceMode
    protocol_id: str = Field(min_length=1, max_length=100)
    pool_length_meters: Literal[25, 50] | None = None


class CalibrationWeekSetup(CalibrationPublicModel):
    """Conservative reviewed Week-1 route."""

    setup_route: Literal[SetupRoute.CALIBRATION_WEEK]
    guidance_mode: GuidanceMode
    pool_length_meters: Literal[25, 50] | None = None


DisciplineSetupInput = Annotated[
    KnownValuesSetup | FieldTestSetup | CalibrationWeekSetup,
    Field(discriminator="setup_route"),
]


class DisciplineSetupResponse(CalibrationPublicModel):
    """Resumable discipline setup state."""

    discipline: Discipline
    setup_route: SetupRoute
    guidance_mode: GuidanceMode
    setup_status: Literal[
        "configured",
        "test_pending",
        "calibration_pending",
    ]
    protocol_id: str | None
    pool_length_meters: Literal[25, 50] | None
    threshold_status: Literal["unknown", "user_provided"]
    zone_status: Literal[
        "unknown",
        "user_provided",
        "pending_protocol",
        "pending_athlete_confirmation",
    ]
    source: Literal["user_provided", "field_test", "week1_calibration", "none"]
    validation_status: Literal["self_reported", "not_assessed"]
    confidence: Confidence
    known_thresholds: tuple[KnownThresholdInput, ...]
    known_zone_profiles: tuple[KnownZoneProfileInput, ...]
    revision: int
    created_at: datetime
    updated_at: datetime


SETUP_ROUTE_LABELS: dict[SetupRoute, LocalizedText] = {
    SetupRoute.KNOWN_VALUES: {"nl": "Ik ken mijn waarden", "en": "I know my values"},
    SetupRoute.FIELD_TEST: {
        "nl": "Ik wil mijn waarden testen",
        "en": "I want to test my values",
    },
    SetupRoute.CALIBRATION_WEEK: {
        "nl": "Ik wil rustig beginnen en laten kalibreren",
        "en": "I want to start easy and let my values calibrate",
    },
}


class ZoneOptionResponse(CalibrationPublicModel):
    """One user-facing setup route."""

    setup_route: Literal[
        SetupRoute.KNOWN_VALUES,
        SetupRoute.FIELD_TEST,
        SetupRoute.CALIBRATION_WEEK,
    ]
    label: str
    creates_threshold: bool
    creates_zones: bool
    requires_athlete_confirmation: bool
    activation_behavior: Literal["calculated_result_stays_pending"]

    @field_serializer("label")
    def word_label(self, label: str) -> str:
        return SETUP_ROUTE_LABELS[self.setup_route][current_language()]


class ProtocolSegmentResponse(CalibrationPublicModel):
    """Reviewed execution segment metadata."""

    order: int
    segment_id: str
    purpose: str
    duration_seconds: int | None
    distance_meters: int | None
    target_rpe_min: int
    target_rpe_max: int
    rpe_zone_number: int = Field(ge=1, le=5)
    rpe_display_label: str
    rpe_training_type: str
    rpe_description: str
    optional: bool


class CalibrationProtocolResponse(CalibrationPublicModel):
    """TSS-free protocol projection."""

    protocol_id: str
    discipline: Discipline
    protocol_type: ProtocolType
    version: int
    review_status: ProtocolReviewStatus
    result_status_on_success: EvaluationStatus
    guidance_modes: tuple[str, ...]
    required_observation_type: Literal[
        "average_heart_rate_and_rpe",
        "elapsed_time_distance_and_rpe",
    ]
    calculated_result: Literal["threshold_and_zone_profiles",]
    pending_zone_lifecycle: Literal["confirmation_creates_pending_proposal",]
    segments: tuple[ProtocolSegmentResponse, ...]


class SwimRepetitionInput(CalibrationPublicModel):
    """One completed or attempted swim repetition."""

    distance_meters: int = Field(gt=0)
    elapsed_time_seconds: Decimal = Field(gt=0)
    rest_time_seconds: int = Field(ge=0)
    completed: bool


class CalibrationObservationCreate(CalibrationPublicModel):
    """Canonical metrics for one protocol segment; athlete identity is omitted."""

    activity_id: UUID
    planned_workout_id: UUID | None = None
    protocol_id: str = Field(min_length=1, max_length=100)
    discipline: Discipline
    segment_id: str = Field(min_length=1, max_length=100)
    performed_at: datetime
    completed: bool
    interrupted: bool = False
    quality_status: DataQuality = DataQuality.MISSING
    target_rpe: int = Field(ge=1, le=10)
    reported_block_rpe: int | None = Field(default=None, ge=1, le=10)
    reported_session_rpe: int | None = Field(default=None, ge=1, le=10)
    steady_execution: SteadyExecution | None = None
    duration_seconds: int | None = Field(default=None, gt=0)
    distance_meters: int | None = Field(default=None, gt=0)
    average_heart_rate_bpm: Decimal | None = Field(default=None, gt=0)
    ending_heart_rate_bpm: Decimal | None = Field(default=None, gt=0)
    average_heart_rate_last_20min_bpm: Decimal | None = Field(default=None, gt=0)
    average_power_watts: Decimal | None = Field(default=None, gt=0)
    average_power_last_20min_watts: Decimal | None = Field(default=None, gt=0)
    average_pace_seconds_per_km: Decimal | None = Field(default=None, gt=0)
    elapsed_time_seconds: Decimal | None = Field(default=None, gt=0)
    pool_length_meters: Literal[25, 50] | None = None
    stroke: Literal["freestyle"] | None = None
    equipment: Literal["none"] | None = None
    rest_time_seconds: int | None = Field(default=None, ge=0)
    data_completeness: Decimal | None = Field(default=None, ge=0, le=1)
    stable_segment: bool | None = None
    power_source_calibrated: bool | None = None
    repetitions: tuple[SwimRepetitionInput, ...] = Field(default=(), max_length=20)

    @field_validator("performed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("performed_at must include a timezone offset")
        return value


class CalibrationObservationResponse(CalibrationObservationCreate):
    """Persisted immutable observation."""

    id: UUID
    fingerprint: str
    created_at: datetime


class CalibrationEvaluationRequest(CalibrationPublicModel):
    """Evaluate observations for one activity and reviewed protocol."""

    activity_id: UUID
    protocol_id: str = Field(min_length=1, max_length=100)


class ThresholdEstimateResponse(CalibrationPublicModel):
    """One pending field-test estimate."""

    metric_kind: ZoneMetricKind
    value: Decimal


class CalculatedZoneBoundaryResponse(CalibrationPublicModel):
    """One generated range; a null outer value means the range is open."""

    zone_number: int = Field(ge=1, le=5)
    lower_value: Decimal | None
    upper_value: Decimal | None


class CalculatedZoneMetricProfileResponse(CalibrationPublicModel):
    """One metric representation inside a calculated discipline profile."""

    metric_kind: ZoneMetricKind
    source_value: Decimal = Field(gt=0)
    is_primary: bool
    boundary_source: Literal["model_derived", "athlete_entered"]
    zone_model_version: Literal[
        "start23-zone-model-1.0",
        "phase-13-joren-ruleset-1",
        "start23-two-anchor-hr-zones-1",
    ]
    boundaries: tuple[CalculatedZoneBoundaryResponse, ...] = Field(
        min_length=5,
        max_length=5,
    )


class CalibrationEvaluationResponse(CalibrationPublicModel):
    """Persisted fail-closed protocol outcome."""

    id: UUID
    activity_id: UUID
    protocol_id: str
    discipline: Discipline
    ruleset_version: str
    status: EvaluationStatus
    threshold_status: ThresholdStatus
    zone_status: ZoneStatus
    confidence: Confidence
    reason_codes: tuple[str, ...]
    thresholds: tuple[ThresholdEstimateResponse, ...]
    zone_model_version: (
        Literal[
            "start23-zone-model-1.0",
            "phase-13-joren-ruleset-1",
            "start23-two-anchor-hr-zones-1",
        ]
        | None
    )
    zone_profiles: tuple[CalculatedZoneMetricProfileResponse, ...]
    requires_athlete_confirmation: bool
    review_status: Literal["pending_athlete_confirmation", "not_applicable"]
    fingerprint: str
    created_at: datetime


class ThresholdConfirmationRequest(CalibrationPublicModel):
    """Explicit athlete confirmation before a zone proposal is created."""

    confirmed: Literal[True]


class ThresholdDecisionResponse(CalibrationPublicModel):
    """Immutable threshold decision and optional pending zone proposal."""

    evaluation_id: UUID
    state: Literal["accepted", "rejected"]
    zone_profile_id: UUID | None
    zone_proposal_id: UUID | None
    base_zone_profile_id: UUID | None
    decided_at: datetime
    zone_proposal_state: (
        Literal["pending", "approved", "rejected", "expired", "applied"] | None
    ) = None


class CalibrationStatusResponse(CalibrationPublicModel):
    """Owner-scoped setup and evaluation history."""

    setups: tuple[DisciplineSetupResponse, ...]
    evaluations: tuple[CalibrationEvaluationResponse, ...]
    threshold_decisions: tuple[ThresholdDecisionResponse, ...] = ()


class FieldTestSchedulingRequest(CalibrationPublicModel):
    """Date-only choice for a reviewed standalone or integrated field test."""

    discipline: Discipline
    protocol_id: str = Field(min_length=1, max_length=100)
    scheduling_mode: TestSchedulingMode
    scheduled_date: date
    plan_id: UUID | None = None
    expected_plan_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def require_exact_plan_reference(self) -> "FieldTestSchedulingRequest":
        integrated = self.scheduling_mode is TestSchedulingMode.WEEKLY_PLAN
        if integrated != (self.plan_id is not None):
            raise ValueError("Only an integrated test references a weekly plan.")
        if integrated != (self.expected_plan_revision is not None):
            raise ValueError(
                "An integrated test requires the expected active plan revision."
            )
        return self


class TestAssignmentResponse(CalibrationPublicModel):
    """Owner-visible state for one explicitly scheduled validation test."""

    id: UUID
    discipline: Discipline
    protocol_id: str
    scheduling_mode: TestSchedulingMode
    scheduled_date: date
    state: Literal[
        "pending_approval",
        "scheduled",
        "completed",
        "rejected",
        "cancelled",
    ]
    plan_id: UUID | None = None
    target_plan_revision_id: UUID | None = None
    plan_proposal_id: UUID | None = None
    revision: int = Field(ge=1)
    proposal_id: UUID
    proposal_state: Literal["pending", "approved", "applied", "rejected", "expired"]
    created_at: datetime
    updated_at: datetime
    decided_at: datetime | None = None


class FieldTestSchedulingResponse(CalibrationPublicModel):
    """Pending test assignment and, for integration, its pending plan revision."""

    assignment: TestAssignmentResponse
    plan_proposal: WeeklyPlanProposalResponse | None = None


class TestAssignmentDecisionRequest(CalibrationPublicModel):
    """Stale-safe precondition for a standalone test decision."""

    expected_revision: int = Field(ge=1)


class TestAssignmentDecisionResponse(CalibrationPublicModel):
    """Atomic standalone test proposal result."""

    proposal_id: UUID
    state: Literal["applied", "rejected"]
    test_assignment_id: UUID
    test_assignment_state: Literal["scheduled", "rejected"]


class ZoneProfileSnapshotResponse(CalibrationPublicModel):
    """Immutable profile provenance with values hidden when policy requires it."""

    id: UUID
    discipline: Discipline
    version: int = Field(ge=1)
    setup_method: Literal["manual", "fallback", "calculated"]
    status: Literal["pending", "active", "superseded", "rejected", "expired"]
    source_method: str
    source_quality: str
    review_status: str
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None
    effective_from: datetime | None = None
    zone_model_version: str | None = None
    evidence_version: str | None = None
    created_at: datetime
    values_hidden: bool
    metric_profiles: tuple[CalculatedZoneMetricProfileResponse, ...] = ()
    metric: ThresholdEstimateResponse | None = None
    boundaries: tuple[CalculatedZoneBoundaryResponse, ...] = ()
    proposal_id: UUID | None = None
    base_zone_profile_id: UUID | None = None


class DisciplineZoneProfileResponse(CalibrationPublicModel):
    """Current and prior state for one discipline on the profile page."""

    discipline: Discipline
    setup: DisciplineSetupResponse | None
    numeric_zone_visibility: NumericZoneVisibility
    active_profile: ZoneProfileSnapshotResponse | None
    pending_profile: ZoneProfileSnapshotResponse | None
    prior_profiles: tuple[ZoneProfileSnapshotResponse, ...]
    test_assignments: tuple[TestAssignmentResponse, ...]
    available_test_scheduling_modes: tuple[TestSchedulingMode, ...] = ()


class ZoneProfileStateResponse(CalibrationPublicModel):
    """Complete three-discipline profile projection without private load."""

    disciplines: tuple[DisciplineZoneProfileResponse, ...] = Field(
        min_length=3,
        max_length=3,
    )
