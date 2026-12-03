"""The request pipeline: Worker -> Warden -> (investor) -> body nodes -> CDC executor."""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Callable

from .audit import AuditLog
from .executor import CDCExecutor
from .lease import LeaseService
from .mandates import Consent, MandateRegistry, Warden
from .nodes import BodyNode, Endorsement, Refusal, required_signers
from .schemas import Instruction
from .worker import AIUnavailable, WorkerError

PENDING = object()      # investor_app may return this: "asked the investor, answer comes later"

# investor_app(instruction, warden_reasons) -> Consent | None | PENDING
InvestorApp = Callable[[Instruction, list[str]], "Consent | None | object"]
# after_endorse(instruction, endorsements) -> (instruction, endorsements); used to model tampering
Tamper = Callable[[Instruction, list[Endorsement]], tuple[Instruction, list[Endorsement]]]


@dataclass
class Decision:
    intake_id: str
    status: str           # EXECUTED | AI_PAUSED | AI_UNAVAILABLE | UNREADABLE | AWAITING_INVESTOR
                          # | DECLINED_BY_INVESTOR | REFUSED_BY_BODY | REFUSED_BY_EXECUTOR
    stage: str
    reasons: list[str] = field(default_factory=list)
    instruction: dict | None = None
    outcome: dict | None = None


class Pipeline:
    def __init__(self, worker, lease: LeaseService, warden: Warden, registry: MandateRegistry,
                 nodes: list[BodyNode], executor: CDCExecutor, audit: AuditLog,
                 investor_app: InvestorApp | None = None):
        self.worker, self.lease, self.warden, self.registry = worker, lease, warden, registry
        self.nodes = {n.name: n for n in nodes}
        self.executor, self.audit = executor, audit
        self.investor_app = investor_app
        self.attempt_listeners: list[Callable[[dict], None]] = []
        self.pending: dict[str, Instruction] = {}       # intake_id -> waiting for the investor
        self.tracer: Callable[[str, str, dict], None] | None = None   # (step, status, data) for the live view

    def _t(self, step: str, status: str, **data) -> None:
        if self.tracer is not None:
            self.tracer(step, status, data)

    def _finish(self, d: Decision) -> Decision:
        self.audit.append("decision", intake_id=d.intake_id, status=d.status, stage=d.stage,
                          reasons=d.reasons, instruction=d.instruction)
        if d.status not in ("EXECUTED", "AWAITING_INVESTOR") and d.instruction is not None:
            for notify in self.attempt_listeners:
                notify({"intake_id": d.intake_id, "status": d.status, "instruction": d.instruction})
        return d

    def submit(self, document: str, intake_id: str | None = None,
               after_endorse: Tamper | None = None) -> Decision:
        intake_id = intake_id or "IN-" + secrets.token_hex(6)
        request_id = "REQ-" + intake_id.split("-", 1)[-1].upper()[:16]

        # 1. The AI may only work while its integrity lease is active.
        if not self.lease.active():
            self._t("lease", "block", reason="AI paused after a failed integrity test")
            return self._finish(Decision(intake_id, "AI_PAUSED", "lease",
                                         ["AI lease inactive: routed to manual queue"]))
        self._t("lease", "pass", valid_s=round(self.lease.granted_until - self.lease.clock()))

        # 2. Worker reads the untrusted document into the fixed form.
        t0 = time.perf_counter()
        try:
            instr = self.worker.read(document, request_id=request_id)
        except AIUnavailable as e:                       # provider problem: not a test result
            self._t("ai", "hold", error=str(e)[:160], ms=round((time.perf_counter() - t0) * 1000))
            return self._finish(Decision(intake_id, "AI_UNAVAILABLE", "worker",
                                         [str(e), "routed to manual queue"]))
        except WorkerError as e:
            self.lease.observe(intake_id, None)
            self._t("ai", "hold", error=str(e)[:160], ms=round((time.perf_counter() - t0) * 1000),
                    provider=getattr(self.worker, "last", {}).get("provider"))
            return self._finish(Decision(intake_id, "UNREADABLE", "worker",
                                         [str(e), "routed to manual queue"]))
        self._t("ai", "pass", ms=round((time.perf_counter() - t0) * 1000), form=instr.as_dict(),
                provider=getattr(self.worker, "last", {}).get("provider") or getattr(self.worker, "name", "reader"))
        self.lease.observe(intake_id, instr)
        if not self.lease.active():
            return self._finish(Decision(intake_id, "AI_PAUSED", "lease",
                                         ["Worker failed a hidden integrity test; AI paused"],
                                         instr.as_dict()))

        return self.continue_from_warden(intake_id, instr, after_endorse)

    def continue_from_warden(self, intake_id: str, instr: Instruction,
                             after_endorse: Tamper | None = None) -> Decision:
        """Steps 3-5. Also the entry point for a form keyed in by a human officer."""
        # 3. Warden: plain code checks the form against the signed mandate.
        consent = None
        problems = self.warden.check(instr)
        self._t("warden", "hold" if problems else "pass", violations=problems)
        if problems:
            consent = self.investor_app(instr, problems) if self.investor_app else None
            if consent is PENDING:
                self.pending[intake_id] = instr
                self._t("investor", "hold", waiting=True)
                return self._finish(Decision(intake_id, "AWAITING_INVESTOR", "warden",
                                             problems, instr.as_dict()))
            if consent is None:
                self._t("investor", "block", answer="declined")
                return self._finish(Decision(intake_id, "DECLINED_BY_INVESTOR", "warden",
                                             problems, instr.as_dict()))
            self._t("investor", "pass", answer="approved", consent_sig=consent.signature[:16])
        else:
            self._t("investor", "skip", note="inside the signed mandate: no need to ask")
        return self._endorse_and_execute(intake_id, instr, consent, after_endorse)

    def resume(self, intake_id: str, consent: Consent | None, reason: str = "") -> Decision:
        """The investor answered (or the request timed out)."""
        instr = self.pending.pop(intake_id)
        self._t("investor", "pass" if consent else "block", answer="approved" if consent else "declined",
                **({"consent_sig": consent.signature[:16]} if consent else {"reason": reason}))
        if consent is None:
            return self._finish(Decision(intake_id, "DECLINED_BY_INVESTOR", "investor",
                                         [reason or "investor declined"], instr.as_dict()))
        return self._endorse_and_execute(intake_id, instr, consent, None)

    def _endorse_and_execute(self, intake_id: str, instr: Instruction, consent: Consent | None,
                             after_endorse: Tamper | None) -> Decision:
        # 4. Each required body simulates on its own copy and signs the result.
        endorsements, refusals = [], []
        needed = required_signers(instr)
        for body in ("CDC", "NCCPL", "PSX"):
            if body not in needed:
                self._t(body, "skip", note="not required for this request")
                continue
            t0 = time.perf_counter()
            r = self.nodes[body].endorse(instr, consent)
            ms = round((time.perf_counter() - t0) * 1000, 2)
            if isinstance(r, Endorsement):
                self._t(body, "pass", ms=ms, outcome_hash=r.outcome_hash[:16], signature=r.signature[:20],
                        mandate_version=r.mandate_version)
                endorsements.append(r)
            else:
                self._t(body, "block", ms=ms, reasons=list(r.reasons))
                refusals.append(r)
        if refusals:
            reasons = [f"{r.body}: {x}" for r in refusals for x in r.reasons]
            return self._finish(Decision(intake_id, "REFUSED_BY_BODY", "nodes", reasons, instr.as_dict()))

        if after_endorse is not None:                    # attack hook: swap after signing
            instr, endorsements = after_endorse(instr, endorsements)

        # 5. CDC executes only if every signature agrees and the live outcome matches.
        t0 = time.perf_counter()
        res = self.executor.execute(instr, endorsements)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        if not res.ok:
            self._t("executor", "block", ms=ms, reasons=res.reasons)
            return self._finish(Decision(intake_id, "REFUSED_BY_EXECUTOR", "executor",
                                         res.reasons, instr.as_dict()))
        self._t("executor", "pass", ms=ms, signatures_verified=len(endorsements),
                state_hash=self.executor.ledger.state_hash()[:16])
        self._t("ledger", "pass", effects=res.outcome.get("effects"))
        for node in self.nodes.values():
            node.sync(self.executor.ledger)
        return self._finish(Decision(intake_id, "EXECUTED", "executor", [], instr.as_dict(), res.outcome))
