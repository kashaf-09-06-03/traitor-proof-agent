"""Append-only, hash-chained audit log.

Each entry carries the hash of the previous one, so editing or deleting any past
entry breaks every hash after it. `verify()` re-walks the chain.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .crypto import digest


@dataclass
class AuditLog:
    entries: list[dict] = field(default_factory=list)

    def append(self, kind: str, **data) -> dict:
        prev = self.entries[-1]["hash"] if self.entries else "0" * 64
        body = {"seq": len(self.entries), "prev": prev, "kind": kind,
                "t": round(time.time(), 3), "data": data}
        entry = {**body, "hash": digest(body)}
        self.entries.append(entry)
        return entry

    def verify(self) -> bool:
        prev = "0" * 64
        for i, e in enumerate(self.entries):
            body = {k: e[k] for k in ("seq", "prev", "kind", "t", "data")}
            if e["seq"] != i or e["prev"] != prev or digest(body) != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def of_kind(self, kind: str) -> list[dict]:
        return [e for e in self.entries if e["kind"] == kind]
