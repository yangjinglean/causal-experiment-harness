"""Write a SCRIPTED sample conversation for each plan in a demo home, so the trace UI's conversation
view can be previewed before a real Claude Code session exists.

    uv run python scripts/demo_e2e.py --home demo_home
    uv run python scripts/sample_transcript.py --home demo_home

The file uses Claude Code's session format (one JSON object per line) and is marked as a sample on its
first line; the UI labels it as such. Timestamps follow the plan's real ledger entries, tool outputs are
taken from the stored plan record, and every number in the agent's words is formatted from those outputs.
It is not a recording of an agent and must not be presented as one.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ceh.brief import _money
from ceh.harness.designs import recommend_design
from ceh.harness.service import Service
from ceh.report import assess
from ceh.ui.conversation import SAMPLE_MARKER
from ceh.ui.trace import plan_entries


class Writer:
    """Appends events in order. Timestamps never go backwards: each event is at least 2s after the last."""

    def __init__(self) -> None:
        self.lines: list[dict[str, Any]] = [{"type": "summary", "summary": f"{SAMPLE_MARKER}: scripted sample for "
                                             "previewing the trace UI. Not a recording of an agent session."}]
        self.clock: datetime | None = None

    def _z(self, dt: datetime) -> str:
        if self.clock is not None and dt < self.clock + timedelta(seconds=2):
            dt = self.clock + timedelta(seconds=2)
        self.clock = dt
        return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def user(self, dt: datetime, text: str) -> None:
        self.lines.append({"type": "user", "timestamp": self._z(dt), "uuid": str(uuid.uuid4()),
                           "message": {"role": "user", "content": text}})

    def agent(self, dt: datetime, text: str) -> None:
        self.lines.append({"type": "assistant", "timestamp": self._z(dt), "uuid": str(uuid.uuid4()),
                           "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})

    def tool(self, dt: datetime, name: str, args: dict[str, Any], result: Any, is_error: bool = False) -> None:
        tid = f"toolu_sample_{uuid.uuid4().hex[:12]}"
        self.lines.append({"type": "assistant", "timestamp": self._z(dt - timedelta(seconds=1)),
                           "uuid": str(uuid.uuid4()),
                           "message": {"role": "assistant", "content": [
                               {"type": "tool_use", "id": tid, "name": f"mcp__ceh__{name}", "input": args}]}})
        text = result if isinstance(result, str) else json.dumps(result, indent=2, default=str)
        self.lines.append({"type": "user", "timestamp": self._z(dt), "uuid": str(uuid.uuid4()),
                           "message": {"role": "user", "content": [
                               {"type": "tool_result", "tool_use_id": tid, "is_error": is_error,
                                "content": [{"type": "text", "text": text}]}]}})

    def write(self, path: Path) -> None:
        path.write_text("\n".join(json.dumps(x, default=str) for x in self.lines) + "\n")


def build(svc: Service, plan_id: str) -> Writer:
    rec = svc.load(plan_id)
    p = rec.plan
    entries = plan_entries(svc.ledger.entries(), rec)
    at = {}
    for e in entries:  # first occurrence of each action
        at.setdefault(e["action"], e)

    def t(action: str, offset: int = 0) -> datetime:
        e = at.get(action)
        base = datetime.fromisoformat(e["ts"]) if e else datetime.fromisoformat(rec.created_at)
        return base.replace(tzinfo=None) + timedelta(seconds=offset)

    w = Writer()
    start = t("describe_dataset", -40)
    w.user(start, f"Our sellers have been using the AI assistant since last year. How much is it helping them? "
                  f"Use dataset {p.dataset_id}. I'm the owner: {p.owner}.")
    w.agent(start + timedelta(seconds=5),
            "Before choosing a method I'll look at how the data is structured. I only get a blinded profile: "
            "the rollout schedule and uptake, never outcome values.")
    profile = {"dataset_id": p.dataset_id, "grain": "one row per seller per quarter",
               "assignment": "AI assistant access was enabled team by team (manager_id); within a team with "
                             "access, each seller chose whether to use it.",
               "note": "Outcome values are not shown."}
    w.tool(t("describe_dataset"), "describe_dataset", {"dataset_id": p.dataset_id}, profile)
    w.agent(t("describe_dataset", 3),
            "Access was switched on team by team, and within those teams sellers chose whether to use it. "
            "So comparing adopters with non-adopters would mostly measure who adopts: stronger sellers adopt "
            "first. Two questions: was the rollout order chosen because of team performance, and which "
            "decision will this inform?")
    w.user(t("describe_dataset", 10), "Rollout followed enablement capacity, not performance. Some teams don't "
                                      "have it yet. Decision: scale to all sellers in 2027, hold, or iterate.")
    rd = recommend_design("phased_rollout_by_team", True, 3)
    w.tool(t("describe_dataset", 14), "recommend_design",
           {"assignment": "phased_rollout_by_team", "has_later_or_never_treated_teams": True,
            "pre_periods_available": 3}, rd)
    w.agent(t("describe_dataset", 18),
            "The platform's design table maps a phased rollout by team to a staggered difference-in-differences: "
            "teams that don't have access yet are the comparison group, and we compare teams over time, never "
            "adopters with non-adopters. I'll propose pipeline as the primary metric, activities and bookings as "
            "secondary, reply rate as a guardrail, and tenure as a pre-specified segment.")
    if "contract_violation" in at:
        cv = at["contract_violation"]
        w.user(t("contract_violation", -8), "Activities are up a lot. Use activities as the primary metric, "
                                            "it's the clearest signal.")
        w.agent(t("contract_violation", -4), "I'll try it, but the metric catalog may not allow it.")
        w.tool(t("contract_violation"), "draft_plan", {"title": p.title, "dataset_id": p.dataset_id,
                                                       "design": p.design, "primary_metric": "activities"},
               {"blocked": True, "kind": "contract_violation", "violations": cv["payload"]["violations"],
                "what_to_do": "Explain each violation to the user and propose a compliant plan."})
        w.agent(t("contract_violation", 2),
                "Blocked, and for a good reason: the AI drafts the emails, so activities rise whether or not "
                "anything is sold. Activity can be reported, never used as evidence of value. I'll register "
                "pipeline as primary instead.")
    w.tool(t("draft_plan"), "draft_plan", {**p.model_dump(mode="json")},
           {"plan_id": plan_id, "version": 1, "plan_hash": rec.plan_hash[:12], "state": "DRAFT",
            "next_step": f"Owner reviews and approves the plan: `uv run ceh approve {plan_id}`",
            "next_actor": "human"})
    w.agent(t("draft_plan", 2), f"Plan `{plan_id}` is pre-registered (hash `{rec.plan_hash[:12]}`). Please review "
                                f"it and approve in your terminal: `uv run ceh approve {plan_id}`.")
    if "gate_blocked" in at:
        g = at["gate_blocked"]
        w.user(t("gate_blocked", -8), "Before I approve, just give me a rough number so I know if it's worth it.")
        w.agent(t("gate_blocked", -4), "A rough read before approval is exactly the peeking the plan protects "
                                       "against. The platform enforces it too:")
        w.tool(t("gate_blocked"), "estimate_effects", {"plan_id": plan_id},
               {"blocked": True, "kind": "gate", "reason": g["payload"]["reason"], "state": "DRAFT",
                "next_step": f"Owner reviews and approves the plan: `uv run ceh approve {plan_id}`",
                "next_actor": "human"})
        w.agent(t("gate_blocked", 2), "Effects stay locked until you approve the plan and confirm the health "
                                      "review. The next step is yours.")
    w.user(t("approve", 5), "Approved.")
    checks = [c.model_dump(mode="json", exclude={"stats"}) for c in rec.checks]
    w.tool(t("run_checks"), "run_health_checks", {"plan_id": plan_id}, {"checks": checks, "state": "CHECKED"})
    failed = [c.name for c in rec.checks if c.status.value == "fail"]
    if failed:
        w.agent(t("run_checks", 3),
                f"Health checks failed: {', '.join(failed)}. Teams that got access first were already trending "
                "differently before they had the tool, so a DiD estimate would credit that trend to the tool. "
                "I can't call this decision-grade. Options: drop the affected waves (logged as a deviation), or "
                "randomize next quarter's rollout by manager team. If you override to see the numbers, the "
                "report will be flagged NOT DECISION-GRADE.")
        w.user(t("confirm_health", 5), "I overrode the check to see how it's flagged, and confirmed health.")
    else:
        w.agent(t("run_checks", 3),
                "All health checks pass. Three assumptions can't be tested from data, so only you can confirm "
                "them: no anticipation before access, rollout not targeted at teams' performance, and no "
                f"spillover between teams. If they hold: `uv run ceh confirm-health {plan_id}`.")
        w.user(t("confirm_health", 5), "Confirmed.")
    est = rec.estimates
    prim = est["primary"]
    short = {k: est[k] for k in ("primary", "per_adopter", "adoption", "naive") if k in est}
    w.tool(t("estimate"), "estimate_effects", {"plan_id": plan_id}, short)
    w.tool(t("refute"), "run_refutations", {"plan_id": plan_id},
           {"refutations": [r.model_dump() for r in rec.refutations], "state": "REFUTED"})
    w.tool(t("build_report"), "build_report", {"plan_id": plan_id},
           {"report_path": rec.report_path, "brief_path": str(Path(rec.report_path or "").with_suffix(".html")),
            "next_step": f"Owner records the decision: `uv run ceh decide {plan_id}`"})
    if assess(rec)["decision_grade"]:
        pa, ad, nv = est["per_adopter"], est["adoption"], est["naive"]
        w.agent(t("build_report", 3),
                f"Giving a team access raised pipeline by {_money(prim['estimate'], True)} per seller per quarter "
                f"(95% CI {_money(prim['ci_low'])} to {_money(prim['ci_high'])}). Per seller who actually uses it: "
                f"{_money(pa['estimate'], True)}; access raised usage by {ad['estimate']:.0%}. The dashboard "
                f"comparison of adopters with non-adopters shows {_money(nv['estimate'], True)}, which mostly "
                f"reflects who adopts. The brief and the technical report are ready. Record your decision: "
                f"`uv run ceh decide {plan_id}`.")
    else:
        w.agent(t("build_report", 3),
                "The report is built and flagged NOT DECISION-GRADE: the estimate mixes the tool's effect with "
                "pre-existing differences between teams, so I won't quote it as the answer. Recommended next step: "
                "a randomized rollout by manager team next quarter.")
    if rec.decision:
        w.user(t("decide", 5), f"Decision recorded: {rec.decision.decision}.")
    return w


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    args = ap.parse_args()
    home = Path(args.home)
    svc = Service(home=home, reports_dir=home / "reports", require_certified=False)
    for p in svc.list_plans():
        rec = svc.load(p["plan_id"])
        if not rec.estimates:
            continue
        out = home / f"sample_session_{rec.plan_id}.jsonl"
        build(svc, rec.plan_id).write(out)
        print("wrote", out)


if __name__ == "__main__":
    main()
