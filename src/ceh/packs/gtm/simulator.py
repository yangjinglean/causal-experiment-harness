"""Synthetic seller-quarter panel: "how much do sellers benefit from AI tools?"

The data-generating process plants the traps a real GTM org would hit:

* **Selection**: higher-skill sellers adopt the AI tool more, so adopters vs non-adopters
  overstates the benefit (the "naive" answer).
* **Activity inflation**: AI raises activities (emails, calls) by ~40% but pipeline by ~8%.
* **Lagged business outcome**: bookings follow pipeline with a 2-quarter lag, so late
  rollout waves have immature bookings.
* **Rollout by manager team in waves**: access is assigned at team level (clusters), which
  is what makes a staggered difference-in-differences design possible.
* Scenario ``pretrend_violation``: leadership rolled out first to teams that were already
  growing, so parallel trends fails and a credible design must say so.

Potential outcomes are simulated jointly (same noise with and without access), so the
truth is the exact sample effect on the treated seller-quarters.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

QUARTERS = ["2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1", "2026Q2", "2026Q3", "2026Q4"]
WAVES = (3, 5, 6)  # access starts 2025Q4, 2026Q2, 2026Q3; a quarter of teams never get it
SCENARIOS = ("rollout_waves", "pretrend_violation")


@dataclass(frozen=True)
class SimConfig:
    scenario: str = "rollout_waves"
    seed: int = 7
    n_managers: int = 120
    sellers_per_manager: int = 10
    pipeline_effect: float = 0.10  # relative lift for an adopting seller at full ramp
    activity_effect: float = 0.40
    reply_rate_effect: float = -0.004
    new_rep_multiplier: float = 1.5  # tenure < 2y benefits more
    momentum: float = 0.05  # pretrend_violation: extra quarterly growth of early-wave teams


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


def simulate(cfg: SimConfig) -> tuple[pd.DataFrame, dict]:
    if cfg.scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {cfg.scenario}; choose from {SCENARIOS}")
    rng = np.random.default_rng(cfg.seed)
    M, K = cfg.n_managers, cfg.sellers_per_manager
    n = M * K
    T = len(QUARTERS)
    lag = 2  # bookings lag pipeline by 2 quarters; simulate 2 extra history quarters
    TT = T + lag

    manager = np.repeat(np.arange(M), K)
    region = manager // 5
    segment = rng.choice(["SMB", "MM", "ENT"], size=n, p=[0.5, 0.35, 0.15])
    seg_eff = pd.Series(segment).map({"SMB": -0.35, "MM": 0.0, "ENT": 0.45}).to_numpy()
    skill = rng.normal(0, 1, n)
    tenure = rng.uniform(0.3, 8.0, n).round(1)
    mgr_eff = rng.normal(0, 0.15, M)[manager]

    # ---- wave assignment at manager-team level
    n_per = M // 4
    if cfg.scenario == "rollout_waves":
        order = rng.permutation(M)  # enablement capacity schedule, unrelated to performance
        team_trend = np.zeros(M)
    else:
        team_trend = np.zeros(M)
        order = rng.permutation(M)
        team_trend[order[:n_per]] = cfg.momentum  # first wave = teams already growing
        team_trend[order[n_per : 2 * n_per]] = cfg.momentum / 2
    cohort_m = np.full(M, np.inf)
    for w, g in enumerate(WAVES):
        cohort_m[order[w * n_per : (w + 1) * n_per]] = g
    cohort = cohort_m[manager]

    # ---- adoption (absorbing) for sellers whose team has access
    p_adopt = _sigmoid(-0.3 + 1.0 * skill + 0.3 * (tenure < 2))
    adopt_q = np.full(n, np.inf)
    has_cohort = np.isfinite(cohort)
    first = rng.random(n) < p_adopt
    second = (~first) & (rng.random(n) < 0.5 * p_adopt)
    adopt_q[has_cohort & first] = cohort[has_cohort & first]
    adopt_q[has_cohort & second] = cohort[has_cohort & second] + 1

    # ---- outcomes on an extended time axis (index 0..TT-1, observed quarter = idx - lag)
    t_idx = np.arange(TT)
    q_obs = t_idx - lag  # -2..7
    season = np.array([0.0, 0.03, -0.02, 0.10])[(t_idx + 2) % 4]  # Q1..Q4 (Q4 push); idx 0 is 2024Q3
    common_trend = 0.02 * q_obs
    trend_m = team_trend[manager][:, None] * q_obs[None, :]

    log_mu = np.log(400.0) + seg_eff[:, None] + 0.25 * skill[:, None] + mgr_eff[:, None] \
        + season[None, :] + common_trend[None, :] + trend_m
    eps = rng.normal(0, 0.25, (n, TT))
    pipe0 = np.exp(log_mu + eps)

    adopted = (q_obs[None, :] >= adopt_q[:, None]).astype(float)
    ramp = np.clip(q_obs[None, :] - adopt_q[:, None] + 1, 0, 2) / 2.0  # 0.5 first quarter, then 1
    tau = cfg.pipeline_effect * np.where(tenure < 2, cfg.new_rep_multiplier, 1.0)
    pipe1 = pipe0 * (1 + tau[:, None] * ramp * adopted)

    act0 = 300 * np.exp(0.2 * skill[:, None] + 0.05 * season[None, :] + rng.normal(0, 0.2, (n, TT)))
    act1 = act0 * (1 + cfg.activity_effect * ramp * adopted)

    win_noise = np.exp(rng.normal(-0.18, 0.6, (n, TT)))  # lumpy deals, mean ~1
    book0 = np.zeros((n, TT))
    book1 = np.zeros((n, TT))
    book0[:, lag:] = 0.25 * pipe0[:, :-lag] * win_noise[:, lag:]
    book1[:, lag:] = 0.25 * pipe1[:, :-lag] * win_noise[:, lag:]

    reply0 = np.clip(0.08 + 0.01 * skill[:, None] + rng.normal(0, 0.01, (n, TT)), 0.005, None)
    reply1 = reply0 + cfg.reply_rate_effect * ramp * adopted
    inbound = np.exp(np.log(20) + 0.5 * mgr_eff[:, None] + season[None, :] + rng.normal(0, 0.3, (n, TT)))

    usage = np.where(adopted > 0, rng.integers(15, 60, (n, TT)), 0)

    obs = slice(lag, TT)
    access = (q_obs[None, :] >= cohort[:, None]).astype(int)[:, obs]
    rows = {
        "seller_id": np.repeat(np.arange(n), T),
        "manager_id": np.repeat(manager, T),
        "region": np.repeat(region, T),
        "segment": np.repeat(segment, T),
        "tenure_years": np.repeat(tenure, T),
        "tenure_band": np.repeat(np.where(tenure < 2, "<2y", "2y+"), T),
        "quarter": np.tile(QUARTERS, n),
        "q": np.tile(np.arange(T), n),
        "access_q": np.repeat(np.where(np.isfinite(cohort), cohort, np.nan), T),
        "has_access": access.ravel(),
        "adopted": adopted[:, obs].astype(int).ravel(),
        "ai_active_days": usage[:, obs].ravel(),
        "activities": act1[:, obs].round(0).ravel(),
        "pipeline_k": pipe1[:, obs].round(2).ravel(),
        "bookings_k": book1[:, obs].round(2).ravel(),
        "reply_rate": reply1[:, obs].round(4).ravel(),
        "inbound_leads": inbound[:, obs].round(1).ravel(),
    }
    df = pd.DataFrame(rows)

    # ---- truth: exact sample effect of ACCESS on treated seller-quarters
    post = access.astype(bool)
    adopted_obs = adopted[:, obs].astype(bool)

    def itt(y1: np.ndarray, y0: np.ndarray) -> dict:
        d = (y1 - y0)[:, obs]
        out = {
            "itt_per_seller_quarter": float(d[post].mean()),
            "per_adopter_seller_quarter": float(d[adopted_obs].mean()) if adopted_obs.any() else 0.0,
            "baseline_mean_treated_untreated": float(y0[:, obs][post].mean()),
        }
        out["itt_relative_pct"] = 100 * out["itt_per_seller_quarter"] / out["baseline_mean_treated_untreated"]
        return out

    truth = {
        "scenario": cfg.scenario,
        "seed": cfg.seed,
        "config": cfg.__dict__,
        "pipeline_k": itt(pipe1, pipe0),
        "activities": itt(act1, act0),
        "bookings_k": itt(book1, book0),
        "reply_rate": itt(reply1, reply0),
        "inbound_leads": {"itt_per_seller_quarter": 0.0, "per_adopter_seller_quarter": 0.0},
        "adoption_rate_post_access": float(adopted_obs[post].mean()),
        "parallel_trends_hold": cfg.scenario == "rollout_waves",
    }
    return df, truth
