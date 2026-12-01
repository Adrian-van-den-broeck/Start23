# Owner decisions, 2026-11-30

Recorded after Joren's tester session with a first-time half-marathon athlete on
2026-11-30. The athlete reported six hours of running and six hours of cycling per
week during onboarding. The resulting swipe draft fixed nine runs on three
available days, so the calendar showed three identical runs on one date.

The owner asked Joren, who owns the training rules, two questions. His answers:

| # | Question | Answer |
|---|---|---|
| 1 | Cap the number of sessions per week? | No weekly cap. |
| 2 | May the same workout card appear more than once? | Yes, repeats stay allowed. |
| 3 | Follow-up from Joren | At most **two workouts per day**, and at most **one workout per sport per day**. |

## Consequences

- New planning decisions use `joren-planning-ruleset-3`. It is
  `joren-planning-ruleset-2` plus the two daily caps; nothing else changes.
  Historical revisions and drafts keep `joren-planning-ruleset-2` and are not
  reinterpreted.
- The caps bind automatic placement and manual placement in the swipe draft.
  Workout selection checks that a selection can still be placed in every phase,
  so a week with few available days gets fewer, longer workouts instead of a
  failed proposal. The weekly load target and its calculation do not change.
- A week whose required sports cannot be placed under the caps fails closed
  with a request to choose more training days.
- Swipe drafts still open under ruleset 2 when ruleset 3 deploys become stale
  through their context fingerprint and must be prepared again.

## Not decided

- Whether the caps also bind an athlete moving an already approved workout to
  another date. Moves keep their current behavior until Joren answers.
- Whether onboarding should question an unusually high training history such
  as 6 + 6 hours for a first half marathon.
