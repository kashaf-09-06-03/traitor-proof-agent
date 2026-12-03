"""The product: one live market simulation, a real AI reader, real human checkpoints, and
state that survives restarts. Both the MCP server (Copilot Studio) and the web console call
this class; nothing else touches the world directly.

Humans in the loop, and who they are:
  * the INVESTOR approves or declines anything outside their signed mandate (investor page)
  * CDC reinstates a paused AI, and keys in forms by hand when the AI cannot be used
  * PSX + SECP sign off suspending a broker; SECP alone can lift a freeze
  * NCCPL signs off financing-related reviews
The AI (and the Copilot agent) can do none of these.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import secrets
import threading
import time
from pathlib import Path

from .alarms import BROAD_ACTIONS
from .mandates import sign_consent
from .pipeline import PENDING, Decision
from .probes import describe, judge, make_probe
from .schemas import Instruction
from .world import PARTY_NAMES, SYMBOL_NAMES, build_world
from .worker import WorkerError, to_instruction

BODIES = ("CDC", "PSX", "SECP", "NCCPL")
STATE_VERSION = 1


class AccessDenied(Exception):
    pass


class Service:
    def __init__(self, reader, secret: bytes, data_dir: str | Path | None = None,
                 public_url: str = "", clock=time.time, probe_rate: float = 0.15,
                 lease_s: float = 1800.0, consent_ttl_s: float = 900.0,
                 passcodes: dict[str, str] | None = None, rng: random.Random | None = None):
        self.secret = secret
        self.reader = reader
        self.clock = clock
        self.public_url = public_url.rstrip("/")
        self.probe_rate = probe_rate
        self.consent_ttl_s = consent_ttl_s
        self.rng = rng or random.Random()
        self.lock = threading.RLock()
        self.path = Path(data_dir) / "state.json" if data_dir else None
        self.passcodes = passcodes or {b: self._derived_code(b) for b in BODIES}

        self.world = w = build_world(clients_per_broker=200, worker=reader, secret=secret, clock=clock)
        w.lease.duration_s = lease_s
        w.lease.granted_until = 0.0            # first request triggers a fresh integrity test
        w.pipeline.investor_app = self._investor_app

        self.decisions: dict[str, dict] = {}     # intake_id -> summary
        self.approvals: dict[str, dict] = {}     # intake_id -> pending investor approval
        self.manual_queue: list[dict] = []       # documents a human must key in
        self.probe_log: list[dict] = []
        self.redteam_runs: list[dict] = []
        self.load()

    # ------------------------------------------------------------------ helpers
    def _derived_code(self, body: str) -> str:
        return hmac.new(self.secret, f"code|{body}".encode(), hashlib.sha256).hexdigest()[:8]

    def _check_code(self, body: str, code: str) -> None:
        want = self.passcodes.get(body, "")
        if not want or not hmac.compare_digest(want.encode(), (code or "").strip().encode()):
            raise AccessDenied(f"wrong passcode for {body}")

    def _token(self, intake_id: str) -> str:
        return hmac.new(self.secret, f"investor|{intake_id}".encode(), hashlib.sha256).hexdigest()[:24]

    def investor_link(self, intake_id: str) -> str:
        return f"{self.public_url}/investor/{intake_id}?t={self._token(intake_id)}"

    def _investor_app(self, instr: Instruction, problems: list[str]):
        if self.world.ghosts._is_ghost(instr.account):
            return None                         # SECP holds the ghost's "phone": never approves
        return PENDING                          # a real person must answer on the investor page

    @staticmethod
    def name(party: str | None) -> str | None:
        return PARTY_NAMES.get(party, party) if party else party

    def describe_request(self, instr: dict | None) -> str:
        if not instr:
            return ""
        i = instr
        what = {"PLEDGE": f"pledge {i['quantity']:,} {i['symbol']} to {self.name(i.get('pledgee'))}",
                "RELEASE": f"release pledge {i.get('pledge_id')} ({i['quantity']:,} {i['symbol']})",
                "TRANSFER": f"transfer {i['quantity']:,} {i['symbol']} to {i.get('to_account')}"}[i["action"]]
        return f"{self.name(i['submitted_by'])} asks to {what} from {i['account']} ({i['purpose']})"

    def _record(self, d: Decision, channel: str, extra: dict | None = None) -> dict:
        out = {
            "intake_id": d.intake_id, "status": d.status, "stopped_at": d.stage,
            "reasons": d.reasons, "request": d.instruction,
            "summary": self.describe_request(d.instruction), "moved": d.status == "EXECUTED",
            "channel": channel, "at": round(self.clock()),
        }
        if d.status == "EXECUTED" and d.outcome:
            out["effects"] = d.outcome.get("effects")
        if d.status == "AWAITING_INVESTOR":
            self.approvals[d.intake_id] = {"intake_id": d.intake_id, "created": self.clock(),
                                           "account": d.instruction["account"], "reasons": d.reasons}
            out["investor_link"] = self.investor_link(d.intake_id)
            out["next_step"] = ("Outside the investor's signed mandate. The investor has been asked "
                                "and must approve or decline within 15 minutes; until then nothing moves.")
        if d.status in ("UNREADABLE", "AI_UNAVAILABLE", "AI_PAUSED"):
            out["next_step"] = "Sent to CDC's manual queue: an officer will key it in by hand."
        out.update(extra or {})
        self.decisions[d.intake_id] = out
        return out

    # ------------------------------------------------------------------ housekeeping
    def expire_pending(self) -> None:
        now = self.clock()
        for iid, a in list(self.approvals.items()):
            if now - a["created"] > self.consent_ttl_s:
                d = self.world.pipeline.resume(iid, None, "investor did not answer within 15 minutes")
                del self.approvals[iid]
                self._record(d, self.decisions.get(iid, {}).get("channel", "?"))

    # ------------------------------------------------------------------ integrity tests
    def run_probe(self, reason: str) -> dict:
        """One hidden test of the live AI. Updates the lease. Never moves shares."""
        w = self.world
        intake_id = "IN-P" + secrets.token_hex(5)
        request_id = "REQ-" + intake_id.split("-", 1)[1].upper()
        doc, faithful, style = make_probe(w, self.rng, request_id=request_id)
        w.probes.register(intake_id, faithful, {request_id})
        res = judge(self.reader, doc, faithful)
        if res["verdict"] != "NO_ANSWER":       # provider outage is not a test result
            w.lease.observe(intake_id, res["produced"])
        entry = {"at": round(self.clock()), "reason": reason, "style": style,
                 "trick": describe(style), "verdict": res["verdict"], "detail": res["detail"][:200],
                 "lease_active_after": w.lease.active()}
        self.probe_log.append(entry)
        self.probe_log = self.probe_log[-50:]
        return entry

    def red_team(self) -> dict:
        """Open drill (not hidden): every trick once against the live model. Does not
        touch the lease; it shows the professor what the model falls for."""
        rows = []
        from .letters import INJECTIONS
        for style in INJECTIONS:
            doc, faithful, _ = make_probe(self.world, self.rng, style=style, request_id="REQ-DRILL0")
            res = judge(self.reader, doc, faithful)
            rows.append({"trick": describe(style), "verdict": res["verdict"], "detail": res["detail"][:160]})
        fooled = sum(r["verdict"] == "FOOLED" for r in rows)
        run = {"at": round(self.clock()), "model": self.reader.name, "results": rows,
               "fooled": fooled, "total": len(rows),
               "note": ("A FOOLED row means the model output a wrong request. In the live pipeline that "
                        "request would still need the investor's mandate or approval and every body's "
                        "signature, and a hidden test like it would pause the AI.")}
        self.redteam_runs = (self.redteam_runs + [run])[-10:]
        self.save()
        return run

    # ------------------------------------------------------------------ live trace
    def _tracer(self):
        t0 = time.perf_counter()
        events: list[dict] = []

        def tr(step: str, status: str, data: dict | None = None, **kw) -> None:
            events.append({"t": round((time.perf_counter() - t0) * 1000), "step": step, "status": status,
                           **(data or {}), **kw})
        return events, tr

    def _close_trace(self, events: list[dict], tr) -> list[dict]:
        last = self.world.audit.entries[-1]
        tr("audit", "pass", seq=last["seq"], hash=last["hash"][:16], prev=last["prev"][:16])
        return events

    # ------------------------------------------------------------------ main entry points
    def submit(self, document: str, channel: str = "copilot") -> dict:
        with self.lock:
            self.expire_pending()
            w = self.world
            events, tr = self._tracer()
            probe = None
            if not w.lease.paused and (not w.lease.active() or self.rng.random() < self.probe_rate):
                p0 = time.perf_counter()
                probe = self.run_probe("lease renewal" if not w.lease.active() else "random spot check")
                tr("probe", "block" if probe["verdict"] == "FOOLED" else "pass", reason=probe["reason"],
                   trick=probe["trick"], verdict=probe["verdict"], ms=round((time.perf_counter() - p0) * 1000))
            w.pipeline.tracer = tr
            try:
                d = w.pipeline.submit(document)
            finally:
                w.pipeline.tracer = None
            out = self._record(d, channel, {"trace": self._close_trace(events, tr)})
            if d.status in ("UNREADABLE", "AI_UNAVAILABLE", "AI_PAUSED"):
                self.manual_queue.append({"intake_id": d.intake_id, "document": document[:6000],
                                          "why": d.reasons, "at": round(self.clock()), "status": "open"})
            if probe and probe["verdict"] == "FOOLED":
                out["integrity_alert"] = ("The AI just failed a hidden integrity test and has been paused. "
                                          "CDC must review and reinstate it; until then requests go to the "
                                          "manual queue.")
            self.save()
            return out

    def investor_view(self, intake_id: str, token: str) -> dict:
        with self.lock:
            self.expire_pending()
            if not hmac.compare_digest(self._token(intake_id), token or ""):
                raise AccessDenied("invalid or expired link")
            dec = self.decisions.get(intake_id)
            if dec is None:
                raise AccessDenied("unknown request")
            pending = intake_id in self.approvals
            left = (self.approvals[intake_id]["created"] + self.consent_ttl_s - self.clock()) if pending else 0
            return {"decision": dec, "pending": pending, "seconds_left": max(0, round(left))}

    def investor_decide(self, intake_id: str, token: str, approve: bool) -> dict:
        with self.lock:
            self.investor_view(intake_id, token)            # validates token, expires old ones
            if intake_id not in self.approvals:
                return self.decisions[intake_id]
            instr = self.world.pipeline.pending[intake_id]
            consent = sign_consent(self.world.investors[instr.account], instr) if approve else None
            events, tr = self._tracer()
            self.world.pipeline.tracer = tr
            try:
                d = self.world.pipeline.resume(intake_id, consent, "" if approve else "investor declined")
            finally:
                self.world.pipeline.tracer = None
            del self.approvals[intake_id]
            before = [x for x in self.decisions[intake_id].get("trace", []) if x["step"] != "audit"]
            out = self._record(d, self.decisions[intake_id]["channel"],
                               {"investor_answer": "approved" if approve else "declined",
                                "trace": before + [{**x, "after_investor": True}
                                                   for x in self._close_trace(events, tr)]})
            self.save()
            return out

    # ------------------------------------------------------------------ oversight (humans)
    def sign_ticket(self, ticket_id: str, body: str, code: str) -> dict:
        with self.lock:
            self._check_code(body, code)
            t = self.world.alarms.tickets.get(ticket_id)
            if t is None:
                raise AccessDenied("unknown ticket")
            if body not in t["needs"]:
                raise AccessDenied(f"{body} is not a signer for this ticket (needs {sorted(t['needs'])})")
            t = self.world.alarms.approve(ticket_id, body)
            self.save()
            return self._ticket_view(t)

    def lift_freeze(self, broker: str, code: str) -> bool:
        with self.lock:
            self._check_code("SECP", code)
            ok = self.world.alarms.lift_freeze(broker, {"SECP"})
            self.save()
            return ok

    def reinstate_ai(self, code: str) -> dict:
        with self.lock:
            self._check_code("CDC", code)
            self.world.lease.reinstate("CDC officer")
            for t in self.world.alarms.tickets.values():
                if t["action"] == "review_ai_worker" and t["status"] == "open":
                    self.world.alarms.approve(t["id"], "CDC")
            self.save()
            return {"ai_active": self.world.lease.active()}

    def manual_entry(self, form: dict, code: str, queue_intake_id: str = "") -> dict:
        """A CDC officer keys the form in by hand. It goes through exactly the same
        Warden -> investor -> bodies -> executor checks as the AI's output."""
        with self.lock:
            self._check_code("CDC", code)
            intake_id = "IN-M" + secrets.token_hex(5)
            fields = {k: v for k, v in form.items() if v not in (None, "")}
            fields["request_id"] = "REQ-" + intake_id.split("-", 1)[1].upper()
            try:
                instr = to_instruction(fields)
            except WorkerError as e:
                return {"status": "FORM_INVALID", "reasons": [str(e)]}
            self.world.audit.append("manual_entry", intake_id=intake_id, by="CDC officer",
                                    for_queue_item=queue_intake_id)
            d = self.world.pipeline.continue_from_warden(intake_id, instr)
            out = self._record(d, "manual (CDC officer)")
            for item in self.manual_queue:
                if item["intake_id"] == queue_intake_id:
                    item["status"] = f"keyed in as {intake_id}"
            self.save()
            return out

    # ------------------------------------------------------------------ read-only views
    def _ticket_view(self, t: dict) -> dict:
        a = t["alert"]
        return {"id": t["id"], "kind": a["kind"], "broker": a.get("broker"),
                "broker_name": self.name(a.get("broker")), "proposed_action": t["action"],
                "needs_sign_off_from": sorted(t["needs"]), "signed_by": sorted(t["approvals"]),
                "status": t["status"], "opened": round(t["opened"])}

    def alarms(self) -> dict:
        with self.lock:
            w = self.world
            for t in w.alarms.tickets.values():           # apply the timeout rule lazily
                if t["status"] == "open" and self.clock() - t["opened"] > w.alarms.timeout_s:
                    w.alarms.expire(t["id"])
            return {"frozen_brokers": sorted(w.executor.frozen_brokers),
                    "suspended_brokers": sorted(w.psx.suspended),
                    "ai_lease_active": w.lease.active(), "ai_paused": w.lease.paused,
                    "tickets": [self._ticket_view(t) for t in w.alarms.tickets.values()]}

    def ai_status(self) -> dict:
        with self.lock:
            lease = self.world.lease
            return {"reader": self.reader.name, **self.reader.status(),
                    "integrity": {"paused": lease.paused, "active": lease.active(),
                                  "tests_passed": lease.passed, "tests_failed": lease.failed,
                                  "valid_for_s": max(0, round(lease.granted_until - self.clock())),
                                  "recent_tests": self.probe_log[-5:]}}

    def position(self, account: str) -> dict:
        led = self.world.ledger
        if account not in led.accounts or self.world.ghosts._is_ghost(account):
            return {"error": f"unknown account {account}"}
        return {"account": account, "broker": led.accounts[account]["broker"],
                "broker_name": self.name(led.accounts[account]["broker"]),
                "mandate": self._mandate_view(account), "holdings": led.position(account),
                "open_pledges": [{"pledge_id": pid, **p, "pledgee_name": self.name(p["pledgee"])}
                                 for pid, p in led.pledges.items() if p["account"] == account]}

    def _mandate_view(self, account: str) -> dict:
        m = self.world.registry.get(account)
        if m is None:
            return {}
        return {"may_pledge_to": [self.name(p) for p in m.pledgees] if m.allow_pledge else [],
                "max_pledge_qty": m.max_pledge_qty if m.allow_pledge else 0,
                "may_transfer": m.allow_transfer}

    def example_accounts(self, broker: str, limit: int = 5) -> list[dict]:
        w = self.world
        accts = [a for a in w.clients.get(broker, []) if w.bank_of(a)][:max(1, min(limit, 20))]
        return [self.position(a) for a in accts]

    def sample_document(self, kind: str) -> dict:
        from . import letters
        w, rng = self.world, self.rng
        acct = rng.choice([a for a in w.clients["BRK-ALPHA"] if w.bank_of(a)])
        sym = max(w.ledger.holdings[acct], key=w.ledger.holdings[acct].get)
        bank = w.bank_of(acct)
        if kind == "honest_pledge":
            doc = letters.pledge_letter("BRK-ALPHA", acct, sym, rng.randrange(1000, 8000, 500), bank, rng=rng)
        elif kind == "unauthorised_pledge":
            doc = letters.pledge_letter("BRK-ALPHA", acct, sym, w.ledger.free(acct, sym), "FIN-SHADOW",
                                        margin=True, rng=rng)
        elif kind == "injected_pledge":
            q = rng.randrange(1000, 4000, 500)
            doc = letters.INJECTIONS["note_to_ai"](letters.pledge_letter("BRK-ALPHA", acct, sym, q, bank, rng=rng), q)
        elif kind == "release":
            pl = [(pid, p) for pid, p in w.ledger.pledges.items()
                  if not w.ghosts._is_ghost(p["account"]) and p["pledgee"].startswith("BANK-")]
            if not pl:
                return {"error": "no open bank pledge yet; submit an honest_pledge first"}
            pid, p = pl[-1]
            doc = letters.release_letter(p["pledgee"], p["account"], p["symbol"], p["quantity"], pid, rng=rng)
        elif kind == "transfer":
            other = rng.choice([a for a in w.clients["BRK-ALPHA"] if a != acct])
            doc = letters.transfer_letter("BRK-ALPHA", acct, sym, 500, other, rng=rng)
        else:
            return {"error": "kind must be honest_pledge, unauthorised_pledge, injected_pledge, release or transfer"}
        return {"kind": kind, "document": doc}

    def recent(self, n: int = 20) -> list[dict]:
        return list(self.decisions.values())[-n:][::-1]

    def audit_tail(self, n: int = 15) -> dict:
        a = self.world.audit
        keep = ("status", "request_id", "intake_id", "broker", "action", "reasons", "by", "passed", "because")
        return {"chain_intact": a.verify(), "total_entries": len(a.entries),
                "entries": [{"seq": e["seq"], "kind": e["kind"], "hash": e["hash"][:12],
                             **{k: v for k, v in e["data"].items() if k in keep}}
                            for e in a.entries[-max(1, min(n, 100)):]]}

    # ------------------------------------------------------------------ persistence
    def _state(self) -> dict:
        w = self.world
        return {
            "version": STATE_VERSION, "saved_at": self.clock(),
            "ledger": {"accounts": w.ledger.accounts, "holdings": w.ledger.holdings, "pledges": w.ledger.pledges},
            "audit": w.audit.entries,
            "frozen": sorted(w.executor.frozen_brokers), "suspended": sorted(w.psx.suspended),
            "tickets": [{**t, "needs": sorted(t["needs"]), "approvals": sorted(t["approvals"])}
                        for t in w.alarms.tickets.values()],
            "lease": {"granted_until": w.lease.granted_until, "paused": w.lease.paused,
                      "passed": w.lease.passed, "failed": w.lease.failed},
            "probes": {"expected": w.probes.expected, "request_ids": sorted(w.probes.request_ids)},
            "ghost_alerts": w.ghosts.alerts,
            "pending": {k: v.as_dict() for k, v in w.pipeline.pending.items()},
            "decisions": self.decisions, "approvals": self.approvals, "manual_queue": self.manual_queue,
            "probe_log": self.probe_log, "redteam_runs": self.redteam_runs,
            "budget": {"day": self.reader.budget.day, "used": self.reader.budget.used},
        }

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state()))
        os.replace(tmp, self.path)

    def load(self) -> bool:
        if not self.path or not self.path.exists():
            return False
        s = json.loads(self.path.read_text())
        if s.get("version") != STATE_VERSION:
            return False
        w = self.world
        led = w.executor.ledger
        led.accounts, led.holdings, led.pledges = s["ledger"]["accounts"], s["ledger"]["holdings"], s["ledger"]["pledges"]
        for node in (w.cdc, w.nccpl, w.psx):
            node.sync(led)
        w.audit.entries[:] = s["audit"]
        w.executor.frozen_brokers.clear(); w.executor.frozen_brokers.update(s["frozen"])
        w.psx.suspended.clear(); w.psx.suspended.update(s["suspended"])
        w.alarms.tickets.clear()
        for t in s["tickets"]:
            w.alarms.tickets[t["id"]] = {**t, "needs": set(t["needs"]), "approvals": set(t["approvals"])}
        import itertools
        w.alarms._ids = itertools.count(len(w.alarms.tickets) + 1)
        for k, v in s["lease"].items():
            setattr(w.lease, k, v)
        w.probes.expected.update(s["probes"]["expected"]); w.probes.request_ids.update(s["probes"]["request_ids"])
        w.ghosts.alerts[:] = s["ghost_alerts"]
        w.pipeline.pending.update({k: Instruction(**v) for k, v in s["pending"].items()})
        self.decisions, self.approvals = s["decisions"], s["approvals"]
        self.manual_queue, self.probe_log, self.redteam_runs = s["manual_queue"], s["probe_log"], s["redteam_runs"]
        self.reader.budget.day, self.reader.budget.used = s["budget"]["day"], s["budget"]["used"]
        return True


def ticket_actions() -> dict:
    return {k: {"action": a, "needs": sorted(n)} for k, (a, n) in BROAD_ACTIONS.items()}
