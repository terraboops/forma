"""Three real grant forms, end to end through the flat channel.

The ablation (ablation_check.py) measures the rules one at a time; it says
nothing about whether they hold together on the forms they were written for.
This fills whole real forms the way a person would - resolve, interview,
write, verify - and then asks the question fill accuracy cannot: did the ink
land where the form wants it?

    CBT     cbt-cultural-fire-worksheet - Columbia Basin Trust's own grant
            application worksheet. CBT publishes it as .docx; the corpus PDF
            is a local render of that file (DESIGN.md §10.69).
    GoC     sshrc-institutional-grant - a SSHRC (federal granting agency)
            application. It is fillable, so it goes through the flat channel
            as a PRINTED COPY: widgets removed, exactly what a person holds
            after printing it. Its widgets then say where ink belongs, so this
            form gets a placement score.
    BC Gov  the corpus holds no BC Government GRANT application; the one BC
            grant document is a programme guide the channel correctly declines
            as prose. bc-coop-director-change stands in, and is reported as a
            BC Government registry form, not a grant.

Nothing is submitted anywhere: "submit" writes the filled copy to
corpus/out/realforms/. Nothing here touches the network.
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

from harness import HOME, Synthetic, seed_library  # noqa: E402
from twin_check import NEAR_Y, author_boxes  # noqa: E402

PDFS = ROOT / "pdf"
OUT = ROOT / "out" / "realforms"

FORMS = [
    # (body, corpus stem, printed copy of a fillable form?, is it a grant?)
    ("Columbia Basin Trust", "cbt-cultural-fire-worksheet", False, True),
    ("Government of Canada", "sshrc-institutional-grant", True, True),
    ("BC Government", "bc-coop-director-change", False, False),
]


def printed_copy(src: Path) -> Path:
    """The form with its widgets removed - what a person holds after printing."""
    import pymupdf
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{src.stem}-printed.pdf"
    doc = pymupdf.open(str(src))
    try:
        for page in doc:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        doc.save(str(out))
    finally:
        doc.close()
    return out


def placement(written: list[dict], boxes: list[dict]) -> dict:
    """Did each written value's ink land inside a box the author drew?

    Same geometry as the reference scorer: the author's box and the slot must
    sit on one line (NEAR_Y) and overlap by 40% of the shorter. One-to-one, so
    two values cannot both claim one box.
    """
    used: set[int] = set()
    inside = 0
    stray = []
    for w in written:
        best = None
        for i, b in enumerate(boxes):
            if i in used or b["page"] != w["page"]:
                continue
            if abs(b["y"] - w["y"]) > NEAR_Y:
                continue
            ov = min(b["x1"], w["x1"]) - max(b["x0"], w["x0"])
            shorter = min(b["x1"] - b["x0"], w["x1"] - w["x0"])
            if shorter > 0 and ov >= 0.4 * shorter:
                d = abs(b["y"] - w["y"])
                if best is None or d < best[0]:
                    best = (d, i)
        if best is None:
            stray.append(w)
        else:
            used.add(best[1])
            inside += 1
    return {"written": len(written), "inside_author_box": inside,
            "stray": stray}


def run(body: str, stem: str, printed: bool, grant: bool, forma: Forma) -> dict:
    src = PDFS / f"{stem}.pdf"
    path = printed_copy(src) if printed else src
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{stem}-filled.pdf"
    row = {"body": body, "form": stem, "grant": grant, "printed": printed}
    t0 = time.time()
    try:
        result = forma.run(str(path), Synthetic(), submit=True, learn=True,
                           channel_kwargs={"flat": True, "output": str(out)},
                           on_confirm=lambda _r: True)
    except Exception as exc:          # noqa: BLE001
        row["error"] = f"{type(exc).__name__}: {exc}"[:160]
        return row
    res = result.report.results
    row |= {
        "fields": len(result.spec.fields),
        "attempted": len(res),
        "written": sum(1 for r in res if r.ok),
        "verified": sum(1 for r in res if r.ok),
        "refused": [f"{r.key}: {r.error[:90]}" for r in res if not r.ok],
        "declined": [f"{p.key}: {p.reason[:80]}" for p in result.plan.skipped],
        "out": str(out),
        "seconds": round(time.time() - t0, 1),
    }
    if printed:
        slots = {f.key: f for f in result.spec.fields}
        written = []
        for r in res:
            f = slots.get(r.key)
            if r.ok and f is not None and f.kind.value != "checkbox":
                x0, y0, x1, y1 = f.meta["rect"]
                written.append({"key": r.key, "label": f.label, "page": f.page,
                                "x0": x0, "x1": x1, "y": f.meta["baseline"],
                                "value": str(r.written)[:30]})
        boxes = author_boxes(src)
        row["placement"] = placement(written, boxes)
        row["author_boxes"] = len(boxes)
    return row


def main(argv: list[str]) -> int:
    shutil.rmtree(HOME, ignore_errors=True)          # no memory of a previous run
    lib = Library(HOME)
    seed_library(lib)
    forma = Forma(lib, Policy())
    rows = [run(*f, forma) for f in FORMS]

    print(f"\n{'body':<22}{'form':<30}{'grant':>6}{'flds':>6}{'wrote':>6}"
          f"{'refus':>6}{'acc':>7}")
    for r in rows:
        if "error" in r:
            print(f"{r['body']:<22}{r['form']:<30}  ERROR {r['error']}")
            continue
        acc = r["verified"] / r["written"] if r["written"] else 0.0
        print(f"{r['body']:<22}{r['form']:<30}{'yes' if r['grant'] else 'NO':>6}"
              f"{r['fields']:>6}{r['written']:>6}{len(r['refused']):>6}{acc:>7.3f}")
        if r.get("placement"):
            p = r["placement"]
            print(f"{'':<22}  placement: {p['inside_author_box']}/{p['written']} "
                  f"written values landed inside a box the author drew "
                  f"({p['inside_author_box'] / p['written']:.3f}); "
                  f"{r['author_boxes']} author boxes on the form")
    W = sum(r.get("written", 0) for r in rows)
    V = sum(r.get("verified", 0) for r in rows)
    print(f"\nthree real forms: written {W}, verified {V}, "
          f"accuracy {V / W if W else 0:.3f}")
    (ROOT / "realforms-results.json").write_text(json.dumps(rows, indent=2))
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "realforms",
            "forms": [r["form"] for r in rows], "written": W, "verified": V,
            "placement": {r["form"]: r["placement"]["inside_author_box"]
                          / max(r["placement"]["written"], 1)
                          for r in rows if r.get("placement")},
        }) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
