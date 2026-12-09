"""Who owns the ruled-blank gap: the scan, or the reference?

Ruled blanks survive a 300 dpi scan 0.555 of the time - the weakest measured
number in the project. But that figure is scored against the VECTOR reading
of the same page, and the vector rung is a reference, not truth: it counts
table-cell borders that nobody would ever write on. One number blames the
scan for both kinds of miss.

So every ruled blank the scan did not find is attributed, per form:

  * **scan miss** - the vector slot is a real write-on blank and the scan
    reader failed to see it;
  * **vector phantom** - there was never a blank there to find.

The judgement is made without either detector's opinion wherever the corpus
allows it. Three of these forms (rc1, t1044, t2) exist in the corpus TWICE:
once as the flat English PDF and once as the fillable one, whose AcroForm
widgets are the form author's own statement of where a person writes. Where
that twin exists it is the ruler. Where it does not, a structural test on the
page's own vector art is used instead and reported in its own column, because
a rule that is one side of a closed cell with another rule a row-height above
it is a table, not a blank.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT.parent / "examples"))
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from forma.channels.flat import FlatPdfChannel  # noqa: E402

from scan_harness import TOLERANCE, first_pages, match, slots  # noqa: E402

WORK = ROOT / "scans"
PAGES = 2

# flat form -> the fillable twin whose widgets say where people write
TWINS = {"rc1-e": "rc1-fill", "t1044-e": "t1044-fill", "t2-e": "t2-fill"}


def widget_spots(path: Path, pages: int) -> list[tuple[int, float, float, float]]:
    doc = pymupdf.open(str(path))
    try:
        return [(p.number, w.rect.x0, w.rect.y1, w.rect.x1)
                for p in doc if p.number < pages
                for w in (p.widgets() or [])]
    finally:
        doc.close()


def art(path: Path, pages: int):
    """The page's own vector art: horizontal rules and vertical borders."""
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(path))
    try:
        ch.resolve()
    except Exception:
        pass
    out = {}
    for page in ch._pages:
        if page.number >= pages:
            continue
        out[page.number] = (ch._rules(page), ch._verticals(page))
    ch.close()
    return out


def is_table_border(slot, rules, verticals) -> bool:
    """A rule with a parallel rule a row-height away and a vertical border at
    an end is one side of a cell, not a line somebody writes on."""
    y, x0, x1 = slot["y"], slot["rx"], slot["rx1"]
    parallel = any(abs(ry - y) < 26 and abs(ry - y) > 1.5
                   and rx0 < x1 - 4 and rx1 > x0 + 4
                   for ry, rx0, rx1 in rules)
    if not parallel:
        return False

    def edge(x: float) -> bool:
        return any(vy0 - 2 <= y <= vy1 + 2 and abs(vx - x) < 6
                   for vx, vy0, vy1 in verticals)

    # BOTH ends, not either. A vertical at one end is what every cell in a
    # row has, including the ones people write in: this ruler called six of
    # the T1236's registration-number cells "table borders" when the printed
    # "RR" sits at x119-131 and the blank for the four-digit suffix is the
    # 45-point cell beside it. A ruler that invents phantoms is as bad as a
    # reader that invents blanks.
    return edge(x0) and edge(x1)


def one(src: Path, dpi: int) -> dict | None:
    cut = first_pages(src, WORK / f"{src.stem}-p1.pdf", PAGES)
    try:
        truth = [s for s in slots(cut, ocr=False) if s["kind"] != "checkbox"]
    except Exception:
        return None
    scan = WORK / f"{src.stem}-scan-{dpi}.pdf"
    if not scan.exists():
        return None
    try:
        found = [s for s in slots(scan, ocr=True, dpi=dpi) if s["kind"] != "checkbox"]
    except Exception:
        return None

    hit, _missed, extra, _drift = match(truth, found)
    # which vector slots went unmatched - paired globally nearest first, for
    # the reason in scan_harness.match: first-come-first-served invents
    # misses by letting a distant rule claim a close one's partner.
    pairs = []
    for i, t in enumerate(truth):
        for j, f in enumerate(found):
            if f["page"] != t["page"]:
                continue
            d = max(abs(f["rx"] - t["rx"]), abs(f["y"] - t["y"]))
            if d < TOLERANCE:
                pairs.append((d, i, j))
    pairs.sort()
    used_t: set[int] = set()
    used_f: set[int] = set()
    for d, i, j in pairs:
        if i in used_t or j in used_f:
            continue
        used_t.add(i)
        used_f.add(j)
    missed_slots = [t for i, t in enumerate(truth) if i not in used_t]

    twin = TWINS.get(src.stem)
    spots = widget_spots(ROOT / "pdf" / f"{twin}.pdf", PAGES) if twin else None
    pageart = art(cut, PAGES)

    scan_miss = phantom = 0
    for s in missed_slots:
        if spots is not None:
            # the author put a box here: a person writes here
            real = any(p == s["page"] and abs(wy - s["y"]) < 14
                       and wx0 < s["rx1"] + 8 and wx1 > s["rx"] - 8
                       for p, wx0, wy, wx1 in spots)
        else:
            rules, verticals = pageart.get(s["page"], ([], []))
            real = not is_table_border(s, rules, verticals)
        if real:
            scan_miss += 1
        else:
            phantom += 1
    return {"form": src.stem, "ruler": "fillable twin" if spots else "page art",
            "vector_rules": len(truth), "matched": hit, "extra": extra,
            "scan_miss": scan_miss, "vector_phantom": phantom}


def main(argv: list[str]) -> int:
    dpi = 300
    names = [a for a in argv if not a.startswith("--dpi=")]
    for a in argv:
        if a.startswith("--dpi="):
            dpi = int(a.split("=", 1)[1])
    pdfs = sorted((ROOT / "pdf").glob("*.pdf"))
    if names:
        pdfs = [p for p in pdfs if any(n in p.name for n in names)]

    rows = [r for r in (one(p, dpi) for p in pdfs) if r]
    print(f"{'form':<26}{'ruler':<16}{'rules':>6}{'found':>6}"
          f"{'SCAN MISS':>11}{'PHANTOM':>9}{'recall':>8}{'true recall':>12}")
    for r in rows:
        real = r["matched"] + r["scan_miss"]
        print(f"{r['form'][:25]:<26}{r['ruler']:<16}{r['vector_rules']:>6}"
              f"{r['matched']:>6}{r['scan_miss']:>11}{r['vector_phantom']:>9}"
              f"{r['matched'] / r['vector_rules'] if r['vector_rules'] else 0:>8.3f}"
              f"{r['matched'] / real if real else 0:>12.3f}")
    v = sum(r["vector_rules"] for r in rows)
    h = sum(r["matched"] for r in rows)
    sm = sum(r["scan_miss"] for r in rows)
    ph = sum(r["vector_phantom"] for r in rows)
    print(f"\n{len(rows)} forms at {dpi} dpi | vector rules {v} | matched {h} | "
          f"scan missed {sm} | vector phantoms {ph}")
    print(f"recall as reported {h / v if v else 0:.3f} | "
          f"recall against real blanks only {h / (h + sm) if h + sm else 0:.3f} | "
          f"the reference owns {ph / (ph + sm) if ph + sm else 0:.3f} of the gap")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "scansplit",
            "dpi": dpi, "forms": len(rows), "vector_rules": v, "matched": h,
            "scan_miss": sm, "vector_phantom": ph,
            "recall_reported": round(h / v, 4) if v else 0.0,
            "recall_real_blanks": round(h / (h + sm), 4) if h + sm else 0.0,
            "reference_share_of_gap": round(ph / (ph + sm), 4) if ph + sm else 0.0,
        }) + "\n")
    (ROOT / "scansplit-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
