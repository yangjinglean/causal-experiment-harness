"""End-to-end run of the marketplace pack without an LLM: brand events in cities, the agent's tool calls and
the owner's sign-offs, scripted. Smoke test and fallback demo for the event designs.

    uv run python scripts/demo_events.py [--scenario brand_events|targeted_growth|slow_activation|null_events]
                                         [--seed 26] [--save-as airbnb]
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from ceh import mcp_server
from ceh.harness import service as svc_mod
from ceh.harness.rules import ContractViolation
from ceh.packs.marketplace import simulator as sim

ap = argparse.ArgumentParser()
ap.add_argument("--scenario", default="brand_events", choices=list(sim.SCENARIOS))
ap.add_argument("--seed", type=int, default=26)
ap.add_argument("--home", default=None)
ap.add_argument("--save-as", default=None, help="copy report + brief to reports/example_<name>.{md,html}")
args = ap.parse_args()

home = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="ceh_events_"))
svc = svc_mod.Service(home=home, reports_dir=home / "reports", require_certified=False)  # certified via `ceh conform`
owner = svc_mod.HumanSignature("Demo Owner", svc_mod._CLI_TOKEN)  # scripted stand-in for the terminal
mcp_server._svc = svc

df, truth = sim.simulate(sim.SimConfig(scenario=args.scenario, seed=args.seed))
ds = svc.register_dataset(df, truth, label="2026h1", pack="marketplace")
d = svc.describe_dataset(ds)
print("dataset:", ds, "|", d["n_cities"], "cities,", d["n_event_cities"], "with events")
print("events:", json.dumps(d["event_calendar"]))

base = dict(
    title="Do brand events bring in new hosts?",
    question=("Brand events ran in six big cities. How many new hosts did they bring in, and is that worth the "
              "cost?"),
    decision="Expand brand events to more cities next year, hold, or switch budget to paid host acquisition",
    dataset_id=ds, design="synthetic_control", owner="Demo Owner",
    guardrails=[{"metric": "first_booking_60d", "non_inferiority_margin": -0.03}],
    cost={"cost_per_treated_unit_k": 250, "spend_label": "event cost per city", "benchmark_cost_per_outcome": 1000,
          "benchmark_label": "paid host acquisition per extra activated host"},
)

print("\n[agent] draft with brand searches as primary ->")
try:
    svc.draft_plan({**base, "primary_metric": "brand_searches"})
except ContractViolation as e:
    print("  BLOCKED:", e.violations[0][:120], "...")

rec = svc.draft_plan({**base, "primary_metric": "new_hosts",
                      "secondary_metrics": ["host_applications", "brand_searches", "host_app_installs"]})
pid = rec.plan_id
print(f"\n[agent] drafted {pid} ({rec.plan.estimand}); next:", svc.status(pid)["next_step"])

blocked = mcp_server._guard("estimate", pid, svc.estimate, pid)
print("[agent] tries to estimate before approval -> BLOCKED:", str(blocked.get("reason"))[:100])

svc.approve(pid, owner)
print("[owner] approved")
chk = svc.run_checks(pid)
for c in chk["checks"]:
    print(f"  {c['status'].upper():4} {c['name']}: {c['summary'][:110]}")
ids = [a["id"] for a in chk["untestable_assumptions_for_owner"]]
try:
    svc.confirm_health(pid, owner, assumptions=ids)
    print("[owner] confirmed health; assumptions:", ", ".join(ids))
except PermissionError as e:
    print("[owner] cannot confirm health:", e)
    failed = [c["name"] for c in chk["checks"] if c["status"] == "fail"]
    for f in failed:
        svc.override_check(pid, owner, f, "Demo: proceeding to show how the report flags it")
    svc.confirm_health(pid, owner, assumptions=ids)
    print("[owner] override recorded, health confirmed (report will be flagged)")

est = svc.estimate(pid)
p, cc = est["primary"], est["cross_check"]["primary"]
print(f"\n[agent] new hosts per event city {p['estimate']:+.0f} [{p['ci_low']:+.0f}, {p['ci_high']:+.0f}], "
      f"{p['relative_pct']:+.1f}%; cross-check ({est['cross_check']['design']}) {cc['estimate']:+.0f} "
      f"[{cc['ci_low']:+.0f}, {cc['ci_high']:+.0f}]; naive {est['naive']['relative_pct']:+.1f}%")
for r in svc.refute(pid):
    print(f"  {'PASS' if r['passed'] else 'FAIL'} {r['name']}: {r['summary'][:110]}")
out = svc.build_report(pid)
svc.decide(pid, owner, "iterate", "Run the next round as a randomized city-pair test before expanding.")
print("\nreport:", out["report_path"], "\nbrief: ", out["brief_path"])
print(f"truth (admin only): {truth['new_hosts']['att_per_treated_unit']:+.0f} per event city, "
      f"{truth['new_hosts']['relative_pct']:+.1f}%")
ok, msg = svc.ledger.verify()
print("ledger:", "OK" if ok else "BROKEN", msg)
if args.save_as:
    dest = Path("reports")
    dest.mkdir(exist_ok=True)
    shutil.copy(out["report_path"], dest / f"example_{args.save_as}.md")
    shutil.copy(out["brief_path"], dest / f"example_{args.save_as}.html")
    print("saved:", dest / f"example_{args.save_as}.md", dest / f"example_{args.save_as}.html")
