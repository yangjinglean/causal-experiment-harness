"""Typed contracts shared by every component, the agent tools and the human CLI.

This module is part of the LOCKED harness. Analyst agents cannot edit it: a Claude Code
hook blocks writes to `src/ceh/harness/`. The schemas say *what* a valid measurement
looks like. The components (`ceh.components`) decide *how* it is computed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def canonical_hash(obj: Any) -> str:
    """Stable sha256 of a JSON-serialisable object (sorted keys, no whitespace)."""
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


# ---------------------------------------------------------------- metric catalog


class MetricTier(str, Enum):
    BUSINESS = "business"  # bookings: the quantity the CEO cares about
    SURROGATE = "surrogate"  # pipeline: leading indicator of business value
    ACTIVITY = "activity"  # emails/calls: easy for AI to inflate, never evidence of value
    QUALITY = "quality"  # reply rate: guardrail on customer experience
    CONTROL = "control"  # inbound leads: AI tool cannot plausibly move it (negative control)


class MetricSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    column: str
    tier: MetricTier
    unit: str
    description: str
    maturity_lag_quarters: int = 0
    higher_is_better: bool = True


# ---------------------------------------------------------------- designs


class AssumptionSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    statement: str
    testable: bool
    check: str | None = None  # check that partially tests it, if any
    applies_to: Literal["all", "per_adopter"] = "all"


class DesignSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    available: bool
    summary: str
    estimator: str | None = None
    assumptions: tuple[AssumptionSpec, ...] = ()
    required_checks: tuple[str, ...] = ()
    required_refuters: tuple[str, ...] = ()


# ---------------------------------------------------------------- the plan


class Guardrail(BaseModel):
    metric: str
    non_inferiority_margin: float = Field(
        description="Largest acceptable harm in metric units, as a negative number for "
        "higher-is-better metrics (e.g. -0.01 = reply rate may drop at most 1 point)."
    )


class ROIInputs(BaseModel):
    win_rate: float = Field(gt=0, le=1, description="Share of incremental pipeline expected to close")
    gross_margin: float = Field(gt=0, le=1)
    license_cost_per_seller_quarter_k: float = Field(gt=0, description="$k per licensed seller per quarter")


class MeasurementPlan(BaseModel):
    """The pre-registered measurement contract. Approval binds to its hash."""

    title: str
    question: str = Field(description="The business question, in the stakeholder's words")
    decision: str = Field(description="The decision this measurement informs")
    dataset_id: str
    design: str
    unit: str = "seller_quarter"
    cluster: str = "manager_id"
    primary_metric: str
    secondary_metrics: list[str] = []
    guardrails: list[Guardrail] = []
    guardrail_waiver: str | None = None
    estimand: Literal["ITT_access"] = "ITT_access"
    report_per_adopter: bool = True
    alpha: float = Field(0.05, gt=0, le=0.2)
    segments: list[str] = Field(default=[], description="Pre-specified segments only")
    roi: ROIInputs | None = None
    owner: str = Field(description="Accountable decision owner (DRI)")
    analyst: str = "agent"

    def plan_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


# ---------------------------------------------------------------- results


class Status(str, Enum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


class CheckResult(BaseModel):
    name: str
    status: Status
    summary: str
    stats: dict[str, Any] = {}


class EffectEstimate(BaseModel):
    metric: str
    estimator: str
    estimand: str
    estimate: float
    se: float
    ci_low: float
    ci_high: float
    p_value: float | None = None
    n_units: int
    n_treated_units: int
    baseline_mean: float | None = None
    relative_pct: float | None = None
    detail: dict[str, Any] = {}


class RefutationResult(BaseModel):
    name: str
    passed: bool
    summary: str
    estimate: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None


# ---------------------------------------------------------------- lifecycle record


class State(str, Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"  # human-only transition
    CHECKED = "CHECKED"
    HEALTHY = "HEALTHY"  # human-only transition
    ESTIMATED = "ESTIMATED"
    REFUTED = "REFUTED"
    REPORTED = "REPORTED"
    DECIDED = "DECIDED"  # human-only transition


class Signoff(BaseModel):
    by: str
    at: str = Field(default_factory=now)
    plan_hash: str
    note: str | None = None


class Override(BaseModel):
    check: str
    by: str
    reason: str
    at: str = Field(default_factory=now)
    plan_hash: str


class Decision(BaseModel):
    decision: Literal["scale", "hold", "iterate", "stop"]
    rationale: str
    by: str
    at: str = Field(default_factory=now)
    plan_hash: str
    report_hash: str


class PlanRecord(BaseModel):
    plan_id: str
    version: int = 1
    state: State = State.DRAFT
    plan: MeasurementPlan
    plan_hash: str
    data_hash: str | None = None
    approval: Signoff | None = None
    checks: list[CheckResult] = []
    overrides: list[Override] = []
    health_confirmation: Signoff | None = None
    confirmed_assumptions: list[str] = []
    estimates: dict[str, Any] = {}
    refutations: list[RefutationResult] = []
    report_path: str | None = None
    report_hash: str | None = None
    decision: Decision | None = None
    deviations: list[dict[str, Any]] = []
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)
