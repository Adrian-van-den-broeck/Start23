"""joren-planning-ruleset-3 daily placement caps (owner decision 2026-11-30).

A date holds at most two workouts and at most one workout per sport. There is
no weekly cap and a template may still repeat.
"""

from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.modules.physiology.models import Discipline, IntensityBucket
from app.modules.physiology.specification import (
    JOREN_PLANNING_RULESET_V2,
    JOREN_PLANNING_RULESET_V3,
)
from app.modules.planning.domain import (
    MAX_WORKOUTS_PER_DATE,
    MAX_WORKOUTS_PER_SPORT_PER_DATE,
    PlanningConstraintError,
    SelectedWorkout,
    ZoneCapability,
    build_weekly_plan,
    schedule_workouts,
)
from app.modules.workouts.catalog import (
    REVIEWED_CATALOG,
    WorkoutTemplate,
    ZoneRequirement,
    active_catalog,
    snapshot_template,
)

_WEEK_START = date(2026, 8, 3)
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _low(discipline: Discipline) -> WorkoutTemplate:
    return next(
        template
        for template in active_catalog(REVIEWED_CATALOG)
        if template.discipline is discipline
        and template.intensity_bucket is IntensityBucket.LOW
        and not template.explicit_scheduling_only
        and not template.athlete_selection_only
    )


def _occurrences(*disciplines: Discipline) -> tuple[SelectedWorkout, ...]:
    # Distinct occurrences of the same low template, like repeated swipe cards.
    return tuple(
        SelectedWorkout(discipline, snapshot_template(_low(discipline)), uuid4())
        for discipline in disciplines
    )


def _assert_within_caps(dates: list[tuple[date, Discipline]]) -> None:
    per_date = Counter(day for day, _ in dates)
    per_sport = Counter(dates)
    assert max(per_date.values()) <= MAX_WORKOUTS_PER_DATE
    assert max(per_sport.values()) <= MAX_WORKOUTS_PER_SPORT_PER_DATE


def test_ruleset_3_records_the_owner_decision_and_keeps_ruleset_2() -> None:
    assert JOREN_PLANNING_RULESET_V3.version.value == "joren-planning-ruleset-3"
    assert JOREN_PLANNING_RULESET_V2.version.value == "joren-planning-ruleset-2"
    assert (
        JOREN_PLANNING_RULESET_V3.approved_rules
        == JOREN_PLANNING_RULESET_V2.approved_rules
    )
    for reference in (
        *JOREN_PLANNING_RULESET_V3.evidence_references,
        *JOREN_PLANNING_RULESET_V3.test_references,
    ):
        assert (_REPO_ROOT / reference).is_file(), reference
    assert MAX_WORKOUTS_PER_DATE == 2
    assert MAX_WORKOUTS_PER_SPORT_PER_DATE == 1


def test_auto_placement_puts_one_run_per_date() -> None:
    dates = (_WEEK_START, _WEEK_START + timedelta(days=2), _WEEK_START + timedelta(5))
    scheduled = schedule_workouts(
        selected=_occurrences(Discipline.RUN, Discipline.RUN, Discipline.RUN),
        available_dates=dates,
        week_start=_WEEK_START,
        timezone_name="Europe/Amsterdam",
    )
    assert sorted(item.scheduled_date for item in scheduled) == list(dates)


def test_auto_placement_pairs_different_sports_on_a_shared_date() -> None:
    dates = (_WEEK_START, _WEEK_START + timedelta(days=3))
    scheduled = schedule_workouts(
        selected=_occurrences(
            Discipline.RUN, Discipline.RUN, Discipline.BIKE, Discipline.BIKE
        ),
        available_dates=dates,
        week_start=_WEEK_START,
        timezone_name="Europe/Amsterdam",
    )
    placed = [(item.scheduled_date, item.discipline) for item in scheduled]
    _assert_within_caps(placed)
    assert Counter(day for day, _ in placed) == {dates[0]: 2, dates[1]: 2}


@pytest.mark.parametrize(
    "disciplines",
    [
        # Two runs need two dates.
        (Discipline.RUN, Discipline.RUN),
        # Three workouts exceed two per date even across sports.
        (Discipline.RUN, Discipline.BIKE, Discipline.SWIM),
    ],
)
def test_auto_placement_rejects_more_than_the_dates_can_hold(
    disciplines: tuple[Discipline, ...],
) -> None:
    with pytest.raises(PlanningConstraintError) as error:
        schedule_workouts(
            selected=_occurrences(*disciplines),
            available_dates=(_WEEK_START,),
            week_start=_WEEK_START,
            timezone_name="UTC",
        )
    assert error.value.code == "daily_training_cap_exceeded"


def test_manual_placement_rejects_two_runs_on_one_date() -> None:
    selected = _occurrences(Discipline.RUN, Discipline.RUN)
    dates = (_WEEK_START, _WEEK_START + timedelta(days=2))
    with pytest.raises(PlanningConstraintError) as error:
        schedule_workouts(
            selected=selected,
            available_dates=dates,
            week_start=_WEEK_START,
            timezone_name="UTC",
            fixed_occurrence_dates={
                workout.occurrence_id: dates[0]
                for workout in selected
                if workout.occurrence_id is not None
            },
        )
    assert error.value.code == "daily_training_cap_exceeded"


def test_manual_placement_rejects_a_third_workout_on_one_date() -> None:
    selected = _occurrences(Discipline.RUN, Discipline.BIKE, Discipline.SWIM)
    dates = (_WEEK_START, _WEEK_START + timedelta(days=2))
    with pytest.raises(PlanningConstraintError) as error:
        schedule_workouts(
            selected=selected,
            available_dates=dates,
            week_start=_WEEK_START,
            timezone_name="UTC",
            fixed_occurrence_dates={
                workout.occurrence_id: dates[0]
                for workout in selected
                if workout.occurrence_id is not None
            },
        )
    assert error.value.code == "daily_training_cap_exceeded"


def test_manual_placement_allows_two_sports_on_one_date() -> None:
    selected = _occurrences(Discipline.RUN, Discipline.BIKE)
    dates = (_WEEK_START, _WEEK_START + timedelta(days=2))
    scheduled = schedule_workouts(
        selected=selected,
        available_dates=dates,
        week_start=_WEEK_START,
        timezone_name="UTC",
        fixed_occurrence_dates={
            workout.occurrence_id: dates[0]
            for workout in selected
            if workout.occurrence_id is not None
        },
    )
    assert {item.scheduled_date for item in scheduled} == {dates[0]}


def test_repeated_template_stays_allowed_on_separate_dates() -> None:
    run = _low(Discipline.RUN)
    copies = tuple(
        SelectedWorkout(Discipline.RUN, snapshot_template(template), uuid4())
        for template in (run, replace(run), replace(run))
    )
    dates = tuple(_WEEK_START + timedelta(days=offset) for offset in (0, 2, 4))
    scheduled = schedule_workouts(
        selected=copies,
        available_dates=dates,
        week_start=_WEEK_START,
        timezone_name="UTC",
    )
    assert {item.snapshot.template_id for item in scheduled} == {run.id}
    assert sorted(item.scheduled_date for item in scheduled) == list(dates)


def test_three_sports_on_one_available_date_fail_closed_with_the_cap_code() -> None:
    with pytest.raises(PlanningConstraintError) as error:
        build_weekly_plan(
            week_start=_WEEK_START,
            timezone_name="UTC",
            race_date=date(2026, 12, 6),
            catalog=active_catalog(REVIEWED_CATALOG),
            prior_loads=(),
            goal_disciplines=frozenset(Discipline),
            confirmed_injuries=frozenset(),
            zone_capabilities={
                Discipline.SWIM: ZoneCapability(frozenset({ZoneRequirement.PACE})),
                Discipline.BIKE: ZoneCapability(
                    frozenset({ZoneRequirement.HEART_RATE})
                ),
                Discipline.RUN: ZoneCapability(frozenset({ZoneRequirement.HEART_RATE})),
            },
            available_dates=(_WEEK_START,),
        )
    assert error.value.code == "daily_training_cap_exceeded"
