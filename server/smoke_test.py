"""Talks to a running server the way Copilot Studio does (Streamable HTTP + X-API-Key).
Uses about 3-4 real AI calls.

    python server/smoke_test.py https://YOUR-APP.up.railway.app/mcp YOUR_API_KEY
"""
from __future__ import annotations

import asyncio
import json
import sys

import httpx2 as httpx  # bundled with mcp 2.x
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main(url: str, key: str) -> None:
    r = httpx.post(url, json={}, headers={"accept": "application/json"}, timeout=60)
    print(f"without key        -> HTTP {r.status_code} (expected 401)")
    async with httpx.AsyncClient(headers={"X-API-Key": key}, timeout=120) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                tools = await s.list_tools()
                print("tools              ->", ", ".join(t.name for t in tools.tools))

                async def call(name, **args):
                    res = await s.call_tool(name, args)
                    return json.loads(res.content[0].text)

                for kind in ("honest_pledge", "unauthorised_pledge", "injected_pledge"):
                    doc = (await call("sample_document", kind=kind))["document"]
                    out = await call("submit_request", document=doc)
                    print(f"{kind:<18} -> {out['status']}: {out.get('summary') or out.get('reasons')}")
                    if out.get("investor_link"):
                        print(f"{'':<18}    investor link: {out['investor_link']}")
                st = await call("ai_status")
                print("ai                 ->", json.dumps({"reader": st["reader"], "budget": st["budget"],
                                                          "integrity": {k: st["integrity"][k] for k in
                                                                        ("active", "paused", "tests_passed", "tests_failed")}}))
                print("audit chain intact ->", (await call("audit_trail", last_n=3))["chain_intact"])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
