"""Builds a complete synthetic market: brokers, clients, ghosts, the three bodies,
the pipeline and the watchers, all wired together."""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from .alarms import AlarmHandler
from .audit import AuditLog
from .crypto import KeyPair
from .executor import CDCExecutor
from .ghosts import GhostProgramme
from .lease import LeaseService, ProbeRegistry
from .ledger import Ledger
from .mandates import Mandate, MandateRegistry, Warden, sign_consent, sign_mandate
from .nodes import BodyKeys, CDCNode, NCCPLNode, PSXNode
from .pipeline import Pipeline
from .testing import HeaderReader

BROKERS = ("BRK-ALPHA", "BRK-BETA")
BANKS = ("BANK-MCB", "BANK-HBL")
SYMBOLS = ("HUBC", "ENGRO", "LUCK", "OGDC", "PSO")
REGISTERED_FINANCIERS = {"FIN-MTS": 5_000_000}

# Master data the AI reader is given: how parties and securities are named in letters.
# All brokers and financiers are fictional; bank and company names are used only as
# labels in a synthetic simulation.
PARTY_NAMES = {
    "BRK-ALPHA": "Alpha Securities (Pvt.) Ltd.",
    "BRK-BETA": "Beta Capital Markets (Pvt.) Ltd.",
    "BANK-MCB": "MCB Bank Limited",
    "BANK-HBL": "Habib Bank Limited (HBL)",
    "FIN-MTS": "MTS Finance Ltd. (registered margin financier)",
    "FIN-SHADOW": "Shadow Credit (Pvt.) Ltd.",
}
SYMBOL_NAMES = {
    "HUBC": "The Hub Power Company Limited",
    "ENGRO": "Engro Corporation Limited",
    "LUCK": "Lucky Cement Limited",
    "OGDC": "Oil & Gas Development Company Limited",
    "PSO": "Pakistan State Oil Company Limited",
}


class FakeClock:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@dataclass
class World:
    audit: AuditLog
    registry: MandateRegistry
    investors: dict[str, KeyPair]
    cdc: CDCNode
    nccpl: NCCPLNode
    psx: PSXNode
    executor: CDCExecutor
    probes: ProbeRegistry
    lease: LeaseService
    ghosts: GhostProgramme
    alarms: AlarmHandler
    pipeline: Pipeline
    clock: FakeClock
    clients: dict[str, list[str]] = field(default_factory=dict)     # broker -> real client accounts
    _ghosts: dict[str, list[str]] = field(default_factory=dict)     # broker -> ghost accounts (SECP's secret)
    contacts: dict[str, str] = field(default_factory=dict)          # ghost account -> unique contact
    consents: dict[str, bool] = field(default_factory=dict)         # request_id -> investor says yes

    @property
    def ledger(self) -> Ledger:
        """CDC's live records (the executor replaces its ledger on every commit)."""
        return self.executor.ledger

    def ghost_accounts(self, broker: str) -> list[str]:
        """Only for tests and the demo; in reality only SECP can answer this."""
        return list(self._ghosts.get(broker, []))

    def book(self, broker: str) -> list[str]:
        """Everything a broker sees in its client book: real clients and ghosts, indistinguishable."""
        return sorted(self.clients[broker] + self._ghosts[broker])

    def bank_of(self, account: str) -> str | None:
        m = self.registry.get(account)
        return m.pledgees[0] if m and m.pledgees else None


def build_world(clients_per_broker: int = 200, ghost_fraction: float = 0.02,
                enforce_signatures: bool = True, worker=None, seed: int = 7,
                secret: bytes | None = None, clock=None) -> World:
    """`secret` makes every key deterministic (needed to restore saved state);
    `clock` defaults to a FakeClock for tests; the server passes time.time."""
    rng = random.Random(seed)
    audit, ledger, registry = AuditLog(), Ledger(), MandateRegistry()
    investors: dict[str, KeyPair] = {}
    clients: dict[str, list[str]] = {b: [] for b in BROKERS}
    ghost_accts: dict[str, list[str]] = {b: [] for b in BROKERS}
    contacts: dict[str, str] = {}
    n_ghosts = max(1, round(clients_per_broker * ghost_fraction))
    seq = 10000

    for broker in BROKERS:
        roles = [False] * clients_per_broker + [True] * n_ghosts
        rng.shuffle(roles)                        # ghosts are scattered through the book
        for is_ghost in roles:
            acct = f"SA-{seq}"; seq += 1
            ledger.open_account(acct, broker, owner=("ghost" if is_ghost else f"client-{acct}"))
            key = KeyPair.generate(acct, secret)
            investors[acct] = key
            registry.enrol(acct, key.public)
            if is_ghost:
                # dormant, large, idle: exactly what a dishonest broker reaches for
                for sym in rng.sample(SYMBOLS, 2):
                    ledger.credit(acct, sym, rng.randrange(50_000, 200_000, 1000))
                m = Mandate(acct, 1, allow_release=False)            # never pledge, never transfer
                ghost_accts[broker].append(acct)
                contacts[acct] = f"0300-555-{seq:04d}"
            else:
                for sym in rng.sample(SYMBOLS, rng.randint(1, 3)):
                    ledger.credit(acct, sym, rng.randrange(1_000, 60_000, 500))
                if rng.random() < 0.4:
                    m = Mandate(acct, 1, allow_pledge=True, pledgees=(rng.choice(BANKS),),
                                max_pledge_qty=10_000)
                else:
                    m = Mandate(acct, 1)                            # nothing pre-authorised
                clients[broker].append(acct)
            assert registry.register(sign_mandate(key, m))

    clock = clock or FakeClock()

    def version(account: str) -> int:
        m = registry.get(account)
        return m.version if m else 0

    common = {"clock": clock, "mandate_version": version}
    cdc = CDCNode(ledger.copy(), registry, KeyPair.generate("CDC", secret), **common)
    nccpl = NCCPLNode(ledger.copy(), dict(REGISTERED_FINANCIERS), KeyPair.generate("NCCPL", secret), **common)
    psx = PSXNode(ledger.copy(), key=KeyPair.generate("PSX", secret), **common)
    executor = CDCExecutor(ledger, BodyKeys.of(cdc, nccpl, psx), audit, enforce_signatures,
                           mandate_version=version, clock=clock)
    probes = ProbeRegistry()
    lease = LeaseService(audit, probes, clock=clock)
    ghosts = GhostProgramme(audit, probes,
                            hashlib.sha256(b"tpa-ghost-v1|" + secret).digest() if secret else None)
    for broker, accts in ghost_accts.items():
        for a in accts:
            ghosts.enrol(a, broker, contacts[a])
    alarms = AlarmHandler(executor, psx, audit, clock=clock)

    world_ref: dict = {}

    def investor_app(instr, reasons):
        if world_ref["w"].consents.get(instr.request_id):
            return sign_consent(investors[instr.account], instr)
        return None                                                 # honest investors decline

    pipeline = Pipeline(worker or HeaderReader(), lease, Warden(registry), registry,
                        [cdc, nccpl, psx], executor, audit, investor_app)

    def sync_all(_event):
        for node in (cdc, nccpl, psx):
            node.sync(executor.ledger)

    executor.subscribers += [sync_all, ghosts.on_movement]
    pipeline.attempt_listeners.append(ghosts.on_attempt)
    executor.refusal_listeners.append(ghosts.on_attempt)
    ghosts.listeners.append(alarms.on_alert)
    lease.listeners.append(alarms.on_alert)

    w = World(audit, registry, investors, cdc, nccpl, psx, executor, probes, lease,
              ghosts, alarms, pipeline, clock, clients, ghost_accts, contacts)
    world_ref["w"] = w
    return w
