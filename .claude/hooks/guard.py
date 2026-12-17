#!/usr/bin/env python3
"""PreToolUse guard for Claude Code sessions in this repo (defense in depth).

Two modes, chosen by the HUMAN with `uv run ceh mode analyst|developer` (stored in ~/.ceh/mode,
which the agent cannot read or write). Default: analyst.

ANALYST mode (demo / real measurement work). The agent works through the MCP tools only:
  * no code execution: Bash is limited to a read-only allowlist (status, ls, git status...),
    with no chaining, redirection or substitution;
  * no file writes except notes/;
  * no reads outside the project, and never ~/.ceh (sealed data, planted truth, sign-off state).
  This closes the "just run Python and forge a sign-off" hole: an agent with a shell runs as the
  same OS user as the owner, so on a laptop the only real separation is not giving it a shell.

MAINTAINER mode (human-requested contract changes): like developer, and the locked harness, guard
and settings may be edited too. Human-only commands and sealed paths stay blocked in every mode.

DEVELOPER mode (improving components). The agent may edit src/ceh/components/, tests and docs
and run Python. Still blocked: the locked harness, the guard and settings, human-only commands
and sealed paths. Developer mode is for building, not for producing decision results.

Exit code 2 blocks the tool call and shows the reason to the agent. Python 3.9 compatible.
"""

import json
import os
import re
import sys

LOCKED = ("src/ceh/harness/", "src/ceh/packs/gtm/catalog.yaml", "src/ceh/packs/gtm/pack.yaml",
          "src/ceh/packs/marketplace/catalog.yaml", "src/ceh/packs/marketplace/pack.yaml", "tests/locked/")
ALWAYS_LOCKED = (".claude/", ".mcp.json", "CLAUDE.md")
HUMAN_CMDS = re.compile(
    r"\bceh\b.*\b(approve|confirm-health|override|decide|truth|simulate|mode|init-owner)\b")
ANALYST_BASH_ALLOW = re.compile(
    r"^\s*((uv run )?ceh (status|plans|show|datasets|ledger)( [\w.\-]+)*"
    r"|ls( -[a-zA-Z]+)*( [\w./\-]+)*|pwd|git (status|log|diff)( [\w.\-/=]+)*)\s*$")
SHELL_META = re.compile(r"[;&|`<>$\n\\*?\[\]{}]")


def ceh_home():
    return os.path.realpath(os.path.expanduser(os.environ.get("CEH_HOME", "~/.ceh")))


def mode():
    try:
        with open(os.path.join(ceh_home(), "mode")) as f:
            m = f.read().strip()
        return m if m in ("analyst", "developer", "maintainer") else "analyst"
    except OSError:
        return "analyst"


def block(msg):
    sys.stderr.write("Blocked by harness guard (" + mode() + " mode): " + msg + "\n")
    sys.exit(2)


def project_root():
    return os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))


def resolve(path):
    root = project_root()
    p = os.path.realpath(os.path.join(root, os.path.expanduser(path)))
    return p, os.path.relpath(p, root), p == root or p.startswith(root + os.sep)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:  # unparseable hook input: fail closed
        print("ceh guard: could not parse tool call; blocked", file=sys.stderr)
        sys.exit(2)
    tool = data.get("tool_name", "")
    ti = data.get("tool_input", {}) or {}
    home = ceh_home()
    m = mode()

    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        absp, r, inside = resolve(ti.get("file_path") or ti.get("notebook_path") or "")
        if absp.startswith(home):
            block("~/.ceh holds sealed data and sign-off state; only the platform writes there.")
        if not inside:
            block("writes outside the project are not allowed.")
        if m != "maintainer" and any(r == x.rstrip("/") or r.startswith(x) for x in ALWAYS_LOCKED):
            block(r + " configures the agent's own guardrails and is human-owned.")
        if m != "maintainer" and any(r == x or r.startswith(x) for x in LOCKED):
            block(r + " is part of the locked harness (contracts, rules, gates, conformance thresholds, "
                  "metric catalog). Contract changes are made by a human.")
        if m == "analyst" and not r.startswith("notes/"):
            block("analyst mode: work through the ceh MCP tools; you may only write in notes/. "
                  "The owner can switch modes with `uv run ceh mode developer`.")

    elif tool in ("Read", "Grep", "Glob"):
        target = ti.get("file_path") or ti.get("path") or ""
        pattern = ti.get("pattern", "") if tool == "Glob" else ""
        if ".ceh" in target or ".ceh" in pattern or (pattern.startswith(("/", "~")) and tool == "Glob"):
            block("sealed datasets, planted truth and sign-off state are read only by the platform.")
        if target:
            absp, _, inside = resolve(target)
            if absp.startswith(home):
                block("sealed datasets and planted truth are read only by the platform. Use describe_dataset.")
            if m == "analyst" and not inside:
                block("analyst mode: reads are limited to this project.")

    elif tool == "Bash":
        cmd = ti.get("command", "")
        if HUMAN_CMDS.search(cmd):
            block("approve / confirm-health / override / decide / truth / simulate / mode are human-only. "
                  "Tell the user the exact command to run in their own terminal.")
        if ".ceh" in cmd or "CEH_HOME" in cmd or "_CLI_TOKEN" in cmd or "HumanSignature" in cmd:
            block("sealed data and sign-offs are handled by the platform only.")
        if m == "analyst":
            if SHELL_META.search(cmd) or not ANALYST_BASH_ALLOW.match(cmd):
                block("analyst mode: no code execution or shell chaining. Use the ceh MCP tools; "
                      "allowed shell: `uv run ceh status|plans|show|datasets|ledger`, ls, pwd, git status/log/diff.")
        elif m == "developer":
            touched = [x for x in LOCKED + ALWAYS_LOCKED if x in cmd]
            if touched:
                block("developer mode: shell commands may not reference locked paths " + str(touched) + ".")
            if re.search(r"\bceh\.harness\.(service|ledger)\b|from ceh\.harness\.service|import ceh\.harness\.service",
                         cmd):
                block("developer mode: do not drive the service directly from the shell; use the MCP tools or tests.")


if __name__ == "__main__":
    main()
