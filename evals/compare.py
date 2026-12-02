"""Compare the newest scorecards of two labels.

    python evals/compare.py baseline diet

Prints the cases whose result changed (passed runs out of runs), then the change in
pass rate, tokens, cost, and median latency. Tokens follow Week 1's definition:
input + output + cache writes. Exits 2 if either label has no scorecard.
"""

import argparse
from collections import defaultdict
import csv
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run import SCORECARD_DIR, number, repo_root, total_tokens, Refusal  # noqa: E402


def newest(folder, label):
    cards = sorted(folder.glob(f"*-{label}.csv"))
    # The name is <YYYYMMDD-HHMMSS>-<label>.csv; a label can't end another label's name.
    cards = [card for card in cards if card.name[16:-4] == label]
    if not cards:
        return None
    with cards[-1].open(encoding="utf-8", newline="") as handle:
        return cards[-1], list(csv.DictReader(handle))


def by_case(rows):
    results = defaultdict(list)
    for row in rows:
        results[row["case_id"]].append(row["passed"] == "true")
    return {case_id: (sum(passed), len(passed)) for case_id, passed in results.items()}


def totals(rows):
    durations = [number(row["duration_ms"]) for row in rows if row["duration_ms"] != ""]
    return {
        "pass_rate": 100 * sum(row["passed"] == "true" for row in rows) / len(rows),
        "tokens": sum(total_tokens(row) for row in rows),
        "cost": sum(number(row["total_cost_usd"]) for row in rows),
        "latency": statistics.median(durations) / 1000 if durations else 0.0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("before", help="label of the earlier run")
    parser.add_argument("after", help="label of the later run")
    args = parser.parse_args(argv)
    try:
        folder = repo_root(Path.cwd()) / SCORECARD_DIR
    except Refusal as error:
        print(error, file=sys.stderr)
        return 2
    loaded = {}
    for label in (args.before, args.after):
        found = newest(folder, label) if folder.exists() else None
        if found is None or not found[1]:
            print(f"No scorecard for {label!r} in {SCORECARD_DIR.as_posix()}/. "
                  f"Run: python evals/run.py --label {label}", file=sys.stderr)
            return 2
        loaded[label] = found
    (before_card, before), (after_card, after) = loaded[args.before], loaded[args.after]
    print(f"{args.before}: {before_card.name}")
    print(f"{args.after}: {after_card.name}")

    old, new = by_case(before), by_case(after)
    changed = []
    for case_id in sorted(set(old) | set(new)):
        a, b = old.get(case_id), new.get(case_id)
        if a is None or b is None or a[0] / a[1] != b[0] / b[1]:
            show = lambda result: f"{result[0]}/{result[1]}" if result else "not run"  # noqa: E731
            changed.append(f"  {case_id}: {show(a)} -> {show(b)}")
    print("\nChanged cases:" if changed else "\nNo case changed.")
    for line in changed:
        print(line)

    t_old, t_new = totals(before), totals(after)
    print()
    print(f"Pass rate: {t_old['pass_rate']:.0f}% -> {t_new['pass_rate']:.0f}%")
    print(f"Tokens: {t_old['tokens']:,} -> {t_new['tokens']:,} ({t_new['tokens'] - t_old['tokens']:+,})")
    print(f"Cost: ${t_old['cost']:.4f} -> ${t_new['cost']:.4f} ({t_new['cost'] - t_old['cost']:+.4f})")
    print(f"Median latency: {t_old['latency']:.1f} s -> {t_new['latency']:.1f} s "
          f"({t_new['latency'] - t_old['latency']:+.1f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
