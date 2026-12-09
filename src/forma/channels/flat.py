"""forma-flat — the hands for NON-fillable PDFs.

The corpus finding that forced this: 7 of 11 real municipal forms have no
AcroForm layer, and they are every Nelson event and grant form. But almost none
of them are *scans* — they are Word-to-PDF exports that still carry a text layer
and vector rules. So the common case needs geometry, not OCR:

  * a horizontal rule with nothing written on it is a blank to fill in
  * the text immediately to its left is its label
  * filling means drawing text onto the page at that position

This is a genuinely weaker channel than AcroForm and says so: there is no field
dictionary to verify against, so verification re-extracts the text layer from
the slot rectangle and compares. True scans (no text layer at all) are detected
and refused — that is still the OCR path, and still out of scope.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..model import FieldKind, FillResult, FormField, FormSpec, truthy
from . import flat_rules as _R
from ..model import boolish as _boolish
from .base import ChannelError, NotFillable

# Empty-box glyphs: Wingdings/Symbol private-use squares (what Word actually
# emits for a checkbox) plus the real Unicode ballot boxes.
_BOX_CHARS = frozenset("\uf071\uf0a8\uf06f\uf0fc\u2610\u25a1\u25a0\u2751\u274f")
# Rule-merging tolerances, in POINTS. They were pixel constants, which silently
# meant "at 200 dpi": at 300 the same physical break along a rule is half again
# as many pixels, so breaks stopped being bridged, the fragments fell under the
# minimum rule width, and raising the scan resolution LOST blanks (recall
# 0.375 -> 0.312 on the corpus). Stated in points they hold at any resolution.
_RULE_BAND_PT = 1.44   # rows this close belong to one printed line (4px @200dpi)
_RULE_GAP_PT = 5.0     # bridge JPEG breaks along a rule (14px @200dpi)
_MIN_UNDERSCORES = 4         # "Name: ____" - fewer is punctuation, not a blank
_MIN_RULE_WIDTH = 40.0        # on a SCAN, a shorter run is noise
_MAX_RULE_HEIGHT = 3.0        # a "line" drawn as a very thin filled rectangle
_LEADER = re.compile(r"[.\u2026\u00b7](?:\s*[.\u2026\u00b7]){2,}")
# In vector art a short line is exactly what the form drew: the CRA RC1
# rules 33-point cells for a two-letter province and a four-digit suffix.
# A scan cannot afford this - the same constant drove its run detector and
# took the scan rung from 0.884 to 0.842 - so the two are separate.
_MIN_VECTOR_RULE = 32.0
_BAND = 9.0                   # how far above a rule its text sits
_LABEL_GAP = 42.0             # a bigger horizontal gap than this ends a label

# Caption words were grouped by vertical midpoint into a fixed band and then
# ordered by x ALONE. A band that spans two printed lines - which a stacked
# table header guarantees - therefore interleaved the two rows' words:
# "descriptions by of Start your Date proposed End". Counted here so the
# defect can be measured rather than eyeballed (corpus/caption_check.py).
CAPTION_STATS = {"captions": 0, "multirow": 0, "interleaved": 0,
                 "changed": 0}


def _rows(band):
    """The band's words clustered into printed lines, top row first."""
    if not band:
        return []
    heights = sorted(max(w[3] - w[1], 1.0) for w in band)
    tol = max(heights[len(heights) // 2] * 0.6, 2.5)
    ordered = sorted(band, key=lambda w: (w[1] + w[3]) / 2)
    rows = [[ordered[0]]]
    for w in ordered[1:]:
        mid = (w[1] + w[3]) / 2
        prev = (rows[-1][-1][1] + rows[-1][-1][3]) / 2
        if abs(mid - prev) <= tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    return rows
_MIN_FONT = 5.5
# A page with this many blanks is a FORM page, and calibrates what "dense"
# means for its own document (DESIGN.md §10.86).
_FORM_PAGE_BLANKS = 10
# How much prior (non-rule) print may sit inside the space a drawn value
# occupies before it no longer counts as legible (DESIGN.md §10.88).
_MAX_OVERPRINT = 0.12
# A rule found only by averaging along its length must be at least this long
# (DESIGN.md §10.90) - set by measurement below.
_ALONG_MIN_PT = 450.0
# Wider than this between two caption words, and they caption different cells
# (DESIGN.md §10.92). Words within one caption sit ~2 pt apart.
_CAPTION_GAP = 14.0
# An instruction page carries this many times the words per blank of its
# document's form pages. Measured plateau 12-15 over the corpus's printed
# forms; 13 sits in the middle of it, clear of both cliffs.
_INSTRUCTION_RATIO = 13.0
# A drawn tick box, in points: smaller is a bullet, larger is a table cell.
_MIN_BOX_PT = 5.0
_MAX_BOX_PT = 18.0
# Prose gate, calibrated on the real-form corpus (see _prose_check).
_MIN_SLOTS_PER_PAGE = 2.0
_MAX_WORDS_PER_SLOT = 130.0
_MIN_PROSE_WORDS = 300
_PAD = 2.0



def _grid_run(run, sx0, sx1, verticals, grid_cuts) -> None:
    """Record the column borders of one evenly ruled run of rules."""
    if len(run) < 3:
        return
    cols = sorted(
        vx for vx, vy0, vy1 in verticals
        if sx0 + _MIN_VECTOR_RULE <= vx <= sx1 - _MIN_VECTOR_RULE
        and vy0 <= run[0] + 3.0 and vy1 >= run[-1] - 3.0)
    if not cols:
        return
    for y in run:
        grid_cuts[(sx0, sx1, y)] = cols


class FlatPdfChannel:
    name = "flat"
    # An overlay has no field dictionary, and drawing on the page moves the
    # blanks: re-reading a filled copy finds different slots with caption
    # fragments in them. So this channel can verify a write it just made
    # (containment in the text layer) but cannot tell you, cold, what a
    # document already says. `Forma.review` reports that instead of guessing.
    reads_back_values = False

    def __init__(
        self,
        *,
        output: str | Path | None = None,
        suffix: str = "-filled",
        fontname: str = "helv",
        fontsize: float = 10.0,
        colour: tuple[float, float, float] = (0.05, 0.1, 0.45),
        ocr: bool = False,
        ocr_dpi: int = 200,
        verify_render: bool = True,
        prose_ok: bool = False,
    ):
        self.output = Path(output) if output else None
        self.suffix = suffix
        self.fontname = fontname
        self.fontsize = fontsize
        self.colour = colour
        self.ocr = ocr
        self.ocr_dpi = ocr_dpi
        self.verify_render = verify_render
        self.prose_ok = prose_ok
        self._pristine = None       # untouched copy, for before/after comparison
        # Every mark drawn, by field, so the saved file can be rebuilt from the
        # pristine page with ONLY the marks that passed their own read-back.
        self._ops: dict[str, tuple] = {}
        self._failed: set[str] = set()
        self.scanned = False
        self._scans: dict[int, Any] = {}     # page number -> ScanImage
        self.doc = None
        self.source_path: Path | None = None
        self._pymupdf = None
        self._pages: list[Any] = []
        self._slots: dict[str, dict[str, Any]] = {}
        self._written: dict[str, str] = {}
        self._render_reports: dict[str, dict] = {}
        self._drawn: dict[str, dict] = {}      # geometry of what we actually drew

    # ---------- lifecycle ----------

    def open(self, source: str) -> None:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover
            raise ChannelError("pymupdf is not installed") from exc
        self._pymupdf = pymupdf
        path = Path(str(source).replace("file://", ""))
        if not path.exists():
            raise ChannelError(f"no such PDF: {path}")
        self.source_path = path
        self.doc = pymupdf.open(str(path))
        if self.doc.needs_pass:
            raise ChannelError(f"{path.name} is password-protected; decrypt it first")
        self._pages = [self.doc[i] for i in range(self.doc.page_count)]
        # A second, never-written copy so verification can ask what actually
        # CHANGED on the page rather than just what it can read there.
        self._pristine = pymupdf.open(str(path))

    def close(self) -> None:
        self._pages = []
        if self._pristine is not None:
            try:
                self._pristine.close()
            except Exception:
                pass
            self._pristine = None
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass

    # ---------- resolve: find the blanks ----------

    def resolve(self) -> FormSpec:
        pymupdf = self._pymupdf
        # NB: page.widgets() is a generator - always truthy. Count real widgets.
        if any(True for page in self._pages for _ in (page.widgets() or [])):
            raise ChannelError(
                f"{self.source_path.name} has real AcroForm fields - use the normal "
                "PDF channel, which can verify against the field dictionary"
            )
        # A true scan carries no text layer at all. Anything with real words on
        # it is a vector form we can read, however sparse.
        total_words = sum(len(p.get_text("words")) for p in self._pages)
        self.scanned = total_words == 0
        if self.scanned and not self.ocr:
            raise NotFillable(
                f"{self.source_path.name} has no text layer - it is a true scan. "
                "Retry with OCR enabled (--ocr) to read it, which needs Tesseract "
                "installed; accuracy depends entirely on the scan quality."
            )

        self._slots.clear()
        fields: list[FormField] = []
        used: dict[str, int] = {}

        placed: set[tuple[int, int, int, int]] = set()
        page_words: dict[int, int] = {}

        def add(page, label: str, rect, write_x: float, baseline: float,
                kind: FieldKind = FieldKind.TEXT) -> None:
            # One blank, one field. A table cell whose top border is also the
            # previous row's bottom border was found twice, and the CRA T1235
            # header row came back as fourteen slots for seven boxes: the same
            # question asked twice and, worse, written into twice.
            # Nothing is written in the margin. Measured across the corpus:
            # of 2,991 boxes the form authors drew, NOT ONE sits within
            # fourteen points of the top or bottom of its page - while a
            # scan's border produces fourteen such "blanks" on its own.
            if _R.on("margin") and self._in_margin(baseline, page):
                return
            here = (page.number, round(rect.x0), round(baseline), round(rect.x1))
            if _R.on("same-position") and here in placed:
                return
            # Nor may two blanks share paper. A comb of boxes - the CRA
            # T1235's header row - came back as ten 62-point slots at a
            # 48-point pitch, each overlapping its neighbour by a quarter:
            # 116 such pairs across the corpus. An answer written into both
            # of them lands on top of itself.
            for pg, px0, pbase, px1 in (placed if _R.on("shared-paper") else ()):
                # Within a few points is the SAME line: the CRA T1044 draws
                # several of its totals rules twice, two points apart, and
                # each pair was offered as two blanks. The scan reads one
                # line, correctly, and was charged with a miss for it.
                if pg != page.number or abs(pbase - round(baseline)) > 5:
                    continue
                overlap = min(px1, rect.x1) - max(px0, rect.x0)
                if overlap > 0.25 * min(px1 - px0, rect.x1 - rect.x0):
                    return
            placed.add(here)
            base = _key(label) or f"p{page.number + 1}_slot"
            used[base] = used.get(base, 0) + 1
            key = base if used[base] == 1 else f"{base}_{used[base]}"
            pw = max(page.rect.width, 1.0)
            ph = max(page.rect.height, 1.0)
            # Identity is recorded in STRAIGHTENED space. Page coordinates still
            # carry this particular scan's tilt, so the same blank on two scans
            # of one sheet would otherwise look like two different places.
            # Use the RULE itself, not the write anchor: the anchor is derived
            # from where OCR thought the caption ended, so it inherits exactly
            # the instability geometry is here to escape. The printed line is a
            # physical mark on the paper.
            gx, gy, gx1 = rect.x0, baseline, rect.x1
            if self.scanned:
                scan = self._scans.get(page.number)
                if scan is not None:
                    gx, gy = scan.from_page(rect.x0, baseline)
                    gx1, _ = scan.from_page(rect.x1, baseline)
            # How much will actually fit. The channel has always KNOWN a
            # blank's width - it refuses at write time with "31 characters do
            # not fit this 33pt blank even at 5.5pt" - but it never said so
            # beforehand, so a person (or a provider standing in for one) was
            # asked an open question and only told afterwards. Core already
            # turns max_length into "(at most N characters)" and asks rather
            # than autofilling something too long, so telling it here moves
            # the constraint from after the write to before the question.
            # This is an ESTIMATE from an average glyph, not an authored
            # limit like an AcroForm /MaxLen - meta says so.
            fits = self._fits_in(rect, write_x) if kind is FieldKind.TEXT else 0
            fields.append(FormField(
                key=key, label=label or key, kind=kind, required=False,
                locator=key, page=page.number, max_length=fits,
                meta={"width_limit": bool(fits),
                      "rect": [rect.x0, rect.y0, rect.x1, rect.y1],
                      "baseline": baseline, "overlay": True,
                      # Where the blank sits, as a fraction of the page. This is
                      # the only part of a scanned form's identity that does not
                      # move between runs - the label comes from OCR and does.
                      "geo": [page.number, round(gx / pw, 5), round(gy / ph, 5),
                              round(max(gx1 - gx, 0.0) / pw, 5)]}))
            self._slots[key] = {"page": page.number, "rect": rect,
                                "baseline": baseline, "x": write_x, "kind": kind}

        table_rows: set[tuple[int, int, int]] = set()
        for page in self._pages:
            words = self._words(page)          # (x0,y0,x1,y1,word,block,line,word_no)
            page_words[page.number] = len(words)
            strong_labels: set[str] = set()
            verticals = self._verticals(page)
            rules = self._rules(page)
            # One printed rule, several captions, no divider: split it where
            # each caption begins (DESIGN.md §10.92).
            caption_cut: set[tuple[float, float, float]] = set()
            inline_caps: dict[tuple[float, float, float], str] = {}
            stacked_cut: set[tuple[float, float, float]] = set()
            if _R.on("caption-split"):
                # On a scan, compare heights in STRAIGHTENED space: on a
                # -1.2 degree page a caption row drifts ~10 pt across its width
                # in page coordinates, and the one-line test never passed.
                scan = self._scans.get(page.number) if self.scanned else None
                rules, caption_cut, stacked_cut = self._split_at_captions(
                    rules, words,
                    straighten=scan.from_page if scan is not None else None)
            if _R.on("inline-caption-split"):
                scan = self._scans.get(page.number) if self.scanned else None
                rules, inline_caps = self._split_at_inline_captions(
                    rules, words,
                    straighten=scan.from_page if scan is not None else None)
            # Tick boxes first: a cell that holds one is answered by ticking,
            # not by writing into it. Splitting table rows at their vertical
            # borders found the "Associated charity: [] Yes [] No" cell and
            # offered it as a text blank, which is an invitation to write
            # across the boxes.
            if self.scanned:
                page_boxes = self._scan_checkbox_slots(page, words)
            else:
                page_boxes = self._checkbox_slots(page, words)
                drawn = self._drawn_box_slots(page, words)
                known = [r for _, r in page_boxes]
                page_boxes += [(cap, r) for cap, r in drawn
                               if not any(abs(k.x0 - r.x0) < 3 and abs(k.y0 - r.y0) < 3
                                          for k in known)]
            box_rects = [r for _, r in page_boxes]
            # Is shouting normal on this page? Measured, not assumed: if most
            # of the captions above this page's rules are in capitals, being
            # in capitals cannot mean "heading".
            caps_seen = shouted = 0
            for _y, _rx0, _rx1 in rules:
                cap = self._anchor_for(_y, _rx0, _rx1, words, 0.0,
                                       scanned=self.scanned)[0].lstrip("\x00")
                letters = [c for c in cap if c.isalpha()]
                if len(letters) >= 4:
                    caps_seen += 1
                    shouted += all(c.isupper() for c in letters)
            caps_common = caps_seen >= 4 and shouted >= 0.4 * caps_seen
            # Narrowest first. When a row's rule and its cells' rules share a
            # baseline, whichever is placed first wins the overlap guard -
            # and the cell is the more specific claim: twenty-one boxes the
            # RC1's author drew were being swallowed by the row rule above
            # them.
            ordered = (sorted(rules, key=lambda r: r[2] - r[1])
                       if _R.on("narrowest-first") else list(rules))
            for idx, rule in enumerate(ordered):
                y, x0, x1 = rule
                # In a two-column layout ("City: ____   Work Phone: ____") the
                # left-scan must stop at the previous rule on the same baseline,
                # or the label reads "City: Work".
                left_bound = 0.0
                for oy, ox0, ox1 in rules[:idx]:
                    if abs(oy - y) < 3.0 and ox1 <= x0:
                        left_bound = max(left_bound, ox1)
                slot = pymupdf.Rect(x0, y - _BAND - 1, x1, y - 0.5)
                if (y, x0, x1) in stacked_cut:
                    table_rows.add((page.number, round(x0), round(y - 0.5)))
                min_chars = 3 if self.scanned else 1
                # A caption printed inside the cell is not an answer: look
                # for content AFTER it, not anywhere in the band. This was a
                # scan-only reading, and on the vector page it cost the CRA
                # RC1 six "Care of (c/o)" cells outright - the caption sits
                # inside the cell it labels, so the cell read as already
                # written in.
                after = self._caption_end(slot, words, min_chars)
                if _R.on("occupied") and self._is_occupied(
                        slot, words, min_chars=min_chars, after=after):
                    continue                  # underlined text, not a blank
                label, anchor_x, baseline = self._anchor_for(
                    y, x0, x1, words, left_bound, scanned=self.scanned,
                    tight=(y, x0, x1) in caption_cut)
                # A caption printed inside the cell is the question, and the
                # answer goes after it. Offering the cell without moving the
                # anchor would draw "Kootenay Riverside Arts Society" across
                # the words "Care of (c/o)".
                if after is not None and after > anchor_x:
                    anchor_x = min(after + 3.0, x1 - 12.0)
                # A label inferred from the line ABOVE is the weakest guess we
                # make. If it collides with a slot that owns that caption
                # directly, do not let the guess steal the name - an answer
                # keyed "title" must land in the real Title cell, not a stray
                # table border two columns away.
                weak = label.startswith("\x00")
                label = label.lstrip("\x00")
                if (y, x0, x1) in inline_caps:
                    # the caption the rule was cut at names this piece
                    label, weak = inline_caps[(y, x0, x1)], False
                if weak and _key(label) in strong_labels:
                    label = ""
                # A piece cut at its captions, or at a divider, is a cell
                # whatever its caption's case:
                # bc-soc-amalgamation captions two cells "PRIMARY EMAIL
                # ADDRESS | ALTERNATE EMAIL ADDRESS" on a page that otherwise
                # captions in mixed case, and both were thrown away as
                # headings (DESIGN.md §10.96). A heading does not split a row.
                # ...but only when EACH abutting cell is captioned at its own
                # start. A budget table's section heading ("PRODUCTION
                # EXPENSES") also sits over abutting cells, and captions only
                # the first: exempting it added seven headings as blanks on
                # nanaimo-culture-project-grant (§10.97).
                def captioned_at(cx):
                    return any(cx - 2 <= w[0] <= cx + 30 and 8 <= y - (w[1] + w[3]) / 2 <= 32
                               and sum(c.isalpha() for c in str(w[4])) >= 2 for w in words)
                cells_caps = caps_common or (
                    _R.on("split-caption-not-heading")
                    and ((y, x0, x1) in caption_cut
                         or (captioned_at(x0) and any(
                             abs(oy - y) < 1.0 and (abs(ox0 - x1) <= 3 or abs(ox1 - x0) <= 3)
                             and captioned_at(ox0) for oy, ox0, ox1 in rules))))
                # A dotted leader running into the rule makes it an amount
                # box, whatever the label reached for: on the T1044 scans
                # lines 100 and 120 sit 12-15 pt under "Part 2 - Amounts
                # received" / "Part 4 - Remuneration", took those headings as
                # their labels, and were dropped as dividers (§10.99).
                led = _R.on("leader-not-divider") and any(
                    y - 16 <= (w[1] + w[3]) / 2 <= y and -2 <= x0 - w[2] <= 40
                    and _is_leader(w[4]) for w in words)
                if _R.on("section-divider") and not led and self._is_section_divider(
                        label, slot, page, caps_are_captions=cells_caps):
                    continue
                if _R.on("paragraph-rule") and self._is_paragraph_rule(slot, words):
                    # A note is not a question. The CRA forms rule off their
                    # instruction blocks - "Note: If you are a non-resident
                    # corporation...", "** Except for a corporation that
                    # is...", bulleted mailing addresses - and a line under a
                    # sentence is the sentence's rule, not a place to write.
                    continue
                if _R.on("cell-top") and self._is_cell_top(verticals, y, x0, x1):
                    # You write on the line UNDER a cell, not on its lid. The
                    # CRA T1235's first row is the top border of a table 378
                    # points tall, and its nine 48-point segments were offered
                    # as nine blanks - which is why that form scored 0.056:
                    # the scan sees one long run where the reference had
                    # invented nine.
                    continue
                if label and not weak:
                    strong_labels.add(_key(label))
                right = self._right_bound(verticals, anchor_x, y - 4,
                                          max(slot.x1, anchor_x + 60))
                # ... but never over the top of the next cell. The CRA
                # T1044's totals rows carry two columns on one line,
                # x411-489 and x510-588; stretching the first to the page
                # margin swallowed the second, which was then dropped as an
                # overlap. One rule's blank ends where the next one starts.
                after = [rx0 for ry, rx0, _rx1 in rules
                         if abs(ry - y) < 3.0 and rx0 >= x1 - 1]
                if after and _R.on("stop-at-next-cell"):
                    right = min(right, min(after))
                # ...nor over a cell that has a caption but no rule. The CRA
                # RC1 and T1044 rule "City | Province | Postal code" as two
                # lines and caption three cells; the second rule's stretch
                # ran on under "Postal or ZIP code" to the margin, and the
                # author's third cell was never offered (DESIGN.md §10.96).
                tail = None
                if right > x1 + 30 and _R.on("caption-stops-stretch"):
                    tail = self._unruled_cell(y, x1, right, words)
                    if tail is not None:
                        tail = (*tail, right)
                        right = max(slot.x1, tail[0] - 2.0)
                if right > slot.x1:
                    slot = self._pymupdf.Rect(slot.x0, slot.y0, right, slot.y1)
                # If the caption fills the cell, the cell is not a blank.
                # The BC company forms PRINT "BC" in the province cell, half
                # a point above the band the occupancy test reads, so it was
                # taken for a caption and the twenty points left over were
                # offered as somewhere to write.
                if tail is not None:
                    tx0, tlabel, tx1 = tail
                    cell = self._pymupdf.Rect(tx0 - 2.0, slot.y0, tx1, slot.y1)
                    if cell.width > 30 and not self._is_occupied(
                            cell, words, min_chars=min_chars):
                        add(page, tlabel, cell, cell.x0, baseline)
                if _R.on("caption-fills-cell") and self._caption_fills_cell(
                        slot, anchor_x):
                    continue
                if _R.on("tick-inside-cell") and self._tick_inside_cell(
                        slot, anchor_x, box_rects):
                    continue          # this cell is answered by ticking
                # ...and so is a cell with a tick box against its left edge.
                # "Yes [] No []" rules a line under each choice, and on the
                # Halifax grants form the scan rung was offering the space
                # beside every one of them - ten blanks on one page - as
                # somewhere to write.
                if _R.on("tick-at-left-edge") and self._tick_at_left_edge(
                        slot, box_rects):
                    continue
                add(page, label, slot, anchor_x, baseline)

            if _R.on("underscore-blanks"):
                for label, rect, write_x, baseline in self._underscore_slots(page, words):
                    add(page, label, rect, write_x, baseline)

            for label, rect in page_boxes:
                add(page, label, rect, rect.x0, rect.y1 - 1.5,
                    kind=FieldKind.CHECKBOX)

        # An INSTRUCTION page is not a form page. Grant packages bundle their
        # guidelines with their form - SSHRC's institutional grant runs nine
        # pages of instructions, worked examples and code tables before the
        # form starts - and Forma, run end to end on a printed copy, wrote
        # "KRAS" three times into the header of a worked example and "S0071882"
        # on a section rule. Nine instruction pages carry no author box at all.
        #
        # What tells them apart is the document's OWN contrast: SSHRC's form
        # pages run 2-8 words per blank, its instruction pages 39-409. A
        # global threshold could not see that - a dense CRA page legitimately
        # carries 82 words per blank - so each page is judged against the
        # median of its own document's form pages, and a document with no
        # page dense enough to calibrate against is left alone. Measured over
        # the corpus's printed forms: 42 phantom blanks removed, 2 real author
        # boxes lost (and one "for office use" box), all six SSHRC
        # instruction pages caught. Vector pages and text blanks only, because
        # that is all the measurement covers.
        if _R.on("instruction-page") and not self.scanned:
            per_page: dict[int, int] = {}
            for f in fields:
                if f.kind is not FieldKind.CHECKBOX:
                    per_page[f.page] = per_page.get(f.page, 0) + 1
            dense = [page_words.get(pg, 0) / n for pg, n in per_page.items()
                     if n >= _FORM_PAGE_BLANKS]
            if dense:
                dense.sort()
                mid = len(dense) // 2
                base = (dense[mid] if len(dense) % 2
                        else (dense[mid - 1] + dense[mid]) / 2)
                prose_pages = {
                    pg for pg, n in per_page.items()
                    if n < _FORM_PAGE_BLANKS
                    and page_words.get(pg, 0) / n >= _INSTRUCTION_RATIO * max(base, 1.0)}
                if prose_pages:
                    gone = {f.key for f in fields if f.page in prose_pages
                            and f.kind is not FieldKind.CHECKBOX}
                    fields = [f for f in fields if f.key not in gone]
                    for key in gone:
                        self._slots.pop(key, None)

        # A banner is not three questions. The CRA RC1 rules its page header
        # in three pieces - "Part A3 - Business information" sits to the left
        # of all of them and captions all of them - and a caption can only
        # answer one blank. Three or more rules stacked inside a line and a
        # half, all claiming one caption, are a heading band.
        page_width = max((self.doc[i].rect.width
                          for i in range(self.doc.page_count)), default=612.0)
        stacked: dict[tuple[int, str], list[FormField]] = {}
        for f in fields:
            # Tick boxes are exempt: "Yes / No / Not applicable" is three
            # boxes sharing one question, which is the normal shape of a
            # choice and not a banner at all. Applying this to them cost the
            # corpus eighteen real tick boxes.
            if not f.label or f.kind is FieldKind.CHECKBOX:
                continue
            stacked.setdefault((f.page, _key(f.label)), []).append(f)
        banner: set[str] = set()
        for group in stacked.values():
            if len(group) < 3:
                continue
            ys = sorted(self._slots[g.key]["baseline"] for g in group)
            if ys[-1] - ys[0] > 15.0:
                continue
            # A banner spans the PAGE. Once captions were read in reading
            # order (§10.71) three cells of one tax schedule row legitimately
            # shared one caption - "dividends from non-connected corporations
            # (amount 2J from Schedule 3)" - and this rule deleted all three
            # real boxes. The scramble had been hiding the collision by
            # giving them three different wrong names. A heading band runs
            # most of the way across; a column of cells sharing a question
            # does not.
            rects = [self._slots[g.key]["rect"] for g in group]
            # Rows of a table that took their cuts from its caption row
            # (stacked-row-cuts) share whatever the OCR read beside them -
            # t2200's "$" came back "Bo" on every row - and are cells, not a
            # heading band: at 300 dpi this rule deleted four of them
            # (DESIGN.md §10.98).
            if _R.on("stacked-not-banner") and all(
                    (self._slots[g.key]["page"], round(r.x0), round(r.y1)) in table_rows
                    for g, r in zip(group, rects)):
                continue
            # A banner is STACKED - rules over one another. Three cells SIDE
            # BY SIDE that OCR happened to give one garbled caption ("aMo" on
            # bc-soc-amalgamation at 150 dpi) are a row, and this rule deleted
            # all three once their baselines were placed correctly (§10.101).
            if _R.on("banner-needs-stacking") and not any(
                    min(a.x1, b.x1) - max(a.x0, b.x0)
                    > 0.5 * min(a.x1 - a.x0, b.x1 - b.x0)
                    for i, a in enumerate(rects) for b in rects[i + 1:]):
                continue
            span = max(r.x1 for r in rects) - min(r.x0 for r in rects)
            if span >= 0.5 * page_width:
                banner.update(g.key for g in group)
        if banner and _R.on("banner"):
            fields = [f for f in fields if f.key not in banner]
            for key in banner:
                self._slots.pop(key, None)

        if not fields:
            raise NotFillable(
                f"{self.source_path.name} has a text layer but no blank lines Forma "
                "could identify. It may use boxes or a table layout that this "
                "channel does not read yet."
            )
        verdict = self._prose_check(fields)
        if verdict and not self.prose_ok:
            raise NotFillable(
                f"{self.source_path.name} does not look like a form: {verdict}. "
                "Forma would be drawing answers onto prose. If it really is a "
                "form, re-run with prose_ok=True (CLI: --force-flat)."
            )
        title = (self.doc.metadata or {}).get("title") or self.source_path.stem
        return FormSpec(fingerprint="", channel="flat", source=str(self.source_path),
                        title=_clean(title), fields=fields,
                        meta={"pages": self.doc.page_count, "overlay": True,
                              "verification": "text-layer re-extraction"})


    # ---- predicates extracted from resolve() so each rule is one named
    # function (flat_rules.RULES records which). Logic unchanged.

    @staticmethod
    def _in_margin(baseline: float, page) -> bool:
        """Nothing is written in the margin. Of 2,991 author boxes, NOT ONE
        sits within 14pt of the top or bottom of its page."""
        return baseline < 14.0 or baseline > page.rect.height - 14.0

    @staticmethod
    def _caption_fills_cell(slot, anchor_x: float) -> bool:
        """The BC company forms PRINT "BC" in the province cell; the twenty
        points left over are not somewhere to write."""
        writable = slot.x1 - anchor_x
        return (anchor_x > slot.x0 + 2 and writable < 30.0
                and writable < 0.45 * max(slot.x1 - slot.x0, 1.0))

    @staticmethod
    def _tick_inside_cell(slot, anchor_x: float, box_rects) -> bool:
        """A cell holding a tick box is answered by ticking."""
        return any(anchor_x - 2 <= b.x0 and b.x1 <= slot.x1 + 2
                   and slot.y0 - 4 <= (b.y0 + b.y1) / 2 <= slot.y1 + 2
                   for b in box_rects)

    @staticmethod
    def _tick_at_left_edge(slot, box_rects) -> bool:
        """"Yes [] No []" rules a line under each choice; the space beside a
        tick box belongs to the tick."""
        return any(slot.x0 - 14 <= b.x1 <= slot.x0 + 4
                   and slot.y0 - 4 <= (b.y0 + b.y1) / 2 <= slot.y1 + 4
                   for b in box_rects)

    # A representative glyph width: measuring "n" alone flatters a value full
    # of "m" and "W", and measuring "W" starves an ordinary sentence. The
    # average over a mixed sample is what a real answer costs per character.
    _SAMPLE = "the quick brown fox jumps over 1234567890 ABCDEFGH"

    def _fits_in(self, rect, write_x: float) -> int:
        """Characters that fit between the write point and the blank's end."""
        avail = rect.x1 - write_x - _PAD
        if avail <= 2.0:
            return 0
        per_char = (self._pymupdf.get_text_length(
            self._SAMPLE, fontname=self.fontname, fontsize=_MIN_FONT)
            / len(self._SAMPLE))
        if per_char <= 0:
            return 0
        n = int(avail / per_char)
        # Above a couple of hundred characters the blank is not a constraint
        # worth quoting at a person, and saying "at most 431 characters" is
        # noise in a question.
        return n if 0 < n <= 200 else 0

    def _words(self, page):
        """Words, from the text layer or from OCR when there isn't one."""
        if not self.scanned:
            return page.get_text("words")
        scan = self._scan(page)
        pymupdf = self._pymupdf
        # OCR the CLEANED, DESKEWED image rather than the raw page. Handing
        # Tesseract the original scan is what produced "SPS" and "OG Ow AAS"
        # instead of "Name" and "Address".
        clean = pymupdf.Pixmap(pymupdf.csGRAY, scan.gray.shape[1], scan.gray.shape[0],
                               scan.gray.tobytes(), False)
        tmp = pymupdf.open()
        tpage = tmp.new_page(width=page.rect.width, height=page.rect.height)
        tpage.insert_image(tpage.rect, pixmap=clean)
        try:
            tp = tpage.get_textpage_ocr(dpi=self.ocr_dpi, full=True)
            raw = tpage.get_text("words", textpage=tp)
        except Exception as exc:
            raise NotFillable(
                f"OCR failed on {self.source_path.name}: {exc}. Tesseract must be "
                "installed and TESSDATA_PREFIX set."
            ) from exc
        finally:
            tmp.close()

        out = []
        for w in raw:
            if _is_ocr_noise(w[4]):
                # Tesseract still turns JPEG ringing along a rule into a stray
                # letter; those make every blank look already-occupied.
                continue
            if _R.on("rule-ink-token") and _is_rule_ink(w[4]):
                # ...and reads a printed amount box's own rule as "—_—" (the
                # T1044's lines 100, 110 and 120). As a word it blocked the
                # label search, so the rule took the Part heading far above
                # and was dropped as a section divider, or it joined the
                # dotted leader into a "sentence" (DESIGN.md §10.99).
                continue
            x0, y0 = self._deskewed_pt_to_page(scan, w[0], w[1])
            x1, y1 = self._deskewed_pt_to_page(scan, w[2], w[3])
            out.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1),
                        w[4], w[5], w[6], w[7]))
        return out

    def _scan(self, page):
        """Cleaned, deskewed view of a scanned page (cached)."""
        if page.number in self._scans:
            return self._scans[page.number]
        import numpy as np

        from .. import scanprep
        pymupdf = self._pymupdf
        pix = page.get_pixmap(dpi=self.ocr_dpi, colorspace=pymupdf.csGRAY)
        gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width).copy()
        scan = scanprep.prepare(gray, 72.0 / self.ocr_dpi)
        self._scans[page.number] = scan
        return scan

    @staticmethod
    def _deskewed_pt_to_page(scan, x_pt: float, y_pt: float):
        return scan.to_page(x_pt / scan.scale, y_pt / scan.scale)

    def _raster_rules(self, page):
        """Find write-on lines in a SCAN, where the rules are pixels.

        Runs on the cleaned, DESKEWED ink mask: on a tilted page a full-width
        rule drifts several pixels vertically from end to end and is never a
        long run inside any single row, which is why raw-pixel detection found
        almost nothing on a realistic scan.
        """
        import numpy as np

        scan = self._scan(page)
        # A rule that a global threshold dropped is still a rule: the BC
        # co-operative forms draw their table rows as 0.25-point strokes,
        # which land around grey 120 on grey 165 paper after a scan and so
        # never reach the ink mask. `faint` carries them.
        ink = scan.ink
        # Faint rules are a SEPARATE source, not extra ink: the ink mask also
        # decides where tick boxes are, which runs are text and where a row
        # splits at its verticals, and widening it there broke all three.
        faint = getattr(scan, "faint", None)
        # ...and one too faint to see pixel by pixel, found along its length.
        # Same standing as `faint` - it may FIND a rule, never move a kept one
        # - but its own, longer minimum (see _ALONG_MIN_PT).
        along = (getattr(scan, "faint_long", None)
                 if _R.on("faint-rules-along") else None)
        if along is not None and along.shape != ink.shape:
            along = None
        h, w = ink.shape
        min_run = int(_MIN_RULE_WIDTH / scan.scale)
        gap_px = max(int(_RULE_GAP_PT / scan.scale), 1)
        band_px = max(int(_RULE_BAND_PT / scan.scale), 1)

        def runs_in(source, least: int | None = None) -> list[tuple[int, int, int]]:
            least = min_run if least is None else least
            out = []
            for y in range(h):
                row = source[y]
                if row.sum() < least:
                    continue
                # run-length encode this row's ink
                idx = np.flatnonzero(
                    np.diff(np.concatenate(([0], row.view(np.int8), [0]))))
                for a, b in zip(idx[::2], idx[1::2]):
                    if b - a >= least:
                        out.append((y, int(a), int(b)))
            return out

        solid_runs = runs_in(ink)
        segments: list[tuple[int, int, int, bool]] = [
            (y, a, b, True) for y, a, b in solid_runs]
        if faint is not None:
            by_row: dict[int, list[tuple[int, int]]] = {}
            for y, a, b in solid_runs:
                by_row.setdefault(y, []).append((a, b))
            for y, a, b in runs_in(ink | faint):
                # A faint detection may FIND a rule the threshold dropped; it
                # may not move one the threshold kept. The contrast test also
                # fires on the pale continuation of a table border, and two
                # T2 rules were dragged 11 and 16 points to the left - far
                # enough to be a different blank, and to start writing an
                # answer in the neighbouring cell.
                near = [r for dy in range(-band_px, band_px + 1)
                        for r in by_row.get(y + dy, ())]
                if any(min(b, rb) - max(a, ra) > 0.2 * min(b - a, rb - ra)
                       for ra, rb in near):
                    continue
                segments.append((y, a, b, False))
        if along is not None:
            by_row2: dict[int, list[tuple[int, int]]] = {}
            for y, a, b, _s in segments:
                by_row2.setdefault(y, []).append((a, b))
            for y, a, b in runs_in(ink | along,
                                   int(_ALONG_MIN_PT / max(scan.scale, 1e-6))):
                near = [r for dy in range(-band_px, band_px + 1)
                        for r in by_row2.get(y + dy, ())]
                if any(min(b, rb) - max(a, ra) > 0.2 * min(b - a, rb - ra)
                       for ra, rb in near):
                    continue
                segments.append((y, a, b, False))

        # Collapse the segments into rules. A single printed line arrives as
        # SEVERAL runs at slightly different rows - JPEG ringing breaks it, and
        # residual skew shifts it a pixel - so a greedy "merge into the first
        # group that fits" pass left fragments stranded as separate blanks
        # (a 526pt rule plus phantom 103pt and 51pt slivers sitting on top of
        # it). Band by row first, then union overlapping intervals inside the
        # band, which is order-independent.
        merged: list[list[int]] = []
        segments.sort()
        band: list[tuple[int, int, int]] = []
        band_start = None

        def row_of(ys: list[tuple[int, bool]]) -> int:
            """Where to say the line is.

            Solid ink wins over a faint detection. The contrast test that
            finds a quarter-point rule also fires a pixel or two either side
            of a PRINTED one, and letting those rows into the median dragged
            two T2 rules 15 and 21 points off the line they sit on - far
            enough to stop being the same blank.
            """
            solid = [y for y, is_ink in ys if is_ink] or [y for y, _ in ys]
            return int(sorted(solid)[len(solid) // 2])

        def flush(band):
            if not band:
                return
            intervals = sorted((x0, x1, y, solid) for y, x0, x1, solid in band)
            cur_x0, cur_x1 = intervals[0][0], intervals[0][1]
            ys = [(intervals[0][2], intervals[0][3])]
            for x0, x1, y, solid in intervals[1:]:
                if x0 <= cur_x1 + gap_px:
                    cur_x1 = max(cur_x1, x1)
                    ys.append((y, solid))
                else:
                    merged.append([row_of(ys), cur_x0, cur_x1])
                    cur_x0, cur_x1, ys = x0, x1, [(y, solid)]
            merged.append([row_of(ys), cur_x0, cur_x1])

        for y, x0, x1, solid in segments:
            if band_start is None or y - band_start <= band_px:
                if band_start is None:
                    band_start = y
                band.append((y, x0, x1, solid))
            else:
                flush(band)
                band, band_start = [(y, x0, x1, solid)], y
        flush(band)

        rules = []
        for y, x0, x1 in merged:
            if self._looks_like_text_row(ink, y, x0, x1):
                continue
            for a, b in self._split_at_verticals(
                    ink, y, x0, x1, min_run, scan.scale,
                    faint_v=getattr(scan, "faint_v", None)
                    if _R.on("faint-dividers") else None):
                px0, py = scan.to_page(a, y)
                px1, _ = scan.to_page(b, y)
                rules.append((round(py, 1), round(min(px0, px1), 1),
                              round(max(px0, px1), 1)))
        return sorted(rules)



    @staticmethod
    def _caption_pieces(band, y, x0, x1, height):
        """The pieces a caption row cuts one rule into, or None."""
        band = sorted(band, key=lambda w: w[0])
        if len(band) < 2:
            return None
        mids = [height(w) for w in band]
        if max(mids) - min(mids) > 3.0:
            return None
        clusters = [[band[0]]]
        for w in band[1:]:
            if w[0] - clusters[-1][-1][2] > _CAPTION_GAP:
                clusters.append([w])
            else:
                clusters[-1].append(w)
        texts = [" ".join(str(w[4]) for w in c) for c in clusters]
        # A caption that is itself a yes/no ANSWER labels a choice, not a
        # cell: rc1's "Yes | No" row was cut into two phantom blanks.
        if any(_boolish(t) is not None for t in texts):
            return None
        # A bare number is a CRA line number, not a caption: T1044's "107"
        # cut an amount row into two phantoms.
        if any(t.replace(" ", "").isdigit() for t in texts):
            return None
        if (len(clusters) < 2 or any(len(c) > 5 for c in clusters)
                or clusters[0][0][0] > x0 + 40.0):
            return None
        edges = [x0] + [c[0][0] - 1.5 for c in clusters[1:]] + [x1]
        if not all(b - a >= _MIN_VECTOR_RULE for a, b in zip(edges, edges[1:])):
            return None
        return [(y, round(a, 1), round(b, 1)) for a, b in zip(edges, edges[1:])]

    @staticmethod
    def _split_at_inline_captions(rules, words, straighten=None):
        """Cut a rule where a second caption sits ON it, mid-line.

        The BC Societies forms print "Contact Person ____ Telephone ____" as
        ONE rule with both captions standing on it, 13 pt up - under the band
        the caption split reads. The author boxes two cells, the second
        starting just after "Telephone"; the channel offered one 527-point
        blank, and on the 200 dpi scans the Telephone cell was lost on seven
        forms (DESIGN.md §10.97).

        A caption qualifies when it stands on the rule (up to 17 pt, measured
        level with the page), starts after at least 60 pt of empty rule, and
        leaves at least 100 pt to write in after it. The rule is cut where the
        caption starts; the caption becomes the piece's in-cell caption and
        its name. Returns the rules and {piece: caption}.
        """
        def up(w, y, x0):
            mid_x, mid_y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            if straighten is None:
                return y - mid_y
            return straighten(x0, y)[1] - straighten(mid_x, mid_y)[1]

        out: list[tuple[float, float, float]] = []
        named: dict[tuple[float, float, float], str] = {}
        for y, x0, x1 in rules:
            on = sorted((w for w in words
                         if 2 <= up(w, y, x0) < 17 and w[0] >= x0 - 2
                         and w[2] <= x1 + 2 and str(w[4]).strip()),
                        key=lambda w: w[0])
            # clusters of words a caption's gap apart
            clusters: list[list] = []
            for w in on:
                if clusters and w[0] - clusters[-1][-1][2] < _CAPTION_GAP:
                    clusters[-1].append(w)
                else:
                    clusters.append([w])
            cuts = []
            prev_end = x0
            for c in clusters:
                start, end = c[0][0], c[-1][2]
                text = " ".join(str(w[4]) for w in c)
                letters = [ch for ch in text if ch.isalpha()]
                # Measured, not assumed (§10.97): the first cut of this rule
                # offered 130 blanks for 10 author boxes. The phantoms were
                # letterhead lines ("Victoria BC V8W 9V3", "COOPERATIVE
                # ASSOCIATION ACT") and tick-option rows ("[] Partnership").
                # A caption that opens a cell is a few plain words - no
                # digits, not a title in capitals, no tick box - with room
                # after it to write.
                plain = (len(letters) >= 4 and any(ch.islower() for ch in letters)
                         and not any(ch.isdigit() for ch in text)
                         and not any(ch in text for ch in "[]|\uf0a8\u25a1\u2610"))
                if (start - prev_end >= 60 and x1 - end >= 100 and len(c) <= 4
                        and plain and start - x0 >= _MIN_VECTOR_RULE):
                    before = [w for w in on if w[2] <= start]
                    cuts.append((start - 2.0, " ".join(str(w[4]) for w in c),
                                 bool(before) and str(before[-1][4]).rstrip().endswith(".")))
                prev_end = end
            start, name = x0, None
            for c, caption, sentence in cuts + [(x1, None, False)]:
                piece = (y, round(start, 1), round(c, 1))
                # The rule's tail under a sentence ("...of the Act. ____
                # Specify: ____") was never a blank - the whole rule was
                # refused before the cut. Keep refusing that piece.
                if not sentence:
                    out.append(piece)
                if name:
                    named[piece] = name
                start, name = c, caption
        return sorted(out), named

    @staticmethod
    def _unruled_cell(y, x1, right, words):
        """Where a captioned cell with no rule of its own starts past `x1`.

        A caption in the band the channel reads captions from, starting past
        the rule's own end and a caption's gap clear of any word to its left,
        opens a cell. Returns (its x, its caption) or None.
        """
        line = [w for w in words
                if 17 <= y - (w[1] + w[3]) / 2 <= 32
                and sum(c.isalpha() for c in str(w[4])) >= 2]
        for w in sorted(line, key=lambda w: w[0]):
            if not (x1 + 2 <= w[0] <= right - 30):
                continue
            mid = (w[1] + w[3]) / 2
            if any(abs((o[1] + o[3]) / 2 - mid) < 3 and o[2] <= w[0]
                   and w[0] - o[2] < _CAPTION_GAP for o in words):
                continue                     # mid-phrase, not a cell's start
            text = [w[4]]
            end = w[2]
            for o in sorted(words, key=lambda o: o[0]):
                if (abs((o[1] + o[3]) / 2 - mid) < 3 and o[0] > w[0]
                        and o[0] - end < _CAPTION_GAP):
                    text.append(o[4]); end = o[2]
            return w[0], " ".join(str(t) for t in text)
        return None

    @staticmethod
    def _split_at_captions(rules, words, straighten=None):
        """Cut a rule where each of the captions printed above it begins.

        The BC Registries forms rule a names row once - LAST NAME | FIRST
        NAME | MIDDLE NAME - with nothing drawn between the cells, and the
        form's author boxes each caption's cell. Nothing on the page marks
        where one blank ends except the captions, and they mark it precisely:
        on bc-com-amalgamation the author's cells start at x42, 274 and 429
        and the captions at x43.2, 275.5 and 430.0. Measured on the corpus's
        printed forms, 211 author cells across 24 forms were lost to rows like
        this (DESIGN.md §10.91).

        Only a row of CAPTIONS qualifies: every cluster on one line, in the
        band the channel already reads captions from, each short, separated
        by a wide gap, the first starting near the rule's own start, and no
        piece narrower than a rule can be.
        """
        out: list[tuple[float, float, float]] = []
        made: set[tuple[float, float, float]] = set()
        split: dict[tuple[float, float, float], list] = {}
        stacked: set[tuple[float, float, float]] = set()

        def up(w, y, x0):
            """How far above the rule a word sits, measured level with the page."""
            mid_x, mid_y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            if straighten is None:
                return y - mid_y
            return straighten(x0, y)[1] - straighten(mid_x, mid_y)[1]

        for y, x0, x1 in rules:
            # The band the channel already labels from. Reaching further (to
            # 45 pt, for tall cells whose captions sit ~40 pt up) was measured
            # and made things WORSE - 2,696 author boxes matched against 2,703 -
            # because the extra words broke the one-line and first-caption
            # tests on rows this band splits correctly (DESIGN.md §10.92).
            # Noise is not a caption. On a 150 dpi scan OCR reads stray marks
            # in the caption band as `7" *""` and a dash; each became a second
            # "caption", the rule was cut there, and the sliver knocked the
            # real neighbouring cell out through the shared-paper rule - three
            # author boxes lost on bc-es-talent-agency and
            # bc-es-parent-declaration. A caption has at least two letters.
            # Bare numbers stay, so the line-number veto below still sees them.
            def captionish(w):
                t = str(w[4]).strip()
                return sum(c.isalpha() for c in t) >= 2 or t.isdigit()

            def own_row(w, y=y, x0=x0, x1=x1):
                """No other rule lies between this word and this rule."""
                mid = (w[1] + w[3]) / 2
                return not any(mid < ry < y - 0.5
                               and min(rx1, x1) - max(rx0, x0) > 0
                               for ry, rx0, rx1 in rules)

            pieces = FlatPdfChannel._caption_pieces(
                [w for w in words if 17 <= up(w, y, x0) <= 32 and captionish(w)
                 and w[0] >= x0 - 2 and w[2] <= x1 + 2],
                y, x0, x1, lambda w: up(w, y, x0))
            if pieces is None and _R.on("tall-caption-band"):
                # A TALL cell puts its caption near its lid, 35-40 pt above
                # the floor: 48 of the 66 cells that still had a caption at
                # their start and were not split sat in 32-45 pt (§10.95).
                # Widening the band outright was measured and made things
                # worse, because the extra words broke rows the 17-32 band
                # splits correctly - so this is a FALLBACK, tried only when
                # that band yields no split, and only on words with no other
                # rule between them and this one.
                pieces = FlatPdfChannel._caption_pieces(
                    [w for w in words if 32 < up(w, y, x0) <= 45 and captionish(w)
                     and own_row(w) and w[0] >= x0 - 2 and w[2] <= x1 + 2],
                    y, x0, x1, lambda w: up(w, y, x0))
            if pieces is None and _R.on("nearest-caption-line"):
                # A heading printed just above a caption row shares its band:
                # bc-coop-incorporation's "COMPLETING PARTY STATEMENT" sits
                # 29.5 pt over the rule and its FIRST | MIDDLE | LAST NAME
                # captions 18.7 pt, so the band spans two lines and the
                # one-line test refused the row on the 200 dpi scan
                # (DESIGN.md §10.98). Retry on the line nearest the rule.
                near = [w for w in words if 17 <= up(w, y, x0) <= 32 and captionish(w)
                        and w[0] >= x0 - 2 and w[2] <= x1 + 2]
                if near:
                    low = min(up(w, y, x0) for w in near)
                    # ...only under ONE heading. The first version also cut
                    # the letterhead rules - "BRITISH COLUMBIA | Cooperative
                    # Association Act", "Stn Prov Govt | Courier Address" -
                    # and cost 8 author boxes on two scans (§10.98). A heading
                    # is one cluster; a letterhead's upper line is several.
                    upper = sorted((w for w in near if up(w, y, x0) > low + 3.0),
                                   key=lambda w: w[0])
                    heads = sum(1 for a, b in zip([None] + upper, upper)
                                if a is None or b[0] - a[2] > _CAPTION_GAP)
                    if heads <= 1:
                        pieces = FlatPdfChannel._caption_pieces(
                            [w for w in near if up(w, y, x0) <= low + 3.0],
                            y, x0, x1, lambda w: up(w, y, x0))
            if pieces:
                out.extend(pieces)
                made.update(pieces)
                split[(y, x0, x1)] = pieces
            else:
                out.append((y, x0, x1))
        if _R.on("stacked-row-cuts"):
            # A table of rows under ONE caption row: bc-com-director-change
            # prints FIRST NAME | MIDDLE NAME | LAST NAME once and rules three
            # full-width lines 18.5 pt apart beneath it. The top line splits
            # at the captions, the bottom one at its dividers, and the middle
            # line - no caption of its own, a rule between it and them - was
            # offered as one 526-point blank over three author cells
            # (DESIGN.md §10.96). A rule directly under a split rule, the
            # same width and with nothing printed between, takes its cuts.
            for y, x0, x1 in sorted(rules):
                if (y, x0, x1) in split:
                    continue
                # On a scan the same table's rules do not end at the same
                # point: t2200's first row reads x63-455 at 150 dpi and the
                # rows under it x62-470, and the "$" printed just left of the
                # cell grazes the rule's end ("Bo", x50). Measured in §10.98,
                # the rows still take the cut when the rules overlap by 90%
                # and every cut falls well inside this one, and a word blocks
                # only if it stands over the rule, not beside it.
                loose = _R.on("stacked-row-scan-tolerance")

                def same_width(ax0, ax1):
                    if abs(ax0 - x0) <= 3 and abs(ax1 - x1) <= 3:
                        return True
                    if not loose:
                        return False
                    lap = min(ax1, x1) - max(ax0, x0)
                    return lap >= 0.9 * max(ax1 - ax0, x1 - x0)

                above = [(ay, ax0, ax1) for (ay, ax0, ax1) in split
                         if 10 <= y - ay <= 30 and same_width(ax0, ax1)]
                if not above:
                    continue
                ay = max(a[0] for a in above)
                src = split[next(a for a in above if a[0] == ay)]
                if loose and not all(x0 + _MIN_VECTOR_RULE <= px0 <= x1 - _MIN_VECTOR_RULE
                                     for _py, px0, _px1 in src[1:]):
                    continue
                # ...and a "word" 400 pt wide in two letters is the rule's own
                # ink read by OCR ("Bo", x50-466), not something printed.
                def printed(w):
                    if not loose:
                        return w[2] > x0 and w[0] < x1
                    n = max(len(str(w[4]).strip()), 1)
                    return (x0 < (w[0] + w[2]) / 2 < x1
                            and (w[2] - w[0]) / n <= 25.0)
                if any(ay < (w[1] + w[3]) / 2 < y and printed(w) for w in words):
                    continue
                if any(ay + 0.5 < ry < y - 0.5 and min(rx1, x1) - max(rx0, x0) > 0
                       for ry, rx0, rx1 in rules):
                    continue
                pieces = [(y, x0 if i == 0 else px0, x1 if i == len(src) - 1 else px1)
                          for i, (_py, px0, px1) in enumerate(src)]
                out.remove((y, x0, x1))
                out.extend(pieces)
                made.update(pieces)
                stacked.update(pieces)
                split[(y, x0, x1)] = pieces
        return sorted(out), made, stacked

    @staticmethod
    def _cut_at_cell_dividers(found, verticals):
        """Cut a row's rule where a cell divider is bounded BY that rule.

        §10.43 tried cutting at every vertical that crossed a rule and it was
        a disaster - bc-coop-director-change went from 1.000 to 0.475 -
        because a table's full-height column borders cross every row line in
        it, and you write across those rows.

        A cell divider is different and the difference is measurable: it
        STARTS or ENDS at this rule, because it belongs to the cell above or
        below. Thirteen of the twenty-one boxes the RC1's author drew inside
        Forma's row-spanning slots have such a divider at both ends.
        """
        # ...and cut a GRID at its column borders, which §10.43 could not do
        # because it asked the question of one rule at a time. A column
        # border runs the whole table, so it starts and ends at no interior
        # row - and the BC extraprovincial annual report's directors table
        # (seven rows of five cells) arrived as seven 568-point blanks, one
        # author box matched per row and thirty missed.
        #
        # What tells a grid from the full-height borders of §10.43's
        # disaster is measurable, and measured on both forms: three or more
        # rules sharing one span at an even pitch, with verticals spanning
        # the whole run. bc-xca-annual-report has 5 such rules at a 24pt
        # pitch with 4 verticals through them; bc-coop-director-change, the
        # form that fell to 0.475, has none through its widest span and a
        # pitch of 112.8, 17.9, 17.9.
        by_span: dict[tuple[int, int], list[float]] = {}
        for y, x0, x1 in found:
            by_span.setdefault((round(x0), round(x1)), []).append(y)
        grid_cuts: dict[tuple[int, int, float], list[float]] = {}
        for (sx0, sx1), ys in by_span.items():
            ys = sorted(ys)
            # RUNS, not the whole span. A page rules its header and its
            # footer to the same width as its table, and folding those into
            # one group made the pitch wildly uneven, so the table was never
            # recognised - the isolated function cut all thirty cells while
            # the real page cut none.
            run = [ys[0]]
            for a, b in zip(ys, ys[1:]):
                gap = b - a
                even = (len(run) < 2
                        or abs(gap - (run[-1] - run[-2])) <= 2.5)
                if even and gap <= 60.0:
                    run.append(b)
                    continue
                _grid_run(run, sx0, sx1, verticals, grid_cuts)
                run = [b]
            _grid_run(run, sx0, sx1, verticals, grid_cuts)

        out = set()
        for y, x0, x1 in found:
            local = ([vx for vx, vy0, vy1 in verticals
                      if x0 + _MIN_VECTOR_RULE <= vx <= x1 - _MIN_VECTOR_RULE
                      and (vy1 - vy0) >= 6.0
                      and (abs(vy1 - y) <= 3.0 or abs(vy0 - y) <= 3.0)]
                     if _R.on("cell-divider-cut") else [])
            grid = ([c for (gx0, gx1, gy), cols in grid_cuts.items()
                     if (gx0, gx1) == (round(x0), round(x1))
                     and abs(gy - y) < 1e-6 for c in cols]
                    if _R.on("grid-column-cut") else [])
            cuts = sorted(set(local + grid))
            start = x0
            for c in cuts:
                if c - start >= _MIN_VECTOR_RULE:
                    out.add((y, round(start, 1), round(c, 1)))
                    start = c
            out.add((y, round(start, 1), round(x1, 1)))
        return out

    def _is_paragraph_rule(self, slot, words) -> bool:
        """Does this rule sit under a sentence rather than a caption?

        A caption is short and names a thing; a note is long and says
        something. Measured rather than guessed: the longest real caption in
        the corpus runs about fifty characters, so eighty characters of text
        lying INSIDE the rule's own span - not to its left, where captions
        live - is prose.
        """
        band = sorted((w for w in words
                       if slot.y0 - 16 <= (w[1] + w[3]) / 2 <= slot.y1),
                      key=lambda w: w[0])
        inside = [w for w in band if w[0] >= slot.x0 - 2 and w[2] <= slot.x1 + 2]
        if not inside:
            return False
        # A sentence does not stop at the edge of the blank. The BC registries
        # header prints its address block across the page, and the part of it
        # that happens to lie inside one rule - "9V3 Victoria BC V8W 3E6" -
        # is short enough to pass for a caption. Grow the run outwards while
        # the words keep touching, and judge the sentence, not the fragment.
        first = band.index(inside[0])
        last = band.index(inside[-1])
        while first > 0 and band[first][0] - band[first - 1][2] < 12:
            first -= 1
        while last + 1 < len(band) and band[last + 1][0] - band[last][2] < 12:
            last += 1
        # A leader is not prose. "Gifts . . . . . . . . . . . ." is a caption
        # plus a run of dots carrying the eye to the amount box; counting the
        # dots made every totals line on the T1044 look like a paragraph and
        # cost four real blanks.
        fragment = _LEADER.sub(" ", " ".join(str(w[4]) for w in inside)).strip()
        run = _LEADER.sub(" ", " ".join(
            str(w[4]) for w in band[first:last + 1])).strip()

        def reads_like_prose(text: str) -> bool:
            return "." in text or text.lstrip().startswith(("Note", "*", "•"))

        if len(fragment) >= 80 and reads_like_prose(fragment):
            return True
        # A hundred and twenty ACROSS the blank is prose too, and the higher
        # bar matters: a row of captions ("City   Province   Postal code")
        # also joins up when the run is grown, and at eighty it cost seven
        # real blanks.
        # Growing the run is a SCAN reading. On a vector page the fragment is
        # whole and the other rejections (capitals, stroke weight, the
        # caption's own case) are available; applying it there cost seven
        # real blanks for four wrong ones.
        # A hundred and twenty across the blank on a SCAN, where OCR splits
        # the sentence into fragments and the other rejections are not
        # available; a hundred and seventy on a vector page, where they are.
        # Measured on 50 forms: at 120 the vector reading loses six real
        # blanks to gain eleven, at 170 it loses none and gains four.
        return len(run) >= (120 if self.scanned else 170) and reads_like_prose(run)

    @staticmethod
    def _is_cell_top(verticals, y: float, x0: float, x1: float) -> bool:
        """Is this rule the LID of a tall cell rather than a line to write on?

        A write-on rule has paper above it and nothing hanging below. The top
        border of a table column has verticals descending from both of its
        ends, often for the whole height of the page.
        """
        def lid_post(x: float) -> bool:
            # starts AT this rule (nothing above it) and runs well below:
            # an interior row separator has verticals passing through it,
            # and the row above that separator is a real place to write.
            return any(abs(vx - x) < 6 and y - 4 <= vy0 <= y + 4 and vy1 - y > 25
                       for vx, vy0, vy1 in verticals)

        def arrives(x: float) -> bool:
            # a cell hanging from ABOVE ends its border at this rule
            return any(abs(vx - x) < 6 and abs(vy1 - y) < 4 and (vy1 - vy0) > 6
                       for vx, vy0, vy1 in verticals)

        # A lid has a cell below it and nothing above. Every interior line of
        # a stacked table is the lid of one row AND the floor of the next, and
        # the floor is where people write: the CRA RC1 draws each row as its
        # own stroked rectangle, so the borders below a line start at it -
        # and this test threw away the middle cell of every such row.
        return (lid_post(x0) and lid_post(x1)
                and not (arrives(x0) or arrives(x1)))

    @staticmethod
    def _split_at_verticals(ink, y: int, x0: int, x1: int,
                            min_run: int, scale_pt: float = 0.24,
                            faint_v=None) -> list[tuple[int, int]]:
        """Cut a long bottom edge into cells at the vertical borders crossing it.

        The vector rung splits a table row into cells by looking at the
        vertical rules; the raster rung did not, so a row carrying "Amount of
        non-cash gifts $ ____" and "Total amount of gifts $ ____" arrived as
        ONE 571-point blank spanning both. The merged shape is fillable in the
        sense that there is white paper there, but an answer written into it
        lands in whichever cell the anchor happens to pick - and the blank it
        is supposed to be cannot be matched to the one the vector rung sees.
        """
        import numpy as np

        h = ink.shape[0]
        reach = int(min_run * 0.45)               # about a cell height
        # Look BOTH ways. A divider rises from a cell's bottom edge and
        # descends from its top one, and looking only up missed the T1236,
        # whose amount column is divided by a border running from the rule
        # DOWN: two abutting rules ("...to line 300" | "$ ____") were read as
        # one 570-point blank, and neither of the two real cells matched.
        cuts: set[int] = set()
        # How far the ink has to reach from the rule to count as a divider.
        # NOT the whole probe band: the CRA T2's business-number row divides
        # its cells with strokes 12.5 points tall inside an 18-point band, so
        # requiring the column to be inked end to end found none of them and
        # four cells arrived as one. A third of a cell height, and at least
        # four points, is a divider; a speck of noise is not.
        need = max(int(reach * 0.65), int(4.0 / max(scale_pt, 1e-6)))
        for lo, hi, from_rule in ((max(y - reach, 0), y, "below"),
                                  (y + 1, min(y + 1 + reach, h), "above")):
            if hi - lo < 3:
                continue
            band = ink[lo:hi, x0:x1]
            if faint_v is not None and faint_v.shape == ink.shape:
                # A divider the global threshold dropped is still a divider.
                # Divider EVIDENCE only: the ink mask itself is not widened,
                # because it also decides tick boxes and text rows, and doing
                # that broke both. A letter's stem is short and never starts
                # at the rule, so the contiguity test below still rejects it.
                band = band | faint_v[lo:hi, x0:x1]
            if band.size == 0:
                continue
            # count contiguous ink in each column, starting AT the rule
            ordered = band[::-1] if from_rule == "below" else band
            reach_px = np.cumprod(ordered, axis=0).sum(axis=0)
            # Either signal will do. Contiguity from the rule finds a SHORT
            # divider; the old end-to-end density finds a long one that a
            # scan has broken in the middle. Requiring contiguity alone cost
            # the T1236 four cells, because its dividers arrive nicked.
            solid = band.mean(axis=0) > 0.8
            cuts.update(x0 + int(i)
                        for i in np.flatnonzero((reach_px >= need) | solid))
        cuts = sorted(cuts)
        if not cuts:
            return [(x0, x1)]
        pieces, start = [], x0
        prev = None
        for c in cuts + [x1]:
            if prev is not None and c - prev <= 2:
                prev = c
                continue
            if c - start >= min_run:
                pieces.append((start, min(c, x1)))
            start = c
            prev = c
        if x1 - start >= min_run:
            pieces.append((start, x1))
        return pieces or [(x0, x1)]

    @staticmethod
    def _looks_like_text_row(ink, y: int, x0: int, x1: int) -> bool:
        """Tell a write-on rule from the baseline of a line of prose.

        At scan resolution a blurred line of body text merges into a long dark
        run and passes a width test happily - which is why a page of dense
        instructions produced 30 phantom blanks. The discriminator is what sits
        directly ABOVE the run: a printed rule has white space over it (that is
        the point of it), whereas a text baseline has the bodies of the letters.
        """
        import numpy as np

        h = ink.shape[0]
        top = max(y - 9, 0)
        bottom = min(y + 10, h)
        above = ink[top:max(y - 2, top + 1), x0:x1]
        below = ink[min(y + 3, bottom - 1):bottom, x0:x1]
        if above.size == 0:
            return False
        if _R.on("double-rule-not-text"):
            # A DOUBLE underline is two rules 2 pt apart - 5.5 px at 200 dpi -
            # and each sits in the other's window: the T1044's totals boxes
            # were read as text rows and never offered (§10.99). A row the
            # ink covers almost end to end is a parallel rule, not the
            # bodies of letters; leave it out of both windows.
            above = above[above.mean(axis=1) < 0.9] if above.size else above
            below = below[below.mean(axis=1) < 0.9] if below.size else below
            if above.size == 0:
                return below.size > 0 and float(below.mean()) > 0.30
        above_density = float(above.mean())
        below_density = float(below.mean()) if below.size else 0.0
        # A caption printed to the LEFT of the blank does not count: the window
        # is restricted to the run's own span.
        return above_density > 0.22 or below_density > 0.30

    @staticmethod
    def _rows(words, tol: float = 3.0):
        """Group words into VISUAL rows.

        PyMuPDF's own line grouping splits at a font change, so a Wingdings
        checkbox glyph and the caption printed beside it land in different
        "lines" - which orphaned every box from its label. Bucketing by baseline
        instead keeps a visual row together whatever fonts it mixes.
        """
        rows: list[tuple[float, list]] = []
        for w in sorted(words, key=lambda w: (round(w[3], 1), w[0])):
            for base, bucket in rows:
                if abs(w[3] - base) <= tol:
                    bucket.append(w)
                    break
            else:
                rows.append((w[3], [w]))
        return [sorted(b, key=lambda w: w[0]) for _, b in rows]

    def _drawn_box_slots(self, page, words):
        """Tick boxes drawn as rectangles rather than typed as a glyph.

        The glyph reader below only sees boxes Word emitted as Wingdings text.
        A form laid out in a drawing program draws the square instead, and the
        CRA T1235 is full of them - eighteen Yes/No boxes on page one that
        Forma could not see at all until the scan rung went looking for
        squares and found what the vector rung had been walking past.
        """
        pymupdf = self._pymupdf
        rects: list[Any] = []
        seen: set[tuple[int, int]] = set()
        for drawing in page.get_drawings():
            # A tick box is an OUTLINE: stroked, with no fill or a white one.
            # A dark-filled square the same size is a section marker - the BC
            # co-operative annual report labels its sections with a black
            # square holding a white letter, and seven of those were being
            # offered as tick boxes. The scan rung already refused them,
            # because it checks whether the box is empty; the vector rung had
            # no such test.
            fill = drawing.get("fill")
            if fill and (sum(fill[:3]) / 3.0) < 0.75:
                continue
            for item in drawing["items"]:
                if item[0] != "re":
                    continue
                r = item[1]
                side = max(r.width, r.height)
                if not (_MIN_BOX_PT <= side <= _MAX_BOX_PT):
                    continue
                if abs(r.width - r.height) > side * 0.3:
                    continue
                key = (round(r.x0), round(r.y0))
                if key in seen:     # drawn twice: once filled, once stroked
                    continue
                seen.add(key)
                rects.append(pymupdf.Rect(r))
        sideways = self._text_is_sideways(page)
        return [(self._box_caption(rects, n, r, words, sideways=sideways), r)
                for n, r in enumerate(self._drop_combs(rects))]

    def _text_is_sideways(self, page) -> bool:
        """Is this page's text written down the page rather than across it?

        The CRA T1235 and T1236 are landscape forms laid out inside a portrait
        page: /Rotate is 0, but every line of text runs bottom-to-top. Nothing
        about the page announces this, and the caption search - "the words to
        the RIGHT of the box" - then picks up whatever happens to share a band
        of x, which is a different row of the table.
        """
        try:
            dirs: dict[tuple, int] = {}
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    d = tuple(round(v) for v in line.get("dir", (1, 0)))
                    dirs[d] = dirs.get(d, 0) + 1
            if not dirs:
                return False
            best = max(dirs, key=dirs.get)
            return abs(best[1]) > abs(best[0])
        except Exception:
            return False

    @staticmethod
    def _drop_combs(rects: list) -> list:
        """Drop runs of touching squares - a comb, one character per cell for a
        postal code or a date - while keeping tick boxes that merely share a
        row with one. Scanning the whole row and rejecting all of it threw
        away the "Yes" box standing next to a postal-code comb.
        """
        drop: set[int] = set()
        for r in rects:
            row = sorted([o for o in rects if abs(o.y0 - r.y0) <= 2],
                         key=lambda b: b.x0)
            run = [row[0]] if row else []
            for prev, box in zip(row, row[1:]):
                if box.x0 - prev.x1 < prev.width * 0.6:
                    run.append(box)
                else:
                    if len(run) >= 3:
                        drop.update(id(b) for b in run)
                    run = [box]
            if len(run) >= 3:
                drop.update(id(b) for b in run)
        return [r for r in rects if id(r) not in drop]

    def _box_caption(self, rects, n: int, rect, words, *, sideways=False) -> str:
        """The words beside the box: after it in reading order if there are
        any, otherwise before it ("Yes []" is as common as "[] Yes").

        On a sideways page reading order runs UP the page, so "beside" is an
        interval in y and the band is an interval in x.
        """
        if sideways:
            mid = (rect.x0 + rect.x1) / 2.0
            band = max(rect.width, 6.0)
            near = lambda b: abs((b.x0 + b.x1) / 2.0 - mid) <= band   # noqa: E731
            row = [w for w in words if abs((w[0] + w[2]) / 2.0 - mid) <= band]
            after_stop = max((o.y1 for o in rects if near(o) and o.y1 < rect.y0),
                             default=-1e9)
            after = sorted([w for w in row if after_stop <= w[3] <= rect.y0 + 1],
                           key=lambda w: -w[1])
            if after:
                return _clean(" ".join(_token(w[4])
                                       for w in _until_gap(after, rect.height * 2,
                                                           axis=1)))
            before_stop = min((o.y0 for o in rects if near(o) and o.y0 > rect.y1),
                              default=1e9)
            before = sorted([w for w in row if rect.y1 - 1 <= w[1] < before_stop],
                            key=lambda w: w[1])
            return _clean(" ".join(_token(w[4]) for w in before[:3]))

        mid = (rect.y0 + rect.y1) / 2.0
        band = max(rect.height, 6.0)
        same_line = [w for w in words if abs((w[1] + w[3]) / 2.0 - mid) <= band]
        right_stop = min((o.x0 for o in rects
                          if abs((o.y0 + o.y1) / 2.0 - mid) <= band
                          and o.x0 > rect.x1), default=1e9)
        right = sorted([w for w in same_line if rect.x1 - 1 <= w[0] < right_stop],
                       key=lambda w: w[0])
        if right:
            return _clean(" ".join(_token(w[4])
                                   for w in _until_gap(right, rect.width * 2,
                                                       axis=0)))
        left_stop = max((o.x1 for o in rects
                         if abs((o.y0 + o.y1) / 2.0 - mid) <= band
                         and o.x1 < rect.x0), default=-1e9)
        left = sorted([w for w in same_line if left_stop <= w[2] <= rect.x0 + 1],
                      key=lambda w: w[0])
        return _clean(" ".join(_token(w[4]) for w in left[-3:]))

    def _scan_checkbox_slots(self, page, words):
        """Tick boxes as they exist on paper: four short strokes of ink.

        On a vector page a checkbox is a Wingdings glyph in the text layer and
        can simply be read. A scan has no text layer and no glyph, and OCR is
        no help - Tesseract reads an empty square as "O", "0", "[]" or nothing,
        depending on the scan. So the square is found by its shape in the ink
        mask instead, and captioned from the words to its right.
        """
        from .. import scanprep

        scan = self._scans.get(page.number)
        if scan is None:
            return []
        pymupdf = self._pymupdf
        boxes = [b for b in scanprep.find_boxes(scan.ink, scale=scan.scale)
                 if scanprep.box_is_empty(scan.ink, b)]
        rects = []
        for px0, py0, px1, py1 in boxes:
            x0, y0 = scan.to_page(px0, py0)
            x1, y1 = scan.to_page(px1, py1)
            rects.append(pymupdf.Rect(min(x0, x1), min(y0, y1),
                                      max(x0, x1), max(y0, y1)))
        rects.sort(key=lambda r: (round(r.y0, 1), r.x0))
        out = []
        for n, rect in enumerate(rects):
            mid = (rect.y0 + rect.y1) / 2.0
            band = max(rect.height, 6.0)
            # the caption runs to the next box on the same line, exactly as it
            # does on a vector page ("[] Community Event   [] Public Event")
            stop = min((r.x0 for r in rects[n + 1:]
                        if abs((r.y0 + r.y1) / 2.0 - mid) <= band), default=1e9)
            line = [w for w in words
                    if abs((w[1] + w[3]) / 2.0 - mid) <= band
                    and w[0] >= rect.x1 - 1 and w[0] < stop]
            line.sort(key=lambda w: w[0])
            caption = _clean(" ".join(_token(w[4]) for w in line[:6]))
            out.append((caption, rect))
        return out

    def _checkbox_slots(self, page, words):
        """Tick boxes, which Word emits as a Wingdings glyph in the text layer
        rather than as any kind of drawn square. The caption is the text to the
        RIGHT of the box, up to the next box on the same line
        ("[] Community Event   [] Public Event")."""
        pymupdf = self._pymupdf
        out = []
        for ws in self._rows(words):
            boxes = [i for i, w in enumerate(ws) if _is_box(w[4])]
            for n, i in enumerate(boxes):
                stop = boxes[n + 1] if n + 1 < len(boxes) else len(ws)
                caption = _clean(" ".join(
                    _token(w[4]) for w in ws[i + 1:stop][:6]))
                b = ws[i]
                out.append((caption, pymupdf.Rect(b[0], b[1], b[2], b[3])))
        return out

    def _underscore_slots(self, page, words):
        """Blanks typed as underscore runs: "Name: ______________".

        A large share of Word-authored municipal forms draw no vector rules at
        all - the blank IS the text "____________". Those pages look completely
        empty to a geometry-only detector (the Nelson Community Service
        application yielded exactly one slot before this existed).
        """
        pymupdf = self._pymupdf
        out = []
        previous_caption = ""
        for ws in self._rows(words):
            blanks = [w for w in ws if _is_blank_run(w[4])]
            if not blanks:
                caption = _clean(" ".join(_token(w[4]) for w in ws))
                if caption:
                    previous_caption = caption
                continue
            captions = [w for w in ws if not _is_blank_run(w[4])]
            # group consecutive underscore words into one span
            span: list = []
            prev_span_x1 = 0.0     # a caption belongs to the span it precedes
            for w in blanks + [None]:
                if span and (w is None or w[0] - span[-1][2] > 12):
                    x0 = span[0][0]
                    x1 = span[-1][2]
                    y1 = max(t[3] for t in span)
                    before = [c for c in captions
                              if c[2] <= x0 + 1 and c[0] >= prev_span_x1 - 1]
                    label = _clean(" ".join(_token(c[4]) for c in before).rstrip(":"))
                    if not label:
                        label = previous_caption
                    rect = pymupdf.Rect(x0, y1 - 12, x1, y1)
                    out.append((label, rect, x0 + _PAD, y1 - 2.5))
                    prev_span_x1 = x1
                    span = []
                if w is not None:
                    span.append(w)
        return out

    def _verticals(self, page):
        """Vertical border segments, as (x, y0, y1)."""
        out = []
        for path in page.get_drawings():
            for item in path["items"]:
                if item[0] == "l":
                    a, b = item[1], item[2]
                    if abs(a.x - b.x) < 0.8 and abs(b.y - a.y) >= 8:
                        out.append((round(a.x, 1), min(a.y, b.y), max(a.y, b.y)))
                elif item[0] == "re":
                    r = item[1]
                    if r.width <= _MAX_RULE_HEIGHT and r.height >= 8:
                        out.append((round(r.x0, 1), r.y0, r.y1))
        return sorted(set(out))

    def _right_bound(self, verticals, x: float, y: float, default: float) -> float:
        """How far right a value may run before it hits the next cell.

        A table cell's bottom edge is often drawn as a SHORT segment, so using
        the rule's own x1 as the writable width made Forma shrink an email
        address to 4pt inside a half-page-wide cell. The real limit is the next
        vertical border.
        """
        candidates = [vx for vx, vy0, vy1 in verticals
                      if vx > x + 12 and vy0 - 2 <= y <= vy1 + 2]
        return min(candidates) - _PAD if candidates else default

    def _rules(self, page) -> list[tuple[float, float, float]]:
        """Horizontal write-on rules, as (y, x0, x1), de-duplicated."""
        if self.scanned:
            return self._raster_rules(page)
        found: set[tuple[float, float, float]] = set()
        page_width = max(page.rect.width, 1.0)
        # What counts as HEAVY is relative to the form. The BC registries
        # worksheets rule their fields at a full point and run them the width
        # of the paper, so an absolute threshold ate fifteen real rules on
        # one page of bc-com-incorporation. A band is heavier than the page's
        # own rules, whatever those weigh.
        tally: dict[float, int] = {}
        for path in page.get_drawings():
            for item in path["items"]:
                if (item[0] == "l" and abs(item[1].y - item[2].y) < 0.8
                        and abs(item[2].x - item[1].x) >= _MIN_VECTOR_RULE):
                    w = round(path.get("width") or 0.0, 2)
                    tally[w] = tally.get(w, 0) + 1
        # the commonest weight, lightest on a tie: that is what this form
        # rules its fields with
        usual = min(tally, key=lambda w: (-tally[w], w)) if tally else 0.0
        for path in page.get_drawings():
            stroke = path.get("width") or 0.0
            for item in path["items"]:
                if item[0] == "l":
                    a, b = item[1], item[2]
                    if abs(a.y - b.y) < 0.8 and abs(b.x - a.x) >= _MIN_VECTOR_RULE:
                        # A heavy rule running the width of the paper is a
                        # band between sections, not a line to write on.
                        # Measured on the three fillable twins: of the rules
                        # that are both a point thick and wider than nine
                        # tenths of the page, seven are blanks Forma should
                        # not have offered and one is real.
                        if (_R.on("heavy-band") and stroke >= 0.9 and stroke > usual
                                and abs(b.x - a.x) > 0.9 * page_width):
                            continue
                        found.add((round(a.y, 1), round(min(a.x, b.x), 1),
                                   round(max(a.x, b.x), 1)))
                elif item[0] == "re":
                    r = item[1]
                    # A STROKED rectangle is a drawn cell, and its bottom edge
                    # is the line you write on: the CRA RC1 draws each table
                    # row as one such rectangle 30 points tall, so its cells
                    # had no rule under them at all and the author's boxes
                    # went unoffered. A FILLED rectangle of that height is
                    # shading, and is not a line.
                    if (_R.on("stroked-cell-floor")
                            and r.height > _MAX_RULE_HEIGHT
                            and r.width >= _MIN_VECTOR_RULE
                            and path.get("color") is not None
                            and not path.get("fill")):
                        found.add((round(r.y1, 1), round(r.x0, 1), round(r.x1, 1)))
                    if (_R.on("shaded-cell")
                            and path.get("fill") and 6.0 <= r.height <= 22.0
                            and _MIN_VECTOR_RULE <= r.width <= 260.0):
                        # A shaded box the size of a line of text is where
                        # the form wants an answer: CRA forms tint their
                        # entry cells instead of ruling each one. Measured on
                        # the twins, 247 such rectangles sit on a box the
                        # author drew and 3 do not. A large tinted area is a
                        # band and is excluded by the size window.
                        found.add((round(r.y1, 1), round(r.x0, 1),
                                   round(r.x1, 1)))
                    if r.height <= _MAX_RULE_HEIGHT and r.width >= _MIN_VECTOR_RULE:
                        if (_R.on("edge-to-edge-bar")
                                and r.x0 <= 2 and r.x1 >= page.rect.width - 2):
                            # Edge to edge of the paper is the page's design,
                            # not a place to write: the Golden ReDi projects
                            # list heads its table with a 2.25-point slate bar
                            # spanning all 810 points, and it was the only
                            # "blank" that document had. A write-on rule sits
                            # inside the margins, because a person has to be
                            # able to reach both of its ends with a pen.
                            continue
                        found.add((round(r.y1, 1), round(r.x0, 1), round(r.x1, 1)))
        found = self._cut_at_cell_dividers(found, self._verticals(page))
        # NB: no splitting at ARBITRARY verticals here, deliberately. Giving the vector
        # rung the raster rung's cut (§10.39) was tried and measured: it took
        # bc-coop-director-change from 18 rules to 40 and its recall from
        # 1.000 to 0.475, because a dense table's rules genuinely span the
        # row - you write across them - and only the ones a SCAN cannot see
        # whole need cutting. The two readings disagree about the T1236's
        # gift rows; symmetry would have cost eight forms to fix one.
        return sorted(_without_covered(found))

    @staticmethod
    def _caption_end(slot, words, min_chars: int) -> float:
        """Where the caption printed INSIDE this cell stops, if there is one.

        A bordered table cell often prints its own question inside it -
        "Amount of non-cash gifts" - and that text sits in the same band as
        the cell's bottom edge. The occupancy test read it as an answer and
        withheld the blank: seven real blanks on the CRA T1236, and the more
        of the page OCR reads correctly, the more blanks it hides. A caption
        is recognisable structurally: it starts at the cell's left edge and
        leaves room to write after it. Content typed into the cell by a human
        does neither.
        """
        width = max(slot.x1 - slot.x0, 1.0)
        inside = []
        for x0, y0, x1, y1, text, *_ in words:
            token = str(text).strip()
            if len(token) < min_chars or len(set(token.lower())) == 1:
                continue
            if x1 < slot.x0 + 1 or x0 > slot.x1 - 1:
                continue
            if slot.y0 <= (y0 + y1) / 2 <= slot.y1:
                inside.append((x0, x1, token))
        if not inside:
            return slot.x0
        inside.sort()
        if inside[0][0] > slot.x0 + max(width * 0.25, 24.0):
            return slot.x0            # nothing starts at the left edge
        end = inside[0][1]
        for x0, x1, _ in inside[1:]:
            if x0 - end > max(width * 0.25, 36.0):
                break                 # a gap this wide ends the caption
            end = max(end, x1)
        # A caption is a short label at the head of the cell. Text running a
        # third of the way across is the cell's content, whatever it says, and
        # exempting it turns occupied rows into offered blanks - nine of them
        # on the T1236, every one an invitation to write over printed text.
        return end if (end - slot.x0) <= width * 0.5 else slot.x0

    @staticmethod
    def _is_occupied(slot, words, min_chars: int = 1, after: float | None = None) -> bool:
        """Is something already written on this line?

        On a scan the answer has to tolerate OCR inventing characters out of the
        printed rule itself. Enumerating the strings it invents does not work -
        a filter covering "ee"/"a"/"_" was defeated by "eT" and "$$" - so the
        rule is structural instead: a token of one or two characters floating in
        the middle of a long blank line is ringing, not content. Treating a
        genuinely-short entry as an empty blank is the safe direction to be
        wrong, because Forma then offers to fill it.
        """
        for x0, y0, x1, y1, text, *_ in words:
            token = str(text).strip()
            if len(token) < min_chars:
                continue
            if min_chars > 1 and (x1 - x0) > 12 * len(token):
                # Five characters stretched across a hundred points are not
                # five characters sitting in the blank: OCR ran the CRA
                # T1044's line-number tab and the empty amount box beside it
                # into one token, "100)a", whose box spans the whole row. A
                # glyph is about half its point size wide; twelve points
                # each is nothing anyone typed.
                continue
            if min_chars > 1 and len(set(token.lower())) == 1:
                # "SSS", "$$", "---", "EeeEEE": a run of one repeated character
                # stretched
                # along a printed rule is the rule itself being read as text.
                continue
            left = slot.x0 + 1 if after is None else after + 2
            inside = min(x1, slot.x1 - 1) - max(x0, left)
            if inside <= 0:
                continue
            # A word that only LAPS OVER the edge of the blank began outside
            # it, and what begins outside it is the question, not the answer.
            # The CRA T1044 prints its line numbers in a black tab abutting
            # each amount box ("100", "102"); OCR read them as "100)a" and
            # "102a" reaching two points into the box, and every row whose
            # tab was read that way was dropped as "already written on".
            if inside < 0.5 * (x1 - x0):
                continue
            cy = (y0 + y1) / 2
            if slot.y0 <= cy <= slot.y1:
                return True
        return False

    @classmethod
    def _anchor_for(cls, y, x0, x1, words, left_bound, *, scanned: bool = False,
                    tight: bool = False):
        """Return (label, write_x, write_baseline).

        Two layouts have to be told apart, and getting it wrong writes the
        answer on top of the question:

        * ruled line - "Name of Event: ______".  The caption sits entirely to
          the LEFT of the rule, so write at the start of the rule.
        * bordered table cell - a box whose bottom edge looks exactly like a
          rule, with "Contact Person:" printed INSIDE it near the top-left.
          Here the caption overlaps the rule horizontally, so writing at the
          rule's left edge lands on top of the caption. Write after the caption
          instead, on the caption's own baseline.
        """
        # Text printed inside a bordered cell clears the bottom edge by more
        # than text sitting directly on a write-on rule, so the band has to be
        # generous enough to catch both (a 12pt band missed an 11pt caption by
        # half a point and silently fell through to the weakest heuristic).
        band_lo, band_hi = y - 17.0, y - 0.5
        left = [w for w in words
                if band_lo <= ((w[1] + w[3]) / 2) <= band_hi
                and w[2] <= x0 + 1 and w[0] >= left_bound - 1]
        if left:
            return cls._join(left), x0 + _PAD, y - 2.5

        inline = [w for w in words
                  if band_lo <= ((w[1] + w[3]) / 2) <= band_hi
                  and w[2] > x0 + 1 and w[0] < x1]
        if scanned:
            # The same structural rule the occupancy test uses. Without it a
            # rule's own ringing - "eee", "Dg" - is read as a caption printed
            # inside the cell, and the write anchor jumps to wherever that
            # noise sits: 425 points along a 571-point blank on the T1236.
            inline = [w for w in inline if _is_wordlike(str(w[4]))]
        if inline:
            inline.sort(key=lambda w: w[0])
            width = max(x1 - x0, 1.0)
            # A caption printed inside a cell starts AT the cell's left edge.
            # Text that begins a quarter of the way in is not the caption - at
            # 300 dpi OCR picks up faint marks mid-cell, and treating them as
            # a caption slid the write anchor 38 points to the right, into the
            # next column. Anchor on the rule instead when that happens, and
            # never let a caption claim more than three quarters of the cell.
            starts_left = inline[0][0] <= x0 + max(width * 0.25, 24.0)
            label = cls._join(inline) if starts_left else ""
            if label:
                last = max(inline, key=lambda w: w[2])
                limit = x0 + width * 0.75
                base = last[3] - 1.5
                if _R.on("baseline-above-floor"):
                    # ...but never below the cell's own floor. OCR returned
                    # "SOCIETY'S" as a box 29 pt tall on a 200 dpi scan, and
                    # its bottom put the answer 9 pt UNDER the rule, across
                    # the next row's caption (DESIGN.md §10.101).
                    base = min(base, y - 2.5)
                return label, min(last[2] + 6, x1 - 20, limit), base

        # On a SCAN, a slot's edge is now often a cell divider the reader
        # recovered, and a word that starts beyond it belongs to the next
        # cell: with the NAME | SIGNATURE row finally cut at x296, the word
        # SIGNATURE at x301 still bled into the name cell through 8 points of
        # slack, and the name box was skipped as a signature. So on a scan a
        # caption must overlap the slot's own span. The vector path keeps its
        # slack, untouched.
        # ...and so is the edge of a piece cut at a caption: the next caption
        # starts a point or two past it and belongs to the next cell.
        slack = 0.0 if (scanned or tight) else 8.0
        above = [w for w in words
                 if (y - 32) <= ((w[1] + w[3]) / 2) <= (y - 17)
                 and w[2] > x0 - slack and w[0] < x1 + slack]
        above.sort(key=lambda w: w[0])
        return "\x00" + cls._join(above, reverse=False)[:80], x0 + _PAD, y - 2.5

    @staticmethod
    def _join(band, reverse: bool = True) -> str:
        """Read a caption band in READING order: row by row, then across.

        It used to order by x alone. On a single printed line that is the
        same thing, and this still is - but a band spanning two lines, which
        a stacked table header always does, interleaved them. The gap rule
        that separates a caption from earlier prose is a property of one
        printed line, so it now applies within a row instead of across them.
        """
        rows = _rows(band)
        CAPTION_STATS["captions"] += 1
        if len(rows) > 1:
            CAPTION_STATS["multirow"] += 1
            by_x = [id(w) for w in sorted(band, key=lambda w: w[0])]
            row_major = [id(w) for r in rows
                         for w in sorted(r, key=lambda w: w[0])]
            if by_x != row_major:
                CAPTION_STATS["interleaved"] += 1
        picked: list[str] = []
        for row in rows:
            row = sorted(row, key=lambda w: w[0])
            got: list[str] = []
            prev_x0 = None
            for w in (reversed(row) if reverse else iter(row)):
                if reverse and prev_x0 is not None and prev_x0 - w[2] > _LABEL_GAP:
                    break
                prev_x0 = w[0]
                tok = _token(w[4])
                if tok:
                    got.append(tok)
                if len(picked) + len(got) >= 9:
                    break
            if reverse:
                got.reverse()
            picked.extend(got)
            if len(picked) >= 9:
                break
        label = _clean(" ".join(picked).rstrip(":").strip())
        if len(rows) > 1 and label != _join_by_x(band, reverse):
            CAPTION_STATS["changed"] += 1
        return label

    @staticmethod
    def _is_section_divider(label: str, rect, page,
                            caps_are_captions: bool = False) -> bool:
        """A rule after a heading is a section divider, not a blank.

        Two readings. The first is typographic - an ALL-CAPS phrase is a
        heading. The second is what government forms actually do: they number
        their sections and carry them over the page break, so a caption that
        names a part ("Part A2 - Owners information") or says it is carrying
        on ("(continued)") is a heading whatever its case. Twenty-one rules on
        the CRA RC1 alone are captioned that way, and nobody writes on any of
        them.
        """
        if not label:
            return False
        low = label.lower()
        if "(continued)" in low:
            return True
        # A statute line is a title, not a question. The BC registries put
        # "SOCIETIES ACT, section 13" or "Business Corporations Act, section
        # 127" under the form's name and rule a line beneath it; both rungs
        # were offering that line. Nobody writes their answer on the Act.
        header = low
        try:
            above = page.get_textbox(page.rect.__class__(
                rect.x0, rect.y0 - 22, rect.x1, rect.y1))
            header = (low + " " + " ".join(str(above).split())).lower()
        except Exception:                          # noqa: BLE001
            pass
        if re.search(r"\bact\b[\s,]+section\b", header):
            return True
        # NB: no dash test. The label cleaner strips it, so "Part A2 - Owners
        # information" arrives as "Part A2 Owners information" - which is
        # still plainly a numbered section and not a question.
        if re.match(r"^part\s+[a-z]?\d", low) and len(low.split()) >= 3:
            return True
        if caps_are_captions:
            # On a form that captions its fields in capitals - the BC
            # registries worksheets do, "LAST NAME", "MAILING ADDRESS" - the
            # typographic reading says nothing, and applying it threw away
            # ninety real blanks on one page of bc-soc-director-change.
            return False
        letters = [c for c in label if c.isalpha()]
        if len(letters) < 6 or not all(c.isupper() for c in letters):
            return False
        # a single ALL-CAPS word can be a real label ("NAME ____"); two or more
        # is a section heading ("ORGANIZATION INFORMATION")
        return len(label.split()) >= 2 or rect.width > page.rect.width * 0.55

    # ---------- fill ----------

    def set_field(self, key: str, value: Any) -> FillResult:
        if key not in self._slots:
            return FillResult(key, False, value, None, f"unknown slot {key!r}")
        slot = self._slots[key]
        page = self._pages[slot["page"]]
        rect = slot["rect"]
        if slot.get("kind") is FieldKind.CHECKBOX:
            return self._tick(key, slot, value)
        text = "" if value is None else str(value)
        if not text:
            return FillResult(key, True, value, None, "")
        pymupdf = self._pymupdf
        size = self.fontsize
        # Available width runs from where we actually WRITE to the end of the
        # slot - not the whole rule. Measuring from rect.x0 makes an in-cell
        # value think it has room it does not have (or shrink when it doesn't
        # need to).
        # The real distance to the end of the blank. An earlier floor of 36pt
        # let a narrow table cell believe it had room it did not have, and the
        # answer was drawn straight across the column to its right - which
        # verification then reported as a mismatch, because the text ran past
        # the slot it was supposed to be in.
        avail = rect.x1 - slot["x"] - _PAD
        warning = ""
        try:
            if avail <= 2.0:
                return FillResult(key, False, value, None,
                                  f"no room to write: the blank is {avail:.0f}pt wide")
            width = pymupdf.get_text_length(text, fontname=self.fontname, fontsize=size)
            if width > avail:
                needed = size * avail / width
                if needed >= _MIN_FONT:
                    size = round(needed - 0.05, 1)
                    warning = f"shrank text to {size}pt to fit a {rect.width:.0f}pt line"
                else:
                    # Drawing it anyway would print over whatever is in the next
                    # column. An overlay has no clipping box to save us, so this
                    # escalates instead: the value needs shortening by a human.
                    return FillResult(
                        key, False, value, None,
                        f"{len(text)} characters do not fit this {avail:.0f}pt blank "
                        f"even at {_MIN_FONT}pt - shorten the value")
            morph = self._skew_morph(slot)
            page.insert_text((slot["x"], slot["baseline"]), text,
                             fontname=self.fontname, fontsize=size,
                             color=self.colour, morph=morph)
            self._ops[key] = (slot["page"], (slot["x"], slot["baseline"]), text,
                              size, morph)
            self._failed.discard(key)
            self._written[key] = text
            self._drawn[key] = {
                "size": size,
                "width": pymupdf.get_text_length(text, fontname=self.fontname,
                                                 fontsize=size),
            }
        except Exception as exc:
            return FillResult(key, False, value, None, f"{type(exc).__name__}: {exc}")
        return FillResult(key, True, value, None, "", warning)

    def _skew_morph(self, slot):
        """Draw along the scan's own tilt.

        The answer is written onto the untouched scan, so horizontal text on a
        0.8-degree page visibly drifts off the rule over a long value. Rotating
        the text by the same angle we measured keeps it on the line.
        """
        if not self.scanned:
            return None
        scan = self._scans.get(slot["page"])
        if scan is None or abs(scan.skew) < 0.05:
            return None
        pivot = self._pymupdf.Point(slot["x"], slot["baseline"])
        return (pivot, self._pymupdf.Matrix(1, 0, 0, 1, 0, 0).prerotate(-scan.skew))

    def _tick(self, key: str, slot, value) -> FillResult:
        """An unticked box needs no mark; a ticked one gets an X sized to the
        box. There is nothing to un-tick - the overlay is additive, so a False
        simply writes nothing."""
        page = self._pages[slot["page"]]
        rect = slot["rect"]
        if not truthy(value):
            self._written[key] = ""
            return FillResult(key, True, False, None, "")
        size = max(min(rect.height * 0.85, 12.0), 6.0)
        try:
            at = (rect.x0 + rect.width * 0.18, rect.y1 - rect.height * 0.2)
            page.insert_text(at, "X", fontname=self.fontname, fontsize=size,
                             color=self.colour)
            self._ops[key] = (slot["page"], at, "X", size, None)
        except Exception as exc:
            return FillResult(key, False, value, None, f"{type(exc).__name__}: {exc}")
        self._written[key] = "X"
        return FillResult(key, True, True, None, "")

    # ---------- verification by render inspection (DESIGN 10.1, scan rung) ----

    def inspect_render(self, key: str, expected: str, dpi: int = 300) -> dict:
        """Look at the finished page the way a person would.

        On the scan rung there is no text layer to re-extract and no field
        dictionary to read - the answer only exists as marks on an image. So the
        honest check is the one the ladder promises: render the slot, and ask two
        separate questions.

        * **changed**: did the page actually change here, compared against a
          pristine copy? This catches a value drawn off-page, clipped away, or
          in a colour identical to what was already underneath.
        * **legible**: does OCR of that region read back as what we wrote? This
          catches a value that landed on top of the caption, ran off the end of
          the line, or came out too small to read.

        They are deliberately independent, and the pair is more informative than
        either alone. Writing in white first looked like a failure of the change
        test and a pass of the legibility test - which turned out to be correct
        on both counts, because a scan's background is grey, so white text is
        genuinely readable. The change test therefore measures ANY difference,
        not darkening: "did we mark the page" and "can it be read" are separate
        questions and only the conjunction means success.
        """
        import difflib

        import numpy as np

        pymupdf = self._pymupdf
        slot = self._slots[key]
        page = self._pages[slot["page"]]
        # Crop to what we actually DREW, not to the whole slot. A probe that
        # spans the full rule hands Tesseract a long empty printed line, and it
        # duly invents "BICVOOESE ia tetti eae" out of it - the verification was
        # failing on its own noise rather than on the fill.
        drawn = self._drawn.get(key, {})
        width = drawn.get("width") or (slot["rect"].x1 - slot["x"])
        size = drawn.get("size", self.fontsize)
        rect = pymupdf.Rect(
            max(slot["x"] - 3, 0),
            max(slot["baseline"] - size - 3, 0),
            # a couple of points of slack on the right: cropping flush to the
            # computed text width clipped the final glyph and cost ~0.3 of
            # similarity on a fill that was actually perfect
            min(slot["x"] + width + 12, page.rect.x1),
            min(slot["baseline"] + 3, page.rect.y1),
        )
        report: dict[str, Any] = {"key": key, "rect": [round(v, 1) for v in rect]}

        after = page.get_pixmap(dpi=dpi, clip=rect, colorspace=pymupdf.csGRAY)
        a = np.frombuffer(after.samples, dtype=np.uint8).reshape(after.height, after.width)
        before_page = self._pristine[slot["page"]]
        before = before_page.get_pixmap(dpi=dpi, clip=rect, colorspace=pymupdf.csGRAY)
        b = np.frombuffer(before.samples, dtype=np.uint8).reshape(before.height, before.width)
        if a.shape == b.shape:
            changed = int((np.abs(b.astype(np.int16) - a.astype(np.int16)) > 40).sum())
        else:
            changed = int((a < 128).sum())
        report["changed_pixels"] = changed
        report["changed"] = changed >= 12

        report["legible"] = None
        if expected:
            def ocr(pix) -> str:
                try:
                    tmp = pymupdf.open()
                    tp_page = tmp.new_page(width=rect.width, height=rect.height)
                    tp_page.insert_image(tp_page.rect, pixmap=pix)
                    tp = tp_page.get_textpage_ocr(dpi=dpi, full=True)
                    text = " ".join(tp_page.get_text(textpage=tp).split())
                    tmp.close()
                    return text
                except Exception as exc:
                    report["ocr_error"] = str(exc)
                    return ""

            def score(seen: str) -> float:
                if _norm_for_match(expected) in _norm_for_match(seen):
                    return 1.0
                return difflib.SequenceMatcher(
                    None, _norm_for_match(expected), _norm_for_match(seen)).ratio()

            # Read back only the ink WE ADDED. The raw crop also holds the
            # printed rule the value sits on, the scan's grey noise and any
            # neighbouring caption - and on a 200 dpi scan of the BC
            # amalgamation form Tesseract returned NOTHING for a crisp,
            # legible 10pt "Kootenay Riverside Arts Society" sitting on a
            # rule, so a correctly written field was refused. 65 such fields
            # across the corpus's scanned variants landed on real author
            # boxes. Everything unchanged against the pristine page is
            # identical in both renders, so whitening it leaves our ink alone.
            # ...but reading only our ink would also pass a value printed
            # straight over a caption, which a person sees as a mess. So: how
            # much PRIOR print sits in the space our text occupies? The exact
            # glyphs we drew are rendered alone and dilated to cover their
            # footprint; horizontal rules and bands are stripped from the
            # pristine crop, because a value is meant to sit on a rule; and
            # the print left under the footprint is measured. A first attempt
            # counted glyph-on-glyph collisions instead, and two strings in the
            # same space mostly interleave rather than overlap - a value
            # stamped squarely over a caption scored only 0.241, below what
            # real blanks reach from descenders crossing rules.
            report["overprint"] = None
            try:
                glyphs = pymupdf.open()
                gp = glyphs.new_page(width=page.rect.width, height=page.rect.height)
                gp.insert_text((slot["x"], slot["baseline"]),
                               str(self._written.get(key) or expected),
                               fontname=self.fontname, fontsize=size,
                               color=(0, 0, 0), morph=self._skew_morph(slot))
                gpix = gp.get_pixmap(dpi=dpi, clip=rect, colorspace=pymupdf.csGRAY)
                glyphs.close()
                g = np.frombuffer(gpix.samples, dtype=np.uint8).reshape(
                    gpix.height, gpix.width) < 128
                if g.shape == b.shape and g.any():
                    reach = max(int(round(dpi / 75)), 1)      # ~1pt each way
                    footprint = g.copy()
                    for dy in range(-reach, reach + 1):
                        for dx in range(-reach, reach + 1):
                            footprint |= np.roll(np.roll(g, dy, 0), dx, 1)
                    prior = b < 110
                    prior[prior.mean(axis=1) >= 0.5, :] = False   # rules, bands
                    report["overprint"] = round(
                        float((footprint & prior).sum()) / float(footprint.sum()), 3)
            except Exception as exc:          # noqa: BLE001
                report["overprint_error"] = str(exc)[:80]
            seen = ""
            if a.shape == b.shape:
                ours = np.where(np.abs(b.astype(np.int16) - a.astype(np.int16)) > 40,
                                a, 255).astype(np.uint8)
                only = pymupdf.Pixmap(pymupdf.csGRAY, after.width, after.height,
                                      ours.tobytes(), False)
                seen = ocr(only)
            raw = ocr(after)
            best = max((seen, raw), key=score)
            report["ocr_text"] = best
            report["ocr_ink_only"] = seen
            report["ocr_raw"] = raw
            ratio = score(best)
            report["similarity"] = round(ratio, 3)
            # Legible means readable AND not printed over something. Measured
            # on the scanned corpus: of 1,119 values on real author boxes the
            # most print found under one was 0.081; a value stamped over a
            # caption measures 0.223. 0.12 rejects none of the real ones.
            over = (report["overprint"] or 0.0) > _MAX_OVERPRINT
            report["overprinted"] = over
            report["legible"] = ratio >= 0.6 and not over
        report["ok"] = bool(report["changed"]) and report["legible"] is not False
        return report

    def read_field(self, key: str) -> Any:
        """Verification for an overlay is weaker than for an AcroForm, and this
        is where that shows.

        There is no field dictionary to read a value out of, so we re-extract
        the text layer around the slot. PyMuPDF returns whole lines that
        intersect the rectangle, which means the label comes back too
        ("Work Phone: 250-555-0142"). So the guarantee this channel can honestly
        make is *containment*: the text we drew is now present on the page at
        that position. It cannot prove the value landed in the right blank the
        way reading /V back can.
        """
        if key not in self._slots:
            raise ChannelError(f"unknown slot {key!r}")
        slot = self._slots[key]
        page = self._pages[slot["page"]]
        probe = self._pymupdf.Rect(slot["x"] - 3, slot["baseline"] - 11,
                                   slot["rect"].x1 + 2, slot["baseline"] + 3)
        if slot.get("kind") is FieldKind.CHECKBOX:
            return bool(self._written.get(key))
        written = self._written.get(key)
        if self.scanned and self.verify_render:
            # A scan has no text layer at all, so there is nothing to
            # re-extract: the only truthful check is to look at the render.
            report = self.inspect_render(key, str(written or ""))
            self._render_reports[key] = report
            if report["ok"]:
                return written
            self._failed.add(key)
            # What a PERSON would read there - never our own ink read back to
            # us. The ink-only OCR reads exactly what we drew, so returning it
            # on a failure handed core its own value back, the comparison
            # matched, and a value rejected for being printed over a caption
            # was counted as verified.
            if report.get("overprinted"):
                return "(printed over existing text on the form)"
            if not report.get("changed"):
                return "(the page did not change at this slot)"
            raw = report.get("ocr_raw") or ""
            if raw and _norm_for_match(raw) != _norm_for_match(str(written or "")):
                return raw
            return "(nothing legible in the slot)"
        found = _clean(page.get_textbox(probe))
        if written and _clean(written) in found:
            return written          # the page now says what we wrote
        if written:
            self._failed.add(key)
        return found

    def _prose_check(self, fields: list[FormField]) -> str:
        """Is this a form at all, or a brochure with underlined headings?

        The corpus answered this empirically. Real flat forms put blanks on
        every page and spend few words per blank (the CRA T2 return: 30 slots
        a page, 49 words each). Guides and programme brochures are the mirror
        image - the BC gaming grants booklet is 51 pages with 1.2 slots on
        each, and the Victoria Foundation guidelines spend 163 words per
        "slot" - and every one of those slots is a table border or an
        underlined link that Forma would cheerfully write an org name across.
        This rung is opt-in, but opting into overlay fill is not the same as
        opting into defacing a brochure, so say so and make them insist.
        """
        pages = max(self.doc.page_count, 1)
        per_page = len(fields) / pages
        words = sum(len(p.get_text().split()) for p in self._pages)
        per_slot = words / max(len(fields), 1)
        # A short document cannot be prose-heavy by definition, and a sparse
        # one-page form is a real thing (a cover sheet, a declaration).
        if words < _MIN_PROSE_WORDS:
            return ""
        if per_page < _MIN_SLOTS_PER_PAGE:
            return (f"only {per_page:.1f} blanks per page over {pages} pages")
        if per_slot > _MAX_WORDS_PER_SLOT:
            return (f"{per_slot:.0f} words of prose for every blank found")
        return ""

    @property
    def render_reports(self) -> dict:
        """Per-field evidence from the render inspection, for the caller to show
        the user. On the scan rung this is the only proof that exists."""
        return dict(self._render_reports)

    # ---------- commit ----------

    def commit(self, *, submit: bool) -> dict[str, Any]:
        info: dict[str, Any] = {"submitted": False, "output": None,
                                "source": str(self.source_path), "overlay": True}
        if not submit:
            info["note"] = "dry run - no file written"
            return info
        out = self.output or self.source_path.with_name(
            f"{self.source_path.stem}{self.suffix}.pdf")
        out.parent.mkdir(parents=True, exist_ok=True)
        failed = self._failed & set(self._ops)
        if not failed:
            self.doc.save(str(out), garbage=3, deflate=True)
        else:
            # An overlay cannot be un-drawn, and the scan sweep found the cost
            # of leaving it: a value that FAILED verification - reported to the
            # caller as not written - still printed in the saved file, the
            # society's name across a section heading on the BC amalgamation
            # form. The file and the report must say the same thing, so the
            # output is rebuilt from the untouched document with only the
            # marks that passed their own read-back.
            fresh = self._pymupdf.open(str(self.source_path))
            try:
                for key, (pno, at, text, size, morph) in self._ops.items():
                    if key in failed:
                        continue
                    fresh[pno].insert_text(at, text, fontname=self.fontname,
                                           fontsize=size, color=self.colour,
                                           morph=morph)
                fresh.save(str(out), garbage=3, deflate=True)
            finally:
                fresh.close()
            info["withdrawn"] = sorted(failed)
        info.update(submitted=True, output=str(out))
        return info


_JUNK_RE = re.compile(r"^[_\-\.\u2026\s]+$")
_BLANK_RUN_RE = re.compile(r"^_{%d,}$" % _MIN_UNDERSCORES)


_OCR_NOISE_CHARS = set("aeosc_-.,~'\"|:;`^*")


def _norm_for_match(text: str) -> str:
    """Compare on letters and digits only: OCR routinely loses spaces and
    punctuation without losing the answer."""
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _is_ocr_noise(word: str) -> bool:
    w = str(word or "").strip()
    return 0 < len(w) <= 2 and all(c.lower() in _OCR_NOISE_CHARS for c in w)


def _is_leader(word: str) -> bool:
    """A dotted leader, as printed or as OCR reads it ("eee", "......0000.")."""
    w = str(word or "").strip()
    if len(w) < 3:
        return False
    if _LEADER.search(w):
        return True
    return set(w.lower()) <= set("ecnsou0.,:") and w.lower().count("e") >= len(w) / 2


def _is_rule_ink(word: str) -> bool:
    """A token made only of dash and underscore marks: a rule OCR read as text."""
    w = str(word or "").strip()
    return len(w) >= 2 and all(c in "—–-_=~" for c in w)


def _is_box(word: str) -> bool:
    w = str(word or "").strip()
    return bool(w) and all(c in _BOX_CHARS for c in w)


def _is_blank_run(word: str) -> bool:
    return bool(_BLANK_RUN_RE.match(str(word or "").strip()))
_GLYPH_RE = re.compile(r"[\uf000-\uf0ff]")   # Wingdings/Symbol private-use area
_KEY_RE = re.compile(r"[^a-z0-9]+")



def _join_by_x(band, reverse: bool = True) -> str:
    """The ordering used before row grouping: x alone. Measurement only."""
    band = sorted(band, key=lambda w: w[0])
    picked: list[str] = []
    prev_x0 = None
    for w in (reversed(band) if reverse else iter(band)):
        if reverse and prev_x0 is not None and prev_x0 - w[2] > _LABEL_GAP:
            break
        prev_x0 = w[0]
        tok = _token(w[4])
        if tok:
            picked.append(tok)
        if len(picked) >= 9:
            break
    if reverse:
        picked.reverse()
    return _clean(" ".join(picked).rstrip(":").strip())


def _token(word: str) -> str:
    """Drop the filler characters forms use to draw a blank in text."""
    w = _GLYPH_RE.sub(" ", str(word or "")).strip()
    if not w or _JUNK_RE.match(w):
        return ""
    return w.strip("_").strip()


def _without_covered(found) -> list[tuple[float, float, float]]:
    """One printed line, one rule - even when the form draws it four times.

    The raster rung unions its segments into rules; the vector rung returned
    the drawing primitives raw, so the CRA T1236's registration-number row
    arrived as five fragments of one line at y235.9, two of them overlapping:
    a rule spanning two cells laid over the cell boundaries themselves.

    A fragment more than half covered by a longer one within three points -
    the CRA RC1 tints its cells a point or two off the row rule beneath them -
    is the same mark drawn twice, and the SHORTER survives: it is the cell, and the
    longer is the row it sits in. Fragments that merely abut - the way real
    neighbouring cells do - overlap by a point or two and are both kept.
    """
    # Group by SWEEP, not by bucket. Rounding y into three-point buckets put
    # two readings of one line - y 100.4 and y 101.6 - on opposite sides of a
    # bucket edge, so the covered fragment survived: sixty-one of the corpus's
    # over-offers were a row read twice, x45-576 beside x50-576.
    # A form that draws each field as a shallow box gives the same field two
    # rules: the line the answer sits on and the box's floor eight points
    # below it, x50-576 and x45-576 on bc-com-director-change. Sixty-one of
    # the corpus's over-offers were that pair. Nine points is under the
    # fifteen a real row ladder uses, so the two cannot be confused.
    if not _R.on("twin-line"):
        kept = sorted(found)
    else:
        kept = []
    for y, x0, x1 in (sorted(found) if _R.on("twin-line") else ()):
        twin = None
        for i, (ky, kx0, kx1) in enumerate(kept):
            if abs(ky - y) > 9.0 or abs(ky - y) < 0.05:
                continue
            overlap = min(kx1, x1) - max(kx0, x0)
            if overlap > 0.8 * min(kx1 - kx0, x1 - x0):
                twin = i
                break
        if twin is None:
            kept.append((y, x0, x1))
        elif y < kept[twin][0]:
            kept[twin] = (y, x0, x1)      # the answer sits on the upper line
    found = kept
    if not _R.on("covered-fragment"):
        return list(found)

    groups: list[list[tuple[float, float, float]]] = []
    for y, x0, x1 in sorted(found):
        if groups and y - groups[-1][0][0] <= 3.0:
            groups[-1].append((y, x0, x1))
        else:
            groups.append([(y, x0, x1)])
    out: list[tuple[float, float, float]] = []
    for line in groups:
        line.sort(key=lambda r: r[2] - r[1])          # shortest first
        kept: list[tuple[float, float, float]] = []
        for y, x0, x1 in line:
            width = x1 - x0
            if any(min(x1, kx1) - max(x0, kx0) > 0.5 * min(width, kx1 - kx0)
                   for _ky, kx0, kx1 in kept):
                continue
            kept.append((y, x0, x1))
        out.extend(kept)
    return out


def _key(label: str) -> str:
    return _KEY_RE.sub("_", str(label or "").lower()).strip("_")[:48]


def _until_gap(words, gap: float, *, axis: int, limit: int = 6) -> list:
    """Words up to the first big empty space.

    A caption stops where the whitespace starts; without that, "Yes" on the
    T1235 runs on into the phone number column three inches away.
    """
    out = []
    for n, w in enumerate(words[:limit]):
        if n and abs(w[axis] - words[n - 1][axis + 2]) > max(gap, 12.0):
            break
        out.append(w)
    return out


def _is_wordlike(token: str) -> bool:
    """Does this OCR token look like part of a printed caption?

    Three characters or more, and not a single character repeated - the same
    test the occupancy check makes, for the same reason: the strings OCR
    invents out of a printed rule cannot be enumerated.
    """
    t = token.strip()
    return len(t) >= 3 and len(set(t.lower())) > 1 and any(c.isalnum() for c in t)


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())
