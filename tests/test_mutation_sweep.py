"""What a scan of a saved real form breaks - pinned (DESIGN.md §10.88).

The perturbation sweep re-renders every saved corpus PDF as a seeded scan and
fills it through the flat/OCR path, offline. Each failure it exposed is pinned
here by a test that fails with its fix removed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "corpus"))
sys.path.insert(0, str(ROOT / "examples"))

import mutation_sweep  # noqa: E402
from forma.channels.flat import FlatPdfChannel  # noqa: E402
from forma.model import FieldKind  # noqa: E402

CORPUS = ROOT / "corpus" / "pdf"


def _ruled_form(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, label in enumerate(["Organization name:", "Contact person:",
                               "Email:", "Amount requested:"]):
        y = 120 + i * 50
        page.insert_text((60, y), label, fontsize=11)
        page.draw_line(pymupdf.Point(180, y + 2), pymupdf.Point(530, y + 2))
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(mutation_sweep, "WORK", tmp_path / "work")
    return tmp_path


# ---- the sweep itself: same seed, same pixels; offline ---------------------

def test_the_seed_is_stable_across_runs_and_machines():
    """crc32, not Python's per-process salted hash()."""
    assert mutation_sweep.seed_for("t2-e", "scan-200") == \
        mutation_sweep.seed_for("t2-e", "scan-200")
    assert mutation_sweep.seed_for("t2-e", "scan-200") != \
        mutation_sweep.seed_for("t2-e", "scan-150")
    import zlib
    assert mutation_sweep.seed_for("x", "y") == zlib.crc32(b"x:y") & 0x7FFFFFFF


def test_same_seed_gives_the_same_variant_pixels(work):
    src = _ruled_form(work / "form.pdf")
    a = mutation_sweep.pixels_digest(mutation_sweep.make_variant(src, "scan-200"))
    b = mutation_sweep.pixels_digest(mutation_sweep.make_variant(src, "scan-200"))
    c = mutation_sweep.pixels_digest(mutation_sweep.make_variant(src, "scan-150"))
    assert a == b, "a variant is not reproducible from its seed"
    assert a != c


def test_the_sweep_touches_no_network(work):
    import unseen_form
    src = _ruled_form(work / "form.pdf")
    with unseen_form.no_network() as attempts:
        var = mutation_sweep.make_variant(src, "scan-150")
        row = mutation_sweep._fill(var, work / "home", flat=True, ocr=True)
    assert "error" not in row, row
    assert attempts == []


# ---- failure 1: legible ink refused because OCR read the rule, not the ink --

def test_a_legible_value_on_a_printed_rule_is_read_back():
    """The real case: BC amalgamation, 200 dpi scan, the society's name
    sitting on a rule. Raw-crop OCR returned NOTHING for crisp 10pt text,
    so a correctly written field was refused - 65 such across the sweep."""
    src = CORPUS / "bc-com-amalgamation.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-200")      # regenerated, seeded
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        ch.resolve()
        assert ch.set_field("p2_slot_9", "Kootenay Riverside Arts Society").ok
        rep = ch.inspect_render("p2_slot_9", "Kootenay Riverside Arts Society")
        assert rep["changed"]
        assert rep["legible"], rep
    finally:
        ch.close()


# ---- failure 2 (kept from regressing): a value stamped over print ----------

def _stamped_over_caption(work):
    """A scan, and a value deliberately drawn over the first caption."""
    src = _ruled_form(work / "form.pdf")
    var = mutation_sweep.make_variant(src, "scan-200")
    ch = FlatPdfChannel(ocr=True, output=str(work / "out.pdf"))
    ch.open(str(var))
    ch.resolve()
    keys = list(ch._slots)
    over, fine = keys[0], keys[-1]
    ch._slots[over]["x"] = 60.0           # onto "Organization name:"
    ch._slots[over]["baseline"] = 120.0
    return ch, over, fine


# A value about as long as the caption it lands on, stamped squarely over
# print. Real blanks carry at most 0.081 prior print in their footprint across
# the scanned corpus; this measures 0.223.
_STAMP = "Kootenay Riverside"


def test_a_value_printed_over_a_caption_is_not_legible(work):
    """Reading only our own ink would pass this; a person sees a mess."""
    ch, over, _fine = _stamped_over_caption(work)
    try:
        ch.set_field(over, _STAMP)
        rep = ch.inspect_render(over, _STAMP)
        assert rep["overprint"] > 0.12, rep
        assert not rep["legible"]
    finally:
        ch.close()


# ---- failure 3: the saved file kept ink the report said was not written ----

def test_a_value_that_failed_its_read_back_is_not_in_the_saved_file(work):
    ch, over, fine = _stamped_over_caption(work)
    try:
        ch.set_field(over, _STAMP)
        ch.set_field(fine, "4500")
        assert ch.read_field(over) != _STAMP
        assert ch.read_field(fine) == "4500"
        info = ch.commit(submit=True)
    finally:
        ch.close()
    assert over in info.get("withdrawn", [])
    d = pymupdf.open(info["output"])
    try:
        text = " ".join(p.get_text() for p in d)
    finally:
        d.close()
    assert "Kootenay Riverside" not in text, "the file says what the report denies"
    assert "4500" in text


# ---- found, characterised, OPEN ---------------------------------------------

def test_a_name_box_beside_a_signature_column_is_offered_on_a_scan():
    src = CORPUS / "bc-soc-annual-report.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    from forma import matcher
    var = mutation_sweep.make_variant(src, "scan-150")
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        fields = ch.resolve().fields
    finally:
        ch.close()
    # Was a strict expected-failure until the scan reader recovered faint
    # dividers (DESIGN.md §10.89). Tightened when it came off: the name box
    # must be OFFERED and the signature beside it must STILL be skipped.
    # The row is NAME (x50-296) | SIGNATURE (x296-479) | DATE SIGNED
    # (x479-576). The date cell is correctly offered too - it is not a
    # signature - so only the middle cell is the signature.
    row = [f for f in fields if f.page == 1 and 455 <= f.meta["baseline"] <= 480]
    name = [f for f in row if f.meta["rect"][0] < 150]
    sig = [f for f in row if 250 <= f.meta["rect"][0] < 400]
    assert name and not any(matcher.looks_like_signature(f) for f in name), \
        [(f.meta["rect"], f.label) for f in row]
    assert sig and all(matcher.looks_like_signature(f) for f in sig), \
        [(f.meta["rect"], f.label) for f in row]


def test_a_scanned_row_is_cut_at_its_faint_cell_dividers():
    src = CORPUS / "bc-coop-incorporation.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-200")
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        row = [f for f in ch.resolve().fields
               if f.page == 0 and 415 <= f.meta["baseline"] <= 440
               and f.kind is not FieldKind.CHECKBOX]
    finally:
        ch.close()
    # Was a strict expected-failure (the sweep's single biggest delta) until
    # faint dividers were recovered (DESIGN.md §10.89). Tightened when it
    # came off: the author's Mailing address (x40-352) and Postal code
    # (x499-579) must each have their OWN slot.
    def owner(x0, x1):
        hits = [f for f in row
                if min(f.meta["rect"][2], x1) - max(f.meta["rect"][0], x0)
                > 0.6 * (x1 - x0)]
        return hits[0].key if hits else None
    mailing, postal = owner(40, 352), owner(499, 579)
    assert mailing and postal and mailing != postal, \
        [(f.meta["rect"], f.label) for f in row]


# ---- a box flush with the image edge crashed the whole scan read -----------

def test_a_box_touching_the_image_edge_does_not_crash_the_scan_read():
    """Found reading the scan reference through the channel directly: a
    box's far edge arrives as an EXCLUSIVE bound equal to the image width, and
    `_isolated` indexed that column - IndexError, and bc-com-amalgamation's
    scan at 265 dpi could not be read at all."""
    import numpy as np
    from forma import scanprep
    ink = np.zeros((60, 80), dtype=bool)
    ink[20, 60:80] = True
    ink[40, 60:80] = True
    ink[20:41, 60] = True
    ink[20:41, 79] = True                   # flush with the right-hand edge
    assert scanprep._isolated(ink, 60, 20, 80, 40) in (True, False)
    ink2 = np.zeros((60, 80), dtype=bool)
    ink2[40:60, 20:40] = True               # flush with the bottom edge
    assert scanprep._isolated(ink2, 20, 40, 40, 60) in (True, False)
    scanprep.find_boxes(ink, scale=0.24)


# ---- pale rules below the per-pixel noise (DESIGN.md §10.90) ---------------

def test_pale_table_rules_below_the_scan_noise_are_found_along_their_length():
    """bc-es-variance at 150 dpi: its address table's floors sit 9-10 grey
    levels below paper under noise with a spread of 14, invisible pixel by
    pixel - 13 fields the clean printed copy finds were lost. Averaged along
    the row, every floor is there."""
    import json
    from forma.channels import flat_rules
    from twin_check import pair
    src = CORPUS / "bc-es-variance.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-150")
    cut = var.with_name("bc-es-variance-cut.pdf")
    clean = mutation_sweep._fill(cut, var.parent / "home-pale")["geo"]

    def kept(off: bool) -> int:
        ctx = (flat_rules.disabled("faint-rules-along") if off
               else flat_rules.disabled())
        with ctx:
            ch = FlatPdfChannel(ocr=True)
            ch.open(str(var))
            try:
                geo = [{"page": f.page, "x0": f.meta["rect"][0],
                        "x1": f.meta["rect"][2], "y": f.meta["baseline"]}
                       for f in ch.resolve().fields
                       if f.kind is not FieldKind.CHECKBOX]
            finally:
                ch.close()
        return pair(clean, geo)[0]

    with_rule = kept(off=False)
    assert with_rule >= 13, with_rule          # was 7 of 23
    assert kept(off=True) < with_rule


# ---- captions-only rows must split on a SCAN too (DESIGN.md §10.93) --------

def test_a_captions_only_row_splits_on_a_skewed_scan():
    """bc-com-incorporation, 150 dpi, -1.2 deg: the LAST NAME | FIRST NAME |
    MIDDLE NAME rows. With the split judged in page coordinates the caption
    row drifted ~10 pt across its width and never counted as one line, and the
    merged all-caps caption was then dropped as a heading - the split held on
    clean paper and nowhere else."""
    src = CORPUS / "bc-com-incorporation.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-150")
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        fields = ch.resolve().fields
    finally:
        ch.close()
    for y in (75, 162):
        row = [f for f in fields if f.page == 1 and abs(f.meta["baseline"] - y) <= 4
               and f.kind is not FieldKind.CHECKBOX]
        assert len(row) == 3, (y, [(f.meta["rect"], f.label) for f in row])


def test_a_narrow_captions_only_row_splits_on_a_scan():
    src = CORPUS / "bc-soc-incorp-form.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-200")
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        row = [f for f in ch.resolve().fields
               if f.page == 1 and 525 <= f.meta["baseline"] <= 540
               and f.meta["rect"][0] >= 370 and f.meta["rect"][2] <= 525
               and f.kind is not FieldKind.CHECKBOX]
    finally:
        ch.close()
    # Was a strict expected-failure (§10.93): a 21 pt caption gap under the
    # split's old 24 pt minimum. The minimum is now 14 pt, chosen from the
    # measured gaps (§10.94).
    assert len(row) >= 2, [(f.meta["rect"], f.label) for f in row]


def test_with_the_old_24pt_gap_the_narrow_row_is_one_slot_again(monkeypatch):
    """The removal proof: restore the old minimum and the PROV/STATE |
    COUNTRY row reverts to one slot spanning both captions."""
    import forma.channels.flat as flat
    monkeypatch.setattr(flat, "_CAPTION_GAP", 24.0)
    src = CORPUS / "bc-soc-incorp-form.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    var = mutation_sweep.make_variant(src, "scan-200")
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(var))
    try:
        row = [f for f in ch.resolve().fields
               if f.page == 1 and 525 <= f.meta["baseline"] <= 540
               and f.meta["rect"][0] <= 380 and f.meta["rect"][2] >= 515]
    finally:
        ch.close()
    assert len(row) == 1 and "PROV" in row[0].label.upper(), \
        [(f.meta["rect"], f.label) for f in row]


@pytest.mark.parametrize("form", ["bc-es-talent-agency", "bc-es-parent-declaration"])
def test_ocr_noise_in_the_caption_band_is_not_a_caption(form):
    """At 150 dpi OCR read stray marks as `7" *""` and a dash; each became a
    "caption", the rule was cut there, and the sliver knocked out the real
    neighbouring cell - 24 -> 22 and 27 -> 26 author boxes. The split must
    cost these forms nothing."""
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    src = CORPUS / f"{form}.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] < 2]
    var = mutation_sweep.make_variant(src, "scan-150")

    def kept(off: bool) -> int:
        with (flat_rules.disabled("caption-split") if off else flat_rules.disabled()):
            ch = FlatPdfChannel(ocr=True)
            ch.open(str(var))
            try:
                geo = [{"page": f.page, "x0": f.meta["rect"][0],
                        "x1": f.meta["rect"][2], "y": f.meta["baseline"]}
                       for f in ch.resolve().fields
                       if f.kind is not FieldKind.CHECKBOX]
            finally:
                ch.close()
        return pair(boxes, geo)[0]

    assert kept(off=False) >= kept(off=True)
