import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "guard.py"
ROOT = GUARD.parents[2]


@pytest.fixture
def home(tmp_path):
    return tmp_path / "ceh"


def run(home, tool, tool_input, mode=None):
    home.mkdir(exist_ok=True)
    (home / "mode").unlink(missing_ok=True)
    if mode:
        (home / "mode").write_text(mode)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT), "CEH_HOME": str(home)}
    p = subprocess.run([sys.executable, str(GUARD)], check=False, capture_output=True, text=True, env=env,
                       input=json.dumps({"tool_name": tool, "tool_input": tool_input}))
    return p.returncode


def test_analyst_mode_is_default_and_blocks_code_execution(home):
    assert run(home, "Bash", {"command": "uv run python -c 'print(1)'"}) == 2
    assert run(home, "Bash", {"command": "uv run pytest -q"}) == 2
    assert run(home, "Bash", {"command": "cat ~/.c?h/sealed/x/truth.json"}) == 2
    assert run(home, "Bash", {"command": "uv run ceh status mp-123"}) == 0
    assert run(home, "Bash", {"command": "uv run ceh status mp-1; uv run python x.py"}) == 2
    assert run(home, "Bash", {"command": "git status"}) == 0


def test_analyst_mode_blocks_writes_except_notes(home):
    assert run(home, "Write", {"file_path": str(ROOT / "scripts/peek.py")}) == 2
    assert run(home, "Write", {"file_path": str(ROOT / "src/ceh/components/checks.py")}) == 2
    assert run(home, "Write", {"file_path": str(ROOT / "notes/readout.md")}) == 0


def test_sealed_and_human_commands_blocked_in_every_mode(home):
    for mode in ("analyst", "developer", "maintainer"):
        assert run(home, "Bash", {"command": "uv run ceh approve mp-123"}, mode) == 2
        assert run(home, "Bash", {"command": "python -m ceh.cli confirm-health mp-1"}, mode) == 2
        assert run(home, "Bash", {"command": "uv run ceh mode developer"}, mode) == 2
        assert run(home, "Read", {"file_path": str(home / "sealed/x/data.csv.gz")}, mode) == 2
        assert run(home, "Glob", {"pattern": "~/.c*h/**"}, mode) == 2
        assert run(home, "Bash", {"command": "python -c 'from ceh.harness import service as m; m._CLI_TOKEN'"},
                   mode) == 2


def test_developer_mode_edits_components_not_harness(home):
    assert run(home, "Edit", {"file_path": str(ROOT / "src/ceh/components/checks.py")}, "developer") == 0
    assert run(home, "Bash", {"command": "uv run pytest -q"}, "developer") == 0
    assert run(home, "Edit", {"file_path": str(ROOT / "src/ceh/harness/rules.py")}, "developer") == 2
    assert run(home, "Write", {"file_path": str(ROOT / ".claude/hooks/guard.py")}, "developer") == 2
    assert run(home, "Bash", {"command": "sed -i '' 's/a/b/' src/ceh/harness/rules.py"}, "developer") == 2


def test_maintainer_mode_allows_contract_changes(home):
    assert run(home, "Edit", {"file_path": str(ROOT / "src/ceh/harness/rules.py")}, "maintainer") == 0
