"""Executive brief for event designs (a few business-chosen units, e.g. brand events in cities).

Same rules as `ceh.brief`: every number is formatted from stored engine results, the same
`assess()` decides whether the result is decision-grade, and a flagged analysis gets a
do-not-use banner and no recommendation or cost figure.
"""

from __future__ import annotations

from typing import Any

from ceh.brief import _PAGE, _hbar, _scale, _status, _ticks, _whisker_h, h, theme_css
from ceh.harness.contracts import DesignSpec, MetricSpec, PlanRecord, Status
from ceh.report import assess
from ceh.report_events import cost_per_outcome, cost_range, is_rate, period_label


def _name(metric: str) -> str:
    return metric.replace("_", " ")


def _int(x: float, signed: bool = False) -> str:
    return f"{x:+,.0f}" if signed else f"{x:,.0f}"


def _usd(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.0f}"


def _p(x: float, d: int = 1, signed: bool = True) -> str:
    return f"{x:+.{d}f}%" if signed else f"{x:.{d}f}%"


CHECK_PLAIN = {
    "panel_complete": "Data is complete",
    "event_support": "Enough comparison cities for every event city",
    "pre_fit": "Each event city's synthetic twin tracked it before the event",
    "event_pretrends": "Event cities were not already pulling ahead before the event",
    "event_maturity": "Every event city has had time for new hosts to activate",
    "placebo_in_time": "Fake earlier event dates show no effect",
    "negative_control_events": "A metric the events cannot move did not move",
    "leave_one_out_donor": "The result does not hinge on one comparison city",
    "leave_one_out_unit": "The result does not hinge on one event city",
}

PROBLEM_PLAIN = {
    "event_pretrends": "The event cities were already growing faster than comparable cities before the events, so "
                       "the after-event gap cannot be credited to the events.",
    "pre_fit": "Some event cities could not be matched by comparable cities before the event, so their "
               "counterfactual is not credible.",
    "placebo_in_time": "Pretending the events happened earlier also produces an 'effect', so the method is picking up "
                       "something other than the events.",
    "negative_control_events": "The events appear to move a metric they cannot affect, a sign that something else "
                               "differs between event and comparison cities.",
    "event_maturity": "Too many new hosts are still in the registration pipeline to measure activations yet.",
    "leave_one_out_unit": "One event city drives the whole result.",
    "leave_one_out_donor": "The result depends on a single comparison city.",
}


COST_TIE = 0.10  # within +/-10% of the benchmark, cost per outcome is called "about the same"


def recommend_events(rec: PlanRecord, catalog: dict[str, MetricSpec], meta: dict) -> dict[str, Any]:
    """Deterministic analyst recommendation. The owner records the actual decision with `ceh decide`."""
    p, est = rec.plan, rec.estimates
    prim = est["primary"]
    a = assess(rec)
    ups = (meta.get("roles") or {}).get("unit_plural", "units")
    metric = _name(p.primary_metric)
    if not a["decision_grade"]:
        return {"verdict": "Do not decide from this analysis", "tone": "critical",
                "lines": ["Do not plan the event budget from these numbers.",
                          (f"Next step: pick the next event {ups} by coin flip within matched pairs of similar {ups} "
                           "(a randomized geo test), so the comparison is fair by design.")]}
    cpo = cost_per_outcome(p, prim)
    lines: list[str] = []
    if prim["ci_low"] > 0:
        bench = cpo["benchmark"] if cpo else None
        if cpo and bench and cpo["worst"] is not None and cpo["worst"] <= bench:
            verdict, tone = "Scale events", "good"
            lines.append(f"Events add {metric}, and even at the low end of the range each one costs less than "
                         f"{cpo['benchmark_label']} ({_usd(bench)}).")
        elif cpo and bench and cpo["best"] is not None and cpo["best"] > bench:
            verdict, tone = "Do not expand", "warning"
            lines.append(f"Events add {metric}, but even at the high end of the range each one costs more than "
                         f"{cpo['benchmark_label']} ({_usd(bench)}). Shift budget to the cheaper channel.")
        elif cpo and bench:
            n_t = prim["n_treated_units"]
            rng_txt = f"{_usd(cpo['point'])} each (range {cost_range(cpo, _usd)})"
            ratio = cpo["point"] / bench
            if ratio > 1 + COST_TIE:
                verdict = "Paid acquisition looks cheaper"
                lines.append(f"Events add {metric}, but at {rng_txt} they cost more than {cpo['benchmark_label']} "
                             f"({_usd(bench)}). {n_t} {ups} cannot rule out that events are cheaper, so do not expand "
                             "them on cost; if they matter for other reasons, test them first.")
            elif ratio >= 1 - COST_TIE:
                verdict = "Too close to call: test first"
                lines.append(f"Events add {metric}, at {rng_txt}: about the same as {cpo['benchmark_label']} "
                             f"({_usd(bench)}). {n_t} {ups} cannot tell which is cheaper.")
            else:
                verdict = "Expand as a test"
                lines.append(f"Events add {metric}, at {rng_txt}: cheaper than {cpo['benchmark_label']} "
                             f"({_usd(bench)}) at the estimate, but {n_t} {ups} cannot rule out that they cost more.")
            tone = "warning"
            lines.append(f"Run the next round as a randomized geo test: pair similar {ups} and pick the event "
                         f"{ups} by coin flip, so the next read is sharper and fair by design.")
        else:
            verdict, tone = "Scale events", "good"
            lines.append(f"Events add {metric}.")
    elif prim["ci_high"] < 0:
        verdict, tone = "Stop and investigate", "critical"
        lines.append(f"The events lowered {metric}. Pause and find out why before spending more.")
    else:
        mde = prim["detail"].get("mde_relative_pct")
        verdict, tone = "Hold", "warning"
        lines.append(f"No measurable change in {metric}." + (
            f" With {prim['n_treated_units']} event {ups} the design only detects lifts of about {mde:.0f}% or more, "
            f"so a smaller real effect is possible." if mde else ""))
    apps = [s for s in est.get("secondary", []) if catalog[s["metric"]].tier.value == "surrogate"]
    lags = sorted({r["lag"] for r in est.get("by_unit", [])})
    if apps and apps[0]["ci_low"] > 0:
        lines.append(f"{_name(apps[0]['metric']).capitalize()} respond within weeks ({_p(apps[0]['relative_pct'])}): "
                     f"use them as the early read next time, and confirm with activations once the "
                     f"{lags[-1] if lags else ''}-week registration pipeline clears.")
    for g in est.get("guardrails", []):
        if g["passed"]:
            lines.append(f"New-host quality held: {_name(g['effect']['metric'])} did not drop past the agreed "
                         f"tolerance.")
    return {"verdict": verdict, "tone": tone, "lines": lines, "cost": cpo}


# ------------------------------------------------------------------ charts


def chart_bars(rows: list[dict[str, Any]], fmt, aria: str) -> str:
    """Horizontal bars from zero with optional CI whiskers. rows: label, sub, value, lo, hi, cls, tip."""
    W, left, right, top, rh = 680, 250, 590, 8, 52
    H = top + rh * len(rows) + 28
    lo = min(0.0, *(r.get("lo", r["value"]) for r in rows))
    hi = max(0.0, *(r.get("hi", r["value"]) for r in rows))
    ticks = _ticks(lo, hi)
    x = _scale(ticks[0], ticks[-1], left, right)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{h(aria)}">']
    for t in ticks:
        s.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top}" y2="{H - 24}"/>'
                 f'<text class="tick" x="{x(t):.1f}" y="{H - 8}" text-anchor="middle">{h(fmt(t, tick=True))}</text>')
    s.append(f'<line class="axis" x1="{x(0):.1f}" x2="{x(0):.1f}" y1="{top}" y2="{H - 24}"/>')
    for i, r in enumerate(rows):
        yc = top + rh * i + rh / 2
        s.append(f'<text class="rowlabel" x="{left - 12}" y="{yc - 3:.1f}" text-anchor="end">{h(r["label"])}</text>'
                 f'<text class="rowsub" x="{left - 12}" y="{yc + 13:.1f}" text-anchor="end">{h(r["sub"])}</text>')
        s.append(_hbar(x(0), x(r["value"]), yc, 20, r["cls"], r["tip"]))
        end = max(x(r["value"]), x(0))
        if "lo" in r:
            s.append(_whisker_h(x(r["lo"]), x(r["hi"]), yc))
            end = max(end, x(r["hi"]))
        s.append(f'<text class="value" x="{end + 8:.1f}" y="{yc + 5:.1f}">{h(fmt(r["value"]))}</text>')
    s.append("</svg>")
    return "".join(s)


def chart_paths(rows: list[dict[str, Any]], anticipation: int, rate: bool, pn: str) -> str:
    """Average event unit vs its counterfactual, by period from the event: the classic synthetic-control view."""
    rows = sorted(rows, key=lambda r: r["e"])
    W, left, right, top, bottom = 680, 64, 664, 34, 250
    H = bottom + 44
    vals = [v for r in rows for v in (r["actual"], r["counterfactual"])]
    lo, hi = min(vals), max(vals)
    pad = 0.08 * (hi - lo or 1)
    ticks = _ticks(max(0.0, lo - pad) if not rate else lo - pad, hi + pad)
    y = _scale(ticks[0], ticks[-1], bottom, top)
    e0, e1 = rows[0]["e"], rows[-1]["e"]
    x = _scale(e0 - 0.5, e1 + 0.5, left, right)
    fmt = (lambda v: f"{v:.2f}") if rate else (lambda v: f"{v:,.0f}")
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Event units and their comparison by {pn} from the event">']
    s.append(f'<rect class="after-wash" x="{x(-0.5):.1f}" y="{top}" width="{right - x(-0.5):.1f}" height="{bottom - top}"/>')
    s.append(f'<rect class="antic" x="{x(-anticipation - 0.5):.1f}" y="{top}" width="{x(-0.5) - x(-anticipation - 0.5):.1f}" '
             f'height="{bottom - top}"/>')
    for t in ticks:
        s.append(f'<line class="grid" x1="{left}" x2="{right}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                 f'<text class="tick" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{h(fmt(t))}</text>')
    s.append(f'<line class="divider" x1="{x(-0.5):.1f}" x2="{x(-0.5):.1f}" y1="{top - 6}" y2="{bottom}"/>')
    s.append(f'<text class="region" x="{x(-0.5) - 10:.1f}" y="{top - 14}" text-anchor="end">Before the event</text>'
             f'<text class="region" x="{x(-0.5) + 10:.1f}" y="{top - 14}">After the event</text>')
    for key, cls in (("counterfactual", "pathB"), ("actual", "pathA")):
        pts = " ".join(f"{x(r['e']):.1f},{y(r[key]):.1f}" for r in rows)
        s.append(f'<polyline class="{cls}" points="{pts}"/>')
    for r in rows:
        tip = (f"{r['e']:+d} {pn}s from the event · event units {fmt(r['actual'])} · comparison "
               f"{fmt(r['counterfactual'])} · {r['n_units']} event units")
        c = "pt pre" if r["e"] < 0 else "pt post"
        s.append(f'<g class="{c}" tabindex="0" data-tip="{h(tip)}"><rect class="hit" x="{x(r["e"]) - 5:.1f}" y="{top}" '
                 f'width="10" height="{bottom - top}"/><circle cx="{x(r["e"]):.1f}" cy="{y(r["actual"]):.1f}" r="3"/></g>')
    for e in range(e0, e1 + 1):
        if e % 4 == 0:
            s.append(f'<text class="tick" x="{x(e):.1f}" y="{bottom + 18}" text-anchor="middle">{e:+d}</text>')
    s.append(f'<text class="axis-title" x="{(left + right) / 2:.1f}" y="{H - 4}" text-anchor="middle">'
             f'{pn.capitalize()}s from the event (shaded before 0: announcement window, excluded)</text>')
    s.append("</svg>")
    return "".join(s)


def chart_gap(rows: list[dict[str, Any]], anticipation: int, rate: bool, flagged: bool, pn: str) -> str:
    """Gap between event units and their counterfactual by period from the event, with the 90% band
    of the same average over placebo sets (what chance alone produces)."""
    rows = sorted(rows, key=lambda r: r["e"])
    W, left, right, top, bottom = 680, 64, 664, 34, 250
    H = bottom + 44
    k = 1 if rate else 100
    vals = [k * v for r in rows for v in (r["gap_rel"], r["placebo_lo"], r["placebo_hi"])]
    ticks = _ticks(min(0.0, *vals), max(0.0, *vals))
    y = _scale(ticks[0], ticks[-1], bottom, top)
    e0, e1 = rows[0]["e"], rows[-1]["e"]
    x = _scale(e0 - 0.5, e1 + 0.5, left, right)
    fmt = (lambda v: f"{v:+.2f}") if rate else (lambda v: f"{v:+.0f}%")
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Gap to the counterfactual by {pn} from the event">']
    s.append(f'<rect class="after-wash" x="{x(-0.5):.1f}" y="{top}" width="{right - x(-0.5):.1f}" height="{bottom - top}"/>')
    s.append(f'<rect class="antic" x="{x(-anticipation - 0.5):.1f}" y="{top}" width="{x(-0.5) - x(-anticipation - 0.5):.1f}" '
             f'height="{bottom - top}"/>')
    for t in ticks:
        s.append(f'<line class="grid" x1="{left}" x2="{right}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                 f'<text class="tick" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{h(fmt(t))}</text>')
    band = ([f"{x(r['e']):.1f},{y(k * r['placebo_hi']):.1f}" for r in rows]
            + [f"{x(r['e']):.1f},{y(k * r['placebo_lo']):.1f}" for r in reversed(rows)])
    s.append(f'<polygon class="band" points="{" ".join(band)}"/>')
    s.append(f'<line class="axis" x1="{left}" x2="{right}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>')
    s.append(f'<line class="divider" x1="{x(-0.5):.1f}" x2="{x(-0.5):.1f}" y1="{top - 6}" y2="{bottom}"/>')
    s.append(f'<text class="region" x="{x(-0.5) - 10:.1f}" y="{top - 14}" text-anchor="end">Before the event</text>'
             f'<text class="region" x="{x(-0.5) + 10:.1f}" y="{top - 14}">After the event</text>')
    cls = "gapline flag" if flagged else "gapline"
    pts = " ".join(f"{x(r['e']):.1f},{y(k * r['gap_rel']):.1f}" for r in rows)
    s.append(f'<polyline class="{cls}" points="{pts}"/>')
    for r in rows:
        tip = (f"{fmt(k * r['gap_rel'])} · {r['e']:+d} {pn}s from the event · chance band {fmt(k * r['placebo_lo'])} "
               f"to {fmt(k * r['placebo_hi'])} · {r['n_units']} event units")
        c = "pt pre" if r["e"] < 0 else ("pt post-flag" if flagged else "pt post")
        s.append(f'<g class="{c}" tabindex="0" data-tip="{h(tip)}"><rect class="hit" x="{x(r["e"]) - 5:.1f}" y="{top}" '
                 f'width="10" height="{bottom - top}"/><circle cx="{x(r["e"]):.1f}" cy="{y(k * r["gap_rel"]):.1f}" r="3"/></g>')
    for e in range(e0, e1 + 1):
        if e % 4 == 0:
            s.append(f'<text class="tick" x="{x(e):.1f}" y="{bottom + 18}" text-anchor="middle">{e:+d}</text>')
    s.append(f'<text class="axis-title" x="{(left + right) / 2:.1f}" y="{H - 4}" text-anchor="middle">'
             f'{pn.capitalize()}s from the event (shaded before 0: announcement window, excluded)</text>')
    s.append("</svg>")
    return "".join(s)


# ------------------------------------------------------------------ page


def render_events_brief(rec: PlanRecord, catalog: dict[str, MetricSpec], design: DesignSpec, meta: dict,
                        siblings: list[dict] | None = None, theme: str | None = None) -> str:
    p, est = rec.plan, rec.estimates
    prim, nv = est["primary"], est["naive"]
    a = assess(rec)
    grade = a["decision_grade"]
    rate = is_rate(prim)
    roles = meta.get("roles") or {}
    un, ups, pn = roles.get("unit_noun", "unit"), roles.get("unit_plural", "units"), roles.get("period_noun", "period")
    metric = _name(p.primary_metric)
    rec_ = recommend_events(rec, catalog, meta)
    n_t = prim["n_treated_units"]
    n_c = prim["n_units"] - n_t
    B: list[str] = []

    # ---- header
    badge = ('<span class="pill good">✓ Decision-grade</span>' if grade
             else '<span class="pill critical">✕ Not decision-grade</span>')
    dec = (f'<span class="decided"><strong>Decision:</strong> {h(rec.decision.rationale)}</span>' if rec.decision
           else f'<span>Decision to make: {h(p.decision)}</span>')
    B.append(f'<header><div class="eyebrow">Executive brief · synthetic data</div>'
             f'<h1>{h(p.title)}</h1><p class="question">{h(p.question)}</p>'
             f'<div class="meta">{badge}{dec}</div></header>')

    if not grade:
        why = [PROBLEM_PLAIN.get(c, f"Check '{c}' failed and was overridden by the owner.") for c in sorted(a["overrides"])]
        why += [PROBLEM_PLAIN.get(r, f"Refutation '{r}' failed.") for r in a["failed_refutations"]]
        why += [f"{_name(g).capitalize()} got worse by more than the agreed tolerance." for g in a["failed_guardrails"]]
        B.append('<section class="banner critical"><h2>Do not use these numbers for the decision</h2><ul>'
                 + "".join(f"<li>{h(w)}</li>" for w in dict.fromkeys(why)) + "</ul></section>")

    # ---- hero + KPI row
    tot = prim["detail"]["total_ci"]
    if grade:
        rc = prim["detail"].get("relative_ci_pct")
        rel = f"{_p(prim['relative_pct'])} vs. no event (range {_p(rc[0])} to {_p(rc[1])}) · " if rc else ""
        B.append(f'<section class="hero"><div class="hero-label">Incremental {h(metric)} per event {h(un)}, over each '
                 f'{h(un)}\'s measurement window</div><div class="hero-value">{h(_int(prim["estimate"], True))}</div>'
                 f'<div class="hero-sub">{h(rel)}95% range {h(_int(prim["ci_low"]))} to {h(_int(prim["ci_high"]))} · '
                 f'about {h(_int(prim["detail"]["total_over_event_units"]))} across {n_t} event {h(ups)} '
                 f'(range {h(_int(tot[0]))} to {h(_int(tot[1]))}) · {n_c} comparison {h(ups)}</div></section>')
        tiles = []
        cc = est.get("cross_check")
        if cc:
            c = cc["primary"]
            tiles.append(("Second method agrees" if c["ci_low"] <= prim["estimate"] <= c["ci_high"] else
                          "Second method differs", _int(c["estimate"], True),
                          (f"{(c.get('detail') or {}).get('method', cc['design'])}, range {_int(c['ci_low'])} to "
                           f"{_int(c['ci_high'])}")))
        for s in est.get("secondary", []):
            if catalog[s["metric"]].tier.value == "surrogate":
                tiles.append((f"{_name(s['metric']).capitalize()} (leading)", _p(s["relative_pct"]),
                              f"{_int(s['estimate'], True)} per event {un}"))
        cpo = rec_.get("cost")
        if cpo and cpo["point"]:
            tiles.append((f"Cost per incremental {metric.rstrip('s')}", _usd(cpo["point"]),
                          f"range {cost_range(cpo, _usd)}"
                          + (f"; {cpo['benchmark_label']} {_usd(cpo['benchmark'])}" if cpo["benchmark"] else "")))
        for g in est.get("guardrails", []):
            e = g["effect"]
            tiles.append((f"{_name(e['metric']).capitalize()} (guardrail)",
                          "✓ Within limit" if g["passed"] else "✕ Breached",
                          f"{100 * e['estimate']:+.1f} pts, allowed down to {100 * g['margin']:+.1f}"))
        B.append('<section class="kpis">' + "".join(
            f'<div class="tile"><div class="tile-label">{h(lbl)}</div><div class="tile-value">{h(v)}</div>'
            f'<div class="tile-sub">{h(sub)}</div></div>' for lbl, v, sub in tiles) + "</section>")

    # ---- recommendation
    B.append(f'<section class="rec {rec_["tone"]}"><div class="rec-kicker">Analyst recommendation · the analysis owner '
             f'decides</div><h2>{h(rec_["verdict"])}</h2><ul>' + "".join(f"<li>{h(x)}</li>" for x in rec_["lines"])
             + "</ul></section>")

    # ---- causal vs naive
    pf = lambda v, tick=False: _p(v, 0 if tick else 1)
    rows = [{"label": "Naive comparison", "sub": f"event {ups}, after vs. before", "value": nv["relative_pct"],
             "cls": "naive", "tip": f"{_p(nv['relative_pct'])}: event {ups} after the event vs. the {pn}s just before. "
                                    "Biased: it credits the event with the season."}]
    if not rate:
        rc = prim["detail"]["relative_ci_pct"]
        rows.append({"label": "Causal estimate" if grade else "Invalid estimate",
                     "sub": f"vs. comparable {ups} over the same {pn}s" if grade else f"{ups} were not comparable",
                     "value": prim["relative_pct"], "lo": rc[0], "hi": rc[1], "cls": "causal" if grade else "naive",
                     "tip": f"{_p(prim['relative_pct'])} · 95% range {_p(rc[0])} to {_p(rc[1])}"})
    ev = sorted(r["event_period"] for r in est["by_unit"])
    comp = nv.get("comparison_change_pct")
    why = (f"The naive comparison looks at event {ups} after the event against the {pn}s just before, and shows "
           f"{_p(nv['relative_pct'])}. But the events ran between {period_label(meta, ev[0])} and "
           f"{period_label(meta, ev[-1])}, and over the same {pn}s comparable {ups} without an event changed by "
           + (f"{_p(comp)} on their own (season and market growth). " if comp is not None else "a lot on their own. ")
           + f"Comparing each event {un} with a weighted mix of similar {ups} without an event, over the same {pn}s, "
           f"removes that. What remains is the event: {_p(prim['relative_pct'])}." if grade else
           f"The naive change ({_p(nv['relative_pct'])}) mixes the event with the season. In this analysis the fair "
           "comparison also failed its checks (see above), so neither number measures the events.")
    legend = ('<div class="legend"><span><i class="sw naive"></i>Biased comparison</span>'
              + ('<span><i class="sw causal"></i>Causal estimate (line = 95% range)</span>' if grade else "") + "</div>")
    B.append(f'<section class="card"><h2>Why the naive comparison is wrong</h2><p class="sub">{h(metric.capitalize())}, '
             f'% change over each event {h(un)}\'s window</p>{legend}{chart_bars(rows, pf, "Naive vs causal")}'
             f'<p>{h(why)}</p></section>')

    # ---- gap over time
    w = getattr(p, "window", None)
    antic = w.anticipation_periods if w else 2
    es = est["event_study"]
    if grade:
        cap = (f"Before the event, the gap between event {ups} and their synthetic comparison stays inside the shaded "
               f"band, the range chance alone produces for {ups} that had no event. After the event it rises above the "
               f"band, and keeps arriving for weeks: hosts in registration {ups} activate "
               f"{max(r['lag'] for r in est['by_unit'])} or so {pn}s after they apply. Late {pn}s average fewer {ups} "
               f"(only those with longer windows).")
    else:
        cap = (f"The event {ups} were already moving away from their comparison before the events, so the after-event "
               "gap cannot be read as the events' effect.")
    cmp_name = "synthetic comparison" if design.name == "synthetic_control" else "comparison"
    after = ("run above it: the space between the lines is the effect" if prim["ci_low"] > 0 else
             "run below it: the space between the lines is the effect" if prim["ci_high"] < 0 else
             "stay close to it: no gap larger than chance produces")
    path_cap = (f"Before the event the {cmp_name} (dashed) follows the event {ups} {pn} by {pn} through the season, "
                f"built only from {ups} without an event. After the event the event {ups} {after}." if grade else
                f"The event {ups} and their {cmp_name} already diverged before the events (see the checks), so the space "
                "between the lines after the event is not the events' effect.")
    path_legend = (f'<div class="legend"><span><i class="sw ink"></i>Event {h(ups)} (average)</span>'
                   f'<span><i class="sw causal"></i>{h(cmp_name.capitalize())} (dashed)</span></div>')
    B.append(f'<section class="card"><h2>{h(metric.capitalize())}: event {h(ups)} and their {h(cmp_name)}</h2>'
             f'<p class="sub">Average {h(metric)} per event {h(un)} per {h(pn)}</p>{path_legend}'
             f'{chart_paths(es, antic, rate, pn)}<p>{h(path_cap)}</p></section>')
    B.append(f'<section class="card"><h2>{h(metric.capitalize())}: gap to the {h(cmp_name)}, by '
             f'{h(pn)}</h2><p class="sub">Gap as % of the comparison; line = average over event {h(ups)}; band = 90% '
             f'range for {h(ups)} without an event</p>{chart_gap(es, antic, rate, not grade, pn)}<p>{h(cap)}</p></section>')

    # ---- funnel
    if grade and not rate:
        fun = [s for s in [*est.get("secondary", []), prim] if not is_rate(s)]
        order = {"activity": 0, "surrogate": 1, "business": 2}
        fun.sort(key=lambda s: order.get(catalog[s["metric"]].tier.value, 3))
        frows = [{"label": _name(s["metric"]).capitalize(), "sub": catalog[s["metric"]].tier.value,
                  "value": s["relative_pct"], "lo": s["detail"]["relative_ci_pct"][0],
                  "hi": s["detail"]["relative_ci_pct"][1],
                  "cls": "causal" if s["metric"] == p.primary_metric else "selection",
                  "tip": f"{_p(s['relative_pct'])} · 95% range {_p(s['detail']['relative_ci_pct'][0])} to "
                         f"{_p(s['detail']['relative_ci_pct'][1])}"} for s in fun]
        B.append(f'<section class="card"><h2>Where the effect fades down the funnel</h2><p class="sub">% change from the '
                 f'event, same design for each metric</p>{chart_bars(frows, pf, "Funnel effects")}'
                 f'<p>{h("Awareness jumps, applications follow, and only part of that becomes activated hosts. Searches and installs are never the headline: an event moves them by construction.")}</p></section>')

    # ---- by city
    if grade and not rate:
        crow = [{"label": r["label"], "sub": f"{r['stratum']} · {r['window_periods']}-{pn} window",
                 "value": r["relative_pct"], "cls": "causal",
                 "tip": f"{r['label']}: {_int(r['effect'], True)} {metric} ({_p(r['relative_pct'])}) · event "
                        f"{period_label(meta, r['event_period'])}"}
                for r in sorted(est["by_unit"], key=lambda r: -r["relative_pct"])]
        B.append(f'<section class="card"><h2>By event {h(un)}</h2><p class="sub">% change over each {h(un)}\'s window '
                 f'(single {h(ups)} are noisy; the pooled estimate above is the one to use)</p>'
                 f'{chart_bars(crow, pf, "Effect by event unit")}</section>')

    # ---- how we know
    items = []
    for c in rec.checks:
        ok = True if c.status == Status.PASS else (None if c.status == Status.WARN else False)
        over = " (overridden by the owner)" if c.name in a["overrides"] else ""
        detail = ""
        if c.name == "event_support" and c.status == Status.WARN:
            mde = (c.stats or {}).get("mde")
            detail = (f"only {n_t} event {ups}: lifts below about {100 * mde:.0f}% are hard to detect" if mde and not rate
                      else f"only {n_t} event {ups}")
        items.append(_status(ok, CHECK_PLAIN.get(c.name, c.name) + over, detail))
    for r in rec.refutations:
        items.append(_status(r.passed, CHECK_PLAIN.get(r.name, r.name)))
    if est.get("cross_check"):
        c = est["cross_check"]["primary"]
        agree = c["ci_low"] <= prim["estimate"] <= c["ci_high"] and prim["ci_low"] <= c["estimate"] <= prim["ci_high"]
        items.append(_status(agree, "A second, independent method gives the same answer",
                             f"{_int(c['estimate'], True)} vs. {_int(prim['estimate'], True)}"))
    for g in est.get("guardrails", []):
        items.append(_status(g["passed"], f"{_name(g['effect']['metric']).capitalize()} did not drop past the agreed "
                                          "tolerance"))
    who = rec.health_confirmation.by if rec.health_confirmation else "-"
    items.append(_status(True if rec.confirmed_assumptions else None,
                         f"{len(rec.confirmed_assumptions)} judgment calls the data cannot test were reviewed and "
                         "signed off", f"by {who}"))
    B.append('<section class="card"><h2>How we know</h2><ul class="checks">' + "".join(items) + "</ul></section>")

    # ---- what this does not say
    nots = []
    for s in est.get("secondary", []):
        if catalog[s["metric"]].tier.value == "activity":
            nots.append(f"{_name(s['metric']).capitalize()} rose {_p(s['relative_pct'], 0)}. An event raises awareness "
                        "by construction; awareness is not new supply.")
    cpo = cost_per_outcome(p, prim)
    if cpo and cpo["benchmark"]:
        one = _name(p.primary_metric).removesuffix("s")
        nots.append(f"Compare like with like: the {_usd(cpo['benchmark'])} benchmark has to be what the other channel "
                    f"spends per extra {one} it brings in, not what it pays per {one}. A sign-up bonus is also paid "
                    "to people who would have joined anyway, so its cost per extra one is higher than the bonus.")
    nots.append(f"Marketing chose the biggest {ups} for events. The effect in a smaller {un}, or of a different event "
                "format, could differ.")
    nots.append(f"Cumulative over each {un}'s window only: hosts who join later, or leave, are not counted.")
    if siblings:
        nots.append(f"{len(siblings)} other analysis plan(s) exist on this dataset; all are listed in the technical "
                    "report so results cannot be cherry-picked.")
    B.append('<section class="card"><h2>What this does not say</h2><ul>'
             + "".join(f"<li>{h(x)}</li>" for x in nots) + "</ul></section>")
    B.append(f'<footer><p><strong>Method.</strong> {h(design.summary)}</p></footer>')

    extra_css = (".antic{fill:var(--naive);opacity:.12}.band{fill:var(--causal);opacity:.10}"
                 ".gapline{fill:none;stroke:var(--causal);stroke-width:2.5;stroke-linejoin:round}"
                 ".gapline.flag{stroke:var(--naive)}.pathA{fill:none;stroke:var(--ink);stroke-width:2.2;stroke-linejoin:round}"
                 ".pathB{fill:none;stroke:var(--causal);stroke-width:2.2;stroke-dasharray:6 4;stroke-linejoin:round}"
                 ".sw.ink{background:var(--ink)}")
    return (_PAGE.replace("{{TITLE}}", h(p.title)).replace("{{THEME}}", extra_css + theme_css(theme))
            .replace("{{BODY}}", "\n".join(B)))
