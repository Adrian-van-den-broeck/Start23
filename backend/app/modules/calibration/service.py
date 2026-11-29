"""Application service for owner-scoped zone setup and calibration."""

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.calibration.domain import (
    PROTOCOLS,
    CalibrationObservation,
    DataQuality,
    GuidanceMode,
    NumericZoneVisibility,
    ProtocolType,
    SetupRoute,
    SteadyExecution,
    SwimRepetition,
    TestSchedulingMode,
    evaluate_protocol,
    is_current_protocol,
    numeric_zone_visibility,
    protocols_for_discipline,
    validate_test_schedule,
)
from app.modules.calibration.repository import CalibrationRepository, JsonObject
from app.modules.calibration.schemas import (
    SETUP_ROUTE_LABELS,
    CalibrationEvaluationRequest,
    CalibrationEvaluationResponse,
    CalibrationObservationCreate,
    CalibrationObservationResponse,
    CalibrationProtocolResponse,
    CalibrationStatusResponse,
    DisciplineSetupInput,
    DisciplineSetupResponse,
    DisciplineZoneProfileResponse,
    FieldTestSchedulingRequest,
    FieldTestSetup,
    KnownValuesSetup,
    ProtocolSegmentResponse,
    TestAssignmentDecisionResponse,
    TestAssignmentResponse,
    ThresholdDecisionResponse,
    ZoneOptionResponse,
    ZoneProfileSnapshotResponse,
    ZoneProfileStateResponse,
)
from app.modules.physiology.models import Discipline, RulesetVersion, TrainingZone
from app.modules.physiology.rpe_zones import rpe_zone, zone_for_rpe_range
from app.modules.physiology.two_anchor import VERSION as TWO_ANCHOR_VERSION
from app.modules.physiology.zones import (
    ZONE_MODEL_VERSION,
    CalculatedZoneMetricProfile,
    ZoneBoundary,
    ZoneMetric,
    ZoneSourceQuality,
    calculate_two_anchor_zone_profile,
    calculate_zone_profiles,
    validate_zone_profile,
)


class CalibrationDomainError(Exception):
    """Submitted setup or observation violates a deterministic contract."""


_GUIDANCE_BY_DISCIPLINE = {
    Discipline.SWIM: {GuidanceMode.PACE},
    Discipline.BIKE: {
        GuidanceMode.POWER,
        GuidanceMode.HEART_RATE,
        GuidanceMode.COMBINED,
    },
    Discipline.RUN: {
        GuidanceMode.HEART_RATE,
        GuidanceMode.PACE,
        GuidanceMode.COMBINED,
    },
}
_CALIBRATION_PROTOCOL_BY_DISCIPLINE = {
    Discipline.SWIM: "start23_week1_swim_calibration_v1",
    Discipline.BIKE: "start23_week1_bike_calibration_v2",
    Discipline.RUN: "start23_week1_run_calibration_v2",
}


def _current_mvp_guidance_modes(
    discipline: Discipline,
    protocol_type: ProtocolType,
    guidance_modes: tuple[str, ...],
) -> tuple[str, ...]:
    """Filter current choices while leaving immutable protocol definitions intact."""
    if protocol_type is not ProtocolType.SUBMAXIMAL_CALIBRATION:
        return tuple(
            mode for mode in guidance_modes if mode != GuidanceMode.RPE_ONLY.value
        )
    if discipline is Discipline.RUN:
        return (GuidanceMode.HEART_RATE.value,)
    if discipline is Discipline.BIKE:
        return tuple(
            mode
            for mode in guidance_modes
            if mode in {GuidanceMode.HEART_RATE.value, GuidanceMode.COMBINED.value}
        )
    return (GuidanceMode.PACE.value,)


def is_current_mvp_setup_values(
    *,
    discipline: Discipline | str,
    setup_route: SetupRoute | str,
    guidance_mode: GuidanceMode | str,
    protocol_id: str | None,
) -> bool:
    """Authoritative current setup matrix shared with onboarding and planning."""
    try:
        parsed_discipline = Discipline(discipline)
        parsed_route = SetupRoute(setup_route)
        parsed_mode = GuidanceMode(guidance_mode)
    except ValueError:
        return False
    if parsed_route is SetupRoute.RPE_ONLY:
        return False
    if parsed_route is SetupRoute.KNOWN_VALUES:
        return True
    if protocol_id is None:
        return False
    protocol = PROTOCOLS.get(protocol_id)
    if protocol is None or protocol.discipline is not parsed_discipline:
        return False
    return any(
        candidate.protocol_id == protocol_id
        and parsed_mode.value
        in _current_mvp_guidance_modes(
            candidate.discipline,
            candidate.protocol_type,
            candidate.guidance_modes,
        )
        for candidate in protocols_for_discipline(parsed_discipline)
    )


def is_current_mvp_setup(setup: DisciplineSetupResponse) -> bool:
    """Return whether persisted guidance can satisfy a current selectable route."""
    return is_current_mvp_setup_values(
        discipline=setup.discipline,
        setup_route=setup.setup_route,
        guidance_mode=setup.guidance_mode,
        protocol_id=setup.protocol_id,
    )


def _require_current_mvp_field_test(
    *,
    discipline: Discipline,
    protocol_id: str,
) -> None:
    if not is_current_protocol(
        protocol_id,
        discipline=discipline,
        protocol_type=ProtocolType.FIELD_TEST,
    ):
        raise CalibrationDomainError(
            "Selected field-test protocol is historical and not selectable for "
            "the current MVP."
        )


def _fingerprint(value: Any) -> str:
    canonical = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CalibrationService:
    """Coordinate strict API models, pure evaluation, and persistence."""

    def __init__(self, repository: CalibrationRepository) -> None:
        self._repository = repository

    @staticmethod
    def validate_test_scheduling_request(
        request: FieldTestSchedulingRequest,
    ) -> None:
        """Reject historical or unsupported modes before any plan mutation."""
        _require_current_mvp_field_test(
            discipline=request.discipline,
            protocol_id=request.protocol_id,
        )
        if (
            request.scheduling_mode is TestSchedulingMode.WEEKLY_PLAN
            and request.discipline is Discipline.SWIM
        ):
            raise CalibrationDomainError(
                "The swim test has no approved planned-duration/load treatment."
            )

    @staticmethod
    def zone_options(
        discipline: Discipline,
    ) -> tuple[ZoneOptionResponse, ...]:
        options = [
            ZoneOptionResponse(
                setup_route=SetupRoute.KNOWN_VALUES,
                label=SETUP_ROUTE_LABELS[SetupRoute.KNOWN_VALUES]["nl"],
                creates_threshold=False,
                creates_zones=True,
                requires_athlete_confirmation=True,
                activation_behavior="calculated_result_stays_pending",
            ),
            ZoneOptionResponse(
                setup_route=SetupRoute.CALIBRATION_WEEK,
                label=SETUP_ROUTE_LABELS[SetupRoute.CALIBRATION_WEEK]["nl"],
                creates_threshold=True,
                creates_zones=True,
                requires_athlete_confirmation=True,
                activation_behavior="calculated_result_stays_pending",
            ),
        ]
        if any(
            protocol.protocol_type is ProtocolType.FIELD_TEST
            for protocol in protocols_for_discipline(discipline)
        ):
            options.insert(
                1,
                ZoneOptionResponse(
                    setup_route=SetupRoute.FIELD_TEST,
                    label=SETUP_ROUTE_LABELS[SetupRoute.FIELD_TEST]["nl"],
                    creates_threshold=True,
                    creates_zones=True,
                    requires_athlete_confirmation=True,
                    activation_behavior="calculated_result_stays_pending",
                ),
            )
        return tuple(options)

    @staticmethod
    def protocols(discipline: Discipline) -> tuple[CalibrationProtocolResponse, ...]:
        return tuple(
            CalibrationProtocolResponse(
                protocol_id=protocol.protocol_id,
                discipline=protocol.discipline,
                protocol_type=protocol.protocol_type,
                version=protocol.version,
                review_status=protocol.review_status,
                result_status_on_success=protocol.result_status_on_success,
                guidance_modes=_current_mvp_guidance_modes(
                    protocol.discipline,
                    protocol.protocol_type,
                    protocol.guidance_modes,
                ),
                required_observation_type=(
                    "elapsed_time_distance_and_rpe"
                    if protocol.discipline is Discipline.SWIM
                    else "average_heart_rate_and_rpe"
                ),
                calculated_result="threshold_and_zone_profiles",
                pending_zone_lifecycle="confirmation_creates_pending_proposal",
                segments=tuple(
                    ProtocolSegmentResponse(
                        order=segment.order,
                        segment_id=segment.segment_id,
                        purpose=segment.purpose,
                        duration_seconds=segment.duration_seconds,
                        distance_meters=segment.distance_meters,
                        target_rpe_min=segment.target_rpe_min,
                        target_rpe_max=segment.target_rpe_max,
                        rpe_zone_number=(
                            guidance := rpe_zone(
                                protocol.discipline,
                                zone_for_rpe_range(
                                    segment.target_rpe_min,
                                    segment.target_rpe_max,
                                ),
                            )
                        ).zone.value,
                        rpe_display_label=guidance.display_label,
                        rpe_training_type=guidance.training_type,
                        rpe_description=guidance.description,
                        optional=segment.optional,
                    )
                    for segment in protocol.segments
                ),
            )
            for protocol in protocols_for_discipline(discipline)
        )

    @staticmethod
    def _validate_known_values(
        discipline: Discipline,
        setup: KnownValuesSetup,
    ) -> None:
        threshold_kinds = [threshold.metric_kind for threshold in setup.thresholds]
        profile_kinds = [profile.metric_kind for profile in setup.zone_profiles]
        if len(set(threshold_kinds)) != len(threshold_kinds):
            raise CalibrationDomainError("Known threshold metrics must be unique.")
        if len(set(profile_kinds)) != len(profile_kinds):
            raise CalibrationDomainError("Known zone profile metrics must be unique.")
        for threshold in setup.thresholds:
            try:
                ZoneMetric(
                    discipline=discipline,
                    kind=threshold.metric_kind,
                    value=threshold.value,
                )
            except ValueError as error:
                raise CalibrationDomainError(str(error)) from error
        for profile in setup.zone_profiles:
            try:
                metric = ZoneMetric(
                    discipline=discipline,
                    kind=profile.metric_kind,
                    value=next(
                        (
                            threshold.value
                            for threshold in setup.thresholds
                            if threshold.metric_kind is profile.metric_kind
                        ),
                        Decimal(1),
                    ),
                )
                boundaries = tuple(
                    ZoneBoundary(
                        zone=TrainingZone(boundary.zone_number),
                        lower=boundary.lower_value,
                        upper=boundary.upper_value,
                    )
                    for boundary in profile.boundaries
                )
                validate_zone_profile(
                    metric_kind=metric.kind,
                    boundaries=boundaries,
                )
            except ValueError as error:
                raise CalibrationDomainError(str(error)) from error

    @staticmethod
    def _setup_values(
        discipline: Discipline,
        setup: DisciplineSetupInput,
    ) -> JsonObject:
        if setup.guidance_mode not in _GUIDANCE_BY_DISCIPLINE[discipline]:
            raise CalibrationDomainError(
                "Guidance mode is not supported for this discipline."
            )
        protocol_id: str | None = None
        setup_status = "configured"
        threshold_status = "unknown"
        zone_status = "unknown"
        source = "none"
        validation_status = "not_assessed"
        confidence = "not_assessed"
        known_thresholds: list[JsonObject] = []
        known_zone_profiles: list[JsonObject] = []
        pool_length = getattr(setup, "pool_length_meters", None)

        if isinstance(setup, KnownValuesSetup):
            CalibrationService._validate_known_values(discipline, setup)
            threshold_status = "user_provided" if setup.thresholds else "unknown"
            zone_status = (
                "pending_athlete_confirmation" if setup.thresholds else "user_provided"
            )
            source = "user_provided"
            validation_status = "self_reported"
            known_thresholds = [
                threshold.model_dump(mode="json") for threshold in setup.thresholds
            ]
            known_zone_profiles = [
                profile.model_dump(mode="json") for profile in setup.zone_profiles
            ]
        elif isinstance(setup, FieldTestSetup):
            protocol = PROTOCOLS.get(setup.protocol_id)
            if (
                protocol is None
                or protocol.discipline is not discipline
                or protocol.protocol_type is not ProtocolType.FIELD_TEST
            ):
                raise CalibrationDomainError(
                    "Selected field-test protocol is not active for this discipline."
                )
            if not any(
                candidate.protocol_id == protocol.protocol_id
                for candidate in protocols_for_discipline(discipline)
            ):
                raise CalibrationDomainError(
                    "Selected field-test protocol is historical and not selectable "
                    "for the current MVP."
                )
            if setup.guidance_mode.value not in protocol.guidance_modes:
                raise CalibrationDomainError(
                    "Guidance mode is not supported by the selected protocol."
                )
            protocol_id = protocol.protocol_id
            setup_status = "test_pending"
            source = "field_test"
        elif setup.setup_route is SetupRoute.CALIBRATION_WEEK:
            protocol_id = _CALIBRATION_PROTOCOL_BY_DISCIPLINE[discipline]
            protocol = PROTOCOLS[protocol_id]
            if setup.guidance_mode.value not in _current_mvp_guidance_modes(
                protocol.discipline,
                protocol.protocol_type,
                protocol.guidance_modes,
            ):
                raise CalibrationDomainError(
                    "Guidance mode cannot provide the measurement required by "
                    "the current calibration ruleset."
                )
            setup_status = "calibration_pending"
            source = "week1_calibration"
        if (
            discipline is Discipline.SWIM
            and setup.setup_route
            in {SetupRoute.FIELD_TEST, SetupRoute.CALIBRATION_WEEK}
            and pool_length not in {25, 50}
        ):
            raise CalibrationDomainError(
                "Swim field tests and calibration require a 25 m or 50 m pool."
            )
        return {
            "discipline": discipline.value,
            "setup_route": setup.setup_route.value,
            "guidance_mode": setup.guidance_mode.value,
            "setup_status": setup_status,
            "protocol_id": protocol_id,
            "pool_length_meters": pool_length,
            "threshold_status": threshold_status,
            "zone_status": zone_status,
            "source": source,
            "validation_status": validation_status,
            "confidence": confidence,
            "known_thresholds": known_thresholds,
            "known_zone_profiles": known_zone_profiles,
        }

    async def save_setup(
        self,
        access_token: str,
        discipline: Discipline,
        setup: DisciplineSetupInput,
    ) -> DisciplineSetupResponse:
        values = self._setup_values(discipline, setup)
        row = await self._repository.save_setup(access_token, values)
        return self._discipline_setup_response(row)

    @staticmethod
    def _discipline_setup_response(row: JsonObject) -> DisciplineSetupResponse:
        return DisciplineSetupResponse.model_validate(
            {key: row[key] for key in DisciplineSetupResponse.model_fields}
        )

    @staticmethod
    def _evaluation_response(row: JsonObject) -> CalibrationEvaluationResponse:
        values = {
            key: row[key]
            for key in CalibrationEvaluationResponse.model_fields
            if key in row
        }
        values.setdefault("zone_model_version", None)
        values.setdefault("zone_profiles", [])
        return CalibrationEvaluationResponse.model_validate(values)

    @staticmethod
    def _threshold_decision_response(row: JsonObject) -> ThresholdDecisionResponse:
        return ThresholdDecisionResponse.model_validate(
            {
                key: row[key]
                for key in ThresholdDecisionResponse.model_fields
                if key in row
            }
        )

    @staticmethod
    def _zone_profile_values(
        profiles: tuple[CalculatedZoneMetricProfile, ...],
    ) -> list[JsonObject]:
        return [
            {
                "metric_kind": profile.metric.kind.value,
                "source_value": str(profile.metric.value),
                "is_primary": profile.is_primary,
                "boundary_source": "model_derived",
                "zone_model_version": profile.zone_model_version.value,
                "boundaries": [
                    {
                        "zone_number": boundary.zone.value,
                        "lower_value": (
                            str(boundary.lower) if boundary.lower is not None else None
                        ),
                        "upper_value": (
                            str(boundary.upper) if boundary.upper is not None else None
                        ),
                    }
                    for boundary in profile.boundaries
                ],
            }
            for profile in profiles
        ]

    @staticmethod
    def _observation_response(row: JsonObject) -> CalibrationObservationResponse:
        return CalibrationObservationResponse.model_validate(
            {key: row[key] for key in CalibrationObservationResponse.model_fields}
        )

    @staticmethod
    def _domain_observation(values: JsonObject) -> CalibrationObservation:
        return CalibrationObservation(
            protocol_id=str(values["protocol_id"]),
            discipline=Discipline(str(values["discipline"])),
            segment_id=str(values["segment_id"]),
            completed=bool(values["completed"]),
            interrupted=bool(values["interrupted"]),
            quality_status=DataQuality(str(values["quality_status"])),
            target_rpe=values.get("target_rpe"),
            reported_block_rpe=values.get("reported_block_rpe"),
            reported_session_rpe=values.get("reported_session_rpe"),
            steady_execution=(
                SteadyExecution(str(values["steady_execution"]))
                if values.get("steady_execution") is not None
                else None
            ),
            duration_seconds=values.get("duration_seconds"),
            distance_meters=values.get("distance_meters"),
            average_heart_rate_bpm=_decimal(values.get("average_heart_rate_bpm")),
            ending_heart_rate_bpm=_decimal(values.get("ending_heart_rate_bpm")),
            average_heart_rate_last_20min_bpm=_decimal(
                values.get("average_heart_rate_last_20min_bpm")
            ),
            average_power_watts=_decimal(values.get("average_power_watts")),
            average_power_last_20min_watts=_decimal(
                values.get("average_power_last_20min_watts")
            ),
            average_pace_seconds_per_km=_decimal(
                values.get("average_pace_seconds_per_km")
            ),
            elapsed_time_seconds=_decimal(values.get("elapsed_time_seconds")),
            pool_length_meters=values.get("pool_length_meters"),
            stroke=values.get("stroke"),
            equipment=values.get("equipment"),
            rest_time_seconds=values.get("rest_time_seconds"),
            data_completeness=_decimal(values.get("data_completeness")),
            stable_segment=values.get("stable_segment"),
            power_source_calibrated=values.get("power_source_calibrated"),
            repetitions=tuple(
                SwimRepetition(
                    distance_meters=int(repetition["distance_meters"]),
                    elapsed_time_seconds=Decimal(
                        str(repetition["elapsed_time_seconds"])
                    ),
                    rest_time_seconds=int(repetition["rest_time_seconds"]),
                    completed=bool(repetition["completed"]),
                )
                for repetition in values.get("repetitions", [])
            ),
        )

    @staticmethod
    def _validate_observation_protocol(
        observation: CalibrationObservationCreate,
    ) -> None:
        protocol = PROTOCOLS.get(observation.protocol_id)
        if protocol is None or protocol.discipline is not observation.discipline:
            raise CalibrationDomainError(
                "Observation protocol does not match the discipline."
            )
        if not is_current_protocol(
            observation.protocol_id,
            discipline=observation.discipline,
        ):
            raise CalibrationDomainError(
                "Historical calibration protocols are read-only and cannot accept "
                "new observations."
            )
        definition = next(
            (
                segment
                for segment in protocol.segments
                if segment.segment_id == observation.segment_id
            ),
            None,
        )
        if definition is None:
            raise CalibrationDomainError(
                "Observation segment is not part of the selected protocol."
            )
        if not (
            definition.target_rpe_min
            <= observation.target_rpe
            <= definition.target_rpe_max
        ):
            raise CalibrationDomainError(
                "target_rpe does not match the reviewed protocol segment."
            )
        is_result_segment = definition.purpose in {
            "valid_test_segment",
            "calibration_observation",
        }
        if (
            is_result_segment
            and observation.completed
            and observation.quality_status is DataQuality.SUFFICIENT
        ):
            if observation.reported_block_rpe is None:
                raise CalibrationDomainError(
                    "A completed result segment requires reported block RPE."
                )
            if (
                observation.discipline in {Discipline.RUN, Discipline.BIKE}
                and observation.average_heart_rate_bpm is None
            ):
                raise CalibrationDomainError(
                    "Current run/bike calibration requires measured average HR."
                )
            if observation.discipline is Discipline.SWIM and (
                observation.elapsed_time_seconds is None
                or observation.distance_meters is None
            ):
                raise CalibrationDomainError(
                    "Current swim calibration requires measured elapsed time "
                    "and distance."
                )

    async def save_observation(
        self,
        access_token: str,
        observation: CalibrationObservationCreate,
    ) -> CalibrationObservationResponse:
        self._validate_observation_protocol(observation)
        values = observation.model_dump(mode="json")
        fingerprint = _fingerprint(values)
        row = await self._repository.save_observation(
            access_token,
            values,
            fingerprint,
        )
        return self._observation_response(row)

    async def evaluate(
        self,
        access_token: str,
        athlete_id: UUID,
        request: CalibrationEvaluationRequest,
    ) -> CalibrationEvaluationResponse:
        if not is_current_protocol(request.protocol_id):
            raise CalibrationDomainError(
                "Historical calibration protocols are read-only and cannot be newly "
                "evaluated."
            )
        rows = await self._repository.list_observations(
            access_token,
            athlete_id,
            request.protocol_id,
            request.activity_id,
        )
        result = evaluate_protocol(
            protocol_id=request.protocol_id,
            observations=tuple(self._domain_observation(row) for row in rows),
        )
        payload: JsonObject = {
            "activity_id": str(request.activity_id),
            "protocol_id": result.protocol_id,
            "discipline": result.discipline.value,
            "ruleset_version": result.ruleset_version,
            "status": result.status.value,
            "threshold_status": result.threshold_status.value,
            "zone_status": result.zone_status.value,
            "confidence": result.confidence.value,
            "reason_codes": list(result.reason_codes),
            "thresholds": [
                {
                    "metric_kind": estimate.metric_kind.value,
                    "value": str(estimate.value),
                }
                for estimate in result.thresholds
            ],
            "zone_model_version": (
                result.zone_profiles[0].zone_model_version.value
                if result.zone_profiles
                else None
            ),
            "zone_profiles": self._zone_profile_values(result.zone_profiles),
            "requires_athlete_confirmation": result.requires_athlete_confirmation,
            "review_status": (
                "pending_athlete_confirmation"
                if result.requires_athlete_confirmation
                else "not_applicable"
            ),
        }
        fingerprint = _fingerprint(
            {
                "evaluation": payload,
                "observation_fingerprints": sorted(
                    str(row["fingerprint"]) for row in rows
                ),
            }
        )
        saved = await self._repository.save_evaluation(
            athlete_id,
            payload,
            fingerprint,
        )
        return self._evaluation_response(saved)

    async def confirm_threshold(
        self,
        access_token: str,
        athlete_id: UUID,
        evaluation_id: UUID,
    ) -> ThresholdDecisionResponse:
        """Confirm an owned threshold and create a still-pending zone profile."""
        row = await self._repository.get_evaluation(
            access_token,
            athlete_id,
            evaluation_id,
        )
        evaluation = self._evaluation_response(row)
        if (
            evaluation.status.value != "threshold_estimated"
            or not evaluation.requires_athlete_confirmation
            or not evaluation.thresholds
        ):
            raise CalibrationDomainError(
                "Only a pending calibration threshold can be confirmed."
            )
        metrics = tuple(
            ZoneMetric(
                discipline=evaluation.discipline,
                kind=threshold.metric_kind,
                value=threshold.value,
            )
            for threshold in evaluation.thresholds
        )
        if evaluation.zone_model_version == TWO_ANCHOR_VERSION.value:
            profiles = self._two_anchor_profiles(evaluation, metrics)
        else:
            profiles = calculate_zone_profiles(
                metrics,
                zone_model_version=RulesetVersion(
                    evaluation.zone_model_version or ZONE_MODEL_VERSION.value
                ),
            )
        profile_values = self._zone_profile_values(profiles)
        fingerprint = _fingerprint(
            {
                "evaluation_id": str(evaluation.id),
                "zone_model_version": evaluation.zone_model_version,
                "metric_profiles": profile_values,
            }
        )
        protocol = PROTOCOLS.get(evaluation.protocol_id)
        if protocol is None or not is_current_protocol(
            evaluation.protocol_id,
            discipline=evaluation.discipline,
        ):
            raise CalibrationDomainError(
                "Historical calibration evaluations cannot create current zone state."
            )
        source_quality = (
            ZoneSourceQuality.SUBMAXIMAL_CALIBRATION_ESTIMATE.value
            if protocol.protocol_type is ProtocolType.SUBMAXIMAL_CALIBRATION
            else ZoneSourceQuality.REVIEWED_FIELD_THRESHOLD.value
        )
        saved = await self._repository.save_calculated_zone_profile(
            athlete_id,
            {
                "discipline": evaluation.discipline.value,
                "source_method": evaluation.protocol_id,
                "source_quality": source_quality,
                "metric_profiles": profile_values,
                "input_fingerprint": fingerprint,
                "calibration_evaluation_id": str(evaluation.id),
            },
        )
        return self._threshold_decision_response(
            {"zone_proposal_state": "pending", **saved}
        )

    @staticmethod
    def _two_anchor_profiles(
        evaluation: CalibrationEvaluationResponse,
        metrics: tuple[ZoneMetric, ...],
    ) -> tuple[CalculatedZoneMetricProfile, ...]:
        """Recalculate from the stored LTHR and the stored Zone 2 anchor.

        The Zone 2 anchor is persisted as Zone 2's upper bound. Recalculating
        it through the versioned model rejects any tampered stored profile.
        """
        if len(metrics) != 1 or len(evaluation.zone_profiles) != 1:
            raise CalibrationDomainError(
                "A two-anchor calibration needs exactly one threshold profile."
            )
        stored = evaluation.zone_profiles[0]
        zone_2 = next(
            (boundary for boundary in stored.boundaries if boundary.zone_number == 2),
            None,
        )
        if (
            stored.metric_kind is not metrics[0].kind
            or stored.source_value != metrics[0].value
            or zone_2 is None
            or zone_2.upper_value is None
            or zone_2.upper_value != zone_2.upper_value.to_integral_value()
        ):
            raise CalibrationDomainError(
                "The stored two-anchor profile does not match its threshold."
            )
        profile = calculate_two_anchor_zone_profile(
            metrics[0], zone_2_upper=int(zone_2.upper_value)
        )
        if tuple(
            (boundary.zone.value, boundary.lower, boundary.upper)
            for boundary in profile.boundaries
        ) != tuple(
            (boundary.zone_number, boundary.lower_value, boundary.upper_value)
            for boundary in stored.boundaries
        ):
            raise CalibrationDomainError(
                "The stored two-anchor profile does not match its threshold."
            )
        return (profile,)

    async def reject_threshold(
        self,
        athlete_id: UUID,
        evaluation_id: UUID,
    ) -> ThresholdDecisionResponse:
        """Reject one pending field-test threshold without creating zones."""
        saved = await self._repository.reject_threshold(
            athlete_id,
            evaluation_id,
        )
        return self._threshold_decision_response(saved)

    @staticmethod
    def _test_assignment_response(
        row: JsonObject,
        proposal: JsonObject | None = None,
    ) -> TestAssignmentResponse:
        proposal_id = row.get("proposal_id")
        proposal_state = row.get("proposal_state")
        if proposal is not None:
            proposal_id = proposal.get("id")
            proposal_state = proposal.get("state")
        return TestAssignmentResponse.model_validate(
            {
                **{
                    key: row[key]
                    for key in TestAssignmentResponse.model_fields
                    if key in row
                },
                "proposal_id": proposal_id,
                "proposal_state": proposal_state,
            }
        )

    async def schedule_standalone_test(
        self,
        access_token: str,
        athlete_id: UUID,
        request: FieldTestSchedulingRequest,
    ) -> TestAssignmentResponse:
        """Create a pending standalone test after athlete-local validation."""
        if request.scheduling_mode is not TestSchedulingMode.STANDALONE:
            raise CalibrationDomainError("This operation requires a standalone test.")
        _require_current_mvp_field_test(
            discipline=request.discipline,
            protocol_id=request.protocol_id,
        )
        timezone_name = await self._repository.fetch_athlete_timezone(
            access_token,
            athlete_id,
        )
        try:
            athlete_today = datetime.now(ZoneInfo(timezone_name)).date()
        except ZoneInfoNotFoundError as error:
            raise CalibrationDomainError("The athlete timezone is invalid.") from error
        try:
            validate_test_schedule(
                protocol_id=request.protocol_id,
                discipline=request.discipline,
                scheduling_mode=request.scheduling_mode,
                scheduled_date=request.scheduled_date,
                athlete_today=athlete_today,
            )
        except ValueError as error:
            raise CalibrationDomainError(str(error)) from error
        row = await self._repository.create_test_assignment(
            access_token,
            {
                "discipline": request.discipline.value,
                "protocol_id": request.protocol_id,
                "scheduling_mode": request.scheduling_mode.value,
                "scheduled_date": request.scheduled_date.isoformat(),
            },
        )
        return self._test_assignment_response(row)

    async def save_integrated_test(
        self,
        access_token: str,
        request: FieldTestSchedulingRequest,
        *,
        target_plan_revision_id: UUID,
        plan_proposal_id: UUID,
    ) -> TestAssignmentResponse:
        """Attach a test assignment to an already-pending exact plan revision."""
        if (
            request.scheduling_mode is not TestSchedulingMode.WEEKLY_PLAN
            or request.plan_id is None
        ):
            raise CalibrationDomainError("This operation requires an integrated test.")
        _require_current_mvp_field_test(
            discipline=request.discipline,
            protocol_id=request.protocol_id,
        )
        row = await self._repository.save_integrated_test_assignment(
            access_token,
            {
                "discipline": request.discipline.value,
                "protocol_id": request.protocol_id,
                "scheduling_mode": request.scheduling_mode.value,
                "scheduled_date": request.scheduled_date.isoformat(),
                "plan_id": str(request.plan_id),
                "target_plan_revision_id": str(target_plan_revision_id),
                "plan_proposal_id": str(plan_proposal_id),
            },
        )
        return self._test_assignment_response(row)

    async def approve_test_assignment(
        self,
        access_token: str,
        proposal_id: UUID,
        expected_revision: int,
    ) -> TestAssignmentDecisionResponse:
        row = await self._repository.approve_test_assignment(
            access_token,
            proposal_id,
            expected_revision,
        )
        return TestAssignmentDecisionResponse.model_validate(row)

    async def reject_test_assignment(
        self,
        access_token: str,
        proposal_id: UUID,
    ) -> TestAssignmentDecisionResponse:
        row = await self._repository.reject_test_assignment(
            access_token,
            proposal_id,
        )
        return TestAssignmentDecisionResponse.model_validate(row)

    @staticmethod
    def _profile_snapshot(
        row: JsonObject,
        *,
        metric: JsonObject | None,
        boundaries: list[JsonObject],
        proposal: JsonObject | None,
        values_hidden: bool,
    ) -> ZoneProfileSnapshotResponse:
        metric_profiles = (
            [] if values_hidden else list(row.get("metric_profiles") or [])
        )
        public_metric = None
        if not values_hidden and metric is not None:
            public_metric = {
                "metric_kind": metric["metric_kind"],
                "value": metric["value"],
            }
        public_boundaries = (
            []
            if values_hidden or metric_profiles
            else [
                {
                    "zone_number": boundary["zone_number"],
                    "lower_value": boundary.get("lower_value"),
                    "upper_value": boundary.get("upper_value"),
                }
                for boundary in sorted(
                    boundaries,
                    key=lambda value: int(value["zone_number"]),
                )
            ]
        )
        return ZoneProfileSnapshotResponse.model_validate(
            {
                "id": row["id"],
                "discipline": row["discipline"],
                "version": row["version"],
                "setup_method": row["setup_method"],
                "status": row["status"],
                "source_method": row.get("source_method") or row["setup_method"],
                "source_quality": row.get("source_quality") or "unknown",
                "review_status": row.get("review_status") or "unreviewed",
                "reviewer_id": row.get("reviewer_id"),
                "reviewed_at": row.get("reviewed_at"),
                "effective_from": row.get("effective_from"),
                "zone_model_version": row.get("zone_model_version"),
                "evidence_version": row.get("evidence_version"),
                "created_at": row["created_at"],
                "values_hidden": values_hidden,
                "metric_profiles": metric_profiles,
                "metric": public_metric,
                "boundaries": public_boundaries,
                "proposal_id": proposal.get("id") if proposal else None,
                "base_zone_profile_id": (
                    proposal.get("base_zone_profile_id") if proposal else None
                ),
            }
        )

    async def zone_profile_state(
        self,
        access_token: str,
        athlete_id: UUID,
    ) -> ZoneProfileStateResponse:
        """Build the immutable three-discipline profile projection."""
        raw = await self._repository.fetch_zone_profile_state(access_token, athlete_id)
        setup_by_discipline = {
            Discipline(str(row["discipline"])): row for row in raw.get("setups", [])
        }
        profiles_by_discipline: dict[Discipline, list[JsonObject]] = {
            discipline: [] for discipline in Discipline
        }
        for row in raw.get("zone_profiles", []):
            profiles_by_discipline[Discipline(str(row["discipline"]))].append(row)
        metric_by_profile = {
            str(row["zone_profile_id"]): row for row in raw.get("zone_metrics", [])
        }
        boundaries_by_profile: dict[str, list[JsonObject]] = {}
        for row in raw.get("zone_boundaries", []):
            boundaries_by_profile.setdefault(str(row["zone_profile_id"]), []).append(
                row
            )
        zone_proposal_by_profile = {
            str(row["target_zone_profile_id"]): row
            for row in raw.get("zone_proposals", [])
            if row.get("target_zone_profile_id") is not None
        }
        test_proposals_by_assignment = {
            str(row["target_test_assignment_id"]): row
            for row in raw.get("test_proposals", [])
            if row.get("target_test_assignment_id") is not None
        }
        test_proposals_by_id = {
            str(row["id"]): row for row in raw.get("test_proposals", [])
        }
        assignments_by_discipline: dict[Discipline, list[TestAssignmentResponse]] = {
            discipline: [] for discipline in Discipline
        }
        for row in raw.get("test_assignments", []):
            proposal = test_proposals_by_assignment.get(str(row["id"]))
            if proposal is None and row.get("plan_proposal_id") is not None:
                proposal = test_proposals_by_id.get(str(row["plan_proposal_id"]))
            assignments_by_discipline[Discipline(str(row["discipline"]))].append(
                self._test_assignment_response(row, proposal)
            )

        discipline_states: list[DisciplineZoneProfileResponse] = []
        for discipline in Discipline:
            setup_row = setup_by_discipline.get(discipline)
            setup = (
                self._discipline_setup_response(setup_row)
                if setup_row is not None
                else None
            )
            rows = profiles_by_discipline[discipline]
            active_row = next((row for row in rows if row["status"] == "active"), None)
            pending_row = next(
                (row for row in rows if row["status"] == "pending"),
                None,
            )
            route = setup.setup_route if setup is not None else SetupRoute.RPE_ONLY
            visibility = numeric_zone_visibility(
                setup_route=route,
                has_active_profile=active_row is not None,
                # No reviewed Week-2 minimum-sample/outlier thresholds exist yet.
                week_2_evaluation_completed=False,
                has_pending_complete_proposal=pending_row is not None,
            )

            def snapshot(row: JsonObject) -> ZoneProfileSnapshotResponse:
                profile_id = str(row["id"])
                hide = row["status"] == "pending" and visibility in {
                    NumericZoneVisibility.RPE_GUIDED,
                    NumericZoneVisibility.WEEK_2_EVALUATION_PENDING,
                }
                return self._profile_snapshot(
                    row,
                    metric=metric_by_profile.get(profile_id),
                    boundaries=boundaries_by_profile.get(profile_id, []),
                    proposal=zone_proposal_by_profile.get(profile_id),
                    values_hidden=hide,
                )

            discipline_states.append(
                DisciplineZoneProfileResponse(
                    discipline=discipline,
                    setup=setup,
                    numeric_zone_visibility=visibility,
                    active_profile=(snapshot(active_row) if active_row else None),
                    pending_profile=(snapshot(pending_row) if pending_row else None),
                    prior_profiles=tuple(
                        snapshot(row)
                        for row in rows
                        if row is not active_row and row is not pending_row
                    ),
                    test_assignments=tuple(assignments_by_discipline[discipline]),
                    available_test_scheduling_modes=(
                        (TestSchedulingMode.STANDALONE,)
                        if setup is not None
                        and setup.protocol_id is not None
                        and is_current_protocol(
                            setup.protocol_id,
                            discipline=discipline,
                            protocol_type=ProtocolType.FIELD_TEST,
                        )
                        else ()
                    ),
                )
            )
        return ZoneProfileStateResponse(disciplines=tuple(discipline_states))

    async def status(
        self,
        access_token: str,
        athlete_id: UUID,
    ) -> CalibrationStatusResponse:
        raw = await self._repository.fetch_status(access_token, athlete_id)
        proposal_states = {
            str(row["id"]): row["state"] for row in raw.get("zone_proposals", [])
        }
        return CalibrationStatusResponse(
            setups=tuple(self._discipline_setup_response(row) for row in raw["setups"]),
            evaluations=tuple(
                self._evaluation_response(row) for row in raw["evaluations"]
            ),
            threshold_decisions=tuple(
                self._threshold_decision_response(
                    {
                        **row,
                        "zone_proposal_state": proposal_states.get(
                            str(row.get("zone_proposal_id"))
                        ),
                    }
                )
                for row in raw.get("threshold_decisions", [])
            ),
        )


def _decimal(value: object) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None
