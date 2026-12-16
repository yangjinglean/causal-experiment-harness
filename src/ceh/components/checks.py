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
