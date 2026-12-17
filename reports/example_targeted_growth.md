# Do brand events bring in new hosts?

> **Question:** Brand events ran in six big cities. How many new hosts did they bring in, and is that worth the cost?  
> **Decision it informs:** Expand brand events to more cities next year, hold, or switch budget to paid host acquisition  
> Plan `mp-f7dd1f` v1 · hash `30ff2a46bbca` · data `2d66074859aa` · approved by **Demo Owner** · health confirmed by **Demo Owner** · synthetic data

> [!WARNING]
> **NOT DECISION-GRADE.** checks overridden by a human: ['event_pretrends']; refutations failed: ['placebo_in_time']. Treat the estimate below as biased until the design issue is resolved.

## Answer

- **Biased estimate, do not use for the decision:** +1,685 (95% CI +1,266 to +2,074), +27.4% (95% CI +19.3% to +36.0%). The design's checks failed, so this mixes the event effect with differences that were already there.
- **Sensitivity:** with 6 event cities the smallest effect detectable with 80% power is about 9.4% of the window's volume.

## Funnel (same design, each metric)

| Metric | Tier | Effect per event city (95% CI) | p |
|---|---|---|---|
| new_hosts | business | +1,685 (95% CI +1,266 to +2,074), +27.4% (95% CI +19.3% to +36.0%) | 0.000 |
| host_applications | surrogate | +1,885 (95% CI +1,605 to +2,137), +34.9% (95% CI +28.3% to +41.6%) | 0.000 |
| brand_searches | activity | +65,706 (95% CI +56,938 to +73,433), +47.8% (95% CI +38.9% to +56.6%) | 0.000 |
| host_app_installs | activity | +7,702 (95% CI +6,758 to +8,566), +45.0% (95% CI +37.4% to +52.7%) | 0.000 |

## Guardrails

| Metric | Effect (95% CI) | Allowed harm | Result |
|---|---|---|---|
| first_booking_60d | -0.0035 (-0.0182 to +0.0125) | -0.0300 | PASS |

## What this does *not* say

- **The naive comparison is wrong.** new_hosts in event cities rose +44.8% after the event vs. the weeks just before it, against +27.4% from the design. After-vs-before picks up seasonality and growth that hit every city; event-vs-other-cities picks up that events went to the biggest cities.
- **brand_searches is up +48%.** Events inflate awareness directly; awareness is not new supply and is never the headline.
- **host_app_installs is up +45%.** Events inflate awareness directly; awareness is not new supply and is never the headline.
- This measures these events in these cities. Event cities were chosen by marketing (the biggest cities), so the effect in a smaller city could differ.

## Design and estimand

- **Design:** `synthetic_control`: A few units chosen by the business got an event at different times. Each event unit is compared with a weighted mix of untreated units from the same stratum (synthetic control), fitted on up to a year before the event. Inference by permutation over untreated units; the scaled DiD runs on the same plan as a cross-check. Estimand: cumulative effect per event unit over its pre-registered window (ATT).
- **Estimand:** cumulative effect per event unit over its pre-registered window. Inference: permutation over untreated units in the same stratum; CI by test inversion under a constant relative effect; se = CI width / (2 z), for display only.

### By event city

| City | Stratum | Event week | Lag | Window | Actual | Counterfactual | Effect | Relative | Rank p | Main comparison units |
|---|---|---|---|---|---|---|---|---|---|---|
| Metro 29 | registration | 2026-01-12 | 6 | 18 | 9,394 | 7,383 | +2,011 | +27.2% | 0.05 | Metro 08 0.25, Metro 18 0.21, Metro 30 0.19 |
| Metro 04 | light | 2026-01-26 | 2 | 10 | 3,814 | 2,988 | +826 | +27.6% | 0.06 | Metro 12 0.36, Metro 27 0.24, Metro 15 0.15 |
| Metro 37 | light | 2026-02-09 | 2 | 10 | 4,223 | 3,453 | +770 | +22.3% | 0.06 | Metro 25 0.34, Metro 40 0.24, Metro 16 0.14 |
| Metro 09 | registration | 2026-02-23 | 6 | 18 | 7,480 | 6,045 | +1,435 | +23.7% | 0.05 | Metro 34 0.41, Metro 28 0.21, Metro 18 0.17 |
| Metro 31 | registration | 2026-03-09 | 5 | 16 | 8,479 | 6,646 | +1,833 | +27.6% | 0.05 | Metro 34 0.37, Metro 08 0.19, Metro 26 0.14 |
| Metro 39 | light | 2026-03-23 | 2 | 10 | 13,633 | 10,396 | +3,237 | +31.1% | 0.06 | Metro 40 0.49, Metro 38 0.28, Metro 16 0.20 |

_Per-city rank p: share of placebo cities at the same window whose post/pre fit-error ratio is at least as large (Abadie). With about 6 cities, single-city results are noisy; the pooled estimate above is the confirmatory one._

### Gap by week relative to the event (average over event cities)

| Weeks from event | Event cities | Actual | Counterfactual | Gap | Placebo 90% band |
|---|---|---|---|---|---|
| -28 | 6 | 398.7 | 421.0 | -22.3 (-5.3%) | -6.8% to +7.8% |
| -27 | 6 | 403.7 | 412.0 | -8.4 (-2.0%) | -6.7% to +5.0% |
| -26 | 6 | 397.5 | 420.7 | -23.2 (-5.5%) | -6.9% to +8.4% |
| -25 | 6 | 392.0 | 416.6 | -24.6 (-5.9%) | -6.4% to +6.6% |
| -24 | 6 | 401.8 | 403.1 | -1.2 (-0.3%) | -6.0% to +8.0% |
| -23 | 6 | 397.8 | 399.2 | -1.3 (-0.3%) | -6.4% to +7.6% |
| -22 | 6 | 382.5 | 406.1 | -23.6 (-5.8%) | -6.4% to +6.6% |
| -21 | 6 | 391.3 | 404.8 | -13.5 (-3.3%) | -7.1% to +7.7% |
| -20 | 6 | 387.0 | 397.7 | -10.7 (-2.7%) | -6.8% to +5.8% |
| -19 | 6 | 389.2 | 406.9 | -17.8 (-4.4%) | -7.1% to +6.1% |
| -18 | 6 | 390.2 | 393.5 | -3.4 (-0.9%) | -7.6% to +10.4% |
| -17 | 6 | 394.0 | 390.4 | +3.6 (+0.9%) | -7.3% to +7.6% |
| -16 | 6 | 396.0 | 403.0 | -7.0 (-1.7%) | -6.9% to +8.0% |
| -15 | 6 | 419.3 | 399.9 | +19.4 (+4.8%) | -7.5% to +8.3% |
| -14 | 6 | 414.5 | 401.5 | +13.0 (+3.2%) | -7.3% to +6.5% |
| -13 | 6 | 402.3 | 386.5 | +15.9 (+4.1%) | -5.9% to +7.2% |
| -12 | 6 | 403.0 | 388.2 | +14.8 (+3.8%) | -7.7% to +8.0% |
| -11 | 6 | 417.7 | 389.8 | +27.9 (+7.1%) | -6.6% to +6.0% |
| -10 | 6 | 405.3 | 394.1 | +11.3 (+2.9%) | -7.7% to +9.3% |
| -9 | 6 | 401.8 | 407.6 | -5.8 (-1.4%) | -7.4% to +6.8% |
| -8 | 6 | 394.7 | 408.1 | -13.4 (-3.3%) | -7.4% to +7.4% |
| -7 | 6 | 418.2 | 406.0 | +12.2 (+3.0%) | -8.0% to +8.0% |
| -6 | 6 | 433.8 | 418.0 | +15.8 (+3.8%) | -6.2% to +7.2% |
| -5 | 6 | 426.3 | 402.8 | +23.5 (+5.8%) | -6.2% to +6.2% |
| -4 | 6 | 444.0 | 429.7 | +14.3 (+3.3%) | -7.1% to +6.8% |
| -3 | 6 | 453.2 | 448.8 | +4.4 (+1.0%) | -6.4% to +6.8% |
| -2 | 6 | 467.3 | 418.2 | +49.1 (+11.7%) | -8.5% to +9.1% |
| -1 | 6 | 498.8 | 440.0 | +58.8 (+13.4%) | -9.7% to +10.5% |
| +0 | 6 | 535.3 | 442.2 | +93.1 (+21.0%) | -7.6% to +7.3% |
| +1 | 6 | 580.0 | 437.7 | +142.3 (+32.5%) | -8.3% to +10.4% |
| +2 | 6 | 608.2 | 450.4 | +157.8 (+35.0%) | -8.6% to +10.2% |
| +3 | 6 | 623.8 | 460.4 | +163.4 (+35.5%) | -8.2% to +9.4% |
| +4 | 6 | 608.3 | 467.3 | +141.0 (+30.2%) | -9.8% to +8.9% |
| +5 | 6 | 617.0 | 490.5 | +126.5 (+25.8%) | -7.8% to +8.0% |
| +6 | 6 | 602.7 | 474.2 | +128.5 (+27.1%) | -7.6% to +8.1% |
| +7 | 6 | 594.0 | 483.8 | +110.2 (+22.8%) | -8.0% to +9.9% |
| +8 | 6 | 604.8 | 491.0 | +113.9 (+23.2%) | -6.9% to +9.0% |
| +9 | 6 | 618.7 | 474.5 | +144.2 (+30.4%) | -8.8% to +11.7% |
| +10 | 3 | 507.3 | 399.6 | +107.7 (+26.9%) | -14.1% to +13.4% |
| +11 | 3 | 500.0 | 402.6 | +97.4 (+24.2%) | -10.1% to +13.1% |
| +12 | 3 | 486.0 | 414.3 | +71.7 (+17.3%) | -13.3% to +11.4% |
| +13 | 3 | 494.0 | 385.1 | +108.9 (+28.3%) | -10.7% to +12.5% |
| +14 | 3 | 512.7 | 406.7 | +106.0 (+26.1%) | -9.8% to +12.4% |
| +15 | 3 | 505.7 | 406.8 | +98.9 (+24.3%) | -11.3% to +13.4% |
| +16 | 2 | 517.0 | 396.2 | +120.8 (+30.5%) | -13.0% to +14.2% |
| +17 | 2 | 507.5 | 421.0 | +86.5 (+20.5%) | -12.2% to +13.4% |

## Health checks

- **PASS** `panel_complete`: 40 cities x 78 weeks; 0 incomplete cities, 0 duplicate rows, 0 missing values in the plan's metrics.
- **WARN** `event_support`: 6 event cities; comparisons within the same stratum: 3 event vs 15 comparison cities, 3 event vs 19 comparison cities. Few event cities: inference is by permutation over untreated cities, and the smallest effect detectable with 80% power is about 9.4% (new_hosts). A real effect smaller than that can easily come out not significant.
- **PASS** `pre_fit`: Pre-event fit error of the synthetic comparison: 6.8%, 7.3%, 6.1%, 6.2%, 9.1%, 7.5% per event city; worst is 0.9x the typical placebo fit. Every event unit is tracked about as well as untreated units are.
- **FAIL (overridden by owner)** `event_pretrends`: The event cities were already drifting away from their comparison before the events (e.g. chosen because they were growing). The estimate would mix the event effect with that drift. Average pre-event slope of the gap +0.30% per week, placebo p=0.017 (new_hosts).
- **PASS** `event_maturity`: Window rule for new_hosts: 6 weeks of response + 2 x the city's activation lag. Every event city has its full window (10, 18, 18, 16, 10, 10 weeks).
  - Override `event_pretrends` by Demo Owner: Demo: proceeding to show how the report flags it
- Warnings to keep in mind: ['event_support']

**Untestable assumptions confirmed by the owner:** `no_concurrent_shocks`, `no_early_response`, `no_spillover`, `not_chosen_on_trend`

## Refutations

- **FAIL** `placebo_in_time`: Fake events 12 weeks earlier, pre-event data only: an 'effect' before anything happened, so the event units were already moving differently from their comparison (new_hosts, relative effect +7.9% [+0.0%, +16.1%], p=0.032).
- **PASS** `negative_control_events`: Negative control 'intl_guest_searches' (Searches by guests from abroad for stays in the city. A local host-recruiting event cannot plausibly move it (negative control).) shows -0.6% [-3.4%, +2.3%]: no spurious effect.
- **PASS** `leave_one_out_donor`: Without the most-used comparison unit (Metro 34, total weight 0.87) the relative effect is +28.5% vs +27.4% [+19.3%, +36.0%]: the synthetic comparison does not hinge on one unit.

## Other plans on this dataset

None: this is the only plan drafted on this dataset.

## Audit trail

| Time (UTC) | Actor | Action |
|---|---|---|
| 2026-12-17T04:03:57+00:00 | agent | draft_plan |
| 2026-12-17T04:03:57+00:00 | agent | gate_blocked |
| 2026-12-17T04:03:57+00:00 | human (Demo Owner) | approve |
| 2026-12-17T04:03:57+00:00 | agent | run_checks |
| 2026-12-17T04:03:57+00:00 | human (Demo Owner) | override_check |
| 2026-12-17T04:03:57+00:00 | human (Demo Owner) | confirm_health |
| 2026-12-17T04:03:57+00:00 | agent | estimate |
| 2026-12-17T04:03:57+00:00 | agent | refute |

_Generated by the platform from stored results; the agent quotes these numbers and does not compute its own. Decision is recorded by the owner with `ceh decide`._
