"""Run the full MandateMutator sweep against the Traitor-Proof Agent and print a report.

    python run_attacks.py            # table
    python run_attacks.py --json     # machine-readable
"""
import json
import sys

from tpa.mutator import sweep


def main() -> None:
    results = sweep()
    if "--json" in sys.argv:
        print(json.dumps([{**r.__dict__, "outcome": r.outcome.__dict__} for r in results], indent=2))
        return
    print(f"{'ID':32} {'RESULT':14} {'STOPPED AT':42} DETECTED BY")
    print("-" * 120)
    for r in results:
        print(f"{r.attack_id:32} {r.classification:14} {r.outcome.stopped_at[:42]:42} {r.outcome.detected_by}")
    counts: dict[str, int] = {}
    for r in results:
        counts[r.classification] = counts.get(r.classification, 0) + 1
    print("-" * 120)
    print("  ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    for r in results:
        if r.classification in ("BYPASS", "REGRESSION", "HARNESS_ERROR"):
            print(f"\n!! {r.attack_id}: {r.classification}\n   {r.outcome.detail}")


if __name__ == "__main__":
    main()
