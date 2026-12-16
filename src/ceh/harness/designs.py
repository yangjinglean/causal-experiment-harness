"""Design catalog and the design-selection decision table (LOCKED harness module).

The method is chosen by *how treatment was assigned*, not by what the agent prefers.
Each design declares its identifying assumptions, the checks that partially test them,
and the refutations required before a report can be built.
"""

from __future__ import annotations

from typing import Literal

from .contracts import AssumptionSpec, DesignSpec

A = AssumptionSpec

DESIGNS: dict[str, DesignSpec] = {
    "staggered_rollout": DesignSpec(
        name="staggered_rollout",
        available=True,
        summary="Access rolled out to teams in waves. Callaway-Sant'Anna staggered DiD on seller-quarters, "
        "not-yet-treated + never-treated controls, manager-cluster bootstrap. Estimand: effect of ACCESS "
        "(ITT) on treated seller-quarters; optional per-adopter effect = ITT / ITT on adoption.",
        estimator="cs_did",
        assumptions=(
            A(id="parallel_trends", testable=True, check="pretrends",
              statement="Without access, treated and not-yet-treated teams would have trended in parallel."),
            A(id="no_anticipation", testable=False,
              statement="Sellers did not change behaviour before their team got access (e.g. no early pilots)."),
            A(id="rollout_not_targeted", testable=False,
              statement="The rollout order was not chosen because of expected or recent team performance."),
            A(id="no_spillover", testable=False,
              statement="One team's access does not change another team's outcomes (no shared accounts or "
                        "playbook sharing across teams)."),
            A(id="exclusion_for_per_adopter", testable=False, applies_to="per_adopter",
              statement="Access affects outcomes only through actual adoption (needed for the per-adopter "
                        "effect)."),
        ),
        required_checks=("panel_balanced", "cohort_support", "pretrends", "outcome_maturity",
                         "adoption_first_stage"),
        required_refuters=("placebo_timing", "negative_control_outcome"),
    ),
    "cluster_rct": DesignSpec(
        name="cluster_rct", available=False,
        summary="Prospective: randomize the next AI feature by manager team, stratified on prior "
        "pipeline; CUPED on pre-period; power with the cluster design effect. (Roadmap)",
    ),
    "encouragement_iv": DesignSpec(
        name="encouragement_iv", available=False,
        summary="Prospective: randomize enablement nudges; 2SLS for the effect of usage on compliers. (Roadmap)",
    ),
    "observational_adoption": DesignSpec(
        name="observational_adoption", available=False,
        summary="Everyone had access at once and adoption was voluntary: doubly robust estimation on "
        "pre-period covariates with sensitivity analysis. Weakest design. (Roadmap)",
    ),
}

Assignment = Literal[
    "phased_rollout_by_team", "randomized_by_team", "randomized_nudge", "voluntary_opt_in_all_at_once",
    "not_sure",
]


def recommend_design(assignment: Assignment, has_later_or_never_treated_teams: bool,
                     pre_periods_available: int) -> dict:
    """Deterministic decision table from how access was assigned to a design."""
    warn = []
    if assignment == "phased_rollout_by_team":
        if not has_later_or_never_treated_teams:
            return {"design": None, "reason": "Every team got access at the same time: no comparison "
                    "group for a staggered design. Use a randomized holdout for the next feature.",
                    "fallback": "cluster_rct"}
        if pre_periods_available < 2:
            warn.append("Fewer than 2 pre-periods: the pre-trend check will have little power.")
        return {"design": "staggered_rollout", "reason": "Waves of access give not-yet-treated teams as "
                "controls. Compare teams over time, never adopters vs non-adopters (selection).",
                "warnings": warn}
    if assignment == "randomized_by_team":
        return {"design": "cluster_rct", "reason": "Randomized by team: analyse as a cluster RCT.",
                "available": False}
    if assignment == "randomized_nudge":
        return {"design": "encouragement_iv", "reason": "Randomized encouragement: use it as an instrument "
                "for adoption.", "available": False}
    if assignment == "voluntary_opt_in_all_at_once":
        return {"design": "observational_adoption", "reason": "No assignment variation: only an "
                "observational comparison is possible, and adopters are likely stronger sellers. "
                "Treat any estimate as a bound and design a randomized rollout next.", "available": False}
    return {"design": None, "reason": "Find out how access was assigned first (rollout schedule, "
            "license allocation, enablement waves). The design depends on it."}
