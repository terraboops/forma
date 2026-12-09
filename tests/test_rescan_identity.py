"""End-to-end: a form filled from one scan is recognised in a different scan.

This is the whole justification for geometric identity. Two passes over the same
sheet of paper differ in tilt, noise and JPEG quality, so OCR names the blanks
differently and the detector finds different numbers of them. Nothing derived
from labels survives that; the layout does.
"""
import shutil
import sys
from pathlib import Path

import pytest

from forma import Library, fingerprint as fpmod, geometry
from forma.core import Forma, MappingAnswers

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
sys.path.insert(0, str(EXAMPLES))

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None,
                                reason="Tesseract is not installed")

ANSWERS = {"address": "512 Baker Street, Nelson BC",
           "home_phone": "250-555-0142",
           "alternate_phone": "250-555-0187"}


@pytest.fixture(scope="module")
def scans(tmp_path_factory):
    """One source form, scanned twice on different days, plus an unrelated one."""
    import pymupdf
    from make_scan_fixtures import degrade

    d = tmp_path_factory.mktemp("rescan")
    doc = pymupdf.open(); page = doc.new_page()
    y = 110
    for caption in ("Name:", "Address:", "Length of Residency:", "Home Phone:",
                    "Alternate Phone:", "Email Address:", "Occupation:",
                    "Employer:", "Years in role:", "References:"):
        page.insert_text((60, y), caption, fontsize=12)
        page.draw_line(pymupdf.Point(200, y + 2), pymupdf.Point(540, y + 2))
        y += 42
    doc.save(str(d / "src.pdf")); doc.close()

    other = pymupdf.open(); opage = other.new_page()
    opage.insert_text((60, 300), "Delegation topic:", fontsize=12)
    opage.draw_line(pymupdf.Point(200, 302), pymupdf.Point(400, 302))
    opage.insert_text((60, 420), "Meeting date:", fontsize=12)
    opage.draw_line(pymupdf.Point(200, 422), pymupdf.Point(400, 422))
    other.save(str(d / "other_src.pdf")); other.close()

    degrade(d / "src.pdf", d / "runA.pdf", skew_deg=0.8, noise_sigma=9.0,
            jpeg_quality=55, seed=7)
    degrade(d / "src.pdf", d / "runB.pdf", skew_deg=-0.6, noise_sigma=12.0,
            jpeg_quality=45, seed=23)
    degrade(d / "other_src.pdf", d / "other.pdf", skew_deg=0.5, noise_sigma=10.0,
            jpeg_quality=50, seed=31)
    return d


def _resolve(lib_path, pdf):
    f = Forma(Library(lib_path))
    spec, ch = f.resolve(str(pdf), ocr=True)
    ch.close()
    return f, spec


def test_the_two_scans_really_are_different(tmp_path, scans):
    """Guard the premise: if the fixtures were identical this proves nothing."""
    _, a = _resolve(tmp_path / "l1", scans / "runA.pdf")
    _, b = _resolve(tmp_path / "l2", scans / "runB.pdf")
    assert a.fingerprint != b.fingerprint          # detection differs
    labels_a = {f.label for f in a.fields}
    labels_b = {f.label for f in b.fields}
    assert labels_a != labels_b                     # OCR names them differently


def test_a_rescan_is_recognised_as_the_same_form(tmp_path, scans):
    home = tmp_path / "lib"
    Forma(Library(home)).run(str(scans / "runA.pdf"), MappingAnswers(ANSWERS),
                             channel_kwargs={"ocr": True})
    f2, spec2 = _resolve(home, scans / "runB.pdf")
    found, score = fpmod.match_memory(f2.lib, spec2)
    assert found is not None
    assert score >= 0.55


def test_a_rescan_autofills_with_no_answers_supplied(tmp_path, scans):
    """The payoff: fill it once from one scan, and the next scan needs nothing."""
    home = tmp_path / "lib2"
    Forma(Library(home)).run(str(scans / "runA.pdf"), MappingAnswers(ANSWERS),
                             channel_kwargs={"ocr": True})
    r = Forma(Library(home)).run(str(scans / "runB.pdf"), MappingAnswers({}),
                                 channel_kwargs={"ocr": True})
    assert r.recognized
    assert r.report.ok
    filled = {x.key: x.written for x in r.report.results}
    assert len(filled) == len(ANSWERS)
    assert "512 Baker Street, Nelson BC" in filled.values()


def test_mappings_reattach_when_the_label_has_drifted(tmp_path, scans):
    """Deterministic version of the drift the real corpus showed.

    Whether OCR happens to rename a blank between two passes is luck, so this
    forces it: the stored mapping is renamed to a name no current slot has, and
    it must still be found. Under label-based identity this mapping would be
    orphaned and the field re-asked.
    """
    home = tmp_path / "lib3"
    f = Forma(Library(home))
    r = f.run(str(scans / "runA.pdf"), MappingAnswers(ANSWERS),
              channel_kwargs={"ocr": True})

    mem = f.lib.get_memory(r.spec.fingerprint)
    victim = next(iter(mem.mappings))
    mem.mappings["OCRgarbledThisName"] = mem.mappings.pop(victim)
    f.lib.save_memory(mem)

    f2, spec2 = _resolve(home, scans / "runB.pdf")
    found, _ = fpmod.match_memory(f2.lib, spec2)
    alignment = geometry.align(spec2.fields, found.mappings)
    assert "OCRgarbledThisName" in alignment.values()
    reattached = [k for k, v in alignment.items() if v == "OCRgarbledThisName"]
    assert reattached and reattached[0] != "OCRgarbledThisName"


def test_a_rescan_autofills_even_when_the_stored_name_is_garbled(tmp_path, scans):
    home = tmp_path / "lib5"
    f = Forma(Library(home))
    r = f.run(str(scans / "runA.pdf"), MappingAnswers(ANSWERS),
              channel_kwargs={"ocr": True})
    mem = f.lib.get_memory(r.spec.fingerprint)
    for key in list(mem.mappings):
        mem.mappings[f"garbled_{key}"] = mem.mappings.pop(key)
    f.lib.save_memory(mem)

    r2 = Forma(Library(home)).run(str(scans / "runB.pdf"), MappingAnswers({}),
                                  channel_kwargs={"ocr": True})
    assert r2.recognized and r2.report.ok
    assert len(r2.report.results) == len(ANSWERS)


def test_an_unrelated_scanned_form_is_not_matched(tmp_path, scans):
    home = tmp_path / "lib4"
    Forma(Library(home)).run(str(scans / "runA.pdf"), MappingAnswers(ANSWERS),
                             channel_kwargs={"ocr": True})
    f2, spec2 = _resolve(home, scans / "other.pdf")
    found, score = fpmod.match_memory(f2.lib, spec2)
    assert found is None
