"""What does a scan of each saved real form break? Offline, seeded.

A clean corpus is a friendly witness: 0.997 coverage was measured on 70 PDFs
exactly as their authors published them, and every one has now been read
many times. This re-renders each saved document as a person would actually
hand it over - printed and scanned - and feeds it through the same flat/OCR
path a supplied scan takes.

Two variants per document, each seeded from the document's name so the same
seed always yields the same pixels:

  scan-200   200 dpi, +0.7 deg skew, lamp gradient, noise sigma 9, JPEG q55
  scan-150   150 dpi, -1.2 deg skew, lamp gradient, noise sigma 14, JPEG q45

OCR costs seconds per page, so each document is cut to its first PAGES pages
- and the clean baseline is re-measured on the SAME cut, so the delta
compares like with like. The whole-corpus 0.997 is printed beside it for
reference, not as the comparison.

Two numbers per run, because either alone can flatter:

  coverage   written / found - the headline's own definition. On a scan it
             can stay high while the reader finds far fewer fields.
  retained   of the text fields the clean read wrote, how many the scan read
             also wrote IN THE SAME PLACE - paired one-to-one by position
             (page, line, 40% overlap), the rule every reference here uses.
             A first draft compared counts, and scored a scan that wrote 27
             fields against the clean read's 24 as "kept 1.12" - which says
             nothing about whether they were the same fields.

Nothing here touches the network: every input is a saved local copy.

    .venv/bin/python corpus/mutation_sweep.py            # all 70
    .venv/bin/python corpus/mutation_sweep.py t2-e rc1   # a subset
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "examples"))

PDFS = ROOT / "pdf"
WORK = ROOT / "mutation"
PAGES = 2
CLEAN_CORPUS = 0.997          # DESIGN.md §10.87 - whole documents, as published

VARIANTS = {
    "scan-200": {"dpi": 200, "skew_deg": 0.7, "noise_sigma": 9.0, "jpeg_quality": 55},
    "scan-150": {"dpi": 150, "skew_deg": -1.2, "noise_sigma": 14.0, "jpeg_quality": 45},
}


def seed_for(stem: str, variant: str) -> int:
    """Stable across runs and machines - not Python's salted hash()."""
    return zlib.crc32(f"{stem}:{variant}".encode()) & 0x7FFFFFFF


def make_variant(src: Path, variant: str) -> Path:
    from make_scan_fixtures import degrade
    from scan_harness import first_pages
    WORK.mkdir(parents=True, exist_ok=True)
    cut = first_pages(src, WORK / f"{src.stem}-cut.pdf", PAGES)
    out = WORK / f"{src.stem}-{variant}.pdf"
    degrade(cut, out, seed=seed_for(src.stem, variant), **VARIANTS[variant])
    return out


def pixels_digest(pdf: Path) -> str:
    """What a variant IS: its page images, not the file's metadata."""
    import pymupdf
    h = hashlib.sha256()
    doc = pymupdf.open(str(pdf))
    try:
        for page in doc:
            for img in page.get_images(full=True):
                h.update(doc.extract_image(img[0])["image"])
    finally:
        doc.close()
    return h.hexdigest()[:16]


def _fill(path: Path, home: Path, **kwargs) -> dict:
    from forma.core import Forma, Policy
    from forma.library import Library
    from harness import Synthetic, seed_library
    shutil.rmtree(home, ignore_errors=True)
    lib = Library(home)
    seed_library(lib)
    forma = Forma(lib, Policy())                       # the SHIPPED policy
    out = path.with_name(path.stem + "-filled.pdf")
    try:
        result = forma.run(str(path), Synthetic(), submit=True, learn=False,
                           channel_kwargs={**kwargs, "output": str(out)},
                           on_confirm=lambda _r: True)
    except Exception as exc:                           # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    res = result.report.results
    written_keys = {r.key for r in res if r.ok}
    geo = []
    fields = {f.key: f for f in result.spec.fields}
    boxes = _widget_boxes(path) if not kwargs.get("flat") else {}
    for k in written_keys:
        f = fields.get(k)
        if f is None or f.kind.value in ("checkbox", "radio"):
            continue
        if kwargs.get("flat"):
            x0, _y0, x1, _y1 = f.meta["rect"]
            geo.append({"page": f.page, "x0": x0, "x1": x1,
                        "y": f.meta["baseline"]})
        # By the field's LOCATOR - the true PDF field name. Stripping a "#n"
        # de-duplication suffix from the key instead silently dropped 17 of
        # Halifax's 26 text fields, because "#" is part of real names there:
        # "Charity #", "Amount ($) #1".
        elif (f.locator or k) in boxes:
            geo.append(boxes[f.locator or k])
    # Where every REFUSED text field sat, so a failure can be sorted into
    # "a real blank the verifier could not read back" and "a slot that was
    # never a blank" against the author's own boxes.
    refused_geo = []
    if kwargs.get("flat"):
        for r in res:
            f = fields.get(r.key)
            if r.ok or f is None or f.kind.value in ("checkbox", "radio"):
                continue
            x0, _y0, x1, _y1 = f.meta["rect"]
            refused_geo.append({"key": r.key, "page": f.page, "x0": x0,
                                "x1": x1, "y": f.meta["baseline"],
                                "error": (r.error or "")[:90]})
    return {
        "found": len(result.spec.fields),
        "written": len(written_keys),
        "geo": geo,
        "refused_geo": refused_geo,
        "refused": [f"{r.key}: {(r.error or '')[:80]}" for r in res if not r.ok],
        "declined": [f"{p.key}: {p.reason[:80]}" for p in result.plan.skipped],
    }


def _widget_boxes(path: Path) -> dict[str, dict]:
    """Where each AcroForm field sits, by name - its first widget."""
    from twin_check import author_boxes
    out: dict[str, dict] = {}
    for b in author_boxes(path):
        out.setdefault(b["name"], b)
    return out


def retained(clean: dict, scan: dict) -> int:
    """Clean-read text fields the scan also wrote in the same place."""
    from twin_check import pair
    if "error" in clean or "error" in scan:
        return 0
    hit, _missed, _extra = pair(clean.get("geo", []), scan.get("geo", []))
    return hit


def one(stem: str) -> dict:
    """The clean cut and both variants of one document."""
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")    # tesseract, one core each
    import pymupdf
    from scan_harness import first_pages
    src = PDFS / f"{stem}.pdf"
    WORK.mkdir(parents=True, exist_ok=True)
    cut = first_pages(src, WORK / f"{stem}-cut.pdf", PAGES)
    d = pymupdf.open(str(cut))
    try:
        widgets = any(True for p in d for _ in (p.widgets() or []))
        words = sum(len(p.get_text("words")) for p in d)
    finally:
        d.close()
    home = WORK / "homes" / stem
    clean_kwargs = {} if widgets else ({"flat": True} if words else
                                       {"flat": True, "ocr": True})
    row = {"form": stem, "fillable": widgets,
           "clean": _fill(cut, home, **clean_kwargs), "variants": {}}
    for v in VARIANTS:
        t0 = time.time()
        var = make_variant(src, v)
        r = _fill(var, home, flat=True, ocr=True)
        r["seconds"] = round(time.time() - t0, 1)
        r["pixels"] = pixels_digest(var)
        r["retained"] = retained(row["clean"], r)
        row["variants"][v] = r
    return row


def main(argv: list[str]) -> int:
    stems = sorted(p.stem for p in PDFS.glob("*.pdf"))
    if argv:
        stems = [s for s in stems if any(a in s for a in argv)]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=min(len(stems), os.cpu_count() or 4)) as pool:
        rows = list(pool.map(one, stems))
    (ROOT / "mutation-results.json").write_text(json.dumps(rows, indent=2))
    report(rows)
    print(f"\n({len(rows)} documents x {len(VARIANTS)} variants = "
          f"{len(rows) * len(VARIANTS)} scanned variants, {time.time() - t0:.0f}s)")
    return 0


def _cov(r: dict) -> float | None:
    if "error" in r or not r.get("found"):
        return None
    return r["written"] / r["found"]


def report(rows: list[dict]) -> None:
    print(f"\n{'form':<32}{'clean':>11}", end="")
    for v in VARIANTS:
        print(f"{v:>22}", end="")
    print()
    tot = {"clean": [0, 0]} | {v: [0, 0] for v in VARIANTS}
    kept = {v: 0 for v in VARIANTS}
    clean_geo = sum(len(r["clean"].get("geo", [])) for r in rows
                    if "error" not in r["clean"])
    for row in rows:
        c = row["clean"]
        cell = (f"{c['written']:>4}/{c['found']:<4}" if "error" not in c
                else "   declined")
        print(f"{row['form'][:31]:<32}{cell:>11}", end="")
        if "error" not in c:
            tot["clean"][0] += c["written"]
            tot["clean"][1] += c["found"]
        for v in VARIANTS:
            r = row["variants"][v]
            if "error" in r:
                print(f"{'NOT READ':>22}", end="")
                continue
            tot[v][0] += r["written"]
            tot[v][1] += r["found"]
            kept[v] += r.get("retained", 0)
            g = len(c.get("geo", [])) if "error" not in c else 0
            ret = f"{r.get('retained', 0) / g:.2f}" if g else "  - "
            print(f"{r['written']:>7}/{r['found']:<5} kept {ret}", end="")
        print()
    cw, cf = tot["clean"]
    print(f"\nclean-corpus baseline (whole documents, as published): "
          f"{CLEAN_CORPUS:.3f}")
    print(f"clean, first {PAGES} pages (the like-for-like baseline): "
          f"coverage {cw / cf:.3f}  ({cw} of {cf} written)")
    for v in VARIANTS:
        w, f = tot[v]
        cov = w / f if f else 0.0
        print(f"{v:<9} coverage {cov:.3f}  (delta {cov - cw / cf:+.3f} vs the "
              f"clean cut)  |  retained {kept[v]}/{clean_geo} = "
              f"{kept[v] / clean_geo if clean_geo else 0:.3f} of the clean "
              f"read's text fields, in the same place")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
