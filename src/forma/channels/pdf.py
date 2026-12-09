"""forma-pdf — the hands for fillable PDFs (PyMuPDF).

DESIGN §2 + Risk #5:
  * AcroForm fields are read, set, and verified by reading the embedded field
    value back — never by eyeballing a render.
  * XFA is detected. Hybrid XFA (AcroForm widgets present) is filled through the
    AcroForm layer; XFA-only ("dynamic") is refused rather than silently
    producing a file that opens blank in Acrobat.
  * Scanned / non-fillable PDFs are explicitly OUT of the MVP: we raise
    NotFillable instead of pretending an OCR+overlay path exists.
  * Missing field fonts break field boxes, so we repair the DA font before
    giving up on a widget.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..model import boolish as _boolish
from ..model import truthy as _truthy_shared
from ..model import FieldKind, FillResult, FormField, FormSpec
from .base import ChannelError, NotFillable

_REQUIRED_FLAG = 1 << 1
_COMBO_EDIT_FLAG = 1 << 18
_MULTILINE_FLAG = 1 << 12
_MIN_FONT_SIZE = 6.0


def _kinds(pymupdf):
    return {
        pymupdf.PDF_WIDGET_TYPE_TEXT: FieldKind.TEXT,
        pymupdf.PDF_WIDGET_TYPE_CHECKBOX: FieldKind.CHECKBOX,
        pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: FieldKind.RADIO,
        pymupdf.PDF_WIDGET_TYPE_COMBOBOX: FieldKind.SELECT,
        pymupdf.PDF_WIDGET_TYPE_LISTBOX: FieldKind.SELECT,
        pymupdf.PDF_WIDGET_TYPE_SIGNATURE: FieldKind.SIGNATURE,
    }


class PdfChannel:
    name = "pdf"

    def __init__(
        self,
        *,
        output: str | Path | None = None,
        flatten: bool = False,
        suffix: str = "-filled",
        verify_render: bool = True,
    ):
        self.output = Path(output) if output else None
        self.flatten = flatten
        self.suffix = suffix
        self.verify_render = verify_render
        self._written: dict[str, str] = {}      # key -> what we asked for
        self.doc = None
        self.source_path: Path | None = None
        # PyMuPDF Widgets are bound to their Page; if the Page object is garbage
        # collected the widget raises "Annot is not bound to a page". So the
        # channel holds the pages open for its whole lifetime.
        self._pages: list[Any] = []
        self._pymupdf = None
        self._index: dict[str, tuple[int, str]] = {}   # key -> (page_no, field_name)

    def open(self, source: str) -> None:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover
            raise ChannelError("pymupdf is not installed: pip install pymupdf") from exc
        self._pymupdf = pymupdf
        path = Path(str(source).replace("file://", ""))
        if not path.exists():
            raise ChannelError(f"no such PDF: {path}")
        self.source_path = path
        self.doc = pymupdf.open(str(path))
        if self.doc.needs_pass:
            raise ChannelError(f"{path.name} is password-protected; decrypt it first")
        self._pages = [self.doc[i] for i in range(self.doc.page_count)]

    def close(self) -> None:
        self._pages = []
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass

    # ---------- resolve ----------

    def _widgets(self):
        for page in self._pages:
            for w in page.widgets() or []:
                yield page, w

    def resolve(self) -> FormSpec:
        pymupdf = self._pymupdf
        kinds = _kinds(pymupdf)
        fields: list[FormField] = []
        self._index.clear()
        widget_count = 0
        seen: set[str] = set()
        for page, w in self._widgets():
            widget_count += 1
            kind = kinds.get(w.field_type, FieldKind.UNKNOWN)
            name = w.field_name or f"field_{widget_count}"
            # A PDF field can own SEVERAL widget annotations (the same question
            # printed twice on the page). They share one /V, so they are ONE
            # field - suffixing them into `jetting#2` invents a phantom field
            # and asks the user the same question twice.
            if name in seen:
                continue
            seen.add(name)
            key = name
            # A dropdown's first /Opt entry is often " " - the form's own way
            # of drawing "nothing chosen". Offering it as a choice let the
            # planner "answer" a field with a blank and call it filled, while
            # review then correctly reported the same field as outstanding.
            # Choosing the blank is not answering; do not offer it.
            options = ([lab for _, lab in _choice_pairs(w) if lab.strip()]
                       if kind is FieldKind.SELECT else [])
            if kind is FieldKind.RADIO:
                options = _radio_states(self._pages, name)
            fields.append(FormField(
                key=key,
                label=_clean(w.field_label or w.field_name or ""),
                kind=kind,
                required=bool((w.field_flags or 0) & _REQUIRED_FLAG),
                options=options,
                max_length=self._max_len(w) if kind is FieldKind.TEXT else 0,
                # Same vocabulary as read_field: a dropdown reports the
                # label, not the export code it stores. Two readings of one
                # field that disagree is how nine written values came back
                # looking unwritten.
                current_value=(_label_for(w, w.field_value)
                               if kind is FieldKind.SELECT else w.field_value),
                locator=name,
                page=page.number,
                meta={"pdf_type": w.field_type, "type_string": w.field_type_string,
                      # The label is capped at 200 characters for questions and
                      # matching, and the CRA puts the most useful part of a
                      # tooltip LAST: "...If you do not enter a date, the CRA
                      # will enter December 31. Date. Month 2 digits. Day 2
                      # digits." is 227 characters, and the cap cut it at
                      # "Date. Mo". The whole tooltip is kept here.
                      "tooltip": " ".join(str(w.field_label or "").split())},
            ))
            self._index[key] = (page.number, name)

        if widget_count == 0:
            raise NotFillable(
                f"{self.source_path.name} has no AcroForm fields. If it still has a "
                "text layer (most municipal forms do), retry with --flat to draw "
                "answers onto the page - verification is weaker but it works. True "
                "scans need OCR, which is not implemented."
            )
        if self._xfa_only():
            raise NotFillable(
                f"{self.source_path.name} is a dynamic XFA form with no usable "
                "AcroForm layer. Open it in Acrobat and 'Save As' a flattened "
                "PDF, or fill it there - Forma will not produce a file that "
                "renders blank."
            )
        return FormSpec(
            fingerprint="", channel="pdf", source=str(self.source_path),
            title=_clean((self.doc.metadata or {}).get("title") or self.source_path.stem),
            fields=fields,
            meta={"pages": self.doc.page_count, "xfa": self._has_xfa()},
        )

    def _has_xfa(self) -> bool:
        try:
            kind, _ = self.doc.xref_get_key(self.doc.pdf_catalog(), "AcroForm/XFA")
            return kind != "null"
        except Exception:
            return False

    def _xfa_only(self) -> bool:
        # Hybrid XFA still carries fillable AcroForm widgets; we only refuse when
        # XFA is present AND nothing has a usable field name.
        if not self._has_xfa():
            return False
        return not any(w.field_name for _, w in self._widgets())

    # ---------- fill ----------

    def _find(self, key: str):
        widgets = self._find_all(key)
        return widgets[0]

    def _find_all(self, key: str) -> list[Any]:
        """Every widget belonging to this field, across all pages.

        One field can be drawn in several places; each widget carries its own
        appearance stream, so a value written to only the first one renders
        blank in the others."""
        if key not in self._index:
            raise ChannelError(f"unknown PDF field {key!r}")
        _, name = self._index[key]
        found = [w for page in self._pages for w in (page.widgets() or [])
                 if w.field_name == name]
        if not found:
            raise ChannelError(f"field {key!r} vanished from the document")
        return found

    def set_field(self, key: str, value: Any) -> FillResult:
        pymupdf = self._pymupdf
        try:
            widgets = self._find_all(key)
            w = widgets[0]
            if w.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
                tick = _boolish(value)
                if tick is None:
                    # Found by reviewing the filled corpus: "BC" written to a
                    # tick box left it clear, and the read-back agreed, so a
                    # discarded answer verified as a successful write.
                    return FillResult(key, False, value, None,
                                      f"{value!r} is not a yes or no: Forma "
                                      "will not read an answer it does not "
                                      "understand as 'leave the box clear'")
                w.field_value = tick
            elif w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
                # A radio group is one field name with one widget per choice,
                # and each widget owns a DIFFERENT on-state. Writing the chosen
                # state into every kid (what the shared-value path below does)
                # turns the whole group off, because a kid whose appearance has
                # no such state falls back to /Off - and the group then reads
                # back as unanswered. Set the kid that owns the state; turn the
                # rest off explicitly.
                want = _unescape_name(str(value)).lower()
                chosen = None
                for kid in widgets:
                    states = [st for st in ((kid.button_states() or {}).get("normal") or [])
                              if st != "Off"]
                    if any(_unescape_name(st).lower() == want for st in states):
                        chosen = kid
                        break
                if chosen is None:
                    have = _radio_states(self._pages, w.field_name)
                    return FillResult(key, False, value, None,
                                      f"no radio state matching {value!r} (have {have})")
                raw = ""
                for kid in widgets:
                    states = [st for st in ((kid.button_states() or {}).get("normal") or [])
                              if st != "Off"]
                    if kid is chosen:
                        raw = states[0]
                        kid.field_value = raw
                    else:
                        # NOT the string "Off": pymupdf reads any non-empty
                        # string as "turn this button on", so clearing a kid
                        # with "Off" switched it ON instead - every choice in
                        # the group came out ticked, and /V readback still
                        # said the right one was selected.
                        kid.field_value = False
                    try:
                        kid.update()
                    except Exception:
                        kid.text_font = "Helv"
                        kid.update()
                self._repair_state_name(chosen, raw)
                return FillResult(key, True, value, None, "")
            elif w.field_type in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
                                  pymupdf.PDF_WIDGET_TYPE_LISTBOX):
                pairs = _choice_pairs(w)
                choices = [lab for _, lab in pairs]
                want = str(value).strip().lower()
                # /Opt may hold ("BC", "British Columbia"): the export value is
                # what goes in /V, the label is what a human recognises. Accept
                # either, write the export.
                match = next((exp for exp, lab in pairs
                              if want in (exp.strip().lower(), lab.strip().lower())), None)
                # /Ff bit 19 (Edit) is what makes a combobox accept free text;
                # a non-zero field_flags is NOT that (bit 18 just says "combo").
                editable = bool((w.field_flags or 0) & _COMBO_EDIT_FLAG)
                if match is None and not editable:
                    return FillResult(key, False, value, None,
                                      f"{value!r} is not one of {choices}")
                w.field_value = match if match is not None else want
            elif w.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
                return FillResult(key, False, value, None,
                                  "signature fields are not filled by Forma")
            else:
                text = "" if value is None else str(value)
                limit = self._max_len(w)
                if limit and len(text) > limit:
                    # /MaxLen is enforced by the viewer, not by the stored
                    # value: write 15 characters into a 9-character comb and
                    # the field dictionary keeps all 15 while the page prints
                    # nine. The GST44 splits a business number across three
                    # such boxes, so a silent truncation here is a wrong
                    # business number on a tax form.
                    return FillResult(
                        key, False, value, None,
                        f"this field holds at most {limit} characters, and the "
                        f"value is {len(text)} - it is probably split across "
                        "several boxes on this form")
                w.field_value = text
            warning = self._fit_text(w, pymupdf)
            for widget in widgets:
                if widget is not w:
                    widget.field_value = w.field_value
                    widget.text_fontsize = w.text_fontsize
                try:
                    widget.update()
                except Exception:
                    # Risk #5: a field whose DA has no embedded font blows up on
                    # update. Repair with a base-14 font rather than dropping it.
                    widget.text_font = "Helv"
                    widget.update()
            self._written[key] = w.field_value
            return FillResult(key, True, value, None, "", warning)
        except Exception as exc:
            return FillResult(key, False, value, None, f"{type(exc).__name__}: {exc}")

    def _max_len(self, w) -> int:
        """/MaxLen for this field, inherited from the parent when absent."""
        doc = self.doc
        for xref in (w.xref, None):
            try:
                if xref is None:
                    kind, ref = doc.xref_get_key(w.xref, "Parent")
                    if kind != "xref":
                        return 0
                    xref = int(ref.split()[0])
                kind, val = doc.xref_get_key(xref, "MaxLen")
                if kind == "int":
                    return int(val)
            except Exception:
                return 0
        return 0

    def _repair_state_name(self, widget, raw: str) -> None:
        """Write the on-state back as a legal PDF name.

        An appearance keyed /Community#20histories must be selected by exactly
        that name. pymupdf stores the decoded form, "/Community histories" -
        a name with a space in it, which a strict reader truncates at
        "Community" and then finds no matching appearance, so the button
        renders blank however right /V looks.
        """
        if "#" not in raw:
            return
        doc = self.doc
        try:
            doc.xref_set_key(widget.xref, "AS", f"/{raw}")
            kind, ref = doc.xref_get_key(widget.xref, "Parent")
            if kind == "xref":
                doc.xref_set_key(int(ref.split()[0]), "V", f"/{raw}")
        except Exception:
            pass      # a cosmetic repair must never lose the fill itself

    def _fit_text(self, w, pymupdf) -> str:
        """Keep a value from rendering clipped.

        Risk #5 in the design warns that verifying by embedded field value can
        pass while the page renders wrong. Real government forms hard-code a
        font size into a box too small for a plausible answer (the BC well
        form gives the Well ID Plate number a 62pt box at 12pt Helvetica), so
        the value is stored perfectly and printed truncated. Acrobat shrinks
        auto-sized fields to fit; we do the same explicitly, and say so when
        even the floor size is not enough.
        """
        if w.field_type != pymupdf.PDF_WIDGET_TYPE_TEXT:
            return ""
        text = str(w.field_value or "")
        if not text:
            return ""
        # Height first, and for multiline fields it is the ONLY check that
        # means anything. The BC employment-standards variance application
        # carries a "Carrying on business as Trade Name" field 500pt wide and
        # 2.2pt TALL: the value is stored perfectly, /V reads back perfectly,
        # and the page shows "Ko".
        room = w.rect.height - 2.0
        if room < _MIN_FONT_SIZE * 0.8:
            return (f"this field is only {w.rect.height:.1f}pt tall - the value is "
                    "stored but will not print legibly")
        if (w.field_flags or 0) & _MULTILINE_FLAG:
            return ""          # multiline fields wrap; they do not clip
        avail = w.rect.width - 4          # the usual 2pt padding each side
        size = w.text_fontsize or 12.0
        if size > room:
            # Font size 0 means "auto": the viewer picks a size that fits the
            # box. Assuming 12pt and leaving it there is how a value ends up
            # drawn taller than the field that holds it.
            size = max(round(room, 1), _MIN_FONT_SIZE)
            w.text_fontsize = size
        font = w.text_font or "Helv"
        estimated = ""
        try:
            width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
        except Exception:
            # The form's own font is not one pymupdf can measure (the BC Name
            # Request uses MinionPro). Silently giving up here meant the
            # shrink-to-fit never ran: a 31-character answer was stored
            # perfectly in a 27pt box and printed as "Koot", and /V readback
            # called it a pass. Measure with Helvetica instead - close enough
            # to tell "fits" from "does not fit".
            try:
                width = pymupdf.get_text_length(text, fontname="Helv", fontsize=size)
            except Exception:
                return ""
            estimated = f" (width estimated: {font} cannot be measured here)"
        if width <= avail:
            return ""
        needed = size * avail / width
        if needed >= _MIN_FONT_SIZE:
            w.text_fontsize = round(needed, 1)
            return (f"shrank text to {w.text_fontsize}pt to fit a "
                    f"{w.rect.width:.0f}pt box{estimated}")
        w.text_fontsize = _MIN_FONT_SIZE
        return (f"value is too long for this field: {len(text)} characters do not "
                f"fit a {w.rect.width:.0f}pt box even at {_MIN_FONT_SIZE}pt - "
                f"check the printed form{estimated}")

    def read_field(self, key: str) -> Any:
        w = self._find(key)
        pymupdf = self._pymupdf
        if w.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
            # bool('Off') is True. An unchecked box reads back as the string
            # 'Off' from pymupdf, so the naive bool() reported every box we
            # deliberately left clear as "the form says it is ticked".
            return _truthy(w.field_value)
        if w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            for kid in self._find_all(key):
                val = kid.field_value
                if val not in (None, "", "Off"):
                    return _unescape_name(str(val))
            return ""
        if w.field_type in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
                            pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            # /V holds the EXPORT value ("AB"); the options this channel
            # advertises, and therefore the answer anyone gives, are the
            # labels ("Alberta"). Reading the export back made every real
            # province choice on the CRA forms look like a failed write -
            # invisible until the blank option stopped being chosen.
            return _label_for(w, w.field_value)
        return w.field_value

    # ---------- commit ----------

    @property
    def render_reports(self) -> dict[str, dict]:
        """What the PAGE shows, independent of what the field dictionary says.

        /V readback proves a value was stored; it cannot see a value clipped
        by a box too small for it, truncated at draw time by /MaxLen, or a
        radio appearance that never switched. Baking a throwaway copy turns
        every widget appearance into page content, and the text can then be
        re-extracted from the widget's own rectangle - a check that does not
        share a mechanism with the thing it is checking.
        """
        if not (self.verify_render and self._written and self.doc):
            return {}
        pymupdf = self._pymupdf
        try:
            copy = pymupdf.open("pdf", self.doc.tobytes())
        except Exception:
            return {}
        boxes: dict[str, tuple[int, Any]] = {}
        for page in copy:
            for w in (page.widgets() or []):
                if (w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT
                        and w.field_name in self._written):
                    boxes.setdefault(w.field_name, (page.number, pymupdf.Rect(w.rect)))
        try:
            copy.bake()
        except Exception:
            copy.close()
            return {}
        reports: dict[str, dict] = {}
        for key, (pno, rect) in boxes.items():
            want = _clean(self._written.get(key, ""))
            if not want:
                continue
            shown = _clean(copy[pno].get_textbox(rect))
            # A comb field prints one character per cell, so re-extraction
            # gives "8 8 4 2 1" - spacing, not a missing value.
            legible = (want in shown
                       or want.replace(" ", "") in shown.replace(" ", ""))
            reports[key] = {"ok": legible, "wrote": want, "page_shows": shown}
        copy.close()
        return reports

    def commit(self, *, submit: bool) -> dict[str, Any]:
        """For PDFs 'submit' means: write the filled file to disk. A dry run
        writes nothing."""
        info: dict[str, Any] = {"submitted": False, "output": None,
                                "flattened": False, "source": str(self.source_path)}
        if not submit:
            info["note"] = "dry run - no file written"
            return info
        out = self.output or self.source_path.with_name(
            f"{self.source_path.stem}{self.suffix}.pdf"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        if self.flatten:
            try:
                self.doc.bake()          # widgets -> page content, no longer editable
                info["flattened"] = True
            except Exception as exc:
                info["flatten_error"] = str(exc)
        self.doc.save(str(out), garbage=3, deflate=True)
        info.update(submitted=True, output=str(out))
        return info


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())[:200]


_truthy = _truthy_shared


def _unescape_name(name: str) -> str:
    """PDF name objects escape bytes as #XX, so an on-state written in Acrobat
    as "Community histories" arrives as "Community#20histories"."""
    out, i = [], 0
    while i < len(name):
        if name[i] == "#" and i + 3 <= len(name):
            try:
                out.append(chr(int(name[i + 1:i + 3], 16)))
                i += 3
                continue
            except ValueError:
                pass
        out.append(name[i])
        i += 1
    return "".join(out)


def _label_for(w, stored: Any) -> Any:
    """The human-facing half of a choice field's (export, label) pair."""
    text = str(stored or "")
    for exp, lab in _choice_pairs(w):
        if text == exp:
            return lab
    return stored


def _choice_pairs(w) -> list[tuple[str, str]]:
    """(export value, display label) for every option of a combo/list box."""
    pairs: list[tuple[str, str]] = []
    for c in (w.choice_values or []):
        if isinstance(c, (list, tuple)) and c:
            pairs.append((str(c[0]), str(c[-1])))
        else:
            pairs.append((str(c), str(c)))
    return pairs


def _radio_states(pages, name: str) -> list[str]:
    """Every on-state of a radio group, unioned over its kid widgets.

    Each kid carries only its own state, so reading the first widget offered
    exactly one choice out of five and made the rest unreachable."""
    seen: list[str] = []
    for page in pages:
        for w in (page.widgets() or []):
            if w.field_name != name:
                continue
            for st in ((w.button_states() or {}).get("normal") or []):
                label = _unescape_name(st)
                if st != "Off" and label not in seen:
                    seen.append(label)
    return seen
