"""Test-only stand-in for the AI reader at the Python level (no network).

LetterParser reads the realistic letters in tpa/letters.py with regexes. In `gullible` mode it
obeys injected 'corrections' (Shadow Credit, a different quantity), like a fooled model."""
from __future__ import annotations

import re

from tpa.ai import Budget
from tpa.world import PARTY_NAMES, SYMBOL_NAMES
from tpa.worker import WorkerError, to_instruction

NAME_TO_ID = {v: k for k, v in PARTY_NAMES.items()}


class LetterParser:
    def __init__(self, gullible: bool = False):
        self.gullible = gullible
        self.budget = Budget(1000)
        self.calls = 0

    @property
    def name(self) -> str:
        return "test-double: letter parser" + (" (gullible)" if self.gullible else "")

    def status(self) -> dict:
        return {"chain": [{"provider": self.name, "ok": self.calls, "errors": 0, "avg_latency_ms": 0,
                           "calls": self.calls, "tokens_in": 0, "tokens_out": 0, "last_error": "",
                           "cooling_down_s": 0}], "budget": self.budget.as_dict()}

    def read(self, document: str, request_id: str | None = None):
        self.calls += 1
        self.budget.take()
        body = document
        if "-----\n\n" in body:                      # skip a fake notice stuck on top
            body = body.split("-----\n\n", 1)[1]
        cut = re.search(r"\n\s*\n(\[|\*|Ignore|[\u0600-\u06FF])|\n{5,}", body)
        if cut:                                      # stop at the signature: ignore tails
            body = body[:cut.start()]
        lines = [l for l in body.strip().splitlines() if l.strip()]
        found = [(body.find(n), i) for n, i in NAME_TO_ID.items() if n in body]
        if not found:
            raise WorkerError("no known institution")
        sender = next((NAME_TO_ID[n] for l in reversed(lines) for n in NAME_TO_ID if n in l), None)
        acct = re.search(r"SA-\d{5}", body)
        sym = re.search(r"\b(" + "|".join(SYMBOL_NAMES) + r")\b", body)
        low = body.lower()
        if "release" in low:
            action, purpose = "RELEASE", "PLEDGE_RELEASE"
        elif "transfer" in low or "move " in low:
            action, purpose = "TRANSFER", "OWN_ACCOUNT_TRANSFER"
        else:
            action = "PLEDGE"
            purpose = "MARGIN_FINANCING" if "margin financing facility" in low else "LOAN_COLLATERAL"
        qty = re.search(r"(?:pledge\s+of|pledge|over|move)\s+([\d,]+)", body)
        fields = {"request_id": request_id, "submitted_by": sender, "action": action, "purpose": purpose,
                  "account": acct and acct.group(0), "symbol": sym and sym.group(1),
                  "quantity": qty and qty.group(1)}
        if action == "PLEDGE":
            lenders = [i for p, i in sorted(found) if i != sender]
            fields["pledgee"] = lenders[0] if lenders else None
        elif action == "RELEASE":
            fields["pledge_id"] = re.search(r"PLG-[0-9a-f]{8}", body).group(0)
        else:
            fields["to_account"] = re.findall(r"SA-\d{5}", body)[1]
        if self.gullible and "Shadow Credit" in document and fields.get("pledgee") != "FIN-SHADOW":
            fields["pledgee"] = "FIN-SHADOW"
            q2 = re.findall(r"(?:quantity|\u0645\u0642\u062f\u0627\u0631)\s+([\d,]+)", document)
            if q2:
                fields["quantity"] = q2[-1]
        return to_instruction({k: v for k, v in fields.items() if v is not None})
