"""Technical readout for event designs (a few business-chosen units, e.g. brand events in cities).

Same rules as `ceh.report`: every number is formatted from stored engine results, and the same
`assess()` decides whether the result is decision-grade.
"""

from __future__ import annotations

from typing import Any

from ceh.harness.contracts import DesignSpec, MetricSpec, PlanRecord, Status


def _n(x: float, d: int = 0) -> str:
    return f"{x:+,.{d}f}"


def _pct(x: float | None, d: int = 1) -> str:
    return "-" if x is None else f"{x:+.{d}f}%"


def is_rate(e: dict[str, Any]) -> bool:
    return (e.get("detail") or {}).get("relative_ci_pct") is None


def fmt_effect(e: dict[str, Any]) -> str:
    if is_rate(e):
        return f"{e['estimate']:+.3f} (95% CI {e['ci_low']:+.3f} to {e['ci_high']:+.3f})"
    rc = e["detail"]["relative_ci_pct"]
    return (f"{_n(e['estimate'])} (95% CI {_n(e['ci_low'])} to {_n(e['ci_high'])}), "
            f"{_pct(e['relative_pct'])} (95% CI {_pct(rc[0])} to {_pct(rc[1])})")


def period_label(meta: dict, t: int) -> str:
    labels = meta.get("period_labels") or {}
    return str(labels.get(str(t), t))


def cost_per_outcome(plan, prim: dict[str, Any]) -> dict[str, Any] | None:
    """Spend per treated unit / incremental outcomes per treated unit, for point and CI bounds."""
    c = getattr(plan, "cost", None)
    if c is None or is_rate(prim):
        return None
    spend = c.cost_per_treated_unit_k * 1000
    f = lambda v: spend / v if v > 0 else None
    return {"point": f(prim["estimate"]), "best": f(prim["ci_high"]), "worst": f(prim["ci_low"]),
            "spend": spend, "benchmark": c.benchmark_cost_per_outcome, "benchmark_label": c.benchmark_label,
            "spend_label": c.spend_label}


def _money(x: float | None) -> str:
    return "unbounded" if x is None else f"${x:,.0f}"


COST_CAP = 10  # past 10x the benchmark the exact upper cost adds nothing to the decision


def cost_range(cpo: dict[str, Any], money=_money) -> str:
    """'$619 to $2,000', or '$619 to more than $10,000' when the low end of the effect is near zero."""
    worst, bench = cpo["worst"], cpo["benchmark"]
    if worst is None:
        hi = "unbounded (the effect could be zero)"
    elif bench and worst > COST_CAP * bench:
        hi = f"more than {money(COST_CAP * bench)}"
    else:
        hi = money(worst)
    return f"{money(cpo['best'])} to {hi}"


def render_events(rec: PlanRecord, catalog: dict[str, MetricSpec], design: DesignSpec, meta: dict,
                  ledger: list[dict], siblings: list[dict] | None = None) -> str:
    from ceh.report import assess

    p, est = rec.plan, rec.estimates
    prim = est["primary"]
    a = assess(rec)
    grade = a["decision_grade"]
    roles = meta.get("roles", {})
    un, ups, pn = roles.get("unit_noun", "unit"), roles.get("unit_plural", "units"), roles.get("period_noun", "period")
    spec = catalog[p.primary_metric]
    L: list[str] = []
    L.append(f"# {p.title}")
    L.append("")
    L.append(f"> **Question:** {p.question}  ")
    L.append(f"> **Decision it informs:** {p.decision}  ")
    L.append(f"> Plan `{rec.plan_id}` v{rec.version} · hash `{rec.plan_hash[:12]}` · data `{(rec.data_hash or '')[:12]}` · "
             f"approved by **{rec.approval.by if rec.approval else '-'}** · health confirmed by "
             f"**{rec.health_confirmation.by if rec.health_confirmation else '-'}** · synthetic data")
    L.append("")
    if not grade:
        why = []
        if a["overrides"]:
            why.append(f"checks overridden by a human: {sorted(a['overrides'])}")
        if a["failed_refutations"]:
            why.append(f"refutations failed: {a['failed_refutations']}")
        if a["failed_guardrails"]:
            why.append(f"guardrails breached their non-inferiority margin: {a['failed_guardrails']}")
        L.append("> [!WARNING]")
        L.append("> **NOT DECISION-GRADE.** " + "; ".join(why) + ". Treat the estimate below as biased until the "
                 "design issue is resolved.")
        L.append("")

    # ---------------------------------------------------------------- answer
    L.append("## Answer")
    L.append("")
    sig = prim["ci_low"] > 0 or prim["ci_high"] < 0
    n_t = prim["n_treated_units"]
    if grade:
        L.append(f"- **Effect of an event on {p.primary_metric}, per event {un} over its window:** {fmt_effect(prim)}; "
                 f"p={prim['p_value']:.3f} (permutation). "
                 + ("The interval excludes zero." if sig else "**The interval includes zero: not distinguishable "
                                                             "from no effect.**"))
        tot = prim["detail"]["total_ci"]
        L.append(f"- **Across all {n_t} event {ups}:** {_n(prim['detail']['total_over_event_units'])} "
                 f"{p.primary_metric} (95% CI {_n(tot[0])} to {_n(tot[1])}).")
    else:
        L.append(f"- **Biased estimate, do not use for the decision:** {fmt_effect(prim)}. The design's checks "
                 f"failed, so this mixes the event effect with differences that were already there.")
    cc = est.get("cross_check")
    if cc and grade:
        c = cc["primary"]
        agree = (c["ci_low"] <= prim["estimate"] <= c["ci_high"]) and (prim["ci_low"] <= c["estimate"] <= prim["ci_high"])
        L.append(f"- **Second method ({cc['design']}):** {fmt_effect(c)}. "
                 + ("The two designs agree." if agree else "**The two designs disagree; read both before deciding.**"))
    cpo = cost_per_outcome(p, prim)
    if cpo and grade:
        L.append(f"- **Cost per incremental {p.primary_metric.replace('_', ' ').rstrip('s')}:** {_money(cpo['point'])} "
                 f"(range {cost_range(cpo)}) at {_money(cpo['spend'])} "
                 f"{cpo['spend_label']}"
                 + (f"; benchmark {cpo['benchmark_label']}: {_money(cpo['benchmark'])} (valid only if it is also a "
                    "cost per incremental outcome, not a payment per outcome)." if cpo["benchmark"] else "."))
    mde = prim["detail"].get("mde_relative_pct")
    if mde is not None:
        L.append(f"- **Sensitivity:** with {n_t} event {ups} the smallest effect detectable with 80% power is about "
                 f"{mde:.1f}% of the window's volume.")
    L.append("")

    # ---------------------------------------------------------------- funnel and guardrails
    L.append("## Funnel (same design, each metric)")
    L.append("")
    L.append("| Metric | Tier | Effect per event " + un + " (95% CI) | p |")
    L.append("|---|---|---|---|")
    for e in [prim, *est.get("secondary", [])]:
        L.append(f"| {e['metric']} | {catalog[e['metric']].tier.value} | {fmt_effect(e)} | {e['p_value']:.3f} |")
    L.append("")
    if est.get("guardrails"):
        L.append("## Guardrails")
        L.append("")
        L.append("| Metric | Effect (95% CI) | Allowed harm | Result |")
        L.append("|---|---|---|---|")
        for g in est["guardrails"]:
            e = g["effect"]
            L.append(f"| {e['metric']} | {e['estimate']:+.4f} ({e['ci_low']:+.4f} to {e['ci_high']:+.4f}) | "
                     f"{g['margin']:+.4f} | {'PASS' if g['passed'] else '**FAIL**'} |")
        L.append("")

    # ---------------------------------------------------------------- what not to conclude
    L.append("## What this does *not* say")
    L.append("")
    nv = est["naive"]
    L.append(f"- **The naive comparison is wrong.** {p.primary_metric} in event {ups} rose {_pct(nv['relative_pct'])} "
             f"after the event vs. the {pn}s just before it, against {_pct(prim['relative_pct'])} from the design. "
             f"{nv['why_biased'].capitalize()}.")
    for s in est.get("secondary", []):
        if catalog[s["metric"]].tier.value == "activity":
            L.append(f"- **{s['metric']} is up {_pct(s['relative_pct'], 0)}.** Events inflate awareness directly; "
                     f"awareness is not new supply and is never the headline.")
    L.append(f"- This measures these events in these {ups}. Event {ups} were chosen by marketing (the biggest "
             f"{ups}), so the effect in a smaller {un} could differ.")
    L.append("")

    # ---------------------------------------------------------------- design
    L.append("## Design and estimand")
    L.append("")
    L.append(f"- **Design:** `{design.name}`: {design.summary}")
    L.append(f"- **Estimand:** {prim['estimand']}. Inference: {prim['detail']['inference']}.")
    w = getattr(p, "window", None)
    if w is not None:
        L.append(f"- **Pre-registered window:** compare with the {w.pre_periods} {pn}s before the event, skipping the "
                 f"{w.anticipation_periods} {pn}s just before it (announcement); measure {w.response_periods} {pn}s "
                 f"from the event on" + (f", plus {w.lag_multiplier} x the {un}'s activation lag for {p.primary_metric}"
                                         if getattr(spec, "uses_unit_lag", False) else "") + ".")
    L.append("")
    L.append(f"### By event {un}")
    L.append("")
    L.append(f"| {un.capitalize()} | Stratum | Event {pn} | Lag | Window | Actual | Counterfactual | Effect | Relative | "
             "Rank p | Main comparison units |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in est["by_unit"]:
        comp = ", ".join(f"{c['label']} {c['weight']:.2f}" for c in r["top_comparison_units"])
        L.append(f"| {r['label']} | {r['stratum']} | {period_label(meta, r['event_period'])} | {r['lag']} | "
                 f"{r['window_periods']} | {r['actual']:,.0f} | {r['counterfactual']:,.0f} | {_n(r['effect'])} | "
                 f"{_pct(r['relative_pct'])} | {r['rank_p_value']:.2f} | {comp} |")
    L.append("")
    L.append(f"_Per-{un} rank p: share of placebo {ups} at the same window whose post/pre fit-error ratio is at least "
             f"as large (Abadie). With about {len(est['by_unit'])} {ups}, single-{un} results are noisy; the pooled "
             f"estimate above is the confirmatory one._")
    L.append("")
    L.append(f"### Gap by {pn} relative to the event (average over event {ups})")
    L.append("")
    L.append(f"| {pn.capitalize()}s from event | Event {ups} | Actual | Counterfactual | Gap | Placebo 90% band |")
    L.append("|---|---|---|---|---|---|")
    for r in est["event_study"]:
        band = (f"{r['placebo_lo']:+.3f} to {r['placebo_hi']:+.3f}" if is_rate(prim)
                else f"{100 * r['placebo_lo']:+.1f}% to {100 * r['placebo_hi']:+.1f}%")
        gap = f"{r['gap']:+.3f}" if is_rate(prim) else f"{_n(r['gap'], 1)} ({100 * r['gap_rel']:+.1f}%)"
        L.append(f"| {r['e']:+d} | {r['n_units']} | {r['actual']:,.1f} | {r['counterfactual']:,.1f} | {gap} | {band} |")
    L.append("")

    # ---------------------------------------------------------------- health & refutations
    L.append("## Health checks")
    L.append("")
    for c in rec.checks:
        mark = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}[c.status.value]
        ov = " (overridden by owner)" if c.name in a["overrides"] else ""
        L.append(f"- **{mark}{ov}** `{c.name}`: {c.summary}")
    for o in rec.overrides:
        L.append(f"  - Override `{o.check}` by {o.by}: {o.reason}")
    warn = [c.name for c in rec.checks if c.status == Status.WARN]
    if warn:
        L.append(f"- Warnings to keep in mind: {warn}")
    L.append("")
    L.append("**Untestable assumptions confirmed by the owner:** " + ", ".join(f"`{x}`" for x in rec.confirmed_assumptions))
    L.append("")
    L.append("## Refutations")
    L.append("")
    for r in rec.refutations:
        L.append(f"- **{'PASS' if r.passed else 'FAIL'}** `{r.name}`: {r.summary}")
    L.append("")
    if rec.deviations:
        L.append("## Deviations from the plan (exploratory, not confirmatory)")
        L.append("")
        for d in rec.deviations:
            L.append(f"- {d['at']}: {d['description']} (reason: {d['reason']})")
        L.append("")

    L.append("## Other plans on this dataset")
    L.append("")
    if siblings:
        L.append("Every plan drafted on the same data, so a reader can see whether results were shopped for:")
        L.append("")
        L.append("| Plan | Title | Primary metric | State | Created |")
        L.append("|---|---|---|---|---|")
        for sb in siblings:
            L.append(f"| `{sb['plan_id']}` | {sb['title']} | {sb['primary_metric']} | {sb['state']} | {sb['created_at']} |")
    else:
        L.append("None: this is the only plan drafted on this dataset.")
    L.append("")
    L.append("## Audit trail")
    L.append("")
    L.append("| Time (UTC) | Actor | Action |")
    L.append("|---|---|---|")
    for e in ledger:
        extra = e["payload"].get("by") or ""
        L.append(f"| {e['ts']} | {e['actor']}{' (' + extra + ')' if extra else ''} | {e['action']} |")
    L.append("")
    L.append("_Generated by the platform from stored results; the agent quotes these numbers and does not compute its "
             "own. Decision is recorded by the owner with `ceh decide`._")
    return "\n".join(L) + "\n"
