"""Trace UI: the data layer reflects the ledger faithfully, and the Streamlit page renders every tab."""

from pathlib import Path

import pytest

from ceh import mcp_server
from ceh.harness.rules import ContractViolation
from ceh.ui import trace as T

APP = Path(__file__).resolve().parents[1] / "src" / "ceh" / "ui" / "app.py"


@pytest.fixture
def full_run(svc, owner, plan, monkeypatch):
    """One plan through the whole lifecycle, with a rejected draft and a gate block on the way."""
    monkeypatch.setattr(mcp_server, "_svc", svc)
    svc.describe_dataset(plan["dataset_id"])
    with pytest.raises(ContractViolation):
        svc.draft_plan({**plan, "primary_metric": "activities"})
    rec = svc.draft_plan(plan)
    pid = rec.plan_id
    blocked = mcp_server._guard("estimate", pid, svc.estimate, pid)
    assert blocked["blocked"] and blocked["next_actor"] == "human"
    early = svc.load(pid)
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    svc.confirm_health(pid, owner, assumptions=[a["id"] for a in chk["untestable_assumptions_for_owner"]])
    svc.estimate(pid)
    svc.refute(pid)
    svc.build_report(pid)
    svc.decide(pid, owner, "scale", "test")
    return svc, pid, early


def test_trace_shows_blocks_signoffs_and_prelude(full_run):
    svc, pid, _ = full_run
    steps = T.plan_trace(svc, svc.load(pid))
    actions = [s.action for s in steps]
    assert actions[:2] == ["describe_dataset", "contract_violation"]  # plan-less prelude is attached
    assert "gate_blocked" in actions
    assert [s.action for s in steps if s.blocked] == ["contract_violation", "gate_blocked"]
    assert [s.action for s in steps if s.actor == "human"] == ["approve", "confirm_health", "decide"]
    assert "activity" in steps[1].detail


def test_progress_and_locking(full_run):
    svc, pid, early = full_run
    assert not T.results_unlocked(early)
    assert [s["status"] for s in T.progress(early)][:2] == ["current", "pending"]
    done = svc.load(pid)
    assert T.results_unlocked(done)
    assert all(s["status"] == "done" for s in T.progress(done)[:-1])
    assert {s["state"] for s in T.progress(done) if s["human"]} == {"APPROVED", "HEALTHY", "DECIDED"}


def test_architecture_facts(svc):
    tools = T.agent_tools()
    assert "estimate_effects" in tools and "draft_plan" in tools
    assert not {"approve", "confirm_health", "override", "decide"} & set(tools)
    assert T.certification(svc)["status"] == "missing"


def test_app_renders_all_tabs(full_run, monkeypatch):
    from streamlit.testing.v1 import AppTest

    svc, pid, _ = full_run
    monkeypatch.setenv("CEH_HOME", str(svc.home))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert len(at.tabs) == 6
    body = " ".join(m.value for m in at.markdown)
    assert pid in body and "BLOCKED" in body


def test_app_without_plans(svc, monkeypatch):
    from streamlit.testing.v1 import AppTest

    svc.ledger.append("admin", "register_dataset", dataset_id="x", data_hash="0" * 64)
    monkeypatch.setenv("CEH_HOME", str(svc.home))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("No measurement plan yet" in i.value for i in at.info)
