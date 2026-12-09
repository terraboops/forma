"""The cold start, on real forms: harvest one, then fill a blank one free.

The tax on a system like this is the FIRST fill - the CRA T2 has 340 fields
and Forma starts knowing nothing. The design's answer is to read the answers
out of a form somebody already completed. That claim has been proven on a
fixture; this proves it on the real corpus, end to end and from an EMPTY
library - not the seeded persona the other sweeps start from:

    empty library -> harvest <form>-filled.pdf -> fill the blank original

and counts the only thing that matters to the person: how many questions are
they asked the second time, and is what gets written right.

Nothing is submitted; output lands in corpus/out/coldstart/.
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
from forma.core import AnswerProvider  # noqa: E402
from forma.model import Question  # noqa: E402

from crosskey_check import _nameless  # noqa: E402
from harness import classify  # noqa: E402

OUT = ROOT / "out" / "coldstart"
HOME = ROOT / "home-coldstart"

# Real applications with real answers in them, across three issuing bodies.
FORMS = ["halifax-community-grants", "mackenzie-community-grants",
         "bc-es-talent-agency", "bc-es-due-diligence", "rc4288-fill",
         "t1261-fill", "bc-soc-annual-report", "gst44-fill"]


class Silent(AnswerProvider):
    """An applicant who has walked away. Every question is a cost, and this
    one answers none of them - so whatever gets filled was filled for free."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def answer(self, q: Question):
        self.asked.append(q.key)
        return None


def one(name: str) -> dict:
    filled = ROOT / "out" / f"{name}-filled.pdf"
    blank = ROOT / "pdf" / f"{name}.pdf"
    if not filled.exists():
        return {"form": name, "error": "no filled copy in corpus/out"}
    home = HOME / name
    shutil.rmtree(home, ignore_errors=True)

    # 1. cold: an empty library, and one form somebody else filled in
    first = Forma(Library(home), Policy())
    report = first.harvest(str(filled), review=lambda _p: True)
    facts = len(first.lib.all_facts())

    # 2. the same form, blank, with nobody at the keyboard
    silent = Silent()
    second = Forma(Library(home), Policy())
    kwargs = {"output": str(OUT / f"{name}-coldstart.pdf")}
    if classify(blank)[0] != "acroform":
        kwargs["flat"] = True
    spec, ch = second.resolve(str(blank), **kwargs)
    plan, mem, score = second.plan(spec)
    autofill = len(plan.to_fill)
    questions = len(second.questions(plan))
    ch.close()

    res = second.run(str(blank), silent, submit=True, learn=False,
                     on_confirm=lambda _r: True, channel_kwargs=kwargs)
    wrote = [r for r in res.report.results if r.ok and r.written not in (None, "", False)]
    wrong = [r for r in res.report.results if not r.ok]
    return {"form": name, "fields": len(spec.fields),
            "harvested_facts": facts, "proposals": len(report.proposals),
            "recognized": mem is not None, "score": round(score, 3),
            "autofill": autofill, "questions_before_asking": questions,
            "asked": len(silent.asked), "written": len(wrote),
            "verified": sum(1 for r in wrote if r.ok), "failed": len(wrong)}


def cross(learn_from: list[str], held_out: str) -> dict:
    """The other half of the cold start, and the honest one.

    Filling the SAME form twice is the easy claim. The question a person
    actually has is whether last year's application helps with a form Forma
    has never seen - and by design it must not auto-fill one: a fact is not
    permission, so an unmapped field becomes a *suggestion* to confirm. So
    the measure here is how many of the questions arrive already answered
    for the person to say yes to, rather than blank.
    """
    home = HOME / "cross"
    shutil.rmtree(home, ignore_errors=True)
    # Ask about everything, so the number is "how many of the questions this
    # form raises arrive answered", not "how many of the first few did".
    policy = Policy()
    policy.max_optional_questions = None
    f = Forma(Library(home), policy)
    for name in learn_from:
        filled = ROOT / "out" / f"{name}-filled.pdf"
        if filled.exists():
            f.harvest(str(filled), review=lambda _p: True)

    blank = ROOT / "pdf" / f"{held_out}.pdf"
    spec, ch = f.resolve(str(blank))
    plan, mem, _score = f.plan(spec)
    questions = f.questions(plan)
    ch.close()
    with_suggestion = [q for q in questions if q.suggestion not in (None, "")]
    # Why the number is what it is, measured rather than asserted: a field
    # the form never named ("Text1", "Check Box2", "1") cannot be matched to
    # anything by any rule, so it is not evidence about Forma's matching.
    nameless = [q for q in questions
                if _nameless(spec.by_key(q.key).label if spec.by_key(q.key) else "",
                             q.key)]
    return {"learned_from": len(learn_from), "held_out": held_out,
            "facts": len(f.lib.all_facts()), "seen_before": mem is not None,
            "questions": len(questions), "suggested": len(with_suggestion),
            "nameless_fields": len(nameless),
            "autofill": len(plan.to_fill)}


def main(argv: list[str]) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    names = argv or FORMS
    rows = [one(n) for n in names]
    print(f"{'form':<30}{'flds':>5}{'facts':>7}{'autofill':>9}"
          f"{'asked':>7}{'wrote':>7}{'ok':>5}")
    for r in rows:
        if "error" in r:
            print(f"{r['form'][:29]:<30} {r['error']}")
            continue
        print(f"{r['form'][:29]:<30}{r['fields']:>5}{r['harvested_facts']:>7}"
              f"{r['autofill']:>9}{r['asked']:>7}{r['written']:>7}"
              f"{r['verified']:>5}")
    scored = [r for r in rows if "error" not in r]
    facts = sum(r["harvested_facts"] for r in scored)
    auto = sum(r["autofill"] for r in scored)
    asked = sum(r["asked"] for r in scored)
    wrote = sum(r["written"] for r in scored)
    ver = sum(r["verified"] for r in scored)
    fields = sum(r["fields"] for r in scored)
    print(f"\ncold start: {len(scored)} forms | {fields} fields | "
          f"{facts} facts harvested | {auto} auto-filled | "
          f"{asked} questions asked | written {wrote} | verified {ver}")
    print(f"free fill rate (auto-filled / fields with an answer in them) "
          f"{auto / wrote if wrote else 0:.3f} | "
          f"accuracy {ver / wrote if wrote else 0:.3f} | "
          f"recognized {sum(1 for r in scored if r['recognized'])}/{len(scored)}")
    x = cross([n for n in names if n != "mackenzie-community-grants"],
              "mackenzie-community-grants")
    print(f"cross-form: {x['facts']} facts from {x['learned_from']} other real "
          f"forms | held-out form seen before: {x['seen_before']} | "
          f"auto-filled {x['autofill']} (must be 0: a fact is not permission) | "
          f"of {x['questions']} questions, {x['suggested']} arrive with an "
          f"answer to confirm ({x['suggested'] / x['questions'] if x['questions'] else 0:.3f})"
          f" | {x['nameless_fields']} of those questions are fields the form "
          f"never named, which no rule could match")
    rows.append({"cross_form": x})
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "coldstart",
            "forms": len(scored), "fields": fields, "facts": facts,
            "autofill": auto, "asked": asked, "written": wrote,
            "verified": ver,
            "recognized": sum(1 for r in scored if r["recognized"]),
            "accuracy": round(ver / wrote, 4) if wrote else 0.0,
            "cross_form_questions": x["questions"],
            "cross_form_suggested": x["suggested"],
            "cross_form_autofilled": x["autofill"],
            "cross_form_nameless_fields": x["nameless_fields"],
        }) + "\n")
    (ROOT / "coldstart-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
