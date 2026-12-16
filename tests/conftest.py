import pytest

from ceh import mcp_server
from ceh.harness import service as svc_mod
from ceh.harness.rules import ContractViolation
from ceh.packs.gtm.simulator import SimConfig, simulate


@pytest.fixture(autouse=True)
def _no_real_sessions(tmp_path, monkeypatch):
    """The trace UI looks for Claude Code sessions in the user's home; tests must never read real ones."""
    empty = tmp_path / "no_sessions"
    empty.mkdir()
    monkeypatch.setenv("CEH_UI_SESSIONS_DIR", str(empty))


@pytest.fixture
def svc(tmp_path):
    return svc_mod.Service(home=tmp_path / "home", reports_dir=tmp_path / "reports", require_certified=False)


@pytest.fixture
def owner():
    return svc_mod.HumanSignature("Test Owner", svc_mod._CLI_TOKEN)


@pytest.fixture
def dataset(svc):
    df, truth = simulate(SimConfig(seed=7))
    return svc.register_dataset(df, truth, label="test"), truth


@pytest.fixture
def plan(dataset):
    ds, _ = dataset
    return dict(
        title="t", question="q", decision="d", dataset_id=ds, design="staggered_rollout",
        primary_metric="pipeline_k", secondary_metrics=["activities"], owner="Test Owner",
        guardrails=[{"metric": "reply_rate", "non_inferiority_margin": -0.01}], segments=["tenure_band"],
        roi={"win_rate": 0.25, "gross_margin": 0.7, "license_cost_per_seller_quarter_k": 0.3},
    )


@pytest.fixture
def full_run(svc, owner, plan, monkeypatch):
    """One plan through the whole lifecycle, with a rejected draft and a gate block on the way.
    Returns (service, plan_id, the plan record as it was right after drafting)."""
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
