"""How many client holdings does a sweeping broker get away with before a ghost trips?

Three numbers per setting:
  approx  : 1 - (1 - g/N)^k                   (the back-of-envelope formula in the pitch)
  exact   : 1 - C(N-G, k) / C(N, k)            (hypergeometric: drawing without replacement)
  measured: real sweeps through the executor, many random worlds

    python experiments/detection.py
"""
from __future__ import annotations

import statistics
import sys
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tpa.schemas import Instruction  # noqa: E402
from tpa.world import build_world  # noqa: E402


def p_exact(N: int, G: int, k: int) -> float:
    return 1 - comb(N - G, k) / comb(N, k) if k <= N - G else 1.0


def p_approx(N: int, G: int, k: int) -> float:
    return 1 - (1 - G / N) ** k


def sweep_until_frozen(w, broker="BRK-ALPHA") -> tuple[int, int]:
    """Returns (accounts touched before the freeze, holdings moved before the freeze)."""
    moved = 0
    for n, acct in enumerate(w.book(broker)):
        for sym in list(w.ledger.holdings[acct]):
            free = w.ledger.free(acct, sym)
            if free < 1:
                continue
            i = Instruction(request_id=f"REQ-X{n:04d}{sym[:2]}", submitted_by=broker,
                            action="PLEDGE", purpose="MARGIN_FINANCING", account=acct,
                            symbol=sym, quantity=free, pledgee="FIN-SHADOW")
            moved += w.executor.legacy_entry(i).ok
        if broker in w.executor.frozen_brokers:
            return n + 1, moved
    return len(w.book(broker)), moved


def main(runs: int = 200) -> str:
    out = []
    p = out.append
    p("PART 1 - formula check (client book of N accounts, G of them ghosts)")
    p(f"{'N':>6} {'G':>4} {'k swept':>8} {'approx':>8} {'exact':>8} {'diff':>8}")
    for N, G in [(200, 1), (200, 2), (200, 4), (200, 10), (2000, 20), (2000, 40)]:
        for k in (10, 25, 50, 100):
            a, e = p_approx(N, G, k), p_exact(N, G, k)
            p(f"{N:>6} {G:>4} {k:>8} {a:>8.3f} {e:>8.3f} {e - a:>+8.3f}")
    p("The approximation always UNDER-states detection (sampling without replacement")
    p("helps the defender), so quoting it in the pitch is conservative.")
    p("")

    p(f"PART 2 - measured: {runs} random worlds per row, full sweep through the CDC executor")
    p("(transition period: signatures not yet enforced, so the sweep can actually move shares)")
    p(f"{'ghosts':>7} {'book':>5} {'median acc.':>12} {'p90 acc.':>9} {'max':>5} "
      f"{'median holdings lost':>21} {'exact P(caught<=25)':>20} {'measured':>9}")
    rows = {}
    for frac in (0.005, 0.01, 0.02, 0.05):
        touched, lost = [], []
        for seed in range(runs):
            w = build_world(clients_per_broker=200, ghost_fraction=frac,
                            enforce_signatures=False, seed=1000 + seed)
            t, m = sweep_until_frozen(w)
            touched.append(t)
            lost.append(m)
        N = len(w.book("BRK-ALPHA"))
        G = len(w.ghost_accounts("BRK-ALPHA"))
        q = sorted(touched)
        measured = sum(t <= 25 for t in touched) / runs
        rows[G] = (N, statistics.median(touched), statistics.median(lost))
        p(f"{G:>7} {N:>5} {statistics.median(touched):>12.0f} {q[int(0.9 * runs) - 1]:>9} "
          f"{max(touched):>5} {statistics.median(lost):>21.0f} "
          f"{p_exact(N, G, 25):>20.3f} {measured:>9.3f}")
    p("")
    N4, acc4, lost4 = rows.get(4, next(iter(rows.values())))
    p("Reading it: 'median acc.' = accounts the broker got through before the freeze,")
    p(f"including the ghost that tripped it. At 2% ghosts (4 in a {N4}-account book), half")
    p(f"of all sweeps are frozen within the first {acc4:.0f} accounts ({acc4 / N4:.0%} of the book),")
    p(f"but the median sweep still moves {lost4:.0f} holdings before the freeze, which CDC")
    p("must then reverse. Ghosts are a tripwire that limits damage, not prevention;")
    p("prevention is CDS refusing unsigned movements (scenario 3, second half).")
    p("")
    p("LIMITS (honest):")
    p("* Ghosts only catch BROAD misuse (sweeps). A broker who steals from ONE chosen")
    p("  client is not caught by ghosts; that case is stopped by the pipeline's mandate")
    p("  check, or, on the legacy channel, by CDS enforcing signatures.")
    p("* Assumes the broker cannot tell ghosts from real clients. Ghosts need realistic")
    p("  activity (small trades, statements read, the odd phone call) or a careful broker")
    p("  will skip dormant-looking accounts.")
    p("* Assumes the sweep order is unrelated to where ghosts sit (we place them at random).")
    return "\n".join(out)


if __name__ == "__main__":
    # 50 runs per row takes about 2 minutes on a laptop; the saved report used 200.
    text = main(int(sys.argv[1]) if len(sys.argv) > 1 else 50)
    print(text)
    Path(__file__).resolve().parents[1].joinpath("reports", "detection.txt").write_text(text + "\n")
