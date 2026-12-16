"""Callaway & Sant'Anna (2021) group-time ATT for staggered adoption, written from scratch.

ATT(g, t) = E[Y_t - Y_{g-1} | G = g] - E[Y_t - Y_{g-1} | C(g, t)]

* g = first period a cohort has access; base period g-1 ("universal base").
* Control group C(g, t): not-yet-treated at max(t, g-1) plus never-treated. Already-treated
  units are never used as controls (the bias that pooled two-way fixed effects introduces).
* Overall ATT = cohort-size-weighted average of post-period ATT(g, t) cells, which equals the
  average effect on treated unit-periods.
* Inference: cluster bootstrap that resamples clusters (manager teams) with replacement.
  Several outcomes can share the same bootstrap draws, so ratios (per-adopter effects) get
  valid joint uncertainty.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats


@dataclass
class Panel:
    units: np.ndarray
    times: np.ndarray
    cohort: np.ndarray  # np.inf = never treated
    cluster_idx: np.ndarray  # cluster index per unit
    n_clusters: int
    Y: dict[str, np.ndarray] = field(default_factory=dict)  # outcome -> (n_units, n_times)


def make_panel(df: pd.DataFrame, outcomes: list[str], unit: str, time: str, cohort: str, cluster: str) -> Panel:
    first = df.drop_duplicates(unit).set_index(unit).sort_index()
    units = first.index.to_numpy()
    times = np.sort(df[time].unique())
    coh = first[cohort].astype(float).fillna(np.inf).to_numpy()
    cl_codes, cl_uniques = pd.factorize(first[cluster])
    Y = {}
    for y in outcomes:
        wide = df.pivot(index=unit, columns=time, values=y).reindex(index=units, columns=times)
        if wide.isna().any().any():
            raise ValueError(f"panel is not balanced for outcome '{y}'")
        Y[y] = wide.to_numpy(dtype=float)
    return Panel(units, times, coh, cl_codes, len(cl_uniques), Y)


@dataclass
class Cell:
    g: float
    t: int
    e: int
    tr: np.ndarray
    ctrl: np.ndarray
    base: int


def gt_cells(p: Panel) -> list[Cell]:
    cells = []
    tpos = {t: i for i, t in enumerate(p.times)}
    for g in np.unique(p.cohort[np.isfinite(p.cohort)]):
        base = int(g) - 1
        if base not in tpos:
            continue
        tr = p.cohort == g
        for t in p.times:
            if t == base:
                continue
            ctrl = (p.cohort > max(t, base)) & ~tr
            if ctrl.sum() == 0 or tr.sum() == 0:
                continue
            cells.append(Cell(float(g), int(t), int(t - g), tr, ctrl, base))
    return cells


def _weights(p: Panel, n_boot: int, seed: int) -> np.ndarray:
    """Row 0 = point estimate (all ones); rows 1.. = cluster bootstrap multiplicities."""
    rng = np.random.default_rng(seed)
    counts = rng.multinomial(p.n_clusters, np.full(p.n_clusters, 1 / p.n_clusters), size=n_boot)
    W = counts[:, p.cluster_idx].astype(float)
    return np.vstack([np.ones(len(p.units)), W])


def _cell_att(W: np.ndarray, d: np.ndarray, c: Cell) -> tuple[np.ndarray, np.ndarray]:
    wt, wc = W[:, c.tr], W[:, c.ctrl]
    nt = wt.sum(1)
    nc = wc.sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        att = (wt @ d[c.tr]) / nt - (wc @ d[c.ctrl]) / nc
    return att, nt


@dataclass
class DidResult:
    outcome: str
    overall: np.ndarray  # (1 + n_boot,) row 0 = point
    event: dict[int, np.ndarray]
    cohort: dict[float, np.ndarray]
    cells: list[tuple[float, int, int, float]]  # (g, t, e, att) point estimates
    cell_draws: dict[tuple[float, int], np.ndarray]  # (g, t) -> draws, for pre-trend tests
    n_treated_units: int
    n_units: int
    baseline_mean: float
    n_clusters: int

    def summary(self, draws: np.ndarray | None = None, alpha: float = 0.05) -> dict[str, float]:
        return summarize(self.overall if draws is None else draws, alpha, self.n_clusters)


def summarize(draws: np.ndarray, alpha: float, n_clusters: int) -> dict[str, float]:
    """Point = row 0. SE = cluster-bootstrap SD with G/(G-1) correction; t(G-1) critical values."""
    point = float(draws[0])
    boot = draws[1:][np.isfinite(draws[1:])]
    G = n_clusters
    se = float(boot.std(ddof=1)) * np.sqrt(G / (G - 1))
    crit = stats.t.ppf(1 - alpha / 2, G - 1)
    p = float(2 * stats.t.sf(abs(point) / se, G - 1)) if se > 0 else float("nan")
    return {"estimate": point, "se": se, "ci_low": point - crit * se, "ci_high": point + crit * se, "p_value": p}


def cs_did(
    df: pd.DataFrame,
    outcomes: list[str],
    unit: str = "seller_id",
    time: str = "q",
    cohort: str = "access_q",
    cluster: str = "manager_id",
    n_boot: int = 499,
    seed: int = 0,
    post_min_e: int = 0,
) -> dict[str, DidResult]:
    p = make_panel(df, outcomes, unit, time, cohort, cluster)
    cells = gt_cells(p)
    W = _weights(p, n_boot, seed)
    tpos = {t: i for i, t in enumerate(p.times)}
    out: dict[str, DidResult] = {}
    for y in outcomes:
        Y = p.Y[y]
        post_num = np.zeros(W.shape[0])
        post_den = np.zeros(W.shape[0])
        ev_num: dict[int, np.ndarray] = {}
        ev_den: dict[int, np.ndarray] = {}
        co_num: dict[float, np.ndarray] = {}
        co_den: dict[float, np.ndarray] = {}
        cell_pts = []
        cell_draws: dict[tuple[float, int], np.ndarray] = {}
        for c in cells:
            d = Y[:, tpos[c.t]] - Y[:, tpos[c.base]]
            att, nt = _cell_att(W, d, c)
            cell_pts.append((c.g, c.t, c.e, float(att[0])))
            cell_draws[(c.g, c.t)] = att
            ev_num[c.e] = ev_num.get(c.e, 0) + att * nt
            ev_den[c.e] = ev_den.get(c.e, 0) + nt
            if c.e >= post_min_e:
                post_num += att * nt
                post_den += nt
                co_num[c.g] = co_num.get(c.g, 0) + att * nt
                co_den[c.g] = co_den.get(c.g, 0) + nt
        # treated units that actually enter some group-time cell (a cohort treated in the first period has
        # no base period and is dropped)
        treated_ever = np.isin(p.cohort, [c.g for c in cells])
        # untreated outcome level among treated units in their base period, for relative lift
        base_vals = [Y[p.cohort == g, tpos[int(g) - 1]].mean() for g in np.unique(p.cohort[treated_ever])
                     if int(g) - 1 in tpos]
        out[y] = DidResult(
            outcome=y,
            overall=post_num / post_den,
            event={e: ev_num[e] / ev_den[e] for e in sorted(ev_num)},
            cohort={g: co_num[g] / co_den[g] for g in sorted(co_num)},
            cells=cell_pts,
            cell_draws=cell_draws,
            n_treated_units=int(treated_ever.sum()),
            n_units=len(p.units),
            baseline_mean=float(np.mean(base_vals)) if base_vals else float("nan"),
            n_clusters=p.n_clusters,
        )
    return out


def _wald(D: np.ndarray, n_clusters: int) -> tuple[float, float]:
    """Joint Wald test with an F approximation for few clusters: W/k * (G-k)/(G-1) ~ F(k, G-k)."""
    point = D[0]
    boot = D[1:][np.all(np.isfinite(D[1:]), axis=1)]
    cov = np.atleast_2d(np.cov(boot, rowvar=False)) * n_clusters / (n_clusters - 1)
    stat = float(point @ np.linalg.pinv(cov) @ point)
    k, G = D.shape[1], n_clusters
    if G - k <= 0:
        return stat, float(stats.chi2.sf(stat, k))
    return stat, float(stats.f.sf(stat / k * (G - k) / (G - 1), k, G - k))


def pretrend_test(res: DidResult, min_lead: int = -2) -> dict:
    """Pre-trend diagnostics on pre-period group-time cells (e <= min_lead).

    * Joint Wald test that every pre-period ATT(g, t) is zero (bootstrap covariance).
    * Per-cohort linear slope test (leads plus the base period, which is 0 by construction),
      Bonferroni-adjusted across cohorts. A drifting trend is the common real-world violation.
    Leads are also aggregated by event time for the event-study plot.
    """
    pre = sorted(k for k in res.cell_draws if k[1] - k[0] <= min_lead)
    if not pre:
        return {"n_cells": 0, "p_value": float("nan"), "slope_p_value": float("nan"), "leads": {}}
    D = np.column_stack([res.cell_draws[k] for k in pre])
    stat, p_joint = _wald(D, res.n_clusters)
    cohort_slopes = {}
    p_slopes = []
    for g in sorted({k[0] for k in pre}):
        ks = [k for k in pre if k[0] == g]
        es = np.array([k[1] - g for k in ks] + [-1], dtype=float)
        if len(es) < 3:
            continue
        xc = es - es.mean()
        Dg = np.column_stack([res.cell_draws[k] for k in ks] + [np.zeros(D.shape[0])])
        sl = Dg @ xc / (xc @ xc)
        G = res.n_clusters
        se = float(sl[1:][np.isfinite(sl[1:])].std(ddof=1)) * np.sqrt(G / (G - 1))
        pv = float(2 * stats.t.sf(abs(sl[0]) / se, G - 1)) if se > 0 else float("nan")
        cohort_slopes[int(g)] = {"slope_per_quarter": float(sl[0]), "p_value": pv}
        p_slopes.append(pv)
    slope_p = min(1.0, min(p_slopes) * len(p_slopes)) if p_slopes else float("nan")
    leads = {int(e): float(v[0]) for e, v in res.event.items() if e <= min_lead}
    return {
        "n_cells": len(pre),
        "stat": stat,
        "p_value": p_joint,
        "slope_p_value": slope_p,
        "cohort_slopes": cohort_slopes,
        "max_abs_lead": float(max(abs(v) for v in leads.values())) if leads else float("nan"),
        "leads": leads,
    }
