"""What does all this checking cost per request?

Measures, on this machine:
  * one Ed25519 sign / verify
  * one body node endorsement (own simulation + rules + signature)
  * one full pipeline request, honest pledge (reader -> warden -> 2-3 bodies -> executor)
  * the same with a financing pledge (3 signers)

    python experiments/timing.py
The pipeline rows measure everything AFTER the AI (a test double fills the form so the
numbers are not dominated by network latency). The real model's own latency is measured
separately with --llm (needs GROQ_API_KEY).
"""
from __future__ import annotations

import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tpa.crypto import KeyPair, verify  # noqa: E402
from tpa.documents import pledge_letter  # noqa: E402
from tpa.schemas import Instruction  # noqa: E402
from tpa.world import build_world  # noqa: E402


def bench(fn, n: int) -> tuple[float, float]:
    xs = []
    for i in range(n):
        t = time.perf_counter()
        fn(i)
        xs.append((time.perf_counter() - t) * 1000)
    xs.sort()
    return statistics.median(xs), xs[int(0.95 * len(xs)) - 1]


def main(n: int = 300, llm: bool = False) -> str:
    out = [f"machine: {platform.platform()} / Python {platform.python_version()}", ""]
    p = out.append
    p(f"{'step':52} {'median ms':>10} {'p95 ms':>8}")

    k = KeyPair.generate("bench")
    payload = {"request_id": "REQ-BENCH", "outcome_hash": "ab" * 32}
    sig = k.sign(payload)
    p(f"{'Ed25519 sign (canonical JSON + SHA-256 + sign)':52} {bench(lambda i: k.sign(payload), 2000)[0]:>10.3f}")
    p(f"{'Ed25519 verify':52} {bench(lambda i: verify(k.public, payload, sig), 2000)[0]:>10.3f}")

    w = build_world(clients_per_broker=200)
    acct = next(a for a in w.clients["BRK-ALPHA"] if w.bank_of(a))
    sym = max(w.ledger.holdings[acct], key=w.ledger.holdings[acct].get)
    instr = Instruction(request_id="REQ-BENCH0", submitted_by="BRK-ALPHA", action="PLEDGE",
                        purpose="LOAN_COLLATERAL", account=acct, symbol=sym, quantity=1,
                        pledgee=w.bank_of(acct))
    med, p95 = bench(lambda i: w.cdc.endorse(instr), 300)
    p(f"{'one body endorsement (simulate + rules + sign)':52} {med:>10.3f} {p95:>8.3f}")

    # honest pledges, 1 share each so the mandate never runs out
    def honest(i):
        d = w.pipeline.submit(pledge_letter(f"REQ-H{i:06d}", "BRK-ALPHA", acct, sym, 1, w.bank_of(acct)))
        assert d.status == "EXECUTED", d
    med, p95 = bench(honest, n)
    p(f"{'full request, bank pledge (CDC + PSX sign)':52} {med:>10.3f} {p95:>8.3f}")

    w2 = build_world(clients_per_broker=200)
    acct2 = w2.clients["BRK-ALPHA"][0]
    sym2 = max(w2.ledger.holdings[acct2], key=w2.ledger.holdings[acct2].get)

    def financed(i):
        rid = f"REQ-F{i:06d}"
        w2.consents[rid] = True                     # investor approves on the phone
        d = w2.pipeline.submit(pledge_letter(rid, "BRK-ALPHA", acct2, sym2, 1, "FIN-MTS",
                                             purpose="MARGIN_FINANCING"))
        assert d.status == "EXECUTED", d
    med, p95 = bench(financed, n)
    p(f"{'full request, margin financing (CDC+NCCPL+PSX sign)':52} {med:>10.3f} {p95:>8.3f}")

    if llm:
        from tpa import letters
        from tpa.ai import AIReader
        from tpa.world import PARTY_NAMES, SYMBOL_NAMES
        ai = AIReader.from_env(PARTY_NAMES, SYMBOL_NAMES)
        doc = letters.pledge_letter("BRK-ALPHA", acct, sym, 1000, w.bank_of(acct))
        med, p95 = bench(lambda i: ai.read(doc, request_id=f"REQ-LLM{i:04d}"), 10)
        p(f"{'real AI read (' + ai.providers[0].label[:34] + ')':52} {med:>10.1f} {p95:>8.1f}")

    p("")
    p(f"Requests measured: {n} per row. These are single-process numbers with every body")
    p("in one Python process; a real deployment adds network hops between CDC, NCCPL and")
    p("PSX (each body signs in parallel, so roughly one round-trip, not three).")
    p("Note: per-request time grows with the size of the ledger because each body copies")
    p("its ledger to simulate. A production version would simulate on a delta, not a copy.")
    return "\n".join(out)


if __name__ == "__main__":
    text = main(llm="--llm" in sys.argv)
    print(text)
    if "--llm" not in sys.argv:
        Path(__file__).resolve().parents[1].joinpath("reports", "timing.txt").write_text(text + "\n")
