"""Event designs for a few business-chosen treated units (cities), written from scratch.

Two counterfactual methods share one inference engine:

* **Scaled DiD** (`did`): each event city's counterfactual is its own pre-event level carried
  forward with the growth of the untreated cities (multiplicative parallel trends for counts,
  additive for rates).
* **Synthetic control** (`sc`): each event city gets its own weighted mix of untreated cities
  (non-negative weights summing to one) that tracks its pre-event path. Series are scaled by
  the pre-window mean (counts) or demeaned (rates), so the biggest cities do not fall outside
  the donors' convex hull.

Windows (pre-registered): compare against `pre` weeks before the event, skip `anticipation`
weeks just before it, and measure `response` weeks from the event on, plus
`lag_multiplier` x the city's activation lag for metrics downstream of that lag.

Comparison cities come from the same stratum as the event city (e.g. the same compliance
regime: a city where new hosts need a registration number activates them weeks later, so its
seasonal curve runs behind light-regulation cities and would bias the comparison).

Inference: with six treated cities a unit bootstrap is unreliable, so inference is by
permutation. Every untreated city is run through the same method at the windows of the event
cities in its stratum (placebo-in-space); random sets of placebo cities, one per event window
and drawn within its stratum, give the null distribution of the average relative effect. The p-value is the share of placebo
averages at least as extreme; the confidence interval inverts that test under a constant
relative (counts) or additive (rates) effect.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import nnls


@dataclass(frozen=True)
class Window:
    pre: int = 26
    anticipation: int = 2
    response: int = 6
    lag_multiplier: int = 2

    def horizon(self, lag: float, uses_unit_lag: bool) -> int:
        return int(self.response + (self.lag_multiplier * round(lag) if uses_unit_lag else 0))


def window_from(plan) -> Window:
    w = getattr(plan, "window", None)
    if w is None:
        return Window()
    return Window(pre=w.pre_periods, anticipation=w.anticipation_periods, response=w.response_periods,
                  lag_multiplier=w.lag_multiplier)


@dataclass
class EventPanel:
    units: np.ndarray  # unit ids, sorted
    labels: np.ndarray  # unit display names
    times: np.ndarray
    event: np.ndarray  # first event period, nan = never
    lag: np.ndarray  # unit activation lag (periods)
    stratum: np.ndarray  # comparison stratum per unit (all equal when the dataset has none)
    Y: dict[str, np.ndarray] = field(default_factory=dict)

    @property
    def treated(self) -> np.ndarray:
        return np.flatnonzero(np.isfinite(self.event))

    @property
    def donors(self) -> np.ndarray:
        return np.flatnonzero(~np.isfinite(self.event))

    def donors_for(self, k: int) -> np.ndarray:
        d = self.donors
        return d[self.stratum[d] == self.stratum[k]]


def make_event_panel(df: pd.DataFrame, outcomes: list[str], roles: dict[str, str]) -> EventPanel:
    u, t, c = roles["unit"], roles["time"], roles["cohort"]
    first = df.drop_duplicates(u).set_index(u).sort_index()
    units = first.index.to_numpy()
    times = np.sort(df[t].unique())
    if not np.array_equal(times, np.arange(times[0], times[0] + len(times))):
        raise ValueError("time index must be consecutive integers")
    lag = first[roles["lag"]].to_numpy(dtype=float) if roles.get("lag") in first else np.zeros(len(units))
    labels = first[roles["label"]].to_numpy() if roles.get("label") in first else units
    stratum = first[roles["stratum"]].astype(str).to_numpy() if roles.get("stratum") in first \
        else np.full(len(units), "all")
    Y = {}
    for y in outcomes:
        wide = df.pivot(index=u, columns=t, values=y).reindex(index=units, columns=times)
        if wide.isna().any().any():
            raise ValueError(f"panel is not balanced for outcome '{y}'")
        Y[y] = wide.to_numpy(dtype=float)
    ev = first[c].astype(float).to_numpy() - times[0]  # event as position on the time axis
    return EventPanel(units, labels, times - times[0], ev, lag, stratum, Y)


# ---------------------------------------------------------------- counterfactual methods


@dataclass
class Fit:
    """One unit at one event window. Positions are on the panel's time axis.

    Both methods write the counterfactual as a weighted average of per-donor contributions,
    cf(t) = sum_d w_d * contrib_d(t) with sum_d w_d = 1, so a placebo fit can be re-evaluated
    without other placebo units in its donor pool (see EventRun.null)."""

    g: int
    h: int
    path_t: np.ndarray  # positions from g - anticipation - pre to g + h - 1 (clipped to the data)
    actual: np.ndarray
    cf: np.ndarray
    post_actual: float  # sum (counts) or mean (rates) over the post window
    post_cf: float
    pre_rmspe: float  # relative (counts) or absolute (rates) fit error in the pre window
    post_rmspe: float
    donors: np.ndarray  # donor ids
    w: np.ndarray  # donor weights (sum 1)
    post_contrib: np.ndarray  # per-donor post aggregate of the contribution

    @property
    def level(self) -> float:
        return self.post_actual - self.post_cf

    @property
    def ratio(self) -> float:
        return self.post_actual / self.post_cf if self.post_cf else float("nan")

    @property
    def weights(self) -> dict[int, float]:
        return {int(d): float(v) for d, v in zip(self.donors, self.w) if v > 1e-4}


def _slices(g: int, h: int, w: Window, T: int):
    pre = np.arange(max(0, g - w.anticipation - w.pre), g - w.anticipation)
    post = np.arange(g, min(g + h, T))
    path = np.arange(max(0, g - w.anticipation - w.pre), min(g + h, T))
    return pre, post, path


def _contrib(Y: np.ndarray, i: int, donors: np.ndarray, pre: np.ndarray, cols: np.ndarray, rate: bool):
    """Per-donor contribution to unit i's counterfactual: donor series rescaled to unit i's
    pre-window level (counts) or shifted to it (rates). Also returns the series used to fit."""
    si, Sd = Y[i, pre].mean(), Y[donors][:, pre].mean(1)
    if rate:
        return si + Y[donors][:, cols] - Sd[:, None], Sd
    return si * Y[donors][:, cols] / Sd[:, None], Sd


def _finish(Yi: np.ndarray, C: np.ndarray, wts: np.ndarray, donors: np.ndarray, path: np.ndarray,
            pre: np.ndarray, post: np.ndarray, g: int, h: int, rate: bool) -> Fit:
    cf_path = wts @ C
    pre_k = np.searchsorted(path, pre)
    post_k = np.searchsorted(path, post)
    a = Yi[path]
    agg = (lambda x, axis=None: np.mean(x, axis=axis)) if rate else (lambda x, axis=None: np.sum(x, axis=axis))
    err = (a - cf_path) if rate else (a - cf_path) / cf_path
    rp = float(np.sqrt(np.mean(err[pre_k] ** 2)))
    has_post = len(post_k) > 0
    rq = float(np.sqrt(np.mean(err[post_k] ** 2))) if has_post else np.nan
    pc = agg(C[:, post_k], axis=1) if has_post else np.full(len(donors), np.nan)
    return Fit(g, h, path, a, cf_path, float(agg(a[post_k])) if has_post else np.nan,
               float(agg(cf_path[post_k])) if has_post else np.nan, rp, rq, donors, wts, pc)


def did_fit(Y: np.ndarray, i: int, donors: np.ndarray, g: int, h: int, w: Window, rate: bool) -> Fit:
    """Scaled DiD: own pre-window level x the donors' pooled growth (counts), or + their average
    change (rates). As a weighted average of donors: weights proportional to donor size (counts)
    or equal (rates)."""
    pre, post, path = _slices(g, h, w, Y.shape[1])
    C, Sd = _contrib(Y, i, donors, pre, path, rate)
    wts = np.full(len(donors), 1 / len(donors)) if rate else Sd / Sd.sum()
    return _finish(Y[i], C, wts, donors, path, pre, post, g, h, rate)


def _simplex_weights(x: np.ndarray, X: np.ndarray) -> np.ndarray:
    """min ||x - X w||^2 s.t. w >= 0, sum w = 1 (sum enforced by a heavily weighted extra row)."""
    lam = 1e3 * max(1.0, float(np.abs(X).max()))
    A = np.vstack([X, lam * np.ones((1, X.shape[1]))])
    b = np.concatenate([x, [lam]])
    wts, _ = nnls(A, b, maxiter=50 * X.shape[1])
    s = wts.sum()
    return wts / s if s > 0 else np.full(X.shape[1], 1 / X.shape[1])


SC_FIT_PERIODS = 52  # fit on up to a year before the anticipation window (captures seasonality)


def sc_fit(Y: np.ndarray, i: int, donors: np.ndarray, g: int, h: int, w: Window, rate: bool) -> Fit:
    """Synthetic control on series rescaled (counts) or shifted (rates) to the unit's pre-window level,
    fitted on up to a year of history before the anticipation window."""
    pre, post, path = _slices(g, h, w, Y.shape[1])
    fit = np.arange(max(0, g - w.anticipation - SC_FIT_PERIODS), g - w.anticipation)
    Cfit, _ = _contrib(Y, i, donors, pre, fit, rate)
    wts = _simplex_weights(Y[i, fit], Cfit.T)
    C, _ = _contrib(Y, i, donors, pre, path, rate)
    return _finish(Y[i], C, wts, donors, path, pre, post, g, h, rate)


METHODS = {"did": did_fit, "sc": sc_fit}


# ---------------------------------------------------------------- one metric, all windows, with placebos


@dataclass
class EventRun:
    metric: str
    method: str
    rate: bool
    fits: dict[int, Fit]  # treated unit -> fit
    placebo: dict[tuple[int, int], Fit]  # (donor j, treated unit k) -> fit of j at k's window, same stratum
    donors: np.ndarray
    treated: np.ndarray
    pool: dict[int, np.ndarray]  # treated unit -> eligible placebo donors (its stratum)
    refit: Callable[[int, int, np.ndarray], Fit] | None = None  # (unit, treated window, donors) -> Fit
    _refits: dict = field(default_factory=dict)

    def stat(self) -> float:
        """Pooled relative effect over treated units: sum of actual / sum of counterfactual - 1
        (counts), or the average additive effect (rates). The pooled ratio keeps the headline level
        (average of per-unit effects) and its interval on the same footing."""
        if self.rate:
            return float(np.mean([f.level for f in self.fits.values()]))
        return float(sum(f.post_actual for f in self.fits.values()) / sum(f.post_cf for f in self.fits.values()) - 1)

    def value(self, f: Fit, attr: str = "stat") -> float:
        return (f.level if self.rate else f.ratio - 1) if attr == "stat" else getattr(f, attr)

    def draw_placebo_sets(self, n_draws: int, seed: int) -> np.ndarray:
        """(n_draws, n_treated) donor ids: one placebo per event window, distinct within each draw,
        each drawn from its event city's stratum."""
        rng = np.random.default_rng(seed)
        out = np.empty((n_draws, len(self.treated)), dtype=int)
        groups: dict[tuple, list[int]] = {}
        for b, k in enumerate(self.treated):
            groups.setdefault(tuple(self.pool[int(k)]), []).append(b)
        for pool, cols in groups.items():
            pool_arr = np.array(pool)
            if len(pool_arr) < len(cols):
                raise ValueError("fewer comparison units than event units in a stratum")
            idx = np.argsort(rng.random((n_draws, len(pool_arr))), axis=1)[:, : len(cols)]
            out[:, cols] = pool_arr[idx]
        return out

    def null(self, n_draws: int, seed: int, attr: str = "stat", fn=None) -> np.ndarray:
        """Null distribution of the average effect over random placebo sets.

        For the effect statistic, each placebo's counterfactual is re-evaluated without the other
        placebo units of the same draw (they are 'treated' in that draw), dropping their weights
        and renormalising. Otherwise one placebo city's shock raises another's counterfactual,
        which makes placebo effects negatively correlated and the null too narrow."""
        sets = self.draw_placebo_sets(n_draws, seed)
        if fn is not None or attr != "stat":
            get = fn or (lambda f: self.value(f, attr))
            cache = {key: get(f) for key, f in self.placebo.items()}
            return np.array([[cache[(int(j), int(k))] for k, j in zip(self.treated, row)]
                             for row in sets]).mean(1)
        ids = {int(d): n for n, d in enumerate(self.donors)}
        nd = len(self.donors)
        cols = []
        for b, k in enumerate(self.treated):
            W = np.zeros((nd, nd))
            WP = np.zeros((nd, nd))
            A = np.full(nd, np.nan)
            for j in self.pool[int(k)]:
                f = self.placebo[(int(j), int(k))]
                r = ids[int(j)]
                cidx = [ids[int(d)] for d in f.donors]
                W[r, cidx] = f.w
                WP[r, cidx] = f.w * f.post_contrib
                A[r] = f.post_actual
            cols.append((W, WP, A))
        rows = np.vectorize(ids.get)(sets)  # (B, nt) donor index
        acts = np.empty(rows.shape)
        cfs = np.empty(rows.shape)
        for b, (W, WP, A) in enumerate(cols):
            j = rows[:, b]
            others = np.delete(rows, b, axis=1)
            ex_w = W[j[:, None], others].sum(1)
            ex_wp = WP[j[:, None], others].sum(1)
            keep = 1 - ex_w
            with np.errstate(divide="ignore", invalid="ignore"):
                cfs[:, b] = (WP[j].sum(1) - ex_wp) / keep
            acts[:, b] = A[j]
            # Most of the weight sat on other placebo units (sparse synthetic-control weights):
            # renormalising the rest is a poor approximation, so refit without them (cached).
            k = int(self.treated[b])
            for r in np.flatnonzero(keep < 0.5):
                jj = int(self.donors[j[r]])
                f = self.placebo[(jj, k)]
                support = {int(d) for d, v in zip(f.donors, f.w) if v > 1e-4}
                hit = frozenset(int(self.donors[o]) for o in others[r]) & support
                key = (jj, k, hit)
                if key not in self._refits:
                    pool = self.pool[k]
                    keep_d = pool[(pool != jj) & ~np.isin(pool, list(hit))]
                    self._refits[key] = self.refit(jj, k, keep_d) if self.refit and len(keep_d) else f
                cfs[r, b] = self._refits[key].post_cf
        if self.rate:
            return (acts - cfs).mean(1)
        return acts.sum(1) / cfs.sum(1) - 1

    def placebo_values(self, k: int, attr: str = "stat") -> np.ndarray:
        return np.array([self.value(self.placebo[(int(j), int(k))], attr) for j in self.pool[int(k)]])


def run_metric(P: EventPanel, metric: str, method: str, w: Window, rate: bool, uses_lag: bool,
               shift: int = 0, truncate: bool = False) -> EventRun:
    """Fit every treated unit and every placebo (donor x treated window).

    shift > 0 moves each event `shift` periods earlier (placebo in time); truncate=True then
    drops data from each unit's real anticipation window on, so no real effect can leak in.
    """
    fn = METHODS[method]
    Y = P.Y[metric]
    treated = P.treated
    fits, placebo, pool, spec = {}, {}, {}, {}
    for k in treated:
        g = int(P.event[k]) - shift
        h = w.horizon(P.lag[k], uses_lag)
        Yk = Y
        if truncate:
            stop = int(P.event[k]) - w.anticipation
            h = min(h, stop - g)
            Yk = Y[:, :stop]
        donors = P.donors_for(int(k))
        pool[int(k)] = donors
        spec[int(k)] = (Yk, g, h)
        fits[int(k)] = fn(Yk, int(k), donors, g, h, w, rate)
        for j in donors:
            placebo[(int(j), int(k))] = fn(Yk, int(j), donors[donors != j], g, h, w, rate)
    def refit(j: int, k: int, donors: np.ndarray) -> Fit:
        Yk, g, h = spec[k]
        return fn(Yk, j, donors, g, h, w, rate)

    return EventRun(metric, method, rate, fits, placebo, P.donors, treated, pool, refit)


@dataclass
class PermInference:
    stat: float
    p_value: float
    ci_stat: tuple[float, float]  # CI for the relative (counts) or additive (rates) effect
    q: tuple[float, float]
    null_draws: np.ndarray
    n_assignments: int


def permutation_inference(run: EventRun, alpha: float, n_draws: int = 4000, seed: int = 0) -> PermInference:
    null = run.null(n_draws, seed)
    S = run.stat()
    p = float((1 + np.sum(np.abs(null) >= abs(S))) / (n_draws + 1))
    q_lo, q_hi = np.quantile(null, [alpha / 2, 1 - alpha / 2])
    if run.rate:
        ci = (S - q_hi, S - q_lo)
    else:
        rbar = S + 1
        ci = (rbar / (1 + q_hi) - 1, rbar / (1 + q_lo) - 1)
    return PermInference(S, p, (float(ci[0]), float(ci[1])), (float(q_lo), float(q_hi)), null, n_draws)


def level_ci(run: EventRun, inf: PermInference) -> tuple[float, float]:
    """Map the relative CI to effect units per treated unit (cumulative counts over the window)."""
    if run.rate:
        return inf.ci_stat
    ybar = float(np.mean([f.post_actual for f in run.fits.values()]))
    f = lambda d: ybar * d / (1 + d)
    return f(inf.ci_stat[0]), f(inf.ci_stat[1])


def mde_relative(inf: PermInference, alpha: float, power: float = 0.8) -> float:
    """Smallest effect detectable with the given power, from the spread of the placebo null."""
    half = (inf.q[1] - inf.q[0]) / 2
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    return float(half * (za + zb) / za)


def pre_slope(f: Fit, w: Window, rate: bool) -> float:
    """Slope per period of the (relative) gap over the comparison window before the event."""
    pre_end = f.g - w.anticipation
    m = f.path_t < pre_end
    if m.sum() < 3:
        return float("nan")
    gap = f.actual[m] - f.cf[m]
    if not rate:
        gap = gap / f.cf[m]
    x = f.path_t[m].astype(float)
    x = x - x.mean()
    return float(x @ (gap - gap.mean()) / (x @ x))


def event_paths(run: EventRun, n_band: int = 1000, seed: int = 0) -> list[dict]:
    """Average actual vs counterfactual by period relative to the event, with a placebo band
    (5th to 95th percentile of the same average over random placebo sets)."""
    rel_rows: dict[int, list[tuple[float, float]]] = {}
    for f in run.fits.values():
        for t, a, c in zip(f.path_t, f.actual, f.cf):
            rel_rows.setdefault(int(t - f.g), []).append((a, c))
    es = sorted(rel_rows)
    pos = {e: n for n, e in enumerate(es)}
    curves = {}
    for (j, k), f in run.placebo.items():
        v = np.full(len(es), np.nan)
        for t, a, c in zip(f.path_t, f.actual, f.cf):
            v[pos[int(t - f.g)]] = (a - c) if run.rate else (a - c) / c
        curves[(j, k)] = v
    sets = run.draw_placebo_sets(n_band, seed)
    stack = np.array([[curves[(int(j), int(k))] for k, j in zip(run.treated, row)] for row in sets])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        band = np.nanmean(stack, axis=1)
        lo, hi = np.nanquantile(band, [0.05, 0.95], axis=0)
    out = []
    for e in es:
        a = float(np.mean([x[0] for x in rel_rows[e]]))
        c = float(np.mean([x[1] for x in rel_rows[e]]))
        out.append({"e": e, "n_units": len(rel_rows[e]), "actual": a, "counterfactual": c, "gap": a - c,
                    "gap_rel": (a - c) if run.rate else (a - c) / c,
                    "placebo_lo": float(lo[pos[e]]), "placebo_hi": float(hi[pos[e]])})
    return out


def rank_p_values(run: EventRun) -> dict[int, float]:
    """Abadie-style per-unit p-value: rank of the post/pre RMSPE ratio among placebos at that window."""
    out = {}
    for k, f in run.fits.items():
        r = f.post_rmspe / f.pre_rmspe
        pr = np.array([run.placebo[(int(j), k)].post_rmspe / run.placebo[(int(j), k)].pre_rmspe
                       for j in run.pool[k]])
        out[k] = float((1 + np.sum(pr >= r)) / (len(pr) + 1))
    return out
