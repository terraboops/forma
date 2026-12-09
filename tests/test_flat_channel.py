"""forma-flat: filling PDFs that have no AcroForm layer.

Driven by the corpus finding that 7 of 11 real municipal forms - including every
Nelson event and grant form - have no fillable fields at all.
"""
from pathlib import Path

import pymupdf
import pytest

from forma.channels.base import ChannelError, NotFillable
from forma.channels.flat import FlatPdfChannel
from forma.core import Forma, MappingAnswers
from forma.model import FieldKind


@pytest.fixture(scope="module")
def flat_forms(tmp_path_factory):
    d = tmp_path_factory.mktemp("flat")

    # (a) a ruled-line form: "Label: ______"
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((60, 100), "Name of Organization:", fontsize=11)
    page.draw_line(pymupdf.Point(180, 102), pymupdf.Point(500, 102))
    page.insert_text((60, 140), "Contact Email:", fontsize=11)
    page.draw_line(pymupdf.Point(150, 142), pymupdf.Point(500, 142))
    page.insert_text((60, 200), "ORGANIZATION INFORMATION", fontsize=12)
    page.draw_line(pymupdf.Point(240, 202), pymupdf.Point(560, 202))   # divider
    doc.save(str(d / "ruled.pdf")); doc.close()

    # (b) a bordered table cell with the caption inside it
    doc = pymupdf.open(); page = doc.new_page()
    # Word-to-PDF exports draw table borders as individual line segments, not
    # as a rectangle - which is exactly why a cell's bottom edge is
    # indistinguishable from a write-on rule.
    P = pymupdf.Point
    for a, b in ((P(50, 80), P(550, 80)), (P(50, 120), P(550, 120)),
                 (P(50, 80), P(50, 120)), (P(550, 80), P(550, 120))):
        page.draw_line(a, b)
    page.insert_text((56, 112), "Contact Person:", fontsize=11)
    doc.save(str(d / "celled.pdf")); doc.close()

    # (c) a true scan: an image, no text layer
    doc = pymupdf.open(); page = doc.new_page()
    page.draw_rect(pymupdf.Rect(50, 50, 550, 700), color=(0, 0, 0))
    doc.save(str(d / "scan.pdf")); doc.close()
    return d


def test_ruled_lines_become_labelled_slots(flat_forms):
    ch = FlatPdfChannel(); ch.open(str(flat_forms / "ruled.pdf"))
    try:
        spec = ch.resolve()
        keys = {f.key for f in spec.fields}
        assert "name_of_organization" in keys
        assert "contact_email" in keys
    finally:
        ch.close()


def test_section_dividers_are_not_treated_as_blanks(flat_forms):
    ch = FlatPdfChannel(); ch.open(str(flat_forms / "ruled.pdf"))
    try:
        labels = {f.label for f in ch.resolve().fields}
        assert "ORGANIZATION INFORMATION" not in labels
    finally:
        ch.close()


def test_true_scan_is_still_refused(flat_forms):
    ch = FlatPdfChannel(); ch.open(str(flat_forms / "scan.pdf"))
    try:
        with pytest.raises(NotFillable) as exc:
            ch.resolve()
        assert "no text layer" in str(exc.value)
    finally:
        ch.close()


def test_a_real_acroform_is_sent_to_the_proper_channel(grant_pdf):
    ch = FlatPdfChannel(); ch.open(str(grant_pdf / "grant_form.pdf"))
    try:
        with pytest.raises(ChannelError) as exc:
            ch.resolve()
        assert "AcroForm" in str(exc.value)
    finally:
        ch.close()


def test_value_is_written_after_an_in_cell_caption_not_over_it(flat_forms):
    """The bug this guards: writing at the rule's left edge draws the answer on
    top of the question."""
    ch = FlatPdfChannel(); ch.open(str(flat_forms / "celled.pdf"))
    try:
        spec = ch.resolve()
        slot = next(f for f in spec.fields if f.key == "contact_person")
        caption_right = 56 + pymupdf.get_text_length("Contact Person:", fontname="helv",
                                                     fontsize=11)
        assert ch._slots["contact_person"]["x"] >= caption_right
    finally:
        ch.close()


def test_fill_writes_and_verifies_by_text_reextraction(lib, flat_forms, tmp_path):
    out = tmp_path / "filled.pdf"
    r = Forma(lib).run(str(flat_forms / "ruled.pdf"),
                       MappingAnswers({"name_of_organization": "Riverside Arts Society",
                                       "contact_email": "hello@example.test"}),
                       submit=True, on_confirm=lambda _r: True,
                       channel_kwargs={"flat": True, "output": out})
    assert r.report.ok, r.report.failures
    assert out.exists()
    text = pymupdf.open(str(out))[0].get_text()
    assert "Riverside Arts Society" in text


def test_dry_run_writes_nothing(lib, flat_forms, tmp_path):
    out = tmp_path / "none.pdf"
    Forma(lib).run(str(flat_forms / "ruled.pdf"),
                   MappingAnswers({"name_of_organization": "X"}),
                   channel_kwargs={"flat": True, "output": out})
    assert not out.exists()


def test_supplied_answers_survive_the_optional_cap(lib):
    """A value the caller explicitly supplied must never be dropped by a policy
    skip - the bug that made an 82-slot form fill zero fields."""
    from forma.model import FieldKind, FormField, FormSpec

    fields = [FormField(key=f"f{i}", label=f"Field {i}", kind=FieldKind.TEXT)
              for i in range(90)]

    class Ch:
        name = "flat"
        def __init__(self): self.vals = {}
        def open(self, s): self.s = s
        def resolve(self): return FormSpec("", "flat", self.s, "Big flat", list(fields))
        def set_field(self, k, v):
            from forma.model import FillResult
            self.vals[k] = v; return FillResult(k, True, v, None, "")
        def read_field(self, k): return self.vals.get(k)
        def commit(self, *, submit): return {"submitted": submit}
        def close(self): pass

    ch = Ch()
    r = Forma(lib, channel_factory=lambda s, **k: ch).run(
        "/tmp/big.pdf", MappingAnswers({"f7": "kept", "f80": "also kept"}))
    assert ch.vals == {"f7": "kept", "f80": "also kept"}
    assert r.report.ok


# --- underscore-drawn blanks (no vector rules at all) -----------------------

@pytest.fixture(scope="module")
def typed_form(tmp_path_factory):
    """Word-authored forms often draw blanks as literal underscore runs, so the
    page has zero drawings. The Nelson Community Service application yielded
    exactly 1 slot before this was handled."""
    d = tmp_path_factory.mktemp("typed")
    doc = pymupdf.open(); page = doc.new_page()
    y = 100
    for line in ("Name: ______________________________________",
                 "Address: ___________________________________",
                 "Home Phone: ______________  Alternate Phone: ______________",
                 "List your educational background",
                 "____________________________________________",
                 "____________________________________________"):
        page.insert_text((60, y), line, fontsize=11)
        y += 24
    doc.save(str(d / "typed.pdf")); doc.close()
    return d


def test_underscore_runs_become_slots(typed_form):
    ch = FlatPdfChannel(); ch.open(str(typed_form / "typed.pdf"))
    try:
        keys = {f.key for f in ch.resolve().fields}
        assert {"name", "address", "home_phone", "alternate_phone"} <= keys
    finally:
        ch.close()


def test_two_blanks_on_one_line_get_their_own_captions(typed_form):
    """"Home Phone: ____  Alternate Phone: ____" must not both read
    "Home Phone: Alternate Phone"."""
    ch = FlatPdfChannel(); ch.open(str(typed_form / "typed.pdf"))
    try:
        labels = {f.key: f.label for f in ch.resolve().fields}
        assert labels["home_phone"] == "Home Phone"
        assert labels["alternate_phone"] == "Alternate Phone"
    finally:
        ch.close()


def test_continuation_lines_inherit_the_caption_above(typed_form):
    ch = FlatPdfChannel(); ch.open(str(typed_form / "typed.pdf"))
    try:
        keys = [f.key for f in ch.resolve().fields]
        assert "list_your_educational_background" in keys
        assert "list_your_educational_background_2" in keys
    finally:
        ch.close()


def test_short_underscore_runs_are_not_blanks(tmp_path):
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((60, 100), "snake_case_name is not a blank __", fontsize=11)
    doc.save(str(tmp_path / "no.pdf")); doc.close()
    ch = FlatPdfChannel(); ch.open(str(tmp_path / "no.pdf"))
    try:
        with pytest.raises(NotFillable):
            ch.resolve()
    finally:
        ch.close()


def test_typed_blanks_fill_and_verify(lib, typed_form, tmp_path):
    out = tmp_path / "typed_filled.pdf"
    r = Forma(lib).run(str(typed_form / "typed.pdf"),
                       MappingAnswers({"name": "Robin Alder",
                                       "alternate_phone": "250-555-0187"}),
                       submit=True, on_confirm=lambda _r: True,
                       channel_kwargs={"flat": True, "output": out})
    assert r.report.ok, r.report.failures
    text = pymupdf.open(str(out))[0].get_text()
    assert "Robin Alder" in text and "250-555-0187" in text


def test_checkbox_caption_survives_a_font_change():
    """Word emits a Wingdings private-use glyph for a tick box, and PyMuPDF
    starts a new "line" at the font change - which orphaned every box from its
    caption until grouping moved to visual rows.

    The glyph cannot be round-tripped through a base-14 font, so this exercises
    the grouping logic directly on the word tuples PyMuPDF would hand us
    (x0, y0, x1, y1, text, block, line, word_no) - the exact shape observed on
    the real City of Nelson form, where each box ends one "line" and its caption
    starts the next.
    """
    BOX = "\uf071"
    words = [
        (162, 342, 174, 357, BOX,         15, 1, 0),
        (177, 342, 224, 357, "Community", 15, 1, 1),
        (225, 342, 259, 357, "Event",     15, 1, 2),
        (262, 342, 274, 357, BOX,         15, 1, 3),
        (280, 342, 305, 357, "Public",    15, 2, 0),
        (306, 342, 340, 357, "Event",     15, 2, 1),
        (343, 342, 355, 357, BOX,         15, 2, 2),
        (360, 342, 390, 357, "Private",   15, 3, 0),
        (391, 342, 425, 357, "Event",     15, 3, 1),
    ]
    ch = FlatPdfChannel()
    ch._pymupdf = pymupdf
    captions = [label for label, _rect in ch._checkbox_slots(None, words)]
    assert captions == ["Community Event", "Public Event", "Private Event"]


def test_rows_group_by_baseline_not_by_pymupdf_lines():
    words = [
        (10, 90, 40, 100, "a", 1, 0, 0),
        (50, 90, 80, 100, "b", 1, 1, 0),      # same row, different "line"
        (10, 120, 40, 130, "c", 2, 0, 0),
    ]
    rows = FlatPdfChannel._rows(words)
    assert [[w[4] for w in r] for r in rows] == [["a", "b"], ["c"]]


def test_ticking_a_box_writes_a_mark_and_leaving_it_writes_nothing(tmp_path):
    from forma.model import FieldKind
    doc = pymupdf.open(); doc.new_page()
    doc.save(str(tmp_path / "blank.pdf")); doc.close()

    ch = FlatPdfChannel(output=tmp_path / "out.pdf")
    ch.open(str(tmp_path / "blank.pdf"))
    try:
        ch._slots["yes_box"] = {"page": 0, "rect": pymupdf.Rect(60, 90, 72, 102),
                                "baseline": 101, "x": 60, "kind": FieldKind.CHECKBOX}
        ch._slots["no_box"] = {"page": 0, "rect": pymupdf.Rect(120, 90, 132, 102),
                               "baseline": 101, "x": 120, "kind": FieldKind.CHECKBOX}
        assert ch.set_field("yes_box", "yes").ok
        assert ch.set_field("no_box", "no").ok
        assert ch.read_field("yes_box") is True
        assert ch.read_field("no_box") is False
        info = ch.commit(submit=True)
    finally:
        ch.close()
    assert "X" in pymupdf.open(info["output"])[0].get_text()


def test_cell_width_comes_from_the_next_vertical_border(tmp_path):
    """A cell's bottom edge is often a SHORT segment; using it as the writable
    width shrank an email address to 4pt inside a half-page cell."""
    doc = pymupdf.open(); page = doc.new_page()
    P = pymupdf.Point
    page.draw_line(P(50, 120), P(110, 120))        # short bottom edge
    page.draw_line(P(400, 80), P(400, 120))        # the real right-hand border
    page.insert_text((56, 112), "E-Mail:", fontsize=11)
    doc.save(str(tmp_path / "cell.pdf")); doc.close()

    ch = FlatPdfChannel(); ch.open(str(tmp_path / "cell.pdf"))
    try:
        spec = ch.resolve()
        slot = ch._slots[spec.fields[0].key]
        assert slot["rect"].x1 > 300      # widened to the vertical border
    finally:
        ch.close()


def _prose_pdf(tmp_path, pages=6, slots_per_page=1):
    """A brochure: pages of body text with one underlined heading each."""
    import pymupdf
    doc = pymupdf.open()
    body = ("Applicants are encouraged to read the full programme guide before "
            "beginning. Funding decisions are made by the advisory committee "
            "and announced in March of each year. Eligible costs include "
            "materials, facilitation and venue rental, but not capital "
            "purchases or debt servicing. ") * 3
    for _ in range(pages):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 700), body, fontsize=10)
        for i in range(slots_per_page):
            y = 720 + 20 * i
            page.draw_line(pymupdf.Point(40, y), pymupdf.Point(400, y), width=0.7)
    out = tmp_path / "brochure.pdf"
    doc.save(out)
    doc.close()
    return out


def test_a_brochure_is_refused_rather_than_written_on(tmp_path):
    """Found by the corpus: the 51-page BC gaming grants booklet yielded 60
    "slots" (table borders and underlined links) and Forma filled every one of
    them with the applicant's name. Opting into overlay fill is not opting
    into defacing a guide."""
    ch = FlatPdfChannel()
    ch.open(str(_prose_pdf(tmp_path)))
    with pytest.raises(NotFillable) as exc:
        ch.resolve()
    assert "does not look like a form" in str(exc.value)
    assert "--force-flat" in str(exc.value)
    ch.close()


def test_the_prose_gate_can_be_overridden_deliberately(tmp_path):
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(_prose_pdf(tmp_path)))
    assert ch.resolve().fields          # the human insisted; Forma complies
    ch.close()


def _narrow_cell_pdf(tmp_path):
    """A two-column table row: a 40pt cell with a wide neighbour beside it."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 96), "Count", fontsize=9)
    page.insert_text((140, 96), "Name of director", fontsize=9)
    for x0, x1 in ((48, 92), (138, 520)):
        page.draw_line(pymupdf.Point(x0, 120), pymupdf.Point(x1, 120), width=0.8)
    for x in (48, 92, 138, 520):
        page.draw_line(pymupdf.Point(x, 80), pymupdf.Point(x, 120), width=0.8)
    out = tmp_path / "narrow.pdf"
    doc.save(out)
    doc.close()
    return out


def test_a_value_that_cannot_fit_the_blank_is_refused_not_smeared(tmp_path):
    """Found by the corpus on the CRA T1235 directors worksheet: an earlier
    36pt floor on the available width let a narrow table cell think it had
    room, so a 30-character answer was drawn straight across the column to its
    right. An overlay has no clipping box, so the only safe answer is to
    decline and say why."""
    ch = FlatPdfChannel(output=str(tmp_path / "o.pdf"))
    ch.open(str(_narrow_cell_pdf(tmp_path)))
    spec = ch.resolve()
    narrow = min(spec.fields, key=lambda f: ch._slots[f.key]["rect"].width)
    res = ch.set_field(narrow.key, "Kootenay Riverside Arts Society")
    assert not res.ok
    assert "do not fit" in res.error and "shorten" in res.error
    # and a value that does fit still goes in, shrunk if need be
    assert ch.set_field(narrow.key, "12").ok
    ch.close()


def _drawn_box_pdf(tmp_path, sideways=False):
    """Tick boxes drawn as rectangles, not typed as Wingdings glyphs - plus a
    comb (a run of touching cells for one character each), which is not a row
    of tick boxes."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for i, cap in enumerate(("Yes", "No")):
        y = 120 + 30 * i
        page.draw_rect(pymupdf.Rect(60, y, 72, y + 12), width=0.8)
        page.insert_text((80, y + 10), cap, fontsize=10,
                         rotate=90 if sideways else 0)
    # a 6-cell comb for a postal code
    for i in range(6):
        x = 300 + 14 * i
        page.draw_rect(pymupdf.Rect(x, 120, x + 13, 133), width=0.8)
    out = tmp_path / "boxes.pdf"
    doc.save(out)
    doc.close()
    return out


def test_boxes_drawn_as_rectangles_are_found_too(tmp_path):
    """The glyph reader only sees boxes Word emitted as Wingdings text. The
    CRA T1235 draws its eighteen Yes/No squares instead, and Forma walked past
    every one of them until the scan rung went looking for shapes."""
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(_drawn_box_pdf(tmp_path)))
    try:
        boxes = [f for f in ch.resolve().fields if f.kind is FieldKind.CHECKBOX]
    finally:
        ch.close()
    assert sorted(f.label for f in boxes) == ["No", "Yes"]


def test_a_comb_of_character_cells_is_not_a_row_of_tick_boxes(tmp_path):
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(_drawn_box_pdf(tmp_path)))
    try:
        boxes = [f for f in ch.resolve().fields if f.kind is FieldKind.CHECKBOX]
    finally:
        ch.close()
    assert len(boxes) == 2          # the six touching cells are not ticks


def test_a_dark_filled_square_is_a_section_marker_not_a_tick_box(tmp_path):
    """The BC co-operative annual report labels its sections with a black
    square holding a white letter. Seven of those were offered as tick boxes -
    and the SCAN rung had been refusing them all along, because it checks
    whether the box is empty. The vector rung had no such test."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    # a real tick box: white fill, black outline
    page.draw_rect(pymupdf.Rect(60, 120, 71, 131), color=(0, 0, 0),
                   fill=(1, 1, 1), width=0.8)
    page.insert_text((80, 130), "Community Arts", fontsize=10)
    # a section marker: dark fill with a letter reversed out of it
    page.draw_rect(pymupdf.Rect(60, 160, 71, 171), color=(0.13, 0.12, 0.13),
                   fill=(0.13, 0.12, 0.13), width=0.8)
    page.insert_text((80, 170), "NAME OF ASSOCIATION", fontsize=10)
    src = tmp_path / "markers.pdf"
    doc.save(src)
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        boxes = [f for f in ch.resolve().fields if f.kind is FieldKind.CHECKBOX]
    finally:
        ch.close()
    assert [f.label for f in boxes] == ["Community Arts"]


def test_ocr_ringing_is_not_read_as_an_in_cell_caption():
    """Raising the scan to 300 dpi gave Tesseract more to hallucinate along a
    printed rule: "EeeEEE" passed the noise filter, because the filter counted
    distinct characters case-sensitively. As a caption it dragged the write
    anchor 425 points along a 571-point blank, into the next column."""
    from forma.channels.flat import _is_wordlike
    for noise in ("EeeEEE", "Eee", "SSS", "sSs", "---", "$$"):
        assert not _is_wordlike(noise), noise
    for real in ("Amount", "non-cash", "gifts", "Ltd", "BN/Registration"):
        assert _is_wordlike(real), real


def test_one_blank_is_one_field(tmp_path):
    """A table cell's top border is the row above's bottom border, so the same
    blank was found twice: the CRA T1235's header row came back as fourteen
    slots for seven boxes. Two fields for one blank means the interview asks
    the same question twice and the overlay writes into it twice."""
    import pymupdf
    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "grid.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 90), "Amount claimed:", fontsize=10)
    # two rules a hair apart - one cell's floor drawn twice, as real forms do
    page.draw_line(pymupdf.Point(150, 95), pymupdf.Point(300, 95))
    page.draw_line(pymupdf.Point(150, 95.4), pymupdf.Point(300, 95.4))
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        spec = ch.resolve()
        spots = {(ch._slots[f.key]["page"], round(ch._slots[f.key]["rect"].x0),
                  round(ch._slots[f.key]["baseline"])) for f in spec.fields}
        assert len(spots) == len(spec.fields)
    finally:
        ch.close()


def test_two_blanks_may_not_share_the_same_paper(tmp_path):
    """The CRA T1235's header comb came back as ten 62-point slots at a
    48-point pitch - each overlapping its neighbour by a quarter - and 116
    such pairs existed across the corpus. Two blanks that share paper means
    an answer written into both lands on top of itself."""
    import pymupdf
    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "comb.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 90), "Business number:", fontsize=10)
    # three "cells" drawn at a pitch narrower than their own width
    for x in (150, 198, 246):
        page.draw_line(pymupdf.Point(x, 95), pymupdf.Point(x + 62, 95))
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        spec = ch.resolve()
        spots = sorted((ch._slots[f.key]["rect"].x0, ch._slots[f.key]["rect"].x1)
                       for f in spec.fields)
        for a, b in zip(spots, spots[1:]):
            overlap = min(a[1], b[1]) - max(a[0], b[0])
            assert overlap <= 0.25 * min(a[1] - a[0], b[1] - b[0]), (a, b)
    finally:
        ch.close()


def test_a_tables_lid_is_not_a_blank_but_its_row_lines_are(tmp_path):
    """The CRA T1235's first row is the top border of a table 378 points
    tall, and its nine 48-point segments were offered as nine blanks - the
    whole reason that form scored 0.056 against its own scan, which sees one
    long run where the reference had invented nine.

    You write on the line UNDER a cell, not on its lid. The discriminator is
    which way the verticals go: they START at a lid and PASS THROUGH a row
    separator, and the row above a separator is a real place to write.
    """
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "table.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    top, bottom = 100.0, 300.0
    for x in (60.0, 200.0, 340.0):                       # column borders
        page.draw_line(pymupdf.Point(x, top), pymupdf.Point(x, bottom), width=0.8)
    page.insert_text((62, top - 6), "Directors", fontsize=9)
    page.draw_line(pymupdf.Point(60, top), pymupdf.Point(340, top), width=0.8)
    for y in (160.0, 220.0):                             # row separators
        page.draw_line(pymupdf.Point(60, y), pymupdf.Point(340, y), width=0.8)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted({round(s["baseline"]) for s in ch._slots.values()
                     if s["kind"].value != "checkbox"})
        assert 100 not in ys, f"the table's lid was offered as a blank: {ys}"
        assert any(abs(y - 160) <= 2 for y in ys), ys   # the rows still are
    finally:
        ch.close()


def test_a_line_drawn_twice_two_points_apart_is_one_blank(tmp_path):
    """The CRA T1044 draws several of its totals rules twice, about two
    points apart. Each pair was offered as two blanks, so the scan - which
    reads one line, correctly - was charged with a miss for every one of
    them. Exact-duplicate rejection did not catch these: 492.5 and 494.5 are
    not the same number, but they are the same line."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "twice.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 114), "Total receipts", fontsize=9)
    page.draw_line(pymupdf.Point(150, 120), pymupdf.Point(400, 120), width=0.5)
    page.draw_line(pymupdf.Point(150, 122), pymupdf.Point(400, 122), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        spec = ch.resolve()
        here = [f for f in spec.fields
                if 110 < ch._slots[f.key]["baseline"] < 130]
        assert len(here) == 1, [(f.key, ch._slots[f.key]["baseline"]) for f in here]
    finally:
        ch.close()


def test_one_printed_line_drawn_four_times_is_not_four_rules(tmp_path):
    """Named on the CRA T1236's registration-number row: the raster rung
    unions its segments into rules, but the vector rung returned the drawing
    primitives raw, so one line at y235.9 arrived as five fragments - a rule
    spanning two cells laid over the cell boundaries themselves, overlapping
    both. A fragment more than half covered by a longer one is the same mark
    drawn twice, and the shorter survives: it is the cell, the longer is the
    row. Neighbouring cells that merely abut are both kept."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "row.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 114), "Registration number", fontsize=9)
    y = 120.0
    page.draw_line(pymupdf.Point(60, y), pymupdf.Point(200, y), width=0.5)   # cell A
    page.draw_line(pymupdf.Point(200, y), pymupdf.Point(400, y), width=0.5)  # cell B
    page.draw_line(pymupdf.Point(150, y), pymupdf.Point(400, y), width=0.5)  # the row
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        rules = [r for r in ch._rules(ch._pages[0]) if abs(r[0] - y) < 1]
        spans = sorted((round(a), round(b)) for _y, a, b in rules)
        assert spans == [(60, 200), (200, 400)], spans
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            assert min(a1, b1) - max(a0, b0) <= 2      # abutting, not stacked
    finally:
        ch.close()


def test_a_page_wide_design_bar_is_not_a_blank(tmp_path):
    """The Golden ReDi projects list - a published record of grants awarded,
    not an application form - heads its table with a 2.25-point slate bar
    spanning all 810 points of the page. It was the only "blank" that
    document had, and the scan rung scored 0.000 against it for not seeing
    one. A write-on rule sits inside the margins, because a person has to
    reach both ends of it with a pen."""
    import pymupdf

    from forma.channels.base import NotFillable
    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "bar.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=810, height=600)
    page.insert_text((100, 80), "Projects funded in 2026", fontsize=12)
    page.draw_rect(pymupdf.Rect(0, 107.2, 810, 109.5), fill=(0.22, 0.27, 0.38))
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        try:
            spec = ch.resolve()
        except NotFillable:
            return                      # nothing fillable here, said by name
        assert not [f for f in spec.fields
                    if ch._slots[f.key]["rect"].x0 <= 2], [f.key for f in spec.fields]
    finally:
        ch.close()


def test_a_full_width_rule_inside_the_margins_is_still_a_blank(tmp_path):
    """The other half: government forms rule their fields nearly edge to
    edge, and those are exactly the blanks that matter."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "wide.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    right = page.rect.width - 4
    page.insert_text((22, 119), "Mailing address", fontsize=9)
    page.draw_line(pymupdf.Point(100, 120), pymupdf.Point(right, 120), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        spec = ch.resolve()
        assert any(abs(ch._slots[f.key]["baseline"] - 120) < 6 for f in spec.fields)
    finally:
        ch.close()


def test_a_blank_ends_where_the_next_one_begins(tmp_path):
    """The CRA T1044's totals rows carry two amount columns on one line -
    x411-489 and x510-588. The right-hand extension stretched the first
    blank to the page margin, swallowing the second, which was then dropped
    as an overlap: one slot where the form has two, and the scan (which sees
    two) matched neither."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "columns.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((22, 119), "Total receipts", fontsize=9)
    page.draw_line(pymupdf.Point(200, 120), pymupdf.Point(280, 120), width=0.5)
    page.draw_line(pymupdf.Point(320, 120), pymupdf.Point(400, 120), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        cells = sorted((round(s["rect"].x0), round(s["rect"].x1))
                       for s in ch._slots.values() if abs(s["baseline"] - 120) < 6)
        assert len(cells) == 2, cells
        assert cells[0][1] <= 320, f"the first blank swallowed the second: {cells}"
    finally:
        ch.close()


def test_a_drawn_cell_is_a_blank_but_a_shaded_one_is_not(tmp_path):
    """Measured against the form author's own boxes: the CRA RC1 draws each
    table row as ONE stroked rectangle thirty points tall, so its cells had
    no rule under them at all and 74 of the author's boxes went unoffered.
    A stroked rectangle is a drawn cell and its bottom edge is the line you
    write on; a filled one of the same size is shading."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "cells.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((24, 106), "Legal name of the corporation", fontsize=8)
    # two stacked drawn rows, the way the RC1 builds a table
    page.draw_rect(pymupdf.Rect(21, 110, 400, 140), color=(0, 0, 0), width=0.5)
    page.draw_rect(pymupdf.Rect(21, 140, 400, 170), color=(0, 0, 0), width=0.5)
    # and a shaded band, which is not a line
    page.draw_rect(pymupdf.Rect(21, 200, 400, 230), fill=(0.85, 0.85, 0.9))
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert any(abs(y - 140) <= 2 for y in ys), ys   # floor of row one
        assert any(abs(y - 170) <= 2 for y in ys), ys   # floor of row two
        assert not any(abs(y - 230) <= 2 for y in ys), ys  # the shaded band
        assert not any(abs(y - 110) <= 2 for y in ys), ys  # the table's lid
    finally:
        ch.close()


def test_one_caption_cannot_answer_three_blanks(tmp_path):
    """The CRA RC1 rules its page header in three pieces and "Part A3 -
    Business information" sits to the left of all of them, captioning every
    one. A caption can only answer one blank; three or more rules stacked
    inside a line and a half, all claiming the same one, are a heading band."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "banner.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((22, 64), "Part A3 - Business information", fontsize=9)
    for x0, x1, y in ((201, 560, 63.0), (240, 560, 69.0), (300, 560, 75.0)):
        page.draw_line(pymupdf.Point(x0, y), pymupdf.Point(x1, y), width=0.5)
    # a real question further down, which must survive
    page.insert_text((22, 199), "Operating name", fontsize=9)
    page.draw_line(pymupdf.Point(140, 200), pymupdf.Point(480, 200), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert not [y for y in ys if 55 < y < 80], ys
        assert any(abs(y - 197) <= 4 for y in ys), ys
    finally:
        ch.close()


def test_a_line_under_a_note_is_not_a_blank_but_a_leader_line_is():
    """Bisected from the twins: 33 of the blanks Forma offered where the
    author drew no box sit under instruction blocks - "Note: If you are a
    non-resident corporation...", "** Except for a corporation that is,
    throughout the year...", bulleted mailing addresses. A caption is short
    and names a thing; a note is long and says something.

    The first version counted dot leaders as prose and cost four real blanks
    on the T1044, whose totals lines read "Gifts . . . . . . . . . . . ." -
    so leaders are stripped before the text is measured."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    slot = pymupdf.Rect(21, 96, 560, 113)

    def words(text: str, y: float = 104.0):
        out, x = [], 24.0
        for token in text.split():
            width = 3.4 * len(token)
            out.append((x, y - 4, x + width, y + 2, token, 0, 0, 0))
            x += width + 3
        return out

    note = ("Note: If you are a non-resident corporation that has incorporated "
            "outside of Canada, you must provide a copy of your certificate of "
            "incorporation to the CRA.")
    vector = FlatPdfChannel(prose_ok=True)
    assert vector._is_paragraph_rule(slot, words(note))

    leader = "Gifts " + ". " * 40
    assert not vector._is_paragraph_rule(slot, words(leader))

    assert not vector._is_paragraph_rule(slot, words("Operating name"))
    assert not vector._is_paragraph_rule(slot, words(
        "Name and title of person to contact for more information"))

    # the grown-run reading is a SCAN reading: on a scan the fragment inside
    # the blank is whatever OCR happened to split off ("9V3 Victoria BC V8W
    # 3E6"), so the sentence around it is what has to be judged
    tail = "9V3 Victoria BC V8W 3E6"
    long_line = ("Telephone: 1 877 526-1526 Toll Free within BC Mailing "
                 "Address: PO Box 9431 Stn Prov Govt Victoria BC V8W 9V3 "
                 "Location: 200 940 Blanshard Street Victoria BC V8W 3E6.")
    scanned = FlatPdfChannel(ocr=True, prose_ok=True)
    scanned.scanned = True
    narrow = pymupdf.Rect(300, 96, 420, 113)
    assert scanned._is_paragraph_rule(narrow, words(long_line, y=104.0))
    assert not vector._is_paragraph_rule(narrow, words(long_line, y=104.0))
    assert not scanned._is_paragraph_rule(narrow, words(tail, y=104.0))


def test_a_heavy_rule_across_the_page_is_a_band_not_a_blank(tmp_path):
    """Measured on the three fillable twins: of the rules that are both a
    point thick and wider than nine tenths of the page, seven were blanks
    Forma should not have offered and one was real. These are the bands
    under "Certification", under a page header, between sections - drawn
    heavier than anything anyone writes on."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "band.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    wide = page.rect.width - 8
    page.insert_text((24, 104), "Certification", fontsize=9)
    page.draw_line(pymupdf.Point(2, 110), pymupdf.Point(page.rect.width - 2, 110),
                   width=1.0)
    # a wide rule of ordinary weight is still a blank - a mailing address
    # line runs nearly the width of a government form - and so is a table
    # cell drawn at the default weight, which is how Word exports them
    page.insert_text((24, 199), "Mailing address", fontsize=9)
    page.draw_line(pymupdf.Point(110, 200), pymupdf.Point(wide, 200), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert not [y for y in ys if 104 < y < 114], ys
        assert any(abs(y - 197) <= 4 for y in ys), ys
    finally:
        ch.close()


def test_a_rule_under_a_numbered_section_heading_is_not_a_blank(tmp_path):
    """Government forms number their sections and carry them over the page
    break. The ruler had been naming twenty-one rules on the CRA RC1 as
    heading bands - "Part A2 - Owners information", "Part A - General
    business information (continued)" - and the channel was still offering
    them. The ALL-CAPS test could not see them, because these headings are
    in ordinary sentence case."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "parts.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((22, 104), "Part A2 - Owners information", fontsize=9)
    page.draw_line(pymupdf.Point(200, 106), pymupdf.Point(560, 106), width=0.5)
    page.insert_text((22, 154), "Part A - General business information (continued)",
                     fontsize=9)
    page.draw_line(pymupdf.Point(260, 156), pymupdf.Point(560, 156), width=0.5)
    # an ordinary question on the same page must survive
    page.insert_text((22, 204), "Operating name", fontsize=9)
    page.draw_line(pymupdf.Point(120, 206), pymupdf.Point(480, 206), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert not [y for y in ys if 100 < y < 160], ys
        assert any(abs(y - 203) <= 4 for y in ys), ys
    finally:
        ch.close()


def test_a_caption_inside_its_own_cell_does_not_fill_it(tmp_path):
    """Read one at a time, six of the forty-one boxes the RC1's author drew
    and Forma never offered were "Care of (c/o)" cells - the caption is
    printed INSIDE the cell it labels, so the cell read as already written
    in. Looking for content after the caption was a scan-only reading; the
    vector page needs it just as much."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "incell.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    P = pymupdf.Point
    for a, b in ((P(21, 100), P(408, 100)), (P(21, 130), P(408, 130)),
                 (P(21, 100), P(21, 130)), (P(408, 100), P(408, 130))):
        page.draw_line(a, b, width=0.5)
    page.insert_text((24, 126), "Care of (c/o)", fontsize=8)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        cells = [s for s in ch._slots.values() if abs(s["baseline"] - 128) < 6]
        assert cells, sorted(round(s["baseline"]) for s in ch._slots.values())
        # and the answer starts after the caption, not on top of it
        assert cells[0]["x"] > 24 + 30
    finally:
        ch.close()


def test_a_thirty_three_point_cell_is_a_blank_in_vector_art(tmp_path):
    """The RC1 rules 33-point cells for a two-letter province and a
    four-digit suffix. Forty points was the floor for both rungs; on a scan a
    shorter run really is noise (dropping the floor there took the scan rung
    from 0.884 to 0.842), so the two minimums are separate now."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "small.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((24, 104), "Postal code", fontsize=8)
    page.draw_line(pymupdf.Point(120, 106), pymupdf.Point(153, 106), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        assert any(abs(s["baseline"] - 103.5) < 4 for s in ch._slots.values())
    finally:
        ch.close()


def test_a_shaded_box_the_size_of_a_line_is_an_entry_cell(tmp_path):
    """The question t1044-e answered: it was stuck at 0.857 not because the
    method had failed there but because it had not been applied - its fields
    are marked by TINT, not by rules. Measured across the three fillable
    twins, 247 small shaded rectangles sit on a box the author drew and 3 do
    not. A large tinted area is a band and stays excluded."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "shaded.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((24, 104), "Fiscal period from", fontsize=8)
    page.draw_rect(pymupdf.Rect(157, 96, 239, 108), fill=(0.88, 0.91, 0.96))
    page.draw_rect(pymupdf.Rect(265, 96, 347, 108), fill=(0.88, 0.91, 0.96))
    # a full-width tinted band is decoration, not a cell
    page.draw_rect(pymupdf.Rect(21, 200, 580, 226), fill=(0.88, 0.91, 0.96))
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        spots = sorted((round(s["rect"].x0), round(s["rect"].x1))
                       for s in ch._slots.values())
        assert any(abs(a - 157) <= 2 for a, _b in spots), spots
        assert any(abs(a - 265) <= 2 for a, _b in spots), spots
        assert not [1 for a, b in spots if a <= 22 and b >= 560], spots
    finally:
        ch.close()


def test_a_row_rule_is_cut_where_a_cell_divider_ends_on_it(tmp_path):
    """Checked rather than assumed: of the 21 boxes the RC1's author drew
    inside a row-spanning slot of Forma's, 13 have a vertical at BOTH ends
    and 8 at one - the boundaries are readable after all.

    Cutting at every vertical that crosses a rule was tried in §10.43 and
    was a disaster (bc-coop-director-change 1.000 -> 0.475), because a
    table's full-height column borders cross every row line and people write
    across those rows. A cell divider is different: it starts or ends AT the
    rule, because it belongs to the cell above or below."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "cells.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    P = pymupdf.Point
    page.insert_text((24, 96), "Owners", fontsize=8)
    page.draw_line(P(21, 130), P(500, 130), width=0.5)      # the row's rule
    page.draw_line(P(200, 100), P(200, 130), width=0.5)     # a divider, ends on it
    page.draw_line(P(350, 100), P(350, 130), width=0.5)
    # a full-height column border crossing the rule must NOT cut it
    page.draw_line(P(460, 60), P(460, 700), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        cells = sorted(round(s["rect"].x0) for s in ch._slots.values()
                       if abs(s["baseline"] - 127.5) < 5)
        assert cells == [21, 200, 350], cells
    finally:
        ch.close()


def test_capitals_mean_nothing_on_a_form_that_shouts(tmp_path):
    """Found only by widening the reference from three CRA forms to every
    fillable form in the corpus: the BC registries worksheets caption their
    fields in capitals - "LAST NAME", "MAILING ADDRESS" - and the rule that
    reads an ALL-CAPS phrase as a section heading threw away NINETY real
    blanks on one page of bc-soc-director-change (recall 0.100).

    So the typographic reading is self-calibrating now: if most of the
    captions on a page are in capitals, being in capitals says nothing."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    def build(caption_maker, path):
        doc = pymupdf.open()
        page = doc.new_page()
        for i in range(6):
            y = 120.0 + i * 40
            page.insert_text((24, y - 4), caption_maker(i), fontsize=8)
            page.draw_line(pymupdf.Point(150, y), pymupdf.Point(500, y), width=0.5)
        doc.save(str(path))
        doc.close()

    shouting = tmp_path / "caps.pdf"
    build(lambda i: ["LAST NAME", "FIRST NAME", "MAILING ADDRESS",
                     "DELIVERY ADDRESS", "POSTAL CODE", "PHONE NUMBER"][i],
          shouting)
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(shouting))
    try:
        spec = ch.resolve()
        assert len(spec.fields) >= 5, [f.label for f in spec.fields]
    finally:
        ch.close()

    # ...and on a page that does NOT shout, an ALL-CAPS phrase is still a
    # heading: that is the reading the test suite has pinned since §10.
    quiet = tmp_path / "mixed.pdf"
    build(lambda i: ["Last name", "First name", "Mailing address",
                     "Delivery address", "Postal code",
                     "ORGANIZATION INFORMATION"][i], quiet)
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(quiet))
    try:
        labels = {f.label for f in ch.resolve().fields}
        assert "ORGANIZATION INFORMATION" not in labels, labels
    finally:
        ch.close()


def test_heavy_is_relative_to_what_the_form_rules_its_fields_with(tmp_path):
    """The band rule of §10.50 was measured on three CRA forms and it did not
    travel: the BC registries worksheets rule their FIELDS at a full point
    and run them the width of the paper, so an absolute threshold ate fifteen
    real rules on one page of bc-com-incorporation. A band is heavier than
    the page's own rules, whatever those weigh."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    def build(path, field_weight, band_weight):
        doc = pymupdf.open()
        page = doc.new_page()
        wide = page.rect.width - 4
        for i in range(5):
            y = 120.0 + i * 40
            page.insert_text((24, y - 4), f"Field {i}", fontsize=8)
            page.draw_line(pymupdf.Point(60, y), pymupdf.Point(wide, y),
                           width=field_weight)
        page.insert_text((24, 340), "Certification", fontsize=9)
        page.draw_line(pymupdf.Point(2, 346), pymupdf.Point(page.rect.width - 2, 346),
                       width=band_weight)
        doc.save(str(path))
        doc.close()

    # a form that rules its fields at a full point keeps them
    shouty = tmp_path / "heavy-fields.pdf"
    build(shouty, field_weight=1.0, band_weight=1.0)
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(shouty))
    try:
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert len([y for y in ys if 110 < y < 290]) >= 4, ys
    finally:
        ch.close()

    # and where the fields are lighter, the heavy band is still a band
    normal = tmp_path / "light-fields.pdf"
    build(normal, field_weight=0.5, band_weight=1.2)
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(normal))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert not [y for y in ys if 340 < y < 350], ys
    finally:
        ch.close()


def test_forma_offers_every_row_of_a_table_not_only_the_ones_the_author_boxed(tmp_path):
    """The precision question, settled by measurement: of the 408 blanks
    charged against Forma as "the author boxed this row elsewhere", 267 sit
    in a column the author boxes on ANOTHER row of the same table. The
    printed form rules every row; the fillable version simply stops carrying
    widgets partway down. Offering the unboxed rows is right, and the ruler
    counts them as the author's silence now rather than as Forma's error."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "rows.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((24, 96), "Directors", fontsize=9)
    for i in range(4):
        y = 120.0 + i * 30
        page.draw_line(pymupdf.Point(60, y), pymupdf.Point(300, y), width=0.5)
        page.draw_line(pymupdf.Point(320, y), pymupdf.Point(560, y), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        rows = sorted({round(s["baseline"]) for s in ch._slots.values()})
        assert len(rows) >= 4, rows
        cells = [s for s in ch._slots.values() if abs(s["baseline"] - 117.5) < 4]
        assert len(cells) == 2, [(s["rect"].x0, s["rect"].x1) for s in cells]
    finally:
        ch.close()


def test_a_cell_its_own_caption_fills_is_not_a_blank(tmp_path):
    """Diagnosed on the real BC company forms: they PRINT "BC" in the
    province cell, and the printed letters sit half a point above the band
    the occupancy test reads. So "BC" was taken for a caption and the twenty
    points left over in a fifty-four point cell were offered as somewhere to
    write. If the caption fills the cell, the cell is not a blank.

    Runs against the corpus form itself, with its widgets stripped - which is
    what the printed version looks like.
    """
    import pymupdf
    import pytest

    from forma.channels.flat import FlatPdfChannel

    real = Path(__file__).resolve().parents[1] / "corpus" / "pdf" / "bc-com-amalgamation.pdf"
    if not real.exists():
        pytest.skip("corpus form not present")

    flat = tmp_path / "amalgamation-flat.pdf"
    doc = pymupdf.open(str(real))
    try:
        for page in doc:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        doc.save(str(flat))
    finally:
        doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(flat))
    try:
        ch.resolve()
        province = [s for s in ch._slots.values()
                    if s["page"] == 3 and abs(s["baseline"] - 175.4) < 3
                    and s["rect"].x0 < 460 < s["rect"].x1]
        assert not province, [(s["rect"].x0, s["rect"].x1, s["x"]) for s in province]
        # the form is still read: its other cells on that row survive
        row = [s for s in ch._slots.values()
               if s["page"] == 3 and abs(s["baseline"] - 178.0) < 4]
        assert len(row) >= 2, len(row)
    finally:
        ch.close()


def test_a_field_drawn_as_a_box_is_one_blank_not_two(tmp_path):
    """Pulled from the 75 over-splits: 61 of them are a pair like x50-576 and
    x45-576 eight points apart on bc-com-director-change. The form draws each
    field as a shallow box, so the same field has two rules - the line the
    answer sits on, and the box's floor below it. Nine points is well under
    the fifteen a real row ladder uses, so the two cannot be confused."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "boxed.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((24, 104), "Name of company", fontsize=8)
    page.draw_line(pymupdf.Point(50, 106), pymupdf.Point(560, 106), width=0.5)
    page.draw_line(pymupdf.Point(45, 114), pymupdf.Point(560, 114), width=0.5)
    # a genuine ladder fifteen points apart keeps both of its rungs
    page.insert_text((24, 204), "Amount", fontsize=8)
    page.draw_line(pymupdf.Point(50, 206), pymupdf.Point(300, 206), width=0.5)
    page.draw_line(pymupdf.Point(50, 221), pymupdf.Point(300, 221), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert len([y for y in ys if 98 < y < 120]) == 1, ys
        assert len([y for y in ys if 198 < y < 225]) == 2, ys
    finally:
        ch.close()


def test_the_line_under_a_statute_title_is_not_a_blank(tmp_path):
    """Of the 81 blanks BOTH rungs find where no author ever boxed, the
    largest class is the BC registries' title band: "ANNUAL REPORT" over
    "SOCIETIES ACT, section 73" with a rule beneath. Twenty-two of the
    eighty-one are that shape. The caption the channel recovers is the form's
    NAME, so the statute line has to be read from the band itself."""
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    src = tmp_path / "title.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((28, 76), "ANNUAL REPORT", fontsize=12)
    page.insert_text((28, 88), "SOCIETIES ACT, section 73", fontsize=8)
    page.draw_line(pymupdf.Point(29, 92), pymupdf.Point(584, 92), width=0.5)
    # a real field further down must survive
    page.insert_text((28, 199), "Society name", fontsize=8)
    page.draw_line(pymupdf.Point(120, 200), pymupdf.Point(500, 200), width=0.5)
    doc.save(str(src))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(src))
    try:
        ch.resolve()
        ys = sorted(round(s["baseline"]) for s in ch._slots.values())
        assert not [y for y in ys if 85 < y < 95], ys
        assert any(abs(y - 197) <= 4 for y in ys), ys
    finally:
        ch.close()


def test_the_bar_for_prose_across_a_blank_is_higher_on_a_vector_page():
    """The registry contact block - "Telephone: 1 877 526-1526 Mailing
    Address: PO Box 9431 Stn Prov Govt Victoria BC V8W 9V3..." - runs across
    the page, and only a fragment of it lands inside any one rule. Growing
    the run catches it, but the bar differs by rung, and that was measured
    rather than chosen: on 50 fillable forms a bar of 120 characters costs
    the vector reading six real blanks to remove eleven wrong ones, while 170
    costs none and removes four. A scan needs the lower bar because OCR
    splits the sentence up and the other rejections are not available to it.
    """
    import pymupdf

    from forma.channels.flat import FlatPdfChannel

    slot = pymupdf.Rect(300, 96, 420, 113)

    def words(text: str, y: float = 104.0):
        out, x = [], 24.0
        for token in text.split():
            width = 3.4 * len(token)
            out.append((x, y - 4, x + width, y + 2, token, 0, 0, 0))
            x += width + 3
        return out

    medium = ("Telephone: 1 877 526-1526 Toll Free within British Columbia "
              "Mailing Address: PO Box 9431 Stn Prov Govt Victoria BC V8W 9V3.")
    assert 120 <= len(medium) < 170

    scanned = FlatPdfChannel(ocr=True, prose_ok=True)
    scanned.scanned = True
    vector = FlatPdfChannel(prose_ok=True)
    assert scanned._is_paragraph_rule(slot, words(medium))
    assert not vector._is_paragraph_rule(slot, words(medium))

    longer = medium + (" Location: 200 940 Blanshard Street Victoria BC "
                       "V8W 3E6 and online at www.bcregistryservices.gov.bc.ca "
                       "during regular business hours.")
    assert len(longer) >= 170
    assert vector._is_paragraph_rule(slot, words(longer))


# ---------------------------------------------------------------------------
# Caption interleaving (DESIGN.md §10.71)
#
# Caption words were grouped into a band by vertical midpoint and then ordered
# by x ALONE. On one printed line that is reading order; on two - which a
# stacked table header guarantees - it interleaved them. The CBT budget grid
# read "descriptions by of Start your Date proposed End".
#
# A word is (x0, y0, x1, y1, text): two rows, deliberately interleaved in x so
# that x-order and reading order disagree.
# ---------------------------------------------------------------------------

def _word(x0, top, text, w=34.0, h=8.0):
    return (x0, top, x0 + w, top + h, text)


INTERLEAVED_BANDS = [
    # the CBT grid's own header, in miniature
    ([_word(0, 10, "Provide"), _word(60, 10, "brief"),
      _word(20, 22, "Activity"), _word(80, 22, "Overseen")],
     "Provide brief Activity Overseen"),
    # a two-line question above a cell
    ([_word(0, 10, "Start"), _word(70, 10, "Date"),
      _word(30, 22, "End"), _word(110, 22, "Date")],
     "Start Date End Date"),
    # three rows
    ([_word(50, 10, "Total"),
      _word(0, 22, "amount"), _word(90, 22, "requested"),
      _word(40, 34, "from"), _word(120, 34, "Trust")],
     "Total amount requested from Trust"),
]


@pytest.mark.parametrize("band,expected", INTERLEAVED_BANDS)
def test_a_caption_spanning_two_rows_reads_in_reading_order(band, expected):
    """Row by row, then across - not x across the whole band."""
    assert FlatPdfChannel._join(band, reverse=False) == expected


@pytest.mark.parametrize("band,expected", INTERLEAVED_BANDS)
def test_the_old_x_only_ordering_really_did_scramble_these(band, expected):
    """The fixture is only worth anything if it reproduces the defect."""
    from forma.channels.flat import _join_by_x
    assert _join_by_x(band, reverse=False) != expected


@pytest.mark.parametrize("band,expected", [
    ([_word(0, 10, "Name"), _word(40, 10, "of"), _word(60, 10, "applicant")],
     "Name of applicant"),
    ([_word(0, 10, "Postal"), _word(44, 10, "code")], "Postal code"),
])
def test_a_single_row_caption_is_unchanged_by_row_grouping(band, expected):
    """The blast radius is multi-row captions and nothing else."""
    from forma.channels.flat import _join_by_x
    assert FlatPdfChannel._join(band, reverse=False) == expected
    assert _join_by_x(band, reverse=False) == expected


def test_three_cells_sharing_one_caption_are_not_deleted_as_a_banner():
    """A banner spans the page; a column of cells sharing a question does not.

    Reading captions in reading order made three cells of one CRA T2 schedule
    row share the caption they always shared, and the banner rule deleted all
    three real boxes - the scramble had been hiding the collision behind three
    different wrong names.
    """
    pdf = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / "t2-fill.pdf"
    if not pdf.exists():
        pytest.skip("corpus not present")
    doc = pymupdf.open(str(pdf))
    try:
        for page in doc:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
        stripped = pdf.parent.parent / "home" / "t2-banner-check.pdf"
        stripped.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(stripped))
    finally:
        doc.close()
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(stripped))
    try:
        spec = ch.resolve()
        row = [f for f in spec.fields
               if ch._slots[f.key]["page"] == 6
               and 110 <= ch._slots[f.key]["baseline"] <= 140]
        assert len(row) >= 3, "the schedule row was deleted as a banner"
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# A blank's width is a constraint, and it is now stated up front
# (DESIGN.md §10.72). The channel always KNEW it - it refuses at write time
# with "31 characters do not fit this 33pt blank even at 5.5pt" - but said
# nothing beforehand, so a person was asked an open question and only told
# afterwards.
# ---------------------------------------------------------------------------

def test_a_narrow_blank_says_how_much_fits_before_the_question(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    P = pymupdf.Point
    page.insert_text((60, 100), "Code:", fontsize=11)
    page.draw_line(P(100, 102), P(150, 102))        # a narrow blank
    page.insert_text((60, 140), "Description:", fontsize=11)
    page.draw_line(P(140, 142), P(540, 142))        # a wide one
    out = tmp_path / "widths.pdf"
    doc.save(str(out))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(out))
    try:
        fields = {f.label: f for f in ch.resolve().fields}
        narrow = next(f for k, f in fields.items() if "Code" in k)
        wide = next(f for k, f in fields.items() if "Description" in k)
        assert narrow.max_length > 0
        assert narrow.max_length < wide.max_length or wide.max_length == 0
        # it is an estimate from the blank, not an authored /MaxLen
        assert narrow.meta.get("width_limit") is True
    finally:
        ch.close()


def test_a_value_too_wide_for_the_blank_is_refused_not_clipped(tmp_path):
    """The limit is advisory to the interview; the write still guards."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 100), "Code:", fontsize=11)
    page.draw_line(pymupdf.Point(100, 102), pymupdf.Point(150, 102))
    out = tmp_path / "narrow.pdf"
    doc.save(str(out))
    doc.close()

    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(out))
    try:
        key = next(f.key for f in ch.resolve().fields)
        r = ch.set_field(key, "a value far too long for a fifty point blank")
        assert not r.ok
        assert "do not fit" in r.error
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# The PDF reference's independence (DESIGN.md §10.79). The web reference was
# wrong three times because its denominator moved with the reader; the PDF
# one had never been asked the question.
# ---------------------------------------------------------------------------

def _selftwin():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from selftwin_check import duplicate_boxes
    from twin_check import author_boxes
    return duplicate_boxes, author_boxes


def _widget_pdf(path, rects):
    """A PDF whose author drew a text widget at each of these rects."""
    doc = pymupdf.open()
    page = doc.new_page()
    for i, (x0, y0, x1, y1) in enumerate(rects):
        w = pymupdf.Widget()
        w.field_name = f"f{i}"
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect = pymupdf.Rect(x0, y0, x1, y1)
        page.add_widget(w)
    doc.save(str(path))
    doc.close()
    return path


def test_the_reference_sees_an_author_box_drawn_twice(tmp_path):
    """Doubling the widgets must be visible, not silently doubled recall."""
    duplicate_boxes, author_boxes = _selftwin()
    singles = [(60, 100, 300, 114), (60, 140, 300, 154), (60, 180, 300, 194)]
    one = _widget_pdf(tmp_path / "one.pdf", singles)
    two = _widget_pdf(tmp_path / "two.pdf", singles + singles)

    assert duplicate_boxes(author_boxes(one)) == 0
    doubled = author_boxes(two)
    assert len(doubled) == 2 * len(singles)
    assert duplicate_boxes(doubled) == len(singles), (
        "the reference did not notice the author boxes drawn twice")


def test_distinct_author_boxes_are_not_called_duplicates(tmp_path):
    """A guard that fires on honest input is worse than no guard."""
    duplicate_boxes, author_boxes = _selftwin()
    pdf = _widget_pdf(tmp_path / "distinct.pdf",
                      [(60, 100, 300, 114), (320, 100, 560, 114),
                       (60, 140, 300, 154)])
    assert duplicate_boxes(author_boxes(pdf)) == 0


@pytest.mark.parametrize("blank_pages,expected", [
    ([0, 1], 0),        # the reader found something on both pages
    ([0], 2),           # page 1 read as empty: its two boxes fall off
    ([], 3),            # nothing read at all: the denominator empties
])
def test_boxes_on_a_page_the_reader_failed_fall_out_of_the_denominator(
        blank_pages, expected):
    """The coupling itself, counted - not asserted from source text.

    The reference keeps only pages where BOTH sides found something, so a
    page Forma reads badly shrinks the denominator to fit the reader. 19 of
    2,991 boxes across the real corpus.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from selftwin_check import dropped_by_reader
    boxes = [{"page": 0, "x0": 0, "x1": 9, "y": 10},
             {"page": 1, "x0": 0, "x1": 9, "y": 10},
             {"page": 1, "x0": 0, "x1": 9, "y": 40}]
    blanks = [{"page": p, "x0": 0, "x1": 9, "y": 10} for p in blank_pages]
    assert dropped_by_reader(boxes, blanks) == expected


# ---------------------------------------------------------------------------
# The scan ruler's denominator is a committed constant (DESIGN.md §10.81).
# The failure mode this repo has already produced once is a sample that looks
# authoritative forever: the web ruler's first frozen constant was a
# transient, and nothing would have challenged it.
# ---------------------------------------------------------------------------

def _scan_baseline():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    import scanauthor_baseline
    return scanauthor_baseline


def test_two_consecutive_freezes_are_byte_identical(tmp_path):
    """A constant that is not reproducible is a flake wearing a constant's hat."""
    mod = _scan_baseline()
    if not list((Path(mod.__file__).parent / "pdf").glob("*.pdf")):
        pytest.skip("corpus not present")
    first = {p.stem: mod.settled(p)
             for p in sorted((Path(mod.__file__).parent / "pdf").glob("*.pdf"))[:6]}
    second = {p.stem: mod.settled(p)
              for p in sorted((Path(mod.__file__).parent / "pdf").glob("*.pdf"))[:6]}
    import json
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_the_scan_baseline_imports_nothing_from_the_reader():
    """Checked by parsing the module, not by grepping its prose.

    `twin_check` pulls in FlatPdfChannel at import time, so importing
    author_boxes from there would load the reader to count the reader.
    """
    import ast
    src = (Path(__file__).resolve().parent.parent / "corpus"
           / "scanauthor_baseline.py").read_text()
    imported = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not any(m.startswith("forma") for m in imported), imported
    assert "twin_check" not in imported, imported


def test_the_frozen_page_set_matches_the_check_it_anchors():
    """PAGES is duplicated; if the two drift the constant measures nothing."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    import scanauthor_baseline
    import scanauthor_check
    assert scanauthor_baseline.PAGES == scanauthor_check.PAGES


def test_a_count_that_never_settles_is_refused(monkeypatch):
    """The settle rule must REFUSE, not quietly freeze a moving number."""
    mod = _scan_baseline()
    seq = iter([10, 11, 12, 13, 14, 15])
    monkeypatch.setattr(mod, "_count", lambda _p: next(seq))
    with pytest.raises(RuntimeError, match="never settled"):
        mod.settled(Path("anything.pdf"))


# ---------------------------------------------------------------------------
# A stale baseline passes every audit while measuring the wrong thing
# (DESIGN.md §10.83). The frozen constants and the corpus must be checked
# against each other, in the suite, on every run.
# ---------------------------------------------------------------------------

def test_the_scan_baseline_still_matches_the_corpus():
    """Recount every PDF and compare to the frozen constant (2.8s).

    Not a digest here: the count itself is cheap, so the strongest available
    check is the real one. Fails if a corpus PDF is added, removed, or
    changed in a way that moves an author box.
    """
    mod = _scan_baseline()
    pdfs = sorted((Path(mod.__file__).parent / "pdf").glob("*.pdf"))
    if not pdfs:
        pytest.skip("corpus not present")
    frozen = mod.load()
    assert frozen, "no frozen scan denominator: run scanauthor_baseline.py --freeze"
    today = {p.stem: mod.settled(p) for p in pdfs}
    today = {k: v for k, v in today.items() if v >= 5}
    drifted = {k: (frozen.get(k), v) for k, v in today.items()
               if frozen.get(k) != v}
    vanished = {k: v for k, v in frozen.items() if k not in today}
    assert not drifted, f"frozen scan denominator is STALE: {drifted}"
    assert not vanished, f"frozen forms no longer in the corpus: {vanished}"


def test_the_scan_baseline_knows_which_corpus_it_came_from():
    """The digest catches a changed PDF even if its box count is unmoved."""
    mod = _scan_baseline()
    if not list((Path(mod.__file__).parent / "pdf").glob("*.pdf")):
        pytest.skip("corpus not present")
    stored = mod.load_digest()
    assert stored, "the frozen scan denominator carries no corpus digest"
    assert stored == mod.corpus_digest(), (
        "the corpus has changed since the scan denominator was frozen - "
        "re-run corpus/scanauthor_baseline.py --freeze")


def test_the_web_baseline_still_matches_its_snapshots():
    """Twelve pages in a browser is minutes, so the INPUTS are checked.

    If a snapshot changes and the constant does not, every audit keeps
    reading `clean` while scoring against the wrong denominator.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    import webtwin_baseline
    if not list((Path(webtwin_baseline.__file__).parent / "web").glob("*.html")):
        pytest.skip("corpus not present")
    stored = webtwin_baseline.load_digest()
    assert stored, "the frozen web denominator carries no corpus digest"
    assert stored == webtwin_baseline.corpus_digest(), (
        "a stored snapshot has changed since the web denominator was frozen "
        "- re-run corpus/webtwin_baseline.py --freeze")


def test_a_changed_corpus_file_is_actually_detected(tmp_path, monkeypatch):
    """The guard must fire, not merely exist."""
    mod = _scan_baseline()
    src = sorted((Path(mod.__file__).parent / "pdf").glob("*.pdf"))
    if not src:
        pytest.skip("corpus not present")
    monkeypatch.setattr(mod, "PDFS", tmp_path)
    (tmp_path / "a.pdf").write_bytes(b"one")
    before = mod.corpus_digest()
    (tmp_path / "a.pdf").write_bytes(b"two")
    assert mod.corpus_digest() != before
    (tmp_path / "b.pdf").write_bytes(b"three")
    assert set(mod.corpus_digest()) == {"a.pdf", "b.pdf"}


# ---------------------------------------------------------------------------
# The flat channel's rules as a named, measured set (DESIGN.md §10.84).
# Every blank-detection decision is a Rule in flat_rules; the ablation harness
# switches each off in turn on the REAL-FORM corpus and attributes the
# difference to it. These tests fail when any rule's contribution regresses.
# ---------------------------------------------------------------------------

def _ablation():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    import ablation_check
    return ablation_check


def test_every_rule_has_a_measured_contribution():
    """An unmeasured rule is exactly what this set exists to prevent."""
    from forma.channels import flat_rules
    frozen = _ablation().load()
    if not frozen:
        pytest.skip("no frozen ablation table in this checkout")
    assert set(frozen["rules"]) == set(flat_rules.RULES), (
        "rules and frozen measurements disagree - re-run "
        "corpus/ablation_check.py --freeze")


def test_no_rule_has_regressed_on_the_real_form_corpus():
    """Re-ablate the three labelled real twins and compare with the freeze.

    Every rule switched off in turn, in parallel. Fails if any rule now
    accounts for fewer real author boxes or more phantoms than it did.
    """
    abl = _ablation()
    frozen = abl.load()
    if not frozen:
        pytest.skip("no frozen ablation table in this checkout")
    now = abl.ablate(footprint=False)
    bad = abl.regressions(frozen, now)
    assert not bad, "rule contributions regressed:\n  " + "\n  ".join(bad)


def test_a_regressed_rule_is_actually_caught():
    """The comparison must fire, not merely exist."""
    abl = _ablation()
    frozen = {"base": {"matched": 10, "phantoms": 5},
              "rules": {"a": {"boxes": 3, "phantoms": -2},
                        "b": {"boxes": 0, "phantoms": -4}}}
    same = {"base": {"matched": 10, "phantoms": 5},
            "rules": {"a": {"boxes": 3, "phantoms": -2},
                      "b": {"boxes": 0, "phantoms": -4}}}
    assert abl.regressions(frozen, same) == []
    worse = {"base": {"matched": 9, "phantoms": 5},
             "rules": {"a": {"boxes": 1, "phantoms": -2},     # lost boxes
                       "b": {"boxes": 0, "phantoms": -1},     # lets phantoms in
                       "c": {"boxes": 0, "phantoms": 0}}}     # unmeasured
    found = abl.regressions(frozen, worse)
    assert any(r.startswith("ALL RULES") for r in found)
    assert any(r.startswith("a:") for r in found)
    assert any(r.startswith("b:") for r in found)
    assert any(r.startswith("c:") for r in found)
    better = {"base": {"matched": 12, "phantoms": 3},
              "rules": {"a": {"boxes": 5, "phantoms": -3},
                        "b": {"boxes": 1, "phantoms": -6}}}
    assert abl.regressions(frozen, better) == [], "improvement is not failure"


def test_the_ablation_was_measured_on_this_corpus():
    abl = _ablation()
    frozen = abl.load()
    if not frozen:
        pytest.skip("no frozen ablation table in this checkout")
    assert frozen.get("corpus") == abl.corpus_digest(), (
        "the real-form corpus changed since the ablation was frozen")


def test_an_unknown_rule_name_is_an_error_not_a_default():
    """A typo that read as "on" would make a rule impossible to ablate."""
    from forma.channels import flat_rules
    with pytest.raises(KeyError):
        flat_rules.on("margn")
    with pytest.raises(KeyError):
        with flat_rules.disabled("margn"):
            pass


def test_switching_a_rule_off_is_scoped_and_restored():
    from forma.channels import flat_rules
    assert flat_rules.on("margin")
    with flat_rules.disabled("margin", "banner"):
        assert not flat_rules.on("margin")
        assert not flat_rules.on("banner")
        assert flat_rules.on("occupied")
    assert flat_rules.on("margin") and flat_rules.on("banner")


# ---------------------------------------------------------------------------
# An instruction page is not a form page (DESIGN.md §10.86). Found end to end
# on a printed SSHRC grant application: Forma wrote "KRAS" three times into
# the header of a worked example and "S0071882" on a section rule, on pages
# the SSHRC author boxed nowhere.
# ---------------------------------------------------------------------------

_PROSE = ("Applications must be uploaded in PDF format to the secure site. "
          "If the deadline falls on a weekend or public holiday, the next "
          "working day applies. Personal information is used for program "
          "planning, evaluation, reviews, audits and statistics generation. ")


def _guide_then_form(path):
    """Page 1: instructions with one worked-example line. Page 2: a form."""
    doc = pymupdf.open()
    guide = doc.new_page()
    y = 60
    for _ in range(9):                                 # ~ 400 words of prose
        guide.insert_textbox(pymupdf.Rect(60, y, 550, y + 60), _PROSE, fontsize=9)
        y += 62
    guide.insert_text((60, 700), "Example:", fontsize=10)
    guide.draw_line(pymupdf.Point(120, 702), pymupdf.Point(400, 702))
    form = doc.new_page()
    for i in range(12):
        yy = 90 + i * 45
        form.insert_text((60, yy), f"Item {i + 1}:", fontsize=10)
        form.draw_line(pymupdf.Point(130, yy + 2), pymupdf.Point(540, yy + 2))
    doc.save(str(path))
    doc.close()
    return path


def test_a_worked_example_in_the_instructions_is_not_a_blank(tmp_path):
    from forma.channels import flat_rules
    pdf = _guide_then_form(tmp_path / "guide_and_form.pdf")
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(pdf))
    try:
        pages = [f.page for f in ch.resolve().fields]
        assert 0 not in pages, "a value would be written into the instructions"
        assert pages.count(1) == 12, "the form page must be untouched"
    finally:
        ch.close()
    # and it is THIS rule doing it, not a neighbour
    with flat_rules.disabled("instruction-page"):
        ch = FlatPdfChannel(prose_ok=True)
        ch.open(str(pdf))
        try:
            assert 0 in [f.page for f in ch.resolve().fields]
        finally:
            ch.close()


def test_a_document_with_no_form_page_is_left_alone(tmp_path):
    """No page dense enough to calibrate against means no judgement at all."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(60, 60, 550, 500), _PROSE * 4, fontsize=9)
    page.insert_text((60, 600), "Name:", fontsize=10)
    page.draw_line(pymupdf.Point(100, 602), pymupdf.Point(400, 602))
    out = tmp_path / "one_page.pdf"
    doc.save(str(out))
    doc.close()
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(out))
    try:
        assert len(ch.resolve().fields) == 1
    finally:
        ch.close()


def test_the_printed_sshrc_application_writes_nothing_on_its_instructions():
    """The corpus case the fixture above stands in for."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from twin_check import author_boxes
    src = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / "sshrc-institutional-grant.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    boxed = {b["page"] for b in author_boxes(src)}
    doc = pymupdf.open(str(src))
    for page in doc:
        for w in list(page.widgets() or []):
            page.delete_widget(w)
    printed = src.parent.parent / "home" / "sshrc-printed-check.pdf"
    printed.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(printed))
    doc.close()
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(printed))
    try:
        stray = [f.key for f in ch.resolve().fields
                 if f.kind is not FieldKind.CHECKBOX and f.page not in boxed]
        assert not stray, f"blanks offered on pages SSHRC boxed nowhere: {stray[:5]}"
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# Captions-only rows (DESIGN.md §10.91): one printed rule, several captions,
# no divider between them - and the form's author boxed each caption's cell.
# Measured on the clean printed copies: 211 author cells lost this way across
# 24 forms. OPEN; pinned so it fails loudly once fixed.
# ---------------------------------------------------------------------------

def _amalgamation_names_row():
    """bc-com-amalgamation page 3, the row at y459: LAST NAME | FIRST NAME |
    MIDDLE NAME, one printed rule, no divider, three author boxes. Read from
    the printed copy (widgets removed), exactly as the clean flat read sees it.

    A synthetic fixture was tried first and read as NO blank at all: a single
    all-caps caption on an otherwise quiet page is taken for a heading, while
    the real form shouts throughout. The real row is pinned instead."""
    src = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / "bc-com-amalgamation.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    doc = pymupdf.open(str(src))
    for page in doc:
        for w in list(page.widgets() or []):
            page.delete_widget(w)
    printed = src.parent.parent / "home" / "amalgamation-printed-row.pdf"
    printed.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(printed))
    doc.close()
    ch = FlatPdfChannel(prose_ok=True)
    ch.open(str(printed))
    try:
        return [f for f in ch.resolve().fields
                if f.page == 2 and abs(f.meta["baseline"] - 459) < 6
                and f.kind is not FieldKind.CHECKBOX]
    finally:
        ch.close()


def test_a_captions_only_row_is_offered_as_one_blank_per_caption():
    """Was a strict expected-failure (§10.91) until the caption split landed
    (§10.92). Tightened when it came off: three slots, each on its own
    author cell, each carrying its own caption and no other."""
    row = sorted(_amalgamation_names_row(), key=lambda f: f.meta["rect"][0])
    assert len(row) == 3, [(f.meta["rect"], f.label) for f in row]
    assert [f.label.upper() for f in row] == ["LAST NAME", "FIRST NAME",
                                              "MIDDLE NAME"]
    # each slot sits on its own author cell: x42-271, 274-424, 429-582
    for f, (a, b) in zip(row, [(42, 271), (274, 424), (429, 582)]):
        x0, _y0, x1, _y1 = f.meta["rect"]
        assert min(x1, b) - max(x0, a) > 0.8 * (b - a), (f.meta["rect"], a, b)


def test_without_the_caption_split_the_row_is_one_blank_again():
    """The removal proof, kept in the suite: switch the rule off and the
    row reverts to the single slot carrying all three captions."""
    from forma.channels import flat_rules
    with flat_rules.disabled("caption-split"):
        row = _amalgamation_names_row()
    assert len(row) == 1, [(f.meta["rect"], f.label) for f in row]
    label = row[0].label.upper()
    assert "LAST" in label and "MIDDLE" in label


# ---------------------------------------------------------------------------
# Tall cells (DESIGN.md §10.95): captions near the lid, 32-45 pt above the
# floor, beyond the band the split reads first. A FALLBACK band, tried only
# when the usual band yields no split.
# ---------------------------------------------------------------------------

def _coop_tall_row(off: bool):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    src = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / "bc-coop-incorporation.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] == 1 and 380 <= b["y"] <= 400]
    doc = pymupdf.open(str(src))
    for page in doc:
        for w in list(page.widgets() or []):
            page.delete_widget(w)
    printed = src.parent.parent / "home" / "coop-printed-tall.pdf"
    printed.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(printed))
    doc.close()
    with (flat_rules.disabled("tall-caption-band") if off else flat_rules.disabled()):
        ch = FlatPdfChannel(prose_ok=True)
        ch.open(str(printed))
        try:
            row = [f for f in ch.resolve().fields
                   if f.page == 1 and 380 <= f.meta["baseline"] <= 400
                   and f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()
    geo = [{"page": 1, "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
            "y": f.meta["baseline"]} for f in row]
    return row, pair(boxes, geo)[0], len(boxes)


def test_a_tall_cells_row_splits_at_captions_near_its_lid():
    """bc-coop-incorporation page 2, y390: captions 35 pt above the floor.
    One slot matched 1 of the author's 3 cells; split, it matches 3 of 3."""
    row, matched, total = _coop_tall_row(off=False)
    assert len(row) == 3 and matched == total == 3, \
        [(f.meta["rect"], f.label) for f in row]


def test_without_the_fallback_the_tall_row_is_one_slot():
    row, matched, _total = _coop_tall_row(off=True)
    assert len(row) == 1 and matched == 1


# ---------------------------------------------------------------------------
# Downstream drops (DESIGN.md §10.96): the nine rows §10.95 left, each traced
# to the stage that lost it. Each case is pinned both ways - the rule on
# recovers the author's cells, the rule off loses them again.
# ---------------------------------------------------------------------------

def _row_match(form: str, page: int, y: float, off: tuple[str, ...] = (),
               near: float = 6.0):
    """The author's cells on one row of a real form, and how many of them the
    printed copy (widgets removed) offers a slot for."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    src = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / f"{form}.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] == page and abs(b["y"] - y) < 6]
    doc = pymupdf.open(str(src))
    for p in doc:
        for w in list(p.widgets() or []):
            p.delete_widget(w)
    printed = src.parent.parent / "home" / f"{form}-printed-96.pdf"
    printed.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(printed))
    doc.close()
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True)
        ch.open(str(printed))
        try:
            row = [f for f in ch.resolve().fields
                   if f.page == page and abs(f.meta["baseline"] - y) < near
                   and f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()
    geo = [{"page": page, "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
            "y": f.meta["baseline"]} for f in row]
    return row, pair(boxes, geo)[0], len(boxes)


# Group B: a captioned cell with no rule of its own. "City | Province |
# Postal code" ruled as two lines; the second line's stretch ran on under
# "Postal code" and the third cell was never offered.
_UNRULED = [("rc1-fill", 7, 318.5), ("t1044-fill", 0, 327.5)]


@pytest.mark.parametrize("form,page,y", _UNRULED)
def test_a_stretch_stops_at_an_unruled_cells_caption(form, page, y):
    row, matched, total = _row_match(form, page, y)
    assert total >= 3 and matched == total, [(f.meta["rect"], f.label) for f in row]


@pytest.mark.parametrize("form,page,y", _UNRULED)
def test_without_the_caption_stop_the_unruled_cell_is_lost(form, page, y):
    _row, matched, total = _row_match(form, page, y, off=("caption-stops-stretch",))
    assert total >= 3 and matched == total - 1


# Group A, three rows: one caption row over a table of rows. The rule under
# the caption-split rule inherited nothing and was one full-width slot.
_STACKED = [("bc-com-director-change", 0, 447.4), ("bc-com-director-change", 0, 531.2),
            ("bc-soc-director-change", 1, 98.2)]


@pytest.mark.parametrize("form,page,y", _STACKED)
def test_a_row_under_a_caption_split_row_takes_its_cuts(form, page, y):
    row, matched, total = _row_match(form, page, y)
    assert total == 3 and matched == 3, [(f.meta["rect"], f.label) for f in row]


@pytest.mark.parametrize("form,page,y", _STACKED)
def test_without_stacked_cuts_the_row_is_one_slot(form, page, y):
    row, matched, _total = _row_match(form, page, y, off=("stacked-row-cuts",))
    assert matched == 1


# Group A, the fourth: two abutting cells captioned in capitals on a page
# that captions in mixed case were thrown away as section headings.
def test_capitalised_captions_over_abutting_cells_are_not_headings():
    row, matched, total = _row_match("bc-soc-amalgamation", 1, 736.5)
    assert total == 2 and matched == 2, [(f.meta["rect"], f.label) for f in row]


def test_without_the_exemption_the_capitalised_cells_are_headings():
    _row, matched, total = _row_match("bc-soc-amalgamation", 1, 736.5,
                                      off=("split-caption-not-heading",))
    assert total == 2 and matched == 0


# ---------------------------------------------------------------------------
# The scan residual (DESIGN.md §10.97): its largest cluster is one printed row
# on seven BC Societies forms - "Contact Person ____ Telephone ____", ONE rule
# with both captions standing on it. Pinned on the printed copy and on the
# 200 dpi scan, both ways.
# ---------------------------------------------------------------------------

def _scan_row_match(form: str, variant: str, page: int, y: float,
                    off: tuple[str, ...] = ()):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    root = Path(__file__).resolve().parent.parent / "corpus"
    src, scan = root / "pdf" / f"{form}.pdf", root / "mutation" / f"{form}-{variant}.pdf"
    if not (src.exists() and scan.exists()):
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] == page and abs(b["y"] - y) < 6]
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True, ocr=True)
        ch.open(str(scan))
        try:
            row = [f for f in ch.resolve().fields
                   if f.page == page and abs(f.meta["baseline"] - y) < 12
                   and f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()
    geo = [{"page": page, "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
            "y": f.meta["baseline"]} for f in row]
    return row, pair(boxes, geo)[0], len(boxes)


def test_a_caption_standing_mid_rule_starts_its_own_cell():
    row, matched, total = _row_match("bc-society-incorporation", 1, 680.1, near=12)
    assert total == 2 and matched == 2, [(f.meta["rect"], f.label) for f in row]
    tel = max(row, key=lambda f: f.meta["rect"][0])
    assert tel.label == "Telephone"


def test_without_the_inline_split_the_telephone_cell_is_lost():
    _row, matched, total = _row_match("bc-society-incorporation", 1, 680.1,
                                      off=("inline-caption-split",), near=12)
    assert total == 2 and matched == 1


def test_the_inline_split_holds_on_the_200_dpi_scan():
    row, matched, total = _scan_row_match("bc-society-incorporation", "scan-200", 1, 680.1)
    assert total == 2 and matched == 2, [(f.meta["rect"], f.label) for f in row]


def test_without_the_inline_split_the_scan_loses_the_telephone_cell():
    _row, matched, _total = _scan_row_match("bc-society-incorporation", "scan-200",
                                            1, 680.1, off=("inline-caption-split",))
    assert matched == 1


def test_a_budget_tables_section_heading_is_still_a_heading():
    """nanaimo-culture-project-grant p17, y457: "PRODUCTION EXPENSES" over
    abutting cells 72-424 | 425-540. Only the first is captioned, so it is a
    heading and not a row of cells - the §10.96 exemption offered it."""
    row, _matched, _total = _row_match("nanaimo-culture-project-grant", 16, 457.5)
    assert not [f for f in row if "EXPENSES" in f.label.upper()], \
        [(f.meta["rect"], f.label) for f in row]


# ---------------------------------------------------------------------------
# DESIGN.md §10.98: the scan residual's traced rows.
# ---------------------------------------------------------------------------

def test_a_heading_over_a_caption_row_does_not_block_its_split():
    """bc-coop-incorporation p2 y631 at 200 dpi: "COMPLETING PARTY STATEMENT"
    sits 29.5 pt up and FIRST | MIDDLE | LAST NAME 18.7 pt, in one band, and
    the one-line test refused the row. Split on the nearest line."""
    row, matched, total = _scan_row_match("bc-coop-incorporation", "scan-200", 1, 630.7)
    assert total == 3 and matched == 3, [(f.meta["rect"], f.label) for f in row]


def test_without_the_nearest_line_the_heading_blocks_the_split():
    _row, matched, total = _scan_row_match("bc-coop-incorporation", "scan-200", 1, 630.7,
                                           off=("nearest-caption-line",))
    assert total == 3 and matched == 1


def _t2200_table(variant: str, off: tuple[str, ...] = ()):
    """t2200-fill p2: a three-row table (Amount | Type of expense) whose rows
    the vector page draws as two lines 3 pt apart. On a scan the gap is gone:
    one rule per row, and only the first row has captions to split at."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    root = Path(__file__).resolve().parent.parent / "corpus"
    src, scan = root / "pdf" / "t2200-fill.pdf", root / "mutation" / f"t2200-fill-{variant}.pdf"
    if not (src.exists() and scan.exists()):
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] == 1 and 255 < b["y"] < 300]
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True, ocr=True)
        ch.open(str(scan))
        try:
            row = [f for f in ch.resolve().fields
                   if f.page == 1 and 250 < f.meta["baseline"] < 305
                   and f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()
    geo = [{"page": 1, "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
            "y": f.meta["baseline"]} for f in row]
    return pair(boxes, geo)[0], len(boxes)


def test_table_rows_on_a_scan_take_the_caption_rows_cut():
    matched, total = _t2200_table("scan-200")
    assert total == 6 and matched == 6


def test_without_scan_tolerance_a_table_row_stays_whole():
    matched, total = _t2200_table("scan-200", off=("stacked-row-scan-tolerance",))
    assert total == 6 and matched == 5


def _t2200_at_300(off: tuple[str, ...] = ()):
    """The same table on the scan reference's 300 dpi render, where the OCR
    reads the "$" beside every row as "Bo" and the banner rule took the rows
    for a heading band."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    scan = Path(__file__).resolve().parent.parent / "corpus" / "scans" / "t2200-fill-scan-300.pdf"
    if not scan.exists():
        pytest.skip("scan reference render not present (run corpus/scanauthor_check.py)")
    from scan_harness import slots
    with flat_rules.disabled(*off):
        found = [s for s in slots(scan, ocr=True, dpi=300)
                 if s["page"] == 1 and 272 < s["y"] < 298 and s["kind"] != "checkbox"]
    return found


def test_table_rows_cut_from_their_caption_row_are_not_a_banner():
    assert len(_t2200_at_300()) == 4


def test_without_the_exemption_the_banner_rule_deletes_the_rows():
    assert _t2200_at_300(off=("stacked-not-banner",)) == []


# ---------------------------------------------------------------------------
# DESIGN.md §10.99: the T1044's totals column on the 200 dpi scan - five amount
# boxes, three causes, each pinned both ways.
# ---------------------------------------------------------------------------

def _t1044_totals(cells, off: tuple[str, ...] = ()):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from forma.channels import flat_rules
    from twin_check import author_boxes, pair
    root = Path(__file__).resolve().parent.parent / "corpus"
    src, scan = root / "pdf" / "t1044-fill.pdf", root / "mutation" / "t1044-fill-scan-200.pdf"
    if not (src.exists() and scan.exists()):
        pytest.skip("corpus not present")
    boxes = [b for b in author_boxes(src) if b["page"] < 2]
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True, ocr=True)
        ch.open(str(scan))
        try:
            found = [f for f in ch.resolve().fields if f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()
    geo = [{"page": f.page, "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
            "y": f.meta["baseline"]} for f in found]
    _hit, missed, _extra = pair(boxes, geo)
    lost = {(b["page"], round(b["x0"]), round(b["y"])) for b in missed}
    return [c for c in cells if c not in lost]


_RULE_INK = [(0, 411, 591)]                 # "—_—" joined the leader: a "sentence"
_LEADER_ROWS = [(0, 411, 390), (1, 510, 57)]  # took the Part heading as label
_DOUBLE = [(0, 510, 495), (0, 510, 741)]    # a double underline read as text


def test_the_t1044_totals_column_is_offered_on_the_200_dpi_scan():
    cells = _RULE_INK + _LEADER_ROWS + _DOUBLE
    assert _t1044_totals(cells) == cells


def test_without_the_rule_ink_filter_the_leader_row_is_prose_again():
    assert _t1044_totals(_RULE_INK, off=("rule-ink-token",)) == []


def test_without_the_leader_exemption_the_rows_are_dividers_again():
    assert _t1044_totals(_LEADER_ROWS, off=("leader-not-divider",)) == []


def test_without_the_double_rule_test_the_totals_are_text_rows_again():
    assert _t1044_totals(_DOUBLE, off=("double-rule-not-text",)) == []


# DESIGN.md §10.101: found by running the unseen-form lane's scanned rung on a
# held-out 200 dpi copy of bc-society-incorporation. OCR returned "SOCIETY'S"
# as a box 29 pt tall; the in-cell caption branch took its bottom as the
# baseline, and the society's name was written 9 pt UNDER the rule - across
# the next row's "PRIMARY EMAIL ADDRESS" - and still passed read-back.

def _society_name_slot(off: tuple[str, ...] = ()):
    from forma.channels import flat_rules
    scan = (Path(__file__).resolve().parent.parent / "corpus" / "mutation"
            / "bc-society-incorporation-scan-200.pdf")
    if not scan.exists():
        pytest.skip("corpus not present")
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True, ocr=True)
        ch.open(str(scan))
        try:
            spec = ch.resolve()
            f = next(f for f in spec.fields if f.key == "society_s")
            return f.meta["rect"][3], ch._slots["society_s"]["baseline"]
        finally:
            ch.close()


def test_a_value_after_an_in_cell_caption_sits_above_the_cells_floor():
    floor, baseline = _society_name_slot()
    assert baseline <= floor + 0.5, (floor, baseline)


def test_without_the_cap_the_tall_ocr_box_puts_it_under_the_rule():
    floor, baseline = _society_name_slot(off=("baseline-above-floor",))
    assert baseline > floor + 5, (floor, baseline)


def _amalgamation_150_row(off: tuple[str, ...] = ()):
    """bc-soc-amalgamation p2 at 150 dpi: three cells side by side, all given
    the one garbled OCR caption "aMo". Once the floor cap placed them on
    their rule, their baselines fell within 15 pt and the banner rule - which
    never checked that its rules were STACKED - deleted all three."""
    from forma.channels import flat_rules
    scan = (Path(__file__).resolve().parent.parent / "corpus" / "mutation"
            / "bc-soc-amalgamation-scan-150.pdf")
    if not scan.exists():
        pytest.skip("corpus not present")
    with flat_rules.disabled(*off):
        ch = FlatPdfChannel(prose_ok=True, ocr=True)
        ch.open(str(scan))
        try:
            return [f for f in ch.resolve().fields
                    if f.page == 1 and 190 < f.meta["baseline"] < 225
                    and f.kind is not FieldKind.CHECKBOX]
        finally:
            ch.close()


def test_cells_side_by_side_sharing_a_caption_are_not_a_banner():
    assert len(_amalgamation_150_row()) == 3


def test_without_the_stacking_test_the_banner_rule_deletes_the_row():
    assert _amalgamation_150_row(off=("banner-needs-stacking",)) == []
