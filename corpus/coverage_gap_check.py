"""Did each field the real-forms corpus found and did not write get fixed?

`coverage-gap-baseline.json` is the list of the 69 fields found and never
written on the 5,186-field run BEFORE the fixes of DESIGN.md §10.87 (coverage
0.987). This reads the latest corpus run (results.json, from harness.py
--as-shipped) and reports, field by field, whether each is now written or
still open - and for an open real miss, which regression test pins it.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# How each pre-fix reason was classified, and the test that pins its fix.
CLASS = [
    ("hand signature", "deliberate: Forma never signs", None),
    ("characters and this field holds", "real miss: date comb",
     "tests/test_coverage_gap.py::test_a_date_comb_*"),
    ("tick box", "real miss: text suggestion on a tick box",
     "tests/test_coverage_gap.py::test_a_tick_box_is_never_suggested_a_text_fact"),
]
SIGNATURE_CHECKLIST = ("for employees in support of the variance",
                       "real miss: tick box read as a signature",
                       "tests/test_coverage_gap.py::test_the_checklist_box_is_asked_*")


def classify(key: str, reason: str) -> tuple[str, str | None]:
    if SIGNATURE_CHECKLIST[0] in key:
        return SIGNATURE_CHECKLIST[1], SIGNATURE_CHECKLIST[2]
    for needle, verdict, test in CLASS:
        if needle in reason:
            return verdict, test
    return "unclassified", None


def main() -> int:
    before = json.loads((ROOT / "coverage-gap-baseline.json").read_text())
    rows = json.loads((ROOT / "results.json").read_text())
    now_open = {(r["name"], s.split(": ", 1)[0]) for r in rows
                for s in r.get("skipped", [])}
    found = sum(r.get("fields", 0) for r in rows if not r.get("declined_ok"))
    tally: Counter = Counter()
    still: list[str] = []
    for form, _kind, key, reason in before:
        verdict, test = classify(key, reason)
        status = "OPEN" if (form, key) in now_open else "FIXED"
        if verdict.startswith("deliberate"):
            status = "DROPPED (deliberate)" if status == "OPEN" else "WRITTEN?!"
        tally[(verdict, status)] += 1
        if status == "OPEN":
            still.append(f"   {form} | {key[-50:]} | pinned by {test}")
    att = sum(r.get("attempted", 0) for r in rows)
    ref = sum(r.get("refused", 0) for r in rows)
    skipped = sum(len(r.get("skipped", [])) for r in rows)
    written = att - ref
    print(f"coverage over fields found: 0.987 (before) -> "
          f"{written / (att + skipped):.3f} (now) | written {written} of "
          f"{att + skipped} found\n")
    print(f"{'pre-fix field class':<46}{'n':>4}  status now")
    for (verdict, status), n in sorted(tally.items()):
        print(f"{verdict:<46}{n:>4}  {status}")
    print(f"\nreal misses still open: {len(still)}")
    for s in still:
        print(s)
    new = [f"{n} | {k}" for n, k in now_open
           if (n, k) not in {(f, k2) for f, _, k2, _ in before}]
    print(f"fields unwritten now that were NOT in the pre-fix list: {len(new)}")
    for s in new:
        print("  ", s)
    return 1 if any(s == "WRITTEN?!" for (_, s) in tally) else 0


if __name__ == "__main__":
    raise SystemExit(main())
