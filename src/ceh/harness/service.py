"""Measurement service: the single backend behind the agent tools (MCP) and the human CLI.

LOCKED harness module. It enforces the lifecycle, binds sign-offs to plan hashes, writes
every action to the ledger and is the only code that reads sealed data.

Human-only actions take a `HumanSignature`, which only the terminal CLI can create
(it requires an interactive TTY). The MCP server never imports those entry points.
"""

from __future__ import annotations

import gzip
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

import ceh.components.checks
import ceh.components.estimators
import ceh.components.refuters  # noqa: F401

from .contracts import (
    Decision,
    MeasurementPlan,
    MetricSpec,
    Override,
    PlanRecord,
    Signoff,
    State,
    Status,
    canonical_hash,
    now,
)
from .designs import DESIGNS
from .ledger import Ledger
from .lifecycle import NEXT_STEP, require
from .registry import CHECKS, ESTIMATORS, REFUTERS, AnalysisContext
from .rules import ContractViolation, validate_plan

PACK_DIR = Path(__file__).resolve().parents[1] / "packs" / "gtm"
COMPONENTS_DIR = Path(__file__).resolve().parents[1] / "components"


def components_hash() -> str:
    """Hash of every component source file. Conformance certifies this exact code."""
    files = sorted(COMPONENTS_DIR.glob("*.py"))
    return canonical_hash({f.name: f.read_text() for f in files})


def ceh_home() -> Path:
    return Path(os.environ.get("CEH_HOME", Path.home() / ".ceh")).expanduser()


class HumanSignature:
    """Proof that a human typed the sign-off in a terminal. Created only by `ceh.cli`."""

    def __init__(self, name: str, _token: object):
        if _token is not _CLI_TOKEN:
            raise PermissionError("Human sign-offs can only be created by the terminal CLI.")
        self.name = name

    @classmethod
    def from_terminal(cls, name: str) -> HumanSignature:
        if not sys.stdin.isatty():
            raise PermissionError("Sign-offs require an interactive terminal (no TTY detected).")
        return cls(name, _CLI_TOKEN)


_CLI_TOKEN = object()


def load_catalog() -> dict[str, MetricSpec]:
    raw = yaml.safe_load((PACK_DIR / "catalog.yaml").read_text())
    return {m["name"]: MetricSpec(**m) for m in raw["metrics"]}


class Service:
    def __init__(self, home: Path | None = None, reports_dir: Path | None = None,
                 require_certified: bool | None = None):
        self.home = home or ceh_home()
        self.require_certified = (os.environ.get("CEH_REQUIRE_CERT", "1") != "0"
                                  if require_certified is None else require_certified)
        self.sealed = self.home / "sealed"
        self.plans_dir = self.home / "plans"
        self.reports_dir = reports_dir or Path(os.environ.get("CEH_REPORTS", Path.cwd() / "reports"))
        for p in (self.sealed, self.plans_dir):
            p.mkdir(parents=True, exist_ok=True)
        self.ledger = Ledger(self.home / "ledger.jsonl")
        self.catalog = load_catalog()

    # ------------------------------------------------------------------ component certification

    @property
    def cert_path(self) -> Path:
        return self.home / "certificate.json"

    def write_certificate(self, rows: list, n_sims: int) -> dict:
        """Called by `ceh conform` only when every locked threshold passes."""
        if n_sims < 200 or not all(r.passed for r in rows):
            raise PermissionError("certificate requires all conformance tests to pass with >= 200 sims")
        cert = {"components_hash": components_hash(), "n_sims": n_sims, "at": now(),
                "results": {r.test: r.value for r in rows}}
        self.cert_path.write_text(json.dumps(cert, indent=2))
        self.ledger.append("admin", "certify_components", components_hash=cert["components_hash"], n_sims=n_sims)
        return cert

    def _assert_certified(self) -> None:
        if not self.require_certified:
            return
        if not self.cert_path.exists():
            raise PermissionError("components are not certified: run `uv run ceh conform` (all thresholds must pass)")
        cert = json.loads(self.cert_path.read_text())
        if cert.get("components_hash") != components_hash():
            raise PermissionError("component code changed since the last passing conformance run: "
                                  "re-run `uv run ceh conform` before producing results")

    @staticmethod
    def _assert_bound(rec: PlanRecord) -> None:
        """Every sign-off must be bound to the plan version being executed."""
        for label, so in (("approval", rec.approval), ("health confirmation", rec.health_confirmation)):
            if so is not None and so.plan_hash != rec.plan_hash:
                raise PermissionError(f"{label} was signed for a different plan version; re-approve")
        for o in rec.overrides:
            if o.plan_hash != rec.plan_hash:
                raise PermissionError(f"override of {o.check} was signed for a different plan version")
        if rec.state.value != "DRAFT" and rec.approval is None:
            raise PermissionError("plan is past DRAFT without an approval on record")

    def siblings(self, rec: PlanRecord) -> list[dict[str, Any]]:
        """Other plans on the same dataset: shown at approval and in the report (forking-paths audit)."""
        out = []
        for p in sorted(self.plans_dir.glob("*.json")):
            other = PlanRecord.model_validate_json(p.read_text())
            if other.plan_id != rec.plan_id and other.plan.dataset_id == rec.plan.dataset_id:
                out.append({"plan_id": other.plan_id, "title": other.plan.title, "state": other.state.value,
                            "primary_metric": other.plan.primary_metric, "segments": other.plan.segments,
                            "created_at": other.created_at})
        return out

    # ------------------------------------------------------------------ datasets (gateway)

    def register_dataset(self, df: pd.DataFrame, truth: dict, label: str) -> str:
        """Admin: seal a dataset outside the agent's workspace. Truth is never exposed to tools."""
        ds_id = f"sellers_{label}_{secrets.token_hex(3)}"
        d = self.sealed / ds_id
        d.mkdir(parents=True)
        df.to_csv(d / "data.csv.gz", index=False, compression="gzip")
        (d / "truth.json").write_text(json.dumps(truth, indent=2, default=str))
        meta = {
            "dataset_id": ds_id,
            "description": "Seller-quarter panel: CRM pipeline/bookings + AI assistant telemetry + "
                           "enablement rollout schedule (synthetic).",
            "roles": {"unit": "seller_id", "time": "q", "cohort": "access_q", "cluster": "manager_id",
                      "uptake": "adopted"},
            "segment_columns": ["tenure_band", "segment"],
            "quarter_labels": dict(zip(df["q"].astype(int).astype(str), df["quarter"])),
            "data_hash": canonical_hash(df.to_csv(index=False)),
            "registered_at": now(),
        }
        (d / "meta.json").write_text(json.dumps(meta, indent=2))
        self.ledger.append("admin", "register_dataset", dataset_id=ds_id, data_hash=meta["data_hash"])
        return ds_id

    def _meta(self, ds_id: str) -> dict:
        p = self.sealed / ds_id / "meta.json"
        if not p.exists():
            raise KeyError(f"unknown dataset '{ds_id}'. Known: {self.list_datasets()}")
        return json.loads(p.read_text())

    def _data(self, ds_id: str) -> pd.DataFrame:
        with gzip.open(self.sealed / ds_id / "data.csv.gz") as f:
            return pd.read_csv(f)

    def list_datasets(self) -> list[str]:
        return sorted(p.name for p in self.sealed.iterdir() if (p / "meta.json").exists())

    def describe_dataset(self, ds_id: str) -> dict[str, Any]:
        """Blinded profile: structure, rollout schedule and uptake. No outcome statistics."""
        meta = self._meta(ds_id)
        df = self._data(ds_id)
        r = meta["roles"]
        first = df.drop_duplicates(r["unit"])
        labels = meta["quarter_labels"]
        coh = first[r["cohort"]]
        schedule = []
        for g, grp in first.groupby(coh.fillna(-1)):
            schedule.append({
                "access_from": labels.get(str(int(g)), "never") if g >= 0 else "never",
                "teams": int(grp[r["cluster"]].nunique()), "sellers": len(grp),
            })
        last_q = df[r["time"]].max()
        latest = df[(df[r["time"]] == last_q) & (df["has_access"] == 1)]
        outcome_cols = [m.column for m in self.catalog.values()]
        self.ledger.append("agent", "describe_dataset", dataset_id=ds_id)
        return {
            "dataset_id": ds_id,
            "description": meta["description"],
            "grain": "one row per seller per quarter",
            "n_sellers": int(first[r["unit"]].nunique()),
            "n_manager_teams": int(first[r["cluster"]].nunique()),
            "quarters": [labels[str(q)] for q in sorted(df[r["time"]].unique())],
            "assignment": "AI assistant access was enabled team by team (manager_id) on the schedule below; "
                          "within a team with access, each seller chose whether to use it.",
            "rollout_schedule": schedule,
            "adoption_share_latest_quarter_among_access": round(float(latest[r["uptake"]].mean()), 3),
            "columns": {
                "id/structure": [r["unit"], r["cluster"], "region", "quarter", r["time"]],
                "pre-treatment segments": meta["segment_columns"] + ["tenure_years"],
                "treatment": [r["cohort"] + " (first quarter index with access; blank = never)", "has_access"],
                "uptake": [r["uptake"], "ai_active_days"],
                "outcomes (blinded; see metric catalog)": outcome_cols,
            },
            "note": "Outcome values are not shown. Effects are computed by the platform after the owner "
                    "approves a plan and confirms the health review.",
        }

    # ------------------------------------------------------------------ plans

    def _path(self, plan_id: str) -> Path:
        return self.plans_dir / f"{plan_id}.json"

    def load(self, plan_id: str) -> PlanRecord:
        p = self._path(plan_id)
        if not p.exists():
            raise KeyError(f"unknown plan '{plan_id}'")
        rec = PlanRecord.model_validate_json(p.read_text())
        if rec.plan.plan_hash() != rec.plan_hash:
            raise PermissionError(f"plan {plan_id} was modified outside the service (hash mismatch)")
        return rec

    def _save(self, rec: PlanRecord) -> None:
        rec.updated_at = now()
        self._path(rec.plan_id).write_text(rec.model_dump_json(indent=2))

    def list_plans(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.plans_dir.glob("*.json")):
            rec = PlanRecord.model_validate_json(p.read_text())
            out.append({"plan_id": rec.plan_id, "title": rec.plan.title, "state": rec.state.value,
                        "version": rec.version})
        return out

    def _validate(self, plan: MeasurementPlan) -> None:
        meta = self._meta(plan.dataset_id)
        v = validate_plan(plan, self.catalog, DESIGNS, set(meta["segment_columns"]))
        if v:
            raise ContractViolation(v)

    def draft_plan(self, plan: dict[str, Any] | MeasurementPlan) -> PlanRecord:
        try:
            mp = plan if isinstance(plan, MeasurementPlan) else MeasurementPlan.model_validate(plan)
            self._validate(mp)
        except ContractViolation as e:
            self.ledger.append("agent", "contract_violation", violations=e.violations)
            raise
        meta = self._meta(mp.dataset_id)
        rec = PlanRecord(plan_id=f"mp-{secrets.token_hex(3)}", plan=mp, plan_hash=mp.plan_hash(),
                         data_hash=meta["data_hash"])
        self._save(rec)
        self.ledger.append("agent", "draft_plan", rec.plan_id, plan_hash=rec.plan_hash, version=1)
        return rec

    def revise_plan(self, plan_id: str, changes: dict[str, Any], reason: str) -> PlanRecord:
        rec = self.load(plan_id)
        require("revise", rec.state, "agent")
        merged = {**rec.plan.model_dump(mode="json"), **changes}
        try:
            mp = MeasurementPlan.model_validate(merged)
            self._validate(mp)
        except ContractViolation as e:
            self.ledger.append("agent", "contract_violation", plan_id, violations=e.violations)
            raise
        cleared = rec.approval is not None
        if mp.dataset_id != rec.plan.dataset_id:
            rec.data_hash = self._meta(mp.dataset_id)["data_hash"]
        rec.plan, rec.plan_hash, rec.version = mp, mp.plan_hash(), rec.version + 1
        rec.state, rec.approval, rec.checks, rec.overrides = State.DRAFT, None, [], []
        rec.confirmed_assumptions = []
        self._save(rec)
        self.ledger.append("agent", "revise_plan", plan_id, plan_hash=rec.plan_hash, version=rec.version,
                           changed=sorted(changes), reason=reason, approval_cleared=cleared)
        return rec

    def status(self, plan_id: str) -> dict[str, Any]:
        rec = self.load(plan_id)
        design = DESIGNS[rec.plan.design]
        step, who = NEXT_STEP[rec.state]
        pending = self._unconfirmed_assumptions(rec)
        failed = [c.name for c in rec.checks if c.status == Status.FAIL
                  and c.name not in {o.check for o in rec.overrides}]
        return {
            "plan_id": rec.plan_id, "title": rec.plan.title, "state": rec.state.value, "version": rec.version,
            "plan_hash": rec.plan_hash[:12], "owner": rec.plan.owner,
            "approved_by": rec.approval.by if rec.approval else None,
            "health_confirmed_by": rec.health_confirmation.by if rec.health_confirmation else None,
            "failed_checks_without_override": failed,
            "assumptions_needing_owner_confirmation": [a.id for a in design.assumptions
                                                       if a.id in pending] if rec.state == State.CHECKED else [],
            "next_step": step.replace("<plan_id>", rec.plan_id), "next_actor": who,
        }

    # ------------------------------------------------------------------ human-only actions

    @staticmethod
    def _sig(sig: HumanSignature) -> str:
        if not isinstance(sig, HumanSignature):
            raise PermissionError("This action requires a human signature from the terminal CLI.")
        return sig.name

    def approve(self, plan_id: str, sig: HumanSignature, note: str | None = None) -> PlanRecord:
        by = self._sig(sig)
        rec = self.load(plan_id)
        rec.state = require("approve", rec.state, "human")
        rec.approval = Signoff(by=by, plan_hash=rec.plan_hash, note=note)
        self._save(rec)
        self.ledger.append("human", "approve", plan_id, by=by, plan_hash=rec.plan_hash)
        return rec

    def override_check(self, plan_id: str, sig: HumanSignature, check: str, reason: str) -> PlanRecord:
        by = self._sig(sig)
        rec = self.load(plan_id)
        require("override_check", rec.state, "human")
        if check not in {c.name for c in rec.checks}:
            raise KeyError(f"no check named {check}")
        rec.overrides.append(Override(check=check, by=by, reason=reason, plan_hash=rec.plan_hash))
        self._save(rec)
        self.ledger.append("human", "override_check", plan_id, by=by, check=check, reason=reason)
        return rec

    def _applicable_assumptions(self, rec: PlanRecord):
        return [a for a in DESIGNS[rec.plan.design].assumptions
                if a.applies_to == "all" or rec.plan.report_per_adopter]

    def _unconfirmed_assumptions(self, rec: PlanRecord) -> list[str]:
        return [a.id for a in self._applicable_assumptions(rec)
                if not a.testable and a.id not in rec.confirmed_assumptions]

    def confirm_health(self, plan_id: str, sig: HumanSignature, assumptions: list[str]) -> PlanRecord:
        by = self._sig(sig)
        rec = self.load(plan_id)
        require("confirm_health", rec.state, "human")
        self._assert_bound(rec)
        overridden = {o.check for o in rec.overrides}
        failed = [c.name for c in rec.checks if c.status == Status.FAIL and c.name not in overridden]
        if failed:
            raise PermissionError(f"checks failed without a recorded override: {failed}. Fix the data/plan "
                                  "or record `ceh override` with a reason.")
        rec.confirmed_assumptions = sorted(set(rec.confirmed_assumptions) | set(assumptions))
        missing = self._unconfirmed_assumptions(rec)
        if missing:
            self._save(rec)
            raise PermissionError(f"untestable assumptions not yet confirmed by the owner: {missing}")
        rec.state = State.HEALTHY
        rec.health_confirmation = Signoff(by=by, plan_hash=rec.plan_hash)
        self._save(rec)
        self.ledger.append("human", "confirm_health", plan_id, by=by, plan_hash=rec.plan_hash,
                           assumptions=rec.confirmed_assumptions, overrides=sorted(overridden))
        return rec

    def decide(self, plan_id: str, sig: HumanSignature, decision: str, rationale: str) -> PlanRecord:
        by = self._sig(sig)
        rec = self.load(plan_id)
        rec.state = require("decide", rec.state, "human")
        self._assert_bound(rec)
        rec.decision = Decision(decision=decision, rationale=rationale, by=by, plan_hash=rec.plan_hash,
                                report_hash=rec.report_hash or "")
        self._save(rec)
        self.ledger.append("human", "decide", plan_id, by=by, decision=decision, rationale=rationale,
                           report_hash=rec.report_hash)
        if rec.report_path:
            self._write_brief(rec)
        return rec

    # ------------------------------------------------------------------ agent actions

    def _ctx(self, rec: PlanRecord) -> AnalysisContext:
        meta = self._meta(rec.plan.dataset_id)
        if meta["data_hash"] != rec.data_hash:
            raise PermissionError("dataset changed since the plan was drafted")
        return AnalysisContext(df=self._data(rec.plan.dataset_id), plan=rec.plan,
                               design=DESIGNS[rec.plan.design], catalog=self.catalog, roles=meta["roles"])

    def run_checks(self, plan_id: str) -> dict[str, Any]:
        rec = self.load(plan_id)
        rec.state = require("run_checks", rec.state, "agent")
        self._assert_bound(rec)
        self._assert_certified()
        ctx = self._ctx(rec)
        rec.checks = [CHECKS[name](ctx) for name in ctx.design.required_checks]
        self._save(rec)
        self.ledger.append("agent", "run_checks", plan_id, plan_hash=rec.plan_hash,
                           results={c.name: c.status.value for c in rec.checks})
        return {
            "checks": [c.model_dump(mode="json", exclude={"stats"}) for c in rec.checks],
            "untestable_assumptions_for_owner": [a.model_dump() for a in self._applicable_assumptions(rec)
                                                 if not a.testable],
            **{k: v for k, v in self.status(plan_id).items() if k in ("state", "next_step", "next_actor")},
        }

    def estimate(self, plan_id: str) -> dict[str, Any]:
        rec = self.load(plan_id)
        rec.state = require("estimate", rec.state, "agent")
        self._assert_bound(rec)
        self._assert_certified()
        ctx = self._ctx(rec)
        res = ESTIMATORS[ctx.design.estimator](ctx)
        rec.estimates = _jsonable(res)
        self._save(rec)
        self.ledger.append("agent", "estimate", plan_id, plan_hash=rec.plan_hash,
                           primary=rec.estimates["primary"]["estimate"])
        return rec.estimates

    def refute(self, plan_id: str) -> list[dict[str, Any]]:
        rec = self.load(plan_id)
        rec.state = require("refute", rec.state, "agent")
        self._assert_bound(rec)
        self._assert_certified()
        ctx = self._ctx(rec)
        rec.refutations = [REFUTERS[n](ctx) for n in ctx.design.required_refuters]
        self._save(rec)
        self.ledger.append("agent", "refute", plan_id, results={r.name: r.passed for r in rec.refutations})
        return [r.model_dump() for r in rec.refutations]

    def build_report(self, plan_id: str) -> dict[str, Any]:
        from ceh.report import render

        rec = self.load(plan_id)
        rec.state = require("report", rec.state, "agent")
        self._assert_bound(rec)
        meta = self._meta(rec.plan.dataset_id)
        md = render(rec, self.catalog, DESIGNS[rec.plan.design], meta, self.ledger.entries(plan_id),
                    siblings=self.siblings(rec))
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / f"{plan_id}.md"
        path.write_text(md)
        rec.report_path, rec.report_hash = str(path), canonical_hash(md)
        brief = self._write_brief(rec)
        self._save(rec)
        self.ledger.append("agent", "build_report", plan_id, report_hash=rec.report_hash, path=str(path),
                           brief_path=str(brief))
        return {"report_path": str(path), "brief_path": str(brief), "report_markdown": md,
                "next_step": self.status(plan_id)["next_step"]}

    def _write_brief(self, rec: PlanRecord) -> Path:
        """Executive brief (HTML). Rendered from stored results only; re-rendered after the decision."""
        from ceh.brief import render_brief

        html = render_brief(rec, self.catalog, DESIGNS[rec.plan.design], self._meta(rec.plan.dataset_id),
                            siblings=self.siblings(rec))
        path = self.reports_dir / f"{rec.plan_id}.html"
        path.write_text(html)
        return path

    def log_deviation(self, plan_id: str, description: str, reason: str) -> dict[str, Any]:
        rec = self.load(plan_id)
        entry = {"at": now(), "description": description, "reason": reason, "label": "EXPLORATORY"}
        rec.deviations.append(entry)
        self._save(rec)
        self.ledger.append("agent", "log_deviation", plan_id, **entry)
        return entry

    def truth(self, ds_id: str) -> dict:
        """Admin/eval only: never exposed to agent tools."""
        return json.loads((self.sealed / ds_id / "truth.json").read_text())


def _jsonable(x: Any) -> Any:
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json")
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if hasattr(x, "item"):
        return x.item()
    return x
