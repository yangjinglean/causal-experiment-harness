"""Lifecycle state machine and gates (LOCKED harness module).

    DRAFT -> APPROVED* -> CHECKED -> HEALTHY* -> ESTIMATED -> REFUTED -> REPORTED -> DECIDED*
    (* = human-only: these actions are not exposed as agent tools at all)

Editing an approved plan creates a new version, returns it to DRAFT and clears approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .contracts import State

Actor = Literal["agent", "human"]


@dataclass(frozen=True)
class Transition:
    action: str
    from_states: tuple[State, ...]
    to_state: State | None  # None = state unchanged
    actor: Actor
    blocked_hint: str


S = State
TRANSITIONS: dict[str, Transition] = {
    t.action: t
    for t in [
        Transition("revise", (S.DRAFT, S.APPROVED, S.CHECKED), S.DRAFT, "agent",
                   "Plans cannot be revised after the health review; start a new plan instead."),
        Transition("approve", (S.DRAFT,), S.APPROVED, "human",
                   "The owner approves a DRAFT plan in the terminal: `uv run ceh approve <plan_id>`."),
        Transition("run_checks", (S.APPROVED, S.CHECKED), S.CHECKED, "agent",
                   "Health checks run only on an APPROVED plan. Ask the owner to approve it first."),
        Transition("override_check", (S.CHECKED,), None, "human",
                   "Only a human can override a failed check: `uv run ceh override <plan_id> --check NAME`."),
        Transition("confirm_health", (S.CHECKED,), S.HEALTHY, "human",
                   "The owner confirms health after checks run: `uv run ceh confirm-health <plan_id>`."),
        Transition("estimate", (S.HEALTHY,), S.ESTIMATED, "agent",
                   "Effects are locked until the owner confirms the health review (state HEALTHY). "
                   "No early reads: report health, assumptions and maturity only."),
        Transition("refute", (S.ESTIMATED,), S.REFUTED, "agent",
                   "Run refutations after estimation."),
        Transition("report", (S.REFUTED,), S.REPORTED, "agent",
                   "The report requires the design's refutations to have run."),
        Transition("decide", (S.REPORTED,), S.DECIDED, "human",
                   "Decisions are recorded by the owner: `uv run ceh decide <plan_id>`."),
    ]
}


class GateError(PermissionError):
    pass


def require(action: str, state: State, actor: Actor) -> State | None:
    t = TRANSITIONS[action]
    if actor != t.actor:
        raise GateError(f"'{action}' is a {t.actor}-only action. {t.blocked_hint}")
    if state not in t.from_states:
        raise GateError(
            f"'{action}' is not allowed in state {state.value}. {t.blocked_hint}"
        )
    return t.to_state


NEXT_STEP: dict[State, tuple[str, Actor]] = {
    S.DRAFT: ("Owner reviews and approves the plan: `uv run ceh approve <plan_id>`", "human"),
    S.APPROVED: ("Agent runs health checks (run_health_checks)", "agent"),
    S.CHECKED: ("Owner reviews checks and untestable assumptions: `uv run ceh confirm-health <plan_id>`", "human"),
    S.HEALTHY: ("Agent estimates effects (estimate_effects)", "agent"),
    S.ESTIMATED: ("Agent runs refutations (run_refutations)", "agent"),
    S.REFUTED: ("Agent builds the report (build_report)", "agent"),
    S.REPORTED: ("Owner records the decision: `uv run ceh decide <plan_id>`", "human"),
    S.DECIDED: ("Done. Start a new plan for follow-ups.", "human"),
}
