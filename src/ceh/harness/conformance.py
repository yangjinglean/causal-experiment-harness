"""Conformance suite (LOCKED harness module): statistical acceptance tests for components.

A component is trusted for decisions only if it passes these on simulated data with known truth.
The suite runs the *registered* estimator and checks, the same code the MCP server runs. The marketplace
suite (`run_events`) holds the event designs to the same thresholds. A passing run
writes a certificate bound to the hash of `src/ceh/components/`; the service refuses to produce results
if the component code changed since. Thresholds are fixed here, so an agent cannot pass by loosening
them; it can only improve the component. No LLM is involved.

    uv run ceh conform --sims 200
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import ceh.components.checks
import ceh.components.estimators
import ceh.components.refuters  # noqa: F401  (registers the components under test)
from ceh.harness.contracts import MeasurementPlan, Status
from ceh.harness.designs import DESIGNS
from ceh.harness.registry import CHECKS, ESTIMATORS, REFUTERS, AnalysisContext
from ceh.packs.gtm.simulator import SimConfig, simulate

THRESHOLDS = {
    "coverage_min": 0.92,  # nominal 95% CI must cover the truth at least this often
    "coverage_max": 0.98,
    "abs_bias_max_in_se": 0.10,  # |mean bias| / mean SE
    "null_false_positive_max": 0.075,  # alpha = 0.05 plus Monte Carlo tolerance
    "pretrend_false_alarm_max": 0.10,  # clean data flagged as FAIL
    "pretrend_detection_min": 0.80,  # large targeted-rollout violation flagged as FAIL
}
ROLES = {"unit": "seller_id", "time": "q", "cohort": "access_q", "cluster": "manager_id", "uptake": "adopted"}


@dataclass
class Row:
    test: str
    value: float
    threshold: str
    passed: bool
    gated: bool = True


def _ctx(df) -> AnalysisContext:
    from ceh.harness.service import load_catalog

    plan = MeasurementPlan(title="conformance", question="-", decision="-", dataset_id="sim",
                           design="staggered_rollout", primary_metric="pipeline_k", owner="conformance",
                           guardrail_waiver="conformance run")
    return AnalysisContext(df=df, plan=plan, design=DESIGNS["staggered_rollout"], catalog=load_catalog(), roles=ROLES)


def _estimate(df) -> dict:
    return ESTIMATORS["cs_did"](_ctx(df))


def _pretrend_fails(df) -> bool:
    return CHECKS["pretrends"](_ctx(df)).status == Status.FAIL


def run(n_sims: int = 200) -> list[Row]:
    T = THRESHOLDS
    cov, cov_pa, bias, ses, null_rej, fa, det = [], [], [], [], [], [], []
    for s in range(n_sims):
        df, truth = simulate(SimConfig(seed=10_000 + s))
        est = _estimate(df)
        pr, pa = est["primary"], est["per_adopter"]
        tv = truth["pipeline_k"]["itt_per_seller_quarter"]
        cov.append(pr.ci_low <= tv <= pr.ci_high)
        bias.append(pr.estimate - tv)
        ses.append(pr.se)
        tpa = truth["pipeline_k"]["per_adopter_seller_quarter"]
        cov_pa.append(pa.ci_low <= tpa <= pa.ci_high)
        fa.append(_pretrend_fails(df))

        df0, _ = simulate(SimConfig(seed=20_000 + s, pipeline_effect=0.0))
        p0 = _estimate(df0)["primary"]
        null_rej.append(not (p0.ci_low <= 0 <= p0.ci_high))

        dfv, _ = simulate(SimConfig(scenario="pretrend_violation", seed=30_000 + s))
        det.append(_pretrend_fails(dfv))

    c, cpa = float(np.mean(cov)), float(np.mean(cov_pa))
    b = abs(float(np.mean(bias))) / float(np.mean(ses))
    fp, fal, dt = float(np.mean(null_rej)), float(np.mean(fa)), float(np.mean(det))
    rng = f"{T['coverage_min']:.2f}-{T['coverage_max']:.2f}"
    return [
        Row("cs_did ITT: 95% CI coverage of true effect", c, rng, T["coverage_min"] <= c <= T["coverage_max"]),
        Row("cs_did per-adopter (Wald): 95% CI coverage", cpa, rng, T["coverage_min"] <= cpa <= T["coverage_max"]),
        Row("cs_did ITT: abs(mean bias) / mean SE", b, f"<= {T['abs_bias_max_in_se']}", b <= T["abs_bias_max_in_se"]),
        Row("cs_did ITT: false-positive rate when true effect = 0", fp, f"<= {T['null_false_positive_max']}",
            fp <= T["null_false_positive_max"]),
        Row("pretrends check: false alarm on clean rollout", fal, f"<= {T['pretrend_false_alarm_max']}",
            fal <= T["pretrend_false_alarm_max"]),
        Row("pretrends check: detects large targeted rollout (momentum 0.05)", dt, f">= {T['pretrend_detection_min']}",
            dt >= T["pretrend_detection_min"]),
    ]


# ---------------------------------------------------------------- marketplace pack: event designs

EVENT_DESIGNS = ("synthetic_control", "did_permutation")


def _event_ctx(df, design: str) -> AnalysisContext:
    from ceh.harness.service import load_catalog, load_pack

    plan = MeasurementPlan(title="conformance", question="-", decision="-", dataset_id="sim", design=design,
                           unit="city_week", cluster="city_id", primary_metric="new_hosts", owner="conformance",
                           guardrail_waiver="conformance run", estimand="ATT_event", report_per_adopter=False)
    return AnalysisContext(df=df, plan=plan, design=DESIGNS[design], catalog=load_catalog("marketplace"),
                           roles=load_pack("marketplace")["roles"], cache={"primary_only": True})


def _flagged(ctx: AnalysisContext) -> bool:
    """The design's defences against business-chosen timing: pre-trend check FAIL or placebo-in-time fails."""
    return (CHECKS["event_pretrends"](ctx).status == Status.FAIL
            or not REFUTERS["placebo_in_time"](ctx).passed)


def run_events(n_sims: int = 200) -> list[Row]:
    """Same thresholds, on the marketplace simulator: few business-chosen cities, compliance lags, seasonality.
    The violation is marketing picking cities that were already growing (targeted_growth)."""
    from ceh.packs.marketplace import simulator as msim

    T = THRESHOLDS
    acc = {d: {"cov": [], "bias": [], "se": [], "null": [], "fa": [], "det": []} for d in EVENT_DESIGNS}
    for s in range(n_sims):
        df, truth = msim.simulate(msim.SimConfig(seed=60_000 + s))
        tv = truth["new_hosts"]["att_per_treated_unit"]
        df0, _ = msim.simulate(msim.SimConfig(scenario="null_events", seed=70_000 + s))
        dfv, _ = msim.simulate(msim.SimConfig(scenario="targeted_growth", seed=80_000 + s))
        for d in EVENT_DESIGNS:
            a, est = acc[d], ESTIMATORS[DESIGNS[d].estimator]
            ctx = _event_ctx(df, d)
            pr = est(ctx)["primary"]
            a["cov"].append(pr.ci_low <= tv <= pr.ci_high)
            a["bias"].append(pr.estimate - tv)
            a["se"].append(pr.se)
            a["fa"].append(_flagged(ctx))
            p0 = est(_event_ctx(df0, d))["primary"]
            a["null"].append(not (p0.ci_low <= 0 <= p0.ci_high))
            a["det"].append(_flagged(_event_ctx(dfv, d)))
    rng = f"{T['coverage_min']:.2f}-{T['coverage_max']:.2f}"
    rows = []
    for d in EVENT_DESIGNS:
        a = acc[d]
        c, fp = float(np.mean(a["cov"])), float(np.mean(a["null"]))
        b = abs(float(np.mean(a["bias"]))) / float(np.mean(a["se"]))
        fal, dt = float(np.mean(a["fa"])), float(np.mean(a["det"]))
        rows += [
            Row(f"{d} (marketplace): 95% CI coverage of true effect", c, rng,
                T["coverage_min"] <= c <= T["coverage_max"]),
            Row(f"{d} (marketplace): abs(mean bias) / mean SE", b, f"<= {T['abs_bias_max_in_se']}",
                b <= T["abs_bias_max_in_se"]),
            Row(f"{d} (marketplace): false-positive rate when true effect = 0", fp,
                f"<= {T['null_false_positive_max']}", fp <= T["null_false_positive_max"]),
            Row(f"{d} (marketplace): pre-trend check or placebo-in-time flags clean events", fal,
                f"<= {T['pretrend_false_alarm_max']}", fal <= T["pretrend_false_alarm_max"]),
            Row(f"{d} (marketplace): flags events placed in already-growing cities", dt,
                f">= {T['pretrend_detection_min']}", dt >= T["pretrend_detection_min"]),
        ]
    return rows


def events_naive(n_sims: int = 50) -> dict[str, float]:
    """For the write-up: the naive after-vs-before change in event cities vs the true relative effect."""
    from ceh.packs.marketplace import simulator as msim

    naive, true = [], []
    for s in range(n_sims):
        df, truth = msim.simulate(msim.SimConfig(seed=90_000 + s))
        ctx = _event_ctx(df, "synthetic_control")
        ctx.cache.pop("primary_only")
        naive.append(ESTIMATORS["synthetic_control"](ctx)["naive"]["relative_pct"])
        true.append(truth["new_hosts"]["relative_pct"])
    return {"mean_naive_pct": float(np.mean(naive)), "mean_true_pct": float(np.mean(true))}


def violation_power(n_sims: int = 100, momenta: tuple[float, ...] = (0.01, 0.02, 0.03, 0.05)) -> list[dict]:
    """Informational: how often the pre-trend check catches smaller violations, and how biased the
    estimate is when it does not. Pre-trend tests are weak evidence; the design also relies on the
    owner-confirmed `rollout_not_targeted` assumption."""
    out = []
    for m in momenta:
        caught, rel_bias = [], []
        for s in range(n_sims):
            df, truth = simulate(SimConfig(scenario="pretrend_violation", seed=50_000 + s, momentum=m))
            caught.append(_pretrend_fails(df))
            tv = truth["pipeline_k"]["itt_per_seller_quarter"]
            rel_bias.append((_estimate(df)["primary"].estimate - tv) / tv)
        out.append({"momentum": m, "detected": float(np.mean(caught)), "mean_relative_bias": float(np.mean(rel_bias))})
    return out


def naive_bias(n_sims: int = 50) -> dict[str, float]:
    """For the write-up: how wrong the dashboard comparison is, on average."""
    ratios = []
    for s in range(n_sims):
        df, truth = simulate(SimConfig(seed=40_000 + s))
        last = df[df.q >= df.q.max() - 1]
        gap = last[last.adopted == 1].pipeline_k.mean() - last[last.adopted == 0].pipeline_k.mean()
        ratios.append(gap / truth["pipeline_k"]["per_adopter_seller_quarter"])
    return {"mean_naive_over_true_per_adopter": float(np.mean(ratios))}


def to_markdown(rows: list[Row], n_sims: int, extra: dict[str, float], power: list[dict] | None = None,
                events_extra: dict[str, float] | None = None) -> str:
    L = [f"# Conformance results ({n_sims} simulated datasets per test)", "",
         ("Generated by `ceh conform`. It runs the registered estimator and checks (the same code the MCP "
          "server runs). Thresholds live in `src/ceh/harness/conformance.py` (locked). A passing run certifies "
          "the exact component code by hash."), "",
         "| Test | Value | Threshold | Result |", "|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r.test} | {r.value:.3f} | {r.threshold} | {'PASS' if r.passed else '**FAIL**'} |")
    naive = extra["mean_naive_over_true_per_adopter"]
    L += ["", f"Naive adopter-vs-non-adopter gap is on average **{naive:.1f}x** the true per-adopter effect.", ""]
    if events_extra:
        L += [(f"Marketplace: the naive after-vs-before change in event cities averages "
               f"**{events_extra['mean_naive_pct']:+.1f}%** against a true effect of "
               f"**{events_extra['mean_true_pct']:+.1f}%** (season and market growth)."), ""]
    if power:
        L += ["## How sensitive is the pre-trend check? (informational)", "",
              ("Teams in the first wave get extra quarterly growth of `momentum` (log points) before access. "
               "Small violations are often missed and still bias the estimate, which is why "
               "`rollout_not_targeted` is an owner-confirmed assumption and sensitivity bounds are on the roadmap."),
              "",
              "| Momentum per quarter | Detected | Mean bias of the estimate |", "|---|---|---|"]
        for p in power:
            L.append(f"| {p['momentum']:.2f} | {p['detected']:.0%} | {p['mean_relative_bias']:+.0%} |")
        L.append("")
    return "\n".join(L)
