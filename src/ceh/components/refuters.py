"""Refutation tests: ways the estimate could be wrong, checked against data the AI tool
cannot have affected. CONFIGURABLE components; required refuters are fixed per design."""

from __future__ import annotations

import numpy as np

from ceh.components.did import cs_did
from ceh.harness.contracts import MetricTier, RefutationResult
from ceh.harness.registry import AnalysisContext, register_refuter


@register_refuter("placebo_timing")
def placebo_timing(ctx: AnalysisContext) -> RefutationResult:
    """Pretend each wave got access 2 quarters earlier, using only pre-access data.
    A credible design finds ~0 effect of the fake rollout."""
    r = ctx.roles
    col = ctx.metric(ctx.plan.primary_metric).column
    d = ctx.df
    coh = d[r["cohort"]].astype(float).fillna(np.inf)
    tmin = int(d[r["time"]].min())
    waves = sorted(g for g in coh.unique() if np.isfinite(g) and g - 3 >= tmin)
    results = []
    for g in waves:
        sub = d[(d[r["time"]] <= g - 1) & ((coh == g) | (coh > g))].copy()
        sub["_fake"] = np.where(sub[r["cohort"]].astype(float) == g, g - 2, np.inf)
        res = cs_did(sub, [col], unit=r["unit"], time=r["time"], cohort="_fake", cluster=r["cluster"],
                     seed=1)[col]
        s = res.summary(alpha=ctx.plan.alpha / max(len(waves), 1))  # Bonferroni across waves
        results.append((int(g), s))
    if not results:
        return RefutationResult(name="placebo_timing", passed=True, summary="No wave has enough pre-periods.")
    passed = all(s["ci_low"] <= 0 <= s["ci_high"] for _, s in results)
    parts = "; ".join(f"wave q{g}: {s['estimate']:+.1f} [{s['ci_low']:+.1f}, {s['ci_high']:+.1f}]"
                      for g, s in results)
    worst = max(results, key=lambda x: abs(x[1]["estimate"]))[1]
    return RefutationResult(
        name="placebo_timing", passed=passed,
        summary=("Fake earlier rollouts show no effect" if passed else
                 "Fake earlier rollouts show an 'effect': outcomes were already diverging before access")
                + f" ({ctx.plan.primary_metric}, Bonferroni-adjusted CIs): {parts}.",
        estimate=worst["estimate"], ci_low=worst["ci_low"], ci_high=worst["ci_high"],
    )


@register_refuter("negative_control_outcome")
def negative_control_outcome(ctx: AnalysisContext) -> RefutationResult:
    """Run the same design on a metric the AI tool cannot move (marketing-routed inbound leads)."""
    controls = [m for m in ctx.catalog.values() if m.tier == MetricTier.CONTROL]
    if not controls:
        return RefutationResult(name="negative_control_outcome", passed=True,
                                summary="No negative-control metric in the catalog.")
    m = controls[0]
    r = ctx.roles
    res = cs_did(ctx.df, [m.column], unit=r["unit"], time=r["time"], cohort=r["cohort"],
                 cluster=r["cluster"], seed=2)[m.column]
    s = res.summary(alpha=ctx.plan.alpha)
    passed = s["ci_low"] <= 0 <= s["ci_high"]
    return RefutationResult(
        name="negative_control_outcome", passed=passed,
        summary=f"Negative control '{m.name}' ({m.description}) shows {s['estimate']:+.2f} "
                f"[{s['ci_low']:+.2f}, {s['ci_high']:+.2f}] {m.unit}: "
                + ("no spurious effect." if passed else "a spurious 'effect', so something other than the "
                   "AI tool differs between waves."),
        estimate=s["estimate"], ci_low=s["ci_low"], ci_high=s["ci_high"],
    )
