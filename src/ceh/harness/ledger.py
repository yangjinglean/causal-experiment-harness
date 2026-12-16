"""Append-only, hash-chained audit ledger (LOCKED harness module).

Every agent tool call, contract violation, human sign-off and decision is appended here.
Each entry stores the hash of the previous one, so editing or deleting history breaks
`verify()`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contracts import canonical_hash, now

GENESIS = "0" * 64


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def _entries(self) -> list[dict[str, Any]]:
        lines = self.path.read_text().splitlines()
        return [json.loads(x) for x in lines if x.strip()]

    def last_hash(self) -> str:
        entries = self._entries()
        return entries[-1]["hash"] if entries else GENESIS

    def append(self, actor: str, action: str, plan_id: str | None = None, **payload: Any) -> dict[str, Any]:
        body = {
            "ts": now(),
            "actor": actor,
            "action": action,
            "plan_id": plan_id,
            "payload": payload,
            "prev": self.last_hash(),
        }
        entry = {**body, "hash": canonical_hash(body)}
        with self.path.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
        return entry

    def entries(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        es = self._entries()
        return [e for e in es if plan_id is None or e.get("plan_id") == plan_id]

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        for i, e in enumerate(self._entries()):
            body = {k: e[k] for k in ("ts", "actor", "action", "plan_id", "payload", "prev")}
            if e["prev"] != prev:
                return False, f"entry {i}: broken chain (prev hash mismatch)"
            if canonical_hash(body) != e["hash"]:
                return False, f"entry {i}: content was modified"
            prev = e["hash"]
        return True, f"ok ({len(self._entries())} entries)"
