"""Every fillable form is its own twin.

`twin_check.py` scores the vector rung against the form author's boxes, but
it could only do it for three forms - the ones that exist in the corpus
twice, flat and fillable. Three CRA forms is a narrow place to learn what a
blank looks like, and when twin precision fell to 0.791 there was no way to
tell whether that was Forma's number or theirs.

It does not need a second file. Strip the widgets out of any AcroForm PDF and
the flat rung will read the page as a form it has never seen - and the
widgets that were stripped are the author's own statement of where the blanks
are. Sixty-five documents in the corpus, forty-six of them fillable: the
reference is as wide as the corpus now.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from forma.channels.flat import FlatPdfChannel  # noqa: E402
from forma.model import FieldKind  # noqa: E402

from twin_check import NEAR_Y, author_boxes, pair, why_extra  # noqa: E402

WORK = ROOT / "selftwin"


def stripped(src: Path) -> Path:
    """The same page with its widgets removed - what a print-out looks like."""
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"{src.stem}-flat.pdf"
    doc = pymupdf.open(str(src))
    try:
        for page in doc:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        doc.save(str(out))
    finally:
        doc.close()
    return out


def blanks_of(path: Path) -> list[dict]:
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(path))
    try:
        spec = ch.resolve()
        return [{"page": ch._slots[f.key]["page"],
                 "x0": ch._slots[f.key]["rect"].x0,
                 "x1": ch._slots[f.key]["rect"].x1,
                 "y": ch._slots[f.key]["baseline"], "key": f.key}
                for f in spec.fields
                if ch._slots[f.key]["kind"] is not FieldKind.CHECKBOX]
    finally:
        ch.close()


def duplicate_boxes(boxes: list[dict]) -> int:
    """Author boxes drawn twice at the same place on the same page.

    A PDF field may own several widget annotations, and counting one place to
    write as two would inflate the denominator exactly as a self-embedded
    iframe inflated the web one (DESIGN.md §10.76). Measured every run rather
    than assumed absent.
    """
    seen: dict[tuple, int] = {}
    for b in boxes:
        key = (b["page"], round(b["x0"]), round(b["x1"]), round(b["y"]))
        seen[key] = seen.get(key, 0) + 1
    return sum(n - 1 for n in seen.values() if n > 1)


def dropped_by_reader(boxes: list[dict], blanks: list[dict]) -> int:
    """Author boxes that fall off the reference because Forma read nothing.

    The reference keeps only pages where BOTH sides found something, so a
    page the reader fails on takes the author's boxes with it and the recall
    denominator shrinks to fit the reader. This counts the shrinkage.
    """
    pages = {s["page"] for s in blanks}
    return sum(1 for b in boxes if b["page"] not in pages)


def main(argv: list[str]) -> int:
    pdfs = sorted((ROOT / "pdf").glob("*.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]

    rows = []
    for src in pdfs:
        boxes = author_boxes(src)
        if len(boxes) < 5:
            continue                      # not a fillable form
        try:
            flat = stripped(src)
            blanks = blanks_of(flat)
        except Exception as exc:          # noqa: BLE001
            rows.append({"form": src.stem, "error": f"{type(exc).__name__}: {exc}"[:60]})
            continue
        # The denominator MOVES when Forma's reader runs: a page on which it
        # finds nothing drops out of the reference, taking the author's boxes
        # with it. 19 boxes of 2,991 across four forms. That is the same
        # coupling the web reference had three times over, so the figure is
        # reported over BOTH denominators rather than only the kinder one.
        declared = len(boxes)
        lost_here = dropped_by_reader(boxes, blanks)
        pages = {b["page"] for b in boxes} & {s["page"] for s in blanks}
        boxes = [b for b in boxes if b["page"] in pages]
        blanks = [s for s in blanks if s["page"] in pages]
        if not boxes:
            continue
        hit, missed, extra = pair(boxes, blanks)
        causes = why_extra(flat, boxes, extra)
        silent = sum(v for k, v in causes.items() if k.startswith("author's silence"))
        rows.append({
            "author_silence": silent,
            "form": src.stem, "boxes": len(boxes), "declared": declared,
            "dupes": duplicate_boxes(boxes), "lost": lost_here,
            "blanks": len(blanks),
            "matched": hit,
            "recall": round(hit / len(boxes), 3),
            "precision": round(hit / len(blanks), 3) if blanks else 0.0,
            "causes": causes,
            "precision_fair": round(hit / (len(blanks) - silent), 3)
                              if len(blanks) - silent > 0 else 0.0,
        })

    print(f"{'form':<32}{'boxes':>7}{'blanks':>8}{'matched':>9}"
          f"{'recall':>8}{'precision':>11}")
    for r in rows:
        if "error" in r:
            print(f"{r['form'][:31]:<32} {r['error']}")
            continue
        print(f"{r['form'][:31]:<32}{r['boxes']:>7}{r['blanks']:>8}"
              f"{r['matched']:>9}{r['recall']:>8.3f}{r['precision']:>11.3f}")
    scored = [r for r in rows if "error" not in r]
    b = sum(r["boxes"] for r in scored)
    s = sum(r["blanks"] for r in scored)
    h = sum(r["matched"] for r in scored)
    print(f"\nself-twins: {len(scored)} fillable forms read as if printed | "
          f"author boxes {b} | blanks offered {s} | matched {h}")
    silent = sum(r.get("author_silence", 0) for r in scored)
    print(f"recall {h / b if b else 0:.3f} | precision {h / s if s else 0:.3f}")
    print(f"of the blanks counted against precision, {silent} are the author's "
          f"own silence - a column he boxes on another row, or a signature "
          f"line no AcroForm can carry")
    print(f"precision counting only blanks the form does NOT want: "
          f"{h / (s - silent) if s - silent > 0 else 0:.3f}")
    declared = sum(r.get("declared", r["boxes"]) for r in scored)
    dupes = sum(r.get("dupes", 0) for r in scored)
    lost = sum(r.get("lost", 0) for r in scored)
    print(f"\nrecall over fields ATTEMPTED (pages Forma read)  "
          f"{h / b if b else 0:.3f}")
    print(f"recall over fields FOUND (every box the author drew) "
          f"{h / declared if declared else 0:.3f}")
    verdict = "clean" if not (lost or dupes) else "COUPLED"
    print(f"independence audit [{verdict}]: {lost} author boxes dropped "
          f"because Forma found nothing on their page, {dupes} boxes drawn twice")
    if lost or dupes:
        print("  the ATTEMPTED figure is scored on a denominator the reader "
              "helped choose; the FOUND figure is not")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "selftwin",
            "forms": len(scored), "author_boxes": b, "blanks": s, "matched": h,
            "recall": round(h / b, 4) if b else 0.0,
            "declared": declared, "dropped_by_reader": lost, "dupes": dupes,
            "recall_found": round(h / declared, 4) if declared else 0.0,
            "precision": round(h / s, 4) if s else 0.0,
            "author_silence": silent,
            "precision_fair": round(h / (s - silent), 4) if s - silent > 0 else 0.0,
        }) + "\n")
    (ROOT / "selftwin-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
