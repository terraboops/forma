"""Come back to all sixty-four of them.

`Forma.review()` answers the question somebody actually has when they reopen
a half-finished application: what does this form already say, and what does
it still want? It was proven on one form. This runs it over the whole real
PDF corpus, where the check is an invariant rather than an opinion:

  * **Every field lands in exactly one bucket.** answered + outstanding +
    optional-blank must account for the form, with nothing counted twice and
    nothing dropped. A field that falls through is a field nobody is told about.
  * **What Forma wrote, review reads back.** Fill the form, reopen the written
    copy, and every value must come back under its own key - and must NOT be
    asked for again. Re-asking a question the form already answers is the
    failure mode that makes a resume feature worse than useless.

Nothing is submitted; every output stays in corpus/out/review/.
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
from forma.channels import NotFillable  # noqa: E402
from forma.library import Library  # noqa: E402

from harness import HOME, Synthetic, classify, seed_library  # noqa: E402

PDFS = ROOT / "pdf"
OUT = ROOT / "out" / "review"


def _kwargs(kind: str) -> dict:
    if kind == "flat":
        return {"flat": True}
    if kind == "scan":
        return {"flat": True, "ocr": True}
    return {}


def _same(a, b) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def one(path: Path, forma: Forma) -> dict:
    kind, _pages, _w = classify(path)
    kw = _kwargs(kind)
    row: dict = {"form": path.stem, "kind": kind}
    try:
        before = forma.review(str(path), **kw)
    except NotFillable as exc:
        row["declined"] = str(exc)[:90]
        return row
    n = len(before.spec.fields)
    buckets = (before.answered, before.outstanding, before.optional_blank)
    keys = [k for k, _ in before.answered] + before.outstanding + before.optional_blank
    row.update(fields=n, blank_answered=len(before.answered),
               blank_outstanding=len(before.outstanding),
               blank_optional=len(before.optional_blank),
               partition_ok=(len(keys) == n and len(set(keys)) == n))

    out = OUT / f"{path.stem}-filled.pdf"
    try:
        res = forma.run(str(path), Synthetic(), submit=True, learn=True,
                        on_confirm=lambda _r: True,
                        channel_kwargs={**kw, "output": str(out)})
    except Exception as exc:                      # noqa: BLE001
        row["error"] = f"{type(exc).__name__}: {exc}"[:90]
        return row
    wrote = {r.key: r.written for r in res.report.results
             if r.ok and r.written not in (None, "", False)}

    try:
        after = forma.review(str(out), **kw)
    except NotFillable as exc:
        # A real limit, found here: an overlay fill turns blanks into words,
        # so re-reading the written copy through the flat channel trips the
        # prose gate. Nothing crashes and the refusal names itself - but the
        # form cannot be resumed the way an AcroForm can, and saying so is
        # the honest number.
        row["resume_declined"] = str(exc)[:100]
        row["wrote"] = len(wrote)
        row["accounted"] = 0
        return row
    seen = dict(after.answered)
    row["values_readable"] = after.values_readable
    row.update(wrote=len(wrote), recognized=after.recognized,
               answered=len(after.answered), outstanding=len(after.outstanding))
    # The two defects worth naming, kept apart: a value that does not read
    # back at all, and a value that reads back AND is asked for again.
    row["lost"] = sorted(k for k, v in wrote.items()
                         if k not in seen or not _same(seen[k], v))[:8]
    row["reasked"] = sorted(set(wrote) & set(after.outstanding))[:8]
    row["accounted"] = len(wrote) - len(
        [k for k, v in wrote.items() if k not in seen or not _same(seen[k], v)])
    return row


def main(argv: list[str]) -> int:
    shutil.rmtree(HOME, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    lib = Library(HOME)
    seed_library(lib)
    forma = Forma(lib, Policy())

    pdfs = sorted(PDFS.glob("*.pdf"))
    if argv:
        pdfs = [p for p in pdfs if any(a in p.name for a in argv)]

    rows = []
    for p in pdfs:
        t0 = time.time()
        row = one(p, forma)
        row["seconds"] = round(time.time() - t0, 1)
        rows.append(row)
        print(f"{row['form'][:30]:<32}{row.get('kind',''):<9}"
              f"{row.get('fields',0):>5} flds  wrote {row.get('wrote',0):>4}"
              f"  back {row.get('accounted',0):>4}"
              f"  reasked {len(row.get('reasked',[])):>3}"
              f"  part {('ok' if row['partition_ok'] else 'NO') if 'partition_ok' in row else '-':<3}"
              f"  {row.get('declined','') or row.get('error','')}"[:150])

    scored = [r for r in rows if "wrote" in r]
    strict = [r for r in scored if r["kind"] == "acroform"]
    wrote = sum(r["wrote"] for r in strict)
    back = sum(r["accounted"] for r in strict)
    reasked = sum(len(r["reasked"]) for r in strict)
    bad_part = [r["form"] for r in rows if r.get("fields") and not r["partition_ok"]]
    print(f"\nreview: {len(rows)} forms | {len(strict)} AcroForm scored | "
          f"wrote {wrote} | read back {back} | re-asked {reasked} | "
          f"partition failures {len(bad_part)} {bad_part[:5]}")
    print(f"read-back {back / wrote if wrote else 0:.3f} | "
          f"re-ask rate {reasked / wrote if wrote else 0:.3f}")
    overlay = [r for r in scored if r["kind"] != "acroform"]
    honest = [r for r in overlay
              if r.get("resume_declined") or r.get("values_readable") is False]
    print(f"overlay channels (flat/scan), scored apart: {len(overlay)} forms | "
          f"wrote {sum(r['wrote'] for r in overlay)} values it cannot read back | "
          f"{len(honest)}/{len(overlay)} say so rather than reporting them blank")

    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "review",
            "forms": len(rows), "acroform_scored": len(strict),
            "wrote": wrote, "read_back": back, "reasked": reasked,
            "read_back_rate": round(back / wrote, 4) if wrote else 0.0,
            "reask_rate": round(reasked / wrote, 4) if wrote else 0.0,
            "partition_failures": len(bad_part),
            "overlay_forms": len(overlay),
            "overlay_wrote": sum(r["wrote"] for r in overlay),
            "overlay_read_back": sum(r["accounted"] for r in overlay),
            "overlay_declared_unreadable": len(honest),
        }) + "\n")
    (ROOT / "review-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
