"""The OCR path: filling a PDF that is nothing but a scanned image.

These are skipped unless Tesseract is installed, because the whole path depends
on it. Everything Forma does here is a step down in reliability from an
AcroForm fill and the code says so - the labels come from OCR, so they are as
good as the scan.
"""
import shutil
from pathlib import Path

import pymupdf
import pytest

from forma.channels.base import NotFillable
from forma.channels.flat import FlatPdfChannel
from forma.core import Forma, MappingAnswers
from forma.model import FieldKind

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None,
                                reason="Tesseract is not installed")


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    """A genuine image-only PDF: build a ruled form, then rasterise it so the
    text layer and the vector rules are both destroyed."""
    d = tmp_path_factory.mktemp("scan")
    doc = pymupdf.open(); page = doc.new_page()
    y = 120
    for caption in ("Name:", "Address:", "Home Phone:"):
        page.insert_text((60, y), caption, fontsize=12)
        page.draw_line(pymupdf.Point(150, y + 2), pymupdf.Point(520, y + 2))
        y += 40
    doc.save(str(d / "vector.pdf")); doc.close()

    src = pymupdf.open(str(d / "vector.pdf"))
    out = pymupdf.open()
    for pg in src:
        pix = pg.get_pixmap(dpi=200)
        out.new_page(width=pg.rect.width, height=pg.rect.height).insert_image(
            pg.rect, pixmap=pix)
    out.save(str(d / "scan.pdf")); out.close()
    assert sum(len(p.get_text("words")) for p in pymupdf.open(str(d / "scan.pdf"))) == 0
    return d


def test_a_scan_is_refused_unless_ocr_is_asked_for(scan):
    """OCR is never automatic - it is a real drop in reliability."""
    ch = FlatPdfChannel()
    ch.open(str(scan / "scan.pdf"))
    try:
        with pytest.raises(NotFillable) as exc:
            ch.resolve()
        assert "--ocr" in str(exc.value)
    finally:
        ch.close()


def test_ocr_recovers_rules_from_pixels(scan):
    """A scan has no vector drawings at all, so the write-on lines have to be
    found as long runs of dark pixels."""
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(scan / "scan.pdf"))
    try:
        spec = ch.resolve()
        assert ch.scanned is True
        assert len(spec.fields) >= 3
        labels = {f.label.lower() for f in spec.fields}
        assert any("address" in l for l in labels)
    finally:
        ch.close()


def test_ocr_fill_lands_on_the_recovered_lines(lib, scan, tmp_path):
    out = tmp_path / "scan_filled.pdf"
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(scan / "scan.pdf"))
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if "address" in f.label.lower())
        slot = ch._slots[key]
    finally:
        ch.close()

    r = Forma(lib).run(str(scan / "scan.pdf"),
                       MappingAnswers({key: "512 Baker Street"}),
                       submit=True, on_confirm=lambda _r: True,
                       channel_kwargs={"flat": True, "ocr": True, "output": out})
    assert r.report.ok, r.report.failures
    doc = pymupdf.open(str(out))
    assert "512 Baker Street" in doc[0].get_text()
    # and it landed at the recovered line, not at the origin
    found = [b for b in doc[0].get_text("words") if b[4] == "512"]
    assert found and abs(found[0][3] - slot["baseline"]) < 6


# --- detection precision ----------------------------------------------------

@pytest.fixture(scope="module")
def degraded(tmp_path_factory):
    """A form with a KNOWN number of blanks, put through a realistic scan."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))
    from make_scan_fixtures import degrade

    d = tmp_path_factory.mktemp("precision")
    doc = pymupdf.open()
    page = doc.new_page()
    # a page of prose above the form: dense text is what a naive width test
    # mistakes for ruled lines
    y = 60
    for _ in range(6):
        page.insert_text((60, y), "This application must be completed in full and "
                                  "returned to the City before the deadline.",
                         fontsize=9)
        y += 14
    y = 200
    for caption in ("Name:", "Address:", "Phone:", "Email:", "Occupation:"):
        page.insert_text((60, y), caption, fontsize=12)
        page.draw_line(pymupdf.Point(200, y + 2), pymupdf.Point(540, y + 2))
        y += 45
    doc.save(str(d / "src.pdf")); doc.close()
    degrade(d / "src.pdf", d / "scan.pdf", skew_deg=0.7, noise_sigma=10.0,
            jpeg_quality=50, seed=5)
    return d, 5


def test_every_detected_blank_is_a_real_blank(degraded):
    """Precision, not just recall.

    A rule arrives from the scan as several runs at slightly different rows -
    JPEG ringing breaks it and residual skew shifts it - and a greedy merge left
    the fragments stranded as separate blanks. On a real form that turned 36
    blanks into 61 detections, half of them phantoms.
    """
    d, expected = degraded
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(d / "scan.pdf"))
    try:
        fields = ch.resolve().fields
    finally:
        ch.close()
    assert len(fields) == expected


def test_no_two_blanks_are_stacked_on_the_same_line(degraded):
    """The signature of the fragment bug: several slots sharing one rule."""
    d, _ = degraded
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(d / "scan.pdf"))
    try:
        baselines = sorted(s["baseline"] for s in
                           (ch._slots[f.key] for f in ch.resolve().fields))
    finally:
        ch.close()
    for a, b in zip(baselines, baselines[1:]):
        assert b - a > 5, f"two slots share a line at y={a:.1f}"


def test_body_text_is_not_mistaken_for_ruled_lines(degraded):
    """The prose block at the top of the page must contribute no blanks."""
    d, _ = degraded
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(d / "scan.pdf"))
    try:
        page_h = ch._pages[0].rect.height
        tops = [ch._slots[f.key]["baseline"] / page_h for f in ch.resolve().fields]
    finally:
        ch.close()
    assert all(t > 0.2 for t in tops)


def test_ocr_ringing_along_a_rule_does_not_hide_the_blank():
    """Tesseract reads a printed rule as characters, and the strings it invents
    cannot be enumerated: a filter covering "ee"/"a"/"_" was beaten in turn by
    "eT", "$$" and "SSS". Every one of those hid a real blank by making the line
    look already filled, so the rule is structural instead.
    """
    from forma.channels.flat import FlatPdfChannel

    class Slot:
        x0, y0, x1, y1 = 100.0, 90.0, 500.0, 102.0

    def word(text, x=300.0):
        return (x, 92.0, x + 20.0, 100.0, text, 0, 0, 0)

    for junk in ("eT", "$$", "SSS", "----", "aa"):
        assert not FlatPdfChannel._is_occupied(Slot(), [word(junk)], min_chars=3), junk

    # real content still counts as content
    assert FlatPdfChannel._is_occupied(Slot(), [word("Nelson")], min_chars=3)
    assert FlatPdfChannel._is_occupied(Slot(), [word("Yes")], min_chars=3)


def test_a_vector_pdf_is_not_subject_to_the_scan_leniency():
    """On a text-layer PDF the words are real, so a two-character entry means
    the line is genuinely filled in."""
    from forma.channels.flat import FlatPdfChannel

    class Slot:
        x0, y0, x1, y1 = 100.0, 90.0, 500.0, 102.0

    word = (300.0, 92.0, 320.0, 100.0, "BC", 0, 0, 0)
    assert FlatPdfChannel._is_occupied(Slot(), [word], min_chars=1)


@pytest.fixture(scope="module")
def ticked_scan(tmp_path_factory):
    """A scanned page of tick boxes: three empty, one already marked."""
    import pymupdf
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))
    from make_scan_fixtures import degrade

    d = tmp_path_factory.mktemp("boxes")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 80), "Which streams are you applying to?", fontsize=11)
    for i, cap in enumerate(("Community Arts", "Heritage and history", "Recreation")):
        y = 110 + 28 * i
        page.draw_rect(pymupdf.Rect(60, y, 72, y + 12), width=0.9)
        page.insert_text((80, y + 10), cap, fontsize=10)
    page.draw_rect(pymupdf.Rect(60, 200, 72, 212), width=0.9)
    page.insert_text((62, 211), "X", fontsize=11)        # already answered
    page.insert_text((60, 250), "Organisation:", fontsize=10)
    page.draw_line(pymupdf.Point(140, 252), pymupdf.Point(480, 252), width=0.8)
    doc.save(str(d / "src.pdf"))
    doc.close()
    degrade(d / "src.pdf", d / "scan.pdf", skew_deg=0.6, noise_sigma=8.0,
            jpeg_quality=55, seed=3)
    return d


def test_tick_boxes_are_found_on_a_scan_and_captioned(ticked_scan):
    """The gap DESIGN 10.4 left open: on a vector page a checkbox is a glyph
    in the text layer, on a scan it is four strokes of ink and nothing looks
    for those."""
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(ticked_scan / "scan.pdf"))
    try:
        fields = ch.resolve().fields
    finally:
        ch.close()
    boxes = [f for f in fields if f.kind is FieldKind.CHECKBOX]
    labels = {f.label.lower() for f in boxes}
    assert len(boxes) == 3            # the fourth is already ticked
    assert "community arts" in labels
    assert any("heritage" in a for a in labels)
    assert "recreation" in labels


def test_an_already_ticked_box_is_not_offered_as_blank(ticked_scan):
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(ticked_scan / "scan.pdf"))
    try:
        assert len([f for f in ch.resolve().fields
                    if f.kind is FieldKind.CHECKBOX]) == 3
    finally:
        ch.close()


def test_the_tick_lands_inside_the_box_on_a_tilted_scan(ticked_scan, tmp_path):
    """The answer is drawn onto the untouched scan, so the mark has to be
    rotated back by the skew that detection removed."""
    import numpy as np
    import pymupdf

    out = tmp_path / "ticked.pdf"
    ch = FlatPdfChannel(ocr=True, output=str(out))
    ch.open(str(ticked_scan / "scan.pdf"))
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.kind is FieldKind.CHECKBOX)
        rect = ch._slots[key]["rect"]
        assert ch.set_field(key, True).ok
        ch.commit(submit=True)
    finally:
        ch.close()

    def ink_in(path):
        doc = pymupdf.open(path)
        pix = doc[0].get_pixmap(dpi=200, clip=rect, colorspace=pymupdf.csGRAY)
        a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
        doc.close()
        return float((a < 128).mean())

    assert ink_in(out) > ink_in(ticked_scan / "scan.pdf") + 0.02


@pytest.fixture(scope="module")
def table_scan(tmp_path_factory):
    """A table row carrying two captioned cells side by side, as the CRA
    T1236 does: "Amount of non-cash gifts $____ | Total amount of gifts $____".
    """
    import pymupdf
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))
    from make_scan_fixtures import degrade

    d = tmp_path_factory.mktemp("table")
    doc = pymupdf.open()
    page = doc.new_page()
    top, bottom = 120, 150
    for x in (20, 300, 580):
        page.draw_line(pymupdf.Point(x, top), pymupdf.Point(x, bottom), width=0.8)
    for y in (top, bottom):
        page.draw_line(pymupdf.Point(20, y), pymupdf.Point(580, y), width=0.8)
    page.insert_text((26, 144), "Amount of non-cash gifts", fontsize=9)
    page.insert_text((306, 144), "Total amount of gifts", fontsize=9)
    # a second row whose right cell is answered by ticking, not writing
    page.draw_line(pymupdf.Point(20, 190), pymupdf.Point(580, 190), width=0.8)
    page.draw_line(pymupdf.Point(300, 150), pymupdf.Point(300, 190), width=0.8)
    page.insert_text((26, 184), "Associated charity:", fontsize=9)
    for i, cap in enumerate(("Yes", "No")):
        x = 320 + 90 * i
        page.draw_rect(pymupdf.Rect(x, 172, x + 11, 183), width=0.8)
        page.insert_text((x + 16, 183), cap, fontsize=9)
    doc.save(str(d / "src.pdf"))
    doc.close()
    degrade(d / "src.pdf", d / "scan.pdf", skew_deg=0.5, noise_sigma=8.0,
            jpeg_quality=55, seed=9)
    return d


def test_a_table_row_is_split_into_its_cells(table_scan):
    """The raster rung read a row's bottom edge as ONE blank spanning both
    cells: an answer written into it lands wherever the anchor happens to
    fall. The vector rung splits on the verticals; this one did not."""
    ch = FlatPdfChannel(ocr=True, prose_ok=True)
    ch.open(str(table_scan / "scan.pdf"))
    try:
        spec = ch.resolve()
        rows = [ch._slots[f.key]["rect"] for f in spec.fields
                if f.kind is FieldKind.TEXT
                and 140 <= ch._slots[f.key]["baseline"] <= 160]
    finally:
        ch.close()
    assert len(rows) == 2, [(round(r.x0), round(r.x1)) for r in rows]
    assert max(r.width for r in rows) < 320       # neither spans the whole row


def test_a_cell_answered_by_ticking_is_not_offered_as_a_text_blank(table_scan):
    """Splitting found the "Associated charity: [] Yes [] No" cell and offered
    it as somewhere to write, which is an invitation to scrawl over the
    boxes."""
    ch = FlatPdfChannel(ocr=True, prose_ok=True)
    ch.open(str(table_scan / "scan.pdf"))
    try:
        spec = ch.resolve()
        here = [f for f in spec.fields
                if 180 <= ch._slots[f.key]["baseline"] <= 200]
    finally:
        ch.close()
    kinds = {f.kind for f in here}
    assert FieldKind.CHECKBOX in kinds
    boxed = [f for f in here if f.kind is FieldKind.TEXT
             and ch._slots[f.key]["x"] > 300]
    assert not boxed, [f.key for f in boxed]


def test_an_in_cell_caption_does_not_hide_the_blank(table_scan):
    """A caption printed inside a cell sits in the same band as the cell's
    bottom edge, and the occupancy test read it as an answer already written
    there - hiding seven real blanks on the T1236, and hiding more of them the
    better OCR got."""
    ch = FlatPdfChannel(ocr=True, prose_ok=True)
    ch.open(str(table_scan / "scan.pdf"))
    try:
        labels = [f.label.lower() for f in ch.resolve().fields]
    finally:
        ch.close()
    assert any("non-cash" in a or "amount" in a for a in labels), labels


def test_a_hairline_table_is_read_on_a_scan(tmp_path):
    """bc-coop-director-change, end to end and in miniature: rows ruled with
    0.25-point strokes. Before the hairline pass the scan rung found 6 of its
    18 blanks; it now finds 18 of 18."""
    import numpy as np
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "hairline.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(4):
        y = 120 + i * 40
        page.insert_text((40, y - 6), f"Director {i + 1} full name", fontsize=9)
        page.draw_line(pymupdf.Point(180, y), pymupdf.Point(520, y),
                       width=0.25, color=(0.14, 0.12, 0.13))
    doc.save(str(src))
    doc.close()

    scan = tmp_path / "hairline-scan.pdf"
    _rasterise(src, scan, dpi=300)

    ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    ch.open(str(scan))
    try:
        spec = ch.resolve()
        rules = [f for f in spec.fields if f.kind.value != "checkbox"]
        assert len(rules) >= 4, [f.key for f in spec.fields]
    finally:
        ch.close()


def _rasterise(src, out, dpi: int) -> None:
    """A scan with no text layer: render the page and wrap the image."""
    import pymupdf

    doc = pymupdf.open(str(src))
    pix = doc[0].get_pixmap(dpi=dpi)
    doc.close()
    made = pymupdf.open()
    page = made.new_page(width=pix.width * 72 / dpi, height=pix.height * 72 / dpi)
    page.insert_image(page.rect, pixmap=pix)
    made.save(str(out))
    made.close()


def test_a_faint_smudge_does_not_move_a_printed_rule(tmp_path):
    """The regression the hairline pass caused, pinned. A faint detection may
    FIND a rule a global threshold dropped; it may not move one the threshold
    kept. On the CRA T2 the contrast test picked up the pale continuation of
    a table border and dragged two printed rules 11 and 16 points left -
    which is a different blank, and an answer written into the next cell."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "smudge.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 114), "Amount", fontsize=9)
    page.draw_line(pymupdf.Point(180, 120), pymupdf.Point(520, 120),
                   width=1.2, color=(0, 0, 0))            # the printed rule
    page.draw_line(pymupdf.Point(60, 120), pymupdf.Point(180, 120),
                   width=0.25, color=(0.72, 0.72, 0.72))  # a pale continuation
    doc.save(str(src))
    doc.close()

    scan = tmp_path / "smudge-scan.pdf"
    _rasterise(src, scan, dpi=300)

    ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    ch.open(str(scan))
    try:
        ch.resolve()
        starts = [s["rect"].x0 for s in ch._slots.values()
                  if s["kind"].value != "checkbox" and 110 < s["baseline"] < 130]
        assert starts, ch._slots
        assert min(starts) > 150, f"the printed rule's left end moved: {starts}"
    finally:
        ch.close()


def test_the_line_number_tab_does_not_make_an_amount_box_look_written_in():
    """Bisected on the CRA T1044: of the four stages a rule passes after it
    is found - banding, the text-row test, the cell-top test, the occupancy
    check - it is the OCCUPANCY CHECK that dropped every other rule of the
    amounts ladder. The form prints its line numbers in a black tab abutting
    each amount box, and OCR ran the tab and the empty box into one token,
    "100)a", whose bounding box spans the whole row."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    slot = pymupdf.Rect(411, 378, 489, 388)
    stretched = (389, 379.0, 489, 387.0, "100)a", 0, 0, 0)
    lapping = (389, 379.0, 415, 387.0, "100", 0, 0, 0)
    written = (415, 379.0, 447, 387.0, "1500", 0, 0, 0)

    # five characters across a hundred points is OCR, not an answer
    assert not FlatPdfChannel._is_occupied(slot, [stretched], min_chars=3)
    # a tab that laps two points over the edge began outside the blank
    assert not FlatPdfChannel._is_occupied(slot, [lapping], min_chars=3)
    # and something actually written in it still counts
    assert FlatPdfChannel._is_occupied(slot, [written], min_chars=3)


def test_a_cell_divider_that_descends_splits_the_rule_too():
    """Attribution on the CRA T1236, scan path: the two abutting rules of its
    amount row ("...enter on line 300" and "$ ____") arrived as one
    570-point blank, so neither of the two real cells matched. The divider
    between them runs from the rule DOWNWARDS - it is the top edge of the
    cell below - and the splitter only ever looked up."""
    import numpy as np

    from forma.channels.flat import FlatPdfChannel

    min_run = 100
    ink = np.zeros((300, 600), dtype=bool)
    rule = 150
    ink[rule, 20:560] = True                 # one continuous printed line
    ink[rule:rule + 50, 300] = True          # a divider descending from it

    pieces = FlatPdfChannel._split_at_verticals(ink, rule, 20, 560, min_run)
    assert len(pieces) == 2, pieces
    assert pieces[0][0] == 20 and abs(pieces[0][1] - 300) <= 2
    assert abs(pieces[1][0] - 300) <= 2 and pieces[1][1] == 560

    # a divider that rises still works, and a bare rule is left whole
    rising = np.zeros((300, 600), dtype=bool)
    rising[rule, 20:560] = True
    rising[rule - 50:rule, 300] = True
    assert len(FlatPdfChannel._split_at_verticals(rising, rule, 20, 560, min_run)) == 2
    bare = np.zeros((300, 600), dtype=bool)
    bare[rule, 20:560] = True
    assert FlatPdfChannel._split_at_verticals(bare, rule, 20, 560, min_run) == [(20, 560)]


def test_a_divider_shorter_than_the_probe_band_still_splits_a_rule():
    """The CRA T2's business-number row divides its cells with strokes 12.5
    points tall inside an 18-point probe band. The splitter asked for a
    column inked END TO END across the band, found none of them, and four
    cells arrived as one 300-point blank. A third of a cell height reaching
    from the rule is a divider; a speck of scanner noise is not."""
    import numpy as np

    from forma.channels.flat import FlatPdfChannel

    min_run, rule = 100, 150
    scale = 72.0 / 300.0                      # points per pixel at 300 dpi

    def split(divider_px):
        ink = np.zeros((300, 600), dtype=bool)
        ink[rule, 20:560] = True
        if divider_px:
            ink[rule - divider_px:rule, 300] = True
        return FlatPdfChannel._split_at_verticals(ink, rule, 20, 560, min_run, scale)

    # 30 px of 45: two thirds of the band, and a real divider
    assert len(split(30)) == 2, split(30)
    # 3 px: noise, and the rule stays whole
    assert split(3) == [(20, 560)]
    assert split(0) == [(20, 560)]


def test_two_abutting_rules_are_one_line_on_paper(tmp_path):
    """The limit the T1236's registration-number row runs into, pinned.

    The form marks that row's cells by drawing three separate line
    primitives - x21-117, x117-133, x133-178 - with NO divider between them.
    In the PDF they are three cells; on paper they are one continuous
    quarter-point line, and no scanner can tell where one ends. Six of that
    form's eight remaining misses are this, and they are unreachable rather
    than unfixed: the boundary exists only in the drawing operators.

    So the two rungs are allowed to disagree here, and this test holds both
    halves still - the vector keeps its cells, the scan reads one line.
    """
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "abut.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((22, 119), "Registration number", fontsize=9)
    for a, b in ((140.0, 260.0), (260.0, 380.0)):
        page.draw_line(pymupdf.Point(a, 120), pymupdf.Point(b, 120), width=0.25)
    doc.save(str(src))
    doc.close()

    vector = FlatPdfChannel(prose_ok=True)
    vector.open(str(src))
    try:
        vector.resolve()
        cells = [s for s in vector._slots.values() if abs(s["baseline"] - 120) < 6]
        assert len(cells) == 2, [(s["rect"].x0, s["rect"].x1) for s in cells]
    finally:
        vector.close()

    scan_pdf = tmp_path / "abut-scan.pdf"
    _rasterise(src, scan_pdf, dpi=300)
    scanned = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    scanned.open(str(scan_pdf))
    try:
        scanned.resolve()
        seen = [s for s in scanned._slots.values()
                if abs(s["baseline"] - 120) < 8 and s["kind"].value != "checkbox"]
        assert len(seen) == 1, [(s["rect"].x0, s["rect"].x1) for s in seen]
    finally:
        scanned.close()


def test_the_scan_rung_is_scored_against_the_form_not_against_the_other_rung(tmp_path):
    """The separation, pinned. The scan rung's accuracy was scored against the
    VECTOR rung's reading of the same page, so it fell from 0.884 to 0.751 in
    a week without the scan reader being touched - every vector fix added
    blanks a scan cannot see. A form's own widgets move for neither rung.

    This holds the property that makes the separation real: what the scan
    rung finds on a page does not depend on the widgets being there, so the
    author's boxes are an independent reference for it.
    """
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "widgets.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(4):
        y = 120.0 + i * 40
        page.insert_text((24, y - 4), f"Field {i}", fontsize=8)
        page.draw_line(pymupdf.Point(120, y), pymupdf.Point(460, y), width=0.5)
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.field_name = f"f{i}"
        w.rect = pymupdf.Rect(120, y - 12, 460, y)
        page.add_widget(w)
    doc.save(str(src))
    doc.close()

    def read(path):
        scan = tmp_path / f"{path.stem}-scan.pdf"
        _rasterise(path, scan, dpi=300)
        ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
        ch.open(str(scan))
        try:
            ch.resolve()
            return sorted(round(s["baseline"]) for s in ch._slots.values()
                          if s["kind"].value != "checkbox")
        finally:
            ch.close()

    with_widgets = read(src)

    bare = tmp_path / "bare.pdf"
    doc = pymupdf.open(str(src))
    try:
        for page in doc:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        doc.save(str(bare))
    finally:
        doc.close()
    without = read(bare)

    assert with_widgets == without, (with_widgets, without)
    assert len(without) >= 3, without


def test_the_scan_rung_reads_every_row_of_a_real_budget_table(tmp_path):
    """The largest cause of the scan rung's apparent imprecision, pinned: of
    the blanks it finds where the author drew no box, most sit in a COLUMN
    the author boxes on another row of the same table. The Halifax community
    grants form rules a budget grid and its fillable version carries widgets
    for only some rows; the scan reads the grid.

    This runs against the corpus form itself, degraded to a 300 dpi scan.
    """
    import pymupdf
    import pytest

    from forma.channels.flat import FlatPdfChannel

    real = (Path(__file__).resolve().parents[1] / "corpus" / "pdf"
            / "halifax-community-grants.pdf")
    if not real.exists():
        pytest.skip("corpus form not present")

    # page two carries the budget grid; _rasterise renders the first page,
    # so that page is lifted out on its own first
    flat = tmp_path / "halifax-page2.pdf"
    doc = pymupdf.open(str(real))
    try:
        page2 = pymupdf.open()
        page2.insert_pdf(doc, from_page=1, to_page=1)
        for page in page2:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        page2.save(str(flat))
        page2.close()
    finally:
        doc.close()

    scan = tmp_path / "halifax-scan.pdf"
    _rasterise(flat, scan, dpi=300)

    ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    ch.open(str(scan))
    try:
        ch.resolve()
        # the budget grid: several rows sharing one column, which the
        # fillable version boxes only in part
        columns: dict[int, list[float]] = {}
        for slot in ch._slots.values():
            if slot["kind"].value == "checkbox":
                continue
            columns.setdefault(round(slot["rect"].x0 / 8), []).append(
                slot["baseline"])
        tallest = max((len(v) for v in columns.values()), default=0)
        assert tallest >= 4, {k * 8: sorted(round(y) for y in v)
                              for k, v in columns.items()}
    finally:
        ch.close()


def test_nothing_is_written_in_the_margin(tmp_path):
    """Of the 67 blanks the scan rung finds that no author boxed and the
    vector rung does not see, fourteen sit in the page margin - the scan's
    own border read as a rule. Measured across the corpus: of 2,991 boxes the
    form authors drew, NOT ONE is within fourteen points of the top or bottom
    of its page.

    Runs against a real corpus form: the GST66 prints a "Clear Data" button
    band across the top, and the scan was offering a blank on it.
    """
    import pymupdf
    import pytest

    from forma.channels.flat import FlatPdfChannel

    real = Path(__file__).resolve().parents[1] / "corpus" / "pdf" / "gst66-fill.pdf"
    if not real.exists():
        pytest.skip("corpus form not present")

    flat = tmp_path / "gst66-page1.pdf"
    doc = pymupdf.open(str(real))
    try:
        one = pymupdf.open()
        one.insert_pdf(doc, from_page=0, to_page=0)
        for page in one:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        one.save(str(flat))
        one.close()
    finally:
        doc.close()

    scan = tmp_path / "gst66-scan.pdf"
    _rasterise(flat, scan, dpi=300)

    ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    ch.open(str(scan))
    try:
        ch.resolve()
        height = ch._pages[0].rect.height
        margin = [s for s in ch._slots.values()
                  if s["baseline"] < 14 or s["baseline"] > height - 14]
        assert not margin, [(round(s["rect"].x0), round(s["baseline"]))
                            for s in margin]
        assert len(ch._slots) >= 5, len(ch._slots)
    finally:
        ch.close()


def test_a_tick_box_against_the_left_edge_answers_the_row(tmp_path):
    """Ten of the seventeen short-caption artefacts were one row shape on the
    Halifax community grants form: "Yes [] No []" ruled under each choice.
    The tick boxes sit at x403-415 and x474-486 and the scan rung was
    offering the space beside each of them - x417-479, x489-551 - as
    somewhere to write. A cell with a tick box against its left edge is
    answered by ticking."""
    import pymupdf
    import pytest

    from forma.channels.flat import FlatPdfChannel

    real = (Path(__file__).resolve().parents[1] / "corpus" / "pdf"
            / "halifax-community-grants.pdf")
    if not real.exists():
        pytest.skip("corpus form not present")

    flat = tmp_path / "halifax-page2.pdf"
    doc = pymupdf.open(str(real))
    try:
        page2 = pymupdf.open()
        page2.insert_pdf(doc, from_page=1, to_page=1)
        for page in page2:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        page2.save(str(flat))
        page2.close()
    finally:
        doc.close()

    scan = tmp_path / "halifax-scan.pdf"
    _rasterise(flat, scan, dpi=300)

    ch = FlatPdfChannel(ocr=True, prose_ok=True, ocr_dpi=300)
    ch.open(str(scan))
    try:
        ch.resolve()
        beside = [s for s in ch._slots.values()
                  if s["kind"].value != "checkbox"
                  and 600 < s["baseline"] < 700 and 400 < s["rect"].x0 < 560]
        assert not beside, [(round(s["rect"].x0), round(s["baseline"]))
                            for s in beside]
        # the form is still read
        assert len(ch._slots) >= 10, len(ch._slots)
    finally:
        ch.close()
