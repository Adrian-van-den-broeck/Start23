from dataclasses import replace
from decimal import Decimal

import pytest

from app.modules.physiology.models import Discipline, TrainingZone
from app.modules.physiology.two_anchor import (
    VERSION,
    ZONE_2_SPAN_BPM,
    anchors_are_usable,
    threshold_warnings,
    two_anchor_zones,
)
from app.modules.physiology.zones import (
    CalculatedZoneBoundary,
    ZoneMetric,
    ZoneMetricKind,
    calculate_two_anchor_zone_profile,
    calculate_zone_profile,
    classify_calculated_zone_value,
    validate_calculated_zone_profile,
)


def _bounds(zone_2_upper: int, lthr: int) -> list[tuple[int, int | None, int | None]]:
    return [
        (zone.zone, zone.lower, zone.upper)
        for zone in two_anchor_zones(zone_2_upper=zone_2_upper, lthr=lthr)
    ]


def test_version_and_zone_2_span_are_explicit() -> None:
    assert VERSION.value == "start23-two-anchor-hr-zones-1"
    assert ZONE_2_SPAN_BPM == 15


def test_owner_sketch_example() -> None:
    assert _bounds(145, 180) == [
        (1, None, 129),
        (2, 130, 145),
        (3, 146, 162),
        (4, 163, 180),
        (5, 181, None),
    ]


def test_midpoint_rounds_down_so_zone_4_starts_above_it() -> None:
    # (145 + 181) / 2 = 163 exactly; (145 + 180) / 2 = 162.5 rounds down.
    assert _bounds(145, 181)[2:4] == [(3, 146, 163), (4, 164, 181)]


def test_every_whole_bpm_has_exactly_one_zone() -> None:
    zones = two_anchor_zones(zone_2_upper=150, lthr=176)
    for value in range(60, 220):
        assert sum(zone.contains(value) for zone in zones) == 1


@pytest.mark.parametrize(
    ("zone_2_upper", "lthr", "usable"),
    [(145, 147, True), (145, 146, False), (145, 145, False), (145, 120, False)],
)
def test_anchors_need_room_for_zones_3_and_4(
    zone_2_upper: int, lthr: int, usable: bool
) -> None:
    assert anchors_are_usable(zone_2_upper=zone_2_upper, lthr=lthr) is usable


@pytest.mark.parametrize("bad", [0, -1, True, 145.0])
def test_anchors_must_be_positive_whole_bpm(bad: object) -> None:
    with pytest.raises(ValueError):
        two_anchor_zones(zone_2_upper=bad, lthr=180)  # type: ignore[arg-type]


def test_low_threshold_warning_matches_phase_13_review_rule() -> None:
    assert threshold_warnings(139) == ("calculated_threshold_unusually_low",)
    assert threshold_warnings(140) == ()


def test_profile_validates_and_classifies_with_inclusive_bounds() -> None:
    metric = ZoneMetric(Discipline.RUN, ZoneMetricKind.RUN_LTHR_BPM, Decimal(180))
    profile = calculate_two_anchor_zone_profile(metric, zone_2_upper=145)

    validate_calculated_zone_profile(profile)
    assert profile.zone_model_version == VERSION
    for value, zone in ((129, 1), (130, 2), (145, 2), (162, 3), (180, 4), (181, 5)):
        assert classify_calculated_zone_value(
            profile=profile, value=Decimal(value)
        ).zone is TrainingZone(zone)


def test_tampered_profile_is_rejected() -> None:
    metric = ZoneMetric(
        Discipline.BIKE, ZoneMetricKind.BIKE_THRESHOLD_HEART_RATE_BPM, Decimal(170)
    )
    profile = calculate_two_anchor_zone_profile(metric, zone_2_upper=140)
    tampered = replace(
        profile,
        boundaries=(
            *profile.boundaries[:3],
            CalculatedZoneBoundary(TrainingZone.ZONE_4, Decimal(160), Decimal(170)),
            profile.boundaries[4],
        ),
    )

    with pytest.raises(ValueError, match="versioned anchors"):
        validate_calculated_zone_profile(tampered)


def test_two_anchor_model_needs_its_explicit_zone_2_anchor() -> None:
    metric = ZoneMetric(Discipline.RUN, ZoneMetricKind.RUN_LTHR_BPM, Decimal(180))
    with pytest.raises(ValueError, match="Zone 2 anchor"):
        calculate_zone_profile(metric, zone_model_version=VERSION)


def test_two_anchor_model_rejects_non_hr_metrics() -> None:
    metric = ZoneMetric(Discipline.BIKE, ZoneMetricKind.BIKE_FTP_WATTS, Decimal(250))
    with pytest.raises(ValueError, match="LTHR"):
        calculate_two_anchor_zone_profile(metric, zone_2_upper=140)
