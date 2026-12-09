# Forma

A personal form-filling agent. Point it at a web form or a fillable PDF; it
interviews you for only what it doesn't already know, fills the form, verifies
every field, and remembers what it learned so the next fill of the same form is
nearly instant.

Built to the locked design in [DESIGN.md](DESIGN.md).

## Layout

| piece | where | what it is |
| --- | --- | --- |
| `forma` core (the brain) | `src/forma/core.py` | resolve → reconcile → interview → fill → verify → learn. Imports no browser and no PDF library. |
| `forma-browser` (hands, web) | `src/forma/channels/web.py` | Playwright. Controlled inputs, shadow DOM, iframes, per-type handlers, login detection. |
| `forma-pdf` (hands, PDF) | `src/forma/channels/pdf.py` | PyMuPDF AcroForm/XFA. Scanned PDFs are refused, not faked. |
| `forma-lib` (the library) | `src/forma/library.py` | facts + form-memory as plain JSON files. No SQLite. |
| `forma-tool` (Hermes wrapper) | `src/forma/tool.py`, `skill/forma/` | one JSON-in/JSON-out entry point + the skill that drives it. |
| CLI (human driver) | `src/forma/cli.py` | `forma resolve/plan/fill/login/facts/forms/doctor` |

## Install

```bash
cd ~/Developer/forma
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e . pytest
.venv/bin/python -m playwright install chromium
.venv/bin/forma doctor
```

## Use

```bash
# what does this form need?
forma resolve https://city.ca/permit
forma plan  https://city.ca/permit            # what it'll fill vs ask

# fill it (interviews you for the gaps, one question at a time)
forma fill https://city.ca/permit
forma fill grant.pdf --out grant-filled.pdf --submit    # asks before submitting

# recurring form, second time round: asks nothing
forma fill https://city.ca/permit --non-interactive --submit

# seed the library from a form you already filled in by hand
forma harvest last-years-application.pdf --name "BC well report"

# the library
forma facts list
forma facts set person.email hello@example.org
forma forms list
```

Authenticated portals — one-time manual login into Forma's own browser profile:

```bash
forma login https://eservices.city.ca      # headed browser, you log in, press Enter
forma fill  https://eservices.city.ca/permit
```

Forma never sees or stores a password. The profile holds the cookies the *site*
wrote, and they survive between runs.

## Harvest — killing the cold start

The tax on a system like this is the first fill: the BC well form has 281
fields and Forma starts knowing nothing. So point it at a form you already
completed and it reads the answers back out:

```bash
forma harvest last-years-well-report.pdf --name "BC well report"
```

It proposes each non-empty value with the fact key it would file it under, you
confirm or reject, and the form's field→fact mappings are remembered too. In
practice: one harvest of the well report seeded 22 facts from 281 fields, and a
blank copy of that same form then auto-filled all 22 with **zero** questions.
Across eight real applications from an empty library (`corpus/coldstart_check.py`):
304 facts harvested, **402 fields auto-filled**, 402 verified, 8/8 forms
recognised. A form it has never seen still auto-fills nothing - a fact is not
permission - and arrives as suggestions to confirm instead.

Two rules keep it honest:

- **An unchecked box is not a fact.** Absence of evidence isn't evidence, so
  blank fields and unticked boxes are skipped, not learned as "no".
- **Provenance is not vouching.** A reviewed harvest produces confirmed facts; a
  blind `--yes` bulk import does not — those still get asked once before they
  can auto-fill.

## The rules it enforces

- **Escalation by default.** A fact in the library is not permission to fill a
  field on a form Forma has never filled — it becomes a *suggestion* you confirm.
  Auto-fill needs a remembered mapping **and** a confirmed **and** confident fact.
- **Nothing is submitted without explicit approval.** Through the Hermes tool it
  takes two independent flags, so an agent can't approve on your behalf.
- **Verify, don't assume.** Every field is read back out of the live form (or the
  PDF's embedded field values) after writing; a mismatch is reported as a failure.
- **"I don't know" is a valid answer.** A mapping pointing at a deleted fact
  re-asks rather than guessing.
- **Local only.** The library is `~/.forma` (0700), files 0600. Nothing leaves
  the machine except the form you pointed at.

## Tests

```bash
.venv/bin/python -m pytest -q
```

402 tests, plus two real-form corpora (`corpus/README.md`): 70 public
PDFs, 5,208 fields, accuracy 1.000 / coverage 0.997 as shipped (every field left blank is a signature Forma must not make — but see DESIGN.md §10.87 for why that is not a completion rate), and 29 real public web
forms, 1,325 fields, accuracy 1.000 / coverage 0.817 — or **0.971** over the
fields those pages actually show, since 134 of the rest are hidden by the
forms' own conditions. Those 29 forms partition exactly: **17 live, 7
credential-gated or server-driven, 5 closed by the granting body** — and
nothing is dropped from the denominator without a named cause. Those twelve
are measured too, against the same kind of reference the PDF numbers use:
scored against a **frozen denominator of 482 controls their authors declared in the DOM**, counted with no reader in the loop
(`corpus/webtwin_check.py`), Forma finds **0.994** of them — **1.000** of the
ones on pages it will read at all, the shortfall being a login wall's own
username and password — and **1.000** of what it offers is a real author
control. Harvesting the 62 filled PDFs back proposes 2,994
facts and mis-keys 0 of the 2,520 that can be checked. Reopening all 70 with
`review()` reads back 1,091 of 1,091 written values and re-asks none of them. The browser tests run against `examples/hard_form.html`, a
deliberately hostile page: React-style controlled inputs that revert naive
value writes, a shadow-DOM field, a same-origin iframe, a radio group, a native
select, a file input, and a custom div-combobox that Forma must refuse rather
than fake. `tests/test_session_auth.py` proves a login survives across separate
browser launches.

### Validated against a real government form

Forma has been run end-to-end against the BC government's
[Well Construction/Alteration report](https://www2.gov.bc.ca/assets/gov/environment/air-land-water/water/water-wells/well_construction-alteration_form.pdf)
— a real 281-field, 2-page AcroForm. It resolved every field, escalated the 10
required text fields, filled 22, and rendered correctly. Three defects that only
a real form exposed are now fixed and pinned by regression tests
(`examples/make_pdf_fixtures.py::tricky`):

1. **One field drawn twice** — a PDF field can own several widget annotations
   sharing one value. Forma was suffixing them into a phantom `#2` field and
   would have asked the same question twice; now they merge, and every widget's
   appearance is updated so neither copy renders blank.
2. **A required signature** — the form marks the signature field required, which
   Forma will never fill. It is now excluded from the interview and reported as
   `needs_signature` rather than failing the run or forging a signature.
3. **Values that don't fit** — the form hard-codes 12pt type into a 62pt box, so
   `WIDP-104882` stored perfectly and *printed truncated*: field-level
   verification passed while the page was wrong. Forma now shrinks to fit like
   Acrobat does, and warns when even the floor size won't fit.

## Flat PDFs (`--flat`)

Most municipal forms have **no fillable fields at all** — 7 of 11 in the real
corpus, including every Nelson event and grant form. Almost none are scans,
though: they are Word exports with a text layer, where the blank is a ruled
line, a bordered table cell, or a run of underscores.

```bash
forma resolve nelson-special-event.pdf --flat     # find the blanks
forma fill    nelson-special-event.pdf --flat --out filled.pdf --submit
```

Across the 7 previously-impossible forms this finds **357 blanks — 73 % of them
automatically labelled** from the surrounding text, including **62 tick boxes**.
It reads three different ways of drawing a blank: a vector rule, a bordered
table cell with the caption printed inside it, and a run of underscore
characters typed straight into the text.

It is **opt-in on purpose**. Forma never silently downgrades to it, because the
guarantee is weaker: an AcroForm fill is verified by reading the value back out
of the field dictionary, while an overlay can only re-extract the text layer
around the slot and confirm the value is now present there.

Opting in is not open season, either. Pointed at a 51-page programme guide the
channel found 60 "blanks" — table borders and underlined links — so it now
measures blanks per page against words per blank and refuses a document that
reads as prose:

```
bc-gaming-grants-info.pdf does not look like a form: only 1.2 blanks per page
over 51 pages. Forma would be drawing answers onto prose. If it really is a
form, re-run with prose_ok=True (CLI: --force-flat).
```

### Scans (`--ocr`)

A true scan — an image with no text layer at all — needs one more step down:

```bash
forma fill scanned-application.pdf --ocr --out filled.pdf --submit
```

Forma cleans the page before it asks anything of it — flatten the lamp
gradient, threshold from the image's own histogram, despeckle, then measure and
correct skew (to within 0.04°). Labels come from OCR of the *cleaned* image;
the write-on lines are recovered as long runs of dark pixels on the straightened
one, then mapped back onto the untouched scan. Answers are drawn along the
page's measured tilt so they sit on the rule. Requires
[Tesseract](https://tesseract-ocr.github.io) (`brew install tesseract`).

On a realistically degraded scan — skew, grey lamp gradient, sensor noise, JPEG
artefacts — that preprocessing is the whole ballgame: **5 slots without it, 63
with**. A clean rasterisation flatters OCR badly and is not a useful test.
On the fixture I drew, scan detection reaches precision 1.00 / recall 1.00 on
ruled blanks — but that is one synthetic form. The honest number comes from
real ones, scored against the **form author's own boxes**: take a fillable
government form, degrade it into a 300 dpi scan, read the scan, and compare
with the widgets its author drew (`corpus/scanauthor_check.py`).

| 44 forms, 1,573 author boxes | |
| --- | --- |
| recall | **0.861** |
| precision, every extra blank charged | 0.719 |
| precision once the author's own silence stops counting | **0.917** |

Of the 568 blanks it finds where the author drew no box, 418 sit in a column
he boxes on another row (a budget grid ruled throughout and boxed in part),
69 are found independently by *both* rungs, and only **53 are seen by the
scan alone** — one in thirty-six of what it finds.

That reference moves for neither rung. `corpus/scan_harness.py` still
compares the scan reading with the *vector* reading of the same page — 13
forms, agreement **0.736** — but that is a measure of how far the two readers
differ, not of how well a scan is read: it fell from 0.884 to 0.751 in a week
while the scan reader was untouched, because every improvement to the vector
rung added blanks a scan cannot see.

Of the ruled blanks the scan does miss, one was never a blank — the vector
reference counts the odd table border. And the reference itself is now
measured: three corpus forms exist twice, flat and fillable, so the fillable
twin's widgets are the form author's own statement of where a person writes.
Against those 450 boxes the flat rung scores recall 0.956 / precision 0.793 —
and against **2,972 boxes on 50 fillable forms read as if printed**
(`corpus/selftwin_check.py`) **recall 0.889 / precision 0.768**, or **0.851** once the author's own
silence (a column he boxes on another row, a signature line no AcroForm can
carry) stops being counted against it — which is the margin of error on every
scan figure above. Captions are measured too, and separately: across that
same reference `corpus/caption_check.py` finds that **1,019 of 10,654
caption reads — 94 % of every caption spanning more than one printed
line — used to be read in the wrong order**, because caption words were
ordered by x alone with no row grouping. They are now read row by row. Against real write-on lines only,
recall is **0.911** (`corpus/scansplit_check.py` attributes every miss, per
form, to the scan reader or to the reference).

So tick boxes on a scan are all but solved — found by their shape in the ink
mask, since OCR reads an empty square as "O", "0", "[]" or nothing — and
**ruled blanks are the weak half**: a little over half of them survive the
round trip. Some of that gap is the reference rather than the reader (the
vector rung counts table-cell borders that are not write-on lines at all),
which is why it is reported as *agreement* rather than precision.

**Verification here is by render inspection**, because there is nothing else to
read: Forma renders each filled slot and checks both that the page *changed*
there (against a pristine copy) and that OCR *reads back* what it wrote. Each
field's evidence — changed pixels, OCR text, similarity — comes back in
`render_evidence` so you can see the proof rather than take Forma's word.

Still treat every OCR result as a draft — labels are only as good as the scan,
and it is the slowest path by far (seconds per page).

But form-memory **does** carry across re-scans. Because OCR renames blanks
between passes over the same sheet (`length_of_residency` one time,
`lengthofresidency` the next), scanned forms are identified by *where the blanks
are* rather than what they are called: the form by a hash of quantised slot
positions, each remembered mapping by nearest-neighbour position. Fill a form
from one scan and a later, differently-tilted scan of the same form is
recognised and filled with **no questions at all**.

Known limits: about a quarter of slots can't be labelled from nearby text and
surface as `p2_slot_7`; a caption the form author placed oddly can put a value
on the wrong line; and ticking is additive, so there is no way to un-tick a box
that was already marked. Always look at the
rendered result before sending a flat-filled form anywhere.

## Not in scope (yet)

Multi-page and conditional web forms, custom div-dropdown widgets, CAPTCHAs,
multi-user profiles, and un-ticking a box that a form already shows as marked.
