"""Can the page itself name a field the form never named?

The cross-key sweep left one bucket labels can never fix: 37 harvested values
in fields called `Text9.2.1`, `Check Box2` or `1`. A PDF field name is a
programmer's identifier; the words a person reads are printed beside the box.
Hypothesis: the caption to the LEFT of the widget on its own line, else the
words ABOVE it in its own column, name the field.

**The first ruler for this was invalid, and the failure is worth recording.**
Scoring a recovered caption against "which persona fact does the value in
this box belong to" assumes the box was filled CORRECTLY - and on nameless
fields it was not: the harness had written the organisation's name into
boxes captioned "Address:", "Contact Person:" and "Phone Number:". The
recovery read those captions correctly and the ruler called all three wrong.
A ruler that assumes the thing it measures is no ruler.

So the ruler here is the FORM AUTHOR's. Every AcroForm field that carries a
real label - a /TU tooltip, written by whoever built the form, never by Forma
and never by me - has that label hidden, and the position rule has to
recover it. Pre-existing ground truth, thousands of fields wide, and it
scores both directions: a caption that names something ELSE is the dangerous
outcome, not a missing one.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

from forma.core import Forma, Policy  # noqa: E402
from forma.library import Library  # noqa: E402

from crosskey_check import _nameless, _norm  # noqa: E402
from harness import HOME, seed_library  # noqa: E402

PDFS = ROOT / "pdf"
FILLED = ROOT / "out"
_STOP = {"the", "of", "a", "an", "and", "or", "to", "for", "in", "on", "if",
         "is", "are", "your", "please", "this", "that", "be", "by", "with",
         "no", "yes", "name", "number", "date", "address", "other"}


def caption_for(page, rect) -> str:
    """The words a person would read as this box's label.

    Left first: on a paper form the caption sits on the same line as the box
    and to its left. Above second: a column header over a grid. Anything
    further away is a guess, and a guess wearing a label is worse than none.
    """
    words = page.get_text("words")            # (x0, y0, x1, y1, word, ...)
    mid = (rect.y0 + rect.y1) / 2
    height = max(rect.height, 8)

    same_line = [w for w in words
                 if w[1] < mid < w[3] and w[2] <= rect.x0 + 1
                 and rect.x0 - w[2] < 260]
    if same_line:
        same_line.sort(key=lambda w: w[0])
        return " ".join(w[4] for w in same_line[-8:])

    above = [w for w in words
             if w[3] <= rect.y0 + 1 and rect.y0 - w[3] < height * 2.2
             and w[2] > rect.x0 - 6 and w[0] < rect.x1 + 6]
    if above:
        above.sort(key=lambda w: (w[1], w[0]))
        return " ".join(w[4] for w in above[-8:])
    return ""


def caption_b(page, rect, widgets) -> str:
    """Rule B: the refinements rule A's docstring claimed but never made.

    1. A caption stops at the previous box on the line. Words to the left of
       another widget belong to that widget, not to this one - which is how
       "City" came back captioned "Alternate telephone number".
    2. Left and above compete on distance instead of left always winning.
       Government forms stack label-over-box in columns, and there is almost
       always *something* on the same line: the next column's caption.
    """
    words = page.get_text("words")
    mid = (rect.y0 + rect.y1) / 2
    height = max(rect.height, 8)

    # the nearest widget edge to our left on this line, if any
    barrier = 0.0
    for w in widgets:
        r = w.rect
        if r.y0 < mid < r.y1 and r.x1 <= rect.x0 + 1 and r.x1 > barrier:
            barrier = r.x1

    left = [w for w in words
            if w[1] < mid < w[3] and w[2] <= rect.x0 + 1
            and w[0] >= barrier - 2 and rect.x0 - w[2] < 260]
    above = [w for w in words
             if w[3] <= rect.y0 + 1 and rect.y0 - w[3] < height * 2.2
             and w[2] > rect.x0 - 6 and w[0] < rect.x1 + 6]

    d_left = min((rect.x0 - w[2] for w in left), default=None)
    d_above = min((rect.y0 - w[3] for w in above), default=None)
    if d_left is None and d_above is None:
        return ""
    if d_above is None or (d_left is not None and d_left <= d_above):
        left.sort(key=lambda w: w[0])
        return " ".join(w[4] for w in left[-8:])
    above.sort(key=lambda w: (w[1], w[0]))
    return " ".join(w[4] for w in above[-8:])


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) > 3 and w not in _STOP}


def score(caption: str, label: str) -> str:
    """How well does the recovered caption agree with the author's label?"""
    c, l = _norm(caption), _norm(label)
    if not c:
        return "nothing"
    if l and (l in c or c in l):
        return "match"
    cw, lw = _words(caption), _words(label)
    if not lw:
        return "unscorable"
    if cw & lw:
        return "partial"
    return "WRONG"


def main(argv: list[str]) -> int:
    import pymupdf

    pdfs = sorted(PDFS.glob("*.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]

    tally = {"match": 0, "partial": 0, "WRONG": 0, "nothing": 0, "unscorable": 0}
    tally_b = dict.fromkeys(tally, 0)
    misses: list[dict] = []
    for path in pdfs:
        doc = pymupdf.open(str(path))
        try:
            for page in doc:
                widgets = list(page.widgets() or [])
                for w in widgets:
                    label = (w.field_label or "").strip()
                    # Only fields the AUTHOR named, and named humanly: a
                    # tooltip that repeats the field's id is no ground truth.
                    if not label or _nameless(label, label):
                        continue
                    if _norm(label) == _norm(w.field_name or ""):
                        continue
                    verdict = score(caption_for(page, w.rect), label)
                    tally[verdict] += 1
                    cap_b = caption_b(page, w.rect, widgets)
                    v_b = score(cap_b, label)
                    tally_b[v_b] += 1
                    if v_b in ("WRONG", "nothing") and len(misses) < 400:
                        misses.append({"form": path.stem, "field": w.field_name,
                                       "label": label[:60], "verdict": v_b,
                                       "caption": cap_b[:60]})
        finally:
            doc.close()

    judged = sum(tally[k] for k in ("match", "partial", "WRONG", "nothing"))
    print(f"fields with an author's label: {judged}")
    for k in ("match", "partial", "WRONG", "nothing"):
        print(f"  {k:<9}{tally[k]:>6}  ({tally[k] / judged if judged else 0:.3f})")
    named = tally["match"] + tally["partial"]
    print(f"\nrule A recovers the author's label: "
          f"{named / judged if judged else 0:.3f} | "
          f"names something ELSE: {tally['WRONG'] / judged if judged else 0:.3f}")
    judged_b = sum(tally_b[k] for k in ("match", "partial", "WRONG", "nothing"))
    named_b = tally_b["match"] + tally_b["partial"]
    for k in ("match", "partial", "WRONG", "nothing"):
        print(f"  B {k:<9}{tally_b[k]:>6}  ({tally_b[k] / judged_b if judged_b else 0:.3f})")
    print(f"rule B (stop at the previous box; nearer of left/above) recovers: "
          f"{named_b / judged_b if judged_b else 0:.3f} | "
          f"names something ELSE: {tally_b['WRONG'] / judged_b if judged_b else 0:.3f}")

    # And what it does to the bucket that started this: the 37 nameless
    # fields, reported as captions rather than scored - the persona cannot
    # judge them, for the reason in this module's docstring.
    shutil.rmtree(HOME, ignore_errors=True)
    lib = Library(HOME)
    seed_library(lib)
    forma = Forma(lib, Policy())
    recovered = blank = 0
    for path in sorted(FILLED.glob("*-filled.pdf")):
        try:
            spec, channel = forma.resolve(str(path))
            channel.close()
        except Exception:
            continue
        targets = [f for f in spec.fields if _nameless(f.label, f.key)]
        if not targets:
            continue
        doc = pymupdf.open(str(path))
        try:
            rects = {}
            for page in doc:
                for w in (page.widgets() or []):
                    rects.setdefault(w.field_name, (page, w.rect))
            for f in targets:
                spot = rects.get(f.locator or f.key)
                cap = caption_for(*spot) if spot else ""
                if _words(cap):
                    recovered += 1
                else:
                    blank += 1
        finally:
            doc.close()
    total_nameless = recovered + blank
    print(f"nameless fields in the corpus: {total_nameless} | "
          f"position offers a caption for {recovered} "
          f"({recovered / total_nameless if total_nameless else 0:.3f})")

    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "geoname",
            "judged": judged, **{k: tally[k] for k in tally},
            "b": {k: tally_b[k] for k in tally_b},
            "b_recovery_rate": round(named_b / judged_b, 4) if judged_b else 0.0,
            "b_wrong_rate": round(tally_b["WRONG"] / judged_b, 4) if judged_b else 0.0,
            "recovery_rate": round(named / judged, 4) if judged else 0.0,
            "wrong_rate": round(tally["WRONG"] / judged, 4) if judged else 0.0,
            "nameless_fields": total_nameless, "nameless_with_caption": recovered,
        }) + "\n")
    (ROOT / "geoname-results.json").write_text(json.dumps(misses, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
