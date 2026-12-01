"""Fail-closed approval boundary for physiological rule specifications."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from app.modules.physiology.models import RuleId, RulesetVersion


class SpecificationStatus(str, Enum):
    """Lifecycle state of a physiological specification."""

    DRAFT = "draft"
    APPROVED = "approved"


class PhysiologySpecificationNotApproved(RuntimeError):
    """Raised when code attempts to use an unapproved physiological rule."""


class PhysiologyProductionReviewRequired(RuntimeError):
    """Raised when a ruleset lacks the required qualified production review."""


@dataclass(frozen=True, slots=True)
class PhysiologyProductionReview:
    """Named, dated approval from the accountable qualified reviewer."""

    accountable_reviewer: str
    qualification: str
    responsible_owner: str
    approved_on: date
    review_due_on: date

    def __post_init__(self) -> None:
        if not self.accountable_reviewer.strip() or not self.qualification.strip():
            raise ValueError("A named qualified accountable reviewer is required.")
        if not self.responsible_owner.strip():
            raise ValueError("A responsible ruleset owner is required.")
        if self.review_due_on <= self.approved_on:
            raise ValueError("The physiology review date must follow approval.")


@dataclass(frozen=True, slots=True)
class PhysiologySpecification:
    """Versioned allow-list for rules approved for deterministic evaluation."""

    version: RulesetVersion
    status: SpecificationStatus
    approved_rules: frozenset[RuleId]
    evidence_references: tuple[str, ...] = ()
    applicability: str = ""
    contraindications: tuple[str, ...] = ()
    test_references: tuple[str, ...] = ()
    production_review: PhysiologyProductionReview | None = None

    def require_approved(self, rule_ids: frozenset[RuleId]) -> None:
        """Reject evaluation unless the specification explicitly approves every rule."""
        missing_rules = rule_ids - self.approved_rules
        if self.status is not SpecificationStatus.APPROVED or missing_rules:
            missing = ", ".join(sorted(rule.value for rule in missing_rules))
            suffix = f" Missing rules: {missing}." if missing else ""
            raise PhysiologySpecificationNotApproved(
                f"Physiology specification {self.version.value!r} is not approved."
                f"{suffix}"
            )

    def require_production_review(self, *, as_of: date) -> None:
        """Fail closed until the review board records a current named approval."""
        review = self.production_review
        if (
            review is None
            or not self.evidence_references
            or not self.applicability.strip()
            or not self.test_references
            or as_of > review.review_due_on
        ):
            raise PhysiologyProductionReviewRequired(
                f"Physiology specification {self.version.value!r} is not ready "
                "for production."
            )


PHASE_3_DRAFT_SPECIFICATION = PhysiologySpecification(
    version=RulesetVersion("phase-3-draft-2026-07-24"),
    status=SpecificationStatus.DRAFT,
    approved_rules=frozenset(),
)

PHASE_3_RULESET_V1 = PhysiologySpecification(
    version=RulesetVersion("phase-3-ruleset-1"),
    status=SpecificationStatus.APPROVED,
    approved_rules=frozenset(
        {
            RuleId.SOFT_BOUNDARIES,
            RuleId.TIME_INTENSITY,
            RuleId.PROGRESSIVE_LOAD,
            RuleId.ANTI_STACK,
            RuleId.RECOVERY_CYCLE,
            RuleId.TAPER,
            RuleId.INJURY_REDISTRIBUTION,
        }
    ),
)

PHASE_3_RULESET_V2 = PhysiologySpecification(
    version=RulesetVersion("phase-3-ruleset-2"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_3_RULESET_V1.approved_rules
    | frozenset({RuleId.DISCIPLINE_ZONES}),
)

PHASE_3_RULESET_V3 = PhysiologySpecification(
    version=RulesetVersion("phase-3-ruleset-3"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_3_RULESET_V2.approved_rules,
    evidence_references=(
        "docs/requirements/physiology-formula-specification.md",
        "docs/requirements/phase-0-7-decision-register.md",
    ),
    applicability="Local MVP development for race-oriented adult triathletes.",
    contraindications=(
        "No diagnosis or medical clearance.",
        "No automatic injury-load redistribution.",
    ),
    test_references=(
        "backend/tests/physiology",
        "backend/tests/test_planning_domain.py",
    ),
    # A named qualified reviewer must be appointed before production activation.
    production_review=None,
)


# Phase 10 changes only BR-006's 48-hour bike/swim interpretation: it now
# requires two complete intervening athlete-local rest dates. The separately
# approved 72-hour run rule remains elapsed-time based. This development
# ruleset deliberately has no production review; changing a physiological rule
# reopens that gate.
PHASE_10_RULESET_V1 = PhysiologySpecification(
    version=RulesetVersion("phase-10-ruleset-1"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_3_RULESET_V3.approved_rules,
    evidence_references=(
        "docs/implementation/mvp-roadmap.md#phase-10-athlete-controlled-weekly-planning-and-constrained-llm-coach",
        "docs/requirements/physiology-formula-specification.md",
    ),
    applicability="Local MVP development for race-oriented adult triathletes.",
    contraindications=PHASE_3_RULESET_V3.contraindications,
    test_references=(
        "backend/tests/physiology/test_anti_stack.py",
        "backend/tests/test_planning_domain.py",
    ),
    production_review=None,
)


PHASE_13_RULESET_V1 = PhysiologySpecification(
    version=RulesetVersion("phase-13-joren-ruleset-1"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_10_RULESET_V1.approved_rules,
    evidence_references=(
        "docs/requirements/phase-13-joren-ruleset-1.md",
        "docs/requirements/Triathlon_Onboarding_StartTSS.pdf",
        "docs/requirements/Triathlon_Zone_Calibratie_Voorbeelden.pdf",
        "docs/requirements/Hoe TSS berekenen zones gekend (z) "
        "en zones onbekend (rpe).pdf",
    ),
    applicability=PHASE_10_RULESET_V1.applicability,
    contraindications=PHASE_10_RULESET_V1.contraindications,
    test_references=("backend/tests/physiology/test_joren.py",),
    production_review=None,
)


# The Joren planning decisions supersede the Phase 10 spacing interpretation and
# Phase 13 zero-redistribution policy for newly generated plans. Phase 13 remains
# the load calculation provenance for those plans.
JOREN_PLANNING_RULESET_V2 = PhysiologySpecification(
    version=RulesetVersion("joren-planning-ruleset-2"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_13_RULESET_V1.approved_rules,
    evidence_references=(
        "docs/requirements/joren-workout-selection-phase-2026-09-28.md",
    ),
    applicability=PHASE_13_RULESET_V1.applicability,
    contraindications=("No diagnosis or medical clearance.",),
    test_references=(
        "backend/tests/test_planning_domain.py",
        "backend/tests/physiology/test_anti_stack.py",
        "backend/tests/physiology/test_injury.py",
    ),
    production_review=None,
)


# Joren's 2026-11-30 answer adds two daily placement caps to ruleset 2: at most
# two workouts per date and at most one workout per sport per date. There is no
# weekly cap and repeated cards stay allowed. Ruleset 2 remains the provenance of
# every revision and draft created before this version.
JOREN_PLANNING_RULESET_V3 = PhysiologySpecification(
    version=RulesetVersion("joren-planning-ruleset-3"),
    status=SpecificationStatus.APPROVED,
    approved_rules=JOREN_PLANNING_RULESET_V2.approved_rules,
    evidence_references=(
        *JOREN_PLANNING_RULESET_V2.evidence_references,
        "docs/decisions/OWNER_DECISIONS_2026-11-30.md",
    ),
    applicability=JOREN_PLANNING_RULESET_V2.applicability,
    contraindications=JOREN_PLANNING_RULESET_V2.contraindications,
    test_references=(
        *JOREN_PLANNING_RULESET_V2.test_references,
        "backend/tests/test_planning_daily_caps.py",
    ),
    production_review=None,
)


# The 2026-11-28 owner decision replaces the single-block RPE-anchor estimate
# for new run/bike calibrations. Phase 13 remains the ruleset for load and
# planning; only the calibration zone model and protocols change.
TWO_ANCHOR_HR_ZONES_V1 = PhysiologySpecification(
    version=RulesetVersion("start23-two-anchor-hr-zones-1"),
    status=SpecificationStatus.APPROVED,
    approved_rules=PHASE_13_RULESET_V1.approved_rules,
    evidence_references=(
        "docs/requirements/start23-two-anchor-hr-zones-1.md",
        "docs/trainings/START23_CALIBRATION_RUN_WEEK1_V2.csv",
        "docs/trainings/START23_CALIBRATION_BIKE_WEEK1_V2.csv",
    ),
    applicability=PHASE_13_RULESET_V1.applicability,
    contraindications=PHASE_13_RULESET_V1.contraindications,
    test_references=(
        "backend/tests/physiology/test_two_anchor.py",
        "backend/tests/calibration/test_domain.py",
    ),
    production_review=None,
)
