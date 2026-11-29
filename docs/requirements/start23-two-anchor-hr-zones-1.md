# Two-anchor HR calibration zones 1

Version: `start23-two-anchor-hr-zones-1`. Owner decision with Joren on
2026-11-28 (meeting transcript and handwritten sketch "Loop kalibratie").
Production review remains open.

This version supersedes the Phase 13 single-block HR-anchor estimate for new
run and bike calibrations only. `phase-13-joren-ruleset-1` stays the ruleset
for loads, onboarding and planning, and it stays the `ruleset_version` on the
calibration evaluation and the zone profile. The new version is recorded as the
`zone_model_version` and `evidence_version` of every profile it produces.
Existing v1 evaluations, profiles and active zones keep their meaning and are
never recalculated.

## Why

In a test run the athlete entered a hard block at 186 bpm with RPE 7 and the
app placed it in Zone 5. The v1 protocol estimated LTHR from the easy Zone 2
block divided by an RPE anchor (145 / 0.88 = 165), and ignored the optional
harder block. Estimating LTHR from an easy block was judged too inaccurate for
onboarding, where zones must be right from the start.

## Protocols

| Protocol | Blocks | Total |
| --- | --- | --- |
| `start23_week1_run_calibration_v2` | 5 min warm-up (Z1), 20 min Zone 2 (`comfortable_20min`), 20 min maximal (`max_20min`), 5 min cool-down (Z1) | 50 min |
| `start23_week1_bike_calibration_v2` | 5 min warm-up (Z1), 20 min Zone 2 (`comfortable_20min`), 30 min maximal (`max_30min`), 5 min cool-down (Z1) | 60 min |

The maximal block is mandatory. Its target is RPE 9-10 (canonical Zone 5
range; the sketch notes "MAX / LTHR"). The warm-up and cool-down use the
canonical Zone 1 range RPE 2-3; the sketch wrote RPE 1-2 under an older RPE
mapping. Run and bike v1 calibrations become historical and read-only.
Swim keeps `start23_week1_swim_calibration_v1` and the CSS 400/200 test.

## Calculation

All inputs are whole bpm after half-up rounding of the reported block averages.

- `zone_2_upper` = average HR of the Zone 2 block.
- `lthr` = average HR of the maximal block (stored as the threshold metric).
- Zone 1: up to `zone_2_upper - 16`.
- Zone 2: `zone_2_upper - 15` to `zone_2_upper`.
- Zone 3: `zone_2_upper + 1` to `floor((zone_2_upper + lthr) / 2)`.
- Zone 4: the next bpm to `lthr`.
- Zone 5: `lthr + 1` and up.

Worked example from the sketch: 145 and 180 give Z1 <=129, Z2 130-145,
Z3 146-162, Z4 163-180, Z5 >=181.

Fail-closed rules:

- Both blocks must be completed, uninterrupted, with sufficient sensor quality
  and a reported block RPE. A Zone 2 block marked not steady is rejected.
- Missing average HR on either block gives `sensor_data_missing`.
- If the anchors leave no room for Zones 3 and 4 (`lthr < zone_2_upper + 2`)
  the result is `threshold_not_above_zone_2` and no zones are proposed.
- The Phase 13 review warning `calculated_threshold_unusually_low` (LTHR below
  140) is carried forward; it is a warning, never a rejection.
- The reported RPE is stored as context and does not change the calculation.
- Results stay pending until the athlete confirms the threshold and then the
  zone proposal, exactly as before.

## Open decisions

1. **Zone 2 lower bound.** The sketch shows Zone 2 as 130-145 for a 145 anchor
   but does not state the rule. `ZONE_2_SPAN_BPM = 15` reproduces the example.
   Joren must confirm whether this is a fixed bpm span, a percentage, or
   something else. A different rule needs a new version id.
2. **LTHR averaging window.** The full maximal block is averaged (20 min run,
   30 min bike). The classic field test averages only the last 20 minutes of
   30; confirm the bike choice with Joren.
3. **High values.** There is no upper-bound warning yet. Decide whether one is
   wanted and at which value.
4. **Catalog workout.** The planning catalog still contains the v1 bike
   calibration workout template; it is not part of this change.

## Implementation

- Python: `backend/app/modules/physiology/two_anchor.py`,
  `backend/app/modules/physiology/zones.py` (`calculate_two_anchor_zone_profile`),
  `backend/app/modules/calibration/domain.py` (`_evaluate_two_anchor_calibration`).
- Database: `supabase/migrations/20261129120000_two_anchor_calibration_v2.sql`.
- Fixtures: `docs/trainings/START23_CALIBRATION_RUN_WEEK1_V2.csv`,
  `docs/trainings/START23_CALIBRATION_BIKE_WEEK1_V2.csv`.
- Tests: `backend/tests/physiology/test_two_anchor.py`,
  `backend/tests/calibration/test_domain.py`,
  `supabase/tests/two_anchor_calibration_v2_test.sql`.
