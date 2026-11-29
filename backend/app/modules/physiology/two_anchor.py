"""Two-anchor heart-rate zones from the 2026-11-28 calibration decision.

The run and bike calibration v2 protocols measure two anchors directly:

* the average heart rate of the 20 minute Zone 2 block is the top of Zone 2;
* the average heart rate of the maximal block is the LTHR, the top of Zone 4.

Zone 3 starts right above Zone 2 and ends at the midpoint between the two
anchors, rounded down. Zone 4 runs from there to the LTHR and Zone 5 is
everything above it. Worked example from the owner sketch: Zone 2 anchor 145
and LTHR 180 give Z1 <=129, Z2 130-145, Z3 146-162, Z4 163-180, Z5 >=181.

Open owner decision: how far below the Zone 2 anchor Zone 2 starts. The sketch
shows 130-145, so ``ZONE_2_SPAN_BPM`` reproduces that example exactly. Confirm
or replace it with Joren before relying on Zone 1/Zone 2 boundaries; a change
requires a new version id.
"""

from typing import Final

from app.modules.physiology.joren import IntegerZone
from app.modules.physiology.models import RulesetVersion

VERSION: Final = RulesetVersion("start23-two-anchor-hr-zones-1")
ZONE_2_SPAN_BPM: Final = 15
LOW_THRESHOLD_WARNING_BPM: Final = 140


def two_anchor_zones(*, zone_2_upper: int, lthr: int) -> tuple[IntegerZone, ...]:
    """Return five inclusive whole-bpm zones, failing closed on overlap."""
    for name, value in (("zone_2_upper", zone_2_upper), ("lthr", lthr)):
        if type(value) is not int or value <= 0:
            raise ValueError(f"{name} must be a positive whole number of bpm.")
    zone_2_lower = zone_2_upper - ZONE_2_SPAN_BPM
    zone_3_upper = (zone_2_upper + lthr) // 2
    if zone_2_lower <= 1 or not zone_2_upper < zone_3_upper < lthr:
        raise ValueError("The anchors cannot represent five discrete zones.")
    return (
        IntegerZone(1, None, zone_2_lower - 1),
        IntegerZone(2, zone_2_lower, zone_2_upper),
        IntegerZone(3, zone_2_upper + 1, zone_3_upper),
        IntegerZone(4, zone_3_upper + 1, lthr),
        IntegerZone(5, lthr + 1, None),
    )


def anchors_are_usable(*, zone_2_upper: int, lthr: int) -> bool:
    """Whether two measured anchors leave room for Zones 3 and 4."""
    try:
        two_anchor_zones(zone_2_upper=zone_2_upper, lthr=lthr)
    except ValueError:
        return False
    return True


def threshold_warnings(lthr: int) -> tuple[str, ...]:
    """Carry the approved Phase 13 low-threshold review warning forward."""
    return (
        ("calculated_threshold_unusually_low",)
        if lthr < LOW_THRESHOLD_WARNING_BPM
        else ()
    )
