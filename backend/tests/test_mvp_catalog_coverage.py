"""Run history matrix against the reviewed, occurrence-capable source catalog."""

import json
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.physiology.joren import starting_baseline
from app.modules.physiology.models import (
    Discipline,
    IntensityBucket,
    InternalLoad,
    TrainingZone,
)
from app.modules.planning.domain import (
    PlanLoadSample,
    PlanningConstraintError,
    WeeklyPlanDraft,
    ZoneCapability,
    build_weekly_plan,
    eligible_workouts,
)
from app.modules.planning.service import PlanningService
from app.modules.planning.swipe import (
    SwipeDecisionKind,
    SwipeSelectionState,
    apply_swipe_decision,
)
from app.modules.workouts.catalog import (
    CURRENT_CATALOG,
    TrainingPhase,
    WorkoutTemplate,
    ZoneRequirement,
    active_catalog,
    require_planned_load,
)
from app.modules.workouts.repository import parse_planning_catalog

_WEEK_START = date(2026, 8, 3)
_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "20260903074359_add_source_catalog_training_options.sql"
)


def _durable_run_catalog() -> tuple[WorkoutTemplate, ...]:
    """Project immutable source version 2 as installed by the forward migration."""
    sql = _MIGRATION.read_text(encoding="utf-8")
    match = re.search(r"\$catalog\$(.*?)\$catalog\$::jsonb", sql, re.DOTALL)
    assert match is not None
    source_rows = json.loads(match.group(1))
    assert isinstance(source_rows, list)
    rows: list[dict[str, Any]] = []
    for source in source_rows:
        if source["discipline"] != "run":
            continue
        rows.append(
            {
                **source,
                "fallback_compatibility": "compatible",
                "explicit_scheduling_only": False,
                "athlete_selection_only": False,
                "version": 2,
                "source_catalog": "start23-v0.1",
                "training_phases": (
                    ["build"]
                    if any(
                        segment.get("zone_number", 0) > 2
                        for segment in source["segments"]
                    )
                    else ["base", "build", "recovery", "taper"]
                ),
                "zone_requirements": [],
                "segments": [
                    {**segment, "is_swim_technique": False}
                    for segment in source["segments"]
                ],
            }
        )
    return active_catalog((*CURRENT_CATALOG, *parse_planning_catalog(tuple(rows))))


def _run_capability(mode: str) -> ZoneCapability:
    if mode == "calibration_pending":
        return ZoneCapability(
            frozenset(),
            protocol_ids=frozenset({"start23_week1_run_calibration_v1"}),
            rpe_guided=True,
        )
    return ZoneCapability(frozenset({ZoneRequirement.HEART_RATE}))


@pytest.mark.parametrize(
    "mode", ["approved_calibration", "known_values", "calibration_pending"]
)
def test_reviewed_source_run_catalog_enters_normal_deck(mode: str) -> None:
    catalog = _durable_run_catalog()
    source = tuple(template for template in catalog if template.source_catalog)
    deck = eligible_workouts(
        catalog=catalog,
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability(mode)},
    )
    automatic = tuple(
        template for template in deck if not template.explicit_scheduling_only
    )

    assert len(source) == 50
    assert all(not template.athlete_selection_only for template in source)
    assert len(deck) > 1
    assert len(automatic) == len(deck)
    assert all(
        segment.zone_target is None or segment.zone_target <= 2
        for template in deck
        for segment in template.segments
    )
    if mode == "calibration_pending":
        assert all(
            segment.zone_target is None
            for template in deck
            for segment in template.segments
        )


def test_descriptive_source_event_labels_do_not_restrict_run_deck() -> None:
    deck = eligible_workouts(
        catalog=_durable_run_catalog(),
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability("known_values")},
    )
    descriptions = " ".join(template.description for template in deck)
    assert all(label in descriptions for label in ("Fitheid", "Halve", "Volledige"))


@pytest.mark.parametrize(
    ("hours", "private_target"),
    [
        ("0", "45.0"),
        ("1", "64.7"),
        ("3", "194.1"),
        ("6", "388.1"),
        ("8", "517.5"),
        ("10", "646.9"),
        ("15", "970.3"),
    ],
)
@pytest.mark.parametrize(
    "mode", ["approved_calibration", "known_values", "calibration_pending"]
)
def test_marathon_history_matrix_uses_reviewed_catalog_and_bounded_repeats(
    hours: str, private_target: str, mode: str
) -> None:
    baseline = starting_baseline({Discipline.RUN: Decimal(hours) * Decimal(60)})
    assert baseline.total.value == Decimal(private_target)
    catalog = _durable_run_catalog()
    deck = eligible_workouts(
        catalog=catalog,
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability(mode)},
    )
    assert len(deck) == 21
    assert any(template.source_catalog for template in deck)

    kwargs: dict[str, Any] = dict(
        week_start=_WEEK_START,
        timezone_name="Europe/Amsterdam",
        race_date=date(2026, 12, 6),
        catalog=catalog,
        prior_loads=(),
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability(mode)},
        available_dates=tuple(
            _WEEK_START + timedelta(days=offset) for offset in (0, 2, 5)
        ),
        onboarding_baseline=baseline,
    )
    if Decimal(hours) >= 8:
        # joren-planning-ruleset-3: three dates hold three runs at most.
        with pytest.raises(PlanningConstraintError) as error:
            build_weekly_plan(**kwargs)
        assert error.value.code == "daily_training_cap_exceeded"
        return
    draft = build_weekly_plan(**kwargs)
    assert len({workout.scheduled_date for workout in draft.workouts}) == len(
        draft.workouts
    )
    assert draft.target.target == baseline.total
    assert 1 <= len(draft.workouts) <= 24
    assert abs(baseline.total.value - draft.planned_load.value) < min(
        template.internal_planned_load.value
        for template in deck
        if template.internal_planned_load is not None
        and not template.explicit_scheduling_only
    )
    if Decimal(hours) >= 6:
        assert len(draft.workouts) > len(
            {workout.snapshot.template_id for workout in draft.workouts}
        )


@pytest.mark.parametrize("hours", ["0", "1", "3", "6", "8", "10", "15"])
def test_october_monday_wednesday_saturday_supports_run_history(hours: str) -> None:
    week_start = date(2026, 10, 5)
    available_dates = tuple(week_start + timedelta(days=offset) for offset in (0, 2, 5))
    values: dict[str, Any] = dict(
        week_start=week_start,
        timezone_name="Europe/Amsterdam",
        race_date=date(2027, 4, 4),
        catalog=_durable_run_catalog(),
        prior_loads=(),
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability("approved_calibration")},
        available_dates=available_dates,
        onboarding_baseline=starting_baseline(
            {Discipline.RUN: Decimal(hours) * Decimal(60)}
        ),
    )
    # Superseded 2026-11-30 (joren-planning-ruleset-3): runs no longer stack on
    # a date. Three dates hold at most three runs; beyond that the week asks
    # for more dates instead of consolidating.
    if Decimal(hours) >= 8:
        with pytest.raises(PlanningConstraintError) as error:
            build_weekly_plan(**values)
        assert error.value.code == "daily_training_cap_exceeded"
        return
    draft = build_weekly_plan(**values)
    assert draft.workouts
    dates = [workout.scheduled_date for workout in draft.workouts]
    assert set(dates) <= set(available_dates)
    assert len(set(dates)) == len(dates)


@pytest.mark.parametrize(
    ("hours", "expected_count"),
    # Superseded 2026-11-30 (joren-planning-ruleset-3): seven dates hold at most
    # seven runs, so the high-history counts (previously 9, 10, 8 and 11) now
    # fit one run per date, and 15 h no longer fits the week at all.
    [("0", 2), ("1", 1), ("3", 2), ("6", 4), ("8", 7), ("10", 7), ("15", None)],
)
def test_complete_run_swipes_place_distinct_occurrences_and_submit_payload(
    hours: str, expected_count: int | None
) -> None:
    baseline = starting_baseline({Discipline.RUN: Decimal(hours) * Decimal(60)})
    catalog = _durable_run_catalog()
    available = tuple(_WEEK_START + timedelta(days=offset) for offset in range(7))

    def build_selected(
        template_ids: tuple[UUID, ...] | None = None,
        occurrence_ids: tuple[UUID, ...] | None = None,
    ) -> WeeklyPlanDraft:
        return build_weekly_plan(
            week_start=_WEEK_START,
            timezone_name="Europe/Amsterdam",
            race_date=date(2026, 12, 6),
            catalog=catalog,
            prior_loads=(),
            goal_disciplines=frozenset({Discipline.RUN}),
            confirmed_injuries=frozenset(),
            zone_capabilities={Discipline.RUN: _run_capability("known_values")},
            available_dates=available,
            onboarding_baseline=baseline,
            selected_template_ids=template_ids,
            selected_occurrence_ids=occurrence_ids,
        )

    if expected_count is None:
        with pytest.raises(PlanningConstraintError) as error:
            build_selected()
        assert error.value.code == "daily_training_cap_exceeded"
        return
    automatic = build_selected()
    assert len(automatic.workouts) == expected_count

    selection = SwipeSelectionState()
    for workout in automatic.workouts:
        occurrence_id = uuid4()
        selection = apply_swipe_decision(
            selection,
            action=SwipeDecisionKind.ACCEPT,
            current_template_id=workout.snapshot.template_id,
            expected_template_id=workout.snapshot.template_id,
            current_occurrence_id=occurrence_id,
            expected_occurrence_id=occurrence_id,
            target_workout_count=expected_count,
        )
    assert len(selection.accepted_template_ids) == expected_count
    assert len(set(selection.accepted_occurrence_ids)) == expected_count

    placed = build_selected(
        selection.accepted_template_ids, selection.accepted_occurrence_ids
    )
    assert len(placed.workouts) == expected_count
    assert {workout.occurrence_id for workout in placed.workouts} == set(
        selection.accepted_occurrence_ids
    )
    placed_dates = [workout.scheduled_date for workout in placed.workouts]
    assert set(placed_dates) <= set(available)
    assert len(set(placed_dates)) == len(placed_dates)
    payload = PlanningService._proposal_payload(
        request_id=uuid4(),
        input_fingerprint="a" * 32,
        generation_fingerprint="b" * 64,
        plan_id=None,
        expected_base_revision=0,
        week_start=_WEEK_START,
        timezone_name="Europe/Amsterdam",
        available_dates=available,
        availability_source="athlete_selected",
        injuries=frozenset(),
        low_only_disciplines=frozenset(),
        goal_disciplines=frozenset({Discipline.RUN}),
        draft=placed,
        workout_source="generated",
    )
    rows = payload["workouts"]
    assert isinstance(rows, list)
    assert len(rows) == expected_count
    assert {row["occurrence_id"] for row in rows} == {
        str(occurrence_id) for occurrence_id in selection.accepted_occurrence_ids
    }
    if hours in {"6", "8", "10", "15"}:
        assert len({row["template_id"] for row in rows}) < len(rows)


def test_eight_hour_run_has_independent_exact_repeat_safe_witness() -> None:
    """A catalog witness protects the 8 h gap independently of selector search."""
    deck = eligible_workouts(
        catalog=_durable_run_catalog(),
        phase=TrainingPhase.BASE,
        goal_disciplines=frozenset({Discipline.RUN}),
        confirmed_injuries=frozenset(),
        zone_capabilities={Discipline.RUN: _run_capability("known_values")},
    )
    loads = {
        template.internal_planned_load.value
        for template in deck
        if template.internal_planned_load is not None
        and not template.explicit_scheduling_only
    }
    witness = (
        (Decimal("36.30"), 5),
        (Decimal("60"), 1),
        (Decimal("64"), 2),
        (Decimal("130"), 1),
        (Decimal("18"), 1),
    )
    assert len(deck) == 21
    assert all(load in loads for load, _ in witness)
    assert sum(count for _, count in witness) == 10 <= 24
    assert sum((load * count for load, count in witness), Decimal(0)) == Decimal(
        "517.5"
    )


@pytest.mark.parametrize(
    "minutes",
    [
        {Discipline.BIKE: Decimal(180)},
        {Discipline.BIKE: Decimal(180), Discipline.RUN: Decimal(120)},
        {
            Discipline.SWIM: Decimal(60),
            Discipline.BIKE: Decimal(180),
            Discipline.RUN: Decimal(120),
        },
    ],
)
def test_other_ordinary_goal_compositions_use_bounded_repeats(
    minutes: dict[Discipline, Decimal],
) -> None:
    capabilities = {
        Discipline.SWIM: ZoneCapability(frozenset({ZoneRequirement.PACE})),
        Discipline.BIKE: ZoneCapability(frozenset({ZoneRequirement.POWER})),
        Discipline.RUN: ZoneCapability(frozenset({ZoneRequirement.HEART_RATE})),
    }
    draft = build_weekly_plan(
        week_start=_WEEK_START,
        timezone_name="Europe/Amsterdam",
        race_date=date(2026, 12, 6),
        catalog=active_catalog(),
        prior_loads=(),
        goal_disciplines=frozenset(minutes),
        confirmed_injuries=frozenset(),
        zone_capabilities=capabilities,
        # joren-planning-ruleset-3: one workout per sport per date.
        available_dates=tuple(_WEEK_START + timedelta(days=day) for day in range(7)),
        onboarding_baseline=starting_baseline(minutes),
    )
    assert {workout.discipline for workout in draft.workouts} == set(minutes)
    assert len(draft.workouts) <= 24
    assert abs(draft.target.target.value - draft.planned_load.value) < Decimal("36.3")


def test_race_anchored_build_block_progresses_and_releases_z5_in_week_four() -> None:
    catalog = _durable_run_catalog()
    starts = (
        date(2026, 7, 20),
        date(2026, 7, 27),
        date(2026, 8, 3),
        date(2026, 8, 10),
    )
    history = [
        PlanLoadSample(
            has_prior_approved_plan=True,
            week_start=starts[0] - timedelta(days=7),
            load=InternalLoad(Decimal("300")),
            realized_load=InternalLoad(Decimal("300")),
            phase=TrainingPhase.BUILD,
        )
    ]
    targets: list[Decimal] = []
    for expected_build_week, week_start in enumerate(starts, start=1):
        draft = build_weekly_plan(
            week_start=week_start,
            timezone_name="Europe/Amsterdam",
            race_date=date(2026, 12, 6),
            catalog=catalog,
            prior_loads=tuple(history),
            goal_disciplines=frozenset({Discipline.RUN}),
            confirmed_injuries=frozenset(),
            zone_capabilities={Discipline.RUN: _run_capability("known_values")},
            # joren-planning-ruleset-3: one run per date, so the progressing
            # build targets need more than three dates.
            available_dates=tuple(week_start + timedelta(days=day) for day in range(7)),
        )
        assert draft.target.phase is TrainingPhase.BUILD
        assert draft.target.build_week == expected_build_week
        target = draft.target.target.value
        targets.append(target)
        high_load = sum(
            (
                require_planned_load(workout.snapshot).value
                for workout in draft.workouts
                if workout.snapshot.intensity_bucket is IntensityBucket.HIGH
            ),
            Decimal(0),
        )
        nominal_high = target * draft.target.desired_high_fraction.value
        assert high_load <= nominal_high
        has_z5 = any(
            segment.zone_target is TrainingZone.ZONE_5
            for workout in draft.workouts
            for segment in workout.snapshot.segments
        )
        if expected_build_week < 4:
            assert nominal_high * Decimal("0.70") <= high_load
            assert high_load <= nominal_high * Decimal("0.90")
            assert not has_z5
        else:
            assert has_z5
        history.append(
            PlanLoadSample(
                has_prior_approved_plan=True,
                week_start=week_start,
                load=draft.target.target,
                realized_load=draft.target.target,
                phase=TrainingPhase.BUILD,
            )
        )
    assert targets == sorted(targets)
    assert len(set(targets)) == 4
