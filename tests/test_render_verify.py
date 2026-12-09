"""Verification by render inspection - the scan rung's only honest check.

DESIGN 10.1 promises that the scan rung verifies by looking at the finished
page. There is no field dictionary to read and no text layer to re-extract: the
answer exists only as marks on an image, so the check has to be the one a person
would make.

The point of these tests is not that verification passes on a good fill - that
is easy and proves nothing. It is that verification FAILS on each way a fill can
go wrong, so it is not a rubber stamp.
"""
import shutil

import numpy as np
import pymupdf
import pytest

from forma.channels.flat import FlatPdfChannel

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None,
                                reason="Tesseract is not installed")


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    """A ruled form rasterised onto a grey background - a scan, not a render."""
    d = tmp_path_factory.mktemp("rv")
    doc = pymupdf.open(); page = doc.new_page()
    y = 120
    for caption in ("Name:", "Address:", "Phone:"):
        page.insert_text((60, y), caption, fontsize=12)
        page.draw_line(pymupdf.Point(150, y + 2), pymupdf.Point(520, y + 2))
        y += 45
    doc.save(str(d / "v.pdf")); doc.close()

    src = pymupdf.open(str(d / "v.pdf"))
    out = pymupdf.open()
    for pg in src:
        pix = pg.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width).copy()
        # Real scanner output is well off white; at only a few levels of grey
        # the white-on-grey case is indistinguishable from no mark at all.
        arr = np.clip(arr.astype(np.int16) - 55, 0, 255).astype(np.uint8)
        grey = pymupdf.Pixmap(pymupdf.csGRAY, arr.shape[1], arr.shape[0],
                              arr.tobytes(), False)
        out.new_page(width=pg.rect.width,
                     height=pg.rect.height).insert_image(pg.rect, pixmap=grey)
    out.save(str(d / "scan.pdf")); out.close()
    return d / "scan.pdf"


def _address_key(ch):
    return next(f.key for f in ch.resolve().fields
                if f.label.lower().startswith("address"))


def _inspect(scan, value="512 Baker Street", *, sabotage=None, **kw):
    ch = FlatPdfChannel(ocr=True, **kw)
    ch.open(str(scan))
    try:
        key = _address_key(ch)
        if sabotage == "offpage":
            ch._slots[key]["x"] = -500
        ch.set_field(key, value)
        return ch.inspect_render(key, value)
    finally:
        ch.close()


def test_a_good_fill_passes_both_checks(scan):
    r = _inspect(scan)
    assert r["changed"] and r["legible"] and r["ok"]
    assert r["similarity"] >= 0.8


def test_text_drawn_off_the_page_is_caught(scan):
    """Nothing changed inside the slot, so nothing was written there."""
    r = _inspect(scan, sabotage="offpage")
    assert r["changed"] is False and r["ok"] is False


def test_unreadably_small_text_is_caught(scan):
    """Ink alone is not success: a clerk has to be able to read it."""
    r = _inspect(scan, fontsize=1.0)
    assert r["legible"] is False and r["ok"] is False


def test_a_light_mark_still_counts_as_a_change(scan):
    """The change test measures ANY difference, not darkening.

    White text on a grey scan adds no dark ink at all, so a
    "did it get darker" test scores it zero and reports nothing was written -
    even though the page plainly changed. Legibility is left to the OCR check;
    these two questions are deliberately separate.
    """
    r = _inspect(scan, colour=(1.0, 1.0, 1.0))
    assert r["changed"] is True
    assert r["changed_pixels"] >= 12


def test_wrong_value_does_not_pass_as_right(scan):
    ch = FlatPdfChannel(ocr=True)
    ch.open(str(scan))
    try:
        key = _address_key(ch)
        ch.set_field(key, "512 Baker Street")
        r = ch.inspect_render(key, "totally different expected text")
        assert r["similarity"] < 0.6
        assert r["legible"] is False
    finally:
        ch.close()


def test_evidence_reaches_the_caller(lib, scan, tmp_path):
    """The ladder is only honest if the caller can see the proof."""
    from forma.core import Forma, MappingAnswers
    ch_probe = FlatPdfChannel(ocr=True); ch_probe.open(str(scan))
    key = _address_key(ch_probe); ch_probe.close()

    r = Forma(lib).run(str(scan), MappingAnswers({key: "512 Baker Street"}),
                       channel_kwargs={"ocr": True})
    ev = r.summary()["render_evidence"]
    assert key in ev
    assert ev[key]["ok"] is True
    assert "similarity" in ev[key] and "changed_pixels" in ev[key]
