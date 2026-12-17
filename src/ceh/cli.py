"""Human-facing terminal CLI. Sign-offs (approve, confirm-health, override, decide) happen
here and only here: they need an interactive terminal and a typed name, and Claude Code
hooks block the agent from invoking them.

    ceh simulate --scenario rollout_waves     # admin: register a synthetic seller dataset
    ceh simulate --pack marketplace           # admin: register a synthetic city-week dataset (brand events)
    ceh plans | ceh status <plan_id> | ceh show <plan_id>
    ceh approve <plan_id>
    ceh confirm-health <plan_id>
    ceh override <plan_id> --check pretrends --reason "..."
    ceh decide <plan_id> --decision scale --rationale "..."
    ceh ledger --verify | ceh conform --sims 200 | ceh truth <dataset_id>
    ceh mode analyst|developer|maintainer     # human: what the Claude Code agent may do in this repo
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ceh.harness.designs import DESIGNS
from ceh.harness.service import HumanSignature, Service


def _sign(prompt: str) -> HumanSignature:
    if not sys.stdin.isatty():
        sys.exit("Sign-offs need an interactive terminal. Run this command yourself, not through an agent.")
    print(prompt)
    name = input("Type your full name to sign (empty to cancel): ").strip()
    if not name:
        sys.exit("Cancelled.")
    return HumanSignature.from_terminal(name)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="ceh", description="Causal experiment harness (human CLI)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate", help="admin: register a synthetic dataset (sellers or marketplace cities)")
    s.add_argument("--pack", default="gtm", choices=["gtm", "marketplace"])
    s.add_argument("--scenario", default=None,
                   help="gtm: rollout_waves | pretrend_violation; marketplace: brand_events | targeted_growth | "
                        "slow_activation | null_events")
    s.add_argument("--seed", type=int, default=None)
    s.add_argument("--label", default=None)
    sub.add_parser("datasets")
    sub.add_parser("plans")
    for name in ("status", "show"):
        sub.add_parser(name).add_argument("plan_id")
    a = sub.add_parser("approve")
    a.add_argument("plan_id")
    a.add_argument("--note")
    sub.add_parser("confirm-health").add_argument("plan_id")
    o = sub.add_parser("override")
    o.add_argument("plan_id")
    o.add_argument("--check", required=True)
    o.add_argument("--reason", required=True)
    d = sub.add_parser("decide")
    d.add_argument("plan_id")
    d.add_argument("--decision", required=True, choices=["scale", "hold", "iterate", "stop"])
    d.add_argument("--rationale", required=True)
    lg = sub.add_parser("ledger")
    lg.add_argument("--verify", action="store_true")
    lg.add_argument("--plan")
    c = sub.add_parser("conform")
    c.add_argument("--sims", type=int, default=200)
    c.add_argument("--out", default="docs/conformance.md")
    sub.add_parser("truth").add_argument("dataset_id")
    md = sub.add_parser("mode", help="human: set the agent's mode for Claude Code sessions")
    md.add_argument("mode", nargs="?", choices=["analyst", "developer", "maintainer"])
    args = ap.parse_args(argv)

    svc = Service()
    if args.cmd == "simulate":
        if args.pack == "marketplace":
            from ceh.packs.marketplace import simulator as sim

            scenario, seed, label, grain = args.scenario or "brand_events", 26, "2026h1", "city-weeks"
        else:
            from ceh.packs.gtm import simulator as sim

            scenario, seed, label, grain = args.scenario or "rollout_waves", 7, "2026q4", "seller-quarters"
        if scenario not in sim.SCENARIOS:
            sys.exit(f"unknown scenario '{scenario}' for pack {args.pack}: {list(sim.SCENARIOS)}")
        df, truth = sim.simulate(sim.SimConfig(scenario=scenario, seed=args.seed if args.seed is not None else seed))
        ds = svc.register_dataset(df, truth, label=args.label or label, pack=args.pack)
        print(f"Registered dataset {ds} ({len(df):,} {grain}). Truth is sealed in {svc.sealed / ds}.")
    elif args.cmd == "datasets":
        _print(svc.list_datasets())
    elif args.cmd == "plans":
        _print(svc.list_plans())
    elif args.cmd == "status":
        _print(svc.status(args.plan_id))
    elif args.cmd == "show":
        rec = svc.load(args.plan_id)
        _print({"state": rec.state.value, "version": rec.version, "plan_hash": rec.plan_hash,
                "plan": rec.plan.model_dump(mode="json")})
    elif args.cmd == "approve":
        rec = svc.load(args.plan_id)
        print(f"\nPlan {rec.plan_id} v{rec.version}  hash {rec.plan_hash[:12]}")
        _print(rec.plan.model_dump(mode="json"))
        sibs = svc.siblings(rec)
        if sibs:
            print(f"\nNote: {len(sibs)} other plan(s) exist on this dataset (check for result shopping):")
            for sb in sibs:
                print(f"  {sb['plan_id']}  {sb['state']:9} primary={sb['primary_metric']}  {sb['title']}")
        sig = _sign(f"\nApprove this plan as owner '{rec.plan.owner}'? Approval binds to this exact hash; "
                    "any later edit clears it.")
        svc.approve(args.plan_id, sig, note=args.note)
        print(f"Approved by {sig.name}. Next: the agent runs health checks.")
    elif args.cmd == "confirm-health":
        rec = svc.load(args.plan_id)
        print(f"\nHealth review for {rec.plan_id} ({rec.state.value})\n")
        for ch in rec.checks:
            ov = " (overridden)" if ch.name in {x.check for x in rec.overrides} else ""
            print(f"  [{ch.status.value.upper()}{ov}] {ch.name}: {ch.summary}\n")
        design = DESIGNS[rec.plan.design]
        confirmed = []
        print("Untestable assumptions: only you can vouch for these from business context.\n")
        for asm in design.assumptions:
            if asm.testable or (asm.applies_to == "per_adopter" and not rec.plan.report_per_adopter):
                continue
            ans = input(f"  {asm.id}: {asm.statement}\n  Confirm? [y/N] ").strip().lower()
            if ans == "y":
                confirmed.append(asm.id)
        sig = _sign("\nConfirm the health review? This unlocks effect estimates.")
        try:
            svc.confirm_health(args.plan_id, sig, confirmed)
            print(f"Health confirmed by {sig.name}. Effects are now unlocked for the agent.")
        except PermissionError as e:
            sys.exit(f"Not confirmed: {e}")
    elif args.cmd == "override":
        sig = _sign(f"Override failed check '{args.check}'? The report will be marked NOT DECISION-GRADE.")
        svc.override_check(args.plan_id, sig, args.check, args.reason)
        print("Override recorded.")
    elif args.cmd == "decide":
        rec = svc.load(args.plan_id)
        print(f"Report: {rec.report_path}")
        sig = _sign(f"Record decision '{args.decision}' for {args.plan_id}?")
        svc.decide(args.plan_id, sig, args.decision, args.rationale)
        print(f"Decision '{args.decision}' recorded by {sig.name}.")
    elif args.cmd == "ledger":
        if args.verify:
            ok, msg = svc.ledger.verify()
            print(("OK " if ok else "BROKEN ") + msg)
        else:
            for e in svc.ledger.entries(args.plan):
                print(f"{e['ts']}  {e['actor']:5}  {e['action']:20} {e.get('plan_id') or ''}")
    elif args.cmd == "conform":
        from ceh.harness import conformance

        rows = conformance.run(args.sims) + conformance.run_events(args.sims)
        power = conformance.violation_power(max(50, args.sims // 5))
        md = conformance.to_markdown(rows, args.sims, conformance.naive_bias(50), power,
                                     events_extra=conformance.events_naive(50))
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(md)
        print(md)
        if all(r.passed for r in rows) and args.sims >= 200:
            cert = svc.write_certificate(rows, args.sims)
            print(f"Certified components {cert['components_hash'][:12]} ({svc.cert_path}).")
        else:
            print("NOT certified: every test must pass with --sims >= 200.")
            sys.exit(1)
    elif args.cmd == "mode":
        mode_file = svc.home / "mode"
        current = mode_file.read_text().strip() if mode_file.exists() else "analyst"
        if not args.mode:
            print(current)
            return
        _sign(f"Switch the Claude Code agent from '{current}' to '{args.mode}' mode for this repo?")
        mode_file.write_text(args.mode)
        svc.ledger.append("human", "set_mode", mode=args.mode, previous=current)
        print(f"Mode set to {args.mode}. Restart nothing: the guard reads it on every tool call.")
    elif args.cmd == "truth":
        _sign("Reveal the planted truth? (admin/eval only; never show this to the analyst agent)")
        _print(svc.truth(args.dataset_id))


if __name__ == "__main__":
    main()
