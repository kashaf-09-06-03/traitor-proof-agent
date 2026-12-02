"""Ghost investors: SECP's confidential decoy accounts.

Ghosts are real accounts with real holdings whose mandates forbid every pledge
and transfer. Only SECP knows which accounts they are, and even SECP stores
them as keyed hashes, so a leaked list file reveals nothing without the key
(in production the key lives in an HSM). Anything that touches a ghost, or
even tries to, raises an alert naming the broker involved.

SECP's own test probes also target ghosts. Those are excluded from broker
alerts, so a test can never be blamed on a broker; a probe that gets all the
way to a real movement is reported as a pipeline failure instead.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from typing import Callable

from .audit import AuditLog
from .lease import ProbeRegistry
from .ledger import Ledger


class GhostProgramme:
    def __init__(self, audit: AuditLog, probes: ProbeRegistry, secret: bytes | None = None):
        self._secret = secret or os.urandom(32)
        self._sealed: set[str] = set()
        self._broker_of: dict[str, str] = {}          # sealed tag -> broker
        self._contacts: dict[str, str] = {}           # unique contact -> broker
        self.audit = audit
        self.probes = probes
        self.alerts: list[dict] = []
        self.listeners: list[Callable[[dict], None]] = []

    def _tag(self, account: str) -> str:
        return hmac.new(self._secret, account.encode(), hashlib.sha256).hexdigest()

    def enrol(self, account: str, broker: str, contact: str) -> None:
        tag = self._tag(account)
        self._sealed.add(tag)
        self._broker_of[tag] = broker
        self._contacts[contact] = broker

    def _is_ghost(self, account: str) -> bool:
        return self._tag(account) in self._sealed

    def _raise(self, alert: dict) -> None:
        self.alerts.append(alert)
        self.audit.append("ghost_alert", alert=alert)
        for notify in self.listeners:
            notify(alert)

    # ---------------------------------------------------------- feeds
    def on_movement(self, event: dict) -> None:
        """Every executed movement, from the pipeline or the legacy channel."""
        instr = event["instruction"]
        for eff in event["outcome"]["effects"]:
            if eff["type"] in ("encumber", "debit") and self._is_ghost(eff["account"]):
                probe = self.probes.is_probe_request(instr["request_id"])
                self._raise({
                    "kind": "probe_breach" if probe else "ghost_moved",
                    "broker": instr["submitted_by"], "request_id": instr["request_id"],
                    "channel": event["channel"], "effect": eff["type"],
                })

    def on_attempt(self, event: dict) -> None:
        """Every refused request: an attempt on a ghost is evidence even if it was blocked."""
        instr = event["instruction"]
        if self._is_ghost(instr["account"]) and not self.probes.is_probe(event["intake_id"]) \
                and not self.probes.is_probe_request(instr["request_id"]):
            self._raise({"kind": "ghost_attempt", "broker": instr["submitted_by"],
                         "request_id": instr["request_id"], "stopped_at": event["status"]})

    def check_statement(self, account: str, broker: str, statement: dict, ledger: Ledger) -> bool:
        """Compare the broker's statement to a ghost with CDC's actual records."""
        if not self._is_ghost(account):
            return True
        actual = ledger.position(account)
        if statement != actual:
            self._raise({"kind": "statement_mismatch", "broker": broker,
                         "claimed": statement, "actual": actual})
            return False
        return True

    def on_message(self, contact: str, text: str) -> None:
        """A message reaching a ghost's unique contact detail identifies the leaking broker."""
        broker = self._contacts.get(contact)
        if broker is not None:
            self._raise({"kind": "data_leak", "broker": broker, "excerpt": text[:80]})
