"""Generate PDF fixtures: one real AcroForm, one non-fillable (scanned-like)."""
from pathlib import Path
import pymupdf

OUT = Path(__file__).parent


def fillable(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Nelson Grant Application (fillable)", fontsize=16)

    def add(kind, rect, name, label, **kw):
        page.insert_text((rect.x0, rect.y0 - 6), label, fontsize=9)
        w = pymupdf.Widget()
        w.field_type = kind
        w.field_name = name
        w.field_label = label      # /TU tooltip - the closest thing a PDF has to a label
        w.rect = rect
        w.text_font = "Helv"
        w.text_fontsize = 11
        for k, v in kw.items():
            setattr(w, k, v)
        page.add_widget(w)

    R = pymupdf.Rect
    REQ = 1 << 1
    add(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 100, 400, 122), "org_name", "Organization name",
        field_flags=REQ)
    add(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 150, 400, 172), "contact_email", "Contact email",
        field_flags=REQ)
    add(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 200, 400, 222), "amount_requested",
        "Amount requested", field_flags=REQ)
    add(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 250, 400, 300), "project_summary", "Project summary",
        field_flags=pymupdf.PDF_TX_FIELD_IS_MULTILINE)
    add(pymupdf.PDF_WIDGET_TYPE_CHECKBOX, R(60, 330, 78, 348), "is_registered",
        "Registered non-profit")
    add(pymupdf.PDF_WIDGET_TYPE_COMBOBOX, R(60, 380, 260, 402), "funding_stream",
        "Funding stream", choice_values=["Community", "Arts", "Capital"])
    doc.save(str(path))
    doc.close()


def scanned(path: Path) -> None:
    """No widgets at all - the explicitly-out-of-MVP case."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "PERMIT APPLICATION (scan of a paper form)", fontsize=14)
    page.insert_text((60, 100), "Name: ______________________", fontsize=12)
    page.insert_text((60, 130), "Date: ______________________", fontsize=12)
    doc.save(str(path))
    doc.close()


def tricky(path: Path) -> None:
    """The three traps a real BC government form sprang on Forma:
    a required signature, one field drawn twice, and a value that cannot fit
    the box the form author drew for it."""
    doc = pymupdf.open()
    page = doc.new_page()
    R = pymupdf.Rect

    def widget(kind, rect, name, label, **kw):
        w = pymupdf.Widget()
        w.field_type = kind
        w.field_name = name
        w.field_label = label
        w.rect = rect
        w.text_font = "Helv"
        w.text_fontsize = 12
        for k, v in kw.items():
            setattr(w, k, v)
        page.add_widget(w)

    # a narrow box with a hard-coded 12pt font - the WIDP trap
    widget(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 60, 122, 78), "plate_number",
           "Well ID plate number", field_flags=1 << 1)
    # the SAME field drawn in two places - one field, two widgets
    widget(pymupdf.PDF_WIDGET_TYPE_TEXT, R(60, 110, 300, 128), "sheet_number", "Sheet number")
    widget(pymupdf.PDF_WIDGET_TYPE_TEXT, R(320, 110, 500, 128), "sheet_number", "Sheet number")
    # a required signature Forma must never fill
    widget(pymupdf.PDF_WIDGET_TYPE_SIGNATURE, R(60, 160, 300, 190), "signature",
           "Signature of person responsible", field_flags=1 << 1)
    doc.save(str(path))
    doc.close()


if __name__ == "__main__":
    fillable(OUT / "grant_form.pdf")
    scanned(OUT / "scanned_form.pdf")
    tricky(OUT / "tricky_form.pdf")
    print("wrote grant_form.pdf, scanned_form.pdf, tricky_form.pdf")
