"""Estimators. CONFIGURABLE components; every number in a report comes from here, never from
the LLM. The naive adopter gap is computed on purpose, as the biased reference the readout
must contrast against."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats

from ceh.components.did import DidResult, cs_did
from ceh.harness.contracts import EffectEstimate
from ceh.harness.registry import AnalysisContext, register_estimator


def _effect(res: DidResult, metric: str, alpha: float, estimand: str, draws=None, baseline=None) -> EffectEstimate:
    s = res.summary(draws, alpha)
    base = res.baseline_mean if baseline is None else baseline
    return EffectEstimate(
        metric=metric, estimator="cs_did", estimand=estimand, estimate=s["estimate"], se=s["se"],
        ci_low=s["ci_low"], ci_high=s["ci_high"], p_value=s["p_value"], n_units=res.n_units,
        n_treated_units=res.n_treated_units, baseline_mean=base,
        relative_pct=100 * s["estimate"] / base if base else None,
    )


def holm(pvals: list[float]) -> list[float]:
    order = np.argsort(pvals)
    m = len(pvals)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        adj[i] = running
    return adj.tolist()


def naive_adopter_gap(ctx: AnalysisContext, col: str, n_boot: int = 499) -> EffectEstimate:
    """What a dashboard would show: adopters vs non-adopters in the last two quarters."""
    r = ctx.roles
    d = ctx.df
    last = sorted(d[r["time"]].unique())[-2:]
    sub = d[d[r["time"]].isin(last)]
    a = sub[sub[r["uptake"]] == 1]
    b = sub[sub[r["uptake"]] == 0]
    point = a[col].mean() - b[col].mean()
    rng = np.random.default_rng(3)
    clusters = sub[r["cluster"]].unique()
    g_a = a.groupby(r["cluster"])[col].agg(["sum", "count"]).reindex(clusters, fill_value=0)
    g_b = b.groupby(r["cluster"])[col].agg(["sum", "count"]).reindex(clusters, fill_value=0)
    idx = rng.integers(0, len(clusters), (n_boot, len(clusters)))
    sa, ca = g_a["sum"].to_numpy()[idx].sum(1), g_a["count"].to_numpy()[idx].sum(1)
    sb, cb = g_b["sum"].to_numpy()[idx].sum(1), g_b["count"].to_numpy()[idx].sum(1)
    boot = sa / ca - sb / cb
    G = len(clusters)
    se = float(np.nanstd(boot, ddof=1)) * np.sqrt(G / (G - 1))
    crit = stats.t.ppf(0.975, G - 1)
    # Why the dashboard gap is biased: among sellers whose team got access, those who went on to
    # adopt were already ahead *before* access existed. Same metric, pre-access quarters only.
    ever = d.groupby(r["unit"])[r["uptake"]].max()
    pre = d[d[r["cohort"]].notna() & (d[r["time"]] < d[r["cohort"]])]
    will_adopt = pre[r["unit"]].map(ever) == 1
    pre_gap = float(pre.loc[will_adopt, col].mean() - pre.loc[~will_adopt, col].mean())
    return EffectEstimate(
        metric=col, estimator="naive_adopter_gap", estimand="adopters minus non-adopters (biased)",
        estimate=float(point), se=se, ci_low=float(point - crit * se), ci_high=float(point + crit * se),
        n_units=int(sub[r["unit"]].nunique()), n_treated_units=int(a[r["unit"]].nunique()),
        baseline_mean=float(b[col].mean()), relative_pct=float(100 * point / b[col].mean()),
        detail={"quarters": [int(q) for q in last], "pre_access_gap": pre_gap,
                "pre_access_gap_estimand": "eventual adopters minus never-adopters, same teams, before access"},
    )


@register_estimator("cs_did")
def estimate_cs_did(ctx: AnalysisContext) -> dict[str, Any]:
    plan, r, a = ctx.plan, ctx.roles, ctx.plan.alpha
    col = lambda m: ctx.metric(m).column
    metrics = [plan.primary_metric, *plan.secondary_metrics, *[g.metric for g in plan.guardrails]]
    cols = sorted({col(m) for m in metrics} | {r["uptake"]})
    did = cs_did(ctx.df, cols, unit=r["unit"], time=r["time"], cohort=r["cohort"], cluster=r["cluster"], seed=0)

    prim = did[col(plan.primary_metric)]
    out: dict[str, Any] = {"primary": _effect(prim, plan.primary_metric, a, "ITT of access per treated seller-quarter")}

    if plan.report_per_adopter:
        up = did[r["uptake"]]
        ratio = prim.overall / up.overall
        base = prim.baseline_mean
        out["per_adopter"] = _effect(prim, plan.primary_metric, a,
                                     "effect per adopting seller-quarter (ITT / ITT on adoption)",
                                     draws=ratio, baseline=base)
        out["adoption"] = _effect(up, r["uptake"], a, "ITT of access on adoption share", baseline=1.0)

    out["secondary"] = [_effect(did[col(m)], m, a, "ITT of access per treated seller-quarter")
                        for m in plan.secondary_metrics]
    out["guardrails"] = []
    for g in plan.guardrails:
        e = _effect(did[col(g.metric)], g.metric, a, "ITT of access per treated seller-quarter")
        out["guardrails"].append({"effect": e, "margin": g.non_inferiority_margin,
                                  "passed": e.ci_low > g.non_inferiority_margin})

    out["event_study"] = [
        {"e": e, **prim.summary(draws, a)} for e, draws in prim.event.items()
    ]
    out["by_wave"] = [{"wave_q": int(g), **prim.summary(draws, a)} for g, draws in prim.cohort.items()]

    seg_rows = []
    for s in plan.segments:
        first = ctx.df.drop_duplicates(r["unit"]).set_index(r["unit"])[s]
        for level in sorted(first.unique()):
            units = first.index[first == level]
            sub = ctx.df[ctx.df[r["unit"]].isin(units)]
            sres = cs_did(sub, [col(plan.primary_metric)], unit=r["unit"], time=r["time"], cohort=r["cohort"],
                          cluster=r["cluster"], seed=0)[col(plan.primary_metric)]
            seg_rows.append({"segment": s, "level": str(level), "n_units": len(units),
                             **sres.summary(alpha=a)})
    if seg_rows:
        for row, p in zip(seg_rows, holm([x["p_value"] for x in seg_rows])):
            row["p_holm"] = p
    out["segments"] = seg_rows
    out["naive"] = naive_adopter_gap(ctx, col(plan.primary_metric))
    return out


def roi(per_seller_quarter_pipeline_k: dict[str, float], win_rate: float, margin: float,
        cost_k: float) -> dict[str, float]:
    """Gross-profit return per $1 of license cost, for point and CI bounds of the pipeline ITT."""
    f = lambda x: x * win_rate * margin / cost_k
    return {k: f(v) for k, v in per_seller_quarter_pipeline_k.items()}


# ---------------------------------------------------------------- event designs (few business-chosen units)


def event_metric_flags(ctx: AnalysisContext, metric: str) -> tuple[str, bool, bool]:
    spec = ctx.metric(metric)
    return spec.column, getattr(spec, "aggregation", "sum") == "mean", bool(getattr(spec, "uses_unit_lag", False))


def event_panel(ctx: AnalysisContext, columns: list[str]):
    from ceh.components.events import make_event_panel

    key = ("event_panel", tuple(sorted(columns)))
    if key not in ctx.cache:
        ctx.cache[key] = make_event_panel(ctx.df, sorted(set(columns)), ctx.roles)
    return ctx.cache[key]


def event_run(ctx: AnalysisContext, metric: str, method: str, shift: int = 0, truncate: bool = False,
              panel=None):
    """Cached fit of one metric with every placebo, for the plan's pre-registered window."""
    from ceh.components.events import run_metric, window_from

    col, rate, lag = event_metric_flags(ctx, metric)
    key = ("event_run", metric, method, shift, truncate, id(panel))
    if key not in ctx.cache:
        P = panel or event_panel(ctx, [col])
        ctx.cache[key] = run_metric(P, col, method, window_from(ctx.plan), rate, lag, shift=shift,
                                    truncate=truncate)
    return ctx.cache[key]


EVENT_METHODS = {"did_permutation": "did", "synthetic_control": "sc"}
EVENT_LABELS = {"did": "scaled DiD with permutation inference", "sc": "synthetic control with placebo inference"}


def _event_effect(ctx: AnalysisContext, metric: str, method: str, estimator: str) -> tuple[EffectEstimate, Any]:
    from ceh.components.events import level_ci, mde_relative, permutation_inference

    run = event_run(ctx, metric, method)
    a = ctx.plan.alpha
    inf = permutation_inference(run, a)
    lo, hi = level_ci(run, inf)
    levels = [f.level for f in run.fits.values()]
    est = float(np.mean(levels))
    z = stats.norm.ppf(1 - a / 2)
    base = float(np.mean([f.post_cf for f in run.fits.values()]))
    unit = "over the window" if not run.rate else "average over the window"
    eff = EffectEstimate(
        metric=metric, estimator=estimator,
        estimand=("cumulative effect per event unit over its pre-registered window" if not run.rate else
                  "average effect per event unit over its pre-registered window"),
        estimate=est, se=float((hi - lo) / (2 * z)), ci_low=float(lo), ci_high=float(hi), p_value=inf.p_value,
        n_units=len(run.treated) + len(run.donors), n_treated_units=len(run.treated), baseline_mean=base,
        relative_pct=100 * inf.stat if not run.rate else (100 * est / base if base else None),
        detail={
            "method": EVENT_LABELS[method],
            "relative_ci_pct": [100 * inf.ci_stat[0], 100 * inf.ci_stat[1]] if not run.rate else None,
            "total_over_event_units": float(np.sum(levels)),
            "total_ci": [float(lo * len(levels)), float(hi * len(levels))],
            "mde_relative_pct": 100 * mde_relative(inf, a) if not run.rate else None,
            "mde_abs": mde_relative(inf, a) if run.rate else None,
            "n_placebo_units": len(run.donors), "n_placebo_draws": inf.n_assignments,
            "inference": "permutation over untreated units in the same stratum; CI by test inversion under a "
                         + ("constant relative effect" if not run.rate else "constant additive effect")
                         + "; se = CI width / (2 z), for display only",
            "unit": unit,
        },
    )
    return eff, run


def naive_before_after(ctx: AnalysisContext, metric: str) -> dict[str, Any]:
    """What a naive comparison shows: event units after the event vs the same number of weeks just
    before it (before the anticipation window). It ignores seasonality and everything else that moved."""
    from ceh.components.events import window_from

    col, rate, lag = event_metric_flags(ctx, metric)
    P = event_panel(ctx, [col])
    w = window_from(ctx.plan)
    Y = P.Y[col]
    lv, rl = [], []
    for k in P.treated:
        g = int(P.event[k])
        h = w.horizon(P.lag[k], lag)
        post = Y[k, g: min(g + h, Y.shape[1])]
        pre = Y[k, max(0, g - w.anticipation - len(post)): g - w.anticipation]
        if rate:
            lv.append(post.mean() - pre.mean())
        else:
            lv.append(post.sum() - pre.mean() * len(post))
        rl.append(post.mean() / pre.mean() - 1)
    others = P.donors
    big_gap = float(Y[P.treated].mean() - Y[others].mean())
    return {"metric": metric, "estimator": "naive_before_after", "estimand": "event units after minus before (biased)",
            "estimate": float(np.mean(lv)), "relative_pct": 100 * float(np.mean(rl)),
            "event_vs_other_units_gap_per_period": big_gap,
            "why_biased": "after-vs-before picks up seasonality and growth that hit every city; "
                          "event-vs-other-cities picks up that events went to the biggest cities"}


def estimate_events(ctx: AnalysisContext, estimator: str) -> dict[str, Any]:
    from ceh.components.events import event_paths, rank_p_values

    method = EVENT_METHODS[estimator]
    plan = ctx.plan
    prim, run = _event_effect(ctx, plan.primary_metric, method, estimator)
    out: dict[str, Any] = {"primary": prim}
    if ctx.cache.get("primary_only"):
        return out
    out["secondary"] = [_event_effect(ctx, m, method, estimator)[0] for m in plan.secondary_metrics]
    out["guardrails"] = []
    for g in plan.guardrails:
        e = _event_effect(ctx, g.metric, method, estimator)[0]
        out["guardrails"].append({"effect": e, "margin": g.non_inferiority_margin,
                                  "passed": e.ci_low > g.non_inferiority_margin})
    out["event_study"] = event_paths(run)
    P = event_panel(ctx, [ctx.metric(plan.primary_metric).column])
    ranks = rank_p_values(run)
    rows = []
    for k, f in run.fits.items():
        top = sorted(f.weights.items(), key=lambda x: -x[1])[:3]
        rows.append({"unit": str(P.units[k]), "label": str(P.labels[k]), "stratum": str(P.stratum[k]),
                     "event_period": int(P.event[k] + ctx.df[ctx.roles["time"]].min()), "lag": int(P.lag[k]),
                     "window_periods": len(f.path_t[f.path_t >= f.g]), "actual": f.post_actual,
                     "counterfactual": f.post_cf, "effect": f.level,
                     "relative_pct": 100 * (f.ratio - 1) if not run.rate else None,
                     "pre_fit_error_pct": 100 * f.pre_rmspe, "rank_p_value": ranks[k],
                     "top_comparison_units": [{"label": str(P.labels[d]), "weight": v} for d, v in top]})
    out["by_unit"] = sorted(rows, key=lambda r: r["event_period"])
    out["segments"] = []
    out["naive"] = naive_before_after(ctx, plan.primary_metric)
    if not run.rate:
        # what the comparison did on its own over the same periods: counterfactual vs. the unit's pre level
        from ceh.components.events import window_from

        w = window_from(plan)
        # Pooled like the estimate, on the naive comparison's baseline weeks (the window length just before the
        # anticipation window), so that (1 + naive) = (1 + comparison change) x (1 + effect) exactly.
        a_post = base = cf_post = 0.0
        for f in run.fits.values():
            post = f.path_t >= f.g
            n = int(post.sum())
            b = (f.path_t < f.g - w.anticipation) & (f.path_t >= f.g - w.anticipation - n)
            a_post += f.post_actual
            cf_post += f.post_cf
            base += f.actual[b].mean() * n
        out["naive"]["relative_pct"] = 100 * (a_post / base - 1)
        out["naive"]["estimate"] = (a_post - base) / len(run.fits)
        out["naive"]["comparison_change_pct"] = 100 * (cf_post / base - 1)
    return out


@register_estimator("did_permutation")
def estimate_did_permutation(ctx: AnalysisContext) -> dict[str, Any]:
    return estimate_events(ctx, "did_permutation")


@register_estimator("synthetic_control")
def estimate_synthetic_control(ctx: AnalysisContext) -> dict[str, Any]:
    return estimate_events(ctx, "synthetic_control")
