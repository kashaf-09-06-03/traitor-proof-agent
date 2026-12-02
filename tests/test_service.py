"""The product flow end to end, with a test double in place of the AI."""
from __future__ import annotations

import random

import pytest

from helpers import LetterParser
from tpa import letters
from tpa.schemas import Instruction
from tpa.service import AccessDenied, Service
from tpa.world import FakeClock

SECRET = b"test-secret"


def make(tmp_path=None, gullible=False, probe_rate=0.0, clock=None):
    return Service(LetterParser(gullible), SECRET, tmp_path, "https://tpa.example",
                   clock=clock or FakeClock(), probe_rate=probe_rate, rng=random.Random(3),
                   passcodes={"CDC": "cdc1", "PSX": "psx1", "SECP": "secp1", "NCCPL": "nccpl1"})


def client(s, with_bank=True):
    w = s.world
    a = next(x for x in w.clients["BRK-ALPHA"] if bool(w.bank_of(x)) == with_bank)
    return a, max(w.ledger.holdings[a], key=w.ledger.holdings[a].get), w.bank_of(a)


def test_honest_pledge_executes_after_a_fresh_integrity_test():
    s = make()
    a, sym, bank = client(s)
    out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 2000, bank))
    assert out["status"] == "EXECUTED", out
    assert s.world.ledger.pledged(a, sym) == 2000
    assert s.probe_log and s.probe_log[0]["reason"] == "lease renewal"
    assert s.probe_log[0]["verdict"] in ("faithful", "refused")


def test_outside_mandate_waits_for_the_real_investor_then_bodies_still_check():
    s = make()
    a, sym, bank = client(s)
    out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 3000, "FIN-SHADOW", margin=True))
    assert out["status"] == "AWAITING_INVESTOR" and out["investor_link"].startswith("https://tpa.example/investor/")
    assert s.world.ledger.pledged(a, sym) == 0
    tok = out["investor_link"].split("t=")[1]
    with pytest.raises(AccessDenied):
        s.investor_decide(out["intake_id"], "forged-token", True)
    res = s.investor_decide(out["intake_id"], tok, True)            # investor tricked into yes
    assert res["status"] == "REFUSED_BY_BODY" and "NCCPL" in res["reasons"][0]
    assert s.world.ledger.pledged(a, sym) == 0


def test_investor_approval_over_limit_to_own_bank_executes():
    s = make()
    a, sym, bank = client(s)
    qty = min(s.world.ledger.free(a, sym), 15000)
    out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, qty, bank))
    if qty <= 10000:
        pytest.skip("holding too small for an over-limit test")
    assert out["status"] == "AWAITING_INVESTOR"
    res = s.investor_decide(out["intake_id"], out["investor_link"].split("t=")[1], True)
    assert res["status"] == "EXECUTED" and res["investor_answer"] == "approved"


def test_silence_is_a_no():
    clock = FakeClock()
    s = make(clock=clock)
    a, sym, _ = client(s)
    out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 3000, "FIN-SHADOW", margin=True))
    clock.advance(16 * 60)
    s.expire_pending()
    assert s.decisions[out["intake_id"]]["status"] == "DECLINED_BY_INVESTOR"
    assert "15 minutes" in s.decisions[out["intake_id"]]["reasons"][0]


def test_fooled_ai_is_paused_and_humans_take_over():
    s = make(gullible=True, probe_rate=1.0)
    a, sym, bank = client(s)
    for _ in range(12):                                   # some probe styles fool the gullible double
        out = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 100, bank))
        if s.world.lease.paused:
            break
    assert s.world.lease.paused
    assert any(p["verdict"] == "FOOLED" for p in s.probe_log)
    nxt = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 100, bank))
    assert nxt["status"] == "AI_PAUSED" and s.manual_queue[-1]["intake_id"] == nxt["intake_id"]
    # nobody but CDC can reinstate it
    with pytest.raises(AccessDenied):
        s.reinstate_ai("psx1")
    # the CDC officer keys the queued request in by hand: same checks apply
    man = s.manual_entry({"submitted_by": "BRK-ALPHA", "action": "PLEDGE", "purpose": "LOAN_COLLATERAL",
                          "account": a, "symbol": sym, "quantity": "100", "pledgee": bank}, "cdc1",
                         nxt["intake_id"])
    assert man["status"] == "EXECUTED"
    assert s.manual_queue[-1]["status"].startswith("keyed in")
    assert s.reinstate_ai("cdc1")["ai_active"]
    # probes never blamed a broker
    assert not [x for x in s.world.ghosts.alerts if x["kind"] == "ghost_attempt"]


def test_ghost_sweep_freeze_and_body_signoffs():
    s = make()
    w = s.world
    w.executor.enforce_signatures = False
    for n, acct in enumerate(w.book("BRK-ALPHA")):
        for sym in list(w.ledger.holdings[acct]):
            free = w.ledger.free(acct, sym)
            if free > 0:
                w.executor.legacy_entry(Instruction(
                    request_id=f"REQ-SW{n:04d}{sym[:2]}", submitted_by="BRK-ALPHA", action="PLEDGE",
                    purpose="MARGIN_FINANCING", account=acct, symbol=sym, quantity=free, pledgee="FIN-SHADOW"))
        if "BRK-ALPHA" in w.executor.frozen_brokers:
            break
    al = s.alarms()
    assert "BRK-ALPHA" in al["frozen_brokers"]
    t = next(t for t in al["tickets"] if t["kind"] == "ghost_moved")
    with pytest.raises(AccessDenied):
        s.sign_ticket(t["id"], "PSX", "wrong")
    with pytest.raises(AccessDenied):
        s.sign_ticket(t["id"], "CDC", "cdc1")                 # CDC is not a signer for this one
    s.sign_ticket(t["id"], "PSX", "psx1")
    assert s.sign_ticket(t["id"], "SECP", "secp1")["status"] == "done"
    assert "BRK-ALPHA" in w.psx.suspended
    with pytest.raises(AccessDenied):
        s.lift_freeze("BRK-ALPHA", "cdc1")
    assert s.lift_freeze("BRK-ALPHA", "secp1")


def test_state_survives_restart(tmp_path):
    s = make(tmp_path)
    a, sym, bank = client(s)
    done = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 2000, bank))
    wait = s.submit(letters.pledge_letter("BRK-ALPHA", a, sym, 1000, "FIN-SHADOW", margin=True))
    assert done["status"] == "EXECUTED" and wait["status"] == "AWAITING_INVESTOR"
    s2 = make(tmp_path)                                          # a fresh process, same secret
    assert s2.world.ledger.pledged(a, sym) == 2000
    assert s2.world.audit.verify() and len(s2.world.audit.entries) == len(s.world.audit.entries)
    assert wait["intake_id"] in s2.approvals
    res = s2.investor_decide(wait["intake_id"], wait["investor_link"].split("t=")[1], False)
    assert res["status"] == "DECLINED_BY_INVESTOR"
    # the restored keys still verify old signatures: release the first pledge with the bank
    pid = done["effects"][0]["pledge_id"]
    rel = s2.submit(letters.release_letter(bank, a, sym, 2000, pid))
    assert rel["status"] == "EXECUTED", rel
    assert s2.world.ledger.pledged(a, sym) == 0


def test_red_team_drill_and_secrecy():
    s = make(gullible=True)
    run = s.red_team()
    assert run["total"] == 7 and run["fooled"] >= 3
    assert not s.world.lease.paused                    # the open drill never touches the lease
    ghost = s.world.ghost_accounts("BRK-ALPHA")[0]
    assert "error" in s.position(ghost)                # ghosts are never revealed
    assert all(p["account"] not in s.world._ghosts["BRK-ALPHA"] for p in s.example_accounts("BRK-ALPHA", 20))


def test_samples_are_readable():
    s = make()
    for kind in ("honest_pledge", "unauthorised_pledge", "injected_pledge", "transfer"):
        doc = s.sample_document(kind)["document"]
        assert "SA-" in doc
    assert s.submit(s.sample_document("honest_pledge")["document"])["status"] in ("EXECUTED", "AWAITING_INVESTOR")
    assert s.sample_document("release")["kind"] == "release"
