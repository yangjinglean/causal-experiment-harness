"""Policy rules: what a plan must satisfy before a human can approve it.

LOCKED harness module. Rules encode industry-standard measurement practice
(Kohavi, Tang & Xu, *Trustworthy Online Controlled Experiments*; Callaway & Sant'Anna 2021)
plus GTM-specific lessons, e.g. "AI inflates activity counts, so activity is never primary".
"""

from __future__ import annotations

from .contracts import DesignSpec, MeasurementPlan, MetricSpec, MetricTier

PRIMARY_TIERS = {MetricTier.BUSINESS, MetricTier.SURROGATE}


class ContractViolation(ValueError):
    def __init__(self, violations: list[str]):
        self.violations = violations
        super().__init__("Contract violation(s):\n- " + "\n- ".join(violations))


def validate_plan(
    plan: MeasurementPlan,
    catalog: dict[str, MetricSpec],
    designs: dict[str, DesignSpec],
    segment_columns: set[str],
    pack_designs: list[str] | None = None,
) -> list[str]:
    v: list[str] = []

    design = designs.get(plan.design)
    if design is None:
        v.append(f"design '{plan.design}' is not registered. Registered: {sorted(designs)}")
    elif not design.available:
        v.append(f"design '{plan.design}' is on the roadmap but not available in v0")
    elif pack_designs is not None and plan.design not in pack_designs:
        v.append(f"design '{plan.design}' does not fit how this dataset was assigned. Designs for this dataset: "
                 f"{[d for d in pack_designs if designs.get(d) and designs[d].available]}")
    if design is not None:
        if plan.estimand != design.estimand:
            v.append(f"estimand '{plan.estimand}' does not match design '{design.name}' ({design.estimand})")
        if plan.report_per_adopter and not design.supports_per_adopter:
            v.append(f"design '{design.name}' has no uptake first stage: report_per_adopter must be false")
        if plan.roi is not None and design.economics != "roi":
            v.append(f"design '{design.name}' takes cost inputs (cost per incremental outcome), not roi")
        if plan.cost is not None and design.economics != "cost_per_outcome":
            v.append(f"design '{design.name}' takes roi inputs, not cost")
        if plan.window is not None and design.estimand != "ATT_event":
            v.append(f"a measurement window applies to event designs only, not '{design.name}'")
        if design.estimand == "ATT_event" and plan.segments:
            v.append("event designs have too few treated units for segment cuts: drop segments (the per-unit "
                     "table in the report is descriptive)")

    pm = catalog.get(plan.primary_metric)
    if pm is None:
        v.append(f"primary_metric '{plan.primary_metric}' is not in the metric catalog")
    elif pm.tier not in PRIMARY_TIERS:
        v.append(
            f"primary_metric '{pm.name}' is tier '{pm.tier.value}'. Only business or surrogate "
            "metrics can be primary: activity counts are easy for AI tools to inflate and are not "
            "evidence of business value. Keep it as a secondary metric."
        )

    for m in plan.secondary_metrics:
        if m not in catalog:
            v.append(f"secondary metric '{m}' is not in the metric catalog")

    if not plan.guardrails and not plan.guardrail_waiver:
        v.append("at least one guardrail metric (or a written guardrail_waiver) is required")
    for g in plan.guardrails:
        gm = catalog.get(g.metric)
        if gm is None:
            v.append(f"guardrail '{g.metric}' is not in the metric catalog")
        elif gm.higher_is_better and g.non_inferiority_margin >= 0:
            v.append(f"guardrail '{g.metric}': non_inferiority_margin must be negative (allowed harm)")

    for s in plan.segments:
        if s not in segment_columns:
            v.append(f"segment '{s}' is not a pre-treatment segment column: {sorted(segment_columns)}")
    if len(plan.segments) > 3:
        v.append("at most 3 pre-specified segments (multiple-testing budget)")

    if not plan.owner or plan.owner.strip().lower() in {"agent", "claude", "ai"}:
        v.append("owner must be a named accountable person, not the agent")

    return v
