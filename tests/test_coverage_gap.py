"""Every field the real-form corpus FOUND and did not WRITE, accounted for.

Coverage stood at 0.987: 69 fields found and never written. Taken one by one
(DESIGN.md §10.87), 18 were deliberate - genuine signatures, which Forma never
makes - and 51 were real misses in three families. Each family is pinned here
by a test that fails with its fix removed.
"""
from __future__ import annotations

import pymupdf
import pytest

from forma import matcher
from forma.core import Forma, Policy, _comb_date_order, _shaped_for
from forma.model import FieldKind, FormField, FormSpec


# ---------------------------------------------------------------------------
# 1. Thirty-two CRA date combs: a valid date, a box that states its format,
#    and nothing written. A person writes 20260926.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key,label,width,tooltip,value,expected", [
    # the name says it
    ("form1[0].DOB[0].DateYYYYMMDD_Comb[0]", "Your date of birth.", 8, "",
     "2026-09-26", "20260926"),
    ("form1[0].PartA_Date[0].DateMMDD_Comb[0]", "Fiscal year-end.", 4, "",
     "2026-09-26", "0926"),
    # the tooltip says it
    ("FromDate[0]", "From date. Year 4 digits. Month 2 digits. Day 2 digits.",
     8, "", "2026-09-26", "20260926"),
    # ...but only past the 200-character label cap
    ("PB2_Ln3_grp_dt[0]", "Enter the fiscal year-end for GST/HST purposes. Date. Mo",
     4, ("Enter the fiscal year-end for GST/HST purposes. If you do not enter "
         "a date, the CRA will enter December 31. Date. Month 2 digits. Day 2 "
         "digits."), "2026-09-26", "0926"),
])
def test_a_date_comb_receives_the_date_in_the_order_it_states(
        key, label, width, tooltip, value, expected):
    f = FormField(key=key, label=label, kind=FieldKind.TEXT, max_length=width,
                  meta={"tooltip": tooltip} if tooltip else {})
    assert _shaped_for(f, value) == expected


@pytest.mark.parametrize("key,label,width,value", [
    # "year" mentioned first, but the box is four characters of month and
    # day: a bare mention of a part means nothing, only "N digits" pairs do
    ("x", "Enter the fiscal year-end", 8, "2026-09-26"),
    # not a whole ISO date: the digits are the caller's, never re-ordered
    ("DateYYYYMMDD_Comb[0]", "date", 8, "Sept 26 2026"),
    # the stated widths disagree with the box: nothing is guessed
    ("DateYYYYMMDD_Comb[0]", "date", 10, "2026-09-26"),
    ("d", "Year 4 digits. Month 2 digits. Day 2 digits.", 6, "2026-09-26"),
])
def test_a_date_comb_is_never_guessed(key, label, width, value):
    f = FormField(key=key, label=label, kind=FieldKind.TEXT, max_length=width)
    assert _shaped_for(f, value) == value


def test_the_pdf_channel_keeps_the_whole_tooltip(tmp_path):
    """The label is capped at 200 characters; the format spec lives past it."""
    from forma.channels.pdf import PdfChannel
    tip = ("Part B. Registering for a GST/HST program account, RT. Part B2. "
           "Filing information. Enter the fiscal year-end for GST/HST purposes. "
           "If you do not enter a date, the CRA will enter December 31. Date. "
           "Month 2 digits. Day 2 digits.")
    assert len(tip) > 200
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_name = "PB2_Ln3_grp_dt"
    w.field_label = tip
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.text_maxlen = 4
    w.rect = pymupdf.Rect(60, 100, 140, 116)
    page.add_widget(w)
    out = tmp_path / "comb.pdf"
    doc.save(str(out))
    doc.close()
    ch = PdfChannel()
    ch.open(str(out))
    try:
        f = ch.resolve().fields[0]
        assert len(f.label) <= 200
        assert f.meta["tooltip"].endswith("Month 2 digits. Day 2 digits.")
        assert _comb_date_order(f) == [("M", 2), ("D", 2)]
    finally:
        ch.close()


def test_a_date_comb_is_written_and_read_back_end_to_end(lib, tmp_path):
    """Through the real PDF channel: stored as the comb wants it."""
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_name = "SignDate"
    w.field_label = "Signature date. Year 4 digits. Month 2 digits. Day 2 digits."
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.text_maxlen = 8
    w.rect = pymupdf.Rect(60, 100, 200, 116)
    page.add_widget(w)
    src = tmp_path / "sign.pdf"
    doc.save(str(src))
    doc.close()
    out = tmp_path / "sign-filled.pdf"

    from forma.core import MappingAnswers
    result = Forma(lib).run(str(src), MappingAnswers({"SignDate": "2026-09-26"}),
                            submit=True, learn=False,
                            channel_kwargs={"output": str(out)},
                            on_confirm=lambda _r: True)
    written = [r for r in result.report.results if r.key == "SignDate"]
    assert written and written[0].ok, result.plan.skipped
    d = pymupdf.open(str(out))
    try:
        assert [x.field_value for x in d[0].widgets()] == ["20260926"]
    finally:
        d.close()


# ---------------------------------------------------------------------------
# 2. Fourteen tick boxes offered a TEXT suggestion by Forma's own matcher:
#    the society's name for "BC Company", the business number for
#    "corporation", an email for "No email". Taken, it was refused at write.
# ---------------------------------------------------------------------------

def _spec(*fields):
    class Ch:
        name = "pdf"
        def open(self, s): self.s = s
        def resolve(self): return FormSpec("", "pdf", self.s, "T", list(fields))
        def close(self): pass
    return Ch


def test_a_tick_box_is_never_suggested_a_text_fact(lib):
    lib.put_fact("person.email", "avery@kootenayriversidearts.ca", confidence=1.0)
    box = FormField(key="noemail", label="Email", kind=FieldKind.CHECKBOX)
    f = Forma(lib, channel_factory=lambda s, **k: _spec(box)())
    spec, _ = f.resolve("/tmp/t.pdf")
    plan, _, _ = f.plan(spec)
    q = {q.key: q for q in f.questions(plan)}["noemail"]
    assert q.suggestion is None
    assert "cannot go in this field" in q.suggestion_reason


def test_a_text_field_with_the_same_label_still_gets_the_suggestion(lib):
    """The guard is about the field's SHAPE, not about the fact."""
    lib.put_fact("person.email", "avery@kootenayriversidearts.ca", confidence=1.0)
    text = FormField(key="email", label="Email", kind=FieldKind.TEXT)
    f = Forma(lib, channel_factory=lambda s, **k: _spec(text)())
    spec, _ = f.resolve("/tmp/t.pdf")
    plan, _, _ = f.plan(spec)
    q = {q.key: q for q in f.questions(plan)}["email"]
    assert q.suggestion == "avery@kootenayriversidearts.ca"


# ---------------------------------------------------------------------------
# 3. A checklist tick box read as a signature: "Written signature, personal
#    phone number and email, for employees in support of the variance".
# ---------------------------------------------------------------------------

_CHECKLIST = ("Written signature, personal phone number and email, for "
              "employees in support of the variance")


def test_a_tick_box_that_mentions_a_signature_is_not_a_signature():
    box = FormField(key=_CHECKLIST, label=_CHECKLIST, kind=FieldKind.CHECKBOX)
    assert not matcher.looks_like_signature(box)


def test_a_real_signature_is_still_refused(lib):
    """The deliberate policy survives: Forma never signs for you."""
    sig = FormField(key="Signature", label="Applicant Signature",
                    kind=FieldKind.TEXT)
    assert matcher.looks_like_signature(sig)
    f = Forma(lib, channel_factory=lambda s, **k: _spec(sig)())
    spec, _ = f.resolve("/tmp/t.pdf")
    plan, _, _ = f.plan(spec)
    assert any("will not sign" in p.reason for p in plan.skipped)


def test_the_checklist_box_is_asked_not_skipped_as_a_signature(lib):
    box = FormField(key="variance_support", label=_CHECKLIST,
                    kind=FieldKind.CHECKBOX)
    f = Forma(lib, channel_factory=lambda s, **k: _spec(box)())
    spec, _ = f.resolve("/tmp/t.pdf")
    plan, _, _ = f.plan(spec)
    assert not any("will not sign" in p.reason for p in plan.skipped)
    assert "variance_support" in [q.key for q in f.questions(plan)]
