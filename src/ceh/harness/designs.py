"""Design catalog and the design-selection decision table (LOCKED harness module).

The method is chosen by *how treatment was assigned*, not by what the agent prefers.
Each design declares its identifying assumptions, the checks that partially test them,
and the refutations required before a report can be built.
"""

from __future__ import annotations

from typing import Literal

from .contracts import AssumptionSpec, DesignSpec

A = AssumptionSpec

_EVENT_ASSUMPTIONS = (
    A(id="parallel_paths", testable=True, check="event_pretrends",
      statement="Without the event, each event unit would have kept following its comparison."),
    A(id="not_chosen_on_trend", testable=False,
      statement="The business did not pick event units or dates because the outcome there was about to rise "
                "(e.g. a supply push already under way)."),
    A(id="no_concurrent_shocks", testable=False,
      statement="Nothing else that moves the outcome happened only in the event units during their windows "
                "(local regulation change, another campaign, major local news)."),
    A(id="no_spillover", testable=False,
      statement="An event does not change outcomes in the comparison units (no national press, no hosts "
                "registering across unit lines)."),
    A(id="no_early_response", testable=False,
      statement="No response started before the pre-registered anticipation window."),
)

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
        supports_per_adopter=True,
    ),
    "synthetic_control": DesignSpec(
        name="synthetic_control",
        available=True,
        summary="A few units chosen by the business got an event at different times. Each event unit is "
        "compared with a weighted mix of untreated units from the same stratum (synthetic control), fitted on "
        "up to a year before the event. Inference by permutation over untreated units; the scaled DiD runs on "
        "the same plan as a cross-check. Estimand: cumulative effect per event unit over its pre-registered "
        "window (ATT).",
        estimator="synthetic_control",
        assumptions=_EVENT_ASSUMPTIONS + (
            A(id="convex_hull", testable=True, check="pre_fit",
              statement="Each event unit's pre-event path can be reproduced by a weighted mix of untreated "
                        "units (it is not larger or more seasonal than every comparison unit)."),
        ),
        required_checks=("panel_complete", "event_support", "pre_fit", "event_pretrends", "event_maturity"),
        required_refuters=("placebo_in_time", "negative_control_events", "leave_one_out_donor"),
        estimand="ATT_event", economics="cost_per_outcome", cross_check="did_permutation",
    ),
    "did_permutation": DesignSpec(
        name="did_permutation",
        available=True,
        summary="A few units chosen by the business got an event at different times. Difference-in-differences "
        "against all untreated units of the same stratum, scaled to each event unit's level, with permutation "
        "inference over untreated units. Synthetic control runs on the same plan as a cross-check. Estimand: "
        "cumulative effect per event unit over its pre-registered window (ATT).",
        estimator="did_permutation",
        assumptions=_EVENT_ASSUMPTIONS,
        required_checks=("panel_complete", "event_support", "event_pretrends", "event_maturity"),
        required_refuters=("placebo_in_time", "negative_control_events", "leave_one_out_unit"),
        estimand="ATT_event", economics="cost_per_outcome", cross_check="synthetic_control",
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
    "events_in_chosen_units", "not_sure",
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
    if assignment == "events_in_chosen_units":
        if not has_later_or_never_treated_teams:
            return {"design": None, "reason": "Every unit had an event: there is no untreated comparison. Hold "
                    "out randomly chosen units next time.", "fallback": "cluster_rct"}
        if pre_periods_available < 26:
            warn.append("Less than half a year of history before the events: the synthetic comparison cannot "
                        "learn seasonality and the pre-trend check has little power.")
        return {"design": "synthetic_control", "cross_check": "did_permutation",
                "reason": "A few units chosen by the business, so treated units differ from the rest: compare "
                "each with a weighted mix of similar untreated units (synthetic control). With few treated "
                "units, inference is by permutation over untreated units, not standard errors. The scaled DiD "
                "runs on the same plan as a pre-registered cross-check.", "warnings": warn}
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
