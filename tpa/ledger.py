"""A minimal model of CDC's records: holdings and pledges.

`simulate` is pure: it never changes the ledger it is given, it returns the new
ledger plus an *outcome* (who owns and has pledged what afterwards). Every body
runs this same function on its own copy, so honest copies always produce the
same outcome and therefore the same hash.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .crypto import digest
from .schemas import Action, Instruction


class LedgerError(Exception):
    """The instruction cannot be applied (e.g. not enough free shares)."""


def pledge_id_for(request_id: str) -> str:
    """Deterministic, so every body assigns the same ID to the same pledge."""
    return "PLG-" + digest({"request_id": request_id})[:8]


@dataclass
class Ledger:
    # account -> {"broker": ..., "owner": ...}
    accounts: dict[str, dict] = field(default_factory=dict)
    # account -> symbol -> total shares held (pledged or not)
    holdings: dict[str, dict[str, int]] = field(default_factory=dict)
    # pledge_id -> {"account", "symbol", "quantity", "pledgee"}
    pledges: dict[str, dict] = field(default_factory=dict)

    # ---------------------------------------------------------------- queries
    def pledged(self, account: str, symbol: str) -> int:
        return sum(
            p["quantity"] for p in self.pledges.values()
            if p["account"] == account and p["symbol"] == symbol
        )

    def free(self, account: str, symbol: str) -> int:
        return self.holdings.get(account, {}).get(symbol, 0) - self.pledged(account, symbol)

    def position(self, account: str) -> dict:
        """Post-state summary used inside outcomes."""
        out = {}
        for sym, total in sorted(self.holdings.get(account, {}).items()):
            out[sym] = {"total": total, "pledged": self.pledged(account, sym)}
        return out

    def snapshot(self) -> dict:
        return {"accounts": self.accounts, "holdings": self.holdings, "pledges": self.pledges}

    def state_hash(self) -> str:
        return digest(self.snapshot())

    def copy(self) -> "Ledger":
        return copy.deepcopy(self)

    # ---------------------------------------------------------------- setup
    def open_account(self, account: str, broker: str, owner: str) -> None:
        self.accounts[account] = {"broker": broker, "owner": owner}
        self.holdings.setdefault(account, {})

    def credit(self, account: str, symbol: str, qty: int) -> None:
        self.holdings[account][symbol] = self.holdings[account].get(symbol, 0) + qty


def simulate(ledger: Ledger, instr: Instruction) -> tuple[Ledger, dict]:
    """Apply `instr` to a copy of `ledger`. Returns (new_ledger, outcome)."""
    if instr.account not in ledger.accounts:
        raise LedgerError(f"unknown account {instr.account}")
    new = ledger.copy()
    effects: list[dict] = []
    touched = {instr.account}

    if instr.action is Action.PLEDGE:
        if new.free(instr.account, instr.symbol) < instr.quantity:
            raise LedgerError("not enough free shares to pledge")
        pid = pledge_id_for(instr.request_id)
        if pid in new.pledges:
            raise LedgerError("duplicate request (pledge already exists)")
        new.pledges[pid] = {
            "account": instr.account, "symbol": instr.symbol,
            "quantity": instr.quantity, "pledgee": instr.pledgee,
        }
        effects.append({"type": "encumber", "pledge_id": pid, "account": instr.account,
                        "symbol": instr.symbol, "quantity": instr.quantity, "to": instr.pledgee})

    elif instr.action is Action.RELEASE:
        p = new.pledges.get(instr.pledge_id)
        if p is None:
            raise LedgerError("unknown pledge")
        if p["account"] != instr.account or p["symbol"] != instr.symbol or p["quantity"] != instr.quantity:
            raise LedgerError("release does not match the pledge on record")
        del new.pledges[instr.pledge_id]
        effects.append({"type": "release", "pledge_id": instr.pledge_id, "account": instr.account,
                        "symbol": instr.symbol, "quantity": instr.quantity, "from": p["pledgee"]})

    elif instr.action is Action.TRANSFER:
        if instr.to_account not in new.accounts:
            raise LedgerError(f"unknown destination {instr.to_account}")
        if new.free(instr.account, instr.symbol) < instr.quantity:
            raise LedgerError("not enough free shares to transfer")
        new.holdings[instr.account][instr.symbol] -= instr.quantity
        if new.holdings[instr.account][instr.symbol] == 0:
            del new.holdings[instr.account][instr.symbol]
        new.credit(instr.to_account, instr.symbol, instr.quantity)
        touched.add(instr.to_account)
        effects.append({"type": "debit", "account": instr.account,
                        "symbol": instr.symbol, "quantity": instr.quantity})
        effects.append({"type": "credit", "account": instr.to_account,
                        "symbol": instr.symbol, "quantity": instr.quantity})

    outcome = {
        "request_id": instr.request_id,
        "action": instr.action.value,
        "effects": effects,
        "post_state": {acct: new.position(acct) for acct in sorted(touched)},
    }
    return new, outcome
