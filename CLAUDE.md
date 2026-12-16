# Causal Experiment Harness: notes for Claude Code

This repo is a **domain harness**: the architecture governs what an AI agent may do when it
measures the impact of GTM initiatives (first pack: "how much do sellers benefit from AI tools?").

## Modes (set by the human with `uv run ceh mode <mode>`; a PreToolUse hook enforces them)

**analyst (default).** Use the `measure-ai-impact` skill and the `ceh` MCP tools. There is no code execution
and no file writes except `notes/`. Never compute effects yourself. Human sign-offs (`approve`, `confirm-health`,
`override`, `decide`) are done by the user in their terminal: tell them the exact command.

**developer.** You may improve *components* in `src/ceh/components/`, tests, scripts and docs, and run Python.
Component changes invalidate the conformance certificate: the user re-runs `uv run ceh conform` and
results are blocked until every locked threshold passes again.

**maintainer.** Contract changes the human asked for: the locked harness may be edited too.

In every mode the sealed data (`~/.ceh`) and the human-only commands are blocked.

| Locked (human-owned) | Configurable |
|---|---|
| `src/ceh/harness/`: contracts, rules, lifecycle, designs, ledger, service, conformance thresholds | `src/ceh/components/` (certified by hash) |
| `src/ceh/packs/gtm/catalog.yaml` metric tiers | `src/ceh/report.py`, `scripts/` |
| `.claude/`, `.mcp.json`, this file | tests outside `tests/locked/` |

## Commands
- `uv run pytest -q`: unit, gate and guard tests
- `uv run ceh conform --sims 1000`: statistical conformance; certifies the component code
- `uv run python scripts/demo_e2e.py`: scripted end-to-end run without an LLM
- `uv run ceh simulate --scenario rollout_waves|pretrend_violation`: human/admin: register a dataset

## Engineering rules
- The engine computes; the LLM quotes. No numbers in prose that are not in tool output.
- New statistical code ships with a conformance or simulation test against planted truth.
