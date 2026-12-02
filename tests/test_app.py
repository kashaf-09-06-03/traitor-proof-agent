"""Web console + MCP endpoint, through Starlette's test client (AI replaced by a test double)."""
from __future__ import annotations

import importlib
import json
import re

import pytest
from starlette.testclient import TestClient

from helpers import LetterParser
from tpa import letters


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TPA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TPA_API_KEY", "k-test")
    monkeypatch.setenv("TPA_SECRET", "s-test")
    for b, c in {"CDC": "c1", "PSX": "p1", "SECP": "s1", "NCCPL": "n1"}.items():
        monkeypatch.setenv(f"TPA_CODE_{b}", c)
    monkeypatch.setenv("TPA_PROBE_RATE", "0")
    import server.app as appmod
    appmod = importlib.reload(appmod)
    svc = appmod.start(reader=LetterParser())
    with TestClient(appmod.app) as c:
        yield c, svc, appmod


def mcp_call(c, name, args=None, key="k-test"):
    r = c.post("/mcp", headers={"X-API-Key": key, "Accept": "application/json, text/event-stream",
                                "Content-Type": "application/json"},
               json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": name, "arguments": args or {}}})
    return r


def test_mcp_requires_key(env):
    c, _, _ = env
    assert mcp_call(c, "ai_status", key="wrong").status_code == 401
    assert c.get("/health").json() == {"ok": True}


def test_mcp_submit_and_investor_page_flow(env):
    c, svc, _ = env
    doc = mcp_call(c, "sample_document", {"kind": "unauthorised_pledge"})
    assert doc.status_code == 200, doc.text
    text = json.loads(doc.json()["result"]["content"][0]["text"])["document"]
    r = mcp_call(c, "submit_request", {"document": text})
    out = json.loads(r.json()["result"]["content"][0]["text"])
    assert out["status"] == "AWAITING_INVESTOR"
    path = out["investor_link"].split("://", 1)[1].split("/", 1)[1]
    page = c.get("/" + path)
    assert "Someone wants to use your shares" in page.text and "Approve anyway" in page.text
    tok = re.search(r"t=([0-9a-f]+)", out["investor_link"]).group(1)
    done = c.post(f"/investor/{out['intake_id']}", data={"t": tok, "answer": "decline"}, follow_redirects=True)
    assert "the investor said no" in done.text
    assert c.post(f"/investor/{out['intake_id']}", data={"t": "bad", "answer": "approve"}).text.count("invalid") == 1


def test_pages_render_and_escape_attacker_text(env):
    c, svc, _ = env
    svc.submit("<script>alert(1)</script> nothing readable here")
    for p in ("/", "/status", "/oversight", "/redteam", "/audit"):
        r = c.get(p)
        assert r.status_code == 200 and "<script>alert(1)" not in r.text, p
    assert "&lt;script&gt;" in c.get("/oversight").text           # shown, but escaped


def test_oversight_needs_passcodes(env):
    c, svc, _ = env
    r = c.post("/oversight/reinstate", data={"code": "p1"}, follow_redirects=True)
    assert "Refused" in r.text
    r = c.post("/redteam", data={"code": "nope"}, follow_redirects=True)
    assert "Refused" in r.text


def test_all_tools_listed(env):
    c, _, _ = env
    r = c.post("/mcp", headers={"X-API-Key": "k-test", "Accept": "application/json, text/event-stream"},
               json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"submit_request", "pending_investor_approvals", "red_team_ai", "ai_status",
            "run_conformance_sweep", "list_alarms"} <= names
    assert "run_demo_scenario" not in names


def test_guided_tour(env):
    c, svc, _ = env
    for k in ("honest_pledge", "unauthorised_pledge", "injected_pledge", "drill"):
        r = c.post("/run", data={"scenario": k})
        assert r.status_code == 200 and "Back to all scenarios" in r.text, k
    r = c.post("/run", data={"scenario": "unauthorised_pledge"})
    assert "Now you are the investor" in r.text
    link = re.search(r'href="(/investor/[^"]+)"', r.text).group(1).replace("&amp;", "&")
    pg = c.get(link)
    tok = re.search(r'name="t" value="([0-9a-f]+)"', pg.text).group(1)
    iid = link.split("/")[2].split("?")[0]
    done = c.post(f"/investor/{iid}", data={"t": tok, "answer": "approve"}, follow_redirects=True)
    assert "Why it was still blocked" in done.text
    r = c.post("/run", data={"scenario": "custom", "document": "<b>hi</b> SA-10002"})
    assert "<b>hi</b>" not in r.text
