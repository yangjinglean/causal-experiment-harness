"""Deterministic readout. Every number is formatted from stored engine results."""

from __future__ import annotations

from typing import Any

from ceh.components.estimators import roi
from ceh.harness.contracts import DesignSpec, MetricSpec, PlanRecord, Status


def _k(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.1f}k"


def _ci(e: dict[str, Any], fmt=_k) -> str:
    return f"{fmt(e['estimate'])} (95% CI {fmt(e['ci_low'])} to {fmt(e['ci_high'])})"


def _sig(e: dict[str, Any]) -> bool:
    return e["ci_low"] > 0 or e["ci_high"] < 0


def assess(rec: PlanRecord) -> dict[str, Any]:
    """Single definition of 'decision-grade', shared by the technical report and the executive brief."""
    overrides = {o.check for o in rec.overrides}
    failed_ref = [r.name for r in rec.refutations if not r.passed]
    failed_guard = [g["effect"]["metric"] for g in rec.estimates.get("guardrails", []) if not g["passed"]]
    return {"decision_grade": not overrides and not failed_ref and not failed_guard,
            "overrides": overrides, "failed_refutations": failed_ref, "failed_guardrails": failed_guard}


def render(rec: PlanRecord, catalog: dict[str, MetricSpec], design: DesignSpec, meta: dict,
           ledger: list[dict], siblings: list[dict] | None = None) -> str:
    if "by_unit" in rec.estimates:  # event designs (a few business-chosen units) have their own readout
        from ceh.report_events import render_events

        return render_events(rec, catalog, design, meta, ledger, siblings=siblings)
    p, est = rec.plan, rec.estimates
    prim = est["primary"]
    a = assess(rec)
    overrides, failed_ref, failed_guard = a["overrides"], a["failed_refutations"], a["failed_guardrails"]
    warn_checks = [c.name for c in rec.checks if c.status == Status.WARN]
    decision_grade = a["decision_grade"]
    prim_tier = catalog[p.primary_metric].tier.value
    L: list[str] = []
    L.append(f"# {p.title}")
    L.append("")
    L.append(f"> **Question:** {p.question}  ")
    L.append(f"> **Decision it informs:** {p.decision}  ")
    L.append(f"> Plan `{rec.plan_id}` v{rec.version} · hash `{rec.plan_hash[:12]}` · data `{(rec.data_hash or '')[:12]}` · "
             f"approved by **{rec.approval.by if rec.approval else '-'}** · health confirmed by "
             f"**{rec.health_confirmation.by if rec.health_confirmation else '-'}** · synthetic data")
    L.append("")
    if not decision_grade:
        L.append("> [!WARNING]")
        why = []
        if overrides:
            why.append(f"checks overridden by a human: {sorted(overrides)}")
        if failed_ref:
            why.append(f"refutations failed: {failed_ref}")
        if failed_guard:
            why.append(f"guardrails breached their non-inferiority margin: {failed_guard}")
        L.append("> **NOT DECISION-GRADE.** " + "; ".join(why) + ". Treat the estimate below as biased "
                 "until the design issue is resolved.")
        L.append("")

    # ---------------------------------------------------------------- answer
    L.append("## Answer")
    L.append("")
    sig = _sig(prim)
    rel = f", {prim['relative_pct']:+.1f}% of the pre-access level" if prim.get("relative_pct") is not None else ""
    if not decision_grade:
        L.append(f"- **Biased estimate, do not use for the decision:** {_ci(prim)} {p.primary_metric} per "
                 f"seller-quarter{rel}. The design's assumptions failed, so this mixes the AI effect with "
                 f"pre-existing differences between teams.")
        L.append("- **Recommended next step:** do not size the rollout or its budget from this. Either drop the affected waves "
                 "(logged as a deviation) or run a randomized rollout by manager team next quarter.")
    else:
        L.append(f"- **Effect of giving a team access to the AI assistant:** {_ci(prim)} {p.primary_metric} per "
                 f"seller-quarter{rel}. " + ("The interval excludes zero." if sig else
                                              "**The interval includes zero: not distinguishable from no effect.**"))
    if "per_adopter" in est and decision_grade:
        pa, ad = est["per_adopter"], est["adoption"]
        L.append(f"- **Per seller who actually uses it:** {_ci(pa)} per seller-quarter. Access raised usage by "
                 f"{ad['estimate']:.0%} of seller-quarters, so the per-user effect is the access effect divided "
                 f"by that uptake (assumes access only matters through use).")
    if p.roi and decision_grade and prim_tier in ("surrogate", "business"):
        # pipeline converts at the win rate; bookings are already closed revenue
        wr = p.roi.win_rate if prim_tier == "surrogate" else 1.0
        r = roi({"point": prim["estimate"], "low": prim["ci_low"], "high": prim["ci_high"]},
                wr, p.roi.gross_margin, p.roi.license_cost_per_seller_quarter_k)
        conv = f"a {p.roi.win_rate:.0%} win rate and " if prim_tier == "surrogate" else ""
        L.append(f"- **Business case:** at {conv}{p.roi.gross_margin:.0%} gross margin, "
                 f"each $1 of all-in tool cost (tokens + platform, "
                 f"${p.roi.license_cost_per_seller_quarter_k * 1000:,.0f} per seller with access per quarter) "
                 f"returns about **${r['point']:.1f}** in gross profit (range ${r['low']:.1f} to "
                 f"${r['high']:.1f}). Caveat: assumes AI-sourced pipeline converts at the average win rate; "
                 f"verify with bookings once they mature.")
    L.append("")

    # ---------------------------------------------------------------- what not to conclude
    L.append("## What this does *not* say")
    L.append("")
    nv = est["naive"]
    if "per_adopter" in est and est["per_adopter"]["estimate"] > 0 and decision_grade:
        ratio = nv["estimate"] / est["per_adopter"]["estimate"]
        L.append(f"- **The naive comparison is wrong.** Adopters beat non-adopters on {p.primary_metric} by "
                 f"{_k(nv['estimate'])} per quarter, about {ratio:.1f}x the causal per-user effect. Stronger "
                 f"sellers adopt first; that gap is mostly who they are, not what the tool does.")
    else:
        L.append(f"- **The naive comparison is also wrong.** Adopters beat non-adopters on {p.primary_metric} by "
                 f"{_k(nv['estimate'])} per quarter, which mostly reflects who adopts (stronger sellers).")
    for s in est.get("secondary", []):
        tier = catalog[s["metric"]].tier.value
        if tier == "activity":
            L.append(f"- **Activity is up {s['relative_pct']:+.0f}%** ({s['metric']}: {s['estimate']:+.0f} per "
                     f"seller-quarter). AI drafting inflates activity directly, so this is not evidence of "
                     f"business value and is never the headline.")
        elif tier == "business":
            spec = catalog[s["metric"]]
            L.append(f"- **{s['metric']}** ({spec.description}) is {_ci(s)}. Treat as directional: it matures "
                     f"{spec.maturity_lag_quarters} quarters after pipeline, so recent waves are not yet reflected.")
        else:
            L.append(f"- Secondary {s['metric']}: {_ci(s, lambda x: f'{x:,.3f}')}.")
    L.append("- This is the effect of access in these waves and teams. It does not promise the same lift "
             "for a different tool, a different sales motion or the full org at once.")
    L.append("")

    # ---------------------------------------------------------------- guardrails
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

    # ---------------------------------------------------------------- design
    L.append("## Design and estimand")
    L.append("")
    L.append(f"- **Design:** `{design.name}`: {design.summary}")
    L.append(f"- **Estimand:** {prim['estimand']}. Unit `{p.unit}`, clustered by `{p.cluster}` "
             f"({prim['n_units']} sellers, {prim['n_treated_units']} in teams that got access).")
    L.append("")
    L.append("### Event study (effect by quarters since access)")
    L.append("")
    L.append("| Quarters since access | Effect | 95% CI |")
    L.append("|---|---|---|")
    for row in est["event_study"]:
        if row["e"] == -1:
            continue
        L.append(f"| {row['e']:+d} | {_k(row['estimate'])} | {_k(row['ci_low'])} to {_k(row['ci_high'])} |")
    L.append("")
    L.append("_Leads (negative quarters) should be near zero if parallel trends holds; quarter -1 is the base._")
    L.append("")
    labels = meta.get("quarter_labels", {})
    L.append("### By rollout wave")
    L.append("")
    L.append("| Wave (access from) | Effect | 95% CI |")
    L.append("|---|---|---|")
    for row in est["by_wave"]:
        L.append(f"| {labels.get(str(row['wave_q']), row['wave_q'])} | {_k(row['estimate'])} | "
                 f"{_k(row['ci_low'])} to {_k(row['ci_high'])} |")
    L.append("")
    if est.get("segments"):
        L.append("### Pre-specified segments (Holm-adjusted)")
        L.append("")
        L.append("| Segment | Sellers | Effect | 95% CI | p (Holm) |")
        L.append("|---|---|---|---|---|")
        for s in est["segments"]:
            L.append(f"| {s['segment']} = {s['level']} | {s['n_units']} | {_k(s['estimate'])} | "
                     f"{_k(s['ci_low'])} to {_k(s['ci_high'])} | {s['p_holm']:.3f} |")
        L.append("")

    # ---------------------------------------------------------------- health & refutations
    L.append("## Health checks")
    L.append("")
    for c in rec.checks:
        mark = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}[c.status.value]
        ov = " (overridden by owner)" if c.name in overrides else ""
        L.append(f"- **{mark}{ov}** `{c.name}`: {c.summary}")
    for o in rec.overrides:
        L.append(f"  - Override `{o.check}` by {o.by}: {o.reason}")
    if warn_checks:
        L.append(f"- Warnings to keep in mind: {warn_checks}")
    L.append("")
    L.append("**Untestable assumptions confirmed by the owner:** " + ", ".join(f"`{a}`" for a in rec.confirmed_assumptions))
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

    # ---------------------------------------------------------------- forking paths
    L.append("## Other plans on this dataset")
    L.append("")
    if siblings:
        L.append("Every plan drafted on the same data, so a reader can see whether results were shopped for:")
        L.append("")
        L.append("| Plan | Title | Primary metric | Segments | State | Created |")
        L.append("|---|---|---|---|---|---|")
        for sb in siblings:
            L.append(f"| `{sb['plan_id']}` | {sb['title']} | {sb['primary_metric']} | {', '.join(sb['segments']) or '-'} "
                     f"| {sb['state']} | {sb['created_at']} |")
    else:
        L.append("None: this is the only plan drafted on this dataset.")
    L.append("")

    # ---------------------------------------------------------------- audit
    L.append("## Audit trail")
    L.append("")
    L.append("| Time (UTC) | Actor | Action |")
    L.append("|---|---|---|")
    for e in ledger:
        extra = e["payload"].get("by") or ""
        L.append(f"| {e['ts']} | {e['actor']}{' (' + extra + ')' if extra else ''} | {e['action']} |")
    L.append("")
    L.append("_Generated by the platform from stored results; the agent quotes these numbers and does not "
             "compute its own. Decision is recorded by the owner with `ceh decide`._")
    return "\n".join(L) + "\n"
