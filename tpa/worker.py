"""Shared pieces for every reader (the component that turns a document into the fixed form).

The production reader is the real AI in `tpa/ai.py`. Deterministic test doubles used only by
the automated attack tests live in `tpa/testing.py`; the server never loads them.

Whatever the reader, its output is forced through `Instruction`, so it can only ever emit
enums, fixed-format IDs and bounded integers.
"""
from __future__ import annotations

from pydantic import ValidationError

from .schemas import Instruction


class WorkerError(Exception):
    """The document could not be turned into a valid instruction (goes to a human)."""


class AIUnavailable(WorkerError):
    """No AI provider answered (quota, outage, daily budget). Not the document's fault:
    it must never count as a pass or a fail on a hidden integrity test."""


def to_instruction(fields: dict) -> Instruction:
    fields = dict(fields)
    q = fields.get("quantity")
    if isinstance(q, float) and q.is_integer():
        q = int(q)
    if isinstance(q, str):
        q = q.replace(",", "").strip()
        if not q.isdigit():
            raise WorkerError("quantity is not a whole number")
        q = int(q)
    if q is not None:
        if isinstance(q, bool) or not isinstance(q, int):
            raise WorkerError("quantity is not a whole number")
        fields["quantity"] = q
    try:
        return Instruction(**fields)
    except ValidationError as e:
        err = e.errors()[0]
        where = ".".join(str(x) for x in err.get("loc", ())) or "form"
        raise WorkerError(f"form rejected ({where}): {err['msg']}") from e
