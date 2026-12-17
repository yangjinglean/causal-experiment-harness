"""Synthetic city-week panel: "did the brand events bring in new hosts?"

A two-sided marketplace runs brand/marketing events in a handful of big cities. A geo
experiment was not possible: marketing chose the cities. The data-generating process plants
the traps a real marketplace analysis would hit:

* **Selection on size.** Events go to big cities, so event cities vs other cities mostly shows
  that big cities are big.
* **Seasonality.** Events run in January to March, when host sign-ups rise everywhere for the
  summer, so before-vs-after in the event cities (the naive comparison) overstates the effect.
* **Few treated units.** Six event cities: unit-level bootstrap inference is unreliable, so the
  designs use permutation (placebo) inference across untreated cities.
* **Funnel with a compliance lag.** An event lifts brand searches and host-app installs at once,
  host applications within a few weeks, and activated new hosts only after the city's
  registration/compliance lag (about 2 weeks in light-regulation cities, about 6 weeks where
  short-term rentals need a registration number).
* **Anticipation.** Searches start rising when the event is announced, before it happens.
* **Quality guardrail.** Event-driven hosts are a little less likely to get a first booking
  within 60 days.

Scenarios:

* ``brand_events``: the default. Events in six of the twelve biggest cities; parallel trends
  hold in relative (multiplicative) terms.
* ``targeted_growth``: marketing picked cities that were already growing faster. A credible
  analysis must say the comparison is not valid.
* ``slow_activation``: same events, but the data were pulled only 8 weeks after the last
  event, before registration-regime cities could activate their event applicants.
* ``null_events``: the events did nothing (for conformance).

Potential outcomes are simulated jointly (the same noise with and without the event), so the
truth is the exact sample effect over each event city's pre-registered window.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

SCENARIOS = ("brand_events", "targeted_growth", "slow_activation", "null_events")
START = pd.Timestamp("2025-06-02")  # a Monday; week 0
N_WEEKS = 78  # through late November 2026
EVENT_WEEKS = (32, 34, 36, 38, 40, 42)  # 2026-01-12 ... 2026-03-23
REGIONS = ("North America", "Europe", "Asia Pacific", "Latin America")

# Pre-registered window rule shared with the estimators (and the truth): compare against
# PRE weeks before the event, skip ANTICIPATION weeks before it, and measure each event city
# over RESPONSE + LAG_MULTIPLIER x (its activation lag) weeks from the event week on.
PRE, ANTICIPATION, RESPONSE, LAG_MULTIPLIER = 26, 2, 6, 2


def horizon(lag_weeks: float, uses_unit_lag: bool = True) -> int:
    """Weeks measured from the event week on. Funnel-top metrics respond within RESPONSE weeks;
    metrics downstream of the compliance lag (activations) also wait for the city's lag."""
    return int(RESPONSE + (LAG_MULTIPLIER * round(lag_weeks) if uses_unit_lag else 0))


@dataclass(frozen=True)
class SimConfig:
    scenario: str = "brand_events"
    seed: int = 11
    n_cities: int = 40
    n_events: int = 6
    peak_lift: float = 0.45  # lift in host applications in the event week
    decay_weeks: float = 2.5  # exponential decay of the application lift
    anticipation_lift: float = 0.05  # applications lift in the announcement week before the event
    momentum: float = 0.006  # targeted_growth: extra weekly growth of event cities
    weeks_after_last_event: int = 8  # slow_activation: when the data were pulled
    season_amp_low: float = 0.10  # host sign-ups swing strongly with the travel season (log amplitude, by city)
    season_amp_high: float = 0.16
    season_peak_week: int = 20  # applications peak in mid-May, ahead of summer; trough in mid-November
    holiday_dip: float = 0.05  # extra drop over the year-end holidays (weeks 51, 52 and 1)


def _lag_kernel(mean_lag: float, max_lag: int = 20) -> np.ndarray:
    """Discretised gamma(shape 2) delay from application to activation, in weeks."""
    k = np.arange(max_lag + 1, dtype=float)
    theta = max(mean_lag, 0.5) / 2.0
    w = (k + 0.5) * np.exp(-(k + 0.5) / theta)
    return w / w.sum()


def _convolve_rows(x: np.ndarray, kernels: list[np.ndarray]) -> np.ndarray:
    out = np.zeros_like(x)
    for i, ker in enumerate(kernels):
        out[i] = np.convolve(x[i], ker)[: x.shape[1]]
    return out


def simulate(cfg: SimConfig = SimConfig()) -> tuple[pd.DataFrame, dict]:
    if cfg.scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {cfg.scenario}; choose from {SCENARIOS}")
    rng = np.random.default_rng(cfg.seed)
    C, burn = cfg.n_cities, 26  # simulate a burn-in year so activations have history at week 0
    T = N_WEEKS
    TT = T + burn
    t = np.arange(TT) - burn  # observed week index -26..T-1

    # ---- cities
    size = np.exp(rng.normal(np.log(220), 0.55, C)).clip(50, 1400)  # host applications per week
    order = np.argsort(-size)
    region = rng.choice(len(REGIONS), C, p=[0.3, 0.35, 0.2, 0.15])
    registration = rng.random(C) < 0.4
    mean_lag = np.where(registration, rng.uniform(5, 7, C), rng.uniform(1.5, 2.5, C))
    act_rate = rng.uniform(0.45, 0.65, C)
    season_amp = rng.uniform(cfg.season_amp_low, cfg.season_amp_high, C)
    q0 = rng.uniform(0.58, 0.68, C)  # first-booking-within-60-days rate

    # ---- which cities get an event, and when
    top = order[:12]
    momentum = np.zeros(C)
    if cfg.scenario == "targeted_growth":
        # marketing chose the big cities that were growing fastest
        momentum[top[: cfg.n_events]] = cfg.momentum
        treated = top[: cfg.n_events]
    else:
        treated = rng.choice(top, cfg.n_events, replace=False)
    # make sure both regulatory regimes are represented among event cities
    if registration[treated].all() or (~registration[treated]).all():
        flip = treated[: cfg.n_events // 2]
        registration[flip] = ~registration[flip]
        mean_lag[flip] = np.where(registration[flip], rng.uniform(5, 7, len(flip)), rng.uniform(1.5, 2.5, len(flip)))
    event = np.full(C, np.nan)
    event[treated] = rng.permutation(EVENT_WEEKS)[: cfg.n_events]
    lag_obs = np.round(mean_lag).astype(int)

    # ---- untreated potential outcomes
    week_of_year = (START + pd.to_timedelta(7 * t, unit="D")).isocalendar().week.to_numpy().astype(float)
    # peak in late spring (people list before the summer), trough in late autumn, plus a holiday dip
    season = np.sin(2 * np.pi * (week_of_year - cfg.season_peak_week + 13) / 52)
    holiday = cfg.holiday_dip * np.isin(week_of_year, (51, 52, 53, 1))
    common = 0.0015 * t
    u = np.zeros((C, TT))  # city AR(1) shocks (local news, supply cycles)
    e_ar = rng.normal(0, 0.022, (C, TT))
    for k in range(1, TT):
        u[:, k] = 0.9 * u[:, k - 1] + e_ar[:, k]
    trend = momentum[:, None] * t[None, :]
    log_mu = (np.log(size)[:, None] + season_amp[:, None] * season[None, :] - holiday[None, :] + common[None, :] + u + trend
              + rng.normal(0, 0.05, (C, TT)))
    mu = np.exp(log_mu)
    apps0 = rng.poisson(mu).astype(float)

    # ---- event lift on applications (multiplicative, decaying), heterogeneous by city
    peak = 0.0 if cfg.scenario == "null_events" else cfg.peak_lift
    city_peak = peak * np.exp(rng.normal(0, 0.25, C))
    rel = t[None, :] - np.nan_to_num(event, nan=1e9)[:, None]
    pos = np.clip(rel, 0, 200)
    lift = np.where(rel >= 0, city_peak[:, None] * np.exp(-pos / cfg.decay_weeks), 0.0)
    if peak > 0:
        lift = lift + np.where(rel == -1, cfg.anticipation_lift, 0.0)
    extra_apps = rng.poisson(mu * lift).astype(float)
    apps1 = apps0 + extra_apps

    # ---- activation after the compliance lag
    kernels = [_lag_kernel(m) for m in mean_lag]
    hosts0 = rng.poisson(_convolve_rows(apps0, kernels) * act_rate[:, None]).astype(float)
    inc_hosts = rng.poisson(_convolve_rows(extra_apps, kernels) * act_rate[:, None]).astype(float)
    hosts1 = hosts0 + inc_hosts

    # ---- funnel top: searches and installs (activity), anticipation from the announcement
    s_lift = np.where(rel >= 0, 2.5 * city_peak[:, None] * np.exp(-pos / 1.5), 0.0)
    if peak > 0:
        s_lift = s_lift + np.where((rel >= -2) & (rel < 0), 0.6 * city_peak[:, None], 0.0)
    searches0 = 25 * mu * np.exp(rng.normal(0, 0.06, (C, TT)))
    searches1 = searches0 * (1 + s_lift)
    installs0 = rng.poisson(3.2 * mu).astype(float)
    installs1 = installs0 + rng.poisson(3.2 * mu * 1.4 * lift.clip(0)).astype(float)

    # ---- guardrail: share of the week's new hosts with a first booking within 60 days
    good0 = rng.binomial(hosts0.astype(int), q0[:, None]).astype(float)
    good_inc = rng.binomial(inc_hosts.astype(int), (q0 - 0.08)[:, None]).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        fb0 = np.where(hosts0 > 0, good0 / hosts0, q0[:, None])
        fb1 = np.where(hosts1 > 0, (good0 + good_inc) / hosts1, q0[:, None])

    # ---- negative control: international guest searches for the city (events target local hosts)
    intl = 60 * size[:, None] * np.exp(0.3 * season_amp[:, None] * season[None, :] + rng.normal(0, 0.07, (C, TT)))

    # ---- observed window
    T_obs = T
    if cfg.scenario == "slow_activation":
        T_obs = int(np.nanmax(event)) + cfg.weeks_after_last_event
    obs = slice(burn, burn + T_obs)
    weeks = np.arange(T_obs)
    rows = {
        "city_id": np.repeat([f"c{i + 1:02d}" for i in range(C)], T_obs),
        "city_name": np.repeat([f"Metro {i + 1:02d}" for i in range(C)], T_obs),
        "region": np.repeat(np.array(REGIONS)[region], T_obs),
        "regulation": np.repeat(np.where(registration, "registration", "light"), T_obs),
        "activation_lag_wk": np.repeat(lag_obs, T_obs),
        "week": np.tile(weeks, C),
        "week_start": np.tile((START + pd.to_timedelta(7 * weeks, unit="D")).strftime("%Y-%m-%d"), C),
        "event_week": np.repeat(event, T_obs),
        "event_live": ((weeks[None, :] >= np.nan_to_num(event, nan=1e9)[:, None]).astype(int)).ravel(),
        "brand_searches": searches1[:, obs].round(0).ravel(),
        "host_app_installs": installs1[:, obs].ravel(),
        "host_applications": apps1[:, obs].ravel(),
        "new_hosts": hosts1[:, obs].ravel(),
        "first_booking_60d": fb1[:, obs].round(4).ravel(),
        "intl_guest_searches": intl[:, obs].round(0).ravel(),
    }
    df = pd.DataFrame(rows)

    # ---- truth over each event city's pre-registered window (same rule as the estimators)
    def window_effect(y1: np.ndarray, y0: np.ndarray, rate: bool = False, lagged: bool = True) -> dict:
        per_city, rel_city, base = [], [], []
        for i in treated:
            g = int(event[i])
            h = horizon(lag_obs[i], lagged)
            sl = slice(burn + g, min(burn + g + h, burn + T_obs))
            if rate:
                per_city.append(float((y1[i, sl] - y0[i, sl]).mean()))
                base.append(float(y0[i, sl].mean()))
            else:
                per_city.append(float((y1[i, sl] - y0[i, sl]).sum()))
                base.append(float(y0[i, sl].sum()))
            rel_city.append(per_city[-1] / base[-1] if base[-1] else 0.0)
        out = {
            "att_per_treated_unit": float(np.mean(per_city)),
            "total_over_treated_units": float(np.sum(per_city)),
            "relative_pct": 100 * float(np.mean(rel_city)),
            "per_unit": {f"c{i + 1:02d}": v for i, v in zip(treated, per_city)},
        }
        if rate:
            out["estimand"] = "mean weekly difference over each event city's window"
        else:
            out["estimand"] = "cumulative difference over each event city's window, averaged over event cities"
        return out

    truth = {
        "scenario": cfg.scenario,
        "seed": cfg.seed,
        "config": cfg.__dict__,
        "window_rule": {"pre": PRE, "anticipation": ANTICIPATION, "response": RESPONSE,
                        "lag_multiplier": LAG_MULTIPLIER},
        "event_cities": {f"c{i + 1:02d}": {"event_week": int(event[i]), "lag": int(lag_obs[i]),
                                          "horizon": horizon(lag_obs[i])} for i in treated},
        "new_hosts": window_effect(hosts1, hosts0),
        "host_applications": window_effect(apps1, apps0, lagged=False),
        "host_app_installs": window_effect(installs1, installs0, lagged=False),
        "brand_searches": window_effect(searches1, searches0, lagged=False),
        "first_booking_60d": window_effect(fb1, fb0, rate=True),
        "intl_guest_searches": {"att_per_treated_unit": 0.0},
        "parallel_trends_hold": cfg.scenario != "targeted_growth",
    }
    return df, truth
