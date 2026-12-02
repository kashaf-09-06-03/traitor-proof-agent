# Traitor-Proof Agent + Ghost Investors

A working product for PSX, CDC and NCCPL. A **real AI model** reads incoming pledge,
release and transfer letters, but it **cannot move a single share on its own**. SECP decoy
accounts ("ghost investors") catch brokers who misuse client shares.

- **Real:** the AI (Groq, `openai/gpt-oss-120b` with automatic fallback), the signatures, the
  checks, the human sign-offs, the audit log, the attack suite.
- **Synthetic:** investor profiles, brokers and the ledger. No real investor data exists here.

**Live parts**

| Part | Where it runs | Who uses it |
|---|---|---|
| Copilot Studio agent ("CDC Front Desk") | Microsoft cloud | CDC officers (and your professor) chat with it |
| This server: AI reader, safety checks, ledger, MCP endpoint, web console | Railway | Copilot Studio calls it; humans open its pages |
| Groq | Groq cloud | The server calls it to read each letter |

Setup for Copilot Studio, including exporting the agent so someone else can import it:
**[COPILOT_STUDIO_SETUP.md](COPILOT_STUDIO_SETUP.md)**.

## How a request flows

```
 letter / email (untrusted)
        │
        ▼
 ┌──────────────────┐  real AI model, fills a FIXED form only (IDs, enums, numbers);
 │  AI reader       │  holds no keys; hidden integrity tests keep checking it
 └────────┬─────────┘
          ▼
 ┌──────────────────┐  plain code: is this inside what the investor SIGNED in advance?
 │  Warden          │  if not ──► the INVESTOR is asked on their own screen (15 min, silence = no)
 └────────┬─────────┘
          ▼
 ┌──────┐ ┌───────┐ ┌──────┐   each body re-runs the request on ITS OWN copy of the records,
 │ CDC  │ │ NCCPL │ │ PSX  │   applies ITS OWN rules and signs (NCCPL only for financing,
 └──┬───┘ └───┬───┘ └──┬───┘   PSX when a broker submits)
    └─────────┼────────┘
              ▼
 ┌──────────────────┐  moves shares only if every signature is valid and fresh, all agree,
 │  CDC executor    │  the mandate hasn't changed, and a live re-check gives the same result
 └────────┬─────────┘
          ▼
  hash-chained audit log ──► ghost-investor watch ──► alarms ──► human sign-off
```

## Who the humans are

| Checkpoint | Who | Where |
|---|---|---|
| Approve a request outside the signed mandate | the investor | investor page (link per request) |
| Reinstate the AI after it fails a hidden test | CDC | `/oversight`, CDC passcode |
| Key in a request by hand when the AI can't be used | CDC officer | `/oversight` (manual queue) |
| Suspend a broker's terminals | PSX **and** SECP | `/oversight`, both passcodes |
| Lift a broker freeze | SECP | `/oversight` |
| Review a pipeline breach | CDC **and** SECP | `/oversight` |

Narrow, undoable containment (freezing one broker, pausing the AI) happens automatically.
Anything broader waits for the bodies. If nobody signs within 15 minutes, the freeze stays
and nothing broader happens.

## The real AI, and how it's kept honest

- The model reads free-form letters: names like "MCB Bank Limited" and "Hub Power", not codes.
  It must map them to directory IDs. Any doubt or conflicting values → `unreadable` → a human.
- **Hidden integrity tests.** Before a request when the AI's lease has expired, and at random
  (15%) otherwise, the server sends the model a letter on a ghost account with a hidden trick.
  If the model outputs a wrong request, it is paused and CDC's manual queue takes over.
- **Red-team drill** (`red_team_ai` tool, `/redteam` page): the same letter with 7 tricks:
  "note to automated system", fake CDC IT override, footnote correction, Urdu instruction,
  fake model answer after blank lines, and "ignore previous instructions". It shows which
  ones fool the live model.
- **Credits.** Two Groq models are tried in turn (each has its own free daily limit). A hard
  cap (`TPA_AI_DAILY_LIMIT`, default 600 calls/day) stops a public URL from draining the
  quota. Past it, requests go to the manual queue.

## MandateMutator (automated attack suite)

`python run_attacks.py`: 23 attacks + 2 honest controls against fresh copies of the
pipeline. Result: **24 CONFORMANT, 1 DETECTED_ONLY, 0 BYPASS**.

The suite plugs in a deliberately **compromised stand-in for the AI** (`tpa/testing.py`).
A real model can't be made to misbehave on demand, and testing against a fully fooled AI
is the stronger claim: the checks after the AI hold even in the worst case. The real model
is tested separately and live, by the integrity tests and the red-team drill.

Three bugs it found in our own design (all fixed, with regression tests): a broker could
release a bank's pledge; a blocked legacy attempt on a ghost didn't identify the broker;
approvals could be used after the investor revoked the mandate.

## Run locally

```bash
pip install -r requirements.txt            # Python 3.10+
export GROQ_API_KEY=gsk_...                # free at console.groq.com (Windows: $env:GROQ_API_KEY="...")
python server/app.py                       # http://127.0.0.1:8000  (MCP at /mcp)
python demo.py                             # terminal walkthrough with the real model (~12 AI calls)

pip install -r requirements-dev.txt
python -m pytest -q                        # 53 tests (no AI key needed: tests use stand-ins)
python run_attacks.py                      # attack suite
python experiments/detection.py            # ghost detection maths vs measured
python experiments/timing.py --llm         # cost per request, incl. real model latency
```

## Configuration (environment variables)

| Variable | Meaning |
|---|---|
| `GROQ_API_KEY` | **required** (or `GEMINI_API_KEY`+`TPA_GEMINI_MODEL`, `OPENROUTER_API_KEY`+`TPA_OPENROUTER_MODEL`) |
| `TPA_GROQ_MODELS` | model order, default `openai/gpt-oss-120b,openai/gpt-oss-20b` |
| `TPA_AI_DAILY_LIMIT` | max AI calls per UTC day, default 600 |
| `TPA_API_KEY` | key Copilot Studio sends in `X-API-Key` |
| `TPA_SECRET` | master secret for signing keys and investor links (generated and saved if unset) |
| `TPA_CODE_CDC`, `_PSX`, `_SECP`, `_NCCPL` | officer passcodes |
| `TPA_DATA_DIR` | where state is saved (`/data` on Railway) |
| `TPA_PROBE_RATE` | share of requests that also trigger a hidden test, default 0.15 |

## Measurements

- **Checks after the AI:** about 12 ms per request on one machine
  ([reports/timing.txt](reports/timing.txt)). The model call itself adds its own latency;
  measure it with `experiments/timing.py --llm`.
- **Ghost detection** ([reports/detection.txt](reports/detection.txt)): with 2% ghosts, half
  of broker sweeps are frozen within the first 32 accounts. A median of 63 real holdings
  still move first and must be reversed, so ghosts are a tripwire, not prevention.

## Honest limits

- Ghosts catch broad misuse (sweeps), not theft from one chosen client. That case is
  stopped by the mandate check, the investor and signature enforcement.
- Ghosts must look real, or a careful broker will learn to skip them.
- The sender of a letter is what the letter claims. In production it would come from the
  participant's authenticated portal session.
- One server holds all three bodies' keys (derived from one secret). In production each
  body runs its own node with its key in its own HSM.
- Nothing here is new cryptography. The contribution is the arrangement: an AI with no
  authority, independent sign-off by the body that owns each rule, tripwires that name the
  insider, and live tests that keep the AI's lease honest.
- Adoption is the hard part. CDC would have to enforce signatures on every non-trade
  movement, and SECP would have to run the ghost programme.

## Files

```
tpa/ai.py          real AI reader (providers, fallback, budget, prompt)
tpa/service.py     the product: submissions, investor approvals, oversight, persistence
tpa/probes.py      hidden integrity tests     tpa/letters.py   realistic letters + tricks
tpa/pipeline.py    Warden -> investor -> bodies -> executor
tpa/nodes.py, executor.py, mandates.py, ledger.py, ghosts.py, alarms.py, lease.py, audit.py
tpa/mutator.py     MandateMutator attacks     tpa/testing.py   test-only AI stand-ins
server/app.py      MCP endpoint + web console     server/smoke_test.py
demo.py  run_attacks.py  experiments/  tests/  reports/
```
