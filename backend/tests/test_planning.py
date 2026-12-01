"""Phase 6 API workflow, ownership, approval, and TSS-contract tests."""

import asyncio
import json
import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import AuthenticatedIdentity, InvalidAccessTokenError
from app.main import create_app
from app.modules.onboarding.repository import RepositoryNotFoundError
from app.modules.onboarding.versioning import CURRENT_ONBOARDING_VERSION
from app.modules.physiology.models import Discipline
from app.modules.planning.domain import (
    ZoneCapability,
    eligible_workouts,
)
from app.modules.planning.repository import (
    JsonObject,
    PlanningRepositoryConflictError,
    PlanningRepositoryNotFoundError,
)
from app.modules.planning.service import PlanningService
from app.modules.workouts.catalog import (
    CURRENT_CATALOG,
    TrainingPhase,
    WorkoutTemplate,
    ZoneRequirement,
    active_catalog,
)

_NOW = datetime(2026, 8, 1, 12, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("discipline", "metric_kind", "requirement"),
    [
        ("run", "run_lthr_bpm", ZoneRequirement.HEART_RATE),
        ("bike", "bike_threshold_heart_rate_bpm", ZoneRequirement.HEART_RATE),
        ("swim", "swim_css_seconds_per_100m", ZoneRequirement.PACE),
    ],
)
def test_current_calibration_metric_profiles_drive_planning(
    discipline: str, metric_kind: str, requirement: ZoneRequirement
) -> None:
    snapshot: JsonObject = {
        "profile": {"timezone": "Europe/Amsterdam"},
        "goal": {"target_date": "2099-12-06", "race_type": discipline},
        "zones": [
            {
                "discipline": discipline,
                "fallback_active": False,
                "metric": None,
                "metric_profiles": [{"metric_kind": metric_kind}],
            }
        ],
        "discipline_setups": [],
    }
    _, _, _, capabilities = PlanningService._context_values(snapshot)
    assert capabilities[Discipline(discipline)].requirements == frozenset({requirement})


def test_week_one_calibration_is_eligible_only_for_its_pending_protocol() -> None:
    protocol_id = "start23_week1_bike_calibration_v1"
    without_protocol = eligible_workouts(
        catalog=CURRENT_CATALOG,
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.BIKE}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.BIKE: ZoneCapability(frozenset())},
    )
    with_protocol = eligible_workouts(
        catalog=CURRENT_CATALOG,
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.BIKE}),
        confirmed_injuries=frozenset(),
        zone_capabilities={
            Discipline.BIKE: ZoneCapability(
                frozenset(), protocol_ids=frozenset({protocol_id})
            )
        },
    )

    assert all(
        template.name != "Week-1 fietskalibratie" for template in without_protocol
    )
    calibration = next(
        template
        for template in with_protocol
        if template.name == "Week-1 fietskalibratie"
    )
    assert calibration.zone_requirements == ()
    assert all(segment.zone_target is None for segment in calibration.segments)

    calibration_card = PlanningService._deck_item(
        calibration,
        contributes_to_zone_calibration=True,
    )
    regular_card = PlanningService._deck_item(
        next(item for item in CURRENT_CATALOG if item.name == "Aerobic endurance")
    )
    assert calibration_card.workout_kind == "calibration"
    assert calibration_card.contributes_to_zone_calibration is True
    assert regular_card.workout_kind == "standard"


def test_calibration_route_marks_regular_workouts_as_zone_evidence() -> None:
    snapshot: JsonObject = {
        "profile": {"timezone": "Europe/Amsterdam"},
        "goal": {
            "target_date": "2026-12-06",
            "race_type": "bike",
            "race_discipline_profile": ["bike"],
        },
        "zones": [
            {
                "discipline": "bike",
                "fallback_active": False,
                "metric": {
                    "kind": "bike_threshold_heart_rate_bpm",
                    "value": 165,
                },
            }
        ],
        "discipline_setups": [
            {
                "discipline": "bike",
                "setup_route": "calibration_week",
                "setup_status": "calibration_pending",
                "protocol_id": "start23_week1_bike_calibration_v1",
            }
        ],
    }

    _, _, _, capabilities = PlanningService._context_values(snapshot)
    regular = next(item for item in CURRENT_CATALOG if item.name == "Aerobic endurance")
    card = PlanningService._deck_item(
        regular,
        contributes_to_zone_calibration=capabilities[
            Discipline.BIKE
        ].calibration_evidence,
    )

    assert capabilities[Discipline.BIKE].rpe_guided is False
    assert card.workout_kind == "standard"
    assert card.contributes_to_zone_calibration is True


@pytest.mark.parametrize(
    ("race_type", "disciplines"),
    [
        ("run", ["run"]),
        ("bike", ["bike"]),
        ("duathlon", ["bike", "run"]),
        ("triathlon", ["swim", "bike", "run"]),
    ],
)
def test_pending_calibration_retains_reviewed_rpe_guided_planning(
    race_type: str,
    disciplines: list[str],
) -> None:
    snapshot: JsonObject = {
        "profile": {"timezone": "Europe/Amsterdam"},
        "goal": {"target_date": "2099-12-06", "race_type": race_type},
        "zones": [],
        "discipline_setups": [
            {
                "discipline": discipline,
                "setup_route": "calibration_week",
                "setup_status": "calibration_pending",
                "protocol_id": f"start23_week1_{discipline}_calibration_v1",
            }
            for discipline in disciplines
        ],
    }

    _, _, goal_disciplines, capabilities = PlanningService._context_values(snapshot)

    assert goal_disciplines == frozenset(Discipline(value) for value in disciplines)
    assert all(capabilities[Discipline(value)].rpe_guided for value in disciplines)


@pytest.mark.parametrize(
    ("race_type", "expected"),
    [
        ("run", {Discipline.RUN}),
        ("bike", {Discipline.BIKE}),
        ("swim", {Discipline.SWIM}),
        ("duathlon", {Discipline.BIKE, Discipline.RUN}),
        ("triathlon", set(Discipline)),
    ],
)
def test_planner_derives_disciplines_from_race_type(
    race_type: str,
    expected: set[Discipline],
) -> None:
    snapshot: JsonObject = {
        "profile": {"timezone": "Europe/Amsterdam"},
        "goal": {
            "target_date": "2099-12-06",
            "race_type": race_type,
            # A stale compatibility array cannot expand current race scope.
            "race_discipline_profile": ["swim", "bike", "run"],
        },
        "zones": [
            {
                "discipline": discipline.value,
                "fallback_active": False,
                "metric": {
                    "kind": {
                        Discipline.SWIM: "swim_css_seconds_per_100m",
                        Discipline.BIKE: "bike_ftp_watts",
                        Discipline.RUN: "run_lthr_bpm",
                    }[discipline],
                    "value": 100,
                },
            }
            for discipline in expected
        ],
        "discipline_setups": [],
    }

    _, _, disciplines, _ = PlanningService._context_values(snapshot)

    assert disciplines == frozenset(expected)


class PlanningTokenVerifier:
    """Derive one of two test owners exclusively from the bearer token."""

    def __init__(self, owners: dict[str, UUID]) -> None:
        self._owners = owners

    def verify(self, access_token: str) -> AuthenticatedIdentity:
        try:
            owner = self._owners[access_token]
        except KeyError as error:
            raise InvalidAccessTokenError from error
        return AuthenticatedIdentity(
            user_id=owner, role="authenticated", athlete_id=owner
        )


class StaticCatalogProvider:
    """Provide the validated reviewed catalog without external services."""

    async def fetch_catalog(self) -> tuple[WorkoutTemplate, ...]:
        # Equivalent prescriptions provide real alternatives at the new zone-load
        # scale; this fixture tests lifecycle, not legacy catalog load pricing.
        return CURRENT_CATALOG + tuple(
            replace(
                template,
                id=UUID(int=template.id.int + 1000),
                template_key=UUID(int=template.template_key.int + 1000),
                name=template.name + " alternative",
            )
            for template in CURRENT_CATALOG
            if not template.explicit_scheduling_only
        )

    async def aclose(self) -> None:
        return None


class ZoneRejectStub:
    """Let the shared rejection route fall through to a plan proposal."""

    async def reject_zone_proposal(
        self,
        access_token: str,
        proposal_id: UUID,
    ) -> JsonObject:
        del access_token, proposal_id
        raise RepositoryNotFoundError

    async def aclose(self) -> None:
        return None


def _snapshot(athlete_id: UUID) -> JsonObject:
    return {
        "profile": {
            "athlete_id": str(athlete_id),
            "date_of_birth": "1990-05-20",
            "resting_heart_rate_bpm": 52,
            "timezone": "UTC",
            "timezone_source": "manual",
            "timezone_confirmed_at": _NOW.isoformat(),
            "heart_rate_monitor_confirmed_at": _NOW.isoformat(),
            "revision": 1,
        },
        "training_history": [
            {
                "discipline": sport,
                "previous_month_weekly_minutes": 36,
                "baseline_model_version": "phase-13-joren-ruleset-1",
            }
            for sport in ("swim", "bike", "run")
        ],
        "goal": {
            "id": str(uuid4()),
            "race_type": "triathlon",
            "race_name": "Test triathlon",
            "race_date": "2026-12-06",
            "swim_distance_meters": 1500,
            "bike_distance_meters": 40000,
            "run_distance_meters": 10000,
            "total_target_time_seconds": 10800,
            "target_date": "2026-12-06",
            "race_discipline_profile": ["swim", "bike", "run"],
            "revision": 1,
        },
        "zones": [
            {
                "discipline": "swim",
                "fallback_active": False,
                "metric": {"kind": "swim_css_seconds_per_100m", "value": 100},
            },
            {
                "discipline": "bike",
                "fallback_active": False,
                "metric": {"kind": "bike_ftp_watts", "value": 250},
            },
            {
                "discipline": "run",
                "fallback_active": False,
                "metric": {"kind": "run_lthr_bpm", "value": 170},
            },
        ],
        "discipline_setups": [
            {
                "discipline": "bike",
                "setup_status": "calibration_pending",
                "protocol_id": "start23_week1_bike_calibration_v1",
            }
        ],
        "ruleset_version": "phase-13-joren-ruleset-1",
        "onboarding_version": CURRENT_ONBOARDING_VERSION,
    }


class MemoryPlanningRepository:
    """Small owner-scoped fake that preserves pending/active revision behavior."""

    def __init__(self, token_owners: dict[str, UUID]) -> None:
        self._token_owners = token_owners
        self._requests: dict[UUID, JsonObject] = {
            owner: {
                "id": str(uuid4()),
                "athlete_id": str(owner),
                "status": "pending",
                "onboarding_status": "completed",
                "onboarding_version": CURRENT_ONBOARDING_VERSION,
                "ruleset_version": "phase-13-joren-ruleset-1",
                "completed_onboarding_version": CURRENT_ONBOARDING_VERSION,
                "completed_ruleset_version": "phase-13-joren-ruleset-1",
                "input_fingerprint": "a" * 32,
                "input_snapshot": _snapshot(owner),
            }
            for owner in token_owners.values()
        }
        self._plans: dict[UUID, JsonObject] = {}
        self._plan_owners: dict[UUID, UUID] = {}
        self._proposals: dict[UUID, JsonObject] = {}
        self._proposal_owners: dict[UUID, UUID] = {}
        self._fingerprints: dict[tuple[UUID, str], tuple[UUID, UUID, int]] = {}
        self._swipe_drafts: dict[UUID, JsonObject] = {}
        self._swipe_draft_owners: dict[UUID, UUID] = {}

    def _owner(self, token: str) -> UUID:
        try:
            return self._token_owners[token]
        except KeyError as error:
            raise PlanningRepositoryNotFoundError from error

    @staticmethod
    def _segments(template: WorkoutTemplate) -> list[JsonObject]:
        return [
            {
                "sequence": segment.sequence,
                "name": segment.name,
                "instructions": segment.instructions,
                "duration_minutes": str(segment.duration_minutes),
                "distance_meters": segment.distance_meters,
                "zone_target": (
                    int(segment.zone_target)
                    if segment.zone_target is not None
                    else None
                ),
                "protocol_target": (
                    {
                        "protocol_id": segment.protocol_target.protocol_id,
                        "segment_id": segment.protocol_target.segment_id,
                        "target_rpe_min": segment.protocol_target.target_rpe_min,
                        "target_rpe_max": segment.protocol_target.target_rpe_max,
                        "intensity_bucket": (
                            segment.protocol_target.intensity_bucket.value
                        ),
                        "optional": segment.protocol_target.optional,
                    }
                    if segment.protocol_target is not None
                    else None
                ),
                "expected_rpe": segment.expected_rpe,
                "is_swim_technique": segment.is_swim_technique,
            }
            for segment in template.segments
        ]

    async def fetch_initial_request(
        self,
        access_token: str,
        athlete_id: UUID,
    ) -> JsonObject | None:
        if self._owner(access_token) != athlete_id:
            return None
        return dict(self._requests[athlete_id])

    async def fetch_plan_context(
        self,
        athlete_id: UUID,
        plan_id: UUID,
    ) -> JsonObject:
        if self._plan_owners.get(plan_id) != athlete_id:
            raise PlanningRepositoryNotFoundError
        plan = self._plans[plan_id]
        request = self._requests[athlete_id]
        return {
            **request,
            "plan_id": str(plan_id),
            "week_start": plan["week_start"],
            "active_revision": plan["active_revision"],
            "revision": plan["revision"],
            "phase": plan["phase"],
            "confirmed_injuries": plan["confirmed_injuries"],
            "low_only_disciplines": plan.get("low_only_disciplines", []),
            "target_tss": plan["_target_tss"],
            "available_dates": plan["available_dates"],
            "availability_source": plan["availability_source"],
            "initial_plan_request_id": request["id"],
        }

    async def fetch_plan_revision_context(
        self,
        athlete_id: UUID,
        plan_id: UUID,
        revision: int,
    ) -> JsonObject:
        context = await self.fetch_plan_context(athlete_id, plan_id)
        if int(context["revision"]) != revision:
            raise PlanningRepositoryNotFoundError
        return context

    async def fetch_previous_available_dates(
        self,
        athlete_id: UUID,
        week_start: date,
    ) -> tuple[date, ...]:
        previous = week_start - timedelta(days=7)
        for plan_id, plan in self._plans.items():
            if (
                self._plan_owners[plan_id] == athlete_id
                and date.fromisoformat(str(plan["week_start"])) == previous
                and plan["active_revision"] is not None
            ):
                return tuple(
                    date.fromisoformat(str(value)) + timedelta(days=7)
                    for value in plan["available_dates"]
                )
        return ()

    async def fetch_load_history(
        self,
        athlete_id: UUID,
        before_week: date,
    ) -> tuple[JsonObject, ...]:
        del athlete_id, before_week
        return ()

    async def create_plan_proposal(
        self,
        athlete_id: UUID,
        payload: JsonObject,
    ) -> JsonObject:
        fingerprint = str(payload["generation_fingerprint"])
        existing = self._fingerprints.get((athlete_id, fingerprint))
        if existing is not None:
            plan_id, proposal_id, revision = existing
            return {
                "plan_id": str(plan_id),
                "proposal_id": str(proposal_id),
                "revision": revision,
            }
        plan_id = (
            UUID(str(payload["plan_id"])) if payload["plan_id"] is not None else uuid4()
        )
        current = self._plans.get(plan_id)
        active_revision = current["active_revision"] if current is not None else None
        if (active_revision or 0) != int(payload["expected_base_revision"]):
            raise PlanningRepositoryConflictError
        revision = int(current["revision"]) + 1 if current is not None else 1
        revision_id = uuid4()
        proposal_id = uuid4()
        if current is not None and current["proposal"]["state"] == "pending":
            old_proposal_id = UUID(str(current["proposal"]["id"]))
            self._proposals[old_proposal_id]["state"] = "expired"
            current["proposal"]["state"] = "expired"
            current["revision_state"] = "expired"
        templates = {
            template.id: template
            for template in active_catalog(
                await StaticCatalogProvider().fetch_catalog()
            )
        }
        workouts: list[JsonObject] = []
        for selected in payload["workouts"]:
            template = templates[UUID(str(selected["template_id"]))]
            workouts.append(
                {
                    "id": str(uuid4()),
                    "template_id": str(template.id),
                    "template_key": str(template.template_key),
                    "template_version": template.version,
                    "discipline": template.discipline.value,
                    "name": template.name,
                    "description": template.description,
                    "duration_minutes": str(template.duration_minutes),
                    "distance_meters": template.distance_meters,
                    "intensity_bucket": template.intensity_bucket.value,
                    "expected_rpe_min": template.expected_rpe_min,
                    "expected_rpe_max": template.expected_rpe_max,
                    "segments": self._segments(template),
                    "scheduled_date": selected["scheduled_date"],
                    "source": selected["source"],
                    "status": "scheduled",
                    "warnings": [],
                }
            )
        warnings = [
            {
                "id": str(uuid4()),
                "rule_id": item["rule_id"],
                "code": item["code"],
                "severity": item["severity"],
                "message": item["message"],
                "planned_workout_id": None,
            }
            for item in payload["warnings"]
        ]
        proposal = {
            "id": str(proposal_id),
            "kind": "plan_revision",
            "state": "pending",
            "reason_codes": [item["code"] for item in payload["warnings"]]
            or ["weekly_plan_ready"],
            "public_explanation": ("A deterministic weekly plan is ready for review."),
            "ruleset_version": payload["ruleset_version"],
            "created_at": _NOW.isoformat(),
            "decided_at": None,
            "applied_at": None,
            "decision_actor": None,
            "target_plan_revision_id": str(revision_id),
            "base_plan_revision": payload["expected_base_revision"],
            "target_zone_profile_id": None,
            "base_zone_profile_id": None,
        }
        plan = {
            "id": str(plan_id),
            "week_start": payload["week_start"],
            "timezone": payload["timezone"],
            "state": "active" if active_revision is not None else "pending_approval",
            "active_revision": active_revision,
            "revision_id": str(revision_id),
            "revision": revision,
            "revision_state": "pending_approval",
            "phase": payload["phase"],
            "target_basis": payload["target_basis"],
            "taper_period": payload["taper_period"],
            "total_duration_minutes": payload["total_duration_minutes"],
            "low_intensity_percent": payload["low_intensity_percent"],
            "high_intensity_percent": payload["high_intensity_percent"],
            "confirmed_injuries": payload["confirmed_injuries"],
            "low_only_disciplines": payload.get("low_only_disciplines", []),
            "available_dates": payload["available_dates"],
            "availability_source": payload["availability_source"],
            "workouts": workouts,
            "warnings": warnings,
            "proposal": proposal,
            "_target_tss": payload["target_tss"],
        }
        self._plans[plan_id] = plan
        self._plan_owners[plan_id] = athlete_id
        self._proposals[proposal_id] = proposal
        self._proposal_owners[proposal_id] = athlete_id
        self._fingerprints[(athlete_id, fingerprint)] = (
            plan_id,
            proposal_id,
            revision,
        )
        return {
            "plan_id": str(plan_id),
            "proposal_id": str(proposal_id),
            "revision": revision,
        }

    async def create_swipe_draft(
        self,
        athlete_id: UUID,
        payload: JsonObject,
    ) -> JsonObject:
        existing = next(
            (
                row
                for draft_id, row in self._swipe_drafts.items()
                if self._swipe_draft_owners[draft_id] == athlete_id
                and row["week_start"] == payload["week_start"]
                and row["state"] in {"collecting", "placement"}
            ),
            None,
        )
        if existing is not None and (
            existing["context_fingerprint"] == payload["context_fingerprint"]
        ):
            return dict(existing)
        if existing is not None:
            existing["state"] = "cancelled"
            existing["current_template_id"] = None
            existing["revision"] = int(existing["revision"]) + 1
        draft_id = uuid4()
        row = {
            "id": str(draft_id),
            "athlete_id": str(athlete_id),
            **payload,
            "accepted_template_ids": [],
            "passed_template_ids": [],
            "accepted_occurrence_ids": [],
            "passed_occurrence_ids": [],
            "current_occurrence_id": (
                str(uuid4()) if payload["current_template_id"] is not None else None
            ),
            "decision_history": [],
            "placements": {},
            "state": payload["state"],
            "revision": 1,
            "proposal_id": None,
            "created_at": _NOW.isoformat(),
            "updated_at": _NOW.isoformat(),
            "submitted_at": None,
        }
        self._swipe_drafts[draft_id] = row
        self._swipe_draft_owners[draft_id] = athlete_id
        return dict(row)

    async def fetch_swipe_draft(
        self,
        access_token: str,
        draft_id: UUID,
    ) -> JsonObject:
        if self._swipe_draft_owners.get(draft_id) != self._owner(access_token):
            raise PlanningRepositoryNotFoundError
        return dict(self._swipe_drafts[draft_id])

    async def update_swipe_draft(
        self,
        athlete_id: UUID,
        draft_id: UUID,
        expected_revision: int,
        payload: JsonObject,
    ) -> JsonObject:
        if self._swipe_draft_owners.get(draft_id) != athlete_id:
            raise PlanningRepositoryNotFoundError
        row = self._swipe_drafts[draft_id]
        if int(row["revision"]) != expected_revision:
            raise PlanningRepositoryConflictError(
                "swipe_draft_stale",
                "The swipe draft changed after this action was prepared.",
            )
        if row["state"] not in {"collecting", "placement"}:
            raise PlanningRepositoryConflictError(
                "swipe_draft_closed",
                "This swipe draft is already closed.",
            )
        old_current = row["current_template_id"]
        old_history = row["decision_history"]
        for key in (
            "accepted_template_ids",
            "passed_template_ids",
            "current_template_id",
            "decision_history",
            "placements",
            "state",
            "proposal_id",
        ):
            row[key] = payload[key]
        row["accepted_occurrence_ids"] = [
            entry["occurrence_id"]
            for entry in row["decision_history"]
            if entry["action"] == "accept"
        ]
        row["passed_occurrence_ids"] = [
            entry["occurrence_id"]
            for entry in row["decision_history"]
            if entry["action"] == "pass"
        ]
        row["current_occurrence_id"] = (
            str(uuid4())
            if row["current_template_id"] is not None
            and (
                old_current != row["current_template_id"]
                or old_history != row["decision_history"]
            )
            else row["current_occurrence_id"]
            if row["current_template_id"] is not None
            else None
        )
        if payload["state"] == "submitted":
            row["plan_id"] = payload["plan_id"]
            row["submitted_at"] = _NOW.isoformat()
        row["revision"] = expected_revision + 1
        row["updated_at"] = _NOW.isoformat()
        return dict(row)

    async def set_plan_proposal_explanation(
        self,
        athlete_id: UUID,
        proposal_id: UUID,
        explanation: str,
    ) -> str:
        if self._proposal_owners.get(proposal_id) != athlete_id:
            raise PlanningRepositoryNotFoundError
        proposal = self._proposals[proposal_id]
        if proposal["state"] == "pending" and proposal["public_explanation"] in {
            "A deterministic weekly plan is ready for review.",
            "A rest-only weekly revision is ready for review.",
        }:
            proposal["public_explanation"] = explanation
            for plan in self._plans.values():
                if plan["proposal"]["id"] == str(proposal_id):
                    plan["proposal"] = proposal
        return str(proposal["public_explanation"])

    async def fetch_plan(
        self,
        access_token: str,
        plan_id: UUID,
        revision: int | None = None,
    ) -> JsonObject:
        if self._plan_owners.get(plan_id) != self._owner(access_token):
            raise PlanningRepositoryNotFoundError
        plan = self._plans[plan_id]
        if revision is not None and int(plan["revision"]) != revision:
            raise PlanningRepositoryNotFoundError
        return {key: value for key, value in plan.items() if not key.startswith("_")}

    async def fetch_revision_plan(
        self,
        access_token: str,
        revision_id: UUID,
    ) -> JsonObject:
        plan_id = next(
            (
                plan_id
                for plan_id, plan in self._plans.items()
                if plan["revision_id"] == str(revision_id)
            ),
            None,
        )
        if plan_id is None:
            raise PlanningRepositoryNotFoundError
        return await self.fetch_plan(access_token, plan_id)

    async def fetch_proposal(
        self,
        access_token: str,
        proposal_id: UUID,
    ) -> JsonObject:
        if self._proposal_owners.get(proposal_id) != self._owner(access_token):
            raise PlanningRepositoryNotFoundError
        return dict(self._proposals[proposal_id])

    async def list_proposals(
        self,
        access_token: str,
        state: str | None = None,
    ) -> tuple[JsonObject, ...]:
        owner = self._owner(access_token)
        return tuple(
            dict(proposal)
            for proposal_id, proposal in self._proposals.items()
            if self._proposal_owners[proposal_id] == owner
            and (state is None or proposal["state"] == state)
        )

    async def approve_plan_proposal(
        self,
        access_token: str,
        proposal_id: UUID,
        expected_base_revision: int,
    ) -> JsonObject:
        proposal = await self.fetch_proposal(access_token, proposal_id)
        plan_id = next(
            plan_id
            for plan_id, plan in self._plans.items()
            if plan["revision_id"] == proposal["target_plan_revision_id"]
        )
        plan = self._plans[plan_id]
        if proposal["base_plan_revision"] != expected_base_revision:
            raise PlanningRepositoryConflictError(
                "proposal_stale",
                "This proposal is based on an older plan revision.",
            )
        if proposal["state"] == "applied":
            return {
                "proposal_id": str(proposal_id),
                "state": "applied",
                "plan_id": str(plan_id),
                "active_revision": plan["revision"],
                "target_revision_id": proposal["target_plan_revision_id"],
            }
        if proposal["state"] != "pending":
            raise PlanningRepositoryConflictError(
                "proposal_not_pending",
                "This proposal was already decided.",
            )
        if (plan["active_revision"] or 0) != expected_base_revision:
            raise PlanningRepositoryConflictError(
                "proposal_stale",
                "This proposal is based on an older plan revision.",
            )
        proposal["state"] = "applied"
        proposal["decided_at"] = _NOW.isoformat()
        proposal["applied_at"] = _NOW.isoformat()
        proposal["decision_actor"] = str(self._owner(access_token))
        self._proposals[proposal_id] = proposal
        plan["state"] = "active"
        plan["revision_state"] = "active"
        plan["active_revision"] = plan["revision"]
        plan["proposal"] = proposal
        return {
            "proposal_id": str(proposal_id),
            "state": "applied",
            "plan_id": str(plan_id),
            "active_revision": plan["revision"],
            "target_revision_id": proposal["target_plan_revision_id"],
        }

    async def reject_plan_proposal(
        self,
        access_token: str,
        proposal_id: UUID,
    ) -> JsonObject:
        proposal = await self.fetch_proposal(access_token, proposal_id)
        plan_id = next(
            plan_id
            for plan_id, plan in self._plans.items()
            if plan["revision_id"] == proposal["target_plan_revision_id"]
        )
        plan = self._plans[plan_id]
        if proposal["state"] == "rejected":
            return {
                "proposal_id": str(proposal_id),
                "state": "rejected",
                "plan_id": str(plan_id),
                "active_revision": plan["active_revision"],
                "target_revision_id": proposal["target_plan_revision_id"],
            }
        if proposal["state"] != "pending":
            raise PlanningRepositoryConflictError(
                "proposal_not_pending",
                "This proposal was already decided.",
            )
        proposal["state"] = "rejected"
        proposal["decided_at"] = _NOW.isoformat()
        proposal["decision_actor"] = str(self._owner(access_token))
        plan["revision_state"] = "rejected"
        plan["proposal"] = proposal
        return {
            "proposal_id": str(proposal_id),
            "state": "rejected",
            "plan_id": str(plan_id),
            "active_revision": plan["active_revision"],
            "target_revision_id": proposal["target_plan_revision_id"],
        }

    async def fetch_workout_context(
        self,
        access_token: str,
        workout_id: UUID,
    ) -> JsonObject:
        owner = self._owner(access_token)
        for plan_id, plan in self._plans.items():
            if self._plan_owners[plan_id] == owner and any(
                workout["id"] == str(workout_id) for workout in plan["workouts"]
            ):
                return {
                    "plan": {
                        key: value
                        for key, value in plan.items()
                        if not key.startswith("_")
                    },
                    "available_dates": plan["available_dates"],
                }
        raise PlanningRepositoryNotFoundError

    async def move_planned_workout(
        self,
        athlete_id: UUID,
        workout_id: UUID,
        expected_revision: int,
        scheduled_date: date,
        warnings: list[JsonObject],
    ) -> JsonObject:
        for plan_id, plan in self._plans.items():
            if self._plan_owners[plan_id] != athlete_id:
                continue
            if any(workout["id"] == str(workout_id) for workout in plan["workouts"]):
                if plan["active_revision"] != expected_revision:
                    raise PlanningRepositoryConflictError(
                        "plan_revision_stale",
                        "The plan changed after this operation was prepared.",
                    )
                plan["revision"] = expected_revision + 1
                plan["active_revision"] = expected_revision + 1
                for workout in plan["workouts"]:
                    if workout["id"] == str(workout_id):
                        workout["scheduled_date"] = scheduled_date.isoformat()
                        workout["source"] = "athlete_moved"
                plan["warnings"] = [
                    {
                        "id": str(uuid4()),
                        "planned_workout_id": str(workout_id),
                        **warning,
                    }
                    for warning in warnings
                ]
                return {"plan_id": str(plan_id), "revision": plan["revision"]}
        raise PlanningRepositoryNotFoundError

    async def fetch_calendar(
        self,
        access_token: str,
        from_date: date,
        to_date: date,
    ) -> tuple[JsonObject, ...]:
        owner = self._owner(access_token)
        return tuple(
            workout
            for plan_id, plan in self._plans.items()
            if self._plan_owners[plan_id] == owner
            and plan["active_revision"] is not None
            for workout in plan["workouts"]
            if from_date <= date.fromisoformat(str(workout["scheduled_date"])) < to_date
        )

    async def fetch_calendar_rest_days(
        self,
        access_token: str,
        from_date: date,
        to_date: date,
    ) -> tuple[JsonObject, ...]:
        owner = self._owner(access_token)
        rows: list[JsonObject] = []
        for plan_id, plan in self._plans.items():
            if self._plan_owners[plan_id] != owner or plan["active_revision"] is None:
                continue
            week_start = date.fromisoformat(str(plan["week_start"]))
            workout_dates = {
                date.fromisoformat(str(workout["scheduled_date"]))
                for workout in plan["workouts"]
                if workout["status"] != "cancelled"
            }
            for offset in range(7):
                current = week_start + timedelta(days=offset)
                if current not in workout_dates and from_date <= current < to_date:
                    rows.append(
                        {
                            "date": current.isoformat(),
                            "reason": (
                                "restriction_rest"
                                if plan["target_basis"] == "injury_rest_only"
                                else "planned_rest"
                            ),
                        }
                    )
        return tuple(rows)

    async def aclose(self) -> None:
        return None


def _availability_payload() -> list[str]:
    return [f"2026-08-{day:02d}" for day in (3, 5, 7)]


@pytest.fixture
def planning_client() -> Iterator[TestClient]:
    athlete_a = uuid4()
    athlete_b = uuid4()
    owners = {"athlete-a": athlete_a, "athlete-b": athlete_b}
    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier(owners),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=MemoryPlanningRepository(owners),
            planning_catalog_provider=StaticCatalogProvider(),
        )
    ) as client:
        yield client


def _headers(token: str = "athlete-a") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_proposal(client: TestClient) -> dict[str, Any]:
    response = client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _create_swipe_draft(client: TestClient) -> dict[str, Any]:
    response = client.post(
        "/api/v1/weekly-plans/swipe-drafts",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def test_run_marathon_high_history_fails_closed_before_swipe_count(
    planning_client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    owner = repository._owner("athlete-a")
    snapshot = repository._requests[owner]["input_snapshot"]
    goal = cast(dict[str, Any], snapshot["goal"])
    goal.update(
        race_type="run",
        race_name="Marathon Gent",
        run_distance_meters=42195,
        race_discipline_profile=["run"],
    )
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": {"kind": "run_lthr_bpm", "value": 119},
        }
    ]
    snapshot["discipline_setups"] = []
    for row in snapshot["training_history"]:
        if row["discipline"] == "run":
            row["previous_month_weekly_minutes"] = "900"

    with caplog.at_level("INFO", logger="app.modules.planning.router"):
        response = planning_client.post(
            "/api/v1/weekly-plans/swipe-drafts",
            headers=_headers(),
            json={
                "week_start": "2026-08-03",
                "available_dates": ["2026-08-03", "2026-08-05", "2026-08-08"],
                "confirmed_injuries": [],
            },
        )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "catalog_capacity_unsatisfied"
    assert "tss" not in str(response.json()).casefold()
    assert "970" not in str(response.json())
    assert not repository._swipe_drafts
    diagnostics = [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "swipe_draft_selection_diagnostic"
    ]
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert getattr(diagnostic, "request_id") == response.headers["X-Request-ID"]
    assert getattr(diagnostic, "failure_stage") == "NO_COMBINATION_FOUND"
    assert getattr(diagnostic, "ruleset_version") == "joren-planning-ruleset-3"
    assert getattr(diagnostic, "availability_count") == 3
    assert getattr(diagnostic, "available_dates") == [
        "2026-08-03",
        "2026-08-05",
        "2026-08-08",
    ]
    assert "tss" not in str(diagnostic.__dict__).casefold()
    assert "planned_load" not in str(diagnostic.__dict__).casefold()

    caplog.clear()
    app.state.settings.environment = "production"
    try:
        production_response = planning_client.post(
            "/api/v1/weekly-plans/swipe-drafts",
            headers=_headers(),
            json={
                "week_start": "2026-08-03",
                "available_dates": ["2026-08-03", "2026-08-05", "2026-08-08"],
                "confirmed_injuries": [],
            },
        )
    finally:
        app.state.settings.environment = "test"
    assert production_response.status_code == 409
    assert not any(
        getattr(record, "event", None) == "swipe_draft_selection_diagnostic"
        for record in caplog.records
    )


def test_live_android_run_flow_reaches_workout_selection_with_default_days(
    planning_client: TestClient,
) -> None:
    """Regression for the post-Phase-16 Monday/Wednesday/Saturday report."""

    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    owner = repository._owner("athlete-a")
    snapshot = repository._requests[owner]["input_snapshot"]
    goal = cast(dict[str, Any], snapshot["goal"])
    goal.update(
        {
            "race_type": "run",
            "race_name": "Live Android 10K",
            "swim_distance_meters": None,
            "bike_distance_meters": None,
            "run_distance_meters": 10000,
            "total_target_time_seconds": 3600,
            "swim_target_time_seconds": None,
            "bike_target_time_seconds": None,
            "run_target_time_seconds": None,
            "race_discipline_profile": ["run"],
        }
    )
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": {"kind": "run_lthr_bpm", "value": 170},
        }
    ]
    snapshot["discipline_setups"] = []

    response = planning_client.post(
        "/api/v1/weekly-plans/swipe-drafts",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": ["2026-08-03", "2026-08-05", "2026-08-08"],
            "confirmed_injuries": [],
        },
    )

    assert response.status_code == 201, response.text
    draft = response.json()
    assert draft["state"] == "collecting"
    assert draft["target_composition"] == {"swim": 0, "bike": 0, "run": 1}
    assert draft["available_dates"] == [
        "2026-08-03",
        "2026-08-05",
        "2026-08-08",
    ]
    assert draft["current_candidate"]["discipline"] == "run"
    assert "tss" not in str(draft).casefold()

    accepted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "action": "accept",
            "candidate_template_id": draft["current_candidate"]["id"],
            "candidate_occurrence_id": draft["current_candidate"]["occurrence_id"],
        },
    )
    assert accepted.status_code == 200, accepted.text
    ready = accepted.json()
    assert ready["state"] == "placement"

    submitted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
        headers=_headers(),
        json={
            "expected_revision": ready["revision"],
            "placement_mode": "automatic",
        },
    )
    assert submitted.status_code == 201, submitted.text
    result = submitted.json()
    assert result["plan"]["workouts"][0]["scheduled_date"] == "2026-08-05"
    assert result["plan"]["revision_state"] == "pending_approval"
    assert "tss" not in str(result).casefold()


def test_october_week_mobile_swipe_contract_is_accepted_and_stale_safe(
    planning_client: TestClient,
) -> None:
    """The mobile v2 field must reach planning instead of failing request validation."""

    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    owner = repository._owner("athlete-a")
    snapshot = repository._requests[owner]["input_snapshot"]
    snapshot["profile"]["timezone"] = "Europe/Amsterdam"
    snapshot["goal"].update(race_type="run", target_date="2027-04-04")
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": {"kind": "run_lthr_bpm", "value": 170},
        }
    ]
    snapshot["discipline_setups"] = []
    payload = {
        "week_start": "2026-10-05",
        "available_dates": ["2026-10-05", "2026-10-07", "2026-10-10"],
        "confirmed_injuries": [],
        "cross_training_opt_ins": [],
    }
    path = "/api/v1/weekly-plans/swipe-drafts"

    created = planning_client.post(path, headers=_headers(), json=payload)
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["week_start"] == payload["week_start"]
    assert draft["available_dates"] == payload["available_dates"]
    assert draft["state"] == "collecting"
    assert draft["current_candidate"] is not None
    assert draft["target_workout_count"] == sum(draft["target_composition"].values())
    assert "tss" not in str(draft).casefold()

    replay = planning_client.post(path, headers=_headers(), json=payload)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == draft["id"]

    stale = planning_client.post(
        f"{path}/{draft['id']}/transitions",
        headers=_headers(),
        json={"expected_revision": draft["revision"] + 1, "action": "undo"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "swipe_draft_stale"

    invalid = planning_client.post(
        path, headers=_headers(), json={**payload, "week_start": "2026-10-06"}
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_failed"


def test_eight_hour_run_october_mobile_swipe_and_placement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the reviewed source catalog on the exact reported mobile route."""
    from test_mvp_catalog_coverage import _durable_run_catalog

    async def reviewed_catalog(
        _provider: StaticCatalogProvider,
    ) -> tuple[WorkoutTemplate, ...]:
        return _durable_run_catalog()

    # The memory repository resolves stored snapshots through this provider too.
    monkeypatch.setattr(StaticCatalogProvider, "fetch_catalog", reviewed_catalog)

    owners = {"athlete-a": uuid4()}
    repository = MemoryPlanningRepository(owners)
    snapshot = repository._requests[owners["athlete-a"]]["input_snapshot"]
    snapshot["profile"]["timezone"] = "Europe/Amsterdam"
    snapshot["goal"].update(
        race_type="run",
        race_date="2027-04-04",
        target_date="2027-04-04",
        race_discipline_profile=["run"],
    )
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": {"kind": "run_lthr_bpm", "value": 170},
        }
    ]
    snapshot["discipline_setups"] = []
    for row in snapshot["training_history"]:
        row["previous_month_weekly_minutes"] = 480 if row["discipline"] == "run" else 0

    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier(owners),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=repository,
            planning_catalog_provider=StaticCatalogProvider(),
        )
    ) as client:
        # Superseded 2026-11-30 (joren-planning-ruleset-3): the reported
        # Mon/Wed/Sat route previously stacked ten runs on three dates. It now
        # asks for more dates; four dates carry the week with one run each.
        refused = client.post(
            "/api/v1/weekly-plans/swipe-drafts",
            headers=_headers(),
            json={
                "week_start": "2026-10-05",
                "available_dates": ["2026-10-05", "2026-10-07", "2026-10-10"],
                "confirmed_injuries": [],
                "cross_training_opt_ins": [],
            },
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["code"] == "daily_training_cap_exceeded"
        response = client.post(
            "/api/v1/weekly-plans/swipe-drafts",
            headers=_headers(),
            json={
                "week_start": "2026-10-05",
                "available_dates": [
                    "2026-10-05",
                    "2026-10-07",
                    "2026-10-09",
                    "2026-10-11",
                ],
                "confirmed_injuries": [],
                "cross_training_opt_ins": [],
            },
        )
        assert response.status_code == 201, response.text
        draft = response.json()
        assert draft["ruleset_version"] == "joren-planning-ruleset-3"
        assert draft["target_workout_count"] == 4
        assert draft["target_composition"] == {"swim": 0, "bike": 0, "run": 4}
        assert draft["current_candidate"] is not None
        assert "tss" not in str(draft).casefold()
        assert "planned_load" not in str(draft).casefold()

        while draft["state"] == "collecting":
            current = draft["current_candidate"]
            accepted = client.post(
                f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
                headers=_headers(),
                json={
                    "expected_revision": draft["revision"],
                    "action": "accept",
                    "candidate_template_id": current["id"],
                    "candidate_occurrence_id": current["occurrence_id"],
                },
            )
            assert accepted.status_code == 200, accepted.text
            draft = accepted.json()

        assert len(draft["accepted_workouts"]) == 4
        assert draft["state"] == "placement"
        submitted = client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "placement_mode": "automatic",
            },
        )
        assert submitted.status_code == 201, submitted.text
        plan = submitted.json()["plan"]
        assert len(plan["workouts"]) == 4
        assert len({item["scheduled_date"] for item in plan["workouts"]}) == 4
        assert "tss" not in str(submitted.json()).casefold()
        assert "planned_load" not in str(submitted.json()).casefold()


class _OverlapTracker:
    """Record how many tracked reads are in flight at the same time."""

    def __init__(self) -> None:
        self.in_flight = 0
        self.most = 0

    async def track(self) -> None:
        self.in_flight += 1
        self.most = max(self.most, self.in_flight)
        await asyncio.sleep(0.01)
        self.in_flight -= 1


def test_swipe_transition_reads_independent_inputs_concurrently(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each transition still reads every input, but not one after another."""

    tracker = _OverlapTracker()
    owners = {"athlete-a": uuid4(), "athlete-b": uuid4()}

    class SlowCatalog(StaticCatalogProvider):
        async def fetch_catalog(self) -> tuple[WorkoutTemplate, ...]:
            await tracker.track()
            return await super().fetch_catalog()

    class SlowRepository(MemoryPlanningRepository):
        async def fetch_initial_request(
            self, access_token: str, athlete_id: UUID
        ) -> JsonObject | None:
            await tracker.track()
            return await super().fetch_initial_request(access_token, athlete_id)

        async def fetch_load_history(
            self, athlete_id: UUID, before_week: date
        ) -> tuple[JsonObject, ...]:
            await tracker.track()
            return await super().fetch_load_history(athlete_id, before_week)

    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier(owners),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=SlowRepository(owners),
            planning_catalog_provider=SlowCatalog(),
        )
    ) as client:
        # Creating the app reconfigures root logging; attach the capture again.
        logging.getLogger().addHandler(caplog.handler)
        draft = _create_swipe_draft(client)
        candidate = draft["current_candidate"]
        tracker.most = 0
        with caplog.at_level("INFO", logger="app.modules.planning.service"):
            response = client.post(
                f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
                headers=_headers(),
                json={
                    "expected_revision": draft["revision"],
                    "action": "pass",
                    "candidate_template_id": candidate["id"],
                    "candidate_occurrence_id": candidate["occurrence_id"],
                },
            )
    logging.getLogger().removeHandler(caplog.handler)
    assert response.status_code == 200, response.text
    assert tracker.most == 3

    timings = [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "swipe_transition_timing"
    ]
    assert len(timings) == 1
    logged = {
        key
        for key in timings[0].__dict__
        if key.endswith("_ms") or key in {"event", "action"}
    }
    assert logged == {
        "event",
        "action",
        "load_ms",
        "calculate_ms",
        "save_ms",
        "respond_ms",
        "total_ms",
    }
    assert (
        "tss"
        not in json.dumps(
            {key: str(value) for key, value in timings[0].__dict__.items()}
        ).lower()
    )


def test_swipe_preview_matches_the_card_each_transition_returns(
    planning_client: TestClient,
) -> None:
    """The app shows the previewed card while saving; it must be the real next card."""

    draft = _create_swipe_draft(planning_client)
    path = f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions"
    checked = 0
    for action in ("pass", "accept", "pass", "accept"):
        if draft["state"] != "collecting" or draft["current_candidate"] is None:
            break
        upcoming = draft["upcoming_candidates"]
        assert upcoming is not None
        assert set(upcoming) == {"after_accept", "after_pass"}
        preview = upcoming[f"after_{action}"]
        candidate = draft["current_candidate"]
        response = planning_client.post(
            path,
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "action": action,
                "candidate_template_id": candidate["id"],
                "candidate_occurrence_id": candidate["occurrence_id"],
            },
        )
        assert response.status_code == 200, response.text
        draft = response.json()
        current = draft["current_candidate"]
        if preview is None:
            assert current is None or draft["state"] != "collecting"
        else:
            assert current is not None
            assert current["id"] == preview["id"]
            assert "occurrence_id" not in preview
            assert {
                key: value for key, value in current.items() if key != "occurrence_id"
            } == preview
        checked += 1
    assert checked >= 2


def test_swipe_reuses_calculations_but_still_rechecks_history(
    planning_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    history_changed = False
    reads = 0

    async def history(
        _repository: MemoryPlanningRepository, _athlete_id: UUID, _before_week: date
    ) -> tuple[JsonObject, ...]:
        nonlocal reads
        reads += 1
        if history_changed:
            return (
                {
                    "week_start": "2026-07-27",
                    "phase": "base",
                    "planned_tss": 60,
                    "sick_week": True,
                },
            )
        return ()

    app = cast(FastAPI, planning_client.app)
    planner = cast(PlanningService, app.state.planning_service)
    monkeypatch.setattr(MemoryPlanningRepository, "fetch_load_history", history)
    draft = _create_swipe_draft(planning_client)
    candidate = draft["current_candidate"]
    path = f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions"
    payload = {
        "expected_revision": draft["revision"],
        "action": "pass",
        "candidate_template_id": candidate["id"],
        "candidate_occurrence_id": candidate["occurrence_id"],
    }
    passed = planning_client.post(path, headers=_headers(), json=payload)
    assert passed.status_code == 200, passed.text
    # One hit re-checks the current card; the other is the next card that the
    # draft's preview already calculated.
    assert planner._next_swipe_candidate.cache_info().hits == 2
    assert reads == 2
    assert len(planner._swipe_contexts) == 1

    history_changed = True
    response = planning_client.post(path, headers=_headers(), json=payload)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "swipe_draft_context_stale"
    assert reads == 3


def test_swipe_draft_is_owner_scoped_idempotent_and_submits_only_pending(
    planning_client: TestClient,
) -> None:
    draft = _create_swipe_draft(planning_client)
    assert draft["state"] == "collecting"
    assert draft["target_workout_count"] == sum(draft["target_composition"].values())
    assert draft["current_candidate"] is not None
    assert "tss" not in str(draft).casefold()

    hidden = planning_client.get(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}",
        headers=_headers("athlete-b"),
    )
    assert hidden.status_code == 404

    first_candidate = draft["current_candidate"]["id"]
    first_occurrence = draft["current_candidate"]["occurrence_id"]
    passed = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "action": "pass",
            "candidate_template_id": first_candidate,
            "candidate_occurrence_id": first_occurrence,
        },
    )
    assert passed.status_code == 200, passed.text
    draft = cast(dict[str, Any], passed.json())
    assert draft["passed_count"] == 1
    assert draft["current_candidate"]["id"] != first_candidate

    undone = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={"expected_revision": draft["revision"], "action": "undo"},
    )
    assert undone.status_code == 200, undone.text
    draft = cast(dict[str, Any], undone.json())
    assert draft["current_candidate"]["id"] == first_candidate
    first_occurrence = draft["current_candidate"]["occurrence_id"]

    first_revision = draft["revision"]
    accepted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={
            "expected_revision": first_revision,
            "action": "accept",
            "candidate_template_id": first_candidate,
            "candidate_occurrence_id": first_occurrence,
        },
    )
    assert accepted.status_code == 200, accepted.text
    draft = cast(dict[str, Any], accepted.json())

    duplicate = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={
            "expected_revision": first_revision,
            "action": "accept",
            "candidate_template_id": first_candidate,
            "candidate_occurrence_id": first_occurrence,
        },
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["revision"] == draft["revision"]
    assert len(duplicate.json()["accepted_workouts"]) == 1

    stale = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={"expected_revision": first_revision, "action": "undo"},
    )
    assert stale.status_code == 409

    while draft["state"] == "collecting":
        current = draft["current_candidate"]
        assert current is not None and draft["exhausted"] is False
        response = planning_client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "action": "accept",
                "candidate_template_id": current["id"],
                "candidate_occurrence_id": current["occurrence_id"],
            },
        )
        assert response.status_code == 200, response.text
        draft = cast(dict[str, Any], response.json())

    assert draft["state"] == "placement"
    assert len(draft["accepted_workouts"]) == draft["target_workout_count"]
    assert isinstance(draft["warnings"], list)

    incomplete = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "placement_mode": "manual",
        },
    )
    assert incomplete.status_code == 409

    for workout, scheduled_date in zip(
        draft["accepted_workouts"],
        draft["available_dates"],
        strict=True,
    ):
        placement = planning_client.put(
            (
                f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}"
                f"/placements/{workout['occurrence_id']}"
            ),
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "scheduled_date": scheduled_date,
            },
        )
        assert placement.status_code == 200, placement.text
        draft = cast(dict[str, Any], placement.json())

    submitted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "placement_mode": "manual",
        },
    )
    assert submitted.status_code == 201, submitted.text
    result = submitted.json()
    assert result["proposal"]["state"] == "pending"
    assert result["plan"]["revision_state"] == "pending_approval"
    assert "tss" not in str(result).casefold()


def test_swipe_draft_preserves_rest_only_week_and_automatic_placement(
    planning_client: TestClient,
) -> None:
    created = planning_client.post(
        "/api/v1/weekly-plans/swipe-drafts",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": ["swim", "bike", "run"],
        },
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["state"] == "placement"
    assert draft["target_workout_count"] == 0
    assert draft["accepted_workouts"] == []
    assert draft["current_candidate"] is None

    submitted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "placement_mode": "automatic",
        },
    )
    assert submitted.status_code == 201, submitted.text
    result = submitted.json()
    assert result["proposal"]["state"] == "pending"
    assert result["plan"]["workouts"] == []
    assert len(result["plan"]["rest_days"]) == 7


# Superseded 2026-11-30 (joren-planning-ruleset-3): manual placement may share a
# date between two sports, but a third workout on that date is refused.
def test_swipe_draft_shares_a_date_up_to_the_daily_cap(
    planning_client: TestClient,
) -> None:
    created = planning_client.post(
        "/api/v1/weekly-plans/swipe-drafts",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": ["2026-08-03", "2026-08-05"],
            "confirmed_injuries": [],
        },
    )
    assert created.status_code == 201, created.text
    draft = cast(dict[str, Any], created.json())

    while draft["state"] == "collecting":
        current = draft["current_candidate"]
        assert current is not None
        accepted = planning_client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "action": "accept",
                "candidate_template_id": current["id"],
                "candidate_occurrence_id": current["occurrence_id"],
            },
        )
        assert accepted.status_code == 200, accepted.text
        draft = cast(dict[str, Any], accepted.json())

    shared_date, other_date = draft["available_dates"][:2]
    accepted = draft["accepted_workouts"]
    assert len(accepted) == 3
    assert len({workout["discipline"] for workout in accepted}) == 3

    def place(workout: dict[str, Any], scheduled_date: str) -> Any:
        return planning_client.put(
            (
                f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}"
                f"/placements/{workout['occurrence_id']}"
            ),
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "scheduled_date": scheduled_date,
            },
        )

    for workout in accepted[:2]:
        placement = place(workout, shared_date)
        assert placement.status_code == 200, placement.text
        draft = cast(dict[str, Any], placement.json())
    refused = place(accepted[2], shared_date)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "daily_training_cap_exceeded"
    placement = place(accepted[2], other_date)
    assert placement.status_code == 200, placement.text
    draft = cast(dict[str, Any], placement.json())

    submitted = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "placement_mode": "manual",
        },
    )
    assert submitted.status_code == 201, submitted.text
    result = submitted.json()
    assert sorted(
        workout["scheduled_date"] for workout in result["plan"]["workouts"]
    ) == sorted([shared_date, shared_date, other_date])
    assert "tss" not in str(result).casefold()


def test_swipe_draft_exhaustion_is_recoverable_without_lowering_target(
    planning_client: TestClient,
) -> None:
    draft = _create_swipe_draft(planning_client)
    target = draft["target_workout_count"]

    while draft["current_candidate"] is not None:
        passed = planning_client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "action": "pass",
                "candidate_template_id": draft["current_candidate"]["id"],
                "candidate_occurrence_id": draft["current_candidate"]["occurrence_id"],
            },
        )
        assert passed.status_code == 200, passed.text
        draft = passed.json()

    assert draft["exhausted"] is True
    assert draft["target_workout_count"] == target
    reset = planning_client.post(
        f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
        headers=_headers(),
        json={
            "expected_revision": draft["revision"],
            "action": "reset_passed",
        },
    )
    assert reset.status_code == 200, reset.text
    recovered = reset.json()
    assert recovered["exhausted"] is False
    assert recovered["passed_count"] == 0
    assert recovered["current_candidate"] is not None
    assert recovered["target_workout_count"] == target


def test_repeated_template_swipes_create_distinct_occurrences_and_plan_rows() -> None:
    owner = uuid4()
    repository = MemoryPlanningRepository({"athlete-a": owner})
    snapshot = repository._requests[owner]["input_snapshot"]
    # joren-planning-ruleset-3 allows one run per date, so a history the small
    # catalog fills with repeated runs gets a full week of available dates.
    for history_row in snapshot["training_history"]:
        history_row["previous_month_weekly_minutes"] = (
            180 if history_row["discipline"] == "run" else 0
        )
    snapshot["goal"].update(
        {
            "race_type": "run",
            "race_discipline_profile": ["run"],
            "race_name": "Marathon Gent",
            "swim_distance_meters": None,
            "bike_distance_meters": None,
            "run_distance_meters": 42195,
            "total_target_time_seconds": 14400,
            "swim_target_time_seconds": None,
            "bike_target_time_seconds": None,
            "run_target_time_seconds": 14400,
        }
    )
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": {"kind": "run_lthr_bpm", "value": 170},
        }
    ]
    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier({"athlete-a": owner}),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=repository,
            planning_catalog_provider=StaticCatalogProvider(),
        )
    ) as client:
        created = client.post(
            "/api/v1/weekly-plans/swipe-drafts",
            headers=_headers(),
            json={
                "week_start": "2026-08-03",
                "available_dates": [f"2026-08-{day:02d}" for day in range(3, 10)],
                "confirmed_injuries": [],
            },
        )
        assert created.status_code == 201, created.text
        draft = created.json()
        assert draft["target_workout_count"] > 1
        first = draft["current_candidate"]
        first_revision = draft["revision"]
        accepted = client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
            headers=_headers(),
            json={
                "expected_revision": first_revision,
                "action": "accept",
                "candidate_template_id": first["id"],
                "candidate_occurrence_id": first["occurrence_id"],
            },
        )
        assert accepted.status_code == 200, accepted.text
        draft = accepted.json()
        retry = client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
            headers=_headers(),
            json={
                "expected_revision": first_revision,
                "action": "accept",
                "candidate_template_id": first["id"],
                "candidate_occurrence_id": first["occurrence_id"],
            },
        )
        assert retry.status_code == 200
        assert retry.json()["revision"] == draft["revision"]
        while draft["state"] == "collecting":
            current = draft["current_candidate"]
            response = client.post(
                f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/transitions",
                headers=_headers(),
                json={
                    "expected_revision": draft["revision"],
                    "action": "accept",
                    "candidate_template_id": current["id"],
                    "candidate_occurrence_id": current["occurrence_id"],
                },
            )
            assert response.status_code == 200, response.text
            draft = response.json()
        accepted_cards = draft["accepted_workouts"]
        assert len(accepted_cards) == draft["target_workout_count"]
        assert len({card["occurrence_id"] for card in accepted_cards}) == len(
            accepted_cards
        )
        assert len({card["id"] for card in accepted_cards}) < len(accepted_cards)
        submitted = client.post(
            f"/api/v1/weekly-plans/swipe-drafts/{draft['id']}/submit",
            headers=_headers(),
            json={
                "expected_revision": draft["revision"],
                "placement_mode": "automatic",
            },
        )
        assert submitted.status_code == 201, submitted.text
        workouts = submitted.json()["plan"]["workouts"]
        assert len(workouts) == len(accepted_cards)
        assert len({workout["id"] for workout in workouts}) == len(workouts)
        assert "tss" not in submitted.text.casefold()


def test_plan_generation_requires_authentication(
    planning_client: TestClient,
) -> None:
    response = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
        },
    )

    assert response.status_code == 401


def test_planner_rejects_legacy_or_incomplete_onboarding_before_generation(
    planning_client: TestClient,
) -> None:
    # The specific reason is the English source message; Dutch, the default,
    # words uncoded errors generically (see test_athlete_language.py).
    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    owner = repository._owner("athlete-a")
    request = repository._requests[owner]
    request["completed_onboarding_version"] = "legacy-unversioned"
    request["onboarding_version"] = "legacy-unversioned"
    request["input_snapshot"]["onboarding_version"] = "legacy-unversioned"

    proposal = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers={**_headers(), "Accept-Language": "en"},
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
        },
    )
    swipe = planning_client.post(
        "/api/v1/weekly-plans/swipe-drafts",
        headers={**_headers(), "Accept-Language": "en"},
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
        },
    )

    assert proposal.status_code == 422
    assert swipe.status_code == 422
    assert "current onboarding upgrade" in proposal.json()["error"]["message"]


@pytest.mark.parametrize(
    "missing_profile_field",
    ["heart_rate_monitor_confirmed_at", "timezone_confirmed_at"],
)
def test_planner_rechecks_r4_profile_prerequisites_from_snapshot(
    planning_client: TestClient,
    missing_profile_field: str,
) -> None:
    # The specific reason is the English source message; Dutch, the default,
    # words uncoded errors generically (see test_athlete_language.py).
    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    owner = repository._owner("athlete-a")
    profile = repository._requests[owner]["input_snapshot"]["profile"]
    assert isinstance(profile, dict)
    profile[missing_profile_field] = None

    proposal = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers={**_headers(), "Accept-Language": "en"},
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
        },
    )

    assert proposal.status_code == 422
    assert "current onboarding upgrade" in proposal.json()["error"]["message"]


def test_generated_plan_remains_pending_is_idempotent_and_hides_tss(
    planning_client: TestClient,
) -> None:
    first = _create_proposal(planning_client)
    repeated = _create_proposal(planning_client)

    assert first["proposal"]["state"] == "pending"
    assert first["plan"]["revision_state"] == "pending_approval"
    assert first["plan"]["active_revision"] is None
    assert repeated["proposal"]["id"] == first["proposal"]["id"]
    assert repeated["plan"]["id"] == first["plan"]["id"]
    assert "weekvoorstel" in first["proposal"]["public_explanation"].lower()
    assert (
        first["plan"]["proposal"]["public_explanation"]
        == first["proposal"]["public_explanation"]
    )
    assert (
        repeated["proposal"]["public_explanation"]
        == first["proposal"]["public_explanation"]
    )
    serialized = json_normalized = str(first).lower().replace("_", "")
    assert "tss" not in serialized
    assert "plannedtss" not in json_normalized
    assert first["plan"]["available_dates"] == _availability_payload()
    assert first["plan"]["availability_source"] == "explicit"
    assert all(
        "scheduled_date" in workout and "scheduled_at" not in workout
        for workout in first["plan"]["workouts"]
    )


def test_first_plan_at_nominal_recovery_position_uses_private_start_tss(
    planning_client: TestClient,
) -> None:
    response = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers("athlete-b"),
        json={
            "week_start": "2026-08-17",
            "available_dates": ["2026-08-17", "2026-08-19", "2026-08-21"],
            "confirmed_injuries": [],
        },
    )

    assert response.status_code == 201, response.text
    result = cast(dict[str, Any], response.json())
    assert result["plan"]["phase"] == "base"
    assert result["plan"]["target_basis"] == "initial_catalog_baseline"
    assert "tss" not in str(result).casefold()

    app = cast(FastAPI, planning_client.app)
    repository = cast(MemoryPlanningRepository, app.state.planning_repository)
    stored = repository._plans[UUID(result["plan"]["id"])]
    assert stored["_target_tss"] == "102.9"


def test_previous_week_availability_requires_an_explicit_action_and_active_week(
    planning_client: TestClient,
) -> None:
    unavailable = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers("athlete-b"),
        json={"week_start": "2026-08-03", "reuse_previous_week": True},
    )
    assert unavailable.status_code == 409
    assert (
        unavailable.json()["error"]["code"] == "previous_week_availability_unavailable"
    )

    created = _create_proposal(planning_client)
    approved = planning_client.post(
        f"/api/v1/change-proposals/{created['proposal']['id']}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    assert approved.status_code == 200
    copied = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers(),
        json={"week_start": "2026-08-10", "reuse_previous_week": True},
    )

    assert copied.status_code == 201, copied.text
    assert copied.json()["plan"]["availability_source"] == "previous_week"
    assert copied.json()["plan"]["available_dates"] == [
        "2026-08-10",
        "2026-08-12",
        "2026-08-14",
    ]


def test_pending_workout_replacement_is_revision_and_proposal_bound(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    plan = created["plan"]
    workout = plan["workouts"][0]
    alternatives = planning_client.get(
        (
            f"/api/v1/weekly-plans/{plan['id']}/pending-workouts/"
            f"{workout['id']}/alternatives"
        ),
        headers=_headers(),
        params={"expected_revision": plan["revision"]},
    )

    assert alternatives.status_code == 200, alternatives.text
    body = alternatives.json()
    assert body["proposal_id"] == created["proposal"]["id"]
    assert body["can_remove"] is False
    assert body["alternatives"]
    rejected_removal = planning_client.post(
        (
            f"/api/v1/weekly-plans/{plan['id']}/pending-workouts/"
            f"{workout['id']}/edit-proposals"
        ),
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "expected_proposal_id": created["proposal"]["id"],
            "replacement_template_id": None,
        },
    )
    assert rejected_removal.status_code == 409
    replacement = planning_client.post(
        (
            f"/api/v1/weekly-plans/{plan['id']}/pending-workouts/"
            f"{workout['id']}/edit-proposals"
        ),
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "expected_proposal_id": created["proposal"]["id"],
            "replacement_template_id": body["alternatives"][0]["id"],
        },
    )

    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["plan"]["revision"] == plan["revision"] + 1
    assert replacement.json()["proposal"]["id"] != created["proposal"]["id"]
    stale = planning_client.post(
        (
            f"/api/v1/weekly-plans/{plan['id']}/pending-workouts/"
            f"{workout['id']}/edit-proposals"
        ),
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "expected_proposal_id": created["proposal"]["id"],
            "replacement_template_id": body["alternatives"][0]["id"],
        },
    )
    assert stale.status_code in {404, 409}


def test_plan_approval_is_owner_scoped_atomic_and_stale_safe(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    proposal_id = created["proposal"]["id"]
    plan_id = created["plan"]["id"]

    other_athlete = planning_client.post(
        f"/api/v1/change-proposals/{proposal_id}/approve",
        headers=_headers("athlete-b"),
        json={"expected_base_revision": 0},
    )
    stale = planning_client.post(
        f"/api/v1/change-proposals/{proposal_id}/approve",
        headers=_headers(),
        json={"expected_base_revision": 1},
    )
    approved = planning_client.post(
        f"/api/v1/change-proposals/{proposal_id}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    repeated = planning_client.post(
        f"/api/v1/change-proposals/{proposal_id}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    active = planning_client.get(
        f"/api/v1/weekly-plans/{plan_id}",
        headers=_headers(),
    )
    calendar = planning_client.get(
        "/api/v1/calendar",
        headers=_headers(),
        params={
            "from": "2026-08-03",
            "to": "2026-08-10",
        },
    )

    assert other_athlete.status_code == 404
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "proposal_stale"
    assert approved.status_code == 200
    assert approved.json()["state"] == "applied"
    assert repeated.status_code == 200
    assert repeated.json() == approved.json()
    assert active.json()["active_revision"] == 1
    assert active.json()["revision_state"] == "active"
    assert calendar.status_code == 200
    assert len(calendar.json()["workouts"]) == 3
    assert "tss" not in calendar.text.lower()


def test_cross_athlete_plan_read_is_not_disclosed(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)

    response = planning_client.get(
        f"/api/v1/weekly-plans/{created['plan']['id']}",
        headers=_headers("athlete-b"),
    )

    assert response.status_code == 404


def test_direct_calendar_move_applies_new_revision_with_soft_warning(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    proposal_id = created["proposal"]["id"]
    approved = planning_client.post(
        f"/api/v1/change-proposals/{proposal_id}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    assert approved.status_code == 200
    workout_id = created["plan"]["workouts"][0]["id"]

    moved = planning_client.patch(
        f"/api/v1/planned-workouts/{workout_id}",
        headers=_headers(),
        json={
            "expected_revision": 1,
            "scheduled_date": "2026-08-04",
        },
    )
    stale_replay = planning_client.patch(
        f"/api/v1/planned-workouts/{workout_id}",
        headers=_headers(),
        json={
            "expected_revision": 1,
            "scheduled_date": "2026-08-04",
        },
    )

    assert moved.status_code == 200
    assert moved.json()["active_revision"] == 2
    assert moved.json()["revision"] == 2
    assert "outside_confirmed_availability" in {
        warning["code"] for warning in moved.json()["warnings"]
    }
    assert stale_replay.status_code == 409
    assert stale_replay.json()["error"]["code"] == "plan_revision_stale"


def test_rejected_schedule_proposal_keeps_the_active_base_revision(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    approved = planning_client.post(
        f"/api/v1/change-proposals/{created['proposal']['id']}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    assert approved.status_code == 200
    plan_id = created["plan"]["id"]
    selection = [workout["template_id"] for workout in created["plan"]["workouts"]]

    replacement = planning_client.post(
        f"/api/v1/weekly-plans/{plan_id}/schedule-proposals",
        headers=_headers(),
        json={
            "expected_base_revision": 1,
            "available_dates": _availability_payload(),
            "confirmed_injuries": [],
            "selected_template_ids": selection,
        },
    )
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["plan"]["revision_state"] == "pending_approval"
    assert replacement.json()["plan"]["active_revision"] == 1

    rejected = planning_client.post(
        (f"/api/v1/change-proposals/{replacement.json()['proposal']['id']}/reject"),
        headers=_headers(),
    )
    repeated = planning_client.post(
        (f"/api/v1/change-proposals/{replacement.json()['proposal']['id']}/reject"),
        headers=_headers(),
    )

    assert rejected.status_code == 200
    assert rejected.json()["state"] == "rejected"
    assert rejected.json()["active_revision"] == 1
    assert repeated.status_code == 200
    assert repeated.json() == rejected.json()


def test_deck_and_layout_validation_use_server_owned_workout_facts(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    plan = created["plan"]
    plan_id = plan["id"]

    deck = planning_client.get(
        f"/api/v1/weekly-plans/{plan_id}/deck",
        headers=_headers(),
    )
    valid = planning_client.post(
        f"/api/v1/weekly-plans/{plan_id}/validate",
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "workouts": [
                {
                    "workout_id": workout["id"],
                    "scheduled_date": workout["scheduled_date"],
                }
                for workout in plan["workouts"]
            ],
        },
    )
    spoofed = planning_client.post(
        f"/api/v1/weekly-plans/{plan_id}/validate",
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "workouts": [
                {
                    "workout_id": workout["id"],
                    "scheduled_date": workout["scheduled_date"],
                    "discipline": "run",
                    "intensity_bucket": "low",
                }
                for workout in plan["workouts"]
            ],
        },
    )
    incomplete = planning_client.post(
        f"/api/v1/weekly-plans/{plan_id}/validate",
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "workouts": [
                {
                    "workout_id": plan["workouts"][0]["id"],
                    "scheduled_date": plan["workouts"][0]["scheduled_date"],
                }
            ],
        },
    )

    assert deck.status_code == 200
    assert deck.json()["plan_id"] == plan_id
    assert deck.json()["templates"]
    assert "tss" not in deck.text.lower()
    assert valid.status_code == 200
    assert spoofed.status_code == 422
    assert incomplete.status_code == 422


def test_generic_plan_endpoint_rejects_unconfigured_current_field_test_selection(
    planning_client: TestClient,
) -> None:
    field_test_template_id = "56000000-0000-0000-0000-000000000008"

    response = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers(),
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "selected_template_ids": [field_test_template_id],
            "fixed_workout_dates": [
                {
                    "template_id": field_test_template_id,
                    "scheduled_date": "2026-08-03",
                }
            ],
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "template_not_eligible"


def test_confirmed_injury_fails_closed_when_recipient_caps_cannot_fit_catalog(
    planning_client: TestClient,
) -> None:
    response = planning_client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers("athlete-b"),
        json={
            "week_start": "2026-08-03",
            "available_dates": _availability_payload(),
            "confirmed_injuries": ["run"],
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "catalog_capacity_unsatisfied"


def test_new_plan_cannot_reinterpret_legacy_training_history() -> None:
    snapshot = _snapshot(uuid4())
    snapshot["training_history"] = [
        {"discipline": sport, "weekly_minutes": 36} for sport in ("swim", "bike", "run")
    ]
    with pytest.raises(ValueError, match="previous-month training history"):
        PlanningService._onboarding_baseline(snapshot)


@pytest.mark.parametrize("hours", [0, 1, 3, 6, 8, 10, 15])
def test_fresh_calibrated_run_athlete_can_start_october_week(
    hours: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real review fixture includes a pending-RPE calibration activity week."""
    from test_mvp_catalog_coverage import _durable_run_catalog

    from app.modules.planning import service as planning_service
    from app.modules.planning.domain import (
        PlanningTargetBasis,
        WeeklyPlanDraft,
        build_weekly_plan,
    )

    build_plan = build_weekly_plan

    def verify_first_plan(**kwargs: Any) -> WeeklyPlanDraft:
        result = build_plan(**kwargs)
        assert result.target.phase is TrainingPhase.BASE
        assert result.target.basis is PlanningTargetBasis.INITIAL_CATALOG_BASELINE
        assert result.target.target == kwargs["onboarding_baseline"].total
        assert result.workouts
        return result

    monkeypatch.setattr(planning_service, "build_weekly_plan", verify_first_plan)

    async def reviewed_catalog(
        _provider: StaticCatalogProvider,
    ) -> tuple[WorkoutTemplate, ...]:
        return _durable_run_catalog()

    async def calibration_week(
        _repository: MemoryPlanningRepository, athlete_id: UUID, before_week: date
    ) -> tuple[JsonObject, ...]:
        del athlete_id, before_week
        return (
            {
                "week_start": "2026-09-28",
                "phase": "base",
                "target_basis": "realized_baseline",
                "planned_tss": 0,
                "realized_tss": None,
                "planned_high_minutes": 0,
                "planned_total_minutes": 0,
                "realized_high_minutes": None,
                "realized_classified_minutes": None,
                "realized_total_minutes": None,
                "completed_activity_count": 1,
                "sick_week": False,
                "reduced_realized_progression": False,
                "discipline_planned_tss": {},
                "has_prior_approved_plan": False,
            },
        )

    monkeypatch.setattr(StaticCatalogProvider, "fetch_catalog", reviewed_catalog)
    monkeypatch.setattr(
        MemoryPlanningRepository, "fetch_load_history", calibration_week
    )
    owners = {"athlete-a": uuid4()}
    repository = MemoryPlanningRepository(owners)
    snapshot = repository._requests[owners["athlete-a"]]["input_snapshot"]
    snapshot["profile"].update(
        timezone="Europe/Amsterdam",
        date_of_birth="1990-01-01",
        resting_heart_rate_bpm=55,
    )
    snapshot["goal"].update(
        race_type="run",
        race_date="2027-04-04",
        target_date="2027-04-04",
        race_discipline_profile=["run"],
        run_distance_meters=10000,
        total_target_time_seconds=3600,
    )
    snapshot["zones"] = [
        {
            "discipline": "run",
            "fallback_active": False,
            "metric": None,
            "metric_profiles": [{"metric_kind": "run_lthr_bpm", "source_value": "168"}],
        }
    ]
    snapshot["discipline_setups"] = [
        {
            "discipline": "run",
            "setup_route": "calibration_week",
            "guidance_mode": "heart_rate",
            "setup_status": "completed",
            "protocol_id": "start23_week1_run_calibration_v1",
        }
    ]
    for row in snapshot["training_history"]:
        row["previous_month_weekly_minutes"] = (
            hours * 60 if row["discipline"] == "run" else 0
        )
    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier(owners),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=repository,
            planning_catalog_provider=StaticCatalogProvider(),
        )
    ) as client:
        request = {
            "week_start": "2026-10-05",
            "available_dates": ["2026-10-05", "2026-10-07", "2026-10-10"],
            "confirmed_injuries": [],
            "cross_training_opt_ins": [],
        }
        response = client.post(
            "/api/v1/weekly-plans/swipe-drafts", headers=_headers(), json=request
        )
        if hours >= 8:
            # joren-planning-ruleset-3: Mon/Wed/Sat hold three runs at most, which
            # cannot carry 8 h or more of history; the athlete is asked for
            # more dates instead of receiving stacked runs.
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "daily_training_cap_exceeded"
            assert "tss" not in response.text.casefold()
            return
        assert response.status_code == 201, response.text
        draft = response.json()
        assert draft["ruleset_version"] == "joren-planning-ruleset-3"
        assert draft["current_candidate"] is not None
        assert draft["target_workout_count"] > 0
        assert "tss" not in str(draft).casefold()
        assert "planned_load" not in str(draft).casefold()
        retry = client.post(
            "/api/v1/weekly-plans/swipe-drafts", headers=_headers(), json=request
        )
        assert retry.status_code == 201
        assert retry.json()["id"] == draft["id"]


@pytest.mark.parametrize("marker", [None, False, "true", 1])
def test_private_history_cannot_infer_approval_from_load_or_row_existence(
    marker: object,
) -> None:
    from decimal import Decimal

    from app.modules.physiology.models import InternalLoad
    from app.modules.planning.domain import PlanningTargetBasis, resolve_target

    row: JsonObject = {
        "week_start": "2026-09-28",
        "planned_tss": 100,
        "realized_tss": 100,
        "phase": "build",
        "completed_activity_count": 1,
    }
    if marker is not None:
        row["has_prior_approved_plan"] = marker
    samples = PlanningService._load_samples((row,))
    assert not samples[0].has_prior_approved_plan
    target = resolve_target(
        week_start=date(2026, 10, 5),
        race_date=date(2027, 4, 4),
        prior_loads=samples,
        initial_catalog_load=InternalLoad(Decimal("194.1")),
    )
    assert target.phase is TrainingPhase.BASE
    assert target.basis is PlanningTargetBasis.INITIAL_CATALOG_BASELINE


# Week-boundary spacing (BR-006). Week A is 2026-08-03..09, week B 2026-08-10..16.
_WEEK_A = date(2026, 8, 3)
_WEEK_B = date(2026, 8, 10)
_REQUIRED_DAYS = {Discipline.RUN: 3, Discipline.BIKE: 2, Discipline.SWIM: 2}


@pytest.fixture
def boundary_planning() -> Iterator[tuple[TestClient, MemoryPlanningRepository]]:
    owners = {"athlete-a": uuid4(), "athlete-b": uuid4()}
    repository = MemoryPlanningRepository(owners)
    with TestClient(
        create_app(
            Settings(environment="test"),
            access_token_verifier=PlanningTokenVerifier(owners),
            onboarding_repository=ZoneRejectStub(),  # type: ignore[arg-type]
            planning_repository=repository,
            planning_catalog_provider=StaticCatalogProvider(),
        )
    ) as client:
        yield client, repository


def _high_session_row(discipline: Discipline, scheduled: date) -> JsonObject:
    from app.modules.physiology.models import IntensityBucket

    template = next(
        item
        for item in CURRENT_CATALOG
        if item.discipline is discipline
        and item.intensity_bucket is IntensityBucket.HIGH
        and not item.explicit_scheduling_only
    )
    return {
        "id": str(uuid4()),
        "template_id": str(template.id),
        "template_key": str(template.template_key),
        "template_version": template.version,
        "discipline": template.discipline.value,
        "name": template.name,
        "description": template.description,
        "duration_minutes": str(template.duration_minutes),
        "distance_meters": template.distance_meters,
        "intensity_bucket": template.intensity_bucket.value,
        "expected_rpe_min": template.expected_rpe_min,
        "expected_rpe_max": template.expected_rpe_max,
        "segments": MemoryPlanningRepository._segments(template),
        "scheduled_date": scheduled.isoformat(),
        "source": "auto_planned",
        "status": "scheduled",
        "warnings": [],
    }


def _week_with_session(
    client: TestClient,
    repository: MemoryPlanningRepository,
    week_start: date,
    discipline: Discipline,
    scheduled: date,
) -> JsonObject:
    """Create a pending plan for one week and reduce it to one high session."""
    response = client.post(
        "/api/v1/weekly-plans/proposals",
        headers=_headers(),
        json={
            "week_start": week_start.isoformat(),
            "available_dates": [
                (week_start + timedelta(days=offset)).isoformat()
                for offset in (0, 2, 4)
            ],
            "confirmed_injuries": [],
        },
    )
    assert response.status_code == 201, response.text
    plan = repository._plans[UUID(response.json()["plan"]["id"])]
    plan["workouts"] = [_high_session_row(discipline, scheduled)]
    return plan


def _approve(client: TestClient, plan: JsonObject) -> Any:
    return client.post(
        f"/api/v1/change-proposals/{plan['proposal']['id']}/approve",
        headers=_headers(),
        json={"expected_base_revision": plan["active_revision"] or 0},
    )


def _validate(client: TestClient, plan: JsonObject, scheduled: date) -> Any:
    return client.post(
        f"/api/v1/weekly-plans/{plan['id']}/validate",
        headers=_headers(),
        json={
            "expected_revision": plan["revision"],
            "workouts": [
                {
                    "workout_id": plan["workouts"][0]["id"],
                    "scheduled_date": str(scheduled),
                }
            ],
        },
    )


@pytest.mark.parametrize("discipline", list(Discipline))
def test_layout_validation_compares_sunday_and_monday_across_weeks(
    boundary_planning: tuple[TestClient, MemoryPlanningRepository],
    discipline: Discipline,
) -> None:
    client, repository = boundary_planning
    sunday, monday = _WEEK_B - timedelta(days=1), _WEEK_B
    allowed = sunday + timedelta(days=_REQUIRED_DAYS[discipline])
    week_a = _week_with_session(client, repository, _WEEK_A, discipline, sunday)
    week_b = _week_with_session(client, repository, _WEEK_B, discipline, monday)
    assert _approve(client, week_a).status_code == 200

    # Previous Sunday is approved: Monday is too close, the threshold day is not.
    too_close = _validate(client, week_b, monday)
    assert too_close.status_code == 409
    assert too_close.json()["error"]["code"] == "anti_stack_violation"
    assert _validate(client, week_b, allowed).status_code == 200

    # Next Monday is approved: this week's Sunday is now the one too close.
    week_b["workouts"][0]["scheduled_date"] = allowed.isoformat()
    assert _approve(client, week_b).status_code == 200
    week_b["workouts"][0]["scheduled_date"] = monday.isoformat()
    from_sunday = _validate(client, week_a, sunday)
    assert from_sunday.status_code == 409
    assert from_sunday.json()["error"]["code"] == "anti_stack_violation"


def test_calendar_move_counts_the_next_weeks_approved_session(
    boundary_planning: tuple[TestClient, MemoryPlanningRepository],
) -> None:
    client, repository = boundary_planning
    week_a = _week_with_session(
        client, repository, _WEEK_A, Discipline.RUN, _WEEK_A + timedelta(days=3)
    )
    week_b = _week_with_session(client, repository, _WEEK_B, Discipline.RUN, _WEEK_B)
    assert _approve(client, week_a).status_code == 200
    assert _approve(client, week_b).status_code == 200
    run_id = week_a["workouts"][0]["id"]

    def move(scheduled: date) -> Any:
        return client.patch(
            f"/api/v1/planned-workouts/{run_id}",
            headers=_headers(),
            json={"expected_revision": 1, "scheduled_date": scheduled.isoformat()},
        )

    sunday = move(_WEEK_B - timedelta(days=1))
    assert sunday.status_code == 409
    assert sunday.json()["error"]["code"] == "anti_stack_violation"
    # Friday noon to Monday noon is exactly the 72-hour run threshold.
    friday = move(_WEEK_B - timedelta(days=3))
    assert friday.status_code == 200, friday.text


def test_approval_rechecks_spacing_against_the_adjacent_approved_week(
    boundary_planning: tuple[TestClient, MemoryPlanningRepository],
) -> None:
    client, repository = boundary_planning
    week_a = _week_with_session(
        client, repository, _WEEK_A, Discipline.RUN, _WEEK_B - timedelta(days=1)
    )
    week_b = _week_with_session(client, repository, _WEEK_B, Discipline.RUN, _WEEK_B)
    assert _approve(client, week_a).status_code == 200

    refused = _approve(client, week_b)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "anti_stack_violation"
    proposal = client.get(
        f"/api/v1/change-proposals/{week_b['proposal']['id']}",
        headers=_headers(),
    )
    assert proposal.json()["state"] == "pending"
    assert week_b["active_revision"] is None


def test_plan_proposal_read_returns_its_exact_revision_to_the_owner_only(
    boundary_planning: tuple[TestClient, MemoryPlanningRepository],
) -> None:
    client, repository = boundary_planning
    created = _create_proposal(client)
    service = PlanningService(
        repository,
        StaticCatalogProvider(),
        cast(Any, None),
    )
    proposal_id = UUID(created["proposal"]["id"])

    read = asyncio.run(service.get_plan_proposal("athlete-a", proposal_id))

    assert str(read.proposal.id) == created["proposal"]["id"]
    assert str(read.plan.id) == created["plan"]["id"]
    assert read.plan.revision == created["plan"]["revision"]
    with pytest.raises(PlanningRepositoryNotFoundError):
        asyncio.run(service.get_plan_proposal("athlete-b", proposal_id))


def test_move_preview_shows_the_availability_warning_the_move_records(
    planning_client: TestClient,
) -> None:
    created = _create_proposal(planning_client)
    approved = planning_client.post(
        f"/api/v1/change-proposals/{created['proposal']['id']}/approve",
        headers=_headers(),
        json={"expected_base_revision": 0},
    )
    assert approved.status_code == 200
    plan = created["plan"]
    moved = plan["workouts"][0]
    unavailable = "2026-08-04"
    assert unavailable not in _availability_payload()

    def preview(scheduled: str) -> Any:
        return planning_client.post(
            f"/api/v1/weekly-plans/{plan['id']}/validate",
            headers=_headers(),
            json={
                "expected_revision": 1,
                "workouts": [
                    {
                        "workout_id": workout["id"],
                        "scheduled_date": (
                            scheduled
                            if workout["id"] == moved["id"]
                            else workout["scheduled_date"]
                        ),
                    }
                    for workout in plan["workouts"]
                ],
            },
        )

    unchanged = preview(moved["scheduled_date"])
    outside = preview(unavailable)
    committed = planning_client.patch(
        f"/api/v1/planned-workouts/{moved['id']}",
        headers=_headers(),
        json={"expected_revision": 1, "scheduled_date": unavailable},
    )

    assert unchanged.status_code == 200
    assert unchanged.json()["warnings"] == []
    assert outside.status_code == 200, outside.text
    assert outside.json()["valid_for_generated_schedule"] is False
    preview_codes = [warning["code"] for warning in outside.json()["warnings"]]
    assert preview_codes == ["outside_confirmed_availability"]
    assert committed.status_code == 200
    assert [warning["code"] for warning in committed.json()["warnings"]] == (
        preview_codes
    )
