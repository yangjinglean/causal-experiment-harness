"""Locked tests: governance guarantees for the marketplace pack (event designs)."""

import pytest

from ceh.harness.contracts import MeasurementPlan, canonical_hash
from ceh.harness.rules import ContractViolation
from ceh.packs.marketplace import simulator as msim


@pytest.fixture
def mds(svc):
    df, truth = msim.simulate(msim.SimConfig(seed=26))
    return svc.register_dataset(df, truth, label="test", pack="marketplace")


@pytest.fixture
def mplan(mds):
    return dict(title="t", question="q", decision="d", dataset_id=mds, design="synthetic_control",
                primary_metric="new_hosts", secondary_metrics=["host_applications", "brand_searches"],
                guardrails=[{"metric": "first_booking_60d", "non_inferiority_margin": -0.03}], owner="Test Owner",
                cost={"cost_per_treated_unit_k": 250, "benchmark_cost_per_outcome": 1000})


def test_event_plan_gets_estimand_unit_and_no_per_adopter(svc, mplan):
    p = svc.draft_plan(mplan).plan
    assert (p.estimand, p.unit, p.cluster, p.report_per_adopter) == ("ATT_event", "city_week", "city_id", False)


def test_activity_metric_cannot_be_primary_for_events(svc, mplan):
    with pytest.raises(ContractViolation, match="activity"):
        svc.draft_plan({**mplan, "primary_metric": "brand_searches"})


def test_design_must_fit_the_assignment(svc, mplan, dataset):
    with pytest.raises(ContractViolation, match="does not fit"):
        svc.draft_plan({**mplan, "design": "staggered_rollout"})
    seller_ds, _ = dataset
    with pytest.raises(ContractViolation, match="does not fit"):
        svc.draft_plan({**mplan, "dataset_id": seller_ds, "primary_metric": "pipeline_k", "guardrails": [],
                        "guardrail_waiver": "x", "cost": None, "secondary_metrics": []})


def test_event_designs_take_cost_not_roi_and_no_per_adopter(svc, mplan):
    roi = {"win_rate": 0.25, "gross_margin": 0.7, "license_cost_per_seller_quarter_k": 0.3}
    with pytest.raises(ContractViolation, match="roi"):
        svc.draft_plan({**mplan, "roi": roi})
    with pytest.raises(ContractViolation, match="report_per_adopter"):
        svc.draft_plan({**mplan, "report_per_adopter": True})
    with pytest.raises(ContractViolation, match="estimand"):
        svc.draft_plan({**mplan, "estimand": "ITT_access"})


def test_no_segment_cuts_with_few_event_units(svc, mplan):
    with pytest.raises(ContractViolation, match="segment"):
        svc.draft_plan({**mplan, "segments": ["regulation"]})


def test_seller_plans_cannot_carry_event_inputs(svc, plan):
    with pytest.raises(ContractViolation, match="window"):
        svc.draft_plan({**plan, "window": {"response_periods": 6}})
    with pytest.raises(ContractViolation, match="cost"):
        svc.draft_plan({**plan, "cost": {"cost_per_treated_unit_k": 10}})


def test_existing_plan_hashes_unchanged(plan):
    """New optional contract fields must not change the hash of plans approved before they existed."""
    mp = MeasurementPlan.model_validate(plan)
    old = {k: v for k, v in mp.model_dump(mode="json").items() if k not in ("window", "cost")}
    assert mp.plan_hash() == canonical_hash(old)


def test_estimates_locked_until_health_confirmed(svc, mplan, owner):
    from ceh.harness.lifecycle import GateError

    pid = svc.draft_plan(mplan).plan_id
    svc.approve(pid, owner)
    out = svc.run_checks(pid)
    assert all(set(c) == {"name", "status", "summary"} for c in out["checks"])
    with pytest.raises(GateError):
        svc.estimate(pid)
    ids = {a["id"] for a in out["untestable_assumptions_for_owner"]}
    assert {"not_chosen_on_trend", "no_concurrent_shocks", "no_spillover"} <= ids


def test_immature_window_fails_until_override(svc, mplan, owner):
    df, truth = msim.simulate(msim.SimConfig(scenario="slow_activation", seed=26))
    ds = svc.register_dataset(df, truth, label="slow", pack="marketplace")
    pid = svc.draft_plan({**mplan, "dataset_id": ds}).plan_id
    svc.approve(pid, owner)
    out = svc.run_checks(pid)
    assert {c["name"]: c["status"] for c in out["checks"]}["event_maturity"] == "fail"
    with pytest.raises(PermissionError, match="event_maturity"):
        svc.confirm_health(pid, owner, [a["id"] for a in out["untestable_assumptions_for_owner"]])
