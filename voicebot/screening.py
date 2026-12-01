"""Configurable internal campaign screening engine.

Strictly separates internal campaign screening from official Medicare or
insurance-plan eligibility. Screening rules remain disabled for real-world use
unless explicitly enabled and compliance-approved (or running in authorized
prototype testing mode via explicit configuration).
"""

from __future__ import annotations

from .config import ScreeningCriteriaConfig
from .models import (
    MedicareCoverage,
    ScreeningEvaluation,
    ScreeningOutcome,
    SessionContext,
)


def evaluate_screening(
    ctx: SessionContext,
    criteria: ScreeningCriteriaConfig,
    allow_prototype_evaluation: bool = True,
) -> ScreeningEvaluation:
    """Evaluate internal campaign screening rules deterministically.

    Args:
        ctx: Current session context with collected Medicare & age facts.
        criteria: Campaign screening configuration.
        allow_prototype_evaluation: When False and `criteria.enabled` or
            `criteria.compliance_approved` is False, returns DISABLED/MANUAL_REVIEW.
    """
    if not criteria.enabled and not allow_prototype_evaluation:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.DISABLED,
            reason="Screening rules are disabled pending compliance approval.",
            rule_matched="screening_disabled",
        )

    # 1. Coverage check
    if ctx.coverage == MedicareCoverage.UNKNOWN:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.MANUAL_REVIEW,
            reason="Medicare Part A/B coverage could not be confirmed.",
            rule_matched="unknown_coverage",
        )

    if ctx.coverage == MedicareCoverage.NONE:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.SCREENING_NO_MATCH,
            reason="Caller indicated they do not have Medicare Part A or Part B.",
            rule_matched="no_medicare_coverage",
        )

    has_valid_coverage = ctx.coverage in {
        MedicareCoverage.PART_A,
        MedicareCoverage.PART_B,
        MedicareCoverage.BOTH,
    }
    if not has_valid_coverage:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.MANUAL_REVIEW,
            reason="Coverage state is inconclusive.",
            rule_matched="inconclusive_coverage",
        )

    # 2. Age check
    if ctx.age_declined or ctx.age is None:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.MANUAL_REVIEW,
            reason="Age was not provided or was declined.",
            rule_matched="missing_age",
        )

    if ctx.age_ambiguous:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.MANUAL_REVIEW,
            reason="Age remains ambiguous after clarification.",
            rule_matched="ambiguous_age",
        )

    # Future age (e.g. "I'll be 65 next month" -> currently 64)
    if ctx.age_is_future and ctx.age == criteria.min_age:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.MANUAL_REVIEW,
            reason="Caller is approaching 65 soon; route to manual review.",
            rule_matched="approaching_65",
        )

    # 3. Standard age range (default 65-85 inclusive)
    if criteria.min_age <= ctx.age <= criteria.max_age:
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.QUALIFIED_FOR_CONSENT,
            reason=(
                f"Confirmed Medicare ({ctx.coverage.value}) and age {ctx.age} "
                f"within campaign range ({criteria.min_age}-{criteria.max_age})."
            ),
            rule_matched="standard_age_and_medicare",
        )

    # 4. Under 65 scenarios
    if ctx.age < criteria.min_age:
        if ctx.disability_medicare_voluntary is True and criteria.allow_under_65_disability:
            return ScreeningEvaluation(
                outcome=ScreeningOutcome.QUALIFIED_FOR_CONSENT,
                reason=(
                    f"Under {criteria.min_age} with voluntarily confirmed "
                    "disability-related Medicare coverage."
                ),
                rule_matched="under_65_disability_medicare",
            )
        if ctx.low_income_voluntary is True and criteria.allow_low_income_pathway:
            return ScreeningEvaluation(
                outcome=ScreeningOutcome.QUALIFIED_FOR_CONSENT,
                reason="Confirmed Medicare coverage with approved low-income screening pathway.",
                rule_matched="low_income_pathway",
            )
        if ctx.disability_medicare_voluntary is None and criteria.allow_under_65_disability:
            return ScreeningEvaluation(
                outcome=ScreeningOutcome.MANUAL_REVIEW,
                reason=f"Age {ctx.age} is under {criteria.min_age}; optional disability clarification needed.",
                rule_matched="under_65_needs_clarification",
                requires_conditional_clarification=True,
                clarification_topic="disability",
            )
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.SCREENING_NO_MATCH,
            reason=f"Age {ctx.age} is outside the configured campaign range.",
            rule_matched="under_min_age",
        )

    # 5. Over max_age (e.g. 86+)
    if ctx.age > criteria.max_age:
        if ctx.low_income_voluntary is True and criteria.allow_low_income_pathway:
            return ScreeningEvaluation(
                outcome=ScreeningOutcome.MANUAL_REVIEW,
                reason="Age above standard campaign range with low-income indicator; manual review.",
                rule_matched="over_max_age_low_income_review",
            )
        return ScreeningEvaluation(
            outcome=ScreeningOutcome.SCREENING_NO_MATCH,
            reason=f"Age {ctx.age} is outside the configured campaign range ({criteria.min_age}-{criteria.max_age}).",
            rule_matched="over_max_age",
        )

    return ScreeningEvaluation(
        outcome=ScreeningOutcome.MANUAL_REVIEW,
        reason="Unclassified screening scenario.",
        rule_matched="fallback_manual_review",
    )
