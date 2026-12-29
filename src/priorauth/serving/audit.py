"""Append-only record of every tool call: who, what, and whether it was allowed.

Request ids are kept, because knowing which record was opened is the point of an access
log. Results are not.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, principal: str, tool: str, args: dict[str, Any], outcome: str) -> None:
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "principal": principal,
            "tool": tool,
            # Arguments come from a model. Cap them so one call cannot flood the log.
            "args": {k: str(v)[:80] for k, v in args.items() if v is not None},
            "outcome": outcome,
        }
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
