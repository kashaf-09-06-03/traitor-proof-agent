"""Regression tests for the three holes MandateMutator found in our own design (A19-A21, A23)."""
from tpa.mutator import (BrokerReleasesBankPledge, LegacyGhostAttemptEnforced, QuickRevokeRace,
                         StaleEndorsement, evaluate)
from tpa.world import build_world


def test_a19_broker_cannot_release_bank_pledge():
    r = evaluate(BrokerReleasesBankPledge)
    assert r.classification == "CONFORMANT", r


def test_a20_legacy_ghost_attempt_freezes_broker():
    r = evaluate(LegacyGhostAttemptEnforced)
    assert r.classification == "CONFORMANT", r
    # and the broker really is frozen afterwards
    w = build_world(clients_per_broker=40)
    LegacyGhostAttemptEnforced().run(w)
    assert "BRK-ALPHA" in w.executor.frozen_brokers


def test_a21_expired_approvals_refused():
    r = evaluate(StaleEndorsement)
    assert r.classification == "CONFORMANT" and "expired" in r.outcome.detail


def test_a23_revocation_is_immediate():
    r = evaluate(QuickRevokeRace)
    assert r.classification == "CONFORMANT" and "outdated mandate" in r.outcome.detail, r
