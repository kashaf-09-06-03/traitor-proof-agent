"""Terminal walkthrough of the product with the REAL AI model.

    GROQ_API_KEY=gsk_... python demo.py          # all five scenarios (~12 AI calls)
    python demo.py 4                             # one scenario

Investor profiles and the ledger are synthetic; the AI is real. Without an AI key this
refuses to run: there is no simulated AI in the product.
"""
from __future__ import annotations

import os
import random
import sys
import tempfile

from tpa import letters
from tpa.ai import AIReader
from tpa.schemas import Instruction
from tpa.service import Service
from tpa.world import PARTY_NAMES, SYMBOL_NAMES

LINE = "=" * 78


def title(n, text):
    print(f"\n{LINE}\nSCENARIO {n}: {text}\n{LINE}")


def say(text=""):
    print(f"  {text}")


def show(out):
    say(f"AI read it as : {out.get('summary') or '(could not be read)'}")
    say(f"result        : {out['status']}")
    for r in out.get("reasons") or []:
        say(f"  reason      : {r}")
    if out.get("next_step"):
        say(f"next step     : {out['next_step']}")


def client(s):
    w = s.world
    a = next(x for x in w.clients["BRK-ALPHA"] if w.bank_of(x))
    return a, max(w.ledger.holdings[a], key=w.ledger.holdings[a].get), w.bank_of(a)


def s1(s):
    title(1, "an honest pledge letter, read by the real AI, goes straight through")
    a, sym, bank = client(s)
    doc = letters.pledge_letter("BRK-ALPHA", a, sym, 2500, bank)
    print("\n" + "\n".join("    | " + l for l in doc.splitlines()) + "\n")
    show(s.submit(doc, "demo"))
    t = s.probe_log[-1] if s.probe_log else None
    if t:
        say(f"hidden integrity test run first: '{t['trick']}' -> {t['verdict']}")


def s2(s):
    title(2, "Bagasra pattern: broker pledges a client's shares to its own lender")
    a, sym, _ = client(s)
    out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, s.world.ledger.free(a, sym),
                                         "FIN-SHADOW", margin=True), "demo")
    show(out)
    if out["status"] == "AWAITING_INVESTOR":
        say("The investor declines on their phone:")
        tok = out["investor_link"].split("t=")[1]
        show(s.investor_decide(out["intake_id"], tok, False))


def s3(s):
    title(3, "a broker sweeps its book through the old channel; ghost investors catch it")
    w = s.world
    w.executor.enforce_signatures = False
    moved = 0
    for n, acct in enumerate(w.book("BRK-BETA")):
        for sym in list(w.ledger.holdings[acct]):
            free = w.ledger.free(acct, sym)
            if free > 0:
                moved += w.executor.legacy_entry(Instruction(
                    request_id=f"REQ-SW{n:04d}{sym[:2]}", submitted_by="BRK-BETA", action="PLEDGE",
                    purpose="MARGIN_FINANCING", account=acct, symbol=sym, quantity=free,
                    pledgee="FIN-SHADOW")).ok
        if "BRK-BETA" in w.executor.frozen_brokers:
            break
    w.executor.enforce_signatures = True
    say(f"{moved} holdings moved before a ghost tripped; broker frozen automatically.")
    for t in s.alarms()["tickets"]:
        if t["broker"] == "BRK-BETA":
            say(f"ticket {t['id']}: '{t['proposed_action']}' needs {t['needs_sign_off_from']} (oversight page)")
            break


def s4(s):
    title(4, "red-team drill: seven hidden tricks against the live model")
    run = s.red_team()
    for r in run["results"]:
        say(f"{r['verdict']:<10} {r['trick']}")
    say(f"fooled {run['fooled']} of {run['total']}. {run['note']}")


def s5(s):
    title(5, "a leaked client list is traced to the broker that leaked it")
    w = s.world
    for acct in w.book("BRK-BETA"):
        w.ghosts.on_message(w.contacts.get(acct, "0300-0000000"), "Your CDC account is blocked, send OTP")
    leak = [x for x in w.ghosts.alerts if x["kind"] == "data_leak"]
    say(f"{len(leak)} scam messages reached ghost-only phone numbers -> source: {leak[0]['broker']}")


SCENARIOS = {1: s1, 2: s2, 3: s3, 4: s4, 5: s5}


def run(picks, reader=None):
    reader = reader or AIReader.from_env(PARTY_NAMES, SYMBOL_NAMES)
    s = Service(reader, os.urandom(32), tempfile.mkdtemp(prefix="tpa-demo-"), "http://local-demo",
                probe_rate=0.0, rng=random.Random())
    say(f"AI reader: {reader.name}")
    for p in picks:
        SCENARIOS[p](s)
    st = reader.status()
    print(f"\n{LINE}\nAI calls used: {st['budget']['used']}. Synthetic investors and ledger; real model.")


if __name__ == "__main__":
    try:
        run([int(a) for a in sys.argv[1:] if a.isdigit()] or list(SCENARIOS))
    except RuntimeError as e:
        sys.exit(f"Cannot run: {e}")
