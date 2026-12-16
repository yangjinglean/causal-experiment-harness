"""End-to-end run of the lifecycle without an LLM: the agent's tool calls and the owner's
sign-offs, scripted. Used as a smoke test and as a fallback demo.

    uv run python scripts/demo_e2e.py [--scenario rollout_waves|pretrend_violation] [--seed 7]
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from ceh import mcp_server
from ceh.harness import service as svc_mod
from ceh.harness.rules import ContractViolation
from ceh.packs.gtm.simulator import SimConfig, simulate

ap = argparse.ArgumentParser()
ap.add_argument("--scenario", default="rollout_waves")
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--home", default=None)
ap.add_argument("--save-as", default=None, help="copy report + brief to reports/example_<name>.{md,html}")
args = ap.parse_args()

home = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="ceh_demo_"))
svc = svc_mod.Service(home=home, reports_dir=home / "reports", require_certified=False)  # certified via `ceh conform`
owner = svc_mod.HumanSignature("Demo Owner", svc_mod._CLI_TOKEN)  # scripted stand-in for the terminal

df, truth = simulate(SimConfig(scenario=args.scenario, seed=args.seed))
ds = svc.register_dataset(df, truth, label="2026q4")
print("dataset:", json.dumps(svc.describe_dataset(ds)["rollout_schedule"]))

base = dict(
    title="Do sellers benefit from the AI assistant?",
    question="Sellers are using the AI assistant. How much does it help them, and is it worth the cost?",
    decision="Scale the AI assistant to all sellers in 2027, hold, or iterate on enablement",
    dataset_id=ds, design="staggered_rollout", owner="Demo Owner",
    guardrails=[{"metric": "reply_rate", "non_inferiority_margin": -0.01}],
    roi={"win_rate": 0.25, "gross_margin": 0.7, "license_cost_per_seller_quarter_k": 0.3},
)

print("\n[agent] draft with activities as primary ->")
try:
    svc.draft_plan({**base, "primary_metric": "activities"})
except ContractViolation as e:
    print("  BLOCKED:", e.violations[0][:120], "...")

rec = svc.draft_plan({**base, "primary_metric": "pipeline_k", "secondary_metrics": ["activities", "bookings_k"],
                      "segments": ["tenure_band"]})
pid = rec.plan_id
print(f"\n[agent] drafted {pid}; status:", svc.status(pid)["next_step"])

print("\n[agent] tries to estimate before approval ->")
# Same wrapper the MCP tool uses, so the block is written to the ledger as in a live session.
mcp_server._svc = svc
blocked = mcp_server._guard("estimate", pid, svc.estimate, pid)
print("  BLOCKED:", str(blocked.get("reason", blocked))[:140])

svc.approve(pid, owner)
print("[owner] approved")
chk = svc.run_checks(pid)
for c in chk["checks"]:
    print(f"  {c['status'].upper():4} {c['name']}: {c['summary'][:110]}")

try:
    svc.confirm_health(pid, owner, assumptions=[a["id"] for a in chk["untestable_assumptions_for_owner"]])
    print("[owner] confirmed health")
except PermissionError as e:
    print("[owner] cannot confirm health:", e)
    svc.override_check(pid, owner, "pretrends", "Demo: proceeding to show how the report flags it")
    svc.confirm_health(pid, owner, assumptions=[a["id"] for a in chk["untestable_assumptions_for_owner"]])
    print("[owner] override recorded, health confirmed (report will be flagged)")

est = svc.estimate(pid)
svc.refute(pid)
out = svc.build_report(pid)
flagged = bool(svc.load(pid).overrides)
if flagged:
    svc.decide(pid, owner, "hold", "Analysis is not decision-grade (pre-trends failed). Re-run next quarter "
               "with the rollout randomized by manager team.")
else:
    svc.decide(pid, owner, "scale", "Clean design and positive ROI. Expand in waves, newer reps first, "
               "and confirm with bookings in two quarters.")
print("\nreport:", out["report_path"])
p = est["primary"]
print(f"primary ITT {p['estimate']:.1f} [{p['ci_low']:.1f}, {p['ci_high']:.1f}]  truth "
      f"{truth['pipeline_k']['itt_per_seller_quarter']:.1f}")
pa = est["per_adopter"]
print(f"per adopter {pa['estimate']:.1f} [{pa['ci_low']:.1f}, {pa['ci_high']:.1f}]  truth "
      f"{truth['pipeline_k']['per_adopter_seller_quarter']:.1f}")
print("naive gap", round(est["naive"]["estimate"], 1))
print("brief:", out["brief_path"])
print("ledger:", svc.ledger.verify())
if args.save_as:
    import shutil

    dest = Path(__file__).resolve().parents[1] / "reports"
    shutil.copy(out["report_path"], dest / f"example_{args.save_as}.md")
    shutil.copy(out["brief_path"], dest / f"example_{args.save_as}.html")
    print("saved to", dest / f"example_{args.save_as}.html")
