"""Conversation layer for the trace UI: reads a Claude Code session transcript (JSONL) and links
the agent's reasoning and tool calls to the ledger steps they produced.

Read-only. The ledger stays the source of truth for *what* happened; the transcript adds *why*
(the agent's words before a call) and *how* (the exact tool input and output).

Claude Code writes one JSON object per line. The parts used here:
  {"type": "user" | "assistant", "timestamp": "...Z", "isSidechain": bool, "isMeta": bool,
   "message": {"role": ..., "content": str | [blocks]}}
  blocks: {"type": "text", "text"} · {"type": "thinking", "thinking"} ·
          {"type": "tool_use", "id", "name", "input"} ·
          {"type": "tool_result", "tool_use_id", "content": str | [{"type": "text", "text"}], "is_error"}
Anything else is skipped, so format additions do not break the page.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ceh.ui.trace import Step

MCP_PREFIX = "mcp__ceh__"
_NOISE_TAGS = re.compile(
    r"<(system-reminder|ide_opened_file|ide_selection|command-name|command-message|command-args|"
    r"local-command-stdout|local-command-stderr)>.*?</\1>", re.DOTALL)
_HOOK_BLOCK = re.compile(r"Blocked by harness guard \((\w+) mode\):\s*(.*)", re.DOTALL)
SAMPLE_MARKER = "ceh-sample-transcript"

# ledger action -> MCP tool that produces it
ACTION_TOOL = {
    "describe_dataset": "describe_dataset", "contract_violation": "draft_plan", "draft_plan": "draft_plan",
    "revise_plan": "revise_plan", "run_checks": "run_health_checks", "estimate": "estimate_effects",
    "refute": "run_refutations", "build_report": "build_report", "log_deviation": "log_deviation",
}
# gate_blocked payload "attempted" -> MCP tool
ATTEMPT_TOOL = {
    "estimate": "estimate_effects", "run_checks": "run_health_checks", "refute": "run_refutations",
    "report": "build_report", "get_results": "get_results", "plan_status": "plan_status",
    "revise_plan": "revise_plan", "describe_dataset": "describe_dataset", "log_deviation": "log_deviation",
}
_MATCH_WINDOW = timedelta(minutes=3)


@dataclass
class Turn:
    """One displayable event in the conversation."""

    kind: str  # user | agent | thinking | tool
    ts: str
    text: str = ""
    tool: str | None = None  # short name, e.g. draft_plan or Bash
    mcp: bool = False  # a ceh harness tool
    input: dict[str, Any] = field(default_factory=dict)
    output: Any = None
    is_error: bool = False
    blocked_by: str | None = None  # "contract" | "gate" | "guard"
    reason: str = ""
    tool_use_id: str | None = None

    @property
    def time(self) -> str:
        return self.ts[11:19] if len(self.ts) >= 19 else self.ts


def _parse_ts(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def _clean(text: str) -> str:
    return _NOISE_TAGS.sub("", text).strip()


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _maybe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def _classify(turn: Turn, text: str) -> None:
    """Set blocked_by / reason for harness blocks: contract rules, lifecycle gates, the hook guard."""
    m = _HOOK_BLOCK.search(text)
    if m:
        turn.blocked_by, turn.reason = "guard", m.group(2).strip()
        return
    out = turn.output
    if isinstance(out, dict) and out.get("blocked"):
        if out.get("kind") == "contract_violation":
            turn.blocked_by, turn.reason = "contract", " ".join(out.get("violations", []))
        else:
            turn.blocked_by, turn.reason = "gate", str(out.get("reason", ""))


def read_lines(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def is_sample(path: Path) -> bool:
    head = path.read_text(errors="replace")[:500]
    return SAMPLE_MARKER in head


def parse(path: Path) -> list[Turn]:
    """Transcript -> ordered turns. Tool calls are merged with their results."""
    turns: list[Turn] = []
    calls: dict[str, Turn] = {}
    for obj in read_lines(path):
        if obj.get("isSidechain") or obj.get("type") not in ("user", "assistant"):
            continue
        ts = obj.get("timestamp", "")
        msg = obj.get("message") or {}
        content = msg.get("content")
        if obj["type"] == "user":
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                 for b in content):
                for b in content:
                    if not isinstance(b, dict) or b.get("type") != "tool_result":
                        continue
                    t = calls.get(b.get("tool_use_id", ""))
                    if t is None:
                        continue
                    text = _result_text(b.get("content"))
                    t.output = _maybe_json(text)
                    t.is_error = bool(b.get("is_error"))
                    _classify(t, text)
                continue
            if obj.get("isMeta"):
                continue
            text = content if isinstance(content, str) else _result_text(content)
            text = _clean(text)
            if text and not text.startswith(("Caveat:", "[Request interrupted")):
                turns.append(Turn(kind="user", ts=ts, text=text))
            continue
        # assistant
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            kind = b.get("type")
            if kind == "text" and b.get("text", "").strip():
                turns.append(Turn(kind="agent", ts=ts, text=b["text"].strip()))
            elif kind == "thinking" and str(b.get("thinking", "")).strip():
                turns.append(Turn(kind="thinking", ts=ts, text=str(b["thinking"]).strip()))
            elif kind == "tool_use":
                name = str(b.get("name", ""))
                mcp = name.startswith(MCP_PREFIX)
                t = Turn(kind="tool", ts=ts, tool=name.removeprefix(MCP_PREFIX) if mcp else name, mcp=mcp,
                         input=b.get("input") or {}, tool_use_id=b.get("id"))
                calls[t.tool_use_id or ""] = t
                turns.append(t)
    return turns


def reasoning_before(turns: list[Turn], idx: int) -> str:
    """The agent's own words leading up to a tool call (text and thinking since the last tool or user turn)."""
    parts: list[str] = []
    for t in reversed(turns[:idx]):
        if t.kind in ("tool", "user"):
            break
        if t.kind in ("agent", "thinking"):
            parts.append(t.text)
    return "\n\n".join(reversed(parts))


@dataclass
class Link:
    tool: Turn
    why: str


def _compatible(step: Step, turn: Turn) -> bool:
    """A rejected draft must match a blocked call, and a recorded step must match a call that went through."""
    if step.action == "contract_violation":
        return turn.blocked_by == "contract"
    if step.action == "gate_blocked":
        return turn.blocked_by == "gate"
    return turn.blocked_by is None


def link_steps(steps: list[Step], turns: list[Turn]) -> dict[int, Link]:
    """Map ledger steps (by index) to the MCP tool call that produced them: same tool and outcome,
    nearest in time."""
    used: set[int] = set()
    out: dict[int, Link] = {}
    tool_idx = [i for i, t in enumerate(turns) if t.kind == "tool" and t.mcp]
    for si, s in enumerate(steps):
        if s.action == "gate_blocked":
            want = ATTEMPT_TOOL.get(str(s.payload.get("attempted")))
        else:
            want = ACTION_TOOL.get(s.action)
        st = _parse_ts(s.ts)
        if not want or st is None:
            continue
        best, gap = None, _MATCH_WINDOW
        for i in tool_idx:
            if i in used or turns[i].tool != want or not _compatible(s, turns[i]):
                continue
            tt = _parse_ts(turns[i].ts)
            if tt is None:
                continue
            d = abs(tt - st)
            if d <= gap:
                best, gap = i, d
        if best is not None:
            used.add(best)
            out[si] = Link(tool=turns[best], why=reasoning_before(turns, best))
    return out


# ---------------------------------------------------------------- finding the transcript


def project_dir_name(project: Path) -> str:
    """Claude Code stores sessions under ~/.claude/projects/<path with every non-alphanumeric char as '-'>."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(project.resolve()))


def sessions_root() -> Path:
    """Where Claude Code keeps session transcripts. Overridable, so tests never read real sessions."""
    return Path(os.environ.get("CEH_UI_SESSIONS_DIR", Path.home() / ".claude" / "projects")).expanduser()


def candidate_files(project: Path, extra_dirs: list[Path] | None = None) -> list[Path]:
    """Claude Code sessions for this project, plus scripted samples in extra folders (e.g. a demo home,
    where other .jsonl files such as the ledger must not be mistaken for a transcript)."""
    files: list[Path] = []
    real = sessions_root() / project_dir_name(project)
    if real.is_dir():
        files += [p for p in real.glob("*.jsonl") if p.is_file()]
    for d in extra_dirs or []:
        if d.is_dir():
            files += [p for p in d.glob("sample_session_*.jsonl") if p.is_file()]
    return sorted(set(files), key=lambda p: p.stat().st_mtime, reverse=True)


def find_for_plan(plan_id: str, files: list[Path]) -> Path | None:
    """Newest transcript that mentions the plan id. Real sessions win over the scripted sample."""
    hits = [p for p in files if plan_id in p.read_text(errors="replace")]
    real = [p for p in hits if not is_sample(p)]
    return (real or hits or [None])[0]
