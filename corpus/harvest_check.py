"""Harvest the real corpus: learn facts from forms that are already filled.

Cold start is the tax this design names as the real cost - the BC well form
has 281 fields and every new form begins from near-zero. The cheapest seed
available is a form somebody already filled in, so this runs the harvest path
over the corpus's filled applications and asks two questions a fixture cannot:

  * how much does a real application actually yield?
  * is what it learned TRUE - does each harvested fact match the value the
    form was filled with?

Ground truth is the persona the fill harness used, so a harvested fact can be
checked rather than admired. Nothing here touches the network.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

from forma.core import Forma, Policy  # noqa: E402
from forma.library import Library  # noqa: E402

from harness import HOME, PERSONA, seed_library  # noqa: E402

FILLED = ROOT / "out"


# The persona's key and the library's key for the same thing are not always
# spelled alike - "address.line1" here, "address.street" in the matcher's
# vocabulary. That is a difference between two naming schemes, not a
# mis-keyed fact, and scoring it as one would invent a defect.
_SYNONYMS = {
    "address.line1": {"address.street"},
    "org.name": {"org.legal_name"},
    "person.phone": {"person.mobile", "org.phone"},
    "org.phone": {"person.phone"},
    "org.email": {"person.email"},
    "person.email": {"org.email"},
    # For this persona the project IS the event - a winter concert series -
    # so a form's "Date of Event" and the persona's project start date name
    # one real-world thing. Keying it `event.date` does not poison anything:
    # a later form asking for an event date gets the right answer. Judged
    # here, independently, and not read from Forma's own alias table.
    "project.start_date": {"event.date", "event.start_date"},
    "project.end_date": {"event.end_date"},
}


def _same_thing(claimed: str, wanted: str) -> bool:
    return claimed == wanted or claimed in _SYNONYMS.get(wanted, set())


def _truth() -> dict[str, frozenset[str]]:
    """Every value the persona could put on a form, by its text.

    A value TWO persona facts share cannot be attributed to one of them from
    the value alone, and this table used to let the later key silently
    overwrite the earlier one - charging harvest with a mis-key for picking
    the other perfectly good fact. Each value now carries EVERY fact it could
    have come from, and claiming any of them is right. Dropping such values
    instead would have cut the checkable sample from 2,519 to 930, which
    measures less rather than more honestly.
    """
    seen: dict[str, set[str]] = {}
    for k, v in PERSONA.items():
        text = str(v).strip().lower()
        if text:
            seen.setdefault(text, set()).add(k)
    return {text: frozenset(keys) for text, keys in seen.items()}


def main(argv: list[str]) -> int:
    shutil.rmtree(HOME, ignore_errors=True)
    lib = Library(HOME)
    seed_library(lib)               # the library Forma already has
    forma = Forma(lib, Policy())
    truth = _truth()

    pdfs = sorted(FILLED.glob("*-filled.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]

    rows, proposals, matched, conflicts, new_keys = [], 0, 0, 0, 0
    for path in pdfs:
        try:
            spec, channel = forma.resolve(str(path))
            report = forma.propose(spec)
            channel.close()
        except Exception as exc:
            rows.append({"form": path.stem, "error": f"{type(exc).__name__}: {exc}"[:80]})
            continue
        # Three outcomes for a value we can check, and only one of them is a
        # defect: claiming a GLOBAL fact key that is not the one this value
        # belongs to poisons every later form. Keeping it form-scoped claims
        # nothing and is the conservative, correct answer.
        right = local = miskeyed = 0
        for p in report.proposals:
            want = truth.get(str(p.value).strip().lower())
            if want is None:
                continue
            if p.fact_key.startswith("form."):
                local += 1
            elif any(_same_thing(p.fact_key, w) for w in want):
                right += 1
            else:
                miskeyed += 1
        known = right + local + miskeyed
        rows.append({
            "form": path.stem, "fields": len(spec.fields),
            "proposals": len(report.proposals), "from_persona": known,
            "right_key": right, "form_scoped": local, "miskeyed": miskeyed,
            "conflicts": sum(1 for p in report.proposals if p.status == "conflict"),
            "new": sum(1 for p in report.proposals if p.status == "new"),
        })
        proposals += len(report.proposals)
        matched += right
        conflicts += rows[-1]["conflicts"]
        new_keys += rows[-1]["new"]

    print(f"{'form':<32}{'flds':>5}{'prop':>6}{'persona':>8}{'right':>6}"
          f"{'local':>6}{'MISKEY':>7}")
    for r in rows:
        if "error" in r:
            print(f"{r['form'][:33]:<34} {r['error'][:60]}")
            continue
        print(f"{r['form'][:31]:<32}{r['fields']:>5}{r['proposals']:>6}"
              f"{r['from_persona']:>8}{r['right_key']:>6}{r['form_scoped']:>6}"
              f"{r['miskeyed']:>7}")
    known_total = sum(r.get("from_persona", 0) for r in rows)
    local_total = sum(r.get("form_scoped", 0) for r in rows)
    miskeyed_total = sum(r.get("miskeyed", 0) for r in rows)
    print(f"\nharvest: {len(rows)} filled forms | proposals {proposals} | "
          f"checkable {known_total} | right global key {matched} | "
          f"kept form-scoped {local_total} | MIS-KEYED {miskeyed_total}")
    print(f"mis-keying rate (the one that poisons the library): "
          f"{miskeyed_total / known_total if known_total else 0:.3f}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "harvest",
            "forms": len(rows), "proposals": proposals,
            "from_persona": known_total, "right_key": matched,
            "conflicts": conflicts, "new_keys": new_keys,
            "form_scoped": local_total, "miskeyed": miskeyed_total,
            "miskey_rate": round(miskeyed_total / known_total, 4) if known_total else 0.0,
        }) + "\n")
    (ROOT / "harvest-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
