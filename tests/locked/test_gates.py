"""Locked tests: the governance guarantees. Agents cannot edit this folder."""

import json

import pytest

from ceh.harness.lifecycle import GateError
from ceh.harness.rules import ContractViolation
from ceh.harness.service import HumanSignature


def test_activity_metric_cannot_be_primary(svc, plan):
    with pytest.raises(ContractViolation, match="activity"):
        svc.draft_plan({**plan, "primary_metric": "activities"})
    assert svc.ledger.entries()[-1]["action"] == "contract_violation"


def test_guardrail_or_waiver_required(svc, plan):
    with pytest.raises(ContractViolation, match="guardrail"):
        svc.draft_plan({**plan, "guardrails": []})


def test_owner_must_be_a_person(svc, plan):
    with pytest.raises(ContractViolation, match="owner"):
        svc.draft_plan({**plan, "owner": "agent"})


def test_unavailable_design_rejected(svc, plan):
    with pytest.raises(ContractViolation, match="roadmap"):
        svc.draft_plan({**plan, "design": "cluster_rct"})


def test_no_effects_before_health_confirmed(svc, plan, owner):
    pid = svc.draft_plan(plan).plan_id
    with pytest.raises(GateError):
        svc.estimate(pid)
    svc.approve(pid, owner)
    with pytest.raises(GateError):
        svc.estimate(pid)
    svc.run_checks(pid)
    with pytest.raises(GateError):
        svc.estimate(pid)


def test_human_actions_need_cli_signature(svc, plan):
    pid = svc.draft_plan(plan).plan_id
    with pytest.raises(PermissionError):
        svc.approve(pid, "Test Owner")  # a plain string is not a signature
    with pytest.raises(PermissionError):
        HumanSignature("Mallory", object())


def test_revision_clears_approval(svc, plan, owner):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    rec = svc.revise_plan(pid, {"segments": []}, reason="drop segments")
    assert rec.state.value == "DRAFT" and rec.approval is None and rec.version == 2


def test_untestable_assumptions_must_be_confirmed(svc, plan, owner):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    svc.run_checks(pid)
    with pytest.raises(PermissionError, match="assumptions"):
        svc.confirm_health(pid, owner, assumptions=["no_anticipation"])


def test_failed_check_needs_override(svc, owner, plan):
    from ceh.packs.gtm.simulator import SimConfig, simulate

    df, truth = simulate(SimConfig(scenario="pretrend_violation", seed=7))
    ds = svc.register_dataset(df, truth, label="viol")
    pid = svc.draft_plan({**plan, "dataset_id": ds}).plan_id
    svc.approve(pid, owner)
    out = svc.run_checks(pid)
    assert {c["name"]: c["status"] for c in out["checks"]}["pretrends"] == "fail"
    with pytest.raises(PermissionError, match="override"):
        svc.confirm_health(pid, owner, assumptions=[a["id"] for a in out["untestable_assumptions_for_owner"]])


def test_tampered_plan_file_detected(svc, plan):
    pid = svc.draft_plan(plan).plan_id
    p = svc.plans_dir / f"{pid}.json"
    raw = json.loads(p.read_text())
    raw["plan"]["primary_metric"] = "activities"
    p.write_text(json.dumps(raw))
    with pytest.raises(PermissionError, match="hash"):
        svc.load(pid)


def test_ledger_tamper_detected(svc, plan):
    svc.draft_plan(plan)
    lines = svc.ledger.path.read_text().splitlines()
    e = json.loads(lines[-1])
    e["actor"] = "human"
    lines[-1] = json.dumps(e)
    svc.ledger.path.write_text("\n".join(lines) + "\n")
    ok, _ = svc.ledger.verify()
    assert not ok


def test_health_checks_do_not_leak_effects(svc, plan, owner):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    out = svc.run_checks(pid)
    # checks return only name/status/summary: no effect estimates, CIs or raw stats reach the agent
    assert all(set(c) == {"name", "status", "summary"} for c in out["checks"])
    assert "estimates" not in out and "ITT of access" not in json.dumps(out)


def test_mcp_exposes_no_human_actions():
    from ceh import mcp_server

    names = set(mcp_server.mcp._tool_manager._tools)
    assert not names & {"approve", "confirm_health", "override_check", "decide", "truth", "register_dataset"}


def _run_to_report(svc, owner, plan):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    svc.confirm_health(pid, owner, [a["id"] for a in chk["untestable_assumptions_for_owner"]])
    svc.estimate(pid)
    svc.refute(pid)
    return pid, svc.build_report(pid)["report_markdown"]


def test_results_require_certified_components(tmp_path, plan, owner, dataset, svc):
    from ceh.harness import service as m

    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    strict = m.Service(home=svc.home, reports_dir=tmp_path / "r", require_certified=True)
    with pytest.raises(PermissionError, match="not certified"):
        strict.run_checks(pid)

    class R:  # stand-in for passing conformance rows
        passed, test, value = True, "t", 1.0

    strict.write_certificate([R()], 200)
    strict.run_checks(pid)  # now allowed
    cert = json.loads(strict.cert_path.read_text())
    cert["components_hash"] = "0" * 64  # simulate component code changing after certification
    strict.cert_path.write_text(json.dumps(cert))
    with pytest.raises(PermissionError, match="changed"):
        strict.run_checks(pid)


def test_signoff_bound_to_plan_hash(svc, plan, owner):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    p = svc.plans_dir / f"{pid}.json"
    raw = json.loads(p.read_text())
    raw["approval"]["plan_hash"] = "f" * 64  # approval for some other version
    p.write_text(json.dumps(raw))
    with pytest.raises(PermissionError, match="different plan version"):
        svc.run_checks(pid)


def test_report_lists_sibling_plans(svc, plan, owner):
    svc.draft_plan({**plan, "title": "first try", "segments": ["segment"]})
    _, md = _run_to_report(svc, owner, plan)
    assert "first try" in md and "Other plans on this dataset" in md


def test_failed_guardrail_flags_report(svc, plan, owner):
    _, md = _run_to_report(svc, owner, {**plan, "guardrails": [{"metric": "reply_rate",
                                                                  "non_inferiority_margin": -0.0001}]})
    assert "NOT DECISION-GRADE" in md and "Business case" not in md


def test_bookings_primary_blocked_by_maturity_until_override(svc, plan, owner):
    pid = svc.draft_plan({**plan, "primary_metric": "bookings_k"}).plan_id
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    assert {c["name"]: c["status"] for c in chk["checks"]}["outcome_maturity"] == "fail"
    ids = [a["id"] for a in chk["untestable_assumptions_for_owner"]]
    with pytest.raises(PermissionError, match="outcome_maturity"):
        svc.confirm_health(pid, owner, ids)
    svc.override_check(pid, owner, "outcome_maturity", "test")
    svc.confirm_health(pid, owner, ids)
    svc.estimate(pid)
    svc.refute(pid)
    md = svc.build_report(pid)["report_markdown"]
    assert "NOT DECISION-GRADE" in md  # an override always flags the report


def test_flagged_brief_has_no_recommendation_roi_or_per_user(svc, plan, owner):
    """The executive brief obeys the same decision-grade gate as the technical report."""
    pid, _ = _run_to_report(svc, owner, {**plan, "guardrails": [{"metric": "reply_rate",
                                                                   "non_inferiority_margin": -0.0001}]})
    html = (svc.reports_dir / f"{pid}.html").read_text()
    assert "Do not use these numbers for the decision" in html
    assert "Do not decide from this analysis" in html
    for banned in ("Gross profit per $1", "Per seller who actually uses it", "Causal estimate"):
        assert banned not in html
