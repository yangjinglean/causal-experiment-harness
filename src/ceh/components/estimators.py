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
