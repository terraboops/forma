"""Corpus harness: run Forma against real public forms and score it.

Nothing here submits anything. Every PDF is filled to a *copy* under
corpus/out/, with synthesized fake data for a fictional non-profit.
"""
from __future__ import annotations

import json
import shutil
import re
import sys
import time
import traceback
from dataclasses import dataclass, field as dfield
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from forma.channels import NotFillable, route  # noqa: E402
from forma.core import AnswerProvider, Forma, Policy  # noqa: E402
from forma.library import Library  # noqa: E402
from forma.model import FieldKind, Question, truthy  # noqa: E402

HOME = ROOT / "home"
OUT = ROOT / "out"

# A fictional Kootenay non-profit. Fake, but shaped like the real thing.
PERSONA = {
    "org.name": "Kootenay Riverside Arts Society",
    "org.legal_name": "Kootenay Riverside Arts Society",
    "org.charity_number": "884215073RR0001",
    "org.bn": "884215073",
    "org.incorporation_number": "S0071882",
    "org.email": "grants@kootenayriversidearts.ca",
    "org.phone": "250-352-4417",
    "org.website": "https://kootenayriversidearts.ca",
    "org.fiscal_year_end": "2026-03-31",
    "address.line1": "412 Victoria Street",
    "address.line2": "Unit 3",
    "address.city": "Nelson",
    "address.province": "BC",
    "address.postal_code": "V1L 4K5",
    "address.country": "Canada",
    "person.full_name": "Avery Lindqvist",
    "person.first_name": "Avery",
    "person.last_name": "Lindqvist",
    "person.title": "Executive Director",
    "person.email": "avery@kootenayriversidearts.ca",
    "person.phone": "250-352-4417",
    "person.mobile": "250-505-8823",
    "project.title": "Riverside Winter Concert Series",
    "project.amount_requested": "18500",
    "project.total_budget": "42750",
    "project.start_date": "2026-11-01",
    "project.end_date": "2027-03-31",
    "project.participants": "640",
    "date.today": "2026-09-26",
}


def seed_library(lib: Library) -> None:
    for key, value in PERSONA.items():
        lib.put_fact(key, value, label=key.replace(".", " "), source="corpus-persona")
        lib.touch_fact(key)   # mark confirmed so escalation-by-default lets it through


def _to_shape(value: str, example: str) -> str | None:
    """Rewrite an answer into the shape the question asked for, or give up.

    Digits move, nothing is invented beyond padding a slot the answer cannot
    fill - this stands in for a person reading "like ###-2025", not for
    Forma, which never fabricates an answer.
    """
    # "###-2025" has three slots, not seven: when the shape uses "#" the
    # digits in it are literals the page supplies. Reading them as slots
    # answered "007-2125" to a form that only ever accepts 2025.
    marks = "#" if "#" in example else "0X9"
    digits = [c for c in value if c.isdigit()]
    slots = sum(1 for c in example if c in marks)
    if not slots:
        return None
    out, it = [], iter(digits[:slots] if len(digits) >= slots
                       else digits + ["0"] * (slots - len(digits)))
    for c in example:
        out.append(next(it) if c in marks else c)
    return "".join(out)


class Synthetic(AnswerProvider):
    """Answers every question with plausible fake data, and records what it said."""

    def __init__(self) -> None:
        self.answered: dict[str, object] = {}

    def answer(self, q: Question):
        v = self._value(q)
        self.answered[q.key] = v
        return v

    def _value(self, q: Question):
        v = self._pick(q)
        # A date part is shortened by the field itself (Forma takes the year
        # out of an ISO date), so the "fit the box" rule must not turn
        # "2028-06-30" into "2" first.
        text = f"{q.key} {q.prompt}".lower()
        # Only an ISO date is exempt from the fit-the-box rule, and only
        # because the FIELD shortens it (a year box receives "2028"). Testing
        # the field's NAME instead exempted every field whose name merely
        # contains one of these words - "Monthly or Quarterly", "substantive
        # CCPCs at any time in the tax year" - so a 31-character answer went
        # into a 16-point blank and was then refused at write time. Seven
        # blanks across the corpus, and the refusal looked like a channel
        # defect rather than the stand-in answering carelessly.
        if (re.match(r"^\d{4}-\d{2}-\d{2}", str(v))
                and any(w in text for w in ("month", "day", "year"))):
            return v
        # A person told the shape - "Project Number (like ###-2025)" - gives
        # an answer in that shape. Forma puts it in the prompt; a cooperative
        # human reads it, and so does the stand-in for one.
        shape = re.search(r"\(like (.+)\)\s*$", q.prompt or "")
        if shape and isinstance(v, str):
            fitted = _to_shape(v, shape.group(1))
            if fitted is not None:
                return fitted
        # A person told "at most 4 characters" answers with four characters.
        if q.max_length and isinstance(v, str) and len(v) > q.max_length:
            initials = "".join(w[0] for w in v.split() if w[:1].isalnum())
            v = initials[:q.max_length] if len(initials) <= q.max_length else v[:q.max_length]
        return v

    def _pick(self, q: Question):
        opts = {str(o).strip().lower() for o in q.options}
        if q.suggestion not in (None, "") and (
                not opts or str(q.suggestion).strip().lower() in opts):
            return q.suggestion
        if q.options:
            # a choice field takes one of its choices, whatever the library
            # happens to suggest
            return q.options[0]
        text = f"{q.key} {q.prompt}".lower()
        if q.kind is FieldKind.CHECKBOX:
            return False
        if q.kind is FieldKind.EMAIL or "email" in text:
            return PERSONA["org.email"]
        if q.kind in (FieldKind.TEL,) or "phone" in text or "telephone" in text:
            return PERSONA["org.phone"]
        bare = str(q.key).strip().lower()
        if bare in ("month", "day", "year", "hours", "hour", "minutes", "minute"):
            return "2026-09-26 09:00"      # the field takes its own part
        if bare in ("meridiem", "am/pm", "ampm"):
            return "AM"
        if q.max_length in (2, 4) and any(w in text for w in ("month", "day", "year")):
            # the field's own part is taken from this by _shaped_for; an
            # expiry has to be a date the form will accept as still to come
            future = any(w in text for w in ("expiry", "expire", "valid until"))
            return "2028-06-30" if future else "2026-09-26"
        # "end date" left this list: a project's end date is the persona's
        # own, not an expiry far enough in the future to please a validator.
        if any(w in text for w in ("expiry", "expire", "valid until")):
            return "2028-06-30"     # a date a form will accept as still to come
        # A field asking WHICH date wants the persona's own answer, not
        # today's. Filling "Date of Event" with date.today made harvest
        # propose `event.date` for a value that belongs to `date.today`,
        # which the harvest check then scored as a mis-key - a defect
        # invented entirely by the stand-in answering carelessly.
        if "start date" in text or "commencement" in text:
            return PERSONA["project.start_date"]
        if "end date" in text or "completion date" in text:
            return PERSONA["project.end_date"]
        if "date of event" in text or "event date" in text:
            return PERSONA["project.start_date"]
        if q.kind is FieldKind.DATE or "date" in text:
            return "2026-09-26"     # ISO; the field's own format hint reshapes it
        if q.kind is FieldKind.URL or "website" in text:
            return PERSONA["org.website"]
        if q.kind is FieldKind.NUMBER or "amount" in text or "$" in text:
            return "1500"
        if "postal" in text:
            return PERSONA["address.postal_code"]
        if "city" in text:
            return PERSONA["address.city"]
        if "province" in text:
            return "BC"
        if "address" in text:
            return PERSONA["address.line1"]
        if "postal" in text:
            return PERSONA["address.postal_code"]
        if any(w in text for w in ("registration number", "charity", "bn ", "business number")):
            return PERSONA["org.charity_number"]
        if "number" in text or "#" in text:
            return PERSONA["org.incorporation_number"]
        if any(w in text for w in ("first name", "given name")):
            return PERSONA["person.first_name"]
        if any(w in text for w in ("last name", "surname", "family name")):
            return PERSONA["person.last_name"]
        if "contact" in text or "signatory" in text or "director" in text:
            return PERSONA["person.full_name"]
        if "project" in text or "title" in text:
            return PERSONA["project.title"]
        if q.kind is FieldKind.TEXTAREA:
            return ("The Society will present six free winter concerts at the "
                    "Riverside Hall, reaching an estimated 640 residents.")
        return "Kootenay Riverside Arts Society"


@dataclass
class FormReport:
    name: str
    path: str
    kind: str = "?"
    pages: int = 0
    fields: int = 0
    attempted: int = 0
    verified: int = 0
    refused: int = 0
    skipped: list[str] = dfield(default_factory=list)
    failed: list[dict] = dfield(default_factory=list)
    warnings: list[str] = dfield(default_factory=list)
    error: str = ""
    render_checked: int = 0
    render_bad: list[dict] = dfield(default_factory=list)
    declined_ok: bool = False
    seconds: float = 0.0

    @property
    def wrote(self) -> int:
        """Fields Forma actually put a value into."""
        return self.attempted - self.refused

    @property
    def accuracy(self) -> float:
        """Of what it wrote, how much verified."""
        return self.verified / self.wrote if self.wrote else 0.0

    @property
    def coverage(self) -> float:
        """Of the fields it found, how many it was willing to fill."""
        return self.wrote / self.attempted if self.attempted else 0.0


def classify(path: Path) -> tuple[str, int, int]:
    """(kind, pages, widget count) without involving Forma's routing.

    Hybrid XFA - an XFA packet *plus* real AcroForm widgets - is an AcroForm as
    far as filling goes; only XFA with no widgets is the dynamic kind Forma
    refuses. Most Government of Canada "fillable" PDFs are the hybrid sort.
    """
    doc = fitz.open(path)
    pages = doc.page_count
    widgets = sum(1 for p in doc for _ in (p.widgets() or []))
    xfa = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/XFA")[0] != "null"
    chars = sum(len(p.get_text().strip()) for p in doc)
    doc.close()
    if widgets:
        return "acroform", pages, widgets
    if xfa:
        return "xfa", pages, 0
    return ("flat" if chars > 200 else "scan"), pages, 0


def audit_render(filled: Path, written: dict) -> tuple[int, list[dict]]:
    """Independent check: does the PAGE show what the field dictionary says?

    /V readback proves a value was stored. It cannot see a value clipped by a
    box too small for it, or a radio appearance that never switched. So bake
    the filled copy - widget appearances become page content - and re-extract
    the text inside each widget's rectangle.
    """
    if not filled.exists():
        return 0, []
    doc = fitz.open(filled)
    rects: dict[str, tuple[int, object]] = {}
    for page in doc:
        for w in (page.widgets() or []):
            if w.field_type_string == "Text" and w.field_name in written:
                rects.setdefault(w.field_name, (page.number, fitz.Rect(w.rect)))
    try:
        doc.bake()
    except Exception:
        doc.close()
        return 0, []
    bad: list[dict] = []
    for key, (pno, rect) in rects.items():
        want = " ".join(str(written[key]).split())
        if not want:
            continue
        shown = " ".join(doc[pno].get_textbox(rect).split())
        # A comb field prints one character per cell, so extraction returns
        # "8 8 4 2 1 5 0 7 3" - spacing, not a defect.
        if want not in shown and want.replace(" ", "") not in shown.replace(" ", ""):
            bad.append({"key": key, "want": want[:40], "shown": shown[:40]})
    doc.close()
    return len(rects), bad


def run_one(path: Path, forma: Forma) -> FormReport:
    rep = FormReport(name=path.stem, path=str(path))
    t0 = time.time()
    try:
        rep.kind, rep.pages, widgets = classify(path)
        kwargs = {"output": str(OUT / f"{path.stem}-filled.pdf")}
        if rep.kind == "flat":
            kwargs["flat"] = True
        elif rep.kind == "scan":
            kwargs["flat"] = True
            kwargs["ocr"] = True
        # "xfa" (dynamic, no widgets) is still handed to Forma: refusing it
        # cleanly is behaviour worth scoring, not a case to skip.
        provider = Synthetic()
        # For a PDF, "submit" means write the filled copy to disk - nothing
        # leaves this machine. Every output lands in corpus/out/.
        result = forma.run(str(path), provider, submit=True, learn=True,
                           channel_kwargs=kwargs, on_confirm=lambda _r: True)
        rep.fields = len(result.spec.fields)
        # Fields the planner declined before any write - a signature, a value
        # that cannot be stored at this length, an unknown optional.
        rep.skipped = [f"{p.key}: {p.reason}" for p in result.plan.skipped]
        _REFUSALS = ("do not fit", "no room to write", "signature",
                     "is not one of", "no radio state", "holds at most",
                     "is not a yes or no")
        for r in result.report.results:
            rep.attempted += 1
            if r.ok:
                rep.verified += 1
            elif any(m in (r.error or "") for m in _REFUSALS):
                # Declining to write, with a reason, is not the same defect as
                # writing the wrong thing: score it apart.
                rep.refused += 1
                rep.failed.append({"key": r.key, "wrote": repr(r.written)[:60],
                                   "error": "REFUSED " + r.error[:110]})
            else:
                rep.failed.append({"key": r.key, "wrote": repr(r.written)[:60],
                                   "error": r.error[:120]})
            if getattr(r, "warning", ""):
                rep.warnings.append(f"{r.key}: {r.warning}")
        # NB: report.failures is a VIEW over report.results, not a second
        # list - counting both double-counted every failure.
        rep.render_checked, rep.render_bad = audit_render(
            Path(kwargs["output"]), {r.key: r.written for r in result.report.results
                                     if r.ok and r.written not in (None, "", False)})
    except NotFillable as exc:
        msg = str(exc)
        # Two refusals are CORRECT behaviour, not misses: a dynamic XFA form
        # with nothing fillable in it, and a document that is not a form.
        good = (("does not look like a form" in msg)
                or ("no blank lines Forma could identify" in msg)
                or rep.kind == "xfa")
        rep.error = ("declined (correct): " if good else "NotFillable: ") + msg[:90]
        rep.declined_ok = good
    except Exception as exc:  # noqa: BLE001 - the harness reports, never hides
        rep.error = f"{type(exc).__name__}: {exc}"
        rep.warnings.append(traceback.format_exc(limit=3))
    finally:
        rep.seconds = round(time.time() - t0, 1)
    return rep


def main(argv: list[str]) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    # Start from the library Forma SHIPS with, every time. Left in place, the
    # facts a run learns change what the next run plans: three forms drifted
    # between two otherwise identical sweeps, and a headline number that
    # depends on how often you have run it before is not a measurement.
    shutil.rmtree(HOME, ignore_errors=True)
    HOME.mkdir(parents=True, exist_ok=True)
    lib = Library(HOME)
    seed_library(lib)
    policy = Policy()
    # --as-shipped scores the policy a user actually gets from `forma fill`
    # and the Hermes tool. Without it the corpus lifts the optional-question
    # cap to "attempt everything" - which is why, for as long as the cap
    # existed, the headline never saw it blank 230 of 233 fields on a real
    # SSHRC application (DESIGN.md §10.85). A number measured under a
    # configuration nobody runs by default is not the number users get.
    as_shipped = "--as-shipped" in argv
    argv = [a for a in argv if a != "--as-shipped"]
    if not as_shipped:
        policy.max_optional_questions = None   # corpus run: attempt everything
    forma = Forma(lib, policy)

    pdfs = sorted((ROOT / "pdf").glob("*.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]
    reports = [run_one(p, forma) for p in pdfs]

    ok_declines = sum(1 for r in reports if r.declined_ok)
    att = sum(r.attempted for r in reports)
    ver = sum(r.verified for r in reports)
    ref = sum(r.refused for r in reports)
    skp = sum(len(r.skipped) for r in reports)
    print(f"\n{'form':<32} {'kind':<9} {'flds':>5} {'wrote':>6} {'ok':>5} "
          f"{'refus':>6} {'acc':>6}  notes")
    for r in reports:
        wrong = len(r.failed) - r.refused
        note = r.error or (f"{wrong} wrong" if wrong else "")
        if r.render_bad:
            note = (note + " " if note else "") + f"[{len(r.render_bad)} not legible]"
        print(f"{r.name[:31]:<32} {r.kind:<9} {r.fields:>5} {r.wrote:>6} "
              f"{r.verified:>5} {r.refused + len(r.skipped):>6} {r.accuracy:>6.2f}  "
              f"{note[:52]}")
    rchk = sum(r.render_checked for r in reports)
    rbad = sum(len(r.render_bad) for r in reports)
    wrote = att - ref
    # "fields found" used to print `att`, which EXCLUDES anything declined
    # before writing - so a field that moved from attempted to declined
    # quietly left the denominator with itself. Found is everything the
    # channel offered; coverage is reported over both.
    found = att + skp
    print(f"\ncorpus: {len(reports)} documents ({ok_declines} correctly declined) | "
          f"fields found {found} | attempted {att} | written {wrote} | "
          f"verified {ver} | refused {ref}\n"
          f"accuracy (of written) {ver / wrote if wrote else 0:.3f} | "
          f"coverage (written/attempted) {wrote / att if att else 0:.3f} | "
          f"coverage (written/found) {wrote / found if found else 0:.3f}\n"
          f"render audit: {rchk} text fields re-read from the page, "
          f"{rbad} not legible\n"
          f"declined before writing: {skp} (signature, unstorable length, "
          f"unknown optional)")
    # A running number, not an impression: every run appends one line.
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "documents": len(reports),
            "declined_ok": ok_declines,
            "fields_found": att + skp,
            "attempted": att,
            "written": wrote,
            "verified": ver,
            "refused": ref,
            "skipped_upstream": skp,
            "accuracy": round(ver / wrote, 4) if wrote else 0.0,
            "coverage": round(wrote / att, 4) if att else 0.0,
            "coverage_found": round(wrote / (att + skp), 4) if att + skp else 0.0,
            "render_checked": rchk,
            "render_illegible": rbad,
        }) + "\n")
    (ROOT / "results.json").write_text(json.dumps(
        [r.__dict__ | {"accuracy": round(r.accuracy, 3),
                       "coverage": round(r.coverage, 3)} for r in reports], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
