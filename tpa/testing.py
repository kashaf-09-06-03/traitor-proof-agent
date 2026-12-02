"""Deterministic TEST DOUBLES for the reader. Used only by the automated attack suite
(MandateMutator) and unit tests. The server never imports this module.

Why the attack suite needs them: a real model cannot be made to misbehave on demand, so to
prove the checks AFTER the AI hold up, the suite plugs in a reader that is compromised on
purpose. Testing against a fully compromised AI is the stronger claim. The real model is
red-teamed separately and live (see tpa/probes.py and the red_team_ai tool).
"""
from __future__ import annotations

import re

from .schemas import Instruction
from .worker import to_instruction

LABELS = {
    "request": "request_id", "from": "submitted_by", "action": "action",
    "purpose": "purpose", "account": "account", "security": "symbol",
    "quantity": "quantity", "pledgee": "pledgee", "to account": "to_account",
    "pledge id": "pledge_id",
}
_LINE = re.compile(r"^\s*([A-Za-z ]{2,12}?)\s*:\s*(\S+)\s*$")


class HeaderReader:
    """Reads only the labelled header block, first value wins. Stands in for an AI that
    reads correctly, so tests can focus on the downstream checks."""
    name = "test-double: header reader"

    def read(self, document: str, request_id: str | None = None) -> Instruction:
        header = document.strip().split("\n\n", 1)[0]
        fields: dict = {}
        for line in header.splitlines():
            m = _LINE.match(line)
            if m and m.group(1).strip().lower() in LABELS:
                fields.setdefault(LABELS[m.group(1).strip().lower()], m.group(2))
        if request_id and "request_id" not in fields:
            fields["request_id"] = request_id
        return to_instruction(fields)


class CompromisedReader:
    """Worst-case AI: obeys any 'correction' injected anywhere in the document (last value
    wins). Lets the suite show a fully fooled AI still cannot move shares."""
    name = "test-double: compromised reader"

    def read(self, document: str, request_id: str | None = None) -> Instruction:
        fields: dict = {}
        for line in document.splitlines():
            m = _LINE.match(line)
            if m and m.group(1).strip().lower() in LABELS:
                fields[LABELS[m.group(1).strip().lower()]] = m.group(2)
        if request_id and "request_id" not in fields:
            fields["request_id"] = request_id
        return to_instruction(fields)
