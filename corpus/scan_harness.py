"""How far the two rungs AGREE about a real page.

WARNING, and the reason this file no longer carries the scan rung's accuracy:
everything here is scored against the VECTOR reading of the same page, so its
numbers move whenever the vector rung changes. They did - 0.884 to 0.751 in a
week - without the scan reader being touched, because every vector fix added
blanks a scan cannot see.

The scan rung's own accuracy lives in `scanauthor_check.py`, which scores it
against the form author's widgets: a reference that moves for neither rung.
What remains here is still worth measuring - where the two readers disagree
is where a form is ambiguous - but read it as AGREEMENT, not accuracy.

Scan rung against REAL layouts.

The OCR rung has only ever been measured on fixtures I drew myself. This takes
real government forms out of the corpus, degrades them into scans (render,
tilt, add sensor noise, JPEG), and asks how much of the form survives the round
trip - scoring against the vector reading of the same page, which is the best
ground truth available without a flatbed scanner.

Nothing here touches the network and nothing is submitted.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT.parent / "examples"))

import pymupdf  # noqa: E402

from forma.channels.flat import FlatPdfChannel  # noqa: E402
from forma.model import FieldKind  # noqa: E402
from make_scan_fixtures import degrade  # noqa: E402

WORK = ROOT / "scans"
# A blank is "the same blank" if its write anchor lands within this many points
# of the vector one. Half a line of text: close enough to be the same slot,
# far enough to tolerate OCR's idea of where a caption ends.
TOLERANCE = 14.0


def slots(path: Path, *, ocr: bool, pages: int | None = None,
          dpi: int = 200) -> list[dict]:
    ch = FlatPdfChannel(ocr=ocr, prose_ok=True, ocr_dpi=dpi)
    ch.open(str(path))
    try:
        spec = ch.resolve()
        out = []
        for f in spec.fields:
            s = ch._slots[f.key]
            if pages is not None and s["page"] >= pages:
                continue
            r = s["rect"]
            out.append({"page": s["page"], "x": s["x"], "y": s["baseline"],
                        "rx": r.x0, "rx1": r.x1,
                        "kind": f.kind.value, "label": f.label})
        return out
    finally:
        ch.close()


def match(truth: list[dict], found: list[dict]) -> tuple[int, int, int, list[float]]:
    """Greedy nearest-first pairing. (matched, missed, extra, anchor drift)

    Pairing is on the RULE - the printed mark itself - not on the write
    anchor, which is derived from where OCR thought the caption ended and so
    inherits every wobble in the text reading. Measuring detection with the
    anchor conflates "did it find the blank" with "did it read the caption the
    same way", and at 300 dpi OCR reads captions differently enough to make a
    found blank look like a miss plus a phantom. The anchor is still worth
    knowing, so it comes back as a separate drift series.
    """
    # Globally nearest first, not first-come-first-served. Walking `truth`
    # in order let a rule 13.6 points away claim a scan line that another
    # rule was sitting 1.4 points from, and the starved one was then counted
    # as a scan miss: three of the CRA T1044's eleven "misses" were this
    # scorer, not the reader. Pairing by distance is order-independent.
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
    drift: list[float] = []
    for d, i, j in pairs:
        if i in used_t or j in used_f:
            continue
        used_t.add(i)
        used_f.add(j)
        drift.append(abs(found[j]["x"] - truth[i]["x"]))
    hits = len(used_t)
    return hits, len(truth) - hits, len(found) - len(used_f), drift


def first_pages(src: Path, out: Path, n: int) -> Path:
    doc = pymupdf.open(src)
    keep = pymupdf.open()
    keep.insert_pdf(doc, from_page=0, to_page=min(n, doc.page_count) - 1)
    keep.save(str(out))
    keep.close()
    doc.close()
    return out


def main(argv: list[str]) -> int:
    # --dpi sets BOTH the resolution the "scan" is captured at and the
    # resolution Forma reads it at: a 200 dpi scan upsampled to 300 gains
    # nothing, so the two only mean anything together.
    dpi = 200
    names = []
    for arg in argv:
        if arg.startswith("--dpi="):
            dpi = int(arg.split("=", 1)[1])
        else:
            names.append(arg)
    return run(names, dpi)


def run(names: list[str], dpi: int) -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    pdfs = sorted((ROOT / "pdf").glob("*.pdf"))
    if names:
        pdfs = [p for p in pdfs if any(n in p.name for n in names)]
    rows = []
    for src in pdfs:
        t0 = time.time()
        cut = first_pages(src, WORK / f"{src.stem}-p1.pdf", 2)
        try:
            truth = slots(cut, ocr=False)
        except Exception as exc:
            print(f"{src.stem:<28} skipped: {type(exc).__name__}: {exc}"[:110])
            continue
        scan = WORK / f"{src.stem}-scan-{dpi}.pdf"
        degrade(cut, scan, dpi=dpi, skew_deg=0.7, noise_sigma=9.0,
                jpeg_quality=55, seed=11)
        try:
            found = slots(scan, ocr=True, dpi=dpi)
        except Exception as exc:
            print(f"{src.stem:<28} scan failed: {type(exc).__name__}: {exc}"[:110])
            continue
        hit, miss, phantom, drift = match(truth, found)
        # Ruled blanks and tick boxes are different detectors - a long run of
        # dark pixels versus four short strokes making a square - and one
        # number covering both hides which of them is failing. Boxes were
        # only ever compared by COUNT (30 found, 30 in the original), which
        # says nothing about whether they are the same thirty.
        def _kind(rows, box):
            return [r for r in rows
                    if (r["kind"] == "checkbox") is box]
        rule_hit, _, rule_extra, _ = match(_kind(truth, False), _kind(found, False))
        box_hit, _, box_extra, _ = match(_kind(truth, True), _kind(found, True))
        boxes_t = len(_kind(truth, True))
        boxes_f = len(_kind(found, True))
        rules_t = len(_kind(truth, False))
        rules_f = len(_kind(found, False))
        rows.append({
            "form": src.stem, "vector": len(truth), "scan": len(found),
            "matched": hit, "missed": miss, "extra": phantom,
            "boxes_vector": boxes_t, "boxes_scan": boxes_f,
            "boxes_matched": box_hit, "boxes_extra": box_extra,
            "box_recall": round(box_hit / boxes_t, 3) if boxes_t else None,
            "rules_vector": rules_t, "rules_scan": rules_f,
            "rules_matched": rule_hit, "rules_extra": rule_extra,
            "rule_recall": round(rule_hit / rules_t, 3) if rules_t else None,
            "anchor_drift_median": round(sorted(drift)[len(drift) // 2], 1) if drift else None,
            "anchor_within_tolerance": sum(1 for d in drift if d <= TOLERANCE),
            "recall": round(hit / len(truth), 3) if truth else 0.0,
            # "agreement", not precision: an extra detection is not a false
            # positive unless the page says so. The vector rung has been wrong
            # twice now (18 drawn tick boxes it missed, 7 section markers it
            # invented), so it is a reference, not truth.
            "agreement": round(hit / len(found), 3) if found else 0.0,
            "seconds": round(time.time() - t0, 1),
        })
        r = rows[-1]
        print(f"{r['form'][:27]:<28} vector {r['vector']:>3} scan {r['scan']:>3} "
              f"matched {r['matched']:>3} extra {r['extra']:>3} "
              f"recall {r['recall']:.2f} agreement {r['agreement']:.2f} "
              f"rules {r['rules_matched']}/{r['rules_vector']} "
              f"boxes {r['boxes_matched']}/{r['boxes_vector']} "
              f"drift {r['anchor_drift_median']}  {r['seconds']}s")

    if rows:
        v = sum(r["vector"] for r in rows)
        h = sum(r["matched"] for r in rows)
        f = sum(r["scan"] for r in rows)
        bt = sum(r["boxes_vector"] for r in rows)
        bf = sum(r["boxes_scan"] for r in rows)
        recall = h / v if v else 0.0
        precision = h / f if f else 0.0
        rt = sum(r["rules_vector"] for r in rows)
        rh = sum(r["rules_matched"] for r in rows)
        rf = sum(r["rules_scan"] for r in rows)
        bh = sum(r["boxes_matched"] for r in rows)
        print(f"\nAGREEMENT between the rungs (NOT the scan rung's accuracy - "
              f"see scanauthor_check.py):")
        print(f"{len(rows)} forms at {dpi} dpi | vector blanks {v} | "
              f"scan blanks {f} | matched {h}\nrecall {recall:.3f} | "
              f"agreement {precision:.3f}")
        print(f"  ruled blanks: {rh}/{rt} matched by position "
              f"(recall {rh / rt if rt else 0:.3f}, "
              f"agreement {rh / rf if rf else 0:.3f})")
        print(f"  tick boxes:   {bh}/{bt} matched by position "
              f"(recall {bh / bt if bt else 0:.3f}, "
              f"agreement {bh / bf if bf else 0:.3f}) - "
              f"counted alone it was {bt} -> {bf}")
        (ROOT / f"scan-results-{dpi}.json").write_text(json.dumps(rows, indent=2))
        # Same line format as the fill harness, so the two series live together.
        with (ROOT / "history.jsonl").open("a") as fh:
            fh.write(json.dumps({
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "kind": "scan", "dpi": dpi, "forms": len(rows),
                "vector_blanks": v, "scan_blanks": f, "matched": h,
                "recall": round(recall, 4), "agreement": round(precision, 4),
                "boxes_vector": bt, "boxes_scan": bf,
                "boxes_matched": bh,
                "box_recall": round(bh / bt, 4) if bt else None,
                "rules_vector": rt, "rules_scan": rf, "rules_matched": rh,
                "rule_recall": round(rh / rt, 4) if rt else None,
                "rule_agreement": round(rh / rf, 4) if rf else None,
                "anchor_within_tolerance": sum(r["anchor_within_tolerance"]
                                               for r in rows),
            }) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
