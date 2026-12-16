# Design notes and decisions

## Problem

Measuring the impact of AI tools on sellers is a causal question asked in a setting full of traps:
voluntary adoption by stronger sellers, AI-inflated activity metrics, lagged bookings, and rollouts that
leadership targets at teams already doing well. A general-purpose coding agent can run the right
estimator, but it can also run the wrong one, compare the wrong groups, or give a stakeholder an early read.
Prompts alone don't prevent that.

## Principle: the architecture is the guardrail

Drawn from MLOps lifecycle practice and component-based architecture (see the README references). The lifecycle
is broken into abstract components with contracts the agent cannot modify, while the implementations behind those contracts are configurable.
Here the same split applies to inference:

- **Locked harness** (`src/ceh/harness/`): what a valid measurement is. Plan schema, policy rules, the
  design catalog (assumptions, required checks and refutations), lifecycle gates, the ledger, the data
  gateway and conformance thresholds.
- **Configurable components** (`src/ceh/components/`): how numbers are computed. Estimators, checks,
  refuters. They are trusted only if the conformance suite passes.
- **Human-only actions** (`ceh` CLI): approve, confirm health, override, decide. They are not exposed to
  the agent at all.

## Decisions

**D1. Method follows assignment, not preference.** `recommend_design` is a deterministic table from "how was
access assigned" to a design. Phased rollout by team leads to a staggered DiD; voluntary opt-in for everyone at
once leads to an observational design flagged as weakest, plus a recommendation to randomize next time.
The agent never chooses "adopters vs non-adopters".

**D2. Estimand = effect of access (ITT) first, per-adopter second.** Access is what leadership controls and
what was rolled out. The per-adopter effect is ITT divided by the effect of access on adoption. It answers the
CEO's literal question ("sellers who use it") under an exclusion assumption the owner must confirm.

**D3. Metric tiers are policy.** Business (bookings), surrogate (pipeline), activity, quality, control. Only
business or surrogate can be primary. Bookings carry a 2-quarter maturity lag, enforced by a health check.

**D4. Callaway-Sant'Anna written from scratch, with a cluster bootstrap over manager teams.** It avoids the
already-treated-as-control bias of pooled two-way fixed effects. Writing it by hand kept the dependency surface
small and made the conformance tests meaningful.

**D5. Pre-trend testing on group-time cells.** The first version tested leads aggregated by event time, and
conformance showed it missed a targeted rollout about half the time: aggregation mixes trending and
non-trending cohorts. The current version uses a joint F-approximated Wald test over pre-period cells plus
per-wave slope tests (Bonferroni). Measured: 98.4% detection, 5.4% false alarm.

**D6. Blinding at the data layer.** In an IDE agent, locking a "report" tool doesn't stop the agent from
computing effects from raw data with pandas. Data and planted truth are sealed outside the workspace (`~/.ceh`).
Only the service reads them; the hook and permissions deny the agent's reads; `describe_dataset` returns
structure and uptake only.

**D7. Sign-offs bind to hashes.** Approval binds to the plan hash, and any edit clears it. The report records plan
hash, data hash and the ledger excerpt. The ledger is hash-chained, so tampering fails `ceh ledger --verify`.

**D8. No shell for the analyst.** The independent review showed that an agent with a shell can forge a
sign-off or read the planted truth with one line of Python, because it runs as the same OS user as the
owner. No in-process check can stop that, so the fix is structural: in **analyst mode** (the default, set
only by the human through `ceh mode`, stored where the agent cannot write) the hook allows no code
execution, no file writes except `notes/`, and no reads outside the project. The agent's only capability
is the MCP tools. **Developer mode** lets the agent improve components but is not used to produce results.
Production would put sign-offs behind SSO in a web workbench and data behind warehouse roles.

**D10. Components are certified by hash.** `ceh conform` runs the *registered* estimator and checks, the same
code the MCP server runs. Only when every locked threshold passes does it write a certificate bound to the
hash of `src/ceh/components/`. The service refuses to run checks, estimates or refutations if the code changed
since. This makes "the agent may change *how*, but only if it still passes" enforceable.

**D11. Sign-offs are re-verified at every gate.** Approval, health confirmation and overrides each carry
the plan hash they were signed for. Every later stage re-checks them against the current plan.

**D12. Forking paths are visible.** Each report lists every other plan drafted on the same dataset, and the
approval prompt warns about them. Starting a fresh plan to shop for a better result leaves a trail.

**D13. Pre-trend tests are weak evidence, and we say so.** The check catches large targeted rollouts
(about 98%), but small violations that still bias the estimate are often missed (see the sensitivity table in
`docs/conformance.md`). That's why `rollout_not_targeted` is an owner-confirmed assumption. HonestDiD-style
sensitivity bounds are the next methodological step.

**D9. Flagged reports stop selling.** When a check is overridden or a refutation fails, the report leads with
NOT DECISION-GRADE and suppresses ROI and naive-vs-causal ratios, so a biased number can't become a business case.

**D14. Two audiences, one source of numbers.** The data scientist reviews the trace (plan, checks, assumptions, ledger) in the terminal and the technical report, and signs off there. The VP gets a one-page executive brief (self-contained HTML: answer, recommendation, causal vs. naive-comparison number and the pre-existing gap that explains the difference, effect over time, segments, ROI, guardrails). Both are rendered by the platform from stored results through one shared `assess()` gate, and the brief's recommendation is a deterministic rule, not LLM text. The owner's decision re-renders the brief. A flagged analysis gets a do-not-use banner and no recommendation, ROI or per-user figure (locked test). The brief is plain HTML on purpose: it can be emailed, and later embedded in a Streamlit in Snowflake workbench without change.

## What's deliberately out of v0
An interactive web workbench (the static executive brief ships; the Streamlit owner workbench and chat are next), a prospective cluster-RCT design, encouragement IV, observational designs, a spillover model,
the agent-vs-native evaluation and the `add-component` loop. All are listed in the README roadmap.
