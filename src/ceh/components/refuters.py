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


# ---------------------------------------------------------------- event designs (few business-chosen units)

PLACEBO_SHIFT = 12  # periods: pretend each event happened this much earlier


def _units(ctx: AnalysisContext) -> str:
    return ctx.roles.get("unit_plural", ctx.roles.get("unit_noun", "unit") + "s")


def _pooled(fits, rate: bool) -> float:
    """Same statistic as the estimator: average additive effect (rates) or pooled ratio - 1 (counts)."""
    if rate:
        return float(np.mean([f.level for f in fits]))
    return float(sum(f.post_actual for f in fits) / sum(f.post_cf for f in fits) - 1)


def _event_method(ctx: AnalysisContext) -> str:
    from ceh.components.estimators import EVENT_METHODS

    return EVENT_METHODS[ctx.design.estimator]


def _fmt(run, lo: float, hi: float, est: float) -> str:
    if run.rate:
        return f"{est:+.3f} [{lo:+.3f}, {hi:+.3f}]"
    return f"{100 * est:+.1f}% [{100 * lo:+.1f}%, {100 * hi:+.1f}%]"


@register_refuter("placebo_in_time")
def placebo_in_time(ctx: AnalysisContext) -> RefutationResult:
    """Pretend every event happened 12 periods earlier and use only data from before the real
    anticipation window. A credible design finds no 'effect' of the fake events."""
    from ceh.components.estimators import event_run
    from ceh.components.events import permutation_inference

    run = event_run(ctx, ctx.plan.primary_metric, _event_method(ctx), shift=PLACEBO_SHIFT, truncate=True)
    inf = permutation_inference(run, ctx.plan.alpha, seed=4)
    lo, hi = inf.ci_stat
    passed = lo <= 0 <= hi
    pn = ctx.roles.get("period_noun", "period")
    return RefutationResult(
        name="placebo_in_time", passed=passed,
        summary=(f"Fake events {PLACEBO_SHIFT} {pn}s earlier, pre-event data only: "
                 + ("no effect" if passed else "an 'effect' before anything happened, so the event units were "
                    "already moving differently from their comparison")
                 + f" ({ctx.plan.primary_metric}, relative effect {_fmt(run, lo, hi, inf.stat)}, p={inf.p_value:.3f})."),
        estimate=inf.stat, ci_low=lo, ci_high=hi,
    )


@register_refuter("negative_control_events")
def negative_control_events(ctx: AnalysisContext) -> RefutationResult:
    """Same design on a metric the events cannot plausibly move (catalog tier: control)."""
    from ceh.components.estimators import event_run
    from ceh.components.events import permutation_inference

    controls = [m for m in ctx.catalog.values() if m.tier == MetricTier.CONTROL]
    if not controls:
        return RefutationResult(name="negative_control_events", passed=True,
                                summary="No negative-control metric in the catalog.")
    m = controls[0]
    run = event_run(ctx, m.name, _event_method(ctx))
    inf = permutation_inference(run, ctx.plan.alpha, seed=5)
    lo, hi = inf.ci_stat
    passed = lo <= 0 <= hi
    return RefutationResult(
        name="negative_control_events", passed=passed,
        summary=f"Negative control '{m.name}' ({m.description}) shows {_fmt(run, lo, hi, inf.stat)}: "
                + ("no spurious effect." if passed else "a spurious 'effect', so something other than the event "
                   "differs between event and comparison units."),
        estimate=inf.stat, ci_low=lo, ci_high=hi,
    )


@register_refuter("leave_one_out_unit")
def leave_one_out_unit(ctx: AnalysisContext) -> RefutationResult:
    """Drop one event unit at a time: is the average driven by a single unit?"""
    from ceh.components.estimators import event_run
    from ceh.components.events import permutation_inference

    run = event_run(ctx, ctx.plan.primary_metric, _event_method(ctx))
    inf = permutation_inference(run, ctx.plan.alpha)
    vals = {}
    for k in run.fits:
        rest = [f for kk, f in run.fits.items() if kk != k]
        vals[k] = _pooled(rest, run.rate)
    lo, hi = inf.ci_stat
    inside = all(lo <= v <= hi for v in vals.values())
    same_sign = all(np.sign(v) == np.sign(inf.stat) for v in vals.values())
    passed = inside
    un = ctx.roles.get("unit_noun", "unit")
    rng_txt = _fmt(run, min(vals.values()), max(vals.values()), inf.stat)
    return RefutationResult(
        name="leave_one_out_unit", passed=passed,
        summary=(f"Dropping one event {un} at a time moves the relative effect within {rng_txt.split(' ', 1)[1]} "
                 f"(full estimate {rng_txt.split(' ', 1)[0]}): "
                 + ("no single unit drives the result." if passed else
                    f"one {un} drives the result; read the per-{un} table before generalising.")
                 + ("" if same_sign else " The sign changes when one unit is dropped.")),
        estimate=inf.stat, ci_low=min(vals.values()), ci_high=max(vals.values()),
    )


@register_refuter("leave_one_out_donor")
def leave_one_out_donor(ctx: AnalysisContext) -> RefutationResult:
    """Synthetic control: drop the comparison unit with the largest total weight and refit."""
    from ceh.components.estimators import event_metric_flags, event_panel, event_run
    from ceh.components.events import permutation_inference, sc_fit, window_from

    run = event_run(ctx, ctx.plan.primary_metric, "sc")
    inf = permutation_inference(run, ctx.plan.alpha)
    tot: dict[int, float] = {}
    for f in run.fits.values():
        for d, v in f.weights.items():
            tot[d] = tot.get(d, 0.0) + v
    top = max(tot, key=tot.get)
    col, rate, lag = event_metric_flags(ctx, ctx.plan.primary_metric)
    P = event_panel(ctx, [col])
    w = window_from(ctx.plan)
    refits = []
    for k, f in run.fits.items():
        donors = run.pool[k][run.pool[k] != top]
        refits.append(sc_fit(P.Y[col], k, donors, f.g, w.horizon(P.lag[k], lag), w, rate))
    v = _pooled(refits, rate)
    lo, hi = inf.ci_stat
    passed = lo <= v <= hi
    return RefutationResult(
        name="leave_one_out_donor", passed=passed,
        summary=(f"Without the most-used comparison unit ({P.labels[top]}, total weight {tot[top]:.2f}) the "
                 f"relative effect is {_fmt(run, lo, hi, v).split(' ', 1)[0]} vs {_fmt(run, lo, hi, inf.stat)}: "
                 + ("the synthetic comparison does not hinge on one unit." if passed else
                    "the result hinges on one comparison unit.")),
        estimate=v, ci_low=lo, ci_high=hi,
    )
