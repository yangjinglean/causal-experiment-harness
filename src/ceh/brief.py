"""Executive brief: one self-contained HTML page for business stakeholders (VP, CRO, finance).

Same rule as the technical report: every number is formatted from stored engine results, never
written by the LLM, and the same `assess()` decides whether the result is decision-grade. A
flagged analysis gets a do-not-use banner and no recommendation, ROI or per-user number.

The page has no external assets (inline SVG + a few lines of JS for tooltips), so it can be
emailed, attached to a ticket, opened offline, or embedded in a Streamlit/Snowflake app later. A theme
(CEH_BRIEF_THEME, see THEMES) changes colours and type only; a themed page may load a web font and falls back
to system fonts offline.
"""

from __future__ import annotations

import math
import os
from html import escape
from typing import Any

from ceh.components.estimators import roi
from ceh.harness.contracts import DesignSpec, MetricSpec, PlanRecord, Status
from ceh.report import assess


def h(x: Any) -> str:
    return escape(str(x), quote=True)


def _name(metric: str) -> str:
    return metric.removesuffix("_k").replace("_", " ")


def _money(x: float, signed: bool = False) -> str:
    sign = "-" if x < 0 else ("+" if signed else "")
    return f"{sign}${abs(x):,.1f}k"


# ------------------------------------------------------------------ plain-language mappings

CHECK_PLAIN = {
    "panel_balanced": "Data is complete",
    "cohort_support": "Every rollout wave has a comparison group",
    "pretrends": "Teams were on the same trajectory before access",
    "outcome_maturity": "The metric has had time to show up",
    "adoption_first_stage": "Enough sellers used the tool to measure per-user value",
    "placebo_timing": "Fake rollout dates show no effect",
    "negative_control_outcome": "A metric the tool cannot move did not move",
}

PROBLEM_PLAIN = {
    "pretrends": "Teams that got access early were already pulling ahead before they had the tool, so the "
                 "after-access gap cannot be credited to the tool.",
    "placebo_timing": "Pretending the rollout happened earlier also produces an 'effect', so the method is "
                      "picking up something other than the tool.",
    "negative_control_outcome": "The tool appears to move a metric it cannot affect, a sign that something "
                                "else differs between teams.",
    "outcome_maturity": "Too much of the outcome has not happened yet to measure it.",
}


def recommend(rec: PlanRecord, catalog: dict[str, MetricSpec]) -> dict[str, Any]:
    """Deterministic analyst recommendation. The owner records the actual decision with `ceh decide`."""
    p, est = rec.plan, rec.estimates
    prim = est["primary"]
    a = assess(rec)
    metric = _name(p.primary_metric)
    if not a["decision_grade"]:
        return {"verdict": "Do not decide from this analysis", "tone": "critical",
                "lines": ["Do not size the rollout or its budget from these numbers.",
                          ("Next step: re-run on the waves whose pre-access trends match (logged as a deviation), "
                           "or randomize next quarter's rollout by manager team so the comparison is fair by "
                           "design.")]}
    lines: list[str] = []
    tier = catalog[p.primary_metric].tier.value
    r = None
    if p.roi and tier in ("surrogate", "business"):
        wr = p.roi.win_rate if tier == "surrogate" else 1.0
        r = roi({"point": prim["estimate"], "low": prim["ci_low"], "high": prim["ci_high"]},
                wr, p.roi.gross_margin, p.roi.license_cost_per_seller_quarter_k)
    if prim["ci_low"] > 0:
        if r is None or r["low"] >= 1:
            verdict, tone = "Scale", "good"
            lines.append(f"The tool raises {metric}, and even the low end of the range pays for the tool's all-in cost "
                         f"(tokens + platform).")
        else:
            verdict, tone = "Scale in stages", "warning"
            lines.append(f"The tool raises {metric}, but the low end of the range does not cover the tool's all-in cost "
                         f"(tokens + platform). "
                         f"Expand wave by wave and re-check once bookings mature.")
    elif prim["ci_high"] < 0:
        verdict, tone = "Stop and investigate", "critical"
        lines.append(f"Access lowered {metric}. Pause expansion and find out why before spending more.")
    else:
        verdict, tone = "Hold", "warning"
        lines.append(f"No measurable change in {metric} yet. Hold expansion; improve enablement and re-measure.")
    if "adoption" in est and prim["ci_low"] > 0:
        ad = est["adoption"]["estimate"]
        if ad < 0.8:
            lines.append(f"Adoption is the lever: only {ad:.0%} of sellers with access use it. Each extra active "
                         f"user is worth about {_money(est['per_adopter']['estimate'])} {metric} per quarter, "
                         f"so enablement is likely worth funding alongside the rollout.")
    segs = [s for s in est.get("segments", []) if s["ci_low"] > 0]
    if len(segs) >= 2:
        top = max(segs, key=lambda s: s["estimate"])
        lines.append(f"Prioritize {top['segment'].replace('_', ' ')} {top['level']} sellers first: largest effect "
                     f"({_money(top['estimate'])} per seller-quarter).")
    if "bookings_k" in p.secondary_metrics and tier == "surrogate":
        lines.append("Confirm with bookings in two quarters, when this pipeline has had time to close.")
    return {"verdict": verdict, "tone": tone, "lines": lines, "roi": r}


# ------------------------------------------------------------------ SVG helpers


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    span = hi - lo or 1.0
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start, stop = math.floor(lo / step) * step, math.ceil(hi / step) * step
    return [round(start + i * step, 10) for i in range(round((stop - start) / step) + 1)]


def _tick(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.{0 if float(x).is_integer() else 1}f}k"


def _scale(d0: float, d1: float, r0: float, r1: float):
    return lambda v: r0 + (v - d0) / (d1 - d0) * (r1 - r0)


def _hbar(x0: float, x1: float, yc: float, th: float, cls: str, tip: str) -> str:
    """Horizontal bar, square at the baseline, 4px rounded data end."""
    y, rr = yc - th / 2, min(4.0, abs(x1 - x0) / 2)
    if x1 >= x0:
        d = (f"M{x0:.1f},{y:.1f}H{x1 - rr:.1f}Q{x1:.1f},{y:.1f} {x1:.1f},{y + rr:.1f}V{y + th - rr:.1f}"
             f"Q{x1:.1f},{y + th:.1f} {x1 - rr:.1f},{y + th:.1f}H{x0:.1f}Z")
    else:
        d = (f"M{x0:.1f},{y:.1f}H{x1 + rr:.1f}Q{x1:.1f},{y:.1f} {x1:.1f},{y + rr:.1f}V{y + th - rr:.1f}"
             f"Q{x1:.1f},{y + th:.1f} {x1 + rr:.1f},{y + th:.1f}H{x0:.1f}Z")
    return f'<path class="mark {cls}" d="{d}" tabindex="0" data-tip="{h(tip)}"/>'


def _whisker_h(x_lo: float, x_hi: float, yc: float) -> str:
    return (f'<g class="whisker"><line x1="{x_lo:.1f}" x2="{x_hi:.1f}" y1="{yc:.1f}" y2="{yc:.1f}"/>'
            f'<line x1="{x_lo:.1f}" x2="{x_lo:.1f}" y1="{yc - 5:.1f}" y2="{yc + 5:.1f}"/>'
            f'<line x1="{x_hi:.1f}" x2="{x_hi:.1f}" y1="{yc - 5:.1f}" y2="{yc + 5:.1f}"/></g>')


def chart_compare(rows: list[dict[str, Any]]) -> str:
    """Bars from zero with optional CI whiskers. rows: label, sub, value, lo, hi, cls, tip."""
    W, left, right, top, rh = 680, 250, 590, 8, 52
    H = top + rh * len(rows) + 28
    lo = min(0.0, *(r.get("lo", r["value"]) for r in rows))
    hi = max(*(r.get("hi", r["value"]) for r in rows))
    ticks = _ticks(lo, hi)
    x = _scale(ticks[0], ticks[-1], left, right)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Comparison of estimates">']
    for t in ticks:
        s.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top}" y2="{H - 24}"/>'
                 f'<text class="tick" x="{x(t):.1f}" y="{H - 8}" text-anchor="middle">{h(_tick(t))}</text>')
    s.append(f'<line class="axis" x1="{x(0):.1f}" x2="{x(0):.1f}" y1="{top}" y2="{H - 24}"/>')
    for i, r in enumerate(rows):
        yc = top + rh * i + rh / 2
        s.append(f'<text class="rowlabel" x="{left - 12}" y="{yc - 3:.1f}" text-anchor="end">{h(r["label"])}</text>'
                 f'<text class="rowsub" x="{left - 12}" y="{yc + 13:.1f}" text-anchor="end">{h(r["sub"])}</text>')
        s.append(_hbar(x(0), x(r["value"]), yc, 20, r["cls"], r["tip"]))
        end = x(r["value"])
        if "lo" in r:
            s.append(_whisker_h(x(r["lo"]), x(r["hi"]), yc))
            end = max(end, x(r["hi"]))
        s.append(f'<text class="value" x="{end + 8:.1f}" y="{yc + 5:.1f}">{h(_money(r["value"]))}</text>')
    s.append("</svg>")
    return "".join(s)


def chart_event_study(rows: list[dict[str, Any]], flagged: bool) -> str:
    """Effect by quarters since access, dot + CI, with the before/after split marked."""
    rows = sorted(rows, key=lambda r: r["e"])
    W, left, right, top, bottom = 680, 64, 664, 34, 250
    H = bottom + 44
    lo = min(0.0, *(r["ci_low"] for r in rows))
    hi = max(0.0, *(r["ci_high"] for r in rows))
    ticks = _ticks(lo, hi)
    y = _scale(ticks[0], ticks[-1], bottom, top)
    n = len(rows)
    step = (right - left) / n
    xc = lambda i: left + step * (i + 0.5)
    split = next(i for i, r in enumerate(rows) if r["e"] >= 0)
    xs = left + step * split
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Effect by quarter relative to access">']
    s.append(f'<rect class="after-wash" x="{xs:.1f}" y="{top}" width="{right - xs:.1f}" height="{bottom - top}"/>')
    for t in ticks:
        s.append(f'<line class="grid" x1="{left}" x2="{right}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                 f'<text class="tick" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{h(_tick(t))}</text>')
    s.append(f'<line class="axis" x1="{left}" x2="{right}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>')
    s.append(f'<line class="divider" x1="{xs:.1f}" x2="{xs:.1f}" y1="{top - 6}" y2="{bottom}"/>')
    s.append(f'<text class="region" x="{xs - 10:.1f}" y="{top - 14}" text-anchor="end">Before access</text>'
             f'<text class="region" x="{xs + 10:.1f}" y="{top - 14}">After access</text>')
    for i, r in enumerate(rows):
        cx = xc(i)
        lbl = "ref" if r["e"] == -1 else f"{r['e']:+d}"
        s.append(f'<text class="tick" x="{cx:.1f}" y="{bottom + 18}" text-anchor="middle">{lbl}</text>')
        if r["e"] == -1:
            s.append(f'<circle class="refdot" cx="{cx:.1f}" cy="{y(0):.1f}" r="4.5" tabindex="0" '
                     f'data-tip="{h("Reference quarter (the last quarter before access): fixed at $0")}"/>')
            continue
        cls = "pre" if r["e"] < 0 else ("post-flag" if flagged else "post")
        when = (f"{-r['e']} quarter{'s' if r['e'] < -1 else ''} before access" if r["e"] < 0
                else f"{r['e']} quarter{'s' if r['e'] != 1 else ''} after access" if r["e"] > 0
                else "first quarter with access")
        tip = f"{_money(r['estimate'])} · {when} · 95% range {_money(r['ci_low'])} to {_money(r['ci_high'])}"
        s.append(f'<g class="pt {cls}" tabindex="0" data-tip="{h(tip)}">'
                 f'<rect class="hit" x="{cx - 14:.1f}" y="{top}" width="28" height="{bottom - top}"/>'
                 f'<line class="ci" x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(r["ci_low"]):.1f}" y2="{y(r["ci_high"]):.1f}"/>'
                 f'<circle cx="{cx:.1f}" cy="{y(r["estimate"]):.1f}" r="5"/></g>')
    s.append(f'<text class="axis-title" x="{(left + right) / 2:.1f}" y="{H - 4}" text-anchor="middle">'
             f'Quarters since the team got access</text>')
    s.append("</svg>")
    return "".join(s)


def chart_forest(groups: list[tuple[str, list[dict[str, Any]]]], overall: float) -> str:
    """Dot-and-whisker per group, sectioned (e.g. by tenure, by rollout wave)."""
    W, left, right, rh, sh = 680, 250, 640, 34, 30
    nrows = sum(len(g[1]) for g in groups)
    top = 10
    H = top + nrows * rh + len(groups) * sh + 30
    allv = [v for _, rows in groups for r in rows for v in (r["lo"], r["hi"])]
    ticks = _ticks(min(0.0, *allv), max(0.0, *allv))
    x = _scale(ticks[0], ticks[-1], left, right)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Effect by group">']
    for t in ticks:
        s.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top}" y2="{H - 24}"/>'
                 f'<text class="tick" x="{x(t):.1f}" y="{H - 8}" text-anchor="middle">{h(_tick(t))}</text>')
    s.append(f'<line class="axis" x1="{x(0):.1f}" x2="{x(0):.1f}" y1="{top}" y2="{H - 24}"/>')
    s.append(f'<line class="overall" x1="{x(overall):.1f}" x2="{x(overall):.1f}" y1="{top}" y2="{H - 24}"/>'
             f'<text class="rowsub" x="{x(overall) + 5:.1f}" y="{top + 10}">all sellers {h(_money(overall))}</text>')
    yy = top
    for title, rows in groups:
        yy += sh
        s.append(f'<text class="section" x="16" y="{yy - 10}">{h(title)}</text>')
        for r in rows:
            yc = yy + rh / 2
            s.append(f'<text class="rowlabel" x="{left - 12}" y="{yc + 5:.1f}" text-anchor="end">{h(r["label"])}</text>')
            tip = f"{_money(r['value'])} · {r['label']} · 95% range {_money(r['lo'])} to {_money(r['hi'])}"
            s.append(f'<g class="pt post" tabindex="0" data-tip="{h(tip)}">'
                     f'<rect class="hit" x="{left}" y="{yc - 14:.1f}" width="{right - left}" height="28"/>'
                     f'<line class="ci" x1="{x(r["lo"]):.1f}" x2="{x(r["hi"]):.1f}" y1="{yc:.1f}" y2="{yc:.1f}"/>'
                     f'<circle cx="{x(r["value"]):.1f}" cy="{yc:.1f}" r="5"/></g>')
            yy += rh
    s.append("</svg>")
    return "".join(s)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    th = "".join(f"<th>{h(c)}</th>" for c in headers)
    tr = "".join("<tr>" + "".join(f"<td>{h(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f'<details><summary>Show the numbers</summary><table><tr>{th}</tr>{tr}</table></details>'


def _status(ok: bool | None, label: str, detail: str = "") -> str:
    icon, cls = ("✓", "good") if ok else (("!", "warning") if ok is None else ("✕", "critical"))
    d = f'<span class="muted"> · {h(detail)}</span>' if detail else ""
    return f'<li><span class="badge {cls}" aria-hidden="true">{icon}</span><span>{h(label)}{d}</span></li>'


# ------------------------------------------------------------------ page


def render_brief(rec: PlanRecord, catalog: dict[str, MetricSpec], design: DesignSpec, meta: dict,
                 siblings: list[dict] | None = None, theme: str | None = None) -> str:
    if "by_unit" in rec.estimates:  # event designs (a few business-chosen units) have their own page
        from ceh.brief_events import render_events_brief

        return render_events_brief(rec, catalog, design, meta, siblings=siblings, theme=theme)
    p, est = rec.plan, rec.estimates
    prim, nv = est["primary"], est["naive"]
    a = assess(rec)
    grade = a["decision_grade"]
    metric = _name(p.primary_metric)
    rec_ = recommend(rec, catalog)
    labels = meta.get("quarter_labels", {})
    B: list[str] = []

    # ---- header
    badge = ('<span class="pill good">✓ Decision-grade</span>' if grade
             else '<span class="pill critical">✕ Not decision-grade</span>')
    # Before sign-off the header shows the pre-registered choice; after it, the owner's recorded decision.
    if rec.decision:
        dec = f'<span class="decided"><strong>Decision:</strong> {h(rec.decision.rationale)}</span>'
    else:
        dec = f'<span>Decision to make: {h(p.decision)}</span>'
    B.append(f'<header><div class="eyebrow">Executive brief · synthetic data · plan {h(rec.plan_id)} v{rec.version}</div>'
             f'<h1>{h(p.title)}</h1><p class="question">{h(p.question)}</p>'
             f'<div class="meta">{badge}{dec}</div></header>')

    # ---- not decision-grade banner
    if not grade:
        why = [PROBLEM_PLAIN.get(c, f"Check '{c}' failed and was overridden by {o.by}.")
               for c in sorted(a["overrides"]) for o in rec.overrides if o.check == c]
        why += [PROBLEM_PLAIN.get(r, f"Refutation '{r}' failed.") for r in a["failed_refutations"]]
        why += [f"{_name(g).capitalize()} got worse by more than the agreed tolerance." for g in a["failed_guardrails"]]
        B.append('<section class="banner critical"><h2>Do not use these numbers for the decision</h2><ul>'
                 + "".join(f"<li>{h(w)}</li>" for w in dict.fromkeys(why)) + "</ul></section>")

    # ---- hero + KPI row
    if grade:
        rel = f"{prim['relative_pct']:+.1f}% vs. before access · " if prim.get("relative_pct") is not None else ""
        B.append(f'<section class="hero"><div class="hero-label">Incremental {h(metric)} per seller per quarter from '
                 f'giving a team access to the AI assistant</div><div class="hero-value">{h(_money(prim["estimate"], True))}</div>'
                 f'<div class="hero-sub">{h(rel)}95% range {h(_money(prim["ci_low"]))} to {h(_money(prim["ci_high"]))}'
                 f' · {prim["n_treated_units"]:,} sellers with access, {prim["n_units"] - prim["n_treated_units"]:,} '
                 f'still waiting</div></section>')
        tiles = []
        if "per_adopter" in est:
            pa = est["per_adopter"]
            tiles.append(("Per seller who actually uses it", _money(pa["estimate"], True),
                          f"range {_money(pa['ci_low'])} to {_money(pa['ci_high'])}"))
            tiles.append(("Sellers with access who use it", f"{est['adoption']['estimate']:.0%}",
                          "of seller-quarters after access"))
        if rec_.get("roi"):
            r = rec_["roi"]
            tiles.append(("Gross profit per $1 of tool cost", f"${r['point']:.1f}",
                          f"range ${r['low']:.1f} to ${r['high']:.1f}"))
        for g in est.get("guardrails", []):
            e = g["effect"]
            tiles.append((f"{_name(e['metric']).capitalize()} (guardrail)",
                          "✓ Within limit" if g["passed"] else "✕ Breached",
                          f"{e['estimate']:+.4f}, allowed down to {g['margin']:+.4f}"))
        B.append('<section class="kpis">' + "".join(
            f'<div class="tile"><div class="tile-label">{h(lbl)}</div><div class="tile-value">{h(v)}</div>'
            f'<div class="tile-sub">{h(sub)}</div></div>' for lbl, v, sub in tiles) + "</section>")

    # ---- recommendation
    B.append(f'<section class="rec {rec_["tone"]}"><div class="rec-kicker">Analyst recommendation · the analysis owner decides'
             f'</div><h2>{h(rec_["verdict"])}</h2><ul>' + "".join(f"<li>{h(x)}</li>" for x in rec_["lines"])
             + "</ul></section>")

    # ---- causal vs naive
    pre_gap = (nv.get("detail") or {}).get("pre_access_gap")
    rows = [{"label": "Naive comparison", "sub": "users minus non-users, last 2 quarters",
             "value": nv["estimate"], "cls": "naive",
             "tip": f"{_money(nv['estimate'])}: the naive comparison of users with non-users. Biased: compares "
                    "different people."}]
    if pre_gap is not None:
        rows.append({"label": "Gap before anyone had the tool", "sub": "same future users vs. non-users",
                     "value": pre_gap, "cls": "selection",
                     "tip": f"{_money(pre_gap)}: future users were already ahead before access. "
                            "This part is who they are, not what the tool does."})
    causal_lbl = "Causal estimate" if grade else "Invalid estimate"
    if "per_adopter" in est and grade:
        pa = est["per_adopter"]
        rows.append({"label": f"{causal_lbl}: per active user", "sub": "effect of using the tool",
                     "value": pa["estimate"], "lo": pa["ci_low"], "hi": pa["ci_high"], "cls": "causal",
                     "tip": f"{_money(pa['estimate'])} per active user · 95% range {_money(pa['ci_low'])} to "
                            f"{_money(pa['ci_high'])}"})
    rows.append({"label": f"{causal_lbl}: per seller with access" if grade else "Invalid estimate: access",
                 "sub": "effect of giving a team access" if grade else "teams were not comparable",
                 "value": prim["estimate"], "lo": prim["ci_low"], "hi": prim["ci_high"],
                 "cls": "causal" if grade else "naive",
                 "tip": f"{_money(prim['estimate'])} per seller with access · 95% range {_money(prim['ci_low'])} "
                        f"to {_money(prim['ci_high'])}"})
    if grade and "per_adopter" in est and est["per_adopter"]["estimate"] > 0:
        ratio = nv["estimate"] / est["per_adopter"]["estimate"]
        why = (f"The naive comparison sets sellers who use the tool against sellers who don't, and shows a "
               f"{_money(nv['estimate'])} gap. That overstates the tool's value by about {ratio:.1f}x. Strong "
               f"sellers adopt first: the same future users were already ")
        why += (f"{_money(pre_gap)} ahead before anyone had the tool. " if pre_gap is not None else "ahead. ")
        why += ("Comparing each team with itself before and after access, against teams still waiting for "
                f"access, removes that difference. What remains is the tool: {_money(est['per_adopter']['estimate'])} "
                f"per active user.")
    else:
        why = (f"The naive gap ({_money(nv['estimate'])}) mostly reflects who adopts. In this analysis the "
               f"fair comparison also failed its checks (see above), so neither number measures the tool.")
    legend = ('<div class="legend"><span><i class="sw naive"></i>Biased comparison</span>'
              '<span><i class="sw selection"></i>Pre-existing difference</span>'
              + ('<span><i class="sw causal"></i>Causal estimate (line = 95% range)</span>' if grade else "")
              + "</div>")
    tbl = _table(["Measure", "Value", "95% range"],
                 [[r["label"], _money(r["value"]),
                   f"{_money(r['lo'])} to {_money(r['hi'])}" if "lo" in r else "-"] for r in rows])
    B.append(f'<section class="card"><h2>Why the naive comparison is wrong</h2>'
             f'<p class="sub">{h(metric.capitalize())}, $k per seller per quarter</p>{legend}'
             f'{chart_compare(rows)}<p>{h(why)}</p>{tbl}</section>')

    # ---- event study
    es = est["event_study"]
    leads = [r for r in es if r["e"] < -1]
    n_cross = sum(r["ci_low"] <= 0 <= r["ci_high"] for r in leads)
    if grade:
        how = "every interval crosses $0" if n_cross == len(leads) else f"{n_cross} of {len(leads)} intervals cross $0"
        cap = (f"Before access, the gap between teams that got access and teams still waiting stays near zero "
               f"({how}; the formal test passed): the groups were comparable. After access, the gap opens.")
    else:
        cap = ("The check that teams were on the same path before access failed (see How we know). When it fails, "
               "the after-access gap mixes the tool's effect with a trend that was already under way, so this chart "
               "cannot be read as the tool's effect.")
    tbl = _table(["Quarters since access", "Effect", "95% range"],
                 [[("reference" if r["e"] == -1 else f"{r['e']:+d}"), _money(r["estimate"]),
                   f"{_money(r['ci_low'])} to {_money(r['ci_high'])}"] for r in sorted(es, key=lambda r: r["e"])])
    B.append(f'<section class="card"><h2>{h(metric.capitalize())} gap vs. teams still waiting, by quarter</h2>'
             f'<p class="sub">$k per seller per quarter; dot = estimate, line = 95% range</p>'
             f'{chart_event_study(es, flagged=not grade)}<p>{h(cap)}</p>{tbl}</section>')

    # ---- segments and waves
    if grade:
        groups = []
        if est.get("segments"):
            groups.append(("By " + est["segments"][0]["segment"].replace("_", " "),
                           [{"label": f"{s['level']} ({s['n_units']:,} sellers)", "value": s["estimate"],
                             "lo": s["ci_low"], "hi": s["ci_high"]} for s in est["segments"]]))
        groups.append(("By rollout wave (access from)",
                       [{"label": labels.get(str(w["wave_q"]), str(w["wave_q"])), "value": w["estimate"],
                         "lo": w["ci_low"], "hi": w["ci_high"]} for w in est["by_wave"]]))
        flat = [(t, r) for t, rs in groups for r in rs]
        tbl = _table(["Group", "Effect", "95% range"],
                     [[f"{t}: {r['label']}", _money(r["value"]), f"{_money(r['lo'])} to {_money(r['hi'])}"]
                      for t, r in flat])
        note = ("Segments were chosen before looking at results and adjusted for multiple comparisons. "
                "Later waves have had less time with the tool, so their estimates are smaller and noisier.")
        B.append(f'<section class="card"><h2>Effect by group</h2><p class="sub">$k {h(metric)} per seller per '
                 f'quarter; dot = estimate, line = 95% range</p>{chart_forest(groups, prim["estimate"])}'
                 f'<p>{h(note)}</p>{tbl}</section>')

    # ---- how we know
    items = []
    for c in rec.checks:
        ok = True if c.status == Status.PASS else (None if c.status == Status.WARN else False)
        over = " (overridden by the owner)" if c.name in a["overrides"] else ""
        items.append(_status(ok, CHECK_PLAIN.get(c.name, c.name) + over))
    for r in rec.refutations:
        items.append(_status(r.passed, CHECK_PLAIN.get(r.name, r.name)))
    for g in est.get("guardrails", []):
        items.append(_status(g["passed"], f"{_name(g['effect']['metric']).capitalize()} did not drop past the "
                                          f"agreed tolerance"))
    who = rec.health_confirmation.by if rec.health_confirmation else "-"
    items.append(_status(True if rec.confirmed_assumptions else None,
                         f"{len(rec.confirmed_assumptions)} judgment calls the data cannot test were reviewed and "
                         f"signed off", f"by {who}"))
    B.append('<section class="card"><h2>How we know</h2><ul class="checks">' + "".join(items) + "</ul></section>")

    # ---- what this does not say
    nots = []
    for s in est.get("secondary", []):
        tier = catalog[s["metric"]].tier.value
        if tier == "activity":
            nots.append(f"{_name(s['metric']).capitalize()} are up {s['relative_pct']:+.0f}%. The tool drafts "
                        f"emails, so activity rises by construction. It is not evidence of value and is never the "
                        f"headline.")
        elif tier == "business" and not grade:
            nots.append(f"{_name(s['metric']).capitalize()} are not reported: the same comparison problem applies.")
        elif tier == "business":
            nots.append(f"{_name(s['metric']).capitalize()}: {_money(s['estimate'], True)} per seller-quarter so far "
                        f"(range {_money(s['ci_low'])} to {_money(s['ci_high'])}). Directional only: they close "
                        f"{catalog[s['metric']].maturity_lag_quarters} quarters after pipeline, so recent waves are "
                        f"not reflected yet.")
    nots.append("This measures this tool, these teams and these quarters. It does not promise the same lift for a "
                "different tool, sales motion, or rolling out to everyone at once.")
    if siblings:
        nots.append(f"{len(siblings)} other analysis plan(s) exist on this dataset; all are listed in the technical "
                    f"report so results cannot be cherry-picked.")
    B.append('<section class="card"><h2>What this does not say</h2><ul>'
             + "".join(f"<li>{h(x)}</li>" for x in nots) + "</ul></section>")

    # ---- footer
    # Audit identifiers (plan, data and report hashes, sign-offs) live in the technical report, not here.
    B.append(f'<footer><p><strong>Method.</strong> {h(design.summary)}</p></footer>')

    return (_PAGE.replace("{{TITLE}}", h(p.title)).replace("{{THEME}}", theme_css(theme))
            .replace("{{BODY}}", "\n".join(B)))


# ------------------------------------------------------------------ themes
# Presentation only: a theme overrides CSS variables and a few surfaces, never content. The harness renders
# the brief without a theme argument, so the theme comes from CEH_BRIEF_THEME (set it before starting the
# agent or the demo script); unknown names fall back to the default.

THEMES: dict[str, str] = {
    "default": "",
    "snowflake": """
.viz-root{--page:#F6F9FA;--surface:#FFFFFF;--ink:#000000;--ink2:#3d4f59;--grid:#e1ebef;--axis:#b4c9d3;
--ring:rgba(20,86,120,.16);--causal:#145678;--selection:#2AB5E8;--naive:#8a9aa3;--wash:rgba(42,181,232,.10);
--brand:#2AB5E8;--band:#145678;--hi:#FB9F37}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{--page:#0b2a3b;--surface:#103a51;
--ink:#FFFFFF;--ink2:#c3d9e4;--grid:#1d5270;--axis:#3d7491;--causal:#2AB5E8;--naive:#9fb1ba;--wash:rgba(42,181,232,.12)}}
:root[data-theme="dark"] .viz-root{--page:#0b2a3b;--surface:#103a51;--ink:#FFFFFF;--ink2:#c3d9e4;--grid:#1d5270;
--axis:#3d7491;--causal:#2AB5E8;--naive:#9fb1ba;--wash:rgba(42,181,232,.12)}
body{font:16px/1.55 Overpass,system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:820px;gap:18px}
header,.hero{background:var(--band);color:#FFFFFF;border-radius:12px;border:0}
header{padding:24px 26px}
header .eyebrow,header .meta,.hero .hero-label,.hero .hero-sub{color:#d5e6ee}
header .meta .decided{color:#FFFFFF;font-size:16px}
header h1{font-size:30px}header .question{color:#FFFFFF}
header .pill,header .pill.good,header .pill.critical{background:#FFFFFF;border:0}
.hero{padding:22px 26px}.hero-label{font-size:16px}.hero-sub{font-size:14px}
.hero-value{color:var(--hi);font-size:60px}
section.card,.kpis{border-top:4px solid var(--brand)}
.mark.causal,.mark.causal-hi{fill:var(--hi)}.sw.causal{background:var(--hi)}
.tile-label,.tile-sub{font-size:13px}.tile-value{color:var(--causal);font-size:26px}
h2{font-size:20px}.sub,.legend,.tick,.rowsub,.axis-title{font-size:13px}
""",
    # Marketplace palette: coral brand, warm grey ink, a light coral wash for the page; teal highlights the
    # causal estimate so it never reads as the brand colour.
    "airbnb": """
.viz-root{--page:#FFF6F8;--surface:#FFFFFF;--ink:#393939;--ink2:#6f6f6f;--grid:#f1e4e7;--axis:#d9c3c8;
--ring:rgba(248,56,92,.16);--causal:#00A699;--selection:#FC9AAE;--naive:#b0a8aa;--wash:rgba(248,56,92,.06);
--brand:#F8385C;--band:#F8385C;--hi:#00A699}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{--page:#1d1416;--surface:#2a1d20;
--ink:#FFFFFF;--ink2:#d6c4c8;--grid:#4a3136;--axis:#6b474e;--causal:#2fc4b6;--naive:#a99da0;--wash:rgba(248,56,92,.10)}}
:root[data-theme="dark"] .viz-root{--page:#1d1416;--surface:#2a1d20;--ink:#FFFFFF;--ink2:#d6c4c8;--grid:#4a3136;
--axis:#6b474e;--causal:#2fc4b6;--naive:#a99da0;--wash:rgba(248,56,92,.10)}
body{font:16px/1.55 "Nunito Sans",system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:820px;gap:18px}
header,.hero{border-radius:16px;border:0}
header{padding:24px 26px;background:rgba(248,56,92,.70);color:var(--ink)}
header .eyebrow,header .meta{color:var(--ink)}
header .meta .decided{color:var(--ink);font-size:16px}
header h1{font-size:30px;font-weight:800;color:var(--ink)}header .question{color:var(--ink)}
header .pill,header .pill.good,header .pill.critical{background:#FFFFFF;border:0}
.hero{padding:22px 26px;background:#393939;color:#FFFFFF}.hero-label{font-size:16px}.hero-sub{font-size:14px}
.hero .hero-label,.hero .hero-sub{color:#e6e6e6}
.hero-value{color:#FFFFFF;font-size:60px;font-weight:800}
section{border-radius:16px}
section.card,.kpis{border-top:4px solid var(--brand)}
.tile-label,.tile-sub{font-size:13px}.tile-value{color:var(--causal);font-size:26px;font-weight:800}
h2{font-size:20px;font-weight:800}.sub,.legend,.tick,.rowsub,.axis-title{font-size:13px}
@media print{body{zoom:.7}main{gap:8px}section svg{max-height:240px}section svg[aria-label="Effect by event unit"]{max-height:none}}
""",
}


def theme_css(theme: str | None = None) -> str:
    name = (theme or os.environ.get("CEH_BRIEF_THEME") or "default").strip().lower()
    css = THEMES.get(name, "")
    if name == "snowflake":  # web font, falls back to system-ui offline
        css = "@import url('https://fonts.googleapis.com/css2?family=Overpass:wght@400;600;800&display=swap');" + css
    if name == "airbnb":
        css = "@import url('https://fonts.googleapis.com/css2?family=Nunito+Sans:wght@400;600;800&display=swap');" + css
    return css


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{TITLE}}</title>
<style>
.viz-root{color-scheme:light;--page:#f9f9f9;--surface:#ffffff;--ink:#191919;--ink2:#666666;--grid:#e7e7e7;
--axis:#c2c2c2;--ring:rgba(11,11,11,.10);--causal:#257de0;--selection:#f47230;--naive:#a3a3a3;--wash:rgba(37,125,224,.06);
--good:#0aac23;--good-ink:#006c10;--warning:#fbb315;--critical:#dc3c3d;--crit-wash:rgba(220,60,61,.07);
--warn-wash:rgba(251,179,21,.10);--good-wash:rgba(10,172,35,.07)}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--page:#0b0b0b;
--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--ring:rgba(255,255,255,.10);
--causal:#338ced;--selection:#e76624;--naive:#7a7a7a;--wash:rgba(51,140,237,.08);--good-ink:#53c556}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--axis:#474747;--ring:rgba(255,255,255,.10);--causal:#338ced;--selection:#e76624;--naive:#7a7a7a;
--wash:rgba(51,140,237,.08);--good-ink:#53c556}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.viz-root{background:var(--page);min-height:100vh;padding:32px 16px}
main{max-width:760px;margin:0 auto;display:flex;flex-direction:column;gap:16px}
header h1{font-size:28px;line-height:1.2;margin:6px 0 4px}
.eyebrow,.sub,.muted,.tile-label,.tile-sub,.hero-sub,.hero-label,.rec-kicker{color:var(--ink2)}
.eyebrow,.rec-kicker{font-size:12px;letter-spacing:.04em;text-transform:uppercase}
.question{margin:0 0 10px;font-size:17px}
.meta{display:flex;gap:12px;flex-wrap:wrap;align-items:center;color:var(--ink2);font-size:13px}
.meta .decided{color:var(--ink);font-size:15px}
.pill{border-radius:999px;padding:2px 10px;font-weight:600;font-size:13px;border:1px solid var(--ring)}
.pill.good{color:var(--good-ink);background:var(--good-wash)}.pill.critical{color:var(--critical);background:var(--crit-wash)}
section{background:var(--surface);border:1px solid var(--ring);border-radius:12px;padding:20px 22px}
h2{font-size:19px;margin:0 0 4px}
.sub{margin:0 0 8px;font-size:13px}
.hero-value{font-size:56px;font-weight:650;line-height:1.1;margin:6px 0}
.hero-label{font-size:14px}.hero-sub{font-size:13px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0;padding:0}
.tile{padding:16px 18px;border-left:1px solid var(--ring)}.tile:first-child{border-left:0}
.tile-label{font-size:12px}.tile-value{font-size:24px;font-weight:600;margin:2px 0}.tile-sub{font-size:12px}
.rec{border-left:4px solid var(--ink2)}.rec.good{border-left-color:var(--good)}.rec.warning{border-left-color:var(--warning)}
.rec.critical{border-left-color:var(--critical)}.rec h2{font-size:24px;margin:2px 0 6px}
.rec ul,.banner ul,section>ul{margin:6px 0 0;padding-left:20px}.rec li,.banner li{margin:4px 0}
.banner.critical{background:var(--crit-wash);border-color:var(--critical)}
.banner h2{color:var(--critical)}
svg{width:100%;height:auto;display:block;margin:6px 0 4px;font-family:inherit}
.grid{stroke:var(--grid);stroke-width:1}.axis{stroke:var(--axis);stroke-width:1}
.divider{stroke:var(--axis);stroke-width:1}.after-wash{fill:var(--wash)}
.overall{stroke:var(--ink2);stroke-width:1;opacity:.6}
.tick,.rowsub,.axis-title{fill:var(--ink2);font-size:12px;font-variant-numeric:tabular-nums}
.rowlabel{fill:var(--ink);font-size:13px}.value{fill:var(--ink);font-size:13px;font-weight:600}
.region{fill:var(--ink2);font-size:12px;font-weight:600}.section{fill:var(--ink);font-size:13px;font-weight:600}
.mark.causal{fill:var(--causal)}.mark.selection{fill:var(--selection)}.mark.naive{fill:var(--naive)}
.mark:hover,.mark:focus{opacity:.8;outline:none}
.whisker line{stroke:var(--ink);stroke-width:1.5}
.pt .hit{fill:transparent}.pt .ci{stroke-width:2;stroke-linecap:round}
.pt circle{stroke:var(--surface);stroke-width:2}
.pt.post .ci{stroke:var(--causal)}.pt.post circle{fill:var(--causal)}
.pt.pre .ci{stroke:var(--naive)}.pt.pre circle{fill:var(--naive)}
.pt.post-flag .ci{stroke:var(--naive)}.pt.post-flag circle{fill:var(--naive)}
.pt:hover circle,.pt:focus circle{r:6.5}.pt:focus{outline:none}
.refdot{fill:var(--surface);stroke:var(--ink2);stroke-width:2}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--ink2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px}
.sw.causal{background:var(--causal)}.sw.selection{background:var(--selection)}.sw.naive{background:var(--naive)}
.checks{list-style:none;padding:0}.checks li{display:flex;gap:10px;align-items:baseline;margin:6px 0}
.badge{display:inline-flex;justify-content:center;align-items:center;min-width:20px;height:20px;border-radius:50%;
font-size:12px;font-weight:700;color:#fff}.badge.good{background:var(--good)}.badge.critical{background:var(--critical)}
.badge.warning{background:var(--warning);color:#0b0b0b}
details{margin-top:8px;font-size:13px}summary{cursor:pointer;color:var(--ink2)}
table{border-collapse:collapse;margin-top:8px;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:left;padding:4px 8px;border-bottom:1px solid var(--grid)}th{color:var(--ink2);font-weight:600}
footer{font-size:12px;color:var(--ink2);padding:0 4px}
#tip{position:fixed;pointer-events:none;background:var(--surface);color:var(--ink);border:1px solid var(--ring);
border-radius:8px;padding:6px 10px;font-size:13px;box-shadow:0 4px 16px rgba(0,0,0,.12);max-width:320px;display:none;z-index:9}
@media print{.viz-root{padding:0;color-scheme:light}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
details,#tip{display:none}section,header{break-inside:avoid}
body{zoom:.8}main{gap:12px;max-width:none}section{padding:14px 18px}.tile-value{white-space:nowrap}}
@page{size:letter;margin:0.5in}
</style>
<style>{{THEME}}</style></head>
<body><div class="viz-root"><main>
{{BODY}}
</main><div id="tip" role="tooltip"></div></div>
<script>
(function(){var t=document.getElementById('tip');
function show(e,el){t.textContent=el.getAttribute('data-tip');t.style.display='block';
var r=el.getBoundingClientRect(),x=e&&e.clientX!=null?e.clientX:r.left+r.width/2,y=e&&e.clientY!=null?e.clientY:r.top;
t.style.left=Math.min(x+12,window.innerWidth-t.offsetWidth-8)+'px';t.style.top=Math.max(y-t.offsetHeight-12,8)+'px';}
document.querySelectorAll('[data-tip]').forEach(function(el){
el.addEventListener('pointermove',function(e){show(e,el)});el.addEventListener('focus',function(){show(null,el)});
el.addEventListener('pointerleave',function(){t.style.display='none'});el.addEventListener('blur',function(){t.style.display='none'});});
})();
</script></body></html>
"""
