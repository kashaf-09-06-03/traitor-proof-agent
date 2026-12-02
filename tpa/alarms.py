"""Alarm handling with the reversibility rule.

* Narrow, reversible containment happens automatically and instantly
  (freeze one broker's non-trade movements, pause the AI).
* Broad or punitive action needs sign-off from the responsible bodies.
* If nobody answers in time, the narrow containment STAYS and nothing broader
  happens automatically.
"""
from __future__ import annotations

import itertools
import time
from typing import Callable

from .audit import AuditLog
from .executor import CDCExecutor
from .nodes import PSXNode

BROAD_ACTIONS = {
    "ghost_moved": ("suspend_broker_terminals", {"PSX", "SECP"}),
    "ghost_attempt": ("suspend_broker_terminals", {"PSX", "SECP"}),
    "statement_mismatch": ("suspend_broker_terminals", {"PSX", "SECP"}),
    "data_leak": ("investigate_broker_data_handling", {"SECP"}),
    "probe_breach": ("review_pipeline", {"CDC", "SECP"}),
    "lease_failed": ("review_ai_worker", {"CDC"}),
}
FREEZE_ON = {"ghost_moved", "ghost_attempt", "statement_mismatch"}


class AlarmHandler:
    def __init__(self, executor: CDCExecutor, psx: PSXNode, audit: AuditLog,
                 timeout_s: float = 900.0, clock: Callable[[], float] = time.time):
        self.executor, self.psx, self.audit = executor, psx, audit
        self.timeout_s, self.clock = timeout_s, clock
        self.tickets: dict[str, dict] = {}
        self._ids = itertools.count(1)

    def on_alert(self, alert: dict) -> dict:
        kind = alert["kind"]
        broker = alert.get("broker")
        if kind in FREEZE_ON and broker:
            self.executor.frozen_brokers.add(broker)              # automatic, narrow, reversible
            self.audit.append("auto_freeze", broker=broker, because=kind)
        action, needs = BROAD_ACTIONS[kind]
        tid = f"T-{next(self._ids):04d}"
        ticket = {"id": tid, "alert": alert, "action": action, "needs": set(needs),
                  "approvals": set(), "status": "open", "opened": self.clock()}
        self.tickets[tid] = ticket
        self.audit.append("ticket_opened", id=tid, action=action, needs=sorted(needs))
        return ticket

    def approve(self, tid: str, body: str) -> dict:
        t = self.tickets[tid]
        if t["status"] != "open":
            return t
        if self.clock() - t["opened"] > self.timeout_s:
            return self.expire(tid)
        t["approvals"].add(body)
        self.audit.append("ticket_approval", id=tid, body=body)
        if t["needs"] <= t["approvals"]:
            if t["action"] == "suspend_broker_terminals":
                self.psx.suspended.add(t["alert"]["broker"])
            t["status"] = "done"
            self.audit.append("broad_action", id=tid, action=t["action"])
        return t

    def expire(self, tid: str) -> dict:
        t = self.tickets[tid]
        if t["status"] == "open":
            t["status"] = "timed_out_containment_kept"
            self.audit.append("ticket_timeout", id=tid)
        return t

    def lift_freeze(self, broker: str, approvals: set[str]) -> bool:
        if "SECP" not in approvals:
            return False
        self.executor.frozen_brokers.discard(broker)
        self.audit.append("freeze_lifted", broker=broker, approvals=sorted(approvals))
        return True
