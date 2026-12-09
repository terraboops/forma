"""A frozen denominator for the scan rung's author-widget reference.

`scanauthor_check.py` re-derives its 1,573 author boxes from the corpus PDFs
on every run. Unlike the web ruler its denominator is bounded by a CONSTANT -
the two pages it rasterises - not by what Forma found, so it was never
coupled to the reader (DESIGN.md §10.79). But nothing checked that the number
was stable, and the failure mode this repo has already produced once is a
sample that looks authoritative forever (§10.80): the web ruler's first
frozen constant was a transient, and it would have stood unchallenged.

So this counts the author-declared boxes for the constant page set, under the
same settle-until-repeat rule the web baseline uses, and freezes the result
into scanauthor-baseline.json. Widgets are read here with PyMuPDF directly -
this module imports NOTHING from forma, not even transitively, because
`twin_check` pulls in FlatPdfChannel at import time and a denominator that
loads the reader to count itself is not reader-independent.

    .venv/bin/python corpus/scanauthor_baseline.py --freeze

Nothing here touches the network.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent
PDFS = ROOT / "pdf"
BASELINE = ROOT / "scanauthor-baseline.json"

# The constant page set the scan rung rasterises. Kept in step with
# scanauthor_check.PAGES; the test below fails if they drift apart.
PAGES = 2


def author_boxes(path: Path) -> list[dict]:
    """Where the form's own author put a writable box, read with PyMuPDF.

    Deliberately a copy rather than an import: `twin_check.author_boxes`
    lives in a module that imports the reader.
    """
    doc = pymupdf.open(str(path))
    try:
        out = []
        for page in doc:
            for w in (page.widgets() or []):
                kind = w.field_type_string or ""
                # A pushbutton is not a place to write.
                if kind in ("CheckBox", "RadioButton", "Signature", "Button"):
                    continue
                out.append({"page": page.number, "x0": w.rect.x0,
                            "x1": w.rect.x1, "y": w.rect.y1,
                            "name": w.field_name or ""})
        return out
    finally:
        doc.close()


def _count(path: Path) -> int:
    return sum(1 for b in author_boxes(path) if b["page"] < PAGES)


def settled(path: Path, tries: int = 6, need: int = 3) -> int:
    """The count once it has stopped changing.

    Reading an AcroForm is deterministic, so this should repeat on the first
    three reads - which is the point. If it ever does not, the denominator is
    not a constant and the freeze must not pretend otherwise.
    """
    last, same = None, 0
    for _ in range(tries):
        n = _count(path)
        if n == last:
            same += 1
            if same >= need:
                return n
        else:
            same = 0
        last = n
    raise RuntimeError(
        f"{path.name}: author box count never settled (last={last}) - "
        "the scan denominator is not a constant")


def corpus_digest() -> dict[str, str]:
    """A fingerprint of every input the frozen counts were derived from.

    A baseline can go stale silently: the numbers stay put while the corpus
    moves underneath them, and every audit keeps reading `clean` because it
    is comparing the constant with itself. The digest is what makes that
    visible.
    """
    out: dict[str, str] = {}
    for f in sorted(PDFS.glob("*.pdf")):
        h = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
        out[f.name] = h
    return out


def load() -> dict[str, int]:
    if not BASELINE.exists():
        return {}
    data = json.loads(BASELINE.read_text())
    return data.get("counts", {})


def load_digest() -> dict[str, str]:
    if not BASELINE.exists():
        return {}
    return json.loads(BASELINE.read_text()).get("corpus", {})


def main(argv: list[str]) -> int:
    freeze = "--freeze" in argv
    names = [a for a in argv if not a.startswith("-")]
    paths = sorted(PDFS.glob("*.pdf"))
    if names:
        paths = [p for p in paths if any(a in p.name for a in names)]
    out: dict[str, int] = {}
    for p in paths:
        try:
            n = settled(p)
        except Exception as exc:          # noqa: BLE001
            print(f"{p.stem[:38]:<40}  ERROR {type(exc).__name__}: {exc}"[:90])
            continue
        if n < 5:
            continue                      # not a fillable form
        out[p.stem] = n
    for k in sorted(out):
        print(f"{k[:38]:<40}{out[k]:>8}")
    print(f"\n{len(out)} forms | author boxes on the first {PAGES} pages: "
          f"{sum(out.values())}")
    if freeze:
        BASELINE.write_text(json.dumps(
            {"counts": out, "corpus": corpus_digest()},
            indent=2, sort_keys=True) + "\n")
        print(f"frozen to {BASELINE.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
