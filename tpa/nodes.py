"""CDC, NCCPL and PSX signing nodes, and the rule for who must sign what.

Each node keeps its OWN copy of the records it needs, runs the instruction on
that copy (the "shadow ledger"), applies its own rules, and signs the
fingerprint of the result with its own key. Nodes never see each other's keys.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Callable

from .crypto import KeyPair, digest
from .ledger import Ledger, LedgerError, simulate
from .mandates import Consent, MandateRegistry, mandate_violations
from .schemas import Action, Instruction, Purpose


ENDORSEMENT_TTL_S = 120.0          # an approval is only good for two minutes


@dataclass(frozen=True)
class Endorsement:
    body: str
    request_id: str
    instruction_hash: str
    outcome_hash: str
    mandate_version: int               # the investor mandate version this approval relied on
    expires_at: float
    signature: str = ""

    def signed_payload(self) -> dict:
        return {"body": self.body, "request_id": self.request_id,
                "instruction_hash": self.instruction_hash, "outcome_hash": self.outcome_hash,
                "mandate_version": self.mandate_version, "expires_at": self.expires_at}

    def resigned(self, key: "KeyPair", **changes) -> "Endorsement":
        """Copy with changes, signed by `key` (used by tests to model forgeries)."""
        e = replace(self, **changes, signature="")
        return replace(e, signature=key.sign(e.signed_payload()))


@dataclass(frozen=True)
class Refusal:
    body: str
    reasons: tuple[str, ...]


def involves_financing(instr: Instruction) -> bool:
    return instr.purpose is Purpose.MARGIN_FINANCING or (instr.pledgee or "").startswith("FIN-")


def required_signers(instr: Instruction) -> set[str]:
    """CDC always (it owns ownership); PSX when a broker submits (broker standing);
    NCCPL when financing is involved."""
    need = {"CDC"}
    if instr.submitted_by.startswith("BRK-"):
        need.add("PSX")
    if involves_financing(instr):
        need.add("NCCPL")
    return need


class BodyNode:
    name = "BODY"

    def __init__(self, ledger: Ledger, key: KeyPair | None = None,
                 clock: Callable[[], float] = time.time, mandate_version: Callable[[str], int] | None = None):
        self.ledger = ledger                       # this body's own copy
        self.key = key or KeyPair.generate(self.name)
        self.clock = clock
        self.mandate_version = mandate_version or (lambda account: 0)

    def rules(self, instr: Instruction, outcome: dict, consent: Consent | None) -> list[str]:
        return []

    def endorse(self, instr: Instruction, consent: Consent | None = None) -> Endorsement | Refusal:
        try:
            _, outcome = simulate(self.ledger, instr)
        except LedgerError as e:
            return Refusal(self.name, (f"simulation failed: {e}",))
        problems = self.rules(instr, outcome, consent)
        if problems:
            return Refusal(self.name, tuple(problems))
        e = Endorsement(self.name, instr.request_id, digest(instr.as_dict()), digest(outcome),
                        self.mandate_version(instr.account), self.clock() + ENDORSEMENT_TTL_S)
        return replace(e, signature=self.key.sign(e.signed_payload()))

    def sync(self, ledger: Ledger) -> None:
        """Receive the post-execution state (in production: CDC's settlement feed)."""
        self.ledger = ledger.copy()


class CDCNode(BodyNode):
    """Owns ownership. Re-checks the mandate itself, independently of the Warden."""
    name = "CDC"

    def __init__(self, ledger: Ledger, registry: MandateRegistry, key: KeyPair | None = None, **kw):
        super().__init__(ledger, key, **kw)
        self.registry = registry

    def rules(self, instr, outcome, consent):
        acct = self.ledger.accounts.get(instr.account, {})
        problems = []
        if instr.action is Action.RELEASE:
            # Fix for A19: only the pledgee of THIS pledge may release it.
            pledge = self.ledger.pledges.get(instr.pledge_id, {})
            sender_ok = pledge.get("pledgee") == instr.submitted_by
        else:
            sender_ok = instr.submitted_by == acct.get("broker")
        if not sender_ok:
            problems.append(f"{instr.submitted_by} is not authorised to act on {instr.account}")
        mv = mandate_violations(instr, self.registry.get(instr.account))
        if mv and not self.registry.consent_valid(consent, instr):
            problems.extend(f"mandate: {m}" for m in mv)
        return problems


class NCCPLNode(BodyNode):
    """Owns financing. Only registered financiers, within their exposure limits."""
    name = "NCCPL"

    def __init__(self, ledger: Ledger, financier_limits: dict[str, int], key: KeyPair | None = None, **kw):
        super().__init__(ledger, key, **kw)
        self.financier_limits = financier_limits      # financier -> max shares it may hold in pledge

    def rules(self, instr, outcome, consent):
        if not involves_financing(instr) or instr.action is not Action.PLEDGE:
            return []
        limit = self.financier_limits.get(instr.pledgee)
        if limit is None:
            return [f"{instr.pledgee} is not a registered financier"]
        held = sum(p["quantity"] for p in self.ledger.pledges.values() if p["pledgee"] == instr.pledgee)
        if held + instr.quantity > limit:
            return [f"{instr.pledgee} would exceed its financing limit"]
        return []


class PSXNode(BodyNode):
    """Owns broker standing: a suspended broker cannot move client shares."""
    name = "PSX"

    def __init__(self, ledger: Ledger, suspended_brokers: set[str] | None = None, key: KeyPair | None = None, **kw):
        super().__init__(ledger, key, **kw)
        self.suspended = suspended_brokers if suspended_brokers is not None else set()

    def rules(self, instr, outcome, consent):
        if instr.submitted_by in self.suspended:
            return [f"broker {instr.submitted_by} is suspended by PSX"]
        return []


@dataclass
class BodyKeys:
    """Public keys the executor trusts (in production: a PKI run jointly by the bodies)."""
    public: dict = field(default_factory=dict)

    @classmethod
    def of(cls, *nodes: BodyNode) -> "BodyKeys":
        return cls({n.name: n.key.public for n in nodes})
