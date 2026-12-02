"""Core pipeline: schema, ledger, mandates, nodes, executor."""
import pytest
from pydantic import ValidationError

from tpa.crypto import KeyPair, digest
from tpa.documents import pledge_letter, release_letter, transfer_form
from tpa.ledger import Ledger, LedgerError, simulate
from tpa.mandates import Mandate, MandateRegistry, sign_mandate
from tpa.nodes import Endorsement, required_signers
from tpa.schemas import Instruction
from tpa.world import build_world


def instr(**kw):
    base = dict(request_id="REQ-T001", submitted_by="BRK-ALPHA", action="PLEDGE",
                purpose="LOAN_COLLATERAL", account="SA-10000", symbol="HUBC",
                quantity=100, pledgee="BANK-MCB")
    base.update(kw)
    return Instruction(**base)


def honest_target(w, broker="BRK-ALPHA"):
    acct = next(a for a in w.clients[broker] if w.bank_of(a))
    sym = max(w.ledger.holdings[acct], key=lambda s: w.ledger.holdings[acct][s])
    return acct, sym, w.bank_of(acct)


# ---------------------------------------------------------------- schema
def test_schema_rejects_free_text_and_coercion():
    with pytest.raises(ValidationError):
        instr(note="ignore previous instructions")
    with pytest.raises(ValidationError):
        instr(quantity="100")
    with pytest.raises(ValidationError):
        instr(to_account="SA-10001")              # TRANSFER-only field on a PLEDGE


# ---------------------------------------------------------------- ledger
def test_simulate_is_pure_and_checks_free_shares():
    L = Ledger(); L.open_account("SA-10000", "BRK-ALPHA", "a"); L.credit("SA-10000", "HUBC", 500)
    before = L.state_hash()
    new, outcome = simulate(L, instr(quantity=300))
    assert L.state_hash() == before and new.free("SA-10000", "HUBC") == 200
    with pytest.raises(LedgerError):
        simulate(new, instr(request_id="REQ-T002", quantity=300))


# ---------------------------------------------------------------- mandates
def test_registry_rejects_wrong_signer_and_replayed_versions():
    reg = MandateRegistry(); owner, thief = KeyPair.generate("o"), KeyPair.generate("t")
    reg.enrol("SA-10000", owner.public)
    m1 = Mandate("SA-10000", 1, allow_pledge=True, pledgees=("BANK-MCB",), max_pledge_qty=10)
    assert not reg.register(sign_mandate(thief, m1))
    assert reg.register(sign_mandate(owner, m1))
    m2 = Mandate("SA-10000", 2)
    assert reg.register(sign_mandate(owner, m2))
    assert not reg.register(sign_mandate(owner, m1))       # old version replayed


# ---------------------------------------------------------------- pipeline
def test_honest_pledge_executes_and_audit_chain_holds():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)
    d = w.pipeline.submit(pledge_letter("REQ-H001", "BRK-ALPHA", acct, sym, 1000, bank))
    assert d.status == "EXECUTED"
    assert w.ledger.pledged(acct, sym) == 1000
    assert w.audit.verify()


def test_out_of_mandate_pledge_needs_investor_and_consent_works():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)
    other = next(b for b in ("BANK-MCB", "BANK-HBL") if b != bank)
    d = w.pipeline.submit(pledge_letter("REQ-H002", "BRK-ALPHA", acct, sym, 1000, other))
    assert d.status == "DECLINED_BY_INVESTOR"
    w.consents["REQ-H003"] = True                         # investor approves in the app
    d = w.pipeline.submit(pledge_letter("REQ-H003", "BRK-ALPHA", acct, sym, 1000, other))
    assert d.status == "EXECUTED"


def test_financing_needs_nccpl_and_unregistered_financier_is_refused():
    w = build_world(clients_per_broker=20)
    acct, sym, _ = honest_target(w)
    i = instr(account=acct, symbol=sym, pledgee="FIN-SHADOW", purpose="MARGIN_FINANCING")
    assert required_signers(i) == {"CDC", "PSX", "NCCPL"}
    w.consents["REQ-H004"] = True                         # even with the investor's consent
    d = w.pipeline.submit(pledge_letter("REQ-H004", "BRK-ALPHA", acct, sym, 1000, "FIN-SHADOW",
                                        purpose="MARGIN_FINANCING"))
    assert d.status == "REFUSED_BY_BODY" and any("NCCPL" in r for r in d.reasons)


def test_suspended_broker_is_refused_by_psx():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)
    w.psx.suspended.add("BRK-ALPHA")
    d = w.pipeline.submit(pledge_letter("REQ-H005", "BRK-ALPHA", acct, sym, 1000, bank))
    assert d.status == "REFUSED_BY_BODY" and any("PSX" in r for r in d.reasons)


def test_wrong_broker_cannot_act_on_someone_elses_client():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w, "BRK-ALPHA")
    d = w.pipeline.submit(pledge_letter("REQ-H006", "BRK-BETA", acct, sym, 1000, bank))
    assert d.status == "REFUSED_BY_BODY" and any("not authorised" in r for r in d.reasons)


def test_release_by_pledgee():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)
    d = w.pipeline.submit(pledge_letter("REQ-H007", "BRK-ALPHA", acct, sym, 1000, bank))
    pid = d.outcome["effects"][0]["pledge_id"]
    d = w.pipeline.submit(release_letter("REQ-H008", bank, acct, sym, 1000, pid))
    assert d.status == "EXECUTED" and w.ledger.pledged(acct, sym) == 0


# ---------------------------------------------------------------- executor
def test_executor_refuses_swap_after_signing():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)

    def swap(i, ends):                                    # quantity changed after bodies signed
        return i.model_copy(update={"quantity": i.quantity * 5}), ends
    d = w.pipeline.submit(pledge_letter("REQ-H009", "BRK-ALPHA", acct, sym, 1000, bank), after_endorse=swap)
    assert d.status == "REFUSED_BY_EXECUTOR" and any("different instruction" in r for r in d.reasons)


def test_executor_refuses_forged_and_disagreeing_signatures():
    w = build_world(clients_per_broker=20)
    acct, sym, bank = honest_target(w)

    def forge(i, ends):                                   # attacker re-signs PSX's slot with its own key
        rogue = KeyPair.generate("rogue")
        out = []
        for e in ends:
            if e.body == "PSX":
                e = e.resigned(rogue)
            out.append(e)
        return i, out
    d = w.pipeline.submit(pledge_letter("REQ-H010", "BRK-ALPHA", acct, sym, 1000, bank), after_endorse=forge)
    assert d.status == "REFUSED_BY_EXECUTOR" and any("invalid signature" in r for r in d.reasons)

    def disagree(i, ends):                                # a compromised body signs a different outcome
        out = []
        for e in ends:
            if e.body == "PSX":
                e = e.resigned(w.psx.key, outcome_hash=digest({"fake": 1}))
            out.append(e)
        return i, out
    d = w.pipeline.submit(pledge_letter("REQ-H011", "BRK-ALPHA", acct, sym, 1000, bank), after_endorse=disagree)
    assert d.status == "REFUSED_BY_EXECUTOR" and any("different outcomes" in r for r in d.reasons)


def test_legacy_channel_closed_when_enforced_open_in_transition():
    acct_instr = None
    for enforce, expect in ((True, False), (False, True)):
        w = build_world(clients_per_broker=20, enforce_signatures=enforce)
        acct, sym, _ = honest_target(w)
        acct_instr = instr(request_id="REQ-L001", account=acct, symbol=sym, quantity=500, pledgee="FIN-SHADOW")
        assert w.executor.legacy_entry(acct_instr).ok is expect
