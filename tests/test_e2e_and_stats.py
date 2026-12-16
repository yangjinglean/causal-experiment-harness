from ceh.components.did import cs_did, pretrend_test
from ceh.packs.gtm.simulator import SimConfig, simulate


def test_full_lifecycle_and_report(svc, plan, owner, dataset):
    _, truth = dataset
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    svc.confirm_health(pid, owner, [a["id"] for a in chk["untestable_assumptions_for_owner"]])
    est = svc.estimate(pid)
    p = est["primary"]
    assert p["ci_low"] <= truth["pipeline_k"]["itt_per_seller_quarter"] <= p["ci_high"]
    assert est["naive"]["estimate"] > 2 * est["per_adopter"]["estimate"]  # selection bias is visible
    svc.refute(pid)
    out = svc.build_report(pid)
    assert "What this does *not* say" in out["report_markdown"]
    svc.decide(pid, owner, "scale", "test")
    assert svc.status(pid)["state"] == "DECIDED"
    assert svc.ledger.verify()[0]


def test_cs_did_recovers_truth_and_flags_violation():
    df, t = simulate(SimConfig(seed=3))
    r = cs_did(df, ["pipeline_k"])["pipeline_k"]
    s = r.summary()
    assert s["ci_low"] <= t["pipeline_k"]["itt_per_seller_quarter"] <= s["ci_high"]
    dfv, _ = simulate(SimConfig(scenario="pretrend_violation", seed=3))
    pt = pretrend_test(cs_did(dfv, ["pipeline_k"])["pipeline_k"])
    assert min(pt["p_value"], pt["slope_p_value"]) < 0.025
