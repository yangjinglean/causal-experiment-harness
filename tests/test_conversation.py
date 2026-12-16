"""Conversation view: parsing Claude Code transcripts, linking them to ledger steps, the scripted sample."""

import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

from ceh.ui import conversation as C
from ceh.ui import trace as T

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "ceh" / "ui" / "app.py"


def _z(ts: str, seconds: int = 0) -> str:
    return (datetime.fromisoformat(ts) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _write(path: Path, lines: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def _use(ts, tid, name, args):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": args}]}}


def _res(ts, tid, payload, is_error=False):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "is_error": is_error,
         "content": [{"type": "text", "text": text}]}]}}


def _say(ts, text, thinking=None):
    blocks = ([{"type": "thinking", "thinking": thinking}] if thinking else []) + [{"type": "text", "text": text}]
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": blocks}}


def test_parse_merges_results_and_drops_noise(tmp_path):
    ts = "2026-12-15T10:00:00.000Z"
    p = _write(tmp_path / "s.jsonl", [
        {"type": "summary", "summary": "x"},
        {"type": "user", "timestamp": ts, "message": {"role": "user", "content":
            "<system-reminder>internal</system-reminder>How much does the AI tool help?"}},
        {"type": "user", "timestamp": ts, "isMeta": True, "message": {"role": "user", "content": "meta"}},
        {"type": "user", "timestamp": ts, "message": {"role": "user", "content":
            "<command-name>/clear</command-name>"}},
        _say(ts, "Let me look at the data.", thinking="Need the rollout schedule first."),
        _use(ts, "t1", "mcp__ceh__describe_dataset", {"dataset_id": "d"}),
        _res(ts, "t1", {"dataset_id": "d"}),
        _use(ts, "t2", "Bash", {"command": "python -c 1"}),
        _res(ts, "t2", "PreToolUse:Bash hook error: [guard]: Blocked by harness guard (analyst mode): "
                       "analyst mode: no code execution.", is_error=True),
        {"type": "assistant", "isSidechain": True, "timestamp": ts,
         "message": {"role": "assistant", "content": [{"type": "text", "text": "subagent"}]}},
        "not a dict",
    ])
    p.write_text(p.read_text() + "{broken json\n")
    turns = C.parse(p)
    assert [t.kind for t in turns] == ["user", "thinking", "agent", "tool", "tool"]
    assert turns[0].text == "How much does the AI tool help?"
    d, b = turns[3], turns[4]
    assert d.mcp and d.tool == "describe_dataset" and d.output == {"dataset_id": "d"} and d.blocked_by is None
    assert not b.mcp and b.blocked_by == "guard" and b.reason.startswith("analyst mode")
    assert C.reasoning_before(turns, 3) == "Need the rollout schedule first.\n\nLet me look at the data."


def _session_from_ledger(path: Path, svc, pid: str) -> Path:
    """A transcript in Claude Code's format whose tool calls mirror the plan's ledger entries."""
    rec = svc.load(pid)
    lines = [{"type": "user", "timestamp": _z(rec.created_at, -60), "message": {"role": "user", "content": "q"}}]
    n = 0
    for e in T.plan_entries(svc.ledger.entries(), rec):
        a, p = e["action"], e["payload"]
        tool = {"contract_violation": "draft_plan", "gate_blocked": "estimate_effects"}.get(a, C.ACTION_TOOL.get(a))
        if e["actor"] != "agent" or tool is None:
            continue
        n += 1
        if a == "contract_violation":
            out = {"blocked": True, "kind": "contract_violation", "violations": p["violations"]}
        elif a == "gate_blocked":
            out = {"blocked": True, "kind": "gate", "reason": p["reason"]}
        else:
            out = {"ok": a}
        lines += [_say(_z(e["ts"]), f"why {a}"), _use(_z(e["ts"]), f"t{n}", f"mcp__ceh__{tool}", {"plan_id": pid}),
                  _res(_z(e["ts"]), f"t{n}", out)]
    return _write(path, lines)


def test_links_every_agent_step_to_its_own_call(full_run, tmp_path):
    svc, pid, _ = full_run
    turns = C.parse(_session_from_ledger(tmp_path / "s.jsonl", svc, pid))
    steps = T.plan_trace(svc, svc.load(pid))
    links = C.link_steps(steps, turns)
    agent_steps = [i for i, s in enumerate(steps) if s.actor == "agent"]
    assert sorted(links) == agent_steps
    for i in agent_steps:  # the rejected draft and the accepted draft are not swapped
        assert links[i].why == f"why {steps[i].action}"
        assert (links[i].tool.blocked_by is not None) == steps[i].blocked


def test_find_for_plan_prefers_real_sessions_and_ignores_the_ledger(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    sessions = tmp_path / "sessions" / C.project_dir_name(project)
    sessions.mkdir(parents=True)
    monkeypatch.setenv("CEH_UI_SESSIONS_DIR", str(tmp_path / "sessions"))
    home = tmp_path / "home"
    home.mkdir()
    (home / "ledger.jsonl").write_text('{"plan_id": "mp-1"}\n')
    sample = home / "sample_session_mp-1.jsonl"
    sample.write_text(json.dumps({"type": "summary", "summary": C.SAMPLE_MARKER}) + "\nmp-1\n")
    files = C.candidate_files(project, extra_dirs=[home])
    assert home / "ledger.jsonl" not in files
    assert C.find_for_plan("mp-1", files) == sample and C.is_sample(sample)
    real = sessions / "abc.jsonl"
    real.write_text('{"type": "user", "message": {"content": "mp-1"}}\n')
    assert C.find_for_plan("mp-1", C.candidate_files(project, extra_dirs=[home])) == real
    assert C.find_for_plan("mp-2", C.candidate_files(project, extra_dirs=[home])) is None


def _sample_module():
    spec = importlib.util.spec_from_file_location("sample_transcript", ROOT / "scripts" / "sample_transcript.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sample_transcript_is_marked_and_links(full_run):
    svc, pid, _ = full_run
    path = svc.home / f"sample_session_{pid}.jsonl"
    _sample_module().build(svc, pid).write(path)
    assert C.is_sample(path)
    turns = C.parse(path)
    times = [t.ts for t in turns]
    assert times == sorted(times)
    steps = T.plan_trace(svc, svc.load(pid))
    links = C.link_steps(steps, turns)
    assert sorted(links) == [i for i, s in enumerate(steps) if s.actor == "agent"]
    assert any(t.blocked_by == "contract" for t in turns) and any(t.blocked_by == "gate" for t in turns)


def test_app_shows_conversation(full_run, monkeypatch):
    from streamlit.testing.v1 import AppTest

    svc, pid, _ = full_run
    _sample_module().build(svc, pid).write(svc.home / f"sample_session_{pid}.jsonl")
    monkeypatch.setenv("CEH_HOME", str(svc.home))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert len(at.tabs) == 7
    assert len(at.chat_message) >= 4
    assert any("Scripted sample" in w.value for w in at.warning)
    assert any(e.label == "Why and how" for e in at.expander)
