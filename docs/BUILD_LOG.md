# Build log

Built with Claude Code (Opus 5.5) in one overnight session on Dec 13–14, 2026, after a scoping session
that set the problem, the scope and the domain-harness principle. About 2,500 lines including tests.

## Human decisions (scoping)
- Lead with the GTM question "how much do sellers benefit from AI tools", then generalize.
- Use a domain-harness pattern drawn from MLOps lifecycle practice and component-based architecture: locked contracts,
  configurable components, human gates.
- Start from industry-standard methods; ship a thin slice end to end rather than broad and half-done.

## What the conformance suite caught during the build
The statistical acceptance tests found problems that ordinary unit tests would have missed:

| # | Symptom | Cause | Fix |
|---|---|---|---|
| 1 | Pre-trend check detected a targeted rollout only ~50% of the time | Leads averaged by event time mix trending and non-trending cohorts | Test pre-period group-time cells jointly + per-wave slope tests |
| 2 | Pre-trend false alarm 15% on clean data (nominal 5%) | 11-dimensional covariance estimated from 199 bootstrap draws | 499 draws, G/(G-1) correction, F approximation, Bonferroni across the two tests |
| 3 | Clean design only ~60% powered at 800 sellers | Realistic noise; the effect was diluted by ~50% adoption | Simulated 1,200 sellers and a 10% per-adopter lift; power reported honestly |
| 4 | Flagged report still showed an ROI | Report rendering ignored decision grade | Flagged reports suppress ROI and naive ratios (D9) |

Plus routine bugs: never-treated teams written as `inf` in the CSV, and a markdown table broken by a `|` in a label.

## Independent review (fresh agent, code only, no build context)
A second agent reviewed the repo read-only and verified each finding by running code. It confirmed the
DiD math, the bootstrap and the truth/estimand alignment, and found governance gaps I had missed:

| Severity | Finding | Resolution |
|---|---|---|
| High | Any Python the agent runs can forge a sign-off or print the planted truth | Analyst mode: no code execution or file writes; mode set only by the human (D8) |
| High | "Certified by conformance" was not enforced; components were writable | Hash-bound certificate; the service blocks results on mismatch (D10) |
| Medium | Approval hash binding was never re-checked | Re-verified at every gate (D11) |
| Medium | Pre-trend test misses small violations | Sensitivity table published; framed as weak evidence (D13) |
| Medium | Results could be shopped by starting new plans | Sibling plans listed in reports and at approval (D12) |
| Medium | ROI wrong when bookings was primary; guardrail failures didn't flag reports | Fixed; guardrail breach makes a report NOT DECISION-GRADE |
| Low | Seasonality wrap, naive-gap wording, revise_plan edge cases, mcp version pin, shared seeds in examples | Fixed |

## Verification at the end of the session
- `uv run pytest -q`: 25 passed (gates, certification, hash binding, guard modes, stats, end-to-end).
- `uv run ceh conform --sims 1000`: all 6 conformance tests pass ([results](conformance.md)).
- `scripts/demo_e2e.py`: full lifecycle on both scenarios; the violation scenario is blocked at health and flagged.
- MCP server probed over stdio: 14 agent tools, none of them human actions.
- Not yet run: a live Claude Code analyst session (to do when recording the demo).

## Session 2 (Dec 14): executive brief
- Requirement from the owner: two audiences. The data scientist reviews the trace and signs off in the terminal; the
  VP needs numbers, causal vs. naive and why they differ, and visuals, not the trace.
- Added `src/ceh/brief.py`: one self-contained HTML page rendered from stored results (inline SVG, no external
  assets). `build_report` now writes both the `.md` report and the `.html` brief; `decide` re-renders the brief.
- Added the "why" behind the naive gap: `naive_adopter_gap` now also reports the pre-access gap between eventual
  adopters and non-adopters in the same teams ($104k of the $127k naive-comparison gap in the seed-7 example).
- Factored the decision-grade rule into `report.assess()`, so the report and the brief cannot disagree.
- Visual review in a browser caught two rendering bugs (axis did not extend past the largest value, so a bar and
  CI were clipped) and one wording issue (flagged caption claimed a divergence that is not visible at that scale).
- Lint caught the guard hook failing open on unparseable input; it now fails closed (exit 2).
- Verification: 31 tests pass (new: brief quotes stored numbers, escapes plan text, re-renders on decision, locked
  test that a flagged brief has no recommendation/ROI/per-user figure). Ruff clean. `ceh conform --sims 1000`
  re-certified the changed components with identical results.
