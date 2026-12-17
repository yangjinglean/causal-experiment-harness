# Do brand events bring in new hosts?

> **Question:** Brand events ran in six big cities. How many new hosts did they bring in, and is that worth the cost?  
> **Decision it informs:** Expand brand events to more cities next year, hold, or switch budget to paid host acquisition  
> Plan `mp-3a292e` v1 · hash `a19d1fd64b34` · data `015eb5224e9c` · approved by **Demo Owner** · health confirmed by **Demo Owner** · synthetic data

## Answer

- **Effect of an event on new_hosts, per event city over its window:** +342 (95% CI +154 to +558), +9.2% (95% CI +3.9% to +15.9%); p=0.000 (permutation). The interval excludes zero.
- **Across all 6 event cities:** +2,050 new_hosts (95% CI +923 to +3,346).
- **Second method (did_permutation):** +315 (95% CI +136 to +523), +8.4% (95% CI +3.5% to +14.8%). The two designs agree.
- **Cost per incremental new host:** $732 (range $448 to $1,625) at $250,000 event cost per city; benchmark paid host acquisition per extra activated host: $1,000 (valid only if it is also a cost per incremental outcome, not a payment per outcome).
- **Sensitivity:** with 6 event cities the smallest effect detectable with 80% power is about 7.8% of the window's volume.

## Funnel (same design, each metric)

| Metric | Tier | Effect per event city (95% CI) | p |
|---|---|---|---|
| new_hosts | business | +342 (95% CI +154 to +558), +9.2% (95% CI +3.9% to +15.9%) | 0.000 |
| host_applications | surrogate | +584 (95% CI +415 to +770), +17.6% (95% CI +11.9% to +24.6%) | 0.000 |
| brand_searches | activity | +30,156 (95% CI +25,908 to +34,906), +37.2% (95% CI +30.4% to +45.7%) | 0.000 |
| host_app_installs | activity | +2,737 (95% CI +2,246 to +3,316), +26.0% (95% CI +20.4% to +33.3%) | 0.000 |

## Guardrails

| Metric | Effect (95% CI) | Allowed harm | Result |
|---|---|---|---|
| first_booking_60d | -0.0102 (-0.0200 to +0.0053) | -0.0300 | PASS |

## What this does *not* say

- **The naive comparison is wrong.** new_hosts in event cities rose +30.3% after the event vs. the weeks just before it, against +9.2% from the design. After-vs-before picks up seasonality and growth that hit every city; event-vs-other-cities picks up that events went to the biggest cities.
- **brand_searches is up +37%.** Events inflate awareness directly; awareness is not new supply and is never the headline.
- **host_app_installs is up +26%.** Events inflate awareness directly; awareness is not new supply and is never the headline.
- This measures these events in these cities. Event cities were chosen by marketing (the biggest cities), so the effect in a smaller city could differ.

## Design and estimand

- **Design:** `synthetic_control`: A few units chosen by the business got an event at different times. Each event unit is compared with a weighted mix of untreated units from the same stratum (synthetic control), fitted on up to a year before the event. Inference by permutation over untreated units; the scaled DiD runs on the same plan as a cross-check. Estimand: cumulative effect per event unit over its pre-registered window (ATT).
- **Estimand:** cumulative effect per event unit over its pre-registered window. Inference: permutation over untreated units in the same stratum; CI by test inversion under a constant relative effect; se = CI width / (2 z), for display only.

### By event city

| City | Stratum | Event week | Lag | Window | Actual | Counterfactual | Effect | Relative | Rank p | Main comparison units |
|---|---|---|---|---|---|---|---|---|---|---|
| Metro 04 | light | 2026-01-12 | 2 | 10 | 2,997 | 2,506 | +491 | +19.6% | 0.07 | Metro 15 0.34, Metro 22 0.30, Metro 35 0.25 |
| Metro 37 | light | 2026-01-26 | 2 | 10 | 3,328 | 2,832 | +496 | +17.5% | 0.07 | Metro 12 0.30, Metro 22 0.20, Metro 27 0.19 |
| Metro 25 | light | 2026-02-09 | 2 | 10 | 2,269 | 1,960 | +309 | +15.8% | 0.07 | Metro 38 0.43, Metro 39 0.43, Metro 06 0.05 |
| Metro 29 | registration | 2026-02-23 | 6 | 18 | 8,292 | 7,561 | +731 | +9.7% | 0.05 | Metro 36 0.24, Metro 20 0.16, Metro 21 0.15 |
| Metro 13 | registration | 2026-03-09 | 7 | 20 | 5,165 | 5,177 | -12 | -0.2% | 0.95 | Metro 20 0.21, Metro 07 0.16, Metro 31 0.12 |
| Metro 10 | light | 2026-03-23 | 2 | 10 | 2,307 | 2,272 | +35 | +1.6% | 1.00 | Metro 38 0.30, Metro 01 0.19, Metro 17 0.14 |

_Per-city rank p: share of placebo cities at the same window whose post/pre fit-error ratio is at least as large (Abadie). With about 6 cities, single-city results are noisy; the pooled estimate above is the confirmatory one._

### Gap by week relative to the event (average over event cities)

| Weeks from event | Event cities | Actual | Counterfactual | Gap | Placebo 90% band |
|---|---|---|---|---|---|
| -28 | 6 | 278.0 | 262.4 | +15.6 (+6.0%) | -6.7% to +7.6% |
| -27 | 6 | 263.3 | 260.6 | +2.8 (+1.1%) | -5.6% to +5.5% |
| -26 | 6 | 260.8 | 256.6 | +4.2 (+1.6%) | -7.2% to +7.2% |
| -25 | 6 | 244.0 | 252.0 | -8.0 (-3.2%) | -5.8% to +5.9% |
| -24 | 6 | 231.8 | 246.5 | -14.6 (-5.9%) | -8.0% to +6.6% |
| -23 | 6 | 246.2 | 248.2 | -2.0 (-0.8%) | -5.0% to +6.0% |
| -22 | 6 | 253.5 | 247.1 | +6.4 (+2.6%) | -6.3% to +5.8% |
| -21 | 6 | 259.8 | 249.8 | +10.0 (+4.0%) | -5.8% to +6.8% |
| -20 | 6 | 239.0 | 237.2 | +1.8 (+0.8%) | -7.0% to +6.0% |
| -19 | 6 | 245.8 | 240.7 | +5.1 (+2.1%) | -6.7% to +6.0% |
| -18 | 6 | 242.7 | 238.0 | +4.7 (+2.0%) | -5.9% to +5.3% |
| -17 | 6 | 226.3 | 225.4 | +0.9 (+0.4%) | -7.0% to +7.1% |
| -16 | 6 | 221.8 | 228.6 | -6.8 (-3.0%) | -7.0% to +6.1% |
| -15 | 6 | 232.8 | 230.4 | +2.4 (+1.0%) | -7.8% to +8.7% |
| -14 | 6 | 227.2 | 227.1 | +0.1 (+0.0%) | -7.7% to +6.7% |
| -13 | 6 | 221.2 | 225.5 | -4.3 (-1.9%) | -6.8% to +8.4% |
| -12 | 6 | 220.5 | 226.9 | -6.4 (-2.8%) | -7.2% to +6.0% |
| -11 | 6 | 214.0 | 227.0 | -13.0 (-5.7%) | -6.7% to +7.8% |
| -10 | 6 | 231.0 | 232.9 | -1.9 (-0.8%) | -6.7% to +6.8% |
| -9 | 6 | 215.5 | 226.5 | -11.0 (-4.8%) | -7.7% to +8.0% |
| -8 | 6 | 223.8 | 225.9 | -2.1 (-0.9%) | -6.2% to +6.4% |
| -7 | 6 | 227.3 | 226.3 | +1.1 (+0.5%) | -7.2% to +8.4% |
| -6 | 6 | 228.7 | 228.1 | +0.6 (+0.3%) | -6.8% to +7.2% |
| -5 | 6 | 229.5 | 229.6 | -0.1 (-0.0%) | -7.4% to +8.4% |
| -4 | 6 | 242.0 | 231.3 | +10.7 (+4.6%) | -8.1% to +8.6% |
| -3 | 6 | 242.3 | 238.6 | +3.7 (+1.6%) | -7.0% to +8.8% |
| -2 | 6 | 244.5 | 233.3 | +11.2 (+4.8%) | -10.0% to +9.9% |
| -1 | 6 | 256.2 | 246.6 | +9.6 (+3.9%) | -8.5% to +9.0% |
| +0 | 6 | 274.0 | 246.5 | +27.5 (+11.1%) | -8.2% to +8.8% |
| +1 | 6 | 311.8 | 256.8 | +55.0 (+21.4%) | -9.5% to +10.3% |
| +2 | 6 | 299.7 | 259.4 | +40.2 (+15.5%) | -6.0% to +7.2% |
| +3 | 6 | 297.2 | 257.6 | +39.5 (+15.3%) | -7.3% to +8.2% |
| +4 | 6 | 303.8 | 273.3 | +30.6 (+11.2%) | -5.8% to +8.2% |
| +5 | 6 | 299.3 | 272.0 | +27.3 (+10.0%) | -8.5% to +8.8% |
| +6 | 6 | 307.3 | 273.5 | +33.8 (+12.4%) | -6.9% to +9.1% |
| +7 | 6 | 311.7 | 277.0 | +34.6 (+12.5%) | -7.3% to +8.4% |
| +8 | 6 | 297.8 | 281.5 | +16.3 (+5.8%) | -8.3% to +11.0% |
| +9 | 6 | 297.2 | 282.2 | +15.0 (+5.3%) | -7.4% to +8.9% |
| +10 | 2 | 386.0 | 348.6 | +37.4 (+10.7%) | -10.8% to +12.0% |
| +11 | 2 | 371.5 | 354.6 | +16.9 (+4.8%) | -15.6% to +14.4% |
| +12 | 2 | 365.0 | 353.6 | +11.4 (+3.2%) | -13.4% to +16.4% |
| +13 | 2 | 359.5 | 347.5 | +12.0 (+3.5%) | -18.4% to +13.9% |
| +14 | 2 | 383.5 | 369.3 | +14.2 (+3.8%) | -14.2% to +15.8% |
| +15 | 2 | 365.0 | 348.3 | +16.7 (+4.8%) | -17.4% to +15.0% |
| +16 | 2 | 344.5 | 372.9 | -28.4 (-7.6%) | -13.2% to +12.0% |
| +17 | 2 | 330.5 | 356.2 | -25.7 (-7.2%) | -16.9% to +12.3% |
| +18 | 1 | 282.0 | 261.2 | +20.8 (+8.0%) | -31.4% to +16.2% |
| +19 | 1 | 266.0 | 264.7 | +1.3 (+0.5%) | -15.4% to +14.6% |

## Health checks

- **PASS** `panel_complete`: 40 cities x 78 weeks; 0 incomplete cities, 0 duplicate rows, 0 missing values in the plan's metrics.
- **WARN** `event_support`: 6 event cities; comparisons within the same stratum: 4 event vs 14 comparison cities, 2 event vs 20 comparison cities. Few event cities: inference is by permutation over untreated cities, and the smallest effect detectable with 80% power is about 7.8% (new_hosts). A real effect smaller than that can easily come out not significant.
- **PASS** `pre_fit`: Pre-event fit error of the synthetic comparison: 11.5%, 8.9%, 6.7%, 7.4%, 4.4%, 5.2% per event city; worst is 1.2x the typical placebo fit. Every event unit is tracked about as well as untreated units are.
- **PASS** `event_pretrends`: No evidence that event units were already drifting away from their comparison. Average pre-event slope of the gap -0.07% per week, placebo p=0.572 (new_hosts).
- **PASS** `event_maturity`: Window rule for new_hosts: 6 weeks of response + 2 x the city's activation lag. Every event city has its full window (10, 10, 20, 10, 18, 10 weeks).
- Warnings to keep in mind: ['event_support']

**Untestable assumptions confirmed by the owner:** `no_concurrent_shocks`, `no_early_response`, `no_spillover`, `not_chosen_on_trend`

## Refutations

- **PASS** `placebo_in_time`: Fake events 12 weeks earlier, pre-event data only: no effect (new_hosts, relative effect -2.3% [-8.0%, +3.7%], p=0.515).
- **PASS** `negative_control_events`: Negative control 'intl_guest_searches' (Searches by guests from abroad for stays in the city. A local host-recruiting event cannot plausibly move it (negative control).) shows -1.0% [-4.4%, +1.9%]: no spurious effect.
- **PASS** `leave_one_out_donor`: Without the most-used comparison unit (Metro 38, total weight 0.73) the relative effect is +8.9% vs +9.2% [+3.9%, +15.9%]: the synthetic comparison does not hinge on one unit.

## Other plans on this dataset

None: this is the only plan drafted on this dataset.

## Audit trail

| Time (UTC) | Actor | Action |
|---|---|---|
| 2026-12-17T04:03:56+00:00 | agent | draft_plan |
| 2026-12-17T04:03:56+00:00 | agent | gate_blocked |
| 2026-12-17T04:03:56+00:00 | human (Demo Owner) | approve |
| 2026-12-17T04:03:56+00:00 | agent | run_checks |
| 2026-12-17T04:03:56+00:00 | human (Demo Owner) | confirm_health |
| 2026-12-17T04:03:56+00:00 | agent | estimate |
| 2026-12-17T04:03:56+00:00 | agent | refute |

_Generated by the platform from stored results; the agent quotes these numbers and does not compute its own. Decision is recorded by the owner with `ceh decide`._
