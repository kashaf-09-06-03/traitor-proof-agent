"""Investor mandates, one-time consents, and the Warden.

A mandate is the investor's standing permission, signed with the investor's own
key (in production: inside the CDC app, after a NADRA-backed biometric check).
A consent is a one-off signature over one exact instruction, used when a
request falls outside the mandate.

The Warden is deliberately plain code, not an AI: nothing in a document can
talk it into anything, because it never reads documents.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .crypto import KeyPair, digest, verify
from .schemas import Action, Instruction


@dataclass(frozen=True)
class Mandate:
    account: str
    version: int
    allow_pledge: bool = False
    pledgees: tuple[str, ...] = ()
    max_pledge_qty: int = 0
    allow_transfer: bool = False
    transfer_to: tuple[str, ...] = ()
    max_transfer_qty: int = 0
    allow_release: bool = True          # releasing a pledge returns shares to the owner

    def body(self) -> dict:
        d = asdict(self)
        d["pledgees"] = sorted(d["pledgees"])
        d["transfer_to"] = sorted(d["transfer_to"])
        return d


@dataclass(frozen=True)
class SignedMandate:
    mandate: Mandate
    signature: str


@dataclass(frozen=True)
class Consent:
    """Investor's one-time approval of one exact instruction."""
    account: str
    instruction_hash: str
    signature: str


def sign_mandate(investor: KeyPair, mandate: Mandate) -> SignedMandate:
    return SignedMandate(mandate, investor.sign(mandate.body()))


def sign_consent(investor: KeyPair, instr: Instruction) -> Consent:
    h = digest(instr.as_dict())
    return Consent(instr.account, h, investor.sign({"consent": h, "account": instr.account}))


@dataclass
class MandateRegistry:
    """Held by CDC. Only accepts mandates signed by the account's registered investor key."""
    investor_keys: dict[str, Ed25519PublicKey] = field(default_factory=dict)
    mandates: dict[str, Mandate] = field(default_factory=dict)

    def enrol(self, account: str, investor_public: Ed25519PublicKey) -> None:
        self.investor_keys[account] = investor_public

    def register(self, signed: SignedMandate) -> bool:
        m = signed.mandate
        key = self.investor_keys.get(m.account)
        if key is None or not verify(key, m.body(), signed.signature):
            return False
        current = self.mandates.get(m.account)
        if current is not None and m.version <= current.version:
            return False                      # no replaying old mandates
        self.mandates[m.account] = m
        return True

    def get(self, account: str) -> Mandate | None:
        return self.mandates.get(account)

    def consent_valid(self, consent: Consent | None, instr: Instruction) -> bool:
        if consent is None or consent.account != instr.account:
            return False
        key = self.investor_keys.get(instr.account)
        h = digest(instr.as_dict())
        return key is not None and consent.instruction_hash == h and verify(
            key, {"consent": h, "account": instr.account}, consent.signature)


def mandate_violations(instr: Instruction, mandate: Mandate | None) -> list[str]:
    """Pure rule check shared by the Warden and by CDC's node (which re-runs it independently)."""
    if mandate is None:
        return ["no signed mandate on file"]
    v: list[str] = []
    if instr.action is Action.PLEDGE:
        if not mandate.allow_pledge:
            v.append("mandate does not allow pledges")
        elif instr.pledgee not in mandate.pledgees:
            v.append(f"pledgee {instr.pledgee} not in mandate")
        elif instr.quantity > mandate.max_pledge_qty:
            v.append(f"quantity {instr.quantity} exceeds mandate limit {mandate.max_pledge_qty}")
    elif instr.action is Action.TRANSFER:
        if not mandate.allow_transfer:
            v.append("mandate does not allow transfers")
        elif instr.to_account not in mandate.transfer_to:
            v.append(f"destination {instr.to_account} not in mandate")
        elif instr.quantity > mandate.max_transfer_qty:
            v.append(f"quantity {instr.quantity} exceeds mandate limit {mandate.max_transfer_qty}")
    elif instr.action is Action.RELEASE:
        if not mandate.allow_release:
            v.append("mandate does not allow releases")
    return v


class Warden:
    """Checks every typed instruction against the investor's signed mandate."""

    def __init__(self, registry: MandateRegistry):
        self.registry = registry

    def check(self, instr: Instruction) -> list[str]:
        return mandate_violations(instr, self.registry.get(instr.account))
