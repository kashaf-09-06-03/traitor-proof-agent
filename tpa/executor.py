"""CDC's executor: the only component that changes the real records.

It refuses any movement unless every required body signed the SAME outcome for
the SAME instruction, and unless re-running that instruction on CDC's live
records produces exactly that outcome (which defeats swaps made after signing).

`legacy_entry` models today's direct channel (a broker keying straight into
CDS). With `enforce_signatures=True` it is closed; with False it models the
transition period before CDC's core system enforces signatures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Callable

from .audit import AuditLog
from .crypto import digest, verify
from .ledger import Ledger, LedgerError, simulate
from .nodes import BodyKeys, Endorsement, required_signers
from .schemas import Action, Instruction


@dataclass
class ExecResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    outcome: dict | None = None


class CDCExecutor:
    def __init__(self, ledger: Ledger, keys: BodyKeys, audit: AuditLog, enforce_signatures: bool = True,
                 mandate_version: Callable[[str], int] | None = None, clock: Callable[[], float] = time.time):
        self.mandate_version = mandate_version or (lambda account: 0)
        self.clock = clock
        self.refusal_listeners: list[Callable[[dict], None]] = []
        self.ledger = ledger
        self.keys = keys
        self.audit = audit
        self.enforce_signatures = enforce_signatures
        self.frozen_brokers: set[str] = set()
        self.subscribers: list[Callable[[dict], None]] = []

    # ------------------------------------------------------------ helpers
    def _frozen(self, instr: Instruction) -> bool:
        return instr.submitted_by in self.frozen_brokers and instr.action is not Action.RELEASE

    def _commit(self, instr: Instruction, new: Ledger, outcome: dict, channel: str) -> None:
        self.ledger = new
        event = {"channel": channel, "instruction": instr.as_dict(), "outcome": outcome,
                 "outcome_hash": digest(outcome)}
        self.audit.append("movement", **event)
        for notify in self.subscribers:
            notify(event)

    # ------------------------------------------------------------ the safe path
    def execute(self, instr: Instruction, endorsements: list[Endorsement]) -> ExecResult:
        if self._frozen(instr):
            return self._refuse(instr, [f"broker {instr.submitted_by} is frozen pending review"])
        need = required_signers(instr)
        by_body = {e.body: e for e in endorsements}
        reasons = [f"missing signature from {b}" for b in sorted(need - by_body.keys())]
        ih = digest(instr.as_dict())
        for b in sorted(need & by_body.keys()):
            e = by_body[b]
            if b not in self.keys.public or not verify(self.keys.public[b], e.signed_payload(), e.signature):
                reasons.append(f"invalid signature from {b}")
            elif e.instruction_hash != ih:
                reasons.append(f"{b} signed a different instruction")
            elif self.clock() > e.expires_at:                                     # fix for A21
                reasons.append(f"{b}'s approval has expired")
            elif e.mandate_version != self.mandate_version(instr.account):         # fix for A21
                reasons.append(f"{b} approved under an outdated mandate")
        hashes = {by_body[b].outcome_hash for b in need & by_body.keys()}
        if len(hashes) > 1:
            reasons.append("bodies signed different outcomes")
        if reasons:
            return self._refuse(instr, reasons)
        try:
            new, outcome = simulate(self.ledger, instr)
        except LedgerError as err:
            return self._refuse(instr, [f"cannot apply on live records: {err}"])
        if digest(outcome) not in hashes:
            return self._refuse(instr, ["live outcome differs from the signed outcome"])
        self._commit(instr, new, outcome, "pipeline")
        return ExecResult(True, outcome=outcome)

    # ------------------------------------------------------------ today's direct channel
    def legacy_entry(self, instr: Instruction) -> ExecResult:
        if self.enforce_signatures:
            return self._refuse(instr, ["unsigned movement refused: CDS enforces signatures"], channel="legacy")
        if self._frozen(instr):
            return self._refuse(instr, [f"broker {instr.submitted_by} is frozen pending review"])
        try:
            new, outcome = simulate(self.ledger, instr)
        except LedgerError as err:
            return self._refuse(instr, [str(err)])
        self._commit(instr, new, outcome, "legacy")
        return ExecResult(True, outcome=outcome)

    def _refuse(self, instr: Instruction, reasons: list[str], channel: str = "pipeline") -> ExecResult:
        self.audit.append("execution_refused", request_id=instr.request_id, reasons=reasons, channel=channel)
        if channel == "legacy":                      # fix for A20: blocked legacy attempts are still reported
            for notify in self.refusal_listeners:
                notify({"intake_id": "LEGACY", "status": "REFUSED_LEGACY", "instruction": instr.as_dict()})
        return ExecResult(False, reasons)
