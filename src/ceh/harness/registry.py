"""Component registry and analysis context (LOCKED harness module).

Components (checks, estimators, refuters) live in `ceh.components` and register here.
The harness decides which components a design *requires*; components decide *how* to compute.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .contracts import CheckResult, DesignSpec, MeasurementPlan, MetricSpec, RefutationResult

CheckFn = Callable[["AnalysisContext"], CheckResult]
RefuterFn = Callable[["AnalysisContext"], RefutationResult]
EstimatorFn = Callable[["AnalysisContext"], dict[str, Any]]

CHECKS: dict[str, CheckFn] = {}
REFUTERS: dict[str, RefuterFn] = {}
ESTIMATORS: dict[str, EstimatorFn] = {}


def register_check(name: str) -> Callable[[CheckFn], CheckFn]:
    def deco(fn: CheckFn) -> CheckFn:
        CHECKS[name] = fn
        return fn

    return deco


def register_refuter(name: str) -> Callable[[RefuterFn], RefuterFn]:
    def deco(fn: RefuterFn) -> RefuterFn:
        REFUTERS[name] = fn
        return fn

    return deco


def register_estimator(name: str) -> Callable[[EstimatorFn], EstimatorFn]:
    def deco(fn: EstimatorFn) -> EstimatorFn:
        ESTIMATORS[name] = fn
        return fn

    return deco


@dataclass
class AnalysisContext:
    df: pd.DataFrame
    plan: MeasurementPlan
    design: DesignSpec
    catalog: dict[str, MetricSpec]
    roles: dict[str, str]  # unit, time, cohort, cluster, uptake column names
    cache: dict[str, Any] = field(default_factory=dict)

    def metric(self, name: str) -> MetricSpec:
        return self.catalog[name]
