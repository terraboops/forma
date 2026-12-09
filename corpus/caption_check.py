"""How often did caption reading interleave two printed lines?

The CBT budget grid exposed it: a caption band is collected by vertical
midpoint and was then ordered by x ALONE, so a band spanning two stacked
header rows produced "descriptions by of Start your Date proposed End".

The defect is measurable exactly, with no ground truth needed. A caption is
scrambled iff its words come from two or more printed lines AND their x-order
differs from reading order (row by row, then across). `_join` counts both, and
also counts how many captions the row-aware ordering actually CHANGED, so the
fix is reported by its effect rather than by assertion.

Nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from forma.channels.flat import CAPTION_STATS, FlatPdfChannel  # noqa: E402

sys.path.insert(0, str(ROOT))
from selftwin_check import author_boxes, stripped  # noqa: E402

PDFS = ROOT / "pdf"


def main(argv: list[str]) -> int:
    paths = sorted(PDFS.glob("*.pdf"))
    if argv:
        paths = [p for p in paths if any(a in p.name for a in argv)]
    for k in CAPTION_STATS:
        CAPTION_STATS[k] = 0
    worst: list[tuple[int, str]] = []
    forms = 0
    for path in paths:
        before = dict(CAPTION_STATS)
        # The self-twin reference: a fillable form read as if it were
        # printed. prose_ok because stripping the widgets leaves a page the
        # prose guard would otherwise refuse.
        try:
            if len(author_boxes(path)) >= 5:
                path = stripped(path)
        except Exception:
            pass
        ch = FlatPdfChannel(prose_ok=True)
        try:
            ch.open(str(path))
            ch.resolve()
            forms += 1
        except Exception:
            continue
        finally:
            try:
                ch.close()
            except Exception:
                pass
        n = CAPTION_STATS["interleaved"] - before["interleaved"]
        if n:
            worst.append((n, path.stem))

    s = CAPTION_STATS
    caps, multi, inter = s["captions"], s["multirow"], s["interleaved"]
    print(f"forms read: {forms}")
    print(f"caption reads            {caps:>7}")
    print(f"  spanning >1 printed row{multi:>7} ({multi / caps if caps else 0:.3f})")
    print(f"  INTERLEAVED (scrambled){inter:>7} ({inter / caps if caps else 0:.3f} "
          f"of all captions, {inter / multi if multi else 0:.3f} of multi-row)")
    print(f"  reordered by the fix   {s['changed']:>7}")
    print("\nworst forms:")
    for n, name in sorted(worst, reverse=True)[:12]:
        print(f"   {n:>4}  {name}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "caption",
            "forms": forms, "captions": caps, "multirow": multi,
            "interleaved": inter, "changed": s["changed"],
            "interleaved_rate": round(inter / caps, 4) if caps else 0.0,
        }) + "\n")
    (ROOT / "caption-results.json").write_text(json.dumps(
        {"stats": s, "worst": sorted(worst, reverse=True)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
