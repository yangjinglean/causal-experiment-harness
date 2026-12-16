# Do sellers benefit from the AI assistant?

> **Question:** Sellers are using the AI assistant. How much does it help them, and is it worth the cost?  
> **Decision it informs:** Scale the AI assistant to all sellers in 2027, hold, or iterate on enablement  
> Plan `mp-9350d5` v1 · hash `7b901d1edfa1` · data `d81d39f80a3a` · approved by **Demo Owner** · health confirmed by **Demo Owner** · synthetic data

> [!WARNING]
> **NOT DECISION-GRADE.** checks overridden by a human: ['pretrends']; refutations failed: ['placebo_timing']. Treat the estimate below as biased until the design issue is resolved.

## Answer

- **Biased estimate, do not use for the decision:** $100.9k (95% CI $82.6k to $119.1k) pipeline_k per seller-quarter, +21.7% of the pre-access level. The design's assumptions failed, so this mixes the AI effect with pre-existing differences between teams.
- **Recommended next step:** do not size the rollout or its budget from this. Either drop the affected waves (logged as a deviation) or run a randomized rollout by manager team next quarter.

## What this does *not* say

- **The dashboard comparison is also wrong.** Adopters beat non-adopters on pipeline_k by $196.3k per quarter, which mostly reflects who adopts (stronger sellers).
- **Activity is up +21%** (activities: +67 per seller-quarter). AI drafting inflates activity directly, so this is not evidence of business value and is never the headline.
- **bookings_k** (Closed-won bookings. Lags pipeline by about 2 quarters.) is $20.2k (95% CI $11.0k to $29.4k). Treat as directional: it matures 2 quarters after pipeline, so recent waves are not yet reflected.
- This is the effect of access in these waves and teams. It does not promise the same lift for a different tool, a different sales motion or the full org at once.

## Guardrails

| Metric | Effect (95% CI) | Allowed harm | Result |
|---|---|---|---|
| reply_rate | -0.0022 (-0.0032 to -0.0012) | -0.0100 | PASS |

## Design and estimand

- **Design:** `staggered_rollout`: Access rolled out to teams in waves. Callaway-Sant'Anna staggered DiD on seller-quarters, not-yet-treated + never-treated controls, manager-cluster bootstrap. Estimand: effect of ACCESS (ITT) on treated seller-quarters; optional per-adopter effect = ITT / ITT on adoption.
- **Estimand:** ITT of access per treated seller-quarter. Unit `seller_quarter`, clustered by `manager_id` (1200 sellers, 900 in teams that got access).

### Event study (effect by quarters since access)

| Quarters since access | Effect | 95% CI |
|---|---|---|
| -6 | $6.8k | -$25.7k to $39.3k |
| -5 | -$29.9k | -$50.4k to -$9.4k |
| -4 | -$16.3k | -$34.8k to $2.2k |
| -3 | -$12.3k | -$28.3k to $3.6k |
| -2 | -$11.4k | -$27.2k to $4.3k |
| +0 | $43.6k | $25.9k to $61.3k |
| +1 | $76.6k | $57.0k to $96.2k |
| +2 | $121.5k | $94.0k to $149.0k |
| +3 | $162.8k | $131.3k to $194.4k |
| +4 | $242.3k | $203.4k to $281.3k |

_Leads (negative quarters) should be near zero if parallel trends holds; quarter -1 is the base._

### By rollout wave

| Wave (access from) | Effect | 95% CI |
|---|---|---|
| 2025Q4 | $135.4k | $113.0k to $157.8k |
| 2026Q2 | $76.5k | $49.7k to $103.3k |
| 2026Q3 | $50.9k | $12.2k to $89.5k |

### Pre-specified segments (Holm-adjusted)

| Segment | Sellers | Effect | 95% CI | p (Holm) |
|---|---|---|---|---|
| tenure_band = 2y+ | 959 | $97.9k | $78.3k to $117.4k | 0.000 |
| tenure_band = <2y | 241 | $111.6k | $76.9k to $146.3k | 0.000 |

## Health checks

- **PASS** `panel_balanced`: 1200 sellers x 8 quarters; 0 incomplete sellers, 0 duplicate rows, 0 missing primary values.
- **PASS** `cohort_support`: 3 rollout waves [3, 5, 6] with [300, 300, 300] sellers; 300 never-treated sellers. Every wave has controls and pre-periods.
- **FAIL (overridden by owner)** `pretrends`: Pre-trends diverge: treated teams were already trending differently before access. The DiD estimate would mix the AI effect with that trend. Joint test over 11 pre-period cells p=0.000; per-wave slope test p=0.000. Event-study leads (pipeline_k): e=-6: +6.8, e=-5: -29.9, e=-4: -16.3, e=-3: -12.3, e=-2: -11.4.
- **PASS** `outcome_maturity`: pipeline_k responds in the same quarter (maturity lag 0).
- **PASS** `adoption_first_stage`: Access raised adoption by 56% (95% CI 53% to 59%) of seller-quarters. Strong enough to scale ITT into a per-adopter effect.
  - Override `pretrends` by Demo Owner: Demo: proceeding to show how the report flags it

**Untestable assumptions confirmed by the owner:** `exclusion_for_per_adopter`, `no_anticipation`, `no_spillover`, `rollout_not_targeted`

## Refutations

- **FAIL** `placebo_timing`: Fake earlier rollouts show an 'effect': outcomes were already diverging before access (pipeline_k, Bonferroni-adjusted CIs): wave q3: +24.1 [+0.5, +47.7]; wave q5: +8.7 [-19.2, +36.6]; wave q6: -12.9 [-51.6, +25.8].
- **PASS** `negative_control_outcome`: Negative control 'inbound_leads' (Marketing-routed inbound leads. A seller AI tool cannot plausibly move it (negative control).) shows +0.14 [-0.61, +0.90] count per seller-quarter: no spurious effect.

## Other plans on this dataset

None: this is the only plan drafted on this dataset.

## Audit trail

| Time (UTC) | Actor | Action |
|---|---|---|
| 2026-12-14T20:15:20+00:00 | agent | draft_plan |
| 2026-12-14T20:15:20+00:00 | human (Demo Owner) | approve |
| 2026-12-14T20:15:20+00:00 | agent | run_checks |
| 2026-12-14T20:15:20+00:00 | human (Demo Owner) | override_check |
| 2026-12-14T20:15:20+00:00 | human (Demo Owner) | confirm_health |
| 2026-12-14T20:15:20+00:00 | agent | estimate |
| 2026-12-14T20:15:20+00:00 | agent | refute |

_Generated by the platform from stored results; the agent quotes these numbers and does not compute its own. Decision is recorded by the owner with `ceh decide`._
