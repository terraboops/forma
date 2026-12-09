"""Score the scan rung against the form's author, not against the vector rung.

`scan_harness.py` compares what a scan reader finds with what the VECTOR
reader finds on the same page. That was the only reference available when it
was written, and it has quietly stopped measuring the scan rung: every fix to
the vector rung this week added real blanks a scan cannot see - a tint is
paper, a hairline divider is nothing - so the scan figure fell from 0.884 to
0.751 without the scan reader changing at all.

A fillable form's own widgets are the author's statement of where the blanks
are, and they do not move when either rung changes. So: take a fillable form,
degrade it into a scan, read the scan, and score against the widgets. The two
rungs now have separate references and each number moves only for its own
reason.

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

from make_scan_fixtures import degrade  # noqa: E402
from scan_harness import first_pages, slots  # noqa: E402
from scanauthor_baseline import load as _frozen  # noqa: E402
from twin_check import author_boxes  # noqa: E402

WORK = ROOT / "scans"
PAGES = 2
NEAR_Y = 12.0


def pair(boxes: list[dict], found: list[dict], want_used: bool = False):
    """Globally nearest first, the same rule every other scorer here uses."""
    cand = []
    for i, b in enumerate(boxes):
        for j, s in enumerate(found):
            if b["page"] != s["page"] or abs(b["y"] - s["y"]) > NEAR_Y:
                continue
            overlap = min(b["x1"], s["rx1"]) - max(b["x0"], s["rx"])
            shorter = min(b["x1"] - b["x0"], s["rx1"] - s["rx"])
            if shorter <= 0 or overlap < 0.4 * shorter:
                continue
            cand.append((abs(b["y"] - s["y"]), i, j))
    cand.sort()
    ub, uf = set(), set()
    for _d, i, j in cand:
        if i in ub or j in uf:
            continue
        ub.add(i)
        uf.add(j)
    return (len(ub), uf) if want_used else len(ub)


def why_unmatched(boxes: list[dict], found: list[dict], used: set[int],
                  vector: list[dict]) -> dict[str, int]:
    """Name what the scan found where the author drew no box.

    Two of these are not scan defects at all. A column the author boxes on
    another row of the same table is his silence, not the reader's error
    (§10.57), and a blank BOTH readers find independently is very likely a
    real one that the fillable version simply does not carry.
    """
    by_page: dict[int, list[dict]] = {}
    for b in boxes:
        by_page.setdefault(b["page"], []).append(b)
    counts: dict[str, int] = {}
    for j, s in enumerate(found):
        if j in used:
            continue
        agrees = any(
            v["page"] == s["page"] and abs(v["y"] - s["y"]) <= NEAR_Y
            and min(v["x1"], s["rx1"]) - max(v["x0"], s["rx"])
            > 0.4 * min(v["x1"] - v["x0"], s["rx1"] - s["rx"])
            for v in vector)
        column = [b for b in by_page.get(s["page"], [])
                  if abs(b["y"] - s["y"]) > NEAR_Y and abs(b["y"] - s["y"]) < 140
                  and min(b["x1"], s["rx1"]) - max(b["x0"], s["rx"])
                  > 0.6 * min(b["x1"] - b["x0"], s["rx1"] - s["rx"])]
        if column:
            cause = "author's silence: a column boxed on another row"
        elif agrees:
            cause = "both rungs find it independently"
        else:
            cause = "only the scan finds it"
        counts[cause] = counts.get(cause, 0) + 1
    return counts


def one(src: Path, dpi: int) -> dict | None:
    boxes = [b for b in author_boxes(src) if b["page"] < PAGES]
    if len(boxes) < 5:
        return None
    WORK.mkdir(parents=True, exist_ok=True)
    cut = first_pages(src, WORK / f"{src.stem}-p1.pdf", PAGES)
    scan = WORK / f"{src.stem}-scan-{dpi}.pdf"
    degrade(cut, scan, dpi=dpi, skew_deg=0.7, noise_sigma=9.0,
            jpeg_quality=55, seed=11)
    try:
        found = [s for s in slots(scan, ocr=True, dpi=dpi)
                 if s["kind"] != "checkbox"]
    except Exception as exc:                      # noqa: BLE001
        return {"form": src.stem, "error": f"{type(exc).__name__}: {exc}"[:60]}
    hit, used = pair(boxes, found, want_used=True)
    try:
        from selftwin_check import blanks_of, stripped
        vector = [v for v in blanks_of(stripped(src)) if v["page"] < PAGES]
    except Exception:                              # noqa: BLE001
        vector = []
    causes = why_unmatched(boxes, found, used, vector)
    silent = causes.get("author's silence: a column boxed on another row", 0)
    return {"form": src.stem, "boxes": len(boxes), "found": len(found),
            "matched": hit, "causes": causes,
            "precision_fair": round(hit / (len(found) - silent), 3)
                              if len(found) - silent > 0 else 0.0,
            "boxes_here": len(boxes),
            "recall": round(hit / len(boxes), 3),
            "precision": round(hit / len(found), 3) if found else 0.0}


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
    print(f"{'form':<32}{'boxes':>7}{'found':>7}{'matched':>9}"
          f"{'recall':>8}{'precision':>11}")
    for r in rows:
        if "error" in r:
            print(f"{r['form'][:31]:<32} {r['error']}")
            continue
        print(f"{r['form'][:31]:<32}{r['boxes']:>7}{r['found']:>7}"
              f"{r['matched']:>9}{r['recall']:>8.3f}{r['precision']:>11.3f}")
    scored = [r for r in rows if "error" not in r]
    b = sum(r["boxes"] for r in scored)
    f = sum(r["found"] for r in scored)
    h = sum(r["matched"] for r in scored)
    print(f"\nscan rung vs the form authors: {len(scored)} forms at {dpi} dpi | "
          f"author boxes {b} | blanks found {f} | matched {h}")
    causes: dict[str, int] = {}
    for r in scored:
        for k, v in r.get("causes", {}).items():
            causes[k] = causes.get(k, 0) + v
    silent = causes.get("author's silence: a column boxed on another row", 0)
    print(f"recall {h / b if b else 0:.3f} | precision {h / f if f else 0:.3f}")
    print("what the scan found where the author drew no box:")
    for k, v in sorted(causes.items(), key=lambda kv: -kv[1]):
        print(f"   {v:>5}  {k}")
    print(f"precision once the author's own silence stops counting: "
          f"{h / (f - silent) if f - silent > 0 else 0:.3f}")
    print("This number moves only when the SCAN reader changes: its reference "
          "is the form's own widgets, not the vector rung's reading.")
    # The denominator against a COMMITTED CONSTANT, counted by a module that
    # imports nothing from forma (scanauthor_baseline.py). This rung was
    # never coupled to the reader - its page set is a constant - but nothing
    # checked the number was stable, and this repo has already produced one
    # transient that would have looked authoritative forever (DESIGN §10.80).
    frozen = _frozen()
    if frozen:
        seen = {r["form"]: r.get("boxes_here", 0) for r in scored}
        F = sum(frozen.get(k, 0) for k in seen)
        shrunk = sum(max(frozen.get(k, 0) - v, 0) for k, v in seen.items())
        grew = sum(max(v - frozen.get(k, 0), 0) for k, v in seen.items())
        missing = [k for k in seen if k not in frozen]
        verdict = "clean" if not (shrunk or grew or missing) else "SUSPECT"
        print(f"\nfrozen denominator (scanauthor_baseline.py, no reader "
              f"involved) {F} over {len(seen)} forms")
        print(f"recall over the FROZEN denominator {h / F if F else 0:.3f}")
        print(f"independence audit [{verdict}]: shrinkage {shrunk}, "
              f"growth {grew}, forms absent from the constant {len(missing)}")
        if missing:
            print(f"   not in the frozen set: {missing[:5]}")
    else:
        print("\nNO FROZEN BASELINE: run corpus/scanauthor_baseline.py --freeze")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "scanauthor",
            "dpi": dpi, "forms": len(scored), "author_boxes": b,
            "blanks_found": f, "matched": h,
            "recall": round(h / b, 4) if b else 0.0,
            "precision": round(h / f, 4) if f else 0.0,
            "causes": causes,
            "precision_fair": round(h / (f - silent), 4) if f - silent > 0 else 0.0,
        }) + "\n")
    (ROOT / "scanauthor-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
