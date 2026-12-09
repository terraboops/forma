"""Should any of the form-scoped harvest go global?

Harvesting the real corpus files 2,099 of 2,315 checkable values under a
form-scoped key - `form.<fingerprint>.<field>` - which claims nothing about
the user and helps only the next fill of that same form. That conservatism is
why the cross-form number is the weakest on the board, so the question worth
answering is not "is it low" but "is it low for a good reason":

    of those form-scoped values, how many does the FIELD'S OWN LABEL
    plainly identify, so a global key was there to be had and was missed?

The judgement is made against the persona (which value belongs to which
fact) and an independent lexicon written here, not against Forma's own alias
table - scoring Forma with its own ruler would prove nothing. The lexicon
requires the label to BE the name of the thing, not merely contain it, so
the count is a conservative lower bound on real misses.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

from forma.core import Forma, Policy  # noqa: E402
from forma.library import Library  # noqa: E402

from harness import HOME, PERSONA, seed_library  # noqa: E402
from harvest_check import _truth  # noqa: E402

FILLED = ROOT / "out"

# An independent reading of what a label has to say for the answer in it to
# be a fact about the user rather than an answer to this form. Deliberately
# plain and deliberately strict: the label must normalise to one of these.
NAMES: dict[str, set[str]] = {
    "person.first_name": {"first name", "given name", "forename"},
    "person.last_name": {"last name", "surname", "family name"},
    "person.full_name": {"name", "full name", "your name", "applicant name",
                         "name of applicant", "contact name", "contact person"},
    "person.email": {"email", "e mail", "email address", "e mail address",
                     "contact email"},
    "person.phone": {"phone", "telephone", "phone number", "telephone number",
                     "contact phone", "daytime phone", "mobile", "cell"},
    "org.name": {"organization", "organisation", "organization name",
                 "organisation name", "name of organization", "society name",
                 "business name", "company name", "legal name"},
    "org.legal_name": {"organization", "organisation", "organization name",
                       "organisation name", "name of organization",
                       "society name", "business name", "company name",
                       "legal name"},
    "org.website": {"website", "web site", "url", "homepage"},
    "org.charity_number": {"charity number", "business number", "bn",
                           "incorporation number", "registration number"},
    "address.line1": {"address", "street address", "mailing address",
                      "address line 1"},
    "address.street": {"address", "street address", "mailing address",
                       "address line 1"},
    "address.city": {"city", "town", "municipality", "city town"},
    "address.province": {"province", "state", "province state"},
    "address.postal_code": {"postal code", "post code", "zip", "zip code",
                            "postal"},
    "address.country": {"country"},
}

_NON = re.compile(r"[^a-z0-9]+")
# A field the form never named: "Text1", "Check Box2", "q7", "p2_slot_3",
# "1", "undefined". No rule can key these, and no cleverness would.
_NAMELESS = re.compile(
    r"(text|check ?box|field|button|undefined|untitled|slot|q|p|row|col|"
    r"cell|item|input)?[\s\d]*")


def _norm(text: str) -> str:
    return _NON.sub(" ", str(text or "").lower()).strip()


def _nameless(label: str, key: str) -> bool:
    text = _norm(label) or _norm(key)
    # fullmatch: "Text9.2.1" normalises to "text9 2 1", which is a name the
    # form never gave the field, while "Text of the agreement" is one it did.
    return not text or bool(_NAMELESS.fullmatch(text))


def main(argv: list[str]) -> int:
    shutil.rmtree(HOME, ignore_errors=True)
    lib = Library(HOME)
    seed_library(lib)
    forma = Forma(lib, Policy())
    truth = _truth()

    pdfs = sorted(FILLED.glob("*-filled.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]

    nameless = named = unrelated = 0
    misses: Counter[str] = Counter()
    examples: list[dict] = []
    for path in pdfs:
        try:
            spec, channel = forma.resolve(str(path))
            report = forma.propose(spec)
            channel.close()
        except Exception:
            continue
        for p in report.proposals:
            if not p.fact_key.startswith("form."):
                continue
            want = truth.get(str(p.value).strip().lower())
            if want is None:
                continue                      # not a persona value; not judgeable
            field = spec.by_key(p.field_key)
            label = field.label if field else ""
            if _nameless(label, p.field_key):
                nameless += 1
            elif _norm(label) in NAMES.get(want, set()):
                named += 1
                misses[f"{want} <- {_norm(label)}"] += 1
                if len(examples) < 25:
                    examples.append({"form": path.stem, "field": p.field_key,
                                     "label": label, "value": str(p.value)[:40],
                                     "deserved": want})
            else:
                unrelated += 1

    total = nameless + named + unrelated
    print(f"form-scoped values judged: {total}")
    print(f"  the form never named the field   {nameless:>6} "
          f"({nameless / total if total else 0:.3f})")
    print(f"  labelled, but not that fact      {unrelated:>6} "
          f"({unrelated / total if total else 0:.3f})")
    print(f"  LABEL NAMES THE FACT (a miss)    {named:>6} "
          f"({named / total if total else 0:.3f})")
    for k, n in misses.most_common(12):
        print(f"      {n:>4}  {k}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "crosskey",
            "form_scoped_judged": total, "nameless_field": nameless,
            "labelled_other": unrelated, "deserved_global_key": named,
            "miss_rate": round(named / total, 4) if total else 0.0,
        }) + "\n")
    (ROOT / "crosskey-results.json").write_text(json.dumps(
        {"nameless": nameless, "unrelated": unrelated, "named": named,
         "misses": misses.most_common(), "examples": examples}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
