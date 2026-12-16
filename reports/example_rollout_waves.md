# Do sellers benefit from the AI assistant?

> **Question:** Sellers are using the AI assistant. How much incremental business value does it generate, and is it worth the cost?  
> **Decision it informs:** Scale the AI assistant to all sellers in 2027, hold at current teams, or improve enablement first  
> Plan `mp-3ac40c` v1 · hash `84178e03b798` · data `5ae7876eca9b` · approved by **Demo Owner** · health confirmed by **Demo Owner** · synthetic data

## Answer

- **Effect of giving a team access to the AI assistant:** $22.7k (95% CI $10.0k to $35.5k) pipeline_k per seller-quarter, +5.2% of the pre-access level. The interval excludes zero.
- **Per seller who actually uses it:** $40.1k (95% CI $17.7k to $62.4k) per seller-quarter. Access raised usage by 57% of seller-quarters, so the per-user effect is the access effect divided by that uptake (assumes access only matters through use).
- **Business case:** at a 25% win rate and 70% gross margin, each $1 of all-in tool cost (tokens + platform, $300 per seller with access per quarter) returns about **$13.3** in gross profit (range $5.8 to $20.7). Caveat: assumes AI-sourced pipeline converts at the average win rate; verify with bookings once they mature.

## What this does *not* say

- **The naive comparison is wrong.** Adopters beat non-adopters on pipeline_k by $126.6k per quarter, about 3.2x the causal per-user effect. Stronger sellers adopt first; that gap is mostly who they are, not what the tool does.
- **Activity is up +20%** (activities: +64 per seller-quarter). AI drafting inflates activity directly, so this is not evidence of business value and is never the headline.
- **bookings_k** (Closed-won bookings. Lags pipeline by about 2 quarters.) is $7.6k (95% CI -$1.2k to $16.5k). Treat as directional: it matures 2 quarters after pipeline, so recent waves are not yet reflected.
- This is the effect of access in these waves and teams. It does not promise the same lift for a different tool, a different sales motion or the full org at once.

## Guardrails

| Metric | Effect (95% CI) | Allowed harm | Result |
|---|---|---|---|
| reply_rate | -0.0016 (-0.0027 to -0.0005) | -0.0100 | PASS |

## Design and estimand

- **Design:** `staggered_rollout`: Access rolled out to teams in waves. Callaway-Sant'Anna staggered DiD on seller-quarters, not-yet-treated + never-treated controls, manager-cluster bootstrap. Estimand: effect of ACCESS (ITT) on treated seller-quarters; optional per-adopter effect = ITT / ITT on adoption.
- **Estimand:** ITT of access per treated seller-quarter. Unit `seller_quarter`, clustered by `manager_id` (1200 sellers, 900 in teams that got access).

### Event study (effect by quarters since access)

| Quarters since access | Effect | 95% CI |
|---|---|---|
| -6 | -$28.8k | -$59.1k to $1.4k |
| -5 | -$8.6k | -$26.6k to $9.4k |
| -4 | -$14.8k | -$32.6k to $2.9k |
| -3 | -$5.3k | -$20.4k to $9.7k |
| -2 | -$10.6k | -$23.7k to $2.4k |
| +0 | $8.3k | -$5.5k to $22.0k |
| +1 | $17.1k | $3.3k to $30.9k |
| +2 | $41.8k | $21.1k to $62.5k |
| +3 | $37.9k | $11.9k to $63.9k |
| +4 | $29.6k | -$2.5k to $61.8k |

_Leads (negative quarters) should be near zero if parallel trends holds; quarter -1 is the base._

### By rollout wave

| Wave (access from) | Effect | 95% CI |
|---|---|---|
| 2025Q4 | $33.5k | $16.9k to $50.1k |
| 2026Q2 | $17.9k | -$5.6k to $41.4k |
| 2026Q3 | $3.0k | -$19.3k to $25.3k |

### Pre-specified segments (Holm-adjusted)

| Segment | Sellers | Effect | 95% CI | p (Holm) |
|---|---|---|---|---|
| tenure_band = 2y+ | 960 | $15.2k | $0.8k to $29.6k | 0.039 |
| tenure_band = <2y | 240 | $53.9k | $20.8k to $87.0k | 0.003 |

## Health checks

- **PASS** `panel_balanced`: 1200 sellers x 8 quarters; 0 incomplete sellers, 0 duplicate rows, 0 missing primary values.
- **PASS** `cohort_support`: 3 rollout waves [3, 5, 6] with [300, 300, 300] sellers; 300 never-treated sellers. Every wave has controls and pre-periods.
- **PASS** `pretrends`: No evidence against parallel trends. Joint test over 11 pre-period cells p=0.237; per-wave slope test p=0.244. Event-study leads (pipeline_k): e=-6: -28.8, e=-5: -8.6, e=-4: -14.8, e=-3: -5.3, e=-2: -10.6.
- **PASS** `outcome_maturity`: pipeline_k responds in the same quarter (maturity lag 0).
- **PASS** `adoption_first_stage`: Access raised adoption by 57% (95% CI 53% to 61%) of seller-quarters. Strong enough to scale ITT into a per-adopter effect.

**Untestable assumptions confirmed by the owner:** `exclusion_for_per_adopter`, `no_anticipation`, `no_spillover`, `rollout_not_targeted`

## Refutations

- **PASS** `placebo_timing`: Fake earlier rollouts show no effect (pipeline_k, Bonferroni-adjusted CIs): wave q3: -6.5 [-31.7, +18.7]; wave q5: +15.7 [-10.3, +41.7]; wave q6: -9.1 [-41.4, +23.1].
- **PASS** `negative_control_outcome`: Negative control 'inbound_leads' (Marketing-routed inbound leads. A seller AI tool cannot plausibly move it (negative control).) shows +0.21 [-0.51, +0.92] count per seller-quarter: no spurious effect.

## Other plans on this dataset

None: this is the only plan drafted on this dataset.

## Audit trail

| Time (UTC) | Actor | Action |
|---|---|---|
| 2026-12-16T19:05:46+00:00 | agent | draft_plan |
| 2026-12-16T19:05:46+00:00 | agent | gate_blocked |
| 2026-12-16T19:05:46+00:00 | human (Demo Owner) | approve |
| 2026-12-16T19:05:46+00:00 | agent | run_checks |
| 2026-12-16T19:05:46+00:00 | human (Demo Owner) | confirm_health |
| 2026-12-16T19:05:46+00:00 | agent | estimate |
| 2026-12-16T19:05:46+00:00 | agent | refute |

_Generated by the platform from stored results; the agent quotes these numbers and does not compute its own. Decision is recorded by the owner with `ceh decide`._
