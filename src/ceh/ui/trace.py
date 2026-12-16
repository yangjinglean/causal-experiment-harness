"""Data layer for the trace UI: turns the ledger and plan records into display-ready steps.

Read-only. Everything comes from what the harness already stored (ledger, plan records,
certificate, reports). Nothing here computes an effect or writes a sign-off.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ceh.harness.contracts import PlanRecord, State
from ceh.harness.designs import DESIGNS
from ceh.harness.lifecycle import TRANSITIONS
from ceh.harness.service import Service, components_hash

LIFECYCLE: list[State] = list(State)
HUMAN_STATES = {t.to_state for t in TRANSITIONS.values() if t.actor == "human" and t.to_state}
ACTOR_ICON = {"agent": "🤖", "human": "👤", "admin": "⚙️"}

# Plan-less ledger entries that belong to a plan's story when they happen just before it is drafted.
_PRELUDE_ACTIONS = {"describe_dataset", "contract_violation"}
_PRELUDE_WINDOW = timedelta(minutes=60)


@dataclass
class Step:
    ts: str
    actor: str
    action: str
    title: str
    detail: str
    blocked: bool = False
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def icon(self) -> str:
        return "⛔" if self.blocked else ACTOR_ICON.get(self.actor, "•")

    @property
    def time(self) -> str:
        return self.ts[11:19] if len(self.ts) >= 19 else self.ts


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _fmt_results(d: dict[str, Any]) -> str:
    return ", ".join(f"{k} {'PASS' if v is True else 'FAIL' if v is False else str(v).upper()}" for k, v in d.items())


def describe(entry: dict[str, Any]) -> Step:
    """Plain-language title and detail for one ledger entry."""
    a, p = entry["action"], entry.get("payload") or {}
    blocked = False
    if a == "register_dataset":
        title, detail = "Dataset sealed by admin", f"{p.get('dataset_id')} · data hash {str(p.get('data_hash'))[:12]}"
    elif a == "describe_dataset":
        title = "Read the blinded dataset profile"
        detail = "Rollout schedule, team counts and uptake only. Outcome values are never shown to the agent."
    elif a == "contract_violation":
        blocked = True
        title = "Plan rejected by the contract rules"
        detail = " ".join(p.get("violations", []))
    elif a == "draft_plan":
        title, detail = "Pre-registered the measurement plan", f"version {p.get('version')} · hash {str(p.get('plan_hash'))[:12]}"
    elif a == "revise_plan":
        title = f"Revised the plan to version {p.get('version')}"
        detail = f"Changed {', '.join(p.get('changed', []))}. Reason: {p.get('reason')}."
        if p.get("approval_cleared"):
            detail += " The earlier approval was cleared."
    elif a == "gate_blocked":
        blocked = True
        title = f"Tried `{p.get('attempted')}`: blocked by the lifecycle gate"
        detail = str(p.get("reason", ""))
    elif a == "approve":
        title, detail = f"Plan approved by {p.get('by')}", f"Signed for plan hash {str(p.get('plan_hash'))[:12]}"
    elif a == "run_checks":
        title, detail = "Ran the design's health checks", _fmt_results(p.get("results", {}))
    elif a == "override_check":
        title = f"Owner overrode the failed `{p.get('check')}` check"
        detail = f"By {p.get('by')}. Reason: {p.get('reason')}. The report will be flagged."
    elif a == "confirm_health":
        title = f"Health review confirmed by {p.get('by')}"
        detail = "Untestable assumptions confirmed: " + ", ".join(p.get("assumptions", []))
        if p.get("overrides"):
            detail += ". Overridden checks: " + ", ".join(p["overrides"])
    elif a == "estimate":
        title, detail = "Estimated effects (the engine computes, the agent quotes)", \
            f"Primary estimate {p.get('primary'):,.1f}" if isinstance(p.get("primary"), (int, float)) else ""
    elif a == "refute":
        title, detail = "Ran the refutation tests", _fmt_results(p.get("results", {}))
    elif a == "build_report":
        title, detail = "Rendered the technical report and executive brief", f"report hash {str(p.get('report_hash'))[:12]}"
    elif a == "decide":
        title = f"Decision recorded: {str(p.get('decision')).upper()}"
        detail = f"By {p.get('by')}. {p.get('rationale')}"
    elif a == "log_deviation":
        title, detail = "Logged a deviation from the plan (EXPLORATORY)", f"{p.get('description')} · {p.get('reason')}"
    elif a == "set_mode":
        title, detail = f"Agent mode set to {p.get('mode')}", f"previously {p.get('previous')}"
    elif a == "certify_components":
        title, detail = "Components certified by conformance", f"hash {str(p.get('components_hash'))[:12]} · {p.get('n_sims')} sims"
    else:
        title, detail = a.replace("_", " ").capitalize(), ""
    return Step(ts=entry["ts"], actor=entry["actor"], action=a, title=title, detail=detail,
                blocked=blocked, payload=p)


def plan_entries(ledger: list[dict[str, Any]], rec: PlanRecord) -> list[dict[str, Any]]:
    """Ledger entries for one plan, plus the plan-less agent steps just before it was drafted
    (reading the dataset, rejected drafts).

    The prelude is bounded by ledger *order*, not timestamps: it is what came after the previous plan's
    draft and before this one's. Timestamps have one-second resolution, so two plans drafted in the same
    second would otherwise share each other's rejected drafts."""
    mine = [i for i, e in enumerate(ledger) if e.get("plan_id") == rec.plan_id]
    if not mine:
        return []
    first = next((i for i in mine if ledger[i]["action"] == "draft_plan"), mine[0])
    prev = max((i for i, e in enumerate(ledger[:first]) if e["action"] == "draft_plan"), default=-1)
    earliest = _ts(rec.created_at) - _PRELUDE_WINDOW
    prelude = [i for i in range(prev + 1, first)
               if ledger[i].get("plan_id") is None and ledger[i]["action"] in _PRELUDE_ACTIONS
               and _ts(ledger[i]["ts"]) >= earliest
               and not (ledger[i]["action"] == "describe_dataset"
                        and ledger[i]["payload"].get("dataset_id") != rec.plan.dataset_id)]
    return [ledger[i] for i in sorted(prelude + mine)]


def plan_trace(svc: Service, rec: PlanRecord) -> list[Step]:
    return [describe(e) for e in plan_entries(svc.ledger.entries(), rec)]


def progress(rec: PlanRecord) -> list[dict[str, Any]]:
    """Lifecycle stages with done / current / pending, and which ones only a human can pass."""
    idx = LIFECYCLE.index(rec.state)
    return [{"state": s.value, "human": s in HUMAN_STATES,
             "status": "done" if i < idx else "current" if i == idx else "pending"}
            for i, s in enumerate(LIFECYCLE)]


def results_unlocked(rec: PlanRecord) -> bool:
    return LIFECYCLE.index(rec.state) >= LIFECYCLE.index(State.ESTIMATED) and bool(rec.estimates)


def metric_roles(rec: PlanRecord, catalog: dict) -> list[dict[str, Any]]:
    p = rec.plan
    rows = [("primary", p.primary_metric)] + [("secondary", m) for m in p.secondary_metrics]
    rows += [("guardrail", g.metric) for g in p.guardrails]
    margins = {g.metric: g.non_inferiority_margin for g in p.guardrails}
    out = []
    for role, m in rows:
        spec = catalog.get(m)
        out.append({"metric": m, "role": role, "tier": spec.tier.value if spec else "?",
                    "unit": spec.unit if spec else "", "guardrail margin": margins.get(m) if role == "guardrail" else None,
                    "definition": spec.description if spec else ""})
    return out


def assumptions(rec: PlanRecord) -> list[dict[str, Any]]:
    design = DESIGNS[rec.plan.design]
    out = []
    for a in design.assumptions:
        if a.applies_to != "all" and not rec.plan.report_per_adopter:
            continue
        out.append({"id": a.id, "statement": a.statement, "testable": a.testable,
                    "tested_by": a.check,
                    "confirmed_by_owner": (a.id in rec.confirmed_assumptions) if not a.testable else None})
    return out


def brief_html(rec: PlanRecord) -> str | None:
    if not rec.report_path:
        return None
    p = Path(rec.report_path).with_suffix(".html")
    return p.read_text() if p.exists() else None


def report_md(rec: PlanRecord) -> str | None:
    if not rec.report_path:
        return None
    p = Path(rec.report_path)
    return p.read_text() if p.exists() else None


def certification(svc: Service) -> dict[str, Any]:
    current = components_hash()
    if not svc.cert_path.exists():
        return {"status": "missing", "current_hash": current[:12], "certified_hash": None, "results": {}}
    cert = json.loads(svc.cert_path.read_text())
    ok = cert.get("components_hash") == current
    return {"status": "certified" if ok else "stale", "current_hash": current[:12],
            "certified_hash": str(cert.get("components_hash"))[:12], "n_sims": cert.get("n_sims"),
            "at": cert.get("at"), "results": cert.get("results", {})}


def agent_tools() -> list[str]:
    """Names of the MCP tools the agent can call, read from the server source (no import side effects)."""
    spec = importlib.util.find_spec("ceh.mcp_server")
    if not spec or not spec.origin:
        return []
    src = Path(spec.origin).read_text()
    return re.findall(r"@mcp\.tool\(\)\s*\ndef (\w+)", src)


HUMAN_COMMANDS = ["approve", "confirm-health", "override", "decide"]

LOCKED_MODULES = [
    ("contracts.py", "Plan contract, result schemas, lifecycle states"),
    ("rules.py", "Contract rules, e.g. activity metrics can never be primary"),
    ("lifecycle.py", "State machine and gates: one legal next step, human-only transitions"),
    ("designs.py", "Design catalog: assumptions, required checks and refutations"),
    ("ledger.py", "Append-only, hash-chained audit trail"),
    ("service.py", "The single backend: binds sign-offs to plan hashes, reads sealed data"),
    ("conformance.py", "Statistical acceptance thresholds that certify components"),
    ("catalog.yaml", "Metric tiers: business, surrogate, activity, quality, control"),
]


def lifecycle_dot(rec: PlanRecord | None = None) -> str:
    """Graphviz DOT for the lifecycle, highlighting the current state."""
    cur = rec.state if rec else None
    nodes = []
    for s in LIFECYCLE:
        human = s in HUMAN_STATES
        fill = "#2563eb" if s == cur else ("#fde68a" if human else "#e5e7eb")
        font = "white" if s == cur else "black"
        label = f"{s.value}\\n(human)" if human else s.value
        nodes.append(f'"{s.value}" [label="{label}", style="filled,rounded", shape=box, '
                     f'fillcolor="{fill}", fontcolor="{font}"]')
    edges = [f'"{a.value}" -> "{b.value}"' for a, b in itertools.pairwise(LIFECYCLE)]
    return "digraph { rankdir=LR; node [fontname=Helvetica, fontsize=10]; " + "; ".join(nodes + edges) + " }"
