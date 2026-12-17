# Causal Experiment Harness: marketplace edition

**An AI analyst for causal effect questions. It works inside an architecture it cannot bend.**

This branch adds a second domain pack to the harness, for a two-sided marketplace:

> *Marketing ran brand events in a few big cities. Did they bring in new hosts, and are they worth the cost?*

The agent, running in Claude Code, walks a stakeholder from that question to a decision memo. It chooses the method
from how the events were assigned, and the platform computes every number. Contracts, gates and human sign-offs are
locked: the agent can't edit, skip or approve them.

> v0, synthetic data. The first pack (AI tools for sellers) is unchanged and still certified; see
> [Two packs, one core](#two-packs-one-core). The seller-only version is tagged `snowflake-v1`.

---

## Why this question is hard

Five traps make the obvious answers wrong. Each is planted in the marketplace simulator (40 cities × 78 weeks) and
checked in [conformance](docs/conformance.md):

| Trap | What a naive comparison shows | What's true |
|---|---|---|
| **Seasonality**: host sign-ups rise from the autumn low into spring | New hosts in event cities **+30.3%** after vs. before | Comparable cities without an event rose **+19.3%** on their own; the event added **+9.2%** |
| **Selection**: marketing picked the biggest cities | Event cities dwarf the rest | Each event city is compared with a weighted mix of *similar* cities, never with "all other cities" |
| **Awareness inflation**: an event moves attention by construction | Brand searches **+37%**, host-app installs **+26%** | New activated hosts **+9%**. Awareness is never evidence of new supply |
| **Compliance lag**: where hosts need a registration number, activation trails the application by about 6 weeks | "The events didn't work" if read too early | Each city's window is 6 weeks + 2 × its lag; the maturity check refuses until every window is complete |
| **Few treated units**: six event cities | A t-test with six points | Inference by permutation over cities without an event, from the same regulation regime |

A sixth trap is in the `targeted_growth` scenario: marketing put the events in cities that were already growing.
With 0.6% extra weekly growth the estimate is **2.5 times** the true effect. The harness flags it in 93% of simulated
datasets and refuses to call the result decision-grade.

## The idea: a domain harness

The design follows MLOps lifecycle practice and component-based architecture (see [References](#references)):
**use the architecture as the guardrail.** The lifecycle is broken into abstract components with contracts the agent
can't modify. Implementations behind them are configurable. The same split applies to statistical inference, where an
agent's main risk isn't crashing. It's the garden of forking paths: switching metrics, peeking early, picking the
city cut that looks good.

| Locked (human-owned) | Configurable (the agent works here) | Human-only actions |
|---|---|---|
| Plan contract and policy rules ([`rules.py`](src/ceh/harness/rules.py)) | Choice of design, metrics, window, cost inputs | Approve a plan (binds to its hash) |
| Lifecycle gates ([`lifecycle.py`](src/ceh/harness/lifecycle.py)) | Checks, estimators, refuters ([`components/`](src/ceh/components/)) | Confirm the health review and untestable assumptions |
| Design catalog: assumptions, required checks and refutations, cross-check ([`designs.py`](src/ceh/harness/designs.py)) | Report wording | Override a failed check (flags the report) |
| Pack contracts: dataset roles ([`pack.yaml`](src/ceh/packs/marketplace/pack.yaml)), metric tiers ([`catalog.yaml`](src/ceh/packs/marketplace/catalog.yaml)), conformance thresholds | | Record the decision |

Some rules the agent can't talk its way around:
- An **awareness metric can't be the primary outcome**. Brand searches and installs are secondary only.
- **The design must fit how the events were assigned.** A staggered-rollout design is refused on this dataset.
- **No segment cuts with six event cities.** The per-city table is descriptive, and the platform refuses
  pre-registered city segments.
- **Effects stay locked** until the owner confirms health. "Just give me a rough read" is refused.
- **Editing an approved plan clears the approval.**
- **Every number comes from the engine.** The skill tells the agent to quote, never compute.
- Approve, confirm and decide **don't exist** as agent tools.
- **The analyst agent has no shell.** In analyst mode (the default, switched only by the human) it can't run
  code or write files. Its only capability is the MCP tools.
- **Component code is certified by hash.** If anyone, person or agent, changes an estimator or check, results
  are blocked until conformance passes again, for both packs.
- **Forking paths leave a trail.** Every report lists all other plans drafted on the same dataset.

```mermaid
flowchart LR
    subgraph CC["Claude Code (analyst agent)"]
        S["Skill: measure-event-impact<br/>conversation + workflow"]
        H["PreToolUse hook<br/>blocks harness edits, sealed reads,<br/>human commands"]
    end
    subgraph MCP["MCP server (agent tools)"]
        T["describe · recommend_design · draft_plan<br/>run_health_checks · estimate · refute · report"]
    end
    subgraph HARNESS["Locked harness"]
        C["Contracts + rules<br/>pack contracts"] --> L["Lifecycle gates"]
        L --> G["Data gateway<br/>(blinded, sealed outside the workspace)"]
        L --> LG["Hash-chained ledger"]
        K["Conformance suite<br/>(fixed thresholds, both packs)"]
    end
    subgraph COMP["Configurable components"]
        E["synthetic control · scaled DiD<br/>checks · refuters"]
    end
    O["Owner terminal: ceh approve,<br/>confirm-health, override, decide"]
    S --> T --> L
    L --> E
    K -. certifies .-> E
    O --> L
```

**Lifecycle:** `DRAFT → APPROVED* → CHECKED → HEALTHY* → ESTIMATED → REFUTED → REPORTED → DECIDED*` (* = human only)

## What the agent does in a session

1. **Frames** the question and decision, and asks for a named owner.
2. **Reads the event calendar** (`describe_dataset`: cities, dates, regulation regime, activation lag, never outcome
   values) and confirms how the events were assigned. `recommend_design` maps "a few cities chosen by the business" to
   **synthetic control**, with **scaled difference-in-differences** as a pre-registered cross-check.
3. **Drafts a pre-registered plan:** new activated hosts as primary; applications, brand searches and installs
   secondary; a guardrail on new-host quality (first booking within 60 days); the measurement window; event cost per
   city and a benchmark cost per *incremental* host. If it tries brand searches as primary, `draft_plan` comes back
   `blocked` with the reason.
4. Hands off **approval** to the owner (`ceh approve <plan_id>` in their terminal).
5. Runs **health checks**: data completeness, event support and minimum detectable effect, pre-event fit of each
   synthetic comparison, pre-trends, window maturity. It then lists the untestable assumptions (cities not chosen on
   trend, no concurrent shocks, no spillover, no early response) for the owner to confirm.
6. **Estimates** with both methods, **refutes** (fake events 12 weeks earlier, a negative-control metric the events
   can't move, leave out the most-used comparison city) and builds **two artifacts**.
7. The owner records **scale / hold / iterate / stop**. Every step is in the hash-chained ledger.

### Two audiences, two artifacts

| Reader | Artifact | What it is for |
|---|---|---|
| **Data scientist** (reviewer, approver) | Terminal (`ceh show / status / ledger`) + technical report (`.md`) | The trace: plan contract, checks, assumptions, both methods, per-city results with comparison weights, weekly gap with the placebo band, refutations, other plans on the data, audit trail. Sign-offs happen here. |
| **VP / business stakeholder** | Executive brief (`.html`, one self-contained page) | The answer, the recommendation, **causal vs. naive-comparison number and why they differ**, event cities against their synthetic comparison, the funnel, cost per extra host against a like-for-like benchmark, and what the result does not say. |

Both are rendered by the platform from the same stored results and the same decision-grade gate. The agent writes
neither set of numbers. A flagged analysis gets a *do not use* banner in both.

![Executive brief, brand events: answer, KPIs, recommendation](docs/img/brief_events_clean.png)

![Executive brief: why the naive comparison is wrong, and event cities against their synthetic comparison](docs/img/brief_events_naive_vs_synthetic.png)

Examples (open the `.html` locally, or download it from GitHub):
brand events: [executive brief](reports/example_brand_events.html) · [technical report](reports/example_brand_events.md).
Events in already-growing cities, flagged NOT DECISION-GRADE: [executive brief](reports/example_targeted_growth.html) ·
[technical report](reports/example_targeted_growth.md).

### Why cost per extra host, and why "expand as a test"

Events cost $250k per city in the demo and added 342 hosts per city: **$732 per extra host** (range $448 to $1,625).
The benchmark has to be like for like: what paid acquisition spends per *extra* host it brings in, not the sign-up
bonus it pays per host, because a bonus is also paid to people who would have joined anyway. The range straddles the
$1,000 benchmark, so six cities can't settle which channel is cheaper. The brief says so, and recommends a randomized
city-pair test for the next round rather than "scale". The same reasoning answers "will small cities do the same?":
this data covers large, marketing-chosen cities only, so the agent answers with a break-even lift and a test design,
never an extrapolated number.

## Evidence: statistical conformance (1,000 simulated datasets per test)

| Test | Synthetic control | Scaled DiD | Threshold |
|---|---|---|---|
| 95% CI coverage of the true effect | 0.959 | 0.959 | 0.92-0.98 |
| Bias / SE | 0.030 | 0.063 | ≤ 0.10 |
| False-positive rate when the true effect is 0 | 0.045 | 0.041 | ≤ 0.075 |
| Pre-trend check or placebo-in-time: false alarm on clean events | 0.048 | 0.052 | ≤ 0.10 |
| Flags events placed in already-growing cities | 0.925 | 0.966 | ≥ 0.80 |

The thresholds are the same ones the seller pack must pass, locked in [`conformance.py`](src/ceh/harness/conformance.py).
The suite runs the registered estimators and checks, the same code the agent's tools run, and a pass certifies that
exact code by hash. No LLM is involved: `uv run ceh conform --sims 1000`. On average over simulated datasets the naive
after-vs-before change is **+30.1%** against a true effect of **+11.0%**.

**What it doesn't catch, stated up front.** Smaller targeting slips past the checks and still biases the estimate
(synthetic control, 300 datasets each):

| Extra weekly growth of event cities before the events | Flagged | Mean bias |
|---|---|---|
| 0.2% per week | 18% | +42% |
| 0.4% per week | 60% | +93% |
| 0.6% per week | 93% | +148% |
| 1.0% per week | 100% | +264% |

So a clean pre-trend is weak evidence. The owner must confirm the cities weren't chosen on trend, and the better answer
is a randomized city-pair test next round (roadmap #1).

## Quickstart

```bash
uv sync
uv run pytest -q                                   # 56 tests: gates (both packs), certification, guard modes, stats, trace UI
uv run python scripts/demo_events.py               # scripted marketplace lifecycle, no LLM
uv run ceh conform --sims 1000                     # statistical acceptance tests, both packs; certifies the components
uv run ceh simulate --pack marketplace             # register a sealed synthetic city-week dataset (~/.ceh)
export CEH_BRIEF_THEME=airbnb                      # coral brief theme (colours and type only, never content)
uv run streamlit run src/ceh/ui/app.py             # read-only trace UI
claude                                             # open Claude Code here; approve the `ceh` MCP server
> Marketing ran brand events in six big cities this year. Did they bring in new hosts?
```

In a second terminal, as the owner: `uv run ceh approve <plan_id>`, `uv run ceh confirm-health <plan_id>`,
`uv run ceh decide <plan_id> --decision iterate --rationale "..."`.

Other scenarios: `uv run ceh simulate --pack marketplace --scenario targeted_growth | slow_activation | null_events`.

## Methods (implemented and tested here)

- **Synthetic control** (Abadie, Diamond & Hainmueller), written from scratch: simplex weights fitted on up to a year
  of history before the announcement window, donors restricted to cities of the same regulation regime, series scaled
  to each event city's level.
- **Scaled difference-in-differences** on the same plan, as a pre-registered cross-check.
- **Inference:** permutation over cities without an event, drawn within each regulation regime, with placebo sets
  re-fitted without each other (leave-set-out). Pooled ratio-of-sums statistic; intervals by test inversion; minimum
  detectable effect from the placebo spread.
- **Windows:** per city, 6 weeks of response plus 2 × that city's compliance lag; a 2-week announcement window is
  excluded.
- **Checks:** pre-event fit against placebo fit, placebo-based pre-trend slope test, window maturity, event support.
- **Refutations:** placebo in time, negative-control metric (international guest searches), leave-one-out comparison
  city. **Guardrail:** non-inferiority margin on first booking within 60 days.
- **Governance practices** from *Trustworthy Online Controlled Experiments* (Kohavi, Tang & Xu): pre-registration,
  guardrails, no peeking, decisions recorded against a locked plan.

## Two packs, one core

| | Seller AI tools (`gtm`) | Marketplace events (`marketplace`) |
|---|---|---|
| Question | Do AI tools help sellers, and are they worth the cost? | Do brand events bring in new hosts, and are they worth the cost? |
| Assignment | Access rolled out to teams in waves | A few cities chosen by marketing |
| Design | Staggered DiD (Callaway & Sant'Anna), per-adopter Wald ratio | Synthetic control + scaled DiD, permutation inference |
| Primary | Qualified pipeline (bookings once mature) | New activated hosts (window from each city's lag) |
| Business case | Gross profit per $1 of tool cost | Cost per extra host vs. a like-for-like benchmark |

A pack is a dataset contract ([`pack.yaml`](src/ceh/packs/marketplace/pack.yaml)), a metric catalog, its designs and a
simulator. Adding the marketplace pack left every seller result and every existing plan hash unchanged; a locked test
checks the hashes. Run the seller pack with `uv run ceh simulate --scenario rollout_waves` and
`scripts/demo_e2e.py`.

## Limitations (v0)

- Synthetic data. The simulator is built to make the traps realistic, but it is still a model of reality.
- **Six event cities give wide intervals.** The design detects lifts of about 8% or more; a real smaller effect can
  come out not significant, and the cost range can straddle the benchmark. The brief says "test", not "scale", when it does.
- **The pre-trend check is weak evidence** (see the sensitivity table). "Cities not chosen on trend" is an assumption
  the owner must confirm.
- No spillover modelling: national press or hosts registering across city lines would bias the comparison. "No
  spillover" is an owner-confirmed assumption.
- The estimate covers large cities that marketing chose; it does not say what an event would do in a small city.
- Local enforcement relies on the analyst agent having no shell (hook-enforced mode), plus TTY sign-offs, hash binding
  and a hash-chained ledger. That is sound for a demo, not security. In production, sign-offs belong behind SSO and
  data behind warehouse roles.

## Roadmap

1. **Randomized city-pair test:** pair similar cities by size and regulation regime and pick the event city by coin
   flip, sized from the minimum detectable effect. It removes the "not chosen on trend" assumption and answers the
   small-city question with data.
2. **End-to-end A/B testing agent:** for changes not launched yet, the agent designs, monitors and reads out the
   experiment: metrics and randomization unit; power with variance reduction (CUPED, CUPAC, stratification); sanity
   checks (sample ratio, A/A); network effects between guests and hosts via cluster or switchback designs; novelty and
   learning effects tracked over exposure time; long-term holdouts; then a readout and a recorded decision.
3. **Uplift-targeted host incentives:** randomize the sign-up bonus among prospective hosts, learn where it changes
   behaviour, offer it there, and keep a permanent holdout. Evaluated on cost per extra host under each targeting policy.
4. **Longer-run value:** bookings and retention of event-recruited hosts over 6 to 12 months; spillover check on
   neighbouring cities.
5. **Applications as a validated early read:** a surrogate for new hosts that reads in weeks, calibrated against
   activations and frozen by hash in the plan.
6. **Agent evaluation:** plain Claude vs. the harness on the same scenarios, with scripted stakeholder pressure (early
   read, switch to brand searches, slice by city until something is significant, call a flagged result decision-grade),
   scored on a rubric committed before the runs.

See [docs/DESIGN.md](docs/DESIGN.md) for the architecture decisions and [docs/BUILD_LOG.md](docs/BUILD_LOG.md) for how
it was built with Claude Code.

## References

The architecture draws on these public resources:

1. **Breaking the ML lifecycle into abstract components:** Databricks, *MLOps end-to-end pipeline* demo.
   <https://notebooks.databricks.com/demos/mlops-end2end/index.html>
2. **Component-based architecture:** Mendix, *What is component-based architecture?*
   <https://www.mendix.com/blog/what-is-component-based-architecture/>
3. **Harnesses for long-running agents** over both config-driven and component-driven action spaces: Anthropic,
   *Effective harnesses for long-running agents.* <https://www.anthropic.com/research/effective-harnesses-for-long-running-agents>
4. **Experimentation practice:** Kohavi, Tang and Xu, *Trustworthy Online Controlled Experiments* (2020).
5. **Synthetic control:** Abadie, Diamond and Hainmueller, "Synthetic Control Methods for Comparative Case Studies",
   *Journal of the American Statistical Association* (2010); Abadie, "Using Synthetic Controls: Feasibility, Data
   Requirements, and Methodological Aspects", *Journal of Economic Literature* (2021).
6. **Staggered difference-in-differences** (seller pack): Callaway and Sant'Anna, "Difference-in-Differences with
   multiple time periods", *Journal of Econometrics* (2021).

## Disclaimer

This is an independently developed personal project based on publicly available resources and original
experimentation. It contains no proprietary code, data, or confidential materials from any current or former
employer, and it is not affiliated with or endorsed by any company. Brief colour themes are cosmetic. All data in this
repository is synthetic.
