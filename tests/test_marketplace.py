"""Marketplace pack end to end: brand events in cities, through the same lifecycle as the seller pack."""

import json

import pytest

from ceh import mcp_server
from ceh.packs.marketplace import simulator as msim


@pytest.fixture
def event_run(svc, owner, monkeypatch):
    monkeypatch.setattr(mcp_server, "_svc", svc)
    df, truth = msim.simulate(msim.SimConfig(seed=26))
    ds = svc.register_dataset(df, truth, label="test", pack="marketplace")
    plan = dict(title="Do brand events bring in new hosts?", question="q", decision="d", dataset_id=ds,
                design="synthetic_control", primary_metric="new_hosts",
                secondary_metrics=["host_applications", "brand_searches", "host_app_installs"],
                guardrails=[{"metric": "first_booking_60d", "non_inferiority_margin": -0.03}], owner="Test Owner",
                cost={"cost_per_treated_unit_k": 250, "spend_label": "event cost per city",
                      "benchmark_cost_per_outcome": 1000,
                      "benchmark_label": "paid host acquisition per extra activated host"})
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    svc.confirm_health(pid, owner, [a["id"] for a in chk["untestable_assumptions_for_owner"]])
    est = svc.estimate(pid)
    svc.refute(pid)
    rep = svc.build_report(pid)
    return svc, ds, pid, truth, chk, est, rep


def test_describe_is_blinded_and_shows_the_event_calendar(svc, event_run):
    svc, ds, *_ = event_run
    d = svc.describe_dataset(ds)
    assert d["n_event_cities"] == 6 and len(d["event_calendar"]) == 6
    assert set(d["designs_for_this_assignment"]) == {"synthetic_control", "did_permutation"}
    blob = json.dumps(d)
    assert "new_hosts" in blob  # column names only
    assert not any(k in blob for k in ("att_per_treated_unit", "relative_pct"))


def test_catalog_follows_the_dataset(event_run):
    _, ds, *_ = event_run
    cat = mcp_server.get_metric_catalog(ds)
    assert cat["new_hosts"]["tier"] == "business" and cat["new_hosts"]["uses_unit_lag"]
    assert "pipeline_k" in mcp_server.get_metric_catalog()  # default stays the seller catalog


def test_estimate_covers_truth_and_runs_the_cross_check(event_run):
    _, _, _, truth, chk, est, _ = event_run
    assert {c["status"] for c in chk["checks"]} <= {"pass", "warn"}
    p = est["primary"]
    assert p["ci_low"] <= truth["new_hosts"]["att_per_treated_unit"] <= p["ci_high"] and p["ci_low"] > 0
    cc = est["cross_check"]
    assert cc["design"] == "did_permutation" and cc["primary"]["ci_low"] > 0
    assert len(est["by_unit"]) == 6 and est["naive"]["relative_pct"] > p["relative_pct"]


def test_report_and_brief(event_run):
    svc, _, pid, _, _, _, rep = event_run
    md = rep["report_markdown"]
    assert "Second method (did_permutation)" in md and "Cost per incremental new host" in md
    html = (svc.reports_dir / f"{pid}.html").read_text()
    assert "Why the naive comparison is wrong" in html and "synthetic comparison" in html
    assert pid not in html.split("</header>")[0]  # no plan id in the brief header
