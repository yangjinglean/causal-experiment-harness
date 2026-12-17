"""MCP server: the analyst agent's only access to data and the engine.

Deliberately missing: approve, confirm_health, override, decide and truth. Those are human
actions in the terminal CLI. When a gate blocks a tool call, the tool returns `blocked: true`
with the reason and the next human step, and the attempt is written to the ledger.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from ceh.harness.contracts import CostInputs, EventWindow, Guardrail, ROIInputs, State
from ceh.harness.designs import DESIGNS
from ceh.harness.designs import recommend_design as _recommend
from ceh.harness.lifecycle import GateError
from ceh.harness.rules import ContractViolation
from ceh.harness.service import Service

INSTRUCTIONS = """Causal experiment harness for measuring the impact of GTM initiatives: AI tools for sellers
(gtm pack) and marketing events in cities (marketplace pack).
Rules the platform enforces: plans are pre-registered contracts; the owner approves them and confirms
the health review in their terminal (you cannot); effects stay locked until state HEALTHY; activity
metrics can never be primary; every number you report must be quoted from tool output, never computed
by you. Each dataset belongs to a pack: read its metric catalog with get_metric_catalog(dataset_id).
Workflow skills: measure-ai-impact (sellers) and measure-event-impact (events in cities)."""

mcp = MCPServer("ceh", instructions=INSTRUCTIONS)
_svc: Service | None = None


def svc() -> Service:
    global _svc
    if _svc is None:
        _svc = Service()
    return _svc


def _guard(action: str, plan_id: str | None, fn, *a, **kw) -> Any:
    try:
        return fn(*a, **kw)
    except ContractViolation as e:
        return {"blocked": True, "kind": "contract_violation", "violations": e.violations,
                "what_to_do": "Explain each violation to the user and propose a compliant plan."}
    except (GateError, PermissionError) as e:
        svc().ledger.append("agent", "gate_blocked", plan_id, attempted=action, reason=str(e))
        out = {"blocked": True, "kind": "gate", "reason": str(e)}
        if plan_id:
            try:
                st = svc().status(plan_id)
                out.update(state=st["state"], next_step=st["next_step"], next_actor=st["next_actor"])
            except Exception as exc:  # noqa: BLE001
                out["status_error"] = str(exc)
        return out
    except KeyError as e:
        return {"blocked": True, "kind": "not_found", "reason": str(e)}


@mcp.tool()
def get_metric_catalog(dataset_id: str | None = None) -> dict[str, Any]:
    """Certified metrics with tier (business/surrogate/activity/quality/control), unit, aggregation and lags.
    Pass the dataset_id: each dataset's pack has its own catalog (default: the seller AI-tools catalog)."""
    if dataset_id is None:
        return {m.name: m.model_dump(mode="json") for m in svc().catalog.values()}
    cat = _guard("get_metric_catalog", None, svc().catalog_for, dataset_id)
    if isinstance(cat, dict) and cat.get("blocked"):
        return cat
    return {m.name: m.model_dump(mode="json") for m in cat.values()}


@mcp.tool()
def list_designs() -> dict[str, Any]:
    """Registered measurement designs, their assumptions, required checks and refutations."""
    return {k: d.model_dump(mode="json") for k, d in DESIGNS.items()}


@mcp.tool()
def recommend_design(
    assignment: Literal["phased_rollout_by_team", "randomized_by_team", "randomized_nudge",
                        "voluntary_opt_in_all_at_once", "events_in_chosen_units", "not_sure"],
    has_later_or_never_treated_teams: bool,
    pre_periods_available: int,
) -> dict[str, Any]:
    """Deterministic design choice from HOW treatment was assigned. Ask the user first.
    For events the business placed in a few units (e.g. cities), use events_in_chosen_units and set
    has_later_or_never_treated_teams to whether some units had no event."""
    return _recommend(assignment, has_later_or_never_treated_teams, pre_periods_available)


@mcp.tool()
def list_datasets() -> list[str]:
    """Registered datasets (sealed; the platform reads them for you)."""
    return svc().list_datasets()


@mcp.tool()
def describe_dataset(dataset_id: str) -> dict[str, Any]:
    """Blinded profile: grain, rollout schedule, uptake, column roles. Outcome values are not shown."""
    return _guard("describe_dataset", None, svc().describe_dataset, dataset_id)


@mcp.tool()
def draft_plan(
    title: str,
    question: str,
    decision: str,
    dataset_id: str,
    design: str,
    primary_metric: str,
    owner: str,
    secondary_metrics: list[str] | None = None,
    guardrails: list[Guardrail] | None = None,
    guardrail_waiver: str | None = None,
    segments: list[str] | None = None,
    report_per_adopter: bool | None = None,
    alpha: float = 0.05,
    roi: ROIInputs | None = None,
    window: EventWindow | None = None,
    cost: CostInputs | None = None,
) -> dict[str, Any]:
    """Pre-register a measurement plan. Contract rules are enforced; violations come back as blocked.
    Seller rollouts: optional roi inputs; report_per_adopter defaults to the design (true for staggered_rollout).
    Event designs: optional window (pre/anticipation/response periods, lag multiplier; defaults 26/2/6/2) and
    cost (cost per event unit and a benchmark cost per INCREMENTAL outcome). Unit, cluster and estimand
    follow from the dataset and design."""
    dump = lambda x: x.model_dump() if hasattr(x, "model_dump") else x
    plan = dict(title=title, question=question, decision=decision, dataset_id=dataset_id, design=design,
                primary_metric=primary_metric, owner=owner, secondary_metrics=secondary_metrics or [],
                guardrails=[dump(g) for g in (guardrails or [])],
                guardrail_waiver=guardrail_waiver, segments=segments or [], alpha=alpha, roi=dump(roi))
    for k, v in (("report_per_adopter", report_per_adopter), ("window", dump(window)), ("cost", dump(cost))):
        if v is not None:
            plan[k] = v
    rec = _guard("draft_plan", None, svc().draft_plan, plan)
    if isinstance(rec, dict):
        return rec
    return {"plan_id": rec.plan_id, "version": rec.version, "plan_hash": rec.plan_hash[:12],
            **{k: v for k, v in svc().status(rec.plan_id).items() if k in ("state", "next_step", "next_actor")}}


@mcp.tool()
def revise_plan(plan_id: str, changes: dict[str, Any], reason: str) -> dict[str, Any]:
    """Edit a plan before the health review. Creates a new version and CLEARS any approval."""
    before = _guard("revise_plan", plan_id, svc().load, plan_id)
    if isinstance(before, dict):
        return before
    had_approval = before.approval is not None
    rec = _guard("revise_plan", plan_id, svc().revise_plan, plan_id, changes, reason)
    if isinstance(rec, dict):
        return rec
    return {"plan_id": rec.plan_id, "version": rec.version, "approval_cleared": had_approval,
            **svc().status(plan_id)}


@mcp.tool()
def plan_status(plan_id: str) -> dict[str, Any]:
    """Lifecycle state, who signed what, what is missing, and the single next step with who takes it."""
    return _guard("plan_status", plan_id, svc().status, plan_id)


@mcp.tool()
def run_health_checks(plan_id: str) -> dict[str, Any]:
    """Run the design's required checks (data completeness, support, pre-trends or pre-event fit, maturity).
    Returns health only, never effects. Lists untestable assumptions the owner must confirm."""
    return _guard("run_checks", plan_id, svc().run_checks, plan_id)


@mcp.tool()
def estimate_effects(plan_id: str) -> dict[str, Any]:
    """Estimate effects. Only works after the owner confirmed the health review (state HEALTHY)."""
    return _guard("estimate", plan_id, svc().estimate, plan_id)


@mcp.tool()
def run_refutations(plan_id: str) -> dict[str, Any]:
    """The design's refutations (placebo timing, negative-control outcome, leave-one-out). Required before
    the report."""
    res = _guard("refute", plan_id, svc().refute, plan_id)
    return res if isinstance(res, dict) else {"refutations": res, **svc().status(plan_id)}


@mcp.tool()
def build_report(plan_id: str) -> dict[str, Any]:
    """Render the technical report (.md, for the data scientist) and the executive brief (.html, for business
    stakeholders) from stored results. Quote them; do not recompute numbers."""
    return _guard("report", plan_id, svc().build_report, plan_id)


@mcp.tool()
def get_results(plan_id: str) -> dict[str, Any]:
    """Stored estimates and refutations for a plan that has been estimated."""
    rec = _guard("get_results", plan_id, svc().load, plan_id)
    if isinstance(rec, dict):
        return rec
    order = list(State)
    if order.index(rec.state) < order.index(State.ESTIMATED):
        return _guard("get_results", plan_id, _raise_locked, rec.state)
    return {"state": rec.state.value, "estimates": rec.estimates,
            "refutations": [r.model_dump() for r in rec.refutations], "report_path": rec.report_path}


def _raise_locked(state: State) -> None:
    raise GateError(f"Results are locked in state {state.value}: effects are available only after the owner "
                    "confirms health and estimation has run.")


@mcp.tool()
def log_deviation(plan_id: str, description: str, reason: str) -> dict[str, Any]:
    """Record any analysis outside the registered plan. It is labelled EXPLORATORY in the report."""
    return _guard("log_deviation", plan_id, svc().log_deviation, plan_id, description, reason)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
