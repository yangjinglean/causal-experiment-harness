"""Health checks. These are CONFIGURABLE components: the agent may add new ones (they register
here), but a design's *required* checks are fixed in `ceh.harness.designs`.

Health checks may read pre-period outcomes and treatment uptake. They never return
post-treatment effects on outcomes: effects stay locked until the owner confirms health.
"""

from __future__ import annotations

import numpy as np

from ceh.components.did import cs_did, pretrend_test
from ceh.harness.contracts import CheckResult, Status
from ceh.harness.registry import AnalysisContext, register_check


def _did(ctx: AnalysisContext, outcomes: list[str]):
    key = ("did", tuple(sorted(outcomes)))
    if key not in ctx.cache:
        r = ctx.roles
        ctx.cache[key] = cs_did(ctx.df, outcomes, unit=r["unit"], time=r["time"], cohort=r["cohort"],
                                cluster=r["cluster"], seed=0)
    return ctx.cache[key]


@register_check("panel_balanced")
def panel_balanced(ctx: AnalysisContext) -> CheckResult:
    r = ctx.roles
    counts = ctx.df.groupby(r["unit"])[r["time"]].nunique()
    n_t = ctx.df[r["time"]].nunique()
    dup = int(ctx.df.duplicated([r["unit"], r["time"]]).sum())
    col = ctx.metric(ctx.plan.primary_metric).column
    missing = int(ctx.df[col].isna().sum())
    bad = int((counts < n_t).sum())
    ok = bad == 0 and dup == 0 and missing == 0
    return CheckResult(
        name="panel_balanced", status=Status.PASS if ok else Status.FAIL,
        summary=f"{len(counts)} sellers x {n_t} quarters; {bad} incomplete sellers, {dup} duplicate rows, "
                f"{missing} missing primary values.",
        stats={"n_units": len(counts), "n_periods": int(n_t), "incomplete_units": bad,
               "duplicates": dup, "missing_primary": missing},
    )


@register_check("cohort_support")
def cohort_support(ctx: AnalysisContext) -> CheckResult:
    r = ctx.roles
    first = ctx.df.drop_duplicates(r["unit"])
    coh = first[r["cohort"]].astype(float).fillna(np.inf)
    sizes = coh.value_counts().sort_index()
    n_never = int(sizes.get(np.inf, 0))
    treated = sizes[np.isfinite(sizes.index)]
    clusters = first.groupby(coh)[r["cluster"]].nunique()
    small = [int(g) for g, n in treated.items() if n < 30]
    tmin = int(ctx.df[r["time"]].min())
    no_leads = [int(g) for g in treated.index if g - 1 - tmin < 1]
    status = Status.PASS
    notes = []
    if small:
        status = Status.WARN
        notes.append(f"cohorts with <30 sellers: {small}")
    if no_leads:
        status = Status.WARN
        notes.append(f"cohorts without a pre-period lead for the pre-trend test: {no_leads}")
    if n_never == 0:
        notes.append("no never-treated teams: the last cohort's post periods have no controls and are dropped")
        status = Status.WARN
    if len(treated) == 0:
        status = Status.FAIL
        notes.append("no team ever received access")
    return CheckResult(
        name="cohort_support", status=status,
        summary=f"{len(treated)} rollout waves {[int(g) for g in treated.index]} with "
                f"{[int(n) for n in treated.values]} sellers; {n_never} never-treated sellers. "
                + ("; ".join(notes) if notes else "Every wave has controls and pre-periods."),
        stats={"cohort_sizes": {str(int(g)) if np.isfinite(g) else "never": int(n) for g, n in sizes.items()},
               "teams_per_cohort": {str(int(g)) if np.isfinite(g) else "never": int(n)
                                    for g, n in clusters.items()}},
    )


@register_check("pretrends")
def pretrends(ctx: AnalysisContext) -> CheckResult:
    col = ctx.metric(ctx.plan.primary_metric).column
    res = _did(ctx, [col])[col]
    pt = pretrend_test(res)
    a = ctx.plan.alpha
    p_min = min(pt["p_value"], pt["slope_p_value"])
    # Two tests (joint + slope), Bonferroni: fail below alpha/2, warn below alpha.
    status = Status.FAIL if p_min < a / 2 else Status.WARN if p_min < a else Status.PASS
    leads = ", ".join(f"e={e}: {v:+.1f}" for e, v in sorted(pt["leads"].items()))
    verdict = {Status.PASS: "No evidence against parallel trends.",
               Status.WARN: "Weak evidence of diverging pre-trends: interpret with caution.",
               Status.FAIL: "Pre-trends diverge: treated teams were already trending differently before access. "
                            "The DiD estimate would mix the AI effect with that trend."}[status]
    return CheckResult(
        name="pretrends", status=status,
        summary=f"{verdict} Joint test over {pt['n_cells']} pre-period cells p={pt['p_value']:.3f}; "
                f"per-wave slope test p={pt['slope_p_value']:.3f}. Event-study leads ({ctx.plan.primary_metric}): "
                f"{leads}.",
        stats={k: v for k, v in pt.items()},
    )


@register_check("outcome_maturity")
def outcome_maturity(ctx: AnalysisContext) -> CheckResult:
    spec = ctx.metric(ctx.plan.primary_metric)
    lag = spec.maturity_lag_quarters
    r = ctx.roles
    d = ctx.df
    coh = d[r["cohort"]].astype(float)
    post = d[np.isfinite(coh) & (d[r["time"]] >= coh)]
    e = post[r["time"]] - post[r["cohort"]].astype(float)
    share = float((e >= lag).mean()) if len(post) else 0.0
    if lag == 0:
        return CheckResult(name="outcome_maturity", status=Status.PASS,
                           summary=f"{spec.name} responds in the same quarter (maturity lag 0).",
                           stats={"lag": 0, "mature_share": 1.0})
    status = Status.PASS if share >= 0.8 else Status.WARN if share >= 0.5 else Status.FAIL
    return CheckResult(
        name="outcome_maturity", status=status,
        summary=f"{spec.name} matures {lag} quarters after access. Only {share:.0%} of treated seller-quarters "
                f"are at least {lag} quarters past access, so the estimate would mostly measure the "
                f"pre-maturity period." if status != Status.PASS else
                f"{share:.0%} of treated seller-quarters are past the {lag}-quarter maturity lag.",
        stats={"lag": lag, "mature_share": share},
    )


@register_check("adoption_first_stage")
def adoption_first_stage(ctx: AnalysisContext) -> CheckResult:
    if not ctx.plan.report_per_adopter:
        return CheckResult(name="adoption_first_stage", status=Status.PASS,
                           summary="Per-adopter effect not requested; first stage not needed.")
    up = ctx.roles["uptake"]
    res = _did(ctx, [up])[up]
    s = res.summary(alpha=ctx.plan.alpha)
    strong = s["ci_low"] > 0.10
    return CheckResult(
        name="adoption_first_stage", status=Status.PASS if strong else Status.FAIL,
        summary=f"Access raised adoption by {s['estimate']:.0%} (95% CI {s['ci_low']:.0%} to {s['ci_high']:.0%}) "
                f"of seller-quarters. " + ("Strong enough to scale ITT into a per-adopter effect."
                                           if strong else "Too weak for a per-adopter effect."),
        stats=s,
    )


# ---------------------------------------------------------------- event designs (few business-chosen units)


def _nouns(ctx: AnalysisContext) -> tuple[str, str]:
    return ctx.roles.get("unit_noun", "unit"), ctx.roles.get("period_noun", "period")


def _units(ctx: AnalysisContext) -> str:
    return ctx.roles.get("unit_plural", ctx.roles.get("unit_noun", "unit") + "s")


def _method(ctx: AnalysisContext) -> str:
    from ceh.components.estimators import EVENT_METHODS

    return EVENT_METHODS[ctx.design.estimator]


@register_check("panel_complete")
def panel_complete(ctx: AnalysisContext) -> CheckResult:
    r = ctx.roles
    _, pn = _nouns(ctx)
    counts = ctx.df.groupby(r["unit"])[r["time"]].nunique()
    n_t = ctx.df[r["time"]].nunique()
    dup = int(ctx.df.duplicated([r["unit"], r["time"]]).sum())
    plan = ctx.plan
    cols = sorted({ctx.metric(m).column for m in [plan.primary_metric, *plan.secondary_metrics,
                                                  *[g.metric for g in plan.guardrails]]})
    missing = int(ctx.df[cols].isna().sum().sum())
    bad = int((counts < n_t).sum())
    ok = bad == 0 and dup == 0 and missing == 0
    return CheckResult(
        name="panel_complete", status=Status.PASS if ok else Status.FAIL,
        summary=f"{len(counts)} {_units(ctx)} x {n_t} {pn}s; {bad} incomplete {_units(ctx)}, {dup} duplicate rows, "
                f"{missing} missing values in the plan's metrics.",
        stats={"n_units": len(counts), "n_periods": int(n_t), "incomplete_units": bad, "duplicates": dup,
               "missing": missing},
    )


@register_check("event_support")
def event_support(ctx: AnalysisContext) -> CheckResult:
    """How many event units and comparison units per stratum, and the smallest effect the design can
    detect (from the spread of placebo effects among untreated units: no treated outcomes are used)."""
    from ceh.components.estimators import event_run
    from ceh.components.events import mde_relative, permutation_inference

    
    run = event_run(ctx, ctx.plan.primary_metric, _method(ctx))
    P_strata = {}
    for k in run.treated:
        P_strata.setdefault(tuple(run.pool[int(k)]), []).append(int(k))
    short = [len(pool) for pool, ks in P_strata.items() if len(pool) < max(5, len(ks) + 1)]
    n_t = len(run.treated)
    inf = permutation_inference(run, ctx.plan.alpha)
    mde = mde_relative(inf, ctx.plan.alpha)
    mde_txt = f"{100 * mde:.1f}%" if not run.rate else f"{mde:.3f}"
    status = Status.FAIL if (n_t == 0 or short) else Status.WARN if n_t < 10 else Status.PASS
    strata = ", ".join(f"{len(ks)} event vs {len(pool)} comparison {_units(ctx)}" for pool, ks in P_strata.items())
    return CheckResult(
        name="event_support", status=status,
        summary=(f"{n_t} event {_units(ctx)}; comparisons within the same stratum: {strata}. "
                 + ("Too few comparison units in a stratum for placebo inference. " if short else "")
                 + (f"Few event {_units(ctx)}: inference is by permutation over untreated {_units(ctx)}, and the smallest "
                    f"effect detectable with 80% power is about {mde_txt} ({ctx.plan.primary_metric}). "
                    "A real effect smaller than that can easily come out not significant." if n_t else
                    "No event units.")),
        stats={"n_event_units": n_t, "n_comparison_units": len(run.donors), "mde": mde},
    )


@register_check("event_pretrends")
def event_pretrends(ctx: AnalysisContext) -> CheckResult:
    """Was the gap between event units and their comparison already drifting before the event?
    Average pre-window slope of the (relative) gap, tested against the same slope for placebo units."""
    from ceh.components.estimators import event_run
    from ceh.components.events import pre_slope, window_from

    _, pn = _nouns(ctx)
    run = event_run(ctx, ctx.plan.primary_metric, _method(ctx))
    w = window_from(ctx.plan)
    S = float(np.mean([pre_slope(f, w, run.rate) for f in run.fits.values()]))
    null = run.null(4000, 1, fn=lambda f: pre_slope(f, w, run.rate))
    p = float((1 + np.sum(np.abs(null) >= abs(S))) / (len(null) + 1))
    a = ctx.plan.alpha
    status = Status.FAIL if p < a / 2 else Status.WARN if p < a else Status.PASS
    scale = 100 if not run.rate else 1
    unit_txt = "% per " + pn if not run.rate else " per " + pn
    leads = {}
    for f in run.fits.values():
        m = f.path_t < f.g - w.anticipation
        for t, a_, c in zip(f.path_t[m], f.actual[m], f.cf[m]):
            leads.setdefault(int(t - f.g), []).append((a_ - c) / c if not run.rate else a_ - c)
    verdict = {Status.PASS: "No evidence that event units were already drifting away from their comparison.",
               Status.WARN: "Weak evidence of a pre-event drift: interpret with caution.",
               Status.FAIL: f"The event {_units(ctx)} were already drifting away from their comparison before the "
                            "events (e.g. chosen because they were growing). The estimate would mix the event "
                            "effect with that drift."}[status]
    return CheckResult(
        name="event_pretrends", status=status,
        summary=f"{verdict} Average pre-event slope of the gap {scale * S:+.2f}{unit_txt}, "
                f"placebo p={p:.3f} ({ctx.plan.primary_metric}).",
        stats={"slope": S, "p_value": p, "leads": {e: float(np.mean(v)) for e, v in sorted(leads.items())}},
    )


@register_check("pre_fit")
def pre_fit(ctx: AnalysisContext) -> CheckResult:
    """Synthetic control: does each event unit's synthetic comparison track it before the event?
    Compared with how well placebo units are fit at the same window."""
    from ceh.components.estimators import event_run

    un, _ = _nouns(ctx)
    run = event_run(ctx, ctx.plan.primary_metric, "sc")
    rows = []
    for k, f in run.fits.items():
        med = float(np.median(run.placebo_values(k, "pre_rmspe")))
        rows.append((k, f.pre_rmspe, f.pre_rmspe / med if med else np.inf))
    worst = max(r[2] for r in rows)
    status = Status.FAIL if worst > 3 else Status.WARN if worst > 2 else Status.PASS
    unit = "%" if not run.rate else ""
    sc = 100 if not run.rate else 1
    return CheckResult(
        name="pre_fit", status=status,
        summary=(f"Pre-event fit error of the synthetic comparison: {', '.join(f'{sc * e:.1f}{unit}' for _, e, _ in rows)} "
                 f"per event {un}; worst is {worst:.1f}x the typical placebo fit. "
                 + ("Every event unit is tracked about as well as untreated units are." if status == Status.PASS else
                    f"Some event {_units(ctx)} are not tracked well before the event (outside what the comparison units "
                    "can reproduce), so their counterfactual is not credible.")),
        stats={"pre_rmspe": {str(k): e for k, e, _ in rows}, "ratio_to_placebo_median": {str(k): r for k, _, r in rows}},
    )


@register_check("event_maturity")
def event_maturity(ctx: AnalysisContext) -> CheckResult:
    """Each event unit needs its full pre-registered window: response periods plus, for metrics
    downstream of the activation lag, that unit's lag times the multiplier."""
    from ceh.components.estimators import event_metric_flags, event_panel
    from ceh.components.events import window_from

    un, pn = _nouns(ctx)
    col, _, lag = event_metric_flags(ctx, ctx.plan.primary_metric)
    P = event_panel(ctx, [col])
    w = window_from(ctx.plan)
    T = len(P.times)
    rows, short = [], []
    for k in P.treated:
        need = w.horizon(P.lag[k], lag)
        have = T - int(P.event[k])
        rows.append({"unit": str(P.labels[k]), "lag": int(P.lag[k]), "needed": need, "available": have})
        if have < need:
            short.append(f"{P.labels[k]} has {have} of {need} {pn}s")
    status = Status.FAIL if short else Status.PASS
    rule = (f"{w.response} {pn}s of response + {w.lag_multiplier} x the {un}'s activation lag" if lag else
            f"{w.response} {pn}s of response")
    return CheckResult(
        name="event_maturity", status=status,
        summary=(f"Window rule for {ctx.plan.primary_metric}: {rule}. " +
                 (f"Not mature yet: {'; '.join(short)}. Measuring now would miss activations still in the "
                  f"compliance pipeline. Use a leading metric (e.g. applications) as primary, or wait."
                  if short else f"Every event {un} has its full window ({', '.join(str(r['needed']) for r in rows)} "
                                f"{pn}s).")),
        stats={"units": rows},
    )
