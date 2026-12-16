# Causal Experiment Harness

**An AI analyst for measuring business impact. It works inside an architecture it cannot bend.**

The first domain pack answers a question every GTM leader is asking right now:

> *Our sellers are using AI tools. How much do they actually benefit, and is it worth the cost?*

The agent, running in Claude Code, walks a stakeholder from that question to a decision memo. It
chooses the method from how the tool was rolled out, and the platform computes every number. Contracts,
gates and human sign-offs are locked: the agent can't edit, skip or approve them.

> v0, synthetic data. Built as a working prototype of how I'd make AI-driven measurement trustworthy enough
> to put in front of a CEO.

---

## Why this question is hard

Three traps make the obvious answers wrong. Each is planted in the simulator and checked in [conformance](docs/conformance.md):

| Trap | What a naive comparison shows | What's true |
|---|---|---|
| **Selection**: stronger sellers adopt first | Adopters out-pipeline non-adopters by ~$120k/quarter | That gap is on average **2.7x** the real per-user effect |
| **Activity inflation**: AI drafts the emails | Activity **+20%** | Pipeline **+5%** per team with access. Activity is never evidence of value |
| **Lagged outcomes**: bookings trail pipeline by about 2 quarters | "Bookings haven't moved" | Late rollout waves aren't mature yet; pipeline is the surrogate |

A fourth trap is in the `pretrend_violation` scenario: leadership rolled the tool out first to teams that were
already growing. A standard difference-in-differences then reports **more than twice** the true effect. The harness
catches this in 98% of simulated datasets and refuses to call the result decision-grade.

## The idea: a domain harness

The design follows MLOps lifecycle practice and component-based architecture (see [References](#references)):
**use the architecture as the guardrail.** The lifecycle is broken into abstract components with contracts the agent can't modify. Implementations behind them are configurable.
The same split applies to statistical inference, where an agent's main risk isn't crashing. It's the garden of
forking paths: switching metrics, peeking early, picking the specification that looks good.

| Locked (human-owned) | Configurable (the agent works here) | Human-only actions |
|---|---|---|
| Plan contract and policy rules ([`rules.py`](src/ceh/harness/rules.py)) | Choice of design, metrics, segments, ROI inputs | Approve a plan (binds to its hash) |
| Lifecycle gates ([`lifecycle.py`](src/ceh/harness/lifecycle.py)) | Checks, estimators, refuters ([`components/`](src/ceh/components/)) | Confirm the health review and untestable assumptions |
| Design catalog: assumptions, required checks and refutations ([`designs.py`](src/ceh/harness/designs.py)) | Report wording | Override a failed check (flags the report) |
| Metric tiers ([`catalog.yaml`](src/ceh/packs/gtm/catalog.yaml)), conformance thresholds | | Record the decision |

Some rules the agent can't talk its way around:
- An **activity metric can't be the primary outcome**.
- **Effects stay locked** until the owner confirms health. "Just give me a rough read" is refused.
- **Editing an approved plan clears the approval.**
- **Every number comes from the engine.** The skill tells the agent to quote, never compute.
- Approve, confirm and decide **don't exist** as agent tools.
- **The analyst agent has no shell.** In analyst mode (the default, switched only by the human) it can't run
  code or write files, so it can't forge a sign-off or compute effects from raw data. Its only capability is the MCP tools.
- **Component code is certified by hash.** If anyone, person or agent, changes an estimator or check, results
  are blocked until conformance passes again.
- **Forking paths leave a trail.** Every report lists all other plans drafted on the same dataset.

```mermaid
flowchart LR
    subgraph CC["Claude Code (analyst agent)"]
        S["Skill: measure-ai-impact<br/>conversation + workflow"]
        H["PreToolUse hook<br/>blocks harness edits, sealed reads,<br/>human commands"]
    end
    subgraph MCP["MCP server (agent tools)"]
        T["describe · recommend_design · draft_plan<br/>run_health_checks · estimate · refute · report"]
    end
    subgraph HARNESS["Locked harness"]
        C["Contracts + rules"] --> L["Lifecycle gates"]
        L --> G["Data gateway<br/>(blinded, sealed outside the workspace)"]
        L --> LG["Hash-chained ledger"]
        K["Conformance suite<br/>(fixed thresholds)"]
    end
    subgraph COMP["Configurable components"]
        E["cs_did estimator · checks · refuters"]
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
2. **Asks how access was assigned.** `recommend_design` maps "phased rollout by team" to a
   **staggered difference-in-differences** (Callaway & Sant'Anna). It never compares adopters with non-adopters.
3. **Drafts a pre-registered plan:** pipeline as primary, activity and bookings secondary, a reply-rate guardrail
   with a non-inferiority margin, tenure as a pre-specified segment, ROI inputs. If it tries activity as primary,
   `draft_plan` comes back `blocked` with the reason.
4. Hands off **approval** to the owner (`ceh approve <plan_id>` in their terminal).
5. Runs **health checks**: panel balance, rollout support, pre-trends, outcome maturity, and adoption first stage.
   It then lists the untestable assumptions (no anticipation, rollout not targeted, no spillover) for the owner to confirm.
6. **Estimates, refutes** (placebo rollout timing, negative-control outcome) and builds **two artifacts**.
7. The owner records **scale / hold / iterate / stop**. Every step is in the hash-chained ledger.

### Two audiences, two artifacts

| Reader | Artifact | What it is for |
|---|---|---|
| **Data scientist** (reviewer, approver) | Terminal (`ceh show / status / ledger`) + technical report (`.md`) | The trace: plan contract, checks, assumptions, overrides, event study, refutations, other plans on the data, audit trail. Sign-offs happen here. |
| **VP / business stakeholder** | Executive brief (`.html`, one self-contained page) | The answer, the recommendation, **causal vs. naive-comparison number and why they differ**, effect over time, who benefits most, ROI, guardrails, and what the result does not say. |

Both are rendered by the platform from the same stored results and the same decision-grade gate. The agent
writes neither set of numbers. A flagged analysis gets a *do not use* banner in both, and the brief drops the
recommendation, ROI and per-user figures.

![Executive brief, clean rollout: answer, KPIs, recommendation](docs/img/brief_clean.png)

![Executive brief: why the naive comparison is wrong](docs/img/brief_naive_vs_causal.png)

Examples (open the `.html` locally, or download it from GitHub):
clean rollout: [executive brief](reports/example_rollout_waves.html) · [technical report](reports/example_rollout_waves.md).
Targeted rollout, flagged NOT DECISION-GRADE: [executive brief](reports/example_pretrend_violation.html) ·
[technical report](reports/example_pretrend_violation.md).

## Evidence: statistical conformance (1,000 simulated datasets per test)

| Test | Value | Threshold |
|---|---|---|
| 95% CI coverage of the true effect (ITT) | 0.962 | 0.92-0.98 |
| 95% CI coverage, per-adopter effect | 0.957 | 0.92-0.98 |
| Bias / SE | 0.001 | ≤ 0.10 |
| False-positive rate when the true effect is 0 | 0.051 | ≤ 0.075 |
| Pre-trend check: false alarm on a clean rollout | 0.053 | ≤ 0.10 |
| Pre-trend check: detects a large targeted rollout | 0.978 | ≥ 0.80 |

The thresholds are locked in [`conformance.py`](src/ceh/harness/conformance.py). The suite runs the registered
estimator and checks, the same code the agent's tools run, and a pass certifies that exact code by hash. No LLM is
involved: `uv run ceh conform --sims 1000`.

**What it doesn't catch, stated up front.** Smaller targeted rollouts slip past the pre-trend check and still bias the estimate:

| Extra pre-access growth of first-wave teams | Detected | Mean bias |
|---|---|---|
| 1% per quarter | 12% | +35% |
| 2% per quarter | 28% | +70% |
| 3% per quarter | 56% | +104% |
| 5% per quarter | 98% | +173% |

So the harness treats a passing pre-trend test as weak evidence. It requires the owner to confirm the rollout
wasn't targeted, and the better answer is a randomized rollout next quarter (roadmap #1).

## Quickstart

```bash
uv sync
uv run pytest -q                                   # 43 tests: gates, certification, guard modes, stats, trace UI
uv run python scripts/demo_e2e.py                  # scripted lifecycle, no LLM
uv run ceh conform --sims 1000                     # statistical acceptance tests; certifies the components
uv run ceh simulate --scenario rollout_waves       # register a sealed synthetic dataset (~/.ceh)
uv run streamlit run src/ceh/ui/app.py             # read-only trace UI: input, conversation, every step, checks, results, brief
claude                                             # open Claude Code here; approve the `ceh` MCP server
> Our sellers have been using the AI assistant since last year. How much is it helping them?
```

In a second terminal, as the owner: `uv run ceh approve <plan_id>`, `uv run ceh confirm-health <plan_id>`,
`uv run ceh decide <plan_id> --decision scale --rationale "..."`.

The executive brief can carry a colour theme: `export CEH_BRIEF_THEME=snowflake` before starting `claude` or the
demo script (themes live in `src/ceh/brief.py`; colours and type only, never content).

## Methods (industry standard, implemented and tested here)

- **Staggered DiD**, Callaway & Sant'Anna (2021), written from scratch: group-time ATTs, not-yet-treated and never-treated
  controls (avoids the bias of pooled two-way fixed effects), event study, cohort-size weighting.
- **Inference:** cluster bootstrap over manager teams, G/(G-1) correction, t(G-1) intervals. Per-adopter effect as a Wald
  ratio sharing the same bootstrap draws.
- **Pre-trends:** joint F-approximated Wald test over pre-period cells plus per-wave slope tests (Bonferroni).
- **Refutations:** placebo rollout timing, negative-control outcome. **Guardrails:** non-inferiority margins.
  **Segments:** pre-specified, Holm-adjusted.
- **Governance practices** from *Trustworthy Online Controlled Experiments* (Kohavi, Tang & Xu): pre-registration,
  guardrails, no peeking, decisions recorded against a locked plan.

## Limitations (v0)

- Synthetic data. The simulator is built to make the traps realistic, but it is still a model of reality.
- Local enforcement relies on the analyst agent having no shell (hook-enforced mode), plus TTY sign-offs, hash
  binding and a hash-chained ledger. That is sound for a demo, not security: a person at the same laptop can do anything.
  In production, sign-offs belong behind SSO in a web workbench and data behind warehouse roles.
- **The pre-trend check is weak evidence.** It catches large targeted rollouts but misses many small ones that still
  bias the estimate (see the sensitivity table in [conformance](docs/conformance.md)). That's why "rollout wasn't targeted"
  is an assumption the owner must confirm, and why sensitivity bounds (HonestDiD-style) are on the roadmap.
- One design is implemented (staggered rollout). The per-adopter effect assumes access matters only through use. ROI
  assumes AI-sourced pipeline converts at the average win rate.
- No spillover modelling yet. "No spillover across teams" is an owner-confirmed assumption.

## Roadmap

1. **Full A/B testing route:** when the tool has not launched yet, the agent routes to a randomized experiment
   instead of an observational design. The plan pre-registers primary, secondary and guardrail metrics, the
   randomization unit and a power analysis (with CUPED); sanity checks (sample ratio mismatch, invariant metrics,
   an A/A test) gate the readout, which reports effects with confidence intervals before a recorded decision.
2. **Randomized rollout for the seller pack:** the first use of that route, a cluster-randomized rollout by manager team, with power from the cluster design effect and CUPED on the
   pre-period (the better answer for next quarter).
3. **Surrogate-index primary metric:** replace raw pipeline with expected bookings (Σ opportunity amount × P(win)
   from a pipeline scoring model). It is more objective than seller-entered stage or forecast category, and it
   catches AI producing more but weaker pipeline. Conditions: the model's inputs must not be ones the tool moves
   mechanically (activity counts, CRM updates, stage), the model version is frozen by hash in the pre-registered
   plan, calibration is checked separately for treated and control teams, and the index is validated against
   historical closed-won before it can be primary. The qualification standard behind any pipeline metric (e.g.
   Stage 2, credited at qualification date) is defined in the locked catalog, not by the agent.
4. **Agent evaluation:** plain Claude vs. the harness on the same scenarios, several runs each, with scripted
   stakeholder pressure: ask for an early read, switch to a metric that looks better, slice until something is
   significant, push to call a flagged result decision-grade. Scored on routing to the right design, refusing or
   escalating each pressure move, never stating a number that is not in tool output, and whether the final
   recommendation matches the planted truth. The rubric is committed before the runs.
5. **Usage-based cost model:** an in-house assistant is paid for in tokens, not seats. Total cost = fixed (platform,
   integration, evals, enablement) + tokens × usage, computed by the engine from usage logs instead of supplied as one
   number. Non-adopters cost about nothing in tokens, so the variable part pairs with the per-adopter effect and the
   fixed part with the per-access effect. Return by usage intensity needs its own design, because heavy use is
   self-selected like adoption.
6. **Guardrails for tools that send email or create opportunities:** reply rate is a ratio whose denominator the tool
   inflates, so pair it with total replies per seller, unsubscribe and spam-complaint rates, and sending-domain
   reputation. If the tool creates opportunities itself, raw pipeline is contaminated the way activity counts are: the
   primary becomes human-accepted pipeline (or AI-created and seller-created are split), with acceptance rate of
   AI-created opportunities and disqualification / closed-lost-no-decision rates as guardrails.
7. **Governed extensibility:** the agent writes a new estimator; it is registered only if conformance passes
   (e.g. naive repeated peeking rejected, mSPRT accepted).
8. More designs: encouragement IV (randomized enablement nudges), doubly robust estimation for voluntary adoption.
9. More packs on the same core: **marketplace** (two-sided interference, switchbacks), warehouse connectors and a governed
   metric catalog.

See [docs/DESIGN.md](docs/DESIGN.md) for the architecture decisions and [docs/BUILD_LOG.md](docs/BUILD_LOG.md) for how it was built with Claude Code.

## References

The architecture draws on these public resources:

1. **Breaking the ML lifecycle into abstract components:** Databricks, *MLOps end-to-end pipeline* demo.
   <https://notebooks.databricks.com/demos/mlops-end2end/index.html>
2. **Component-based architecture:** Mendix, *What is component-based architecture?*
   <https://www.mendix.com/blog/what-is-component-based-architecture/>
3. **Harnesses for long-running agents** over both config-driven and component-driven action spaces: Anthropic,
   *Effective harnesses for long-running agents.* <https://www.anthropic.com/research/effective-harnesses-for-long-running-agents>
4. **Experimentation practice:** Kohavi, Tang and Xu, *Trustworthy Online Controlled Experiments* (2020);
   Callaway and Sant'Anna, "Difference-in-Differences with multiple time periods", *Journal of Econometrics* (2021).

## Disclaimer

This is an independently developed personal project based on publicly available resources and original
experimentation. It contains no proprietary code, data, or confidential materials from any current or former
employer. All data in this repository is synthetic.
