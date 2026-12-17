"""Trace UI for the causal experiment harness (read-only).

    uv run streamlit run src/ceh/ui/app.py                      # reads the live harness home
    uv run streamlit run src/ceh/ui/app.py -- --home demo_home  # a scripted demo run

Shows the input (pre-registered plan), the trace (every agent step, human sign-off and blocked
attempt from the hash-chained ledger), intermediate outputs (checks, assumptions, refutations) and
the output (effects, executive brief). It has no sign-off buttons: approvals stay in the terminal.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from ceh.brief import CHECK_PLAIN, _money
from ceh.components.estimators import roi
from ceh.harness.contracts import PlanRecord, Status
from ceh.harness.designs import DESIGNS
from ceh.harness.registry import CHECKS, ESTIMATORS, REFUTERS
from ceh.harness.service import Service, ceh_home
from ceh.report import assess
from ceh.ui import conversation as C
from ceh.ui import trace as T

st.set_page_config(page_title="Causal Experiment Harness · Trace", page_icon="🧭", layout="wide")

CSS = """
<style>
.chips {display:flex; gap:6px; flex-wrap:wrap; margin:4px 0 12px 0}
.chip {padding:4px 10px; border-radius:14px; font-size:0.8rem; border:1px solid #d1d5db; color:#6b7280}
.chip.done {background:#dcfce7; border-color:#86efac; color:#166534}
.chip.current {background:#2563eb; border-color:#2563eb; color:white; font-weight:600}
.chip.human {border-style:dashed}
.arrow {color:#9ca3af; align-self:center}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- data source


def _default_home() -> str:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--home", default=None)
    args, _ = ap.parse_known_args(sys.argv[1:])
    return args.home or str(ceh_home())


home = st.sidebar.text_input("Harness home", value=_default_home(), key="home",
                             help="Folder holding the ledger and plan records. Read-only.")
home_path = Path(home).expanduser()
if not (home_path / "ledger.jsonl").exists():
    st.title("🧭 Causal Experiment Harness")
    st.warning(f"No ledger found in `{home_path}`. Run a session or `scripts/demo_e2e.py --home <folder>` first.")
    st.stop()

follow = st.sidebar.toggle("Follow latest plan", value=True, key="follow",
                           help="Switch to the newest plan automatically, for watching a live session.")
live = st.sidebar.toggle("Live refresh (every 3s)", value=False, key="live")
transcript_override = st.sidebar.text_input(
    "Session transcript (.jsonl, optional)", value="", key="transcript",
    help="Leave empty to use the newest Claude Code session for this project that mentions the plan.")


@st.cache_data(show_spinner=False)
def _parse_cached(path: str, mtime: float) -> list[C.Turn]:
    return C.parse(Path(path))


@st.cache_data(show_spinner=False)
def _find_cached(plan_id: str, files: tuple[tuple[str, float], ...]) -> str | None:
    hit = C.find_for_plan(plan_id, [Path(f) for f, _ in files])
    return str(hit) if hit else None


def _transcript(rec: PlanRecord) -> tuple[Path | None, list[C.Turn]]:
    if transcript_override.strip():
        p = Path(transcript_override.strip()).expanduser()
    else:
        files = C.candidate_files(Path.cwd(), extra_dirs=[home_path])
        found = _find_cached(rec.plan_id, tuple((str(f), f.stat().st_mtime) for f in files))
        p = Path(found) if found else None
    if p is None or not p.exists():
        return None, []
    return p, _parse_cached(str(p), p.stat().st_mtime)


def _svc() -> Service:
    return Service(home=home_path, reports_dir=home_path / "reports")


def _plans(svc: Service) -> list[PlanRecord]:
    recs = []
    for p in svc.list_plans():
        try:
            recs.append(svc.load(p["plan_id"]))
        except PermissionError as e:  # tampered plan file: show, don't crash
            st.sidebar.error(str(e))
    return sorted(recs, key=lambda r: r.created_at, reverse=True)


svc0 = _svc()
plans0 = _plans(svc0)
labels = {r.plan_id: f"{r.plan_id} · {r.state.value} · {r.plan.dataset_id}" for r in plans0}
picked = None
if plans0 and not follow:
    picked = st.sidebar.selectbox("Plan", list(labels), format_func=labels.get, key="plan")


# ---------------------------------------------------------------- shared pieces


def chips(rec: PlanRecord) -> None:
    parts = []
    for i, s in enumerate(T.progress(rec)):
        cls = f"chip {s['status']}" + (" human" if s["human"] else "")
        label = ("👤 " if s["human"] else "") + s["state"]
        if i:
            parts.append('<span class="arrow">→</span>')
        parts.append(f'<span class="{cls}">{label}</span>')
    st.markdown('<div class="chips">' + "".join(parts) + "</div>", unsafe_allow_html=True)


def ci(e: dict, money: bool = True) -> str:
    f = (lambda x: _money(x)) if money else (lambda x: f"{x:+.4f}")
    return f"95% CI {f(e['ci_low'])} to {f(e['ci_high'])}"


def sidebar_status(svc: Service) -> None:
    ok, msg = svc.ledger.verify()
    st.sidebar.markdown("---")
    (st.sidebar.success if ok else st.sidebar.error)(f"Ledger chain {'verified' if ok else 'BROKEN'}: {msg}")
    cert = T.certification(svc)
    if cert["status"] == "certified":
        st.sidebar.success(f"Components certified `{cert['current_hash']}`")
    elif cert["status"] == "stale":
        st.sidebar.error(f"Components changed since certification (`{cert['certified_hash']}` → "
                         f"`{cert['current_hash']}`): results are blocked until conformance passes.")
    else:
        st.sidebar.info("No conformance certificate in this home.")
    mode_file = svc.home / "mode"
    mode = mode_file.read_text().strip() if mode_file.exists() else "analyst"
    st.sidebar.caption(f"Agent mode: **{mode}** · set by the human with `uv run ceh mode`")


# ---------------------------------------------------------------- tabs


def tab_input(svc: Service, rec: PlanRecord) -> None:
    p = rec.plan
    st.markdown(f"**Question.** {p.question}")
    st.markdown(f"**Decision it informs.** {p.decision}")
    c = st.columns(4)
    c[0].markdown(f"**Owner**  \n{p.owner}")
    c[1].markdown(f"**Design**  \n`{p.design}`")
    c[2].markdown("**Estimand**  \n" + ("Effect per event unit over its window (ATT)" if p.estimand == "ATT_event"
                  else "Effect of access (ITT)" + (" + per adopter" if p.report_per_adopter else "")))
    c[3].markdown(f"**Plan**  \nv{rec.version} · hash `{rec.plan_hash[:12]}`")
    st.caption(DESIGNS[p.design].summary)
    st.subheader("Metrics (pre-registered)")
    st.dataframe(pd.DataFrame(T.metric_roles(rec, svc.catalog_for(p.dataset_id))), hide_index=True, width="stretch")
    st.caption("Tiers come from the locked metric catalog. Activity metrics can never be primary.")
    c = st.columns(2)
    with c[0]:
        st.markdown("**Pre-specified segments**")
        st.write(", ".join(p.segments) or "none")
        st.markdown("**Significance level**")
        st.write(p.alpha)
    with c[1]:
        st.markdown("**ROI inputs**")
        if p.roi:
            st.dataframe(pd.DataFrame([
                {"input": "Win rate on incremental pipeline", "value": f"{p.roi.win_rate:.0%}"},
                {"input": "Gross margin", "value": f"{p.roi.gross_margin:.0%}"},
                {"input": "All-in tool cost per seller with access per quarter (tokens + platform)",
                 "value": f"${p.roi.license_cost_per_seller_quarter_k * 1000:,.0f}"},
            ]), hide_index=True, width="stretch")
        else:
            st.write("none")
    st.markdown("**Sign-offs**")
    st.write(f"Approved by: {rec.approval.by if rec.approval else '—'} · "
             f"Health confirmed by: {rec.health_confirmation.by if rec.health_confirmation else '—'} · "
             f"Decision by: {rec.decision.by if rec.decision else '—'}")


def _why_and_how(link: C.Link) -> None:
    if link.why:
        st.markdown("**Why: the agent's reasoning before the call**")
        st.markdown("\n".join("> " + line for line in link.why.splitlines()))
    st.markdown(f"**How: tool call** `{link.tool.tool}`")
    st.json(link.tool.input, expanded=False)
    st.markdown("**Tool output (from the engine)**")
    if isinstance(link.tool.output, (dict, list)):
        st.json(link.tool.output, expanded=False)
    else:
        st.code(str(link.tool.output or ""), language=None)


def tab_trace(svc: Service, rec: PlanRecord, turns: list[C.Turn]) -> None:
    steps = T.plan_trace(svc, rec)
    links = C.link_steps(steps, turns)
    n_block = sum(s.blocked for s in steps)
    n_human = sum(s.actor == "human" for s in steps)
    c = st.columns(4)
    c[0].metric("Steps recorded", len(steps))
    c[1].metric("Blocked attempts", n_block)
    c[2].metric("Human sign-offs", n_human)
    c[3].metric("Steps with agent reasoning", len(links))
    st.caption("From the hash-chained ledger. 🤖 agent · 👤 human (terminal) · ⚙️ admin · ⛔ blocked. "
               "Agent steps are linked to the session transcript for the why and how.")
    for i, s in enumerate(steps):
        with st.container(border=True):
            left, right = st.columns([1, 9])
            left.markdown(f"`{s.time}`  \n{s.icon} {s.actor}")
            if s.blocked:
                right.markdown(f":red-background[**BLOCKED**] **{s.title}**")
                right.markdown(f":red[{s.detail}]")
            else:
                right.markdown(f"**{s.title}**")
                if s.detail:
                    right.caption(s.detail)
            if i in links:
                with right.expander("Why and how", expanded=s.blocked):
                    _why_and_how(links[i])
            with right.expander("Ledger entry"):
                st.json(s.payload, expanded=False)


def _tool_line(t: C.Turn) -> None:
    label = f"`{t.tool}`" + (" · harness tool" if t.mcp else "")
    if t.blocked_by:
        who = {"contract": "contract rules", "gate": "lifecycle gate", "guard": "hook guard"}[t.blocked_by]
        st.markdown(f"🔧 {label} :red-background[**BLOCKED by {who}**]")
        st.markdown(f":red[{t.reason}]")
    elif t.is_error:
        st.markdown(f"🔧 {label} :orange[error]")
    else:
        st.markdown(f"🔧 {label}")
    with st.expander("Input and output"):
        st.json(t.input, expanded=False)
        if isinstance(t.output, (dict, list)):
            st.json(t.output, expanded=False)
        else:
            st.code(str(t.output or ""), language=None)


def tab_conversation(path: Path | None, turns: list[C.Turn]) -> None:
    if path is None:
        st.info("No session transcript mentions this plan yet. Claude Code sessions for this project are found "
                "automatically; you can also give a .jsonl path in the sidebar.")
        return
    if C.is_sample(path):
        st.warning("**Scripted sample**, generated by `scripts/sample_transcript.py` to preview this view. "
                   "It is not a recording of an agent session.")
    st.caption(f"Source: `{path.name}`")
    harness_only = st.toggle("Harness tools only", value=False, key="harness_only",
                             help="Hide file reads, shell commands and other tools that are not ceh MCP tools.")
    i = 0
    while i < len(turns):
        t = turns[i]
        if t.kind == "user":
            with st.chat_message("user"):
                st.caption(t.time)
                st.markdown(t.text)
            i += 1
            continue
        with st.chat_message("assistant"):
            st.caption(t.time)
            while i < len(turns) and turns[i].kind != "user":
                u = turns[i]
                if u.kind == "agent":
                    st.markdown(u.text)
                elif u.kind == "thinking":
                    with st.expander("Reasoning"):
                        st.markdown(u.text)
                elif u.kind == "tool" and (u.mcp or not harness_only or u.blocked_by == "guard"):
                    _tool_line(u)
                i += 1


def tab_checks(rec: PlanRecord) -> None:
    if not rec.checks:
        st.info("Health checks run after the owner approves the plan.")
    icon = {Status.PASS: "✅", Status.WARN: "⚠️", Status.FAIL: "❌"}
    overridden = {o.check: o for o in rec.overrides}
    for c in rec.checks:
        with st.container(border=True):
            st.markdown(f"{icon[c.status]} **{CHECK_PLAIN.get(c.name, c.name)}** · `{c.name}` · {c.status.value.upper()}")
            st.caption(c.summary)
            if c.name in overridden:
                o = overridden[c.name]
                st.warning(f"Overridden by {o.by}: {o.reason}. The report is flagged NOT DECISION-GRADE.")
            if c.stats:
                with st.expander("Statistics"):
                    st.json(c.stats, expanded=False)
    st.subheader("Identifying assumptions")
    st.caption("Testable ones are partly checked above. Untestable ones only the owner can confirm.")
    rows = []
    for a in T.assumptions(rec):
        status = (f"tested by `{a['tested_by']}`" if a["testable"] else
                  "✅ confirmed by owner" if a["confirmed_by_owner"] else "⏳ awaiting owner")
        rows.append({"assumption": a["id"], "status": status, "statement": a["statement"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if rec.refutations:
        st.subheader("Refutation tests")
        for r in rec.refutations:
            st.markdown(f"{'✅' if r.passed else '❌'} **{CHECK_PLAIN.get(r.name, r.name)}** · `{r.name}`")
            st.caption(r.summary)


def tab_results(svc: Service, rec: PlanRecord) -> None:
    if not T.results_unlocked(rec):
        st.info(f"🔒 **Effects are locked** in state {rec.state.value}. They unlock only after the owner confirms "
                "the health review and the engine runs the estimate. No early reads, for anyone.")
        return
    est, p = rec.estimates, rec.plan
    grade = assess(rec)["decision_grade"]
    prim, naive = est["primary"], est.get("naive")
    if not grade:
        st.error("**NOT DECISION-GRADE.** The design's checks failed and were overridden. The estimate below is "
                 "biased: it mixes the tool's effect with pre-existing differences between teams.")
    c = st.columns(4)
    c[0].metric("Effect of giving a team access", _money(prim["estimate"], True) + " / seller-qtr",
                help="Intent-to-treat, per seller-quarter")
    c[0].caption(ci(prim))
    if grade and "per_adopter" in est:
        pa, ad = est["per_adopter"], est["adoption"]
        c[1].metric("Per seller who uses it", _money(pa["estimate"], True))
        c[1].caption(ci(pa))
        c[2].metric("Adoption lift from access", f"{ad['estimate']:.0%}")
        c[2].caption(f"95% CI {ad['ci_low']:.0%} to {ad['ci_high']:.0%}")
    if naive:
        c[3].metric("Naive gap (adopters vs non)", _money(naive["estimate"], True))
        c[3].caption("Biased by who adopts. Shown for contrast, never as the answer.")
    if grade and p.roi:
        tier = svc.catalog_for(p.dataset_id)[p.primary_metric].tier.value
        wr = p.roi.win_rate if tier == "surrogate" else 1.0
        r = roi({"point": prim["estimate"], "low": prim["ci_low"], "high": prim["ci_high"]},
                wr, p.roi.gross_margin, p.roi.license_cost_per_seller_quarter_k)
        st.success(f"**Gross profit per $1 of all-in tool cost: ${r['point']:.1f}** "
                   f"(range ${r['low']:.1f} to ${r['high']:.1f}).")

    if est.get("event_study"):
        st.subheader("Effect over time (event study)")
        df = pd.DataFrame(est["event_study"])
        base = alt.Chart(df).encode(x=alt.X("e:Q", title="Quarters relative to access"))
        band = base.mark_area(opacity=0.2).encode(y=alt.Y("ci_low:Q", title=f"{p.primary_metric} ($k)"), y2="ci_high:Q")
        line = base.mark_line(point=True).encode(y="estimate:Q", tooltip=["e", "estimate", "ci_low", "ci_high"])
        zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 4]).encode(y="y:Q")
        access = alt.Chart(pd.DataFrame({"x": [-0.5]})).mark_rule(color="#2563eb").encode(x="x:Q")
        st.altair_chart(band + line + zero + access, width="stretch")
        st.caption("Before access (left of the blue line) should hover around zero if teams were comparable.")

    cols = st.columns(2)
    with cols[0]:
        if est.get("guardrails"):
            st.subheader("Guardrails")
            st.dataframe(pd.DataFrame([{
                "metric": g["effect"]["metric"], "effect": round(g["effect"]["estimate"], 4),
                "CI low": round(g["effect"]["ci_low"], 4), "allowed down to": g["margin"],
                "result": "✅ within limit" if g["passed"] else "❌ breached"} for g in est["guardrails"]]),
                hide_index=True, width="stretch")
        if est.get("secondary"):
            st.subheader("Secondary metrics")
            st.dataframe(pd.DataFrame([{
                "metric": e["metric"], "effect": round(e["estimate"], 2), "CI low": round(e["ci_low"], 2),
                "CI high": round(e["ci_high"], 2),
                "relative": f"{e['relative_pct']:+.1f}%" if e.get("relative_pct") is not None else ""}
                for e in est["secondary"]]), hide_index=True, width="stretch")
            st.caption("Activities are reported, never used as evidence of value. Bookings lag about 2 quarters.")
    with cols[1]:
        if est.get("segments") and grade:
            st.subheader("Pre-specified segments (Holm-adjusted)")
            st.dataframe(pd.DataFrame([{
                "segment": f"{s['segment']} = {s['level']}", "sellers": s["n_units"],
                "effect ($k)": round(s["estimate"], 1), "CI low": round(s["ci_low"], 1),
                "CI high": round(s["ci_high"], 1), "p (Holm)": round(s.get("p_holm", float("nan")), 3)}
                for s in est["segments"]]), hide_index=True, width="stretch")
        if est.get("by_wave"):
            st.subheader("By rollout wave")
            st.dataframe(pd.DataFrame([{
                "wave (quarter index)": w["wave_q"], "effect ($k)": round(w["estimate"], 1),
                "CI low": round(w["ci_low"], 1), "CI high": round(w["ci_high"], 1)} for w in est["by_wave"]]),
                hide_index=True, width="stretch")


def tab_brief(rec: PlanRecord) -> None:
    if rec.decision:
        d = rec.decision
        st.success(f"**Decision: {d.decision.upper()}** by {d.by} · {d.rationale}")
    html = T.brief_html(rec)
    if not html:
        st.info("The executive brief is rendered after the refutation tests, from stored results only.")
        return
    # Trusted content: rendered by the harness from stored engine results, with all text escaped.
    st.iframe(html, height=1500)
    md = T.report_md(rec)
    if md:
        with st.expander("Technical report (for the data scientist)"):
            st.markdown(md)


def tab_architecture(svc: Service, rec: PlanRecord | None) -> None:
    st.markdown("**Domain harness, component-based.** The locked harness decides *what* a valid measurement is. "
                "Components decide *how* it is computed, and each is certified by conformance tests before it "
                "can produce results.")
    st.graphviz_chart(T.lifecycle_dot(rec))
    st.caption("Yellow stages are human-only transitions. The agent has no tool for them.")
    c = st.columns(2)
    with c[0]:
        st.subheader("🔒 Locked harness (human-owned)")
        st.dataframe(pd.DataFrame(T.LOCKED_MODULES, columns=["module", "role"]), hide_index=True, width="stretch")
        st.subheader("👤 Human-only commands (terminal)")
        st.write(" · ".join(f"`ceh {c}`" for c in T.HUMAN_COMMANDS))
    with c[1]:
        st.subheader("🧩 Configurable components")
        st.dataframe(pd.DataFrame(
            [{"kind": "estimator", "name": n} for n in ESTIMATORS] + [{"kind": "check", "name": n} for n in CHECKS]
            + [{"kind": "refuter", "name": n} for n in REFUTERS]), hide_index=True, width="stretch")
        cert = T.certification(svc)
        if cert["status"] == "certified":
            st.success(f"Certified `{cert['current_hash']}` on {cert['n_sims']} simulated datasets per test.")
        elif cert["status"] == "stale":
            st.error("Component code changed since certification: results are blocked until "
                     "`uv run ceh conform` passes again.")
        else:
            st.info("No certificate in this home.")
        if cert["results"]:
            st.dataframe(pd.DataFrame([{"conformance test": k, "value": round(v, 3)} for k, v in cert["results"].items()]),
                         hide_index=True, width="stretch")
    st.subheader("🤖 The agent's only hands: MCP tools")
    st.write(" · ".join(f"`{t}`" for t in T.agent_tools()))
    st.caption("No approve, confirm-health, override or decide tool exists. Analyst mode removes the shell, "
               "so these tools are all the agent can do.")


def no_plan_view(svc: Service) -> None:
    st.info("No measurement plan yet. Recent harness activity:")
    for e in svc.ledger.entries()[-10:][::-1]:
        s = T.describe(e)
        st.markdown(f"`{s.time}` {s.icon} **{s.title}**" + (f" · {s.detail}" if s.detail else ""))


# ---------------------------------------------------------------- page


@st.fragment(run_every="3s" if live else None)
def page() -> None:
    svc = _svc()
    plans = _plans(svc)
    rec = None
    if plans:
        rec = plans[0] if follow or picked is None else next((r for r in plans if r.plan_id == picked), plans[0])
    st.title("🧭 Causal Experiment Harness")
    if rec is None:
        tabs = st.tabs(["Conversation", "Activity", "Architecture"])
        with tabs[0]:
            # Before a plan exists (framing, design choice), follow the newest session for this project.
            p = Path(transcript_override.strip()).expanduser() if transcript_override.strip() else next(
                iter(C.candidate_files(Path.cwd(), extra_dirs=[home_path])), None)
            tab_conversation(p if p and p.exists() else None,
                             _parse_cached(str(p), p.stat().st_mtime) if p and p.exists() else [])
        with tabs[1]:
            no_plan_view(svc)
        with tabs[2]:
            tab_architecture(svc, None)
        return
    st.markdown(f"### {rec.plan.title}  \n`{rec.plan_id}` · dataset `{rec.plan.dataset_id}`")
    chips(rec)
    status = svc.status(rec.plan_id)
    who = "👤 owner, in the terminal" if status["next_actor"] == "human" else "🤖 agent"
    st.caption(f"**Next step** ({who}): {status['next_step']}")
    tpath, turns = _transcript(rec)
    tabs = st.tabs(["Input", "Conversation", "Trace", "Checks", "Results", "Brief", "Architecture"])
    with tabs[0]:
        tab_input(svc, rec)
    with tabs[1]:
        tab_conversation(tpath, turns)
    with tabs[2]:
        tab_trace(svc, rec, turns)
    with tabs[3]:
        tab_checks(rec)
    with tabs[4]:
        tab_results(svc, rec)
    with tabs[5]:
        tab_brief(rec)
    with tabs[6]:
        tab_architecture(svc, rec)


sidebar_status(svc0)
page()
