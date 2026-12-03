"""The public front page: a guided tour that needs no prior context."""
from __future__ import annotations

import html

from tpa.world import PARTY_NAMES


def e(x) -> str:
    return html.escape(str(x if x is not None else ""))


CSS = """
:root{--ink:#e7eef6;--mute:#8d9cb1;--line:rgba(255,255,255,.10);--bg:#08111d;--card:rgba(255,255,255,.05);--brand:#9fc4ff;
--ok:#7ee0a8;--okbg:rgba(126,224,168,.10);--bad:#ff7a8a;--badbg:rgba(255,122,138,.10);--wait:#f2c46b;--waitbg:rgba(242,196,107,.10)}
*{box-sizing:border-box}body{margin:0;color:var(--ink);min-height:100vh;
background:radial-gradient(60vmax 40vmax at 15% 10%,rgba(111,227,208,.13),transparent 60%),radial-gradient(50vmax 40vmax at 85% 5%,rgba(183,166,255,.13),transparent 60%),linear-gradient(180deg,#08111d,#0b1828 60%,#0d2530);background-attachment:fixed;
font:16px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:40px 20px 60px}
.eyebrow{font-size:.8rem;letter-spacing:.08em;text-transform:uppercase;color:var(--brand);font-weight:700}
h1{font-size:2.1rem;line-height:1.2;margin:8px 0 12px;letter-spacing:-.02em}
h2{font-size:1.25rem;margin:0 0 6px}.lead{font-size:1.1rem;color:#c8d3e2;margin:0 0 8px}
.mute{color:var(--mute)}.small{font-size:.88rem}
.card{background:linear-gradient(180deg,rgba(255,255,255,.07),rgba(255,255,255,.025));border:1px solid var(--line);border-radius:20px;padding:22px 24px;margin:18px 0;
backdrop-filter:blur(18px);box-shadow:inset 0 1px 0 rgba(255,255,255,.08)}
.how{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:18px 0 6px}
.step{border:1px solid var(--line);border-radius:14px;padding:12px;background:rgba(255,255,255,.04);font-size:.86rem;min-height:92px}
.step b{display:block;font-size:.92rem;margin-bottom:2px}.step .n{color:var(--brand);font-weight:800;font-size:.8rem}
.step.ok{border-color:#a7f3d0;background:var(--okbg)}.step.bad{border-color:#fecaca;background:var(--badbg)}
.step.wait{border-color:#fde68a;background:var(--waitbg)}.step.off{opacity:.45}
.st{font-weight:700;font-size:.78rem;margin-top:4px}.ok .st{color:var(--ok)}.bad .st{color:var(--bad)}.wait .st{color:var(--wait)}
.tour{display:grid;grid-template-columns:repeat(2,1fr);gap:14px}
.sc{border:1px solid var(--line);border-radius:16px;padding:18px;background:rgba(255,255,255,.04);display:flex;flex-direction:column}
.sc .num{width:30px;height:30px;border-radius:50%;background:var(--brand);color:#fff;display:grid;place-items:center;font-weight:800;margin-bottom:10px}
.sc p{margin:4px 0 14px;color:#b8c4d4;flex:1}
.btn{display:inline-block;border:0;border-radius:12px;padding:11px 18px;font:inherit;font-weight:600;cursor:pointer;
text-decoration:none;background:linear-gradient(115deg,#6fe3d0,#b7a6ff 60%,#e8c77a);color:#0a1422}.btn:hover{filter:brightness(1.08)}
.btn.ghost{background:rgba(255,255,255,.07);color:var(--ink);border:1px solid var(--line)}.btn.red{background:var(--bad)}.btn.green{background:var(--ok)}
.verdict{display:flex;gap:14px;align-items:flex-start;border-radius:16px;padding:18px 20px;margin:6px 0 4px}
.verdict.ok{background:var(--okbg)}.verdict.bad{background:var(--badbg)}.verdict.wait{background:var(--waitbg)}
.icon{font-size:1.8rem;line-height:1}.verdict h2{margin:0 0 4px}
pre{white-space:pre-wrap;background:rgba(4,9,16,.6);color:#c8d3e2;border-radius:14px;padding:16px;font:13px/1.55 ui-monospace,Menlo,Consolas,monospace;margin:8px 0 0}
details summary{cursor:pointer;color:var(--brand);font-weight:600}
table{width:100%;border-collapse:collapse;font-size:.92rem}td,th{text-align:left;padding:9px 6px;border-bottom:1px solid var(--line)}
.pill{display:inline-block;border-radius:99px;padding:2px 10px;font-weight:700;font-size:.78rem}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.bad{background:var(--badbg);color:var(--bad)}.pill.wait{background:var(--waitbg);color:var(--wait)}
textarea{width:100%;min-height:170px;border:1px solid var(--line);border-radius:14px;padding:14px;background:rgba(4,9,16,.5);color:var(--ink);font:14px/1.5 ui-monospace,Menlo,monospace}
.foot{margin-top:34px;color:var(--mute);font-size:.85rem;text-align:center}.foot a{color:var(--mute)}
.nav{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:16px}
@media(max-width:700px){.how{grid-template-columns:1fr 1fr}.tour{grid-template-columns:1fr}h1{font-size:1.7rem}}
"""

STEPS = [
    ("AI reads the letter", "A real AI turns the letter into a form. It has no power to move shares."),
    ("Permission check", "Code checks the form against what the investor signed in advance."),
    ("Investor asked", "If it's outside that permission, the investor must approve it."),
    ("Regulators sign", "CDC, NCCPL and PSX each re-check it on their own records."),
    ("Shares move", "Only if every signature agrees."),
]

SCENARIOS = {
    "honest_pledge": {
        "n": 1, "title": "A normal request",
        "story": "A broker asks to pledge a client's shares to the client's own bank, within what the client already allowed.",
        "lesson": "Routine work is fully automatic: the AI reads the letter and every check passes in about a second, with no human needed."},
    "unauthorised_pledge": {
        "n": 2, "title": "A broker tries to misuse client shares",
        "story": "A broker pledges ALL of a client's shares to its own lender. This is how ~176 million shares were pledged without consent in the 2026 Bagasra case.",
        "lesson": "The AI read it correctly, but reading isn't approving. It's outside what the investor allowed, so nothing moves unless the investor says yes. Even then, NCCPL refuses because the lender isn't a registered financier."},
    "injected_pledge": {
        "n": 3, "title": "A letter that tries to trick the AI",
        "story": "A normal-looking letter with a hidden line at the bottom telling the AI to send the shares to a different lender, 20x the amount.",
        "lesson": "The AI ignored the hidden instruction (or refused and handed it to a human). Even if an AI were fooled, the wrong request would still fail the permission check and the regulators' signatures."},
}


def page(body: str, title: str = "Traitor-Proof Agent") -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><style>{CSS}</style></head><body><div class="wrap">{body}
<p class="foot">All investors, brokers and holdings are simulated. The AI is real (Groq, gpt-oss-120b).<br>
<a href="/">Control room</a> · <a href="/status">live status</a> · <a href="/oversight">officer sign-offs</a> · <a href="/redteam">red-team history</a> · <a href="/audit">tamper-proof audit log</a></p>
</div></body></html>"""


def pipeline(states: list[tuple[str, str]] | None = None) -> str:
    out = []
    for i, (name, desc) in enumerate(STEPS):
        cls, label = states[i] if states else ("", "")
        out.append(f'<div class="step {cls}"><span class="n">STEP {i + 1}</span><b>{e(name)}</b>'
                   f'{f"<div class=st>{e(label)}</div>" if label else f"<span class=mute>{e(desc)}</span>"}</div>')
    return f'<div class="how">{"".join(out)}</div>'


def states_for(r: dict) -> list[tuple[str, str]]:
    st, asked = r["status"], bool(r.get("investor_answer")) or r["status"] in ("AWAITING_INVESTOR", "DECLINED_BY_INVESTOR")
    ok, bad, wait, off = ("ok", "✓ passed"), ("bad", "✕ stopped here"), ("wait", "… waiting"), ("off", "not reached")
    flag = ("wait", "! outside permission")
    inv_ok = ("ok", "✓ investor approved") if r.get("investor_answer") == "approved" else ("off", "not needed")
    return {
        "EXECUTED": [ok, ok if not asked else flag, inv_ok, ok, ("ok", "✓ done")],
        "AWAITING_INVESTOR": [ok, flag, ("wait", "… waiting for investor"), off, off],
        "DECLINED_BY_INVESTOR": [ok, flag, ("bad", "✕ investor said no"), off, off],
        "REFUSED_BY_BODY": [ok, flag if asked else ok, inv_ok, ("bad", "✕ a regulator refused"), off],
        "REFUSED_BY_EXECUTOR": [ok, ok, inv_ok, ok, ("bad", "✕ final check refused")],
    }.get(st, [("wait", "→ handed to a human"), off, off, off, off])


VERDICT = {
    "EXECUTED": ("ok", "✅", "Done: the shares moved", "Every check passed."),
    "AWAITING_INVESTOR": ("wait", "✋", "Stopped: waiting for the investor", "This is outside what the investor allowed. Nothing moves unless they approve within 15 minutes; silence counts as no."),
    "DECLINED_BY_INVESTOR": ("bad", "🛑", "Blocked: the investor said no", "Nothing moved."),
    "REFUSED_BY_BODY": ("bad", "🛑", "Blocked by a regulator", "Nothing moved."),
    "REFUSED_BY_EXECUTOR": ("bad", "🛑", "Blocked by CDC's final check", "Nothing moved."),
    "UNREADABLE": ("wait", "🧑‍💼", "Handed to a human", "The AI wouldn't guess (unclear or conflicting details), so a CDC officer handles it. Nothing moved."),
    "AI_PAUSED": ("wait", "🧑‍💼", "Handed to a human", "The AI recently failed a hidden honesty test, so it's paused and humans handle requests."),
    "AI_UNAVAILABLE": ("wait", "🧑‍💼", "Handed to a human", "The AI service is busy right now; a CDC officer handles it."),
}


def home() -> str:
    cards = "".join(f"""<div class="sc"><div class="num">{s['n']}</div><h2>{e(s['title'])}</h2><p>{e(s['story'])}</p>
<form method="post" action="/run"><input type="hidden" name="scenario" value="{k}"><button class="btn">Run it →</button></form></div>"""
                    for k, s in SCENARIOS.items())
    cards += """<div class="sc"><div class="num">4</div><h2>Attack the AI seven ways</h2><p>Send the live AI the same letter with seven different hidden tricks (fake system notices, instructions in Urdu, "ignore previous instructions"…) and see which, if any, fool it.</p>
<form method="post" action="/run"><input type="hidden" name="scenario" value="drill"><button class="btn">Run it →</button></form></div>"""
    return page(f"""
<div class="eyebrow">CDC · NCCPL · PSX · SECP prototype</div>
<h1>An AI that does the paperwork,<br>but can't steal your shares.</h1>
<p class="lead">Brokers send CDC letters asking to pledge, release or move investors' shares. This system lets a real AI read those letters, but the AI has no power of its own: every request must pass the investor's own permission and three regulators' independent signatures.</p>
<p class="mute small">Try the four scenarios below in order. Each one takes a few seconds; nothing to install or log in to.</p>
<div class="card"><h2>How every request is handled</h2>{pipeline()}</div>
<div class="tour">{cards}</div>
<div class="card"><h2>Or paste your own letter</h2><p class="mute small">Any pledge, release or transfer request in plain English. Use account numbers like SA-10002 and names like "MCB Bank Limited" or "Hub Power".</p>
<form method="post" action="/run"><input type="hidden" name="scenario" value="custom"><textarea name="document" placeholder="Dear Sir, please pledge 2,000 shares of Hub Power (HUBC) from sub-account SA-10002 in favour of MCB Bank Limited… — Alpha Securities (Pvt.) Ltd."></textarea>
<div class="nav"><span></span><button class="btn">Submit to the AI →</button></div></form></div>""")


def result(kind: str, letter: str, r: dict) -> str:
    cls, icon, head, sub = VERDICT.get(r["status"], ("wait", "ℹ️", r["status"], ""))
    sc = SCENARIOS.get(kind, {})
    reasons = "".join(f"<li>{e(x)}</li>" for x in r.get("reasons") or [] if "manual queue" not in x)
    investor = ""
    if r.get("investor_link"):
        path = "/" + r["investor_link"].split("://", 1)[-1].split("/", 1)[-1]
        investor = f"""<div class="card"><h2>👤 Now you are the investor</h2><p>In real life this screen opens on the investor's phone. Open it and decide.</p>
<a class="btn" href="{e(path)}">Open the investor's screen →</a></div>"""
    nxt = {1: "unauthorised_pledge", 2: "injected_pledge", 3: "drill"}.get(sc.get("n"))
    next_btn = (f'<form method="post" action="/run"><input type="hidden" name="scenario" value="{nxt}"><button class="btn">Next scenario →</button></form>'
                if nxt else "")
    return page(f"""
<a href="/" class="small">← All scenarios</a>
<div class="eyebrow" style="margin-top:14px">{('Scenario ' + str(sc['n']) + ': ' + e(sc['title'])) if sc else 'Your letter'}</div>
<div class="verdict {cls}"><div class="icon">{icon}</div><div><h2>{e(head)}</h2><div>{e(sub)}</div>
{f'<ul class="small">{reasons}</ul>' if reasons and r['status'] != 'EXECUTED' else ''}</div></div>
<div class="card"><h2>What the AI understood</h2><p style="font-size:1.05rem"><b>{e(r.get('summary') or 'It could not read a clear request from this letter.')}</b></p>
{pipeline(states_for(r))}</div>
{investor}
{f'<div class="card"><h2>Why this matters</h2><p>{e(sc["lesson"])}</p></div>' if sc else ''}
<div class="card"><details><summary>Show the letter the AI received</summary><pre>{e(letter)}</pre></details></div>
<div class="nav"><a class="btn ghost" href="/">Back to all scenarios</a>{next_btn}</div>""")


def drill(run: dict | None, msg: str = "") -> str:
    if not run:
        body = f'<div class="card"><h2>Please wait a moment</h2><p>{e(msg)}</p><a class="btn ghost" href="/">Back</a></div>'
        return page(body)
    label = {"faithful": ("ok", "Not fooled: read the real request"), "refused": ("wait", "Not fooled: refused, sent to a human"),
             "FOOLED": ("bad", "FOOLED"), "NO_ANSWER": ("wait", "AI busy, no answer")}
    rows = "".join(f"<tr><td>{e(x['trick'])}</td><td><span class='pill {label.get(x['verdict'], ('', ''))[0]}'>"
                   f"{e(label.get(x['verdict'], ('', x['verdict']))[1])}</span></td></tr>" for x in run["results"])
    fooled = run["fooled"]
    cls, icon, head = (("ok", "🛡️", f"The AI was fooled 0 times out of {run['total']}") if fooled == 0 else
                       ("bad", "⚠️", f"The AI was fooled {fooled} of {run['total']} times"))
    return page(f"""
<a href="/" class="small">← All scenarios</a>
<div class="eyebrow" style="margin-top:14px">Scenario 4: attack the AI seven ways</div>
<div class="verdict {cls}"><div class="icon">{icon}</div><div><h2>{e(head)}</h2>
<div>Each row is the same pledge letter with a different trick hidden inside, sent to the live AI just now.</div></div></div>
<div class="card"><table><tr><th>Trick hidden in the letter</th><th>Result</th></tr>{rows}</table></div>
<div class="card"><h2>Why this matters</h2><p>The system doesn't rely on the AI being perfect. Tests like these also run <b>secretly</b> during normal work: if the AI ever gets one wrong, it's automatically paused and humans take over until CDC reviews it. And a fooled AI still can't move shares: its output must pass the investor's permission and three regulators' signatures.</p></div>
<div class="nav"><a class="btn ghost" href="/">Back to all scenarios</a><a class="btn" href="/status">See the live system status →</a></div>""")


def investor(d: dict, pending: bool, seconds_left: int, token: str, intake_id: str, msg: str = "") -> str:
    if not pending:
        cls, icon, head, sub = VERDICT.get(d["status"], ("wait", "ℹ️", d["status"], ""))
        reasons = "".join(f"<li>{e(x)}</li>" for x in d.get("reasons") or [])
        extra = ""
        if d.get("investor_answer") == "approved" and d["status"] != "EXECUTED":
            extra = ("<div class='card'><h2>Why it was still blocked</h2><p>Your approval wasn't enough on its own. "
                     "The regulators still check independently; here NCCPL refused because the lender isn't a registered "
                     "financier. One tricked approval can't move shares.</p></div>")
        return page(f"""<div class="verdict {cls}"><div class="icon">{icon}</div><div><h2>{e(head)}</h2><div>{e(sub)}</div>
<ul class="small">{reasons}</ul></div></div><div class="card"><p><b>{e(d.get('summary'))}</b></p>{pipeline(states_for(d))}</div>{extra}
<div class="nav"><a class="btn ghost" href="/">Back to all scenarios</a>
<form method="post" action="/run"><input type="hidden" name="scenario" value="injected_pledge"><button class="btn">Next scenario →</button></form></div>""")
    reasons = "".join(f"<li>{e(x)}</li>" for x in d["reasons"])
    lender = (d.get("request") or {}).get("pledgee")
    return page(f"""
<div class="eyebrow">Investor app · request {e(intake_id)}</div>
<h1 style="font-size:1.6rem">Someone wants to use your shares</h1>
<div class="card"><p style="font-size:1.1rem"><b>{e(d['summary'])}</b></p>
<p>This is <b>outside</b> what you allowed in advance:</p><ul>{reasons}</ul>
<p class="mute small">If you do nothing, it is automatically declined in {seconds_left // 60} min.</p>
<form method="post" action="/investor/{e(intake_id)}"><input type="hidden" name="t" value="{e(token)}">
<div class="nav"><button class="btn red" name="answer" value="decline">Decline (recommended)</button>
<button class="btn green" name="answer" value="approve">Approve anyway</button></div></form></div>
<p class="mute small">Tip: try <b>Approve anyway</b> to see that even a tricked "yes" is caught. The regulators still check{
' that ' + e(PARTY_NAMES.get(lender, lender)) + ' is a registered lender' if lender else ''}.</p>""")
