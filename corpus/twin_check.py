"""Measure the vector rung against the form author's own boxes.

Every number in the scan sweep is scored against the vector reading of the
same page, and the last four increments each changed what that reading
thinks a blank is: 173 ruled blanks, then 172, then 192. A reference that
moves when you look harder is not a reference.

Three corpus forms exist twice - `rc1`, `t1044`, `t2`, once as the flat
English PDF and once as the fillable one - and the fillable twin's AcroForm
widgets are the form author's own statement of where a person writes. That
is ground truth nobody in this project wrote.

So: read the flat PDF with the vector rung, and score its blanks against the
widgets of its twin.

  * **recall** - of the boxes the author drew, how many does Forma offer?
  * **precision** - of the blanks Forma offers, how many are boxes?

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

TWINS = {"rc1-e": "rc1-fill", "t1044-e": "t1044-fill", "t2-e": "t2-fill"}
# Twelve points, not nine: measured on the twins, two blanks sat 10.4 and
# 10.5 points from the box they plainly are, and the rows on these forms
# are fifteen points apart, so there is no other box to confuse them with.
NEAR_Y = 12.0


def author_boxes(path: Path) -> list[dict]:
    """Where the form's own author put a writable box."""
    doc = pymupdf.open(str(path))
    try:
        out = []
        for page in doc:
            for w in (page.widgets() or []):
                kind = w.field_type_string or ""
                # A pushbutton is not a place to write: the RC1 repeats a
                # "Clear Data" button at x510-591 on every page, and counting
                # those as missed blanks is the ruler's error, not Forma's.
                if kind in ("CheckBox", "RadioButton", "Signature", "Button"):
                    continue
                out.append({"page": page.number, "x0": w.rect.x0, "x1": w.rect.x1,
                            "y": w.rect.y1, "name": w.field_name or ""})
        return out
    finally:
        doc.close()


def forma_blanks(path: Path) -> list[dict]:
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(path))
    try:
        spec = ch.resolve()
        out = []
        for f in spec.fields:
            s = ch._slots[f.key]
            if s["kind"] is FieldKind.CHECKBOX:
                continue
            out.append({"page": s["page"], "x0": s["rect"].x0, "x1": s["rect"].x1,
                        "y": s["baseline"], "key": f.key})
        return out
    finally:
        ch.close()


def pair(boxes: list[dict], blanks: list[dict]) -> tuple[int, list, list]:
    """Globally nearest first, the same rule the scan scorer uses."""
    cand = []
    for i, b in enumerate(boxes):
        for j, s in enumerate(blanks):
            if b["page"] != s["page"] or abs(b["y"] - s["y"]) > NEAR_Y:
                continue
            overlap = min(b["x1"], s["x1"]) - max(b["x0"], s["x0"])
            shorter = min(b["x1"] - b["x0"], s["x1"] - s["x0"])
            if shorter <= 0 or overlap < 0.4 * shorter:
                continue
            cand.append((abs(b["y"] - s["y"]), i, j))
    cand.sort()
    ub, us = set(), set()
    for _d, i, j in cand:
        if i in ub or j in us:
            continue
        ub.add(i)
        us.add(j)
    return len(ub), [b for i, b in enumerate(boxes) if i not in ub], \
        [s for j, s in enumerate(blanks) if j not in us]


def why_extra(flat: Path, boxes: list[dict], extra: list[dict]) -> dict[str, int]:
    """Name what Forma offered where the author drew no box.

    A rule with no box could still be a place to write - the author's
    silence rather than Forma's invention - so each one is checked against
    the page it came from rather than assumed wrong.
    """
    doc = pymupdf.open(str(flat))
    try:
        by_page: dict[int, list[dict]] = {}
        for b in boxes:
            by_page.setdefault(b["page"], []).append(b)
        counts: dict[str, int] = {}
        for s in extra:
            page_boxes = by_page.get(s["page"], [])
            same_row = [b for b in page_boxes if abs(b["y"] - s["y"]) <= NEAR_Y]
            near = [b for b in page_boxes if abs(b["y"] - s["y"]) <= 30]
            page = doc[s["page"]]
            on_it = [w for w in page.get_text("words")
                     if s["y"] - 13 < (w[1] + w[3]) / 2 < s["y"] - 0.5
                     and w[2] > s["x0"] + 2 and w[0] < s["x1"] - 2]
            # What sits above a lonely rule says what it is. Read it rather
            # than assume: a heading, a note, a list of choices and a
            # reference table are all "not a question", and each is a
            # different problem.
            # Read the whole band, not just the rule's own span: an
            # instruction that starts in the left column and ends over the
            # rule was arriving clipped to its tail ("...see T4117, Income
            # Tax Guide to the"), which reads short enough to be a caption.
            context = page.get_textbox(pymupdf.Rect(
                0, s["y"] - 24, page.rect.width, s["y"] - 0.5))
            flat_ctx = " ".join(context.split())
            lower = flat_ctx.lower()
            ticks = sum(1 for w in page.get_text("words")
                        if s["y"] - 26 < (w[1] + w[3]) / 2 < s["y"]
                        and w[4] in ("☐", "□"))
            left = " ".join(page.get_textbox(pymupdf.Rect(
                max(s["x0"] - 230, 0), s["y"] - 11, s["x0"] + 2,
                s["y"] + 3)).split())
            left_low = left.lower()
            nearest = min((abs(b["y"] - s["y"]) for b in page_boxes),
                          default=999.0)
            column = [b for b in page_boxes
                      if abs(b["y"] - s["y"]) > NEAR_Y
                      and abs(b["y"] - s["y"]) < 140
                      and min(b["x1"], s["x1"]) - max(b["x0"], s["x0"])
                      > 0.6 * min(b["x1"] - b["x0"], s["x1"] - s["x0"])]
            if same_row and column:
                # The author boxes this COLUMN on another row of the same
                # table and left this row's cell alone. On paper the cell is
                # a place to write; the fillable version simply stops
                # carrying widgets partway down. Charging Forma for offering
                # it measures the form, not the reader - 267 of the corpus's
                # over-offers are this.
                cause = "author's silence: a column boxed on another row"
            elif "signature" in left_low or "signature" in lower:
                # The author's silence, not Forma's invention: a signature is
                # never an AcroForm field, so the fillable twin has no box for
                # it - and the line beside it for the date has none either.
                cause = "author's silence: signature block"
            elif "tick only one" in lower or "tick one" in lower:
                cause = "a row answered by ticking, not writing"
            elif not page_boxes:
                cause = "page the author boxed nowhere"
            elif same_row:
                cause = "row the author boxed elsewhere"
            elif near:
                cause = "near boxes but not on their line"
            elif (("part " in lower or "–" in left)
                    or "(continued)" in lower
                    or left_low.endswith(("details", "notice", "information"))):
                # A heading may be clipped by the text box ("art A1 - ..."),
                # so the dash and the section words carry it as well as the
                # word "Part".
                cause = "section heading band"
            elif (lower.startswith(("note:", "*", "•"))
                    or len(flat_ctx) > 70
                    or (len(flat_ctx) > 55 and ("," in flat_ctx or "." in flat_ctx))):
                cause = "prose or instruction block"
            elif ticks >= 2 or lower.count("english") or lower.count("yes"):
                cause = "a row answered by ticking, not writing"
            elif on_it:
                cause = "text sits on it"
            elif not flat_ctx and not left:
                # Nothing above it and nothing to its left: the second edge
                # of a boxed note, or a rule drawn for the look of the page.
                # There is no caption because there is no question.
                cause = "a rule with nothing to caption it"
            elif nearest > 150:
                # Nothing the author boxed within two inches, and none of the
                # readings above fit: a printed reference table, like the
                # RC1's page of reporting-period options - printed for the
                # applicant to consult, not to fill in.
                cause = "printed reference table"
            else:
                cause = "no author box within 30pt"
            counts[cause] = counts.get(cause, 0) + 1
        return counts
    finally:
        doc.close()


def main(argv: list[str]) -> int:
    names = argv or list(TWINS)
    rows = []
    for name in names:
        flat = ROOT / "pdf" / f"{name}.pdf"
        fill = ROOT / "pdf" / f"{TWINS[name]}.pdf"
        if not (flat.exists() and fill.exists()):
            continue
        boxes = author_boxes(fill)
        try:
            blanks = forma_blanks(flat)
        except Exception as exc:                       # noqa: BLE001
            rows.append({"form": name, "error": f"{type(exc).__name__}: {exc}"[:70]})
            continue
        pages = {b["page"] for b in boxes} & {s["page"] for s in blanks}
        boxes = [b for b in boxes if b["page"] in pages]
        blanks = [s for s in blanks if s["page"] in pages]
        hit, missed, extra = pair(boxes, blanks)
        causes = why_extra(flat, boxes, extra)
        rows.append({
            "extra_causes": causes,
            "form": name, "author_boxes": len(boxes), "forma_blanks": len(blanks),
            "matched": hit, "missed": len(missed), "extra": len(extra),
            "recall": round(hit / len(boxes), 3) if boxes else 0.0,
            "precision": round(hit / len(blanks), 3) if blanks else 0.0,
            "missed_sample": [(b["page"], round(b["x0"]), round(b["x1"]),
                               round(b["y"], 1)) for b in missed[:6]],
            "extra_sample": [(s["page"], round(s["x0"]), round(s["x1"]),
                              round(s["y"], 1)) for s in extra[:6]],
        })

    print(f"{'form':<14}{'boxes':>7}{'blanks':>8}{'matched':>9}"
          f"{'recall':>8}{'precision':>11}")
    for r in rows:
        if "error" in r:
            print(f"{r['form'][:13]:<14} {r['error']}")
            continue
        print(f"{r['form'][:13]:<14}{r['author_boxes']:>7}{r['forma_blanks']:>8}"
              f"{r['matched']:>9}{r['recall']:>8.3f}{r['precision']:>11.3f}")
    scored = [r for r in rows if "error" not in r]
    b = sum(r["author_boxes"] for r in scored)
    s = sum(r["forma_blanks"] for r in scored)
    h = sum(r["matched"] for r in scored)
    print(f"\nvector rung vs the form authors: {len(scored)} forms | "
          f"author boxes {b} | blanks offered {s} | matched {h}")
    print(f"recall {h / b if b else 0:.3f} | precision {h / s if s else 0:.3f}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "twin",
            "forms": len(scored), "author_boxes": b, "forma_blanks": s,
            "matched": h,
            "recall": round(h / b, 4) if b else 0.0,
            "precision": round(h / s, 4) if s else 0.0,
            "extra_causes": {k: sum(r.get("extra_causes", {}).get(k, 0)
                                    for r in scored)
                             for k in {c for r in scored
                                       for c in r.get("extra_causes", {})}},
        }) + "\n")
    (ROOT / "twin-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
