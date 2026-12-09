# Forma — design lockdown (v0.1)

Standalone form-filling system, wrapped so Hermes can drive it. Write of record. Read it, scrutinize it, edit it, then build.

## 1. The decision: standalone core, Hermes-wrapped
You asked whether Forma is a Hermes capability or a standalone thing. Answer: **standalone core, Hermes as the driver.** Three layers, so neither is married to the other:

1. **Core** — language- and agent-agnostic. Does the real work: knows how to read a form, resolve/ask for the fields it needs, fill, verify. Exposed as a **library (API)** plus a thin **CLI**.
2. **Driver** — whoever drives it. Hermes (me) is one driver, wired as a **tool** so "Forma, fill the parade permit" works in chat. A human in a terminal can be another driver. Nothing in the core assumes Hermes.
3. **Library** — the user's persistent answer store; the thing that gets smarter over time.

Why: a standalone core keeps it testable, portable, and not hostage to Hermes internals. Wrapping it as a Hermes tool gives you the "inside you, Hermes" experience without the core living inside Hermes. If Hermes changes or you swap agents, the core + your library survive.

## 2. Components
- **`forma` core** (the brain): decides what a form needs, what it already knows, what to ask.
  - `resolve(form)` → list of fields + types + required/optional (from the DOM / a11y tree + past fills).
  - `ask(missing)` → produces the interview (only the gaps).
  - `fill(form, plan)` → drives the browser, sets fields, verifies.
- **`forma-browser`** (the hands, web): browser automation. Playwright-style, wrapped behind an interface so the driver provides the page. Hermes's browser tool can be the page driver.
- **`forma-pdf`** (the hands, PDF): fills fillable PDF forms (AcroForm/XFA fields) — reads field definitions, sets values, writes a saved copy with layout intact. Uses the existing `pdf` skill tooling (pymupdf / marker) rather than reinventing. Herds non-fillable (scanned) PDFs separately: OCR + overlay is a distinct, later path, not the MVP.
- **Routing rule:** Forma picks the channel by the form's type — web URL → `forma-browser`; `.pdf`/fillable PDF → `forma-pdf`. The same interview + fill + verify + learn loop runs either way; only the "hands" swap.
- **`forma-lib`** (the library): two tables:
  - **facts** — stable things about the user/org/people/places (name, address, CRA BN, event details, contacts).
  - **form-memory** — per recognized form type: which field maps to which fact/past answer, so the next fill of the same form is nearly instant.
  - Versioned, human-editable (plain files or SQLite), local-only. Deduped and pruned (a growing-but-bounded library, not a junk drawer).
- **`forma-tool`** (Hermes wrapper): a thin tool/skill that turns "fill <form> for <thing>" into: interview → drive browser → confirm → submit → learn.

## 3. The loop (the heart of it)
1. **Point**: the user gives a form (URL / upload / description), or Forma knows a recurring one.
2. **Read**: resolve the form's fields.
3. **Reconcile**: what do I already know (facts + form-memory) vs what's missing?
4. **Interview**: ask ONLY the missing pieces, one focused question at a time, with a recommended default where sensible. The user answers; answers get stored as facts.
5. **Fill + verify**: drive the browser, set every field, re-read to confirm nothing was missed, show the user a summary.
6. **Confirm + submit**: the user approves before anything goes out.
7. **Learn**: record field-to-source mappings + any corrections. Next time, less to ask.

## 4. How it improves over time
- Every fill captures "form X, field Y, came from fact Z." 
- Corrections supersede: if the user fixes a field, the library updates (and we stop re-asking that).
- A recognized recurring form drops its asking burden toward zero.
- Base-rate honesty (your rule): the library must be able to say "I don't know" and not fill a field from a stale guess. Unverified = asked.

## 5. Security / privacy
- The library holds the user's real personal + org data. Store it **locally, unencrypted-at-rest-is-a-choice but at least permission-gated**, never exfiltrate outside the box.
- Anything destined for a third party gets **explicit approval before submit**.
- No forms filled that the user hasn't pointed at. No silent data collection from forms.

## 6. Scope
**MVP:** point at a form (web URL **or fillable PDF**) → resolve fields → interview for gaps → fill → confirm → submit/save → store facts + form-memory. Recurring-form speedup. Hermes tool + CLI driver.
**Later:** multi-page/conditional forms, file uploads, spreadsheet/CSV bulk fills, grant-specific templates, multi-org profiles (nonprofit vs personal).

## 7. Locked decisions (2026-09-05) + open items
1. **Browser driver**: **Playwright**. Forma owns its own Playwright browser; Hermes issues via the tool. LOCKED.
2. **Library format**: **plain files, no SQLite**. Facts + form-memory as human-editable files; a lightweight index (NOT a DB engine) if querying is ever needed. LOCKED.
3. **Auth**: **pre-authenticate; never store passwords.** The user logs the browser in before pointing Forma at the form. **OPEN ITEM to solve: how a pre-authenticated session interacts with Playwright's isolated context/contexts** — i.e. reuse the user's existing logged-in browser profile vs Playwright's own persistent-profile with a manual one-time login. This needs a designed answer before we claim auth works.
4. **Confidence**: **default to escalation** — when unsure, ask, don't auto-fill. Auto-fill only from a fact that's been confirmed (>=1 use) AND high confidence; otherwise escalate to interview. LOCKED.
5. **Scope**: **single-user first.** Multi-user = a future copy/concurrent version, not now. LOCKED.

Open items still to lock before build:
- **Playwright auth mechanics** (Q3 item: reuse a real Chrome profile / persistent context + one-time manual login).
- Form types to target first (recurring nonprofit forms + the City's event software).

## 8. Next step
Lock the two remaining items (Playwright auth mechanics; first form targets). Then prototype the thinnest end-to-end slice: one real form, one interview, one fill, one grant the library learns. Scrutinize that, then build out.

## 9. Risks (from 2nd opinions, GLM-5.3 + Kimi-K3, 2026-09-05) — design must answer these
1. **Real-form fill mechanics** (Kimi, strongest): modern forms are React/Angular controlled inputs (setting `.value` does nothing; dispatch native setters/input events), closed Shadow DOM, cross-origin iframes (reCAPTCHA/payment), div dropdowns, virtualized selects, async address autocomplete, date pickers, conditional/multi-step fields, and anti-bot (Cloudflare/reCAPTCHA-v3; Playwright is detectable). Re-read verification is unreliable (app state ≠ DOM). **Response:** prototype against a genuinely hard real form, not a clean one; split fill into per-field-type handlers; verify via app-side signals where possible, not just DOM re-read.
2. **Auth/session staleness** (GLM, load-bearing): interview loop makes pre-authd portal sessions stale/2FA-reprompt mid-fill → dead session or a login re-render misread as the form. Most real target forms live behind auth (city portals, CRA, grants). **Response:** design an explicit session-warmth/refresh + login-re-render detection + short-per-step interviews; the "open item" is really a scope gate for auth'd-form support.
3. **Form identity** (Kimi): key form-memory by a stable fingerprint (DOM/content signature + resolved name), NOT the URL (gov URLs churn).
4. **Special input types** (Kimi): file uploads (`setInputFiles`), radios/checkboxes, native setter events — handle explicitly, not as generic "set a field."
5. **PDF forms**: a big share of the real forms are fillable PDFs (AcroForm/XFA), which need `forma-pdf`, not the browser hands. Distinguish *fillable* (fields settable + layout preserved) from *scanned/non-fillable* (OCR + overlay = a separate, later path). PDF-specific traps: XFA (dynamic) forms, fonts not embedded breaking field boxes, needing a flattened+signed output for some agencies, and verify-by-embedded-field-read not eyeballing. Scanned-PDF support is explicitly NOT in the MVP.



---

## 10. Amendment (2026-09-09): flat PDFs move into scope

The design locked scanned/non-fillable PDFs *out* of the MVP (§2, §6, Risk #5).
A corpus of 11 real forms overturned the assumption behind that call:

- **7 of 11 had no AcroForm layer** — including *every* City of Nelson event and
  grant form. RDCK's grants have no PDF at all (online submission only).
- But almost none of them are **scans**. They are Word-to-PDF exports that still
  carry a full text layer. The blanks are either vector rules, bordered table
  cells, or literal underscore runs in the text.

So the original scope line was drawn in the wrong place. "Non-fillable" was
treated as one category; it is really two:

| | what it is | status |
|---|---|---|
| **flat-vector** | text layer + rules/underscores | **now supported** (`forma-flat`, opt-in `--flat`) |
| **true scan** | image only, no text layer | **now supported** (`--ocr`, Tesseract) |

`forma-flat` draws answers onto the page. It is deliberately **opt-in**: Forma
never silently downgrades to it, because its verification is weaker. An AcroForm
fill is verified by reading `/V` back out of the field dictionary; an overlay can
only re-extract the text layer around the slot and confirm the value is now
*present there* (PyMuPDF returns whole intersecting lines, so the label comes
back too). That is a real reduction in guarantee, and the channel says so rather
than pretending parity.

### 10.1 The reliability ladder

Supporting these does not make them equivalent, and Forma should never let a
caller forget which rung they are on:

| rung | how a value is verified | labels come from |
|---|---|---|
| **AcroForm** | read `/V` back out of the field dictionary | the form's own field names / tooltips |
| **flat-vector** (`--flat`) | re-extract the text layer around the slot; can only prove the value is *present there* | text printed near the blank |
| **scan** (`--ocr`) | **render inspection**: the page changed here, and OCR of that crop reads back what we wrote | OCR output - as good as the scan, no better |

Each rung down is opt-in, and none of them is ever selected automatically.

### 10.2 What the scan rung actually required

Supporting scans turned out not to be "call Tesseract". A realistic scan - one
with skew, a lamp gradient and JPEG noise, rather than a clean rasterisation -
took slot detection from **34 blanks to 5**, with every label garbage ("SPS",
"OG Ow AAS"). Three degradations each defeat a different stage, so the pipeline
has to undo them in order:

1. **flatten illumination** - a lamp gradient means no single global threshold
   fits the page; one side saturates to black.
2. **threshold from the image** - a hardcoded 128 was off by ~45 levels on a
   real scan. Otsu, taking the *midpoint of the winning plateau* (argmax returns
   the ink level itself on a cleanly bimodal page, so nothing came out as ink).
3. **despeckle** - the noise Tesseract turns into stray letters.
4. **deskew** - a 0.8 degree tilt moves a full-width rule ~7pt end to end, so it
   is never a long dark run in any single pixel row and line detection simply
   stops. Measured by projection profile with sub-pixel accumulation
   (whole-pixel rounding pinned the estimate to the sampling grid at 0.2 degrees
   of error; sub-pixel weighting brought it to 0.04).

Detection then runs on the straightened image and every coordinate is rotated
**back** onto the untouched scan - Forma fills the document it was given, it does
not replace it with a cleaned-up one. Values are drawn along the measured tilt
so they sit on the rule rather than drifting off it.

Result on that same realistic scan: **5 slots -> 63**, with real labels.

**Verification is the honest part.** A scan has no field dictionary and no text
layer, so there is nothing to read back. The check is the one a person would
make: render the slot on the finished page and ask two independent questions -
did the page *change* here (against a pristine copy), and does OCR of that crop
*read back* what we wrote. Both are needed and neither suffices: 1pt text marks
the page but cannot be read; text drawn off-page reads as nothing changed.

### 10.3 Identity when the labels are unreliable

Risk #3 said key form-memory on a fingerprint, not a URL. The scan rung breaks
that further: it has no field names at all, and the labels it invents come from
OCR, which renames things between two passes over the *same sheet of paper*
("Length of Residency" one run, "LengthofResidency" the next). Two failures
follow, and fixing only the first is useless:

1. the **form** no longer re-identifies, so memory never matches;
2. even if it did, every **mapping** is keyed by a name no current slot has.

So both are keyed on where the blanks are:

* **form identity** - a hash of coarsely quantised slot positions, matched by
  *containment* rather than Jaccard. Noise changes how many faint rules the
  detector finds (61 slots on one pass, 48 on another, 31 in common); Jaccard
  reads 0.40 and calls it a different form, containment reads 0.65 and calls it
  the same form seen less completely. A minimum number of matching blanks is
  required alongside the ratio, because a ratio alone is meaningless on a sparse
  form.
* **slot identity** - remembered mappings carry their position and are
  re-attached by *nearest neighbour*, one-to-one, within a tolerance. Alignment
  deliberately does not reuse the quantised tokens: a blank sitting on a bucket
  boundary flips between runs, which is survivable when matching a whole form by
  overlap but not when deciding which blank an answer belongs in.

Both live in **straightened** space. Page coordinates still carry each scan's
own tilt, so the same blank on two scans at +0.8 and -0.6 degrees looked like
two different places - geometry recorded in page space is not invariant and the
form failed to re-identify (overlap 0.05). Identity is also taken from the
printed **rule**, not from the write anchor, because the anchor is derived from
where OCR thought the caption ended and so inherits the very instability this is
meant to escape.

Measured end to end: a form filled from one scan, then met again as a
*separately degraded* scan, re-identifies and auto-fills every remembered field
with no answers supplied. An unrelated form scanned the same way scores 0.0.

### 10.4 Detection precision on scans

Geometric identity made a second problem measurable: recall was fine but
**precision was 0.51** - on a form with 36 blanks, a scan produced 61
detections, half of them phantom. Comparing scan detections against the vector
original (matching by position) turned three separate causes into fixes:

1. **Fragmented rules.** A printed line arrives from a scan as several runs at
   slightly different rows - JPEG ringing breaks it, residual skew shifts it -
   and a greedy "merge into the first group that fits" pass stranded the
   fragments as separate blanks (a 526pt rule with phantom 103pt and 51pt
   slivers stacked on it). Replaced with banding by row, then a union of
   overlapping intervals inside the band, which is order-independent.
2. **Prose read as rules.** At scan resolution a blurred line of body text
   merges into a long dark run. A rule has white space directly above it; a text
   baseline has the bodies of the letters.
3. **OCR ringing hiding real blanks.** Tesseract reads the rule itself as
   characters, and the strings it invents cannot be enumerated - a filter
   covering "ee"/"a"/"_" was beaten in turn by "eT", "$$" and "SSS", each of
   which made a blank line look already filled. The rule is now structural: on a
   scan, a token of fewer than three characters, or one made of a single
   repeated character, floating inside a long blank is ringing rather than
   content. Being wrong in that direction is safe, because Forma then offers to
   fill the blank.

Result across two independently degraded scans of the same form: **precision
1.00, recall 1.00** on ruled blanks, and form re-identification rose from 0.65
containment to 1.00 once the phantoms stopped polluting the signature.

**That number is one synthetic form, and §10.33 replaces it with the corpus.**

**Closed, 2026-09-27:** checkboxes on scans. In a vector PDF a tick box is a
Wingdings glyph sitting in the text layer and can simply be read; on a scan
there is no glyph and no text layer, and OCR is no help - Tesseract reads an
empty square as "O", "0", "[]" or nothing at all, depending on the scan. So
the box is found by its shape in the ink mask instead: a short horizontal run
of ink, a second run of the same width below it at a distance that makes the
pair roughly square, ink down both sides, and an empty middle.

Three things that had to be right, each found by a wrong answer:

1. **Size is stated in points, not pixels.** The first version used a pixel
   band tuned at 200 dpi, which both missed real boxes (a 12pt box renders 37
   pixels wide, over the 34-pixel ceiling) and admitted letters. In points the
   floor does the discriminating work on its own: body text is about 5pt tall,
   a tick box 8pt and up. The same threshold then holds at 150 and 300 dpi.
2. **A thick border is one box, not four.** A scan renders a hairline as two
   to four pixels, and every row of it is a candidate top edge. Detections are
   merged by centre distance; a grid key splits whenever a box straddles a
   cell boundary.
3. **The "is it empty?" inset has to scale with the box.** With a fixed 2px
   inset the border itself sits inside the measured interior, so every empty
   box on a real scan reported itself as already ticked - the same shape of
   error as `bool('Off')`, and just as invisible to a passing test on clean
   input.

On a degraded scan (0.6 degrees of skew, sensor noise, JPEG at quality 55)
this finds all three empty boxes with their captions, leaves the one already
marked with an X out of the blanks, and draws the tick inside the box on the
tilted page.

**And it found something the vector rung had been walking past.** Measuring
the scan rung against the vector reading of the same page turned up eighteen
"phantom" tick boxes on the CRA T1235 - which are not phantoms at all. They
are the eighteen Yes/No boxes on the directors' worksheet, *drawn* as
rectangles rather than typed as Wingdings glyphs, so the glyph reader never
saw them and the form's most important question was invisible. The vector
path now reads them straight out of `page.get_drawings()`, which is exact and
free - no raster, no OCR. Two things it has to get right:

- **A run of touching squares is a comb**, one character per cell for a postal
  code or a date, not a row of tick boxes. Rejecting the whole *row* was the
  obvious fix and the wrong one: it threw away a real "Yes" box standing next
  to a postal-code comb. Only the touching run is dropped.
- **Some forms are written sideways.** The T1235 and T1236 are landscape forms
  laid out inside a portrait page with `/Rotate` 0 and every line of text
  running bottom-to-top. Nothing announces it, and "the words to the right of
  the box" then picks up a different row of the table. The caption search now
  takes its axis from the page's dominant writing direction, which turns
  `'No Phone number - - Date'` into `'No'`.

The lesson generalises past checkboxes: **the weaker rung found a defect in
the stronger one.** Ground truth was the vector reading, the scan disagreed,
and the scan was right.

### 10.5 What 33 real forms changed

Amendment, 2026-09-26. Forma was tested against a corpus of public forms
nobody designed it for: Government of Canada (CRA T2, T3010, RC1, T1044,
T1235, T1236, GST44), SSHRC, the BC corporate and society registries, and
municipal / foundation grant applications (Halifax, Mackenzie, RDCK, Victoria
Foundation), plus the BC employment-standards forms. 64 documents, 4,649 fields. `corpus/README.md` carries the numbers and the
full defect list; this section records what the exercise changed in the
design's own terms.

**Verification that agrees with itself is not verification.** Accuracy on the
first run was 0.703, and the single largest cause was one call site using
`bool()` where the rest of the system uses the shared `truthy()`:
`bool('Off')` is `True`, so every checkbox deliberately left clear reported
itself ticked. §4's "one definition of checked" existed precisely to stop
this and was bypassed in one place. The lesson is not "add a test" but that a
shared primitive has to be reached for by *every* path, including the
verification path that is supposed to be the check on the others.

**The reliability ladder needs a rung below its bottom.** §10.1 orders the
channels by how strongly they can verify: AcroForm reads /V back, flat
re-extracts text, scan inspects a render. The corpus showed /V readback is
weaker than it looks. A value can be stored perfectly and printed wrong:
clipped by a box the form sizes in a font pymupdf cannot measure, truncated
at render time by `/MaxLen`, or - worst - a radio group where /V names the
right choice while every option in the group is drawn ticked. None of these
are visible to the channel that wrote them. So the corpus harness bakes the
filled copy (widget appearances become page content) and re-extracts the text
inside each widget rectangle. That check is independent of the mechanism
being checked, and it is the only reason defects 4, 7 and 8 were found at
all. Render inspection is not the *scan* rung's compromise; it is the
strongest check available on every rung.

**Refusing is a result.** The corpus scores what Forma wrote (accuracy) apart
from how much of the form it was willing to write (coverage), because the
design's escalation-by-default stance means a field declined with a reason -
"this blank is 27pt wide and the value needs 90", "this box holds 9
characters and the business number is 15" - is correct behaviour, not a miss.
Collapsing the two into one number would have rewarded exactly the silent
truncation the ladder exists to prevent. Final: accuracy 1.000 over 3,276
written fields, coverage 0.980, with every one of the 318 render-audit
failures already carrying Forma's own warning - the independent check found
nothing Forma had not already said out loud.

**An opt-in rung still needs a floor.** §10.1 says the overlay rungs are
opt-in and never auto-selected, on the grounds that the human accepts weaker
verification deliberately. That is necessary but not sufficient: pointed at a
51-page programme guide, the overlay channel found 60 "blanks" - table
borders and underlined links - and wrote the applicant's name across all of
them. Opting into overlay fill is not opting into writing on a brochure. The
channel now measures blanks per page against words per blank and refuses a
document that reads as prose, with `--force-flat` for the human who insists.
The thresholds are calibrated on the corpus, not guessed: real flat forms run
4-34 blanks a page, the guides 1.2-1.3.

**Hybrid XFA is the norm, not the exception.** Every Government of Canada
"fillable" PDF in the corpus carries an XFA packet; the usable ones also
carry real AcroForm widgets (RC1, T2, T1044, GST44). Refusing on the presence
of XFA would have dropped them all. Only dynamic XFA - a packet with no
widgets, which renders as a "please open in Acrobat" placeholder - is
genuinely unfillable (T3010, T1235, T1236), and Forma says so plainly.

**The channel mix is shifting under the design.** Regional grant programmes
have largely left PDF behind: Columbia Basin Trust, RDCK ReDi and the
Kootenay community foundations all run online portals, and what stays a PDF
is the guide, not the application. The web channel, not the PDF channel, is
where community grant work will actually happen.

### 10.6 Asking for a length that fits

Amendment, 2026-09-26. A PDF text field may carry `/MaxLen`. The field
dictionary stores whatever you write into it; the *viewer* prints only the
first N characters. So a business number written into a 9-character comb box
is stored whole and printed short, and `/V` readback sees nothing wrong.

Refusing the write - the first fix - was correct but late. By the time
`set_field` runs, planning has already decided this field was handled, the
interview is over, and the person is no longer in the conversation. The
constraint belongs where the answer is chosen, so `FormField` now carries
`max_length` (from `/MaxLen` on PDFs, from `maxlength` on web inputs) and:

- a remembered or suggested value that cannot be stored is **not proposed**;
  the field becomes a question instead;
- the question says how much room there is - "Initials (required) (at most 4
  characters)" - and carries `max_length` for the Hermes path;
- a suggestion that would be clipped is withheld, with the reason given;
- an answer that still does not fit is left blank rather than clipped, and
  that is the second skip (after a signature) that a caller cannot override
  by insisting - honouring them there would mean writing something false.

The abbreviation a person gives for a 4-character "Organization name" box is
remembered against that form, not promoted to the library's answer for the
organization's name everywhere.

### 10.7 Resolution is not the lever

Amendment, 2026-09-27. The scan rung loses about three fifths of a dense
form's blanks. The obvious explanation was resolution - small table cells are
a few pixels of ink at 200 dpi and the JPEG eats them - so the same three real
forms were re-scanned and re-read at 300 dpi. Recall 0.438 -> 0.431,
precision 0.923 -> 0.922. Within noise, and if anything slightly worse.

Higher resolution gives Tesseract more to hallucinate along a printed rule,
and the occupancy test - deliberately conservative, because a blank that looks
filled is withheld rather than offered - then hides the blank. The lever is
the noise model, not the pixel count.

The experiment was still worth running, because it exposed three defects that
had nothing to do with resolution:

- **The ringing filter was case-sensitive.** `len(set(token)) == 1` treats
  `EeeEEE` as three distinct characters; it is one letter in two cases. Six
  real blanks on the T1236 were hidden by it, and would have been hidden at
  any resolution that produced that string.
- **The anchor path had no noise rule at all.** The occupancy test filters
  OCR ringing; `_anchor_for` did not, so `eee` sitting in the middle of a rule
  became the caption and the write anchor followed it 425 points along a
  571-point blank, into the next column. A value written there is not a near
  miss - it is an answer in the wrong field.
- **A dark-filled square is not a tick box.** The vector rung offered seven
  section markers - a black square with a white letter in it - as checkboxes
  on the BC co-operative annual report. The scan rung had been refusing them
  all along, because it asks whether the box is *empty*. The vector path now
  requires the outline to be unfilled or white-filled.

Two of the three were found by the weaker rung disagreeing with the stronger
one. That is now twice this harness has caught the vector path being wrong
about checkboxes, which is a standing argument for keeping a second,
differently-wrong reader pointed at the same page.

### 10.8 Recall on scans: what actually bought it back

Amendment, 2026-09-27. 10.7 falsified resolution as the lever. Three changes
to the occupancy and anchoring tests took the scan rung from **recall 0.438 to
0.573** on the same three real forms, and none of them loosened the
false-fill guard:

1. **A caption printed inside a cell is not an answer.** A bordered cell often
   prints its own question inside it, in the same band as its bottom edge, and
   the occupancy test read that as content already written there. The
   discriminator is structural: a caption starts at the cell's left edge and
   leaves at least half the cell free. Text running past halfway is the cell's
   content, whatever it says - exempting that turned nine occupied rows on the
   T1236 into offered blanks, which is an invitation to write over printed
   text, so the threshold is drawn where the measurement put it.
2. **A table row is split into its cells at the vertical borders.** The vector
   rung has always done this; the raster rung read a whole row's bottom edge
   as ONE blank. "Amount of non-cash gifts $____ | Total amount of gifts
   $____" arrived as a single 571-point slot, and an answer written into it
   lands wherever the anchor happens to fall.
3. **A cell that holds a tick box is answered by ticking, not by writing.**
   Splitting immediately found the "Associated charity: [] Yes [] No" cell and
   offered it as somewhere to write. Text slots whose writing area contains a
   detected box are now suppressed - on both rungs, which removed six more
   bogus slots from the *vector* reading too.

The measure changed with them. "Precision against the vector rung" is not
precision: this harness has now caught the vector rung being wrong about
checkboxes twice, so it is a reference, not truth. Detections the vector rung
lacks are reported as **extra** and checked by rendering them. Of the extras
sampled on the T1236, three of four were real blanks the vector rung misses;
the fourth was the tick-box cell, which change 3 then removed.

Remaining honest number: a scan of a dense government form still loses about
two fifths of its blanks, and the losses are now mostly short rules inside
dense tables rather than whole rows.

### 10.9 The web channel, measured

Amendment, 2026-09-27. Every number in this design until now came from PDFs.
The web channel has a corpus too: five real public grant forms (two RDCK
JotForms, the BC CRNS community impact grant on Ninja Forms, the Town of
Golden ReDi portal, the City of Kamloops application), snapshotted from the
live sites and filled from the local copy.

That snapshot is not laziness, it is the submit rule taken seriously. Typing
into a live third-party form can reach the organisation that published it -
JotForm records partial entries - and 3.6 says nothing goes to a third party
without explicit approval. A local copy keeps the real markup, field names,
labels and client-side behaviour while making it impossible for a keystroke
to leave the machine.

**Accuracy 0.977 of what it wrote; coverage 0.203 of what it found.** The
coverage number is one gap wearing five forms' clothing: 135 of 217 fields
are on later *steps* of a multi-page JotForm. Forma fills the step in front of
it and reports the rest as "not visible on the current step of this form".
Multi-step traversal is the next real piece of work on this channel, and it is
now a measured gap rather than an impression.

Four of the six defects the corpus found were about *waiting*, which is the
web channel's version of the PDF channel's silent truncation:

- Clicking a field before typing into it waits for a pointer target. A form
  whose inputs sit under a sticky banner then costs the full timeout per
  field - twenty-five minutes for one 135-field form. `fill()` asks only for
  visible, enabled and editable, which is what matters.
- A hidden step is not an error to wait for. A 400ms probe answers "can this
  be typed into at all?" immediately, and every action carries a 2.5s ceiling
  rather than the 15s default.
- A styled radio leaves the real input under a drawn one, unclickable.
  `check()` waits for a hit target that never arrives; the label is what a
  person clicks.
- A channel that failed to resolve was never closed, because only `run()` had
  a `finally:`. One login wall leaked the browser driver and took every form
  after it down with "Sync API inside the asyncio loop".

The other two are the same lesson this design keeps relearning from the PDF
side. A number input given an address is 10.6's `/MaxLen` problem in another
costume - the planner now refuses to *propose* a value the field cannot hold,
and asks instead. And an input mask that shows "(250) 352-4417" for
"250-352-4417" has stored exactly what it was given: verification compares
telephone fields by digits, because punctuation the page chose is not a failed
write.

### 10.10 Following a form through its steps

Amendment, 2026-09-27. 10.9 reported web coverage 0.203 and named the gap:
135 of 217 fields sat behind a Next button. That number was a measurement of
step one, not of the form.

Traversal lives in `execute`, not in the channel: write what can be written,
ask the channel to advance, try the rest, up to twelve steps. The loop is in
the core because it is about the *plan* - which fields are still unwritten -
and a channel that has no `advance` is simply a one-step form, which is how
the PDF channels keep working unchanged.

**Advancing is the channel's business** because only the channel can tell a
Next button from a Submit button, and on the last step of a JotForm they are
the same slot. `advance()` uses an explicit allowlist of next-step controls,
skips anything whose label reads like a submission, skips `type="submit"`
outright, and returns True only when a field that could not be typed into
before can be now. A button that does nothing, or a validator that keeps the
page where it is, has to read as "no progress" or the loop never ends. 3.6
still holds: nothing is submitted without the two-flag gate, and the corpus
run never sets it.

Two things the real forms taught:

- **A form's placeholder is a specification.** "(000) 000-0000" and
  "MM-DD-YYYY" are the page saying what shape it wants, and its validator
  refuses to advance without it - so a single unpunctuated phone number hides
  every field on every later step. Values are now re-punctuated into the
  advertised format before writing. Only punctuation moves: digits that do
  not fit the mask are left exactly as they were, because inventing or
  dropping a digit to satisfy a mask would be worse than failing.
- **"The form would not advance" is not a result.** The page has already
  rendered the reason beside the offending field. Forma reads those back and
  quotes them, preferring a message pinned to a field over the page-level
  banner, which turns a dead end into an escalation a person can act on.

Result: coverage 0.203 -> 0.359 across the web corpus, accuracy 0.977 ->
0.987. The RDCK extension request went from 7 fields to 37. The RDCK
reporting form still stops at step one, and now says why: its second step is
gated by a JotForm custom widget served from another origin, which the local
snapshot cannot load and which is outside the MVP even live.

### 10.11 Widgets, and what a coverage number is measuring

Amendment, 2026-09-27. 10.10 left custom widgets as the cap on web coverage.
The category turned out to hold three different things, and only one of them
is a real wall.

**A drawn combobox is not a custom widget, it is a dropdown.** Every design
system ships one: a control with `role="combobox"` that opens a listbox
somewhere else in the DOM. Its options are readable through `aria-controls`,
which is how a screen reader finds them too, and it is operated the way a
person operates it - open, then pick the option whose text matches, or type
if it takes typing. Refusing the whole class was the cap. A `contenteditable`
box is likewise just a textarea. What stays refused is an *inert* widget - a
div with `role="combobox"` and nothing behind it - because nobody can operate
that, and the refusal says so.

**A widget in an iframe is a field in another frame.** The channel already
walks frames; what was missing was the frame itself. With it loaded, Forma
fills the input inside the widget and reads it back.

**The wall is a credential, not a capability.** The RDCK reporting form's
second step is gated by JotForm's "Autofill from Excel" widget: an access
code and a button that fetches RDCK's project spreadsheet. Without a code
issued by RDCK nobody can satisfy it, and guessing at an organisation's data
service is not something this agent should do. So the run reports the reason
in the page's own words, naming the widget - "q153_typeA: This field is
required (answered by a widget: Spreadsheet to Form)" - which is the honest
end of the road rather than a hang.

**And the measurement needed saying out loud.** A snapshot of the outer page
cannot load a widget served from another origin, so the widget came up empty,
the validator said "required", and the form refused to advance - which
measures the snapshot, not the agent. The snapshotter now saves the widget
document beside the page and the channel serves it in place through an
explicit `route_map`, empty on any live run. The saved page also needs a
`<base href>` at its origin, because a builder's page is full of
root-relative URLs that resolve to `file:///s/static/...` and fail from disk,
taking the iframe down with them.

Coverage moved 0.359 -> 0.358 and the corpus gained a field. That is the
right kind of no-change: the wall moved from "Forma cannot" to "this form
needs a credential", and the number now says so.

### 10.12 The handshake, and what a replay is for

Amendment, 2026-09-27. A form builder's widget and the page that embeds it
talk over `postMessage`, and each checks the other's origin. A saved page
opened from disk has origin `null`, so the widget's request for its settings
is answered by nobody, and it renders an empty container. That is what made
112 fields on one grant form look unreachable: not a capability Forma lacked,
but a conversation the replay could not host.

The fix is to replay the saved document **at its own URL**. The channel takes
`serve_as`, fulfils that address from the file on disk, and navigates there;
the widget iframes are fulfilled from their saved documents at *their* own
addresses. The origins then line up exactly as they do live, the settings
arrive, the widget builds its fields, and Forma fills one and reads it back.
No request for the form document leaves the machine and nothing is ever sent
to the organisation - the whole point of replaying rather than visiting.

One thing had to be undone to make it work. The snapshotter used to inject a
`<base href>` at the origin so that root-relative URLs resolved from disk.
Replaying at the real URL makes that unnecessary, and it was actively
harmful: `min/scripts.min.js` under `/multipleTextFields/` is a different
file from the one at the origin root, so the widget loaded a script that was
not its own. A fidelity hack that survives past its reason becomes the bug.

**What a replay cannot do is also worth stating.** One form in the corpus
(the RDCK community development application) hides its `<form>` until an
initialisation step that does not complete offline: nothing renders, so
nothing can be filled. That is the snapshot's limit, not the agent's, and it
is scored apart rather than folded into the number - as are the forms behind
an access-code widget and a login wall. Six of twenty-one are set aside on
those grounds; the other fifteen carry the ungated figure.

Three failures that look identical from outside now read differently, which
matters more than the number: a field on a later step the form will not
advance to, a field hidden by the form's own conditions, and a form the page
never rendered. Only the first is Forma's problem to solve. Only the second
is about the applicant.

### 10.13 The mirror, and three ways to be too early

Amendment, 2026-09-27. 10.12 got a widget to render. This closes the path
that made rendering worth anything: a widget's value has to reach the hidden
input the *page* keeps for it, because that - not anything inside the frame -
is what the step is validated against.

It does, and it is pull-based rather than push: filling the widget's own
inputs does not update the mirror immediately, but when Next is pressed the
page asks each widget for its data and writes what comes back. Proven on the
real United Way replay: fill the fields inside the three "Multiple Text
Fields" widgets, press Next, and `q25_typeA25`, `q26_typeA26` and
`q33_typeA33` all carry their serialised values while the step advances and
exposes 105 more fields. That form went from 20 fields written to 141 of 146.

Three of the four defects behind it were about being **too early**, which
seems to be this channel's characteristic failure:

- **A route that matched by prefix** swallowed the widget's own
  `min/scripts.min.js`, served it the page's HTML, and the widget died on
  `Unexpected token '<'` with an empty container. Indistinguishable from a
  handshake that never happened, and the fix is to match the document and
  nothing underneath it.
- **Reading the form before the widgets built themselves.** A widget renders
  only after its iframe has asked for settings and been answered, which takes
  a beat longer than the page's load. This is why one form scored 0.97 alone
  and 0.14 in a batch: nothing had changed but how busy the machine was. The
  channel now waits for the frames' field count to stop growing before it
  reads the form - a form of patience the PDF rungs never needed.
- **A date split across three boxes.** JotForm types month/day/year as `tel`
  inputs, so a phone number went into the year and the form said "Enter a
  valid date" and would not move. The value written is now the part the box
  asks for.

The fourth is the standing lesson in a new place: **a choice field can only
hold one of its choices.** A remembered fact put the organisation's name into
a matrix row whose answers were Yes/No/N/A, and the step came back "Every row
is required". As with `/MaxLen` and number inputs, the planner no longer
proposes what cannot land - and insisting cannot override it.

Ungated web coverage: 0.584 -> **0.676**, accuracy 0.998 over 460 written
fields.

### 10.14 A stall with a name

Amendment, 2026-09-27. Three forms in the web corpus refused to advance with
no validation message, no required field left empty, and the Next button
enabled and clickable. "The form would not advance" is a description, not a
cause, and a description cannot be fixed or even argued with.

Instrumenting the advance path found it in one line: **the page's own script
throws.** On the RDCK recreation grant application, clicking Next raises
`input.validateNumberInputs is not a function` inside JotForm's validator;
the exception aborts the handler before it can render an error or move the
page. On the scholarships form it is
`e.currentTarget.triggerEvent is not a function`. From outside, an exception
thrown inside a click handler and a button that does nothing look exactly the
same.

The channel now watches for uncaught page errors and reports the first one as
the reason a step would not advance, draining them as it reports so a later
step is never blamed for an earlier throw. "Could not reach this field: it is
on a later step and the form would not advance - the page's own script threw:
input.validateNumberInputs is not a function" is something a person can act
on.

Why it throws is worth stating too, because it bears on what the corpus
measures. `validateNumberInputs` is attached to inputs by JotForm's own
initialisation, and on the replay that initialisation does not finish: its
console shows a cross-origin XHR to `www.jotform.com/API/formInitCatchLogger`
failing. So the exception is a *replay* artifact rather than something a
person would hit live - but the reporting it forced is not, and a form whose
script genuinely breaks in front of a user now says so instead of stalling
silently.

The third form was a different thing wearing the same face: no next control
at all, no exception, 6 of 28 fields visible. That one is conditional, and
10.12's distinction already names it.

### 10.15 Rows, and addressing the right box

Amendment, 2026-09-27. A form-builder list widget ("+ Add another community")
ships with one row and grows when something presses its button. A form asking
for five communities therefore offers one pair of boxes, and no amount of
careful filling answers it.

`add_row(key)` presses that button, re-reads the frame it belongs to, and
returns the keys that appeared. Proven on the real United Way replay: add a
row, fill both rows, advance, and the parent's mirror `q53_typeA53` carries

    [{"Name of  the Community":"Nelson","Number of Clients Served":"640"},
     {"Name of  the Community":"Kaslo","Number of Clients Served":"120"}]

Getting there exposed something worse than a missing feature. Every input in
that widget is named `input`, so every field resolved to the same CSS
selector - and the channel took `.first` for all of them. Four boxes, one
element: filling row two silently overwrote row one, and reading any of them
returned the same value. Verification could not catch it, because the value
really was there, in the box the channel was looking at. A field now carries
which match it is, not merely how to match, and the four boxes hold four
values.

**The Spreadsheet widget does not carry.** Not because the mechanism fails -
it would work the moment there were rows - but because that widget builds its
table from a service rather than from the settings the page sends, and in
replay its container stays empty with no error and no failed request. Nothing
renders, so there is nothing to add a row to. That is the same measurement
limit as before, wearing different clothes, and it is stated rather than
worked around.

### 10.16 Finishing someone else's init

Amendment, 2026-09-27. 10.14 named the silent stall: the page's own script
throws. This chases it to the bottom.

JotForm's `init` does its layout work first and defines most of its behaviour
afterwards - the number and date validators, `Element.prototype.triggerEvent`
- all inside the same function body. On a replayed page `handlePages` throws
partway through ("Cannot set properties of null, setting 'textContent'"), and
everything after it is skipped. The form looks finished. Its Next button then
calls `input.validateNumberInputs()`, which was never attached, and throws
instead of validating.

The evidence came from the page itself: JotForm wraps init in a try/catch
that POSTs the stack to `/API/formInitCatchLogger`, and intercepting that
request in the replay printed the exact failing frame. **The call the init
makes is not one it awaits - it is init reporting its own death.** Stubbing
it changes nothing, which is worth recording because it was the obvious first
guess.

What does work is finishing the init with the page's own routines:
`initNumberInputs`, `initDateV2Inputs`, `handleDateTimeChecks` and their
siblings, called once the page has settled. Nothing is invented; it is the
builder's code, run in the order the builder intended. The recreation grant
went from 0.23 coverage with a stall to 0.61 with none.

Two things that cost real ground before they were understood:

- **Re-running `init()` wholesale is destructive.** On a form whose init did
  finish, it tears down widgets that were already working - one form in the
  corpus dropped from 0.97 to 0.18 coverage. Only the attach routines are
  called now.
- **The hook belongs to the harness, not the product.** `run(on_ready=...)`
  hands the caller the live page before anything is written; the corpus uses
  it for replay scaffolding, and a live run passes nothing. A shim for one
  form builder's replay quirk has no business inside the agent.

Ungated web coverage: 0.676 -> **0.753**, accuracy 0.998 over 512 written
fields.

### 10.17 The tail of someone else's init

Amendment, 2026-09-27. 10.16 finished a broken init by calling the builder's
own routines. One piece cannot be reached that way: `init` assigns
`Element.prototype.triggerEvent` directly in its tail, so a second call to
`init` never gets there - its body is bound to a ready event that has already
fired. Firing that event again does not help either; the guard is inside.

The honest way to finish it is to take the definition out of the page's own
script text: find `jotform.forms.js` among the page's scripts, fetch it,
slice the assignment out by matching braces, and evaluate it. Three hundred
and thirty-five characters of the builder's code, run in the page it belongs
to. The alternative - writing a `triggerEvent` that does what we think it
should - would make the corpus measure our guess rather than the form.

Scholarships form: **0.33 -> 0.90 coverage, stall gone.**

Two smaller things fell out of it, both about measuring the code rather than
the history:

- **Shape and length are judged on what will be written.** "2028-06-30" is
  ten characters and not a number, and was refused for a year box that was
  about to receive "2028". The field's own format is applied first now.
- **The web corpus starts from the seeded persona each run.** Learning
  between forms inside a run is real behaviour worth having; carrying it
  between runs made the number depend on what was measured yesterday. A visa
  expiry learned once as a past date had every later form rejecting it, and
  the measurement moved for reasons that had nothing to do with the code.

Ungated web coverage: 0.753 -> **0.815**, accuracy 0.998 over 554 written
fields.

### 10.18 A Next button that is a Submit button

Amendment, 2026-09-27. The web corpus was fourteen JotForms out of twenty-two,
and every new builder so far has produced a defect class nobody predicted. The
first non-JotForm form - the Government of Canada benefits finder - produced
one immediately: **its wizard advances with a control that is technically
`type="submit"`**, labelled "Find benefits".

3.6 says nothing goes to a third party without explicit approval, and the
traversal has always refused to press a submit control for exactly that
reason. On this form that refusal is the difference between 26 fields and 1.
So the rule stays and gains a name: the run reports "this form advances with
a submit-typed control ('Find benefits'); Forma will not press a submit
button, because on a live form that sends the application", which is a
decision a person can overrule rather than a silence they have to diagnose.

A replayed page cannot reach anyone, so the corpus opts in with
`allow_submit_advance=True` - replay-only, like `route_map` and `serve_as`,
and off by default everywhere else. Even then the label guard holds: a
control reading "Submit", "Apply", "Pay", "Finish" or "Confirm" is never
pressed, whatever its class or type says. That guard earned itself
immediately - a JotForm submit button carrying the design-system class
`btn-call-to-action` was pressed once during this work and wiped the answers
on a form that had been at 0.97.

The benefits finder itself: 26 fields, 25 written, **0.962 coverage**, one
refusal (a site search box, correctly left alone).

### 10.19 A form whose steps live on the server

Amendment, 2026-09-27. The BC Government's own forms platform
(`forms2.gov.bc.ca`) runs Orbeon XForms, and its vehicle disposal
application is the first **server-driven** form in the corpus: pressing Next
posts an event to `/forms/orbeon/o0/xforms-server` and waits for the server
to render the next screen. A saved copy has only the first screen, however
faithfully it is replayed - there is nothing in it to advance to.

Two things came out of it.

**A wizard must be read whole, not as its first screen.** The extractor
skipped anything not currently visible, which is right for a single-page form
- hidden inputs are plumbing - and wrong for a wizard, where every field
beyond step one is hidden by definition. This form has 76 controls and Forma
read 4. Hidden-but-real fields (named, enabled, not `type="hidden"`) are now
part of the spec, and whether one can be typed into *right now* is decided at
write time, which already knows how to say "not on this step".

**"The form would not advance" is true and useless here.** The channel now
watches for a post or fetch during the attempt and, when the page asks its
server and nothing changes, says so: "this form is driven by its server:
pressing next posts to <url> and waits for the next step to come back, so a
saved copy has only the first screen". That names the copy as the limit
rather than the agent, and it is the honest end of the road offline -
exercising it means running against the live server, which posts events to a
ministry and stays the operator's decision.

The form is scored apart for the same reason as a login wall. Corpus: 24
forms, 1,252 fields, 599 written, accuracy 0.998, ungated coverage 0.817,
identical across consecutive runs.

### 10.20 The gate at the end

Amendment, 2026-09-27. Two more real forms: the Government of Canada's visa
requirement wizard (`ircc.canada.ca`, 22 fields, **coverage 1.00**) and
Columbia Basin Trust's contact form (16 fields, 9 written, the rest
conditional). The Trust's form carries a **reCAPTCHA**, which is the first
of its kind in the corpus and worth a rule of its own.

A CAPTCHA does not stop Forma filling a form. It stops anything *finishing*
one. Until now Forma would have filled every field and then pressed submit
into a gate - failing at best, and at worst succeeding because a token was
already solved on the page. Neither is honest. So the gate is reported when
the form is read (`spec.meta["captcha"]`), and `commit(submit=True)` refuses:
"this form is protected by reCAPTCHA: a human has to pass it, so Forma will
not press submit."

This sits naturally beside the signature rule from 4. A signature is a legal
act Forma will not perform; a CAPTCHA is an assertion of being human, which
Forma also will not make. In both cases the work up to that point is still
worth doing, and the person is told exactly what is left for them.

Corpus: 26 forms, 1,290 fields, 630 written, accuracy 0.998, ungated
coverage 0.817.

### 10.21 A control nobody can reach

Amendment, 2026-09-27. The fifth builder in the corpus is Gravity Forms (the
Vancouver Foundation's grant-seekers page, 41 fields, coverage 0.61), and it
brought the class its predecessors did not: **a control that is attached,
enabled, and "visible" by the DOM's reckoning, and still out of reach.** Its
checkboxes sit 8,600 pixels above the top of their own frame, and Playwright
refuses to click them - correctly, because a click there is not a click a
person could make.

The temptation is `force=True`, which would tick a box nobody can see. That
is the same trade the overlay rung refused in 10.5 when a value would not fit
its blank: a write that cannot be observed is not a write worth making. So
the run says what it is - "this control cannot be brought into view; it sits
outside its own page's viewport, so a human has to scroll to it before it can
be answered" - and carries on with the fields that are reachable.

Two smaller things the same form taught:

- **Scroll to a field once you know it is worth reaching.** Scrolling to
  every field before checking whether it is interactable cost 2.5 seconds
  each on a form with 79 of them, and turned a one-minute run into one that
  never finished.
- **A form that will not finish is a result.** The corpus now records a
  timed-out form as a row rather than losing the whole run to it.

Corpus: 27 forms, 1,331 fields, 655 written, accuracy 0.998, ungated coverage
0.806, identical across consecutive runs.

### 10.22 Boxes that name themselves, and a control that argues back

Amendment, 2026-09-27. The sixth builder is Formstack. An honest caveat
first: no grant body's Formstack instance could be reached without
credentials - search, subdomain probing and scanning two dozen funder and
university sites all came up empty - so the corpus entry is the vendor's own
demo form. It exercises Formstack's real markup and runtime, which is the
point of counting builders, and it is labelled as what it is.

It brought two classes.

**A date split into boxes that name themselves.** JotForm writes
`name[month]`; Formstack simply calls the box `Month`, and `Day`, `Year`,
`Hours`, `Minutes`, `Meridiem`. A form that splits a date is asking for its
parts however it spells them, so the part is now taken from the field's own
name or label as well as from a bracketed suffix - and `Meridiem` gets AM or
PM rather than a paragraph about winter concerts.

**A control that argues back.** Formstack's React date picker accepts a typed
value and immediately replaces it with its own. Verification caught it - the
readback did not match - but "verify mismatch" is a true statement that tells
nobody what to do. The channel now recognises a picker component and says so:
"this is a date or time picker: it replaces a typed value with its own, so a
human has to choose from it". Accuracy on that form went 0.74 -> 1.00, not by
writing more but by being right about what Forma had not written.

Corpus: 28 forms, 1,363 fields, 682 written, accuracy 0.999, ungated coverage
0.807.

### 10.23 The builder that broke nothing

Amendment, 2026-09-27. Cognito Forms is the seventh builder, and the first
to produce no new failure class. Its grant-application form - 19 fields,
name, birth date, email, a masked phone, a five-part address with a state
select - was read completely (19 of the page's 20 controls; the twentieth is
the submit button) and filled end to end, every value reading back: coverage
1.00, accuracy 1.00.

The honest caveat, the same one as Formstack: no grant body's Cognito
instance was reachable without credentials. The entry is the live form behind
Cognito's own grant-application template - a real Cognito runtime at
`cognitoforms.com/f/...`, and a demo, labelled as one.

Recording a clean result matters as much as recording a defect. Six builders
in a row produced something unpredicted, which makes it tempting to go
looking until something breaks; the useful discipline is to notice when a
form is simply well-built and Forma simply handles it. What that earns is a
regression test for the *simple* case - a single page, a select, a masked
phone, an email - so that a later chase after something exotic cannot quietly
break the ordinary thing.

Corpus: 29 forms, 1,382 fields, 701 written, accuracy 0.999, ungated coverage
0.812.

### 10.24 The attachment is the application

Amendment, 2026-09-27. Half the web corpus asks for a document: **31 upload
fields across 14 of 29 real forms**, and until now Forma skipped every one
with "needs a file to attach". The upload path had therefore never run
against a real form at all - a whole shape of application, the kind where the
budget or the financial statement *is* the submission, was counted but never
exercised.

A file field is still not something Forma goes looking for. Choosing what to
send is the person's decision, and rummaging through a filesystem for
something that looks like a budget is exactly the kind of initiative this
design refuses elsewhere. So `Policy.attachment` names a document the caller
has nominated, and a form that asks for one gets it; with nothing nominated
the field stays outstanding work for a human, as before.

Proven on two real grant forms - the Vancouver Foundation's and the SWC mini
grant - by reading the page's own `input.files[0].name` back as `budget.pdf`
rather than trusting the write. The United Way community fund carries the
strict version of the shape: one of its four uploads is *required*, so the
attachment gates the step.

Exercising it flushed out one more class. Formstack's date picker re-renders
its parts between the form being read and being written, so the element
recorded is not the element there when the write lands, and Playwright says
"Input of type checkbox cannot be filled". That describes our tooling. What
happened is that the page moved: "the page replaced this control after the
form was read - it is part of a component that re-renders, so a human has to
set it".

Corpus: 29 forms, 1,400 fields, 708 written, accuracy 0.999, ungated coverage
0.810, with **no upload field skipped anywhere**.

### 10.25 Coming back to it

Amendment, 2026-09-27. A grant application is not filled in one sitting.
Somebody starts it, leaves it, and comes back - possibly a week later,
possibly to a copy a colleague touched. What they need first is not more
filling: it is an honest account of what the form already says and what it
still wants.

`Forma.review(source)` gives that. It reads the form **as it is now**, not as
Forma remembers it - whatever put a value there, an answered field is
answered - and reports three things: what is answered, what is outstanding,
and what is optional and blank. Outstanding means *worth doing*, not merely
flagged required: not one PDF in the sixty-four-form corpus sets the required
flag, so "0 outstanding" on a half-empty application would be a useless
answer. A field counts as outstanding when the form marks it required, when
the planner could fill or ask about it, or when it needs a signature.

Proven on the real Halifax community grants application: five fields written,
the file closed, the written copy reopened later. On return Forma recognises
the form (filled once before), reports nine answers and fifty-five things
outstanding - "Describe the project", "Amount requested" - and every value it
wrote comes back unchanged.

**What the web cannot do offline, stated plainly.** Every builder in the
corpus keeps save-and-resume on its own server: a resume link, an account, a
partial entry in their database. None of them persists a half-fill in the
browser - I tested six, filling a field and reloading, and not one came back.
So the web round trip saves the page as it stood and reopens that, which asks
the same question of the same markup, and is labelled as what it is.

Doing so found a trap worth keeping: **a typed value lives in the element's
value property, and serialising the DOM writes attributes.** The first
resumed page came back blank with all five answers lost - measuring the
snapshot, not the resume. Both channels now round-trip 10 of 10.

### 10.26 Reading somebody else's answers

Amendment, 2026-09-27. Harvest - learning facts from a form that is already
filled in - was the last shape still only exercised on fixtures. Run against
the real corpus (the 55 filled PDFs in `corpus/out`, via
`corpus/harvest_check.py`), it offers **2,773 proposals**, of which **2,314**
are values the persona ground truth can adjudicate.

The number that matters is not how many facts it learns. It is how many it
learns **wrong**, because a mis-keyed global fact is not one bad answer: it is
a bad answer to every later form that asks the same question. On 2,314
checkable values the mis-keying rate is **0 / 2,314 = 0.000**. Of those, 215
claimed the right global key (`person.email`, `org.name`) and 2,099 stayed
scoped to the form they came from - `form.<fingerprint>.<field>`, which claims
nothing about the user and still saves the second fill of that same form. That
ratio is the conservatism working, not failing: a value only earns a global
key when the field's label says plainly what it is.

Two things the real corpus exposed that fixtures never would:

1. **Not everything on a filled form is a fact.** 725 proposals were values
   the persona never supplied, and looking at them showed why: `'1500'` ×175,
   `'S'` ×73, `'0'` ×59, `'V4'` ×17. A single character out of a comb box and
   the digit a radio stores internally are artefacts of how the form is
   *built*, not answers anyone would type again. `_is_noise()` now drops them
   before the review queue - 266 fewer proposals - because a queue nobody will
   read is not a review.
2. **An overlay fill cannot be harvested, and says so.** The flat-channel
   outputs have no AcroForm dictionary to read values back out of, so harvest
   refuses them by name (`NotFillable: … has no AcroForm fields`) rather than
   re-OCRing its own drawing and calling the result a fact.

Pinned by `tests/test_harvest.py::test_form_artefacts_are_not_offered_as_facts`
and `::test_a_harvested_value_keeps_its_own_key_unless_the_match_is_certain`.

### 10.27 Coming back to all sixty-four

Amendment, 2026-09-27. `review()` was proven on one form; `corpus/review_check.py`
runs it over the whole real PDF corpus, where the check is an invariant
rather than an opinion. For each form: review it blank, fill it, review the
written copy.

* **Every field lands in exactly one bucket.** answered + outstanding +
  optional-blank must account for the form, nothing twice, nothing dropped.
  **0 partition failures / 64 forms.**
* **What Forma wrote, review reads back — and does not ask for again.**
  On the 46 AcroForm entries: **1,116 written, 1,116 read back, 0 re-asked.**

Getting there cost three fixes, all of them things one form could not have
shown:

1. **A tick box accepted "BC".** `truthy` must return a bool, so it read any
   unrecognised string as *no*: the box was left clear, the read-back agreed,
   and a silently discarded answer verified as a successful write. `boolish()`
   returns yes, no, or **None for "that is not an answer to a tick box"**, and
   both channels now refuse instead of guessing.
2. **A dropdown's blank option counted as an answer.** Every CRA province
   dropdown opens with `/Opt " "`, the form's own way of drawing "nothing
   chosen". Offering it let the planner answer a field with a blank and call
   it filled — while review, reading the same file, correctly called it
   outstanding. Ten fields across three federal forms said *filled* and
   *blank* at once. A whitespace-only choice is no longer offered.
3. **The overlay channel was reviewing by guesswork.** A flat fill draws
   answers onto the page: there is no field to read a value out of, and the
   drawing moves the blanks (57 detected slots became 41, with caption
   fragments inside the probe rects). Reviewing nine flat-filled forms
   reported **223 written values as still outstanding**. The channel now
   declares `reads_back_values = False`, and `ResumeReport.caveat` says
   plainly that the list is *what the form wants, not what is still blank*.
   9 of 9 overlay forms now say so instead of quietly lying.

Pinned by `tests/test_core.py::test_a_tick_box_refuses_an_answer_it_cannot_read_as_yes_or_no`,
`::test_a_dropdowns_blank_option_is_not_a_choice`,
`::test_review_says_when_a_channel_cannot_read_its_own_answers`,
`::test_review_puts_every_field_in_exactly_one_bucket`, and
`tests/test_web_channel.py::test_a_web_tick_box_refuses_an_answer_it_cannot_read_as_yes_or_no`.

### 10.28 What the corrected fill path measures

Amendment, 2026-09-27. Fixing the tick box and the blank dropdown option
changed what the fill path writes, so the headline corpus numbers were stale.
Re-run end to end:

| | before | after |
| --- | --- | --- |
| documents (9 correctly declined) | 64 | 64 |
| fields found | 4,649 | 4,596 |
| written / verified | 4,604 / 4,604 | 4,554 / 4,554 |
| accuracy (verified / written) | 1.000 | **1.000** |
| coverage (written / found) | 0.990 | **0.991** |
| declined before writing | 14 | 67 |

Coverage went *up* while fifty fewer fields were written, because fields that
used to be "filled" with a value that could not mean anything - an email
address in a tick box, a dropdown's blank placeholder - are now declined by
name before the write. A refusal with a reason is a better outcome than a
write that verifies and says nothing.

The re-run found two more defects of the same family, and one in the
measurement itself:

1. **A dropdown read back its export code.** `/V` holds "AB" and the option
   a person is offered is "Alberta". Twelve correct writes across four
   federal forms reported as verify mismatches - invisible until the blank
   option stopped being chosen. `read_field` answers in the vocabulary the
   options are advertised in.
2. **resolve() and read_field() disagreed about the same field.** resolve
   reported the stored export while read_field returned the label, so nine
   written values came back from `review()` looking unwritten. Both go
   through `_label_for` now. Two readings of one field that disagree is the
   shape of every defect in this section.
3. **The measurement remembered the last run.** The harness seeded the corpus
   library but never wiped it, so facts learned in one sweep changed what the
   next one planned: three forms drifted between two otherwise identical
   runs. It starts from the library Forma ships with every time, and two
   consecutive full sweeps now print identical per-form numbers.

Review, re-run on the corrected path: **1,125 written, 1,125 read back, 0
re-asked, 0 partition failures.** 257 tests.

### 10.29 The web sweep on the corrected path

Amendment, 2026-09-27. The tick-box refusal landed in the web channel too, so
the web numbers were stale for the same reason the PDF ones were. Re-run:

| | before | after |
| --- | --- | --- |
| real forms | 29 | 29 |
| fields found | 1,400 | 1,414 |
| written / verified | 708 / 707 | 716 / 716 |
| accuracy | 0.9986 | **1.000** |
| ungated subset (17 forms) | 688 written, 0.9985 / 0.810 | **696 written, 1.000 / 0.806** |

The one remaining wrong write in the whole web corpus is gone, and it was a
new class:

**A format hint the page keeps in an attribute.** The RDCK extension request
declares `maskvalue="#[#][#]-2025"` on a required field and rewrites whatever
else is typed to fit. Forma wrote a project number; the page read back
`007-2025`. Verification caught it, but by then the applicant was no longer
in the conversation. A mask is now read off the element like any other format
hint, so it (a) *shapes* values that do fit - a phone lands as
`(250) 352-4417` instead of being refused - and (b) sends what cannot fit to
the interview with the shape in the question: "Project Number (required)
(like ###-2025)".

Two smaller things the same field exposed: `#` is not alphanumeric, so an
all-symbol mask fell through the shaper unshaped and was then judged against
itself; and the mask hint has to be said *last* in the prompt, or the
max-length clause overwrites it.

**The corpus count, corrected.** The sweep had been counting
`grant-sctf-community-resumed.html` - the half-filled snapshot
`resume_check.py` saves of a form already in the corpus - as a thirtieth
form. It is the same form twice, so it is excluded from the sweep and the
count is 29 real forms again.

259 tests.

### 10.30 The cold start, on real forms

Amendment, 2026-09-27. Harvest's purpose is to kill the first fill, and that
claim had only ever been proven on a fixture. `corpus/coldstart_check.py`
proves it on the corpus, from an **empty** library - not the seeded persona
every other sweep starts from:

    empty library -> harvest <form>-filled.pdf -> fill the blank original,
    with an applicant who answers nothing

Eight real applications (Halifax, Mackenzie, BC Employment Standards, CRA):
**488 fields | 304 facts harvested | 402 fields auto-filled | 402 written,
402 verified | 8/8 forms recognised | 83 questions raised and refused.**
Everything the completed form actually contained came back; the questions are
only the fields it never answered.

**The harder half, stated honestly.** Filling the same form twice is the easy
claim. The one a person has is whether last year's application helps with a
form Forma has never seen, and the design says it must not auto-fill one - a
fact is not permission. Measured: 226 facts learned from seven real forms,
held-out form correctly *not* recognised, **0 auto-filled**, and of its 96
questions only **3 arrive with an answer to confirm**.

That number is low for two reasons worth separating. One is the design
working: 2,099 of 2,315 harvested values stay form-scoped, so they cannot
speak for another form. The other is the form: the Mackenzie application's
fields are called `Text1`, `1` and `Check Box2`, with no tooltips at all -
there is nothing to match on, and no amount of cleverness would change that.

It did expose one defect. "How long has the organization operated in the
community" was offered the organisation's legal name, because the word
"organization" appears in it. A label that is a *question* takes an answer,
not a stored fact: keyword containment no longer matches one, though a label
that IS the name of a thing still does. A suggestion is not a fill, but a
wrong default is still a wrong answer somebody may accept.

Every sweep re-run on this code: PDF 4,555/4,555 (accuracy 1.000, coverage
0.991), web 716/716 (1.000, ungated 0.806), review 1,083 read back of 1,083
written with 0 re-asked, harvest 2,781 proposals and 0 mis-keyed of 2,315.
260 tests.

### 10.31 Does any of the form-scoped harvest deserve a global key?

Amendment, 2026-09-27. Cross-form transfer is the weakest real number on the
board - 3 of 96 questions on a held-out form arrived with an answer to
confirm - and the cause matters more than the number. 2,072 of 2,315
checkable harvested values stay form-scoped. Is that conservatism working, or
is it the rule being too narrow?

`corpus/crosskey_check.py` answers it against the persona rather than by
opinion. Every form-scoped value whose persona fact key is known is put in
one of three buckets, judged by **the field's own label** against a lexicon
written in the checker - scoring Forma with its own alias table would prove
nothing - and the lexicon requires the label to *be* the name of the thing,
so the count is a lower bound:

| | |
| --- | --- |
| form-scoped values judged | 2,072 |
| the form never named the field (`Text9.2.1`, `Check Box2`, `1`) | 37 (0.018) |
| labelled, but the label does not name that fact | 2,033 (0.981) |
| **the label names the fact - a missed global key** | **2 (0.001)** |

Before the fix it was 29. Twenty-seven of them were one phrase:
**"Telephone number"**. "Telephone" was an alias and "phone number" was an
alias, and the commonest way a government form asks for a phone was neither,
so twenty-seven real values helped one form each and no other. Global keys
across the corpus went 216 -> 243 on that one line.

The two that remain are a bare **"Name"** on a complaint form, and they are
*correctly* refused: it may be the employer's name, and a wrong global key
poisons every later form. The checker's lexicon is looser than Forma here on
purpose - it is the ruler, and a ruler that agrees with the thing it measures
is no use.

**So why is cross-form still low?** Measured on the held-out Mackenzie
application: of its 96 questions, 36 are fields the form never named, and
almost all the rest are questions only that form can answer - the president,
the vice-president, each budget row's description and amount. The form asks
for facts about a *project*, not about the user. That is not a matching failure,
and the honest reading of "0 of 96 suggested" is that this form has almost
nothing in it a previous application could have told us.

One more defect fell out of looking: **"Pres"** was offered the
organisation's legal name, because the four letters sit inside the alias
"presenting organization". Reverse containment now needs the label to be at
least half the alias's length. Removing it is why the held-out form's
suggestions went 3 -> 0: all three were wrong.

Sweeps on this code: PDF 4,556/4,556 (1.000 / 0.991) · web 716/716 (1.000,
ungated 0.806) · review 1,025 of 1,025 read back, 0 re-asked · harvest 2,781
proposals, 243 global keys, 0 mis-keyed · cold start 402 auto-filled of 488
fields, 8/8 recognised. 262 tests.

### 10.32 Position does not name a field, and the first ruler was wrong

Amendment, 2026-09-27. The cross-key sweep left 37 harvested values in fields
the form never named - `Text9.2.1`, `Check Box2`, `1`. A PDF field name is a
programmer's identifier while the words a person reads are printed beside the
box, so the obvious hypothesis was that position recovers the name: the
caption to the left on the same line, else the words directly above.

**The first attempt to score it was invalid, which is worth more than the
number.** Judging a recovered caption by "which persona fact does the value
in this box belong to" assumes the box was filled correctly - and on nameless
fields it was not. The harness had written the organisation's name into boxes
captioned "Address:", "Contact Person:" and "Phone Number:". The recovery
read all three captions correctly and the ruler called all three wrong. A
ruler that assumes the thing it measures is no ruler.

The valid ruler is the form author's own: every AcroForm field that carries a
/TU tooltip has that label hidden, and position has to recover it. 1,579
fields across the corpus, ground truth written by whoever built the form.

| | rule A (left, else above) | rule B (stop at the previous box; nearer of left/above) |
| --- | --- | --- |
| recovers the author's label | 0.438 | 0.421 |
| **names something DIFFERENT** | **0.402** | **0.391** |
| nothing recovered | 0.161 | 0.188 |

Rule B was the obvious repair - a caption stops at the previous box on the
line, and government forms stack label-over-box so something is always on the
line - and it did not help. **The hypothesis fails.** Position names the
field correctly under half the time and names something else about two times
in five.

So it is not shipped, and the reason is the whole design: a label is what
mints a global fact key, and the corpus mis-keys **0 of 2,315** values today.
Trading that for a 40 % wrong-name rate, to reach 37 values - 1.8 % of the
form-scoped harvest - would be a bad bargain paid for by every future form.
A field the form never named stays nameless; its value stays form-scoped and
still makes the second fill of that same form free. Pinned by
`tests/test_pdf_channel.py::test_a_field_the_form_never_named_is_not_given_a_name_from_the_page`,
with the layout that defeats the rule as its fixture.

**What is left in this rung, stated plainly.** Not exhausted. The scan
harness covers **3 forms** - the smallest corpus on the board - and its
recorded 300 dpi numbers (recall 0.550, agreement 0.766) do not separate
ruled blanks from tick boxes, while README claims "precision 1.00 / recall
1.00 on ruled blanks" from a narrower earlier measurement. Tick boxes are
compared by COUNT (30 found, 30 in the vector original), never matched by
position. Reconciling those, and matching boxes positionally, is the next
thing.

263 tests. Sweeps on this code: PDF 4,556/4,556 (1.000 / 0.991) · web 716/716
(1.000, ungated 0.806) · review 1,025/1,025, 0 re-asked · harvest 2,781
proposals, 243 global, 0 mis-keyed · cross-key 0 misses of 2,072 · cold start
402 auto-filled of 488.

### 10.33 The scan rung, measured on real forms and split by detector

Amendment, 2026-09-27. §10.32 ended by naming three things left in this rung.
All three were real.

**The number in README was one synthetic form.** "Precision 1.00 / recall
1.00 on ruled blanks" came from two degraded scans of a fixture I drew, while
`corpus/history.jsonl` recorded recall 0.550 over real forms - and the
flattering number was the one a reader saw. Both are now stated, each
labelled with what it measured.

**The sweep was three forms.** It is twelve: every corpus PDF the flat rung
can read at all, degraded to 300 dpi with skew, sensor noise and JPEG.

**Tick boxes were compared by count, not by position.** "30 found, 30 in the
original" says nothing about whether they are the same thirty. Matched
positionally and scored apart from ruled blanks, the picture inverts what the
old single number suggested:

| 12 forms, 300 dpi, 432 vector blanks | recall | agreement |
| --- | --- | --- |
| tick boxes | **0.995** (202 of 203) | 0.922 |
| ruled blanks | **0.555** (127 of 229) | 0.591 |
| everything together | 0.762 | 0.758 |

Tick boxes on a scan are all but solved. Ruled blanks are the weak half, and
one number covering both had been hiding which detector was failing.

Looking at the worst form found a defect in the *vector* rung, not the scan
one: the CRA T1235's header row came back as fourteen slots for seven boxes,
because a table cell's top border is also the row above's bottom border, and
each was read as its own blank. Two fields for one blank is the same question
asked twice and an overlay written into it twice. One blank is one field now
(9 duplicates across the corpus, 1,233 slots -> 1,220), pinned by
`tests/test_flat_channel.py::test_one_blank_is_one_field`. The PDF corpus
moved with it: coverage 0.991 -> **0.992**, accuracy still 1.000.

264 tests.

### 10.34 Who owns the ruled-blank gap

Amendment, 2026-09-27. Ruled blanks survived a 300 dpi scan 0.555 of the
time, scored against the vector reading of the same page - but the vector
rung is a reference, not truth, so one number blamed the scan for both kinds
of miss. `corpus/scansplit_check.py` attributes every miss, per form:

* **scan miss** - a real write-on blank the scan reader failed to see;
* **vector phantom** - there was never a blank there.

The judgement avoids both detectors' opinions where the corpus allows it.
Three of these forms exist in the corpus twice - `rc1`, `t1044`, `t2`, once
flat and once fillable - and the fillable twin's widgets are the form
author's own statement of where a person writes. Where no twin exists, a
structural test on the page's own vector art is used and reported in its own
column: a rule with a parallel rule a row-height away and a vertical border
at an end is a table, not a blank.

| form | ruler | rules | found | scan miss | phantom |
| --- | --- | --- | --- | --- | --- |
| bc-coop-annual-report | page art | 11 | 4 | 6 | 1 |
| bc-coop-director-change | page art | 18 | 6 | **12** | 0 |
| bc-gaming-grants-info | page art | 1 | 1 | 0 | 0 |
| bc-name-request | page art | 2 | 2 | 0 | 0 |
| golden-redi-projects | page art | 1 | 0 | 1 | 0 |
| rc1-e | fillable twin | 4 | 3 | 1 | 0 |
| rdck-redi-guide | page art | 2 | 1 | 1 | 0 |
| t1044-e | fillable twin | 51 | 40 | 11 | 0 |
| t1235-e | page art | 18 | 1 | 8 | **9** |
| t1236-e | page art | 51 | 37 | 7 | 7 |
| t2-e | fillable twin | 25 | 19 | 5 | 1 |
| t3010-24e | page art | 11 | 10 | 1 | 0 |

**The scan reader owns it.** 195 vector rules, 124 matched, 53 scan misses,
18 phantoms: the reference owns **0.254** of the gap and the scan reader the
other three quarters. Against real blanks only, recall is **0.701**, not
0.555. My earlier "part of the gap is the reference" was true and minor, and
saying it without the split would have been an excuse.

**Two defects the attribution found, both in the vector rung.**

1. **Two blanks sharing paper.** The CRA T1235's header comb came back as ten
   62-point slots at a 48-point pitch, each overlapping its neighbour by a
   quarter - 116 such pairs across the corpus. An answer written into both
   lands on top of itself. A slot that overlaps a placed one by more than a
   quarter of the shorter is now refused (1,220 slots -> 1,137), which moved
   ruled-blank recall 0.555 -> **0.636**, the PDF corpus coverage 0.992 ->
   **0.995**, and the phantom count 26 -> 18.
2. **A blank found twice** (§10.33) was the same bug's simpler cousin.

**A new real form, and what it broke.** The City of Castlegar's grants-in-aid
application (a real 2026 municipal grant form) joins the corpus as its 65th
document; it fills 34 of 34 fields, verified. Scanned and scored against its
own widgets it found 20 of 24 - and the four misses were all tick boxes,
because the form draws them **6.2 points wide** and the square detector's
floor was 7.0. Lowered to 6.0: that form goes to **24 of 24**, at the cost of
box agreement on the other twelve (0.922 -> 0.881, ten more phantom boxes).
That is the right side to err on and the channel already says so - a phantom
blank is offered and ignored, a missed box is a question never asked - but
both halves of the trade belong in the record. Pinned by
`tests/test_scanprep.py::test_a_six_point_tick_box_is_still_a_tick_box`.

**Not finished.** Two real forms still beat this rung, and neither is fixed:
`t1235-e` (recall 0.056 - a comb row that the scan merges into one run and
the vector rung splits into nine phantoms; *both* readings are wrong) and
`bc-coop-director-change` (0.333, twelve scan misses and no phantoms at all -
a dense table whose row rules the raster reader simply does not see).

266 tests. PDF corpus: 65 documents, 4,516/4,516 verified, coverage 0.995.

### 10.35 A quarter-point rule is still a rule

Amendment, 2026-09-28. `bc-coop-director-change` was the cleanest failure on
the board - twelve scan misses, zero phantoms, one detector to blame. The
cause turned out to be one number.

The BC co-operative forms draw their table rows as **0.25-point strokes**.
At 300 dpi that is a single pixel, and after a realistic scan it arrives
around grey 120 on grey 165 paper: plainly visible to a person, and plainly
above an **Otsu threshold chosen for the bold black text at grey 32**. The
rules never reached the ink mask, so nothing downstream could find them. The
greyscale the cleaner hands on is already binarised, so they were not
recoverable later either.

`scanprep.hairlines()` finds them where they live, by local vertical
contrast: a rule is darker than the paper a few pixels above **and** below
it, whatever its absolute grey level. Two details earned themselves:

* **A rule is thin.** Without a thickness test the darker edge of every line
  of body text qualified: 73 phantom blanks, and real ones bridged into each
  other.
* **Faint rules are a separate source, not extra ink.** Widening the ink mask
  broke three other things that read it - where tick boxes are, which runs
  are text, where a row splits at its verticals - and five tests with them.
  The rule finder now scans both masks and merges the runs.

| | before | after |
| --- | --- | --- |
| bc-coop-director-change | 6 of 18 (**0.333**) | 18 of 18 (**1.000**) |
| bc-coop-annual-report | 4 of 11 | 9 of 11 |
| t1044-e | 40 of 51 | 43 of 51 |
| all 12 forms, ruled blanks | 0.636 | **0.733** |
| against real write-on lines only | 0.701 | **0.808** |
| scan misses | 53 | **34** |

**What it cost, stated.** Agreement on ruled blanks fell 0.577 -> 0.461: the
scan now reports 310 rules where the vector rung sees 195. And `t2-e` went
backwards, 19 matched to 17. A phantom blank on a scan is offered and
ignored; a missed one is a question never asked, and this channel has always
erred that way on purpose - but the cost is real and the T2 regression is not
yet explained.

Pinned by `tests/test_scanprep.py::test_a_quarter_point_rule_survives_a_scan`
(the threshold argument in miniature, including that a block of bold text is
not read as a rule) and
`tests/test_ocr_channel.py::test_a_hairline_table_is_read_on_a_scan` (the
same table, end to end through the scan rung). 268 tests.

### 10.36 Two rules about rules

Amendment, 2026-09-28. §10.35 left two things owed: a regression I had caused
and not explained, and a form scoring 0.056.

**The T2 regression: a faint detection may FIND a rule, not MOVE one.** The
hairline pass cost `t2-e` two blanks, 19 matched to 17, and the cause was not
what I assumed. It was not the median row of a merged band, and it was not
greedy pairing in the scorer - both were tested and neither moved the number.
It was the *extent*: the contrast test also fires on the pale continuation of
a table border, so two printed rules arrived 11 and 16 points further left
than they are. That is not a cosmetic drift. The left edge of a slot is where
Forma starts writing, so a rule that claims to begin 16 points early puts the
answer in the neighbouring cell.

The rule finder now takes solid ink as final: a faint run is used only where
no inked run overlaps it. `t2-e` is back to 19 of 25 and
`bc-coop-director-change` keeps 18 of 18. Pinned by
`tests/test_ocr_channel.py::test_a_faint_smudge_does_not_move_a_printed_rule`.

**The T1235 comb row: both readings were wrong, and the reference more so.**
The row is not a comb at all. It is the **top border of a table 378 points
tall**, and the vector rung was offering its nine 48-point segments as nine
blanks while the scan quite reasonably saw one long run. The scan was not
missing nine blanks; there were none there.

You write on the line *under* a cell, not on its lid. The discriminator is
which way the verticals go: at a lid they **start** at the rule and descend,
while at an interior row separator they **pass through** - and the row above
a separator is a real place to write. Getting that distinction wrong in the
first attempt cost `t2-e` and `t1044-e` real blanks, which is how the
condition earned its second half.

| | §10.35 | now |
| --- | --- | --- |
| t2-e | 17 of 25 (0.680) | **19 of 25 (0.760)** |
| t1235-e | 1 of 18 (**0.056**) | 0 of **0** - it had no ruled blanks |
| all 12 forms, ruled blanks | 0.733 | **0.797** |
| against real write-on lines only | 0.808 | **0.839** |
| scan misses / vector phantoms | 34 / 18 | **27 / 9** |
| PDF corpus coverage | 0.995 | **0.997** |

Pinned by
`tests/test_flat_channel.py::test_a_tables_lid_is_not_a_blank_but_its_row_lines_are`.
270 tests.

### 10.37 T1044, and a scorer that invented misses

Amendment, 2026-09-28. `t1044-e` sat at 0.784 with eleven scan misses and no
phantoms - the shape that had twice meant "one detector, one cause". This
time it meant two causes, and one of them was the measurement.

**A line drawn twice is one line.** The CRA T1044 draws several of its totals
rules twice, about two points apart. §10.34 rejected exact duplicates, but
492.5 and 494.5 are not the same number while plainly being the same line, so
each pair was offered as two blanks - and the scan, reading one line
correctly, was charged with a miss for every one of them. Slots within three
points on the same page with overlapping x are now one slot: 51 vector rules
on this form become 48. Pinned by
`tests/test_flat_channel.py::test_a_line_drawn_twice_two_points_apart_is_one_blank`.

**The scorer was first-come-first-served.** Walking the vector rules in order
let a rule 13.6 points away claim a scan line that another rule was sitting
1.4 points from, and the starved one was then reported as a scan miss. Both
`scan_harness.match` and `scansplit_check` now pair **globally nearest
first**, which is order-independent. This is the answer to "is the number
still moving under you": it was, and this was one of the reasons.

| | §10.36 | now |
| --- | --- | --- |
| t1044-e | 0.784 (40 of 51) | **0.792 (38 of 48)**, misses 11 -> 10 |
| all 12 forms, ruled blanks | 0.797 (141/177) | **0.798 (138/173)** |
| against real write-on lines only | 0.839 | **0.841** |
| scan misses / vector phantoms | 27 / 9 | **26 / 9** |
| tick boxes | 0.985 | 0.975 |

**What I could not name, said plainly.** Ten misses remain on this form and I
have not characterised them. They are not a failure of the reader to see ink:
probing the deskewed mask directly, all four rules of the amounts ladder
(page y 390, 405, 420, 435, fifteen points apart) are present as full-width
runs, yet only alternate ones reach the slot list. Something downstream -
banding, the text-row test, the cell-top test, or the occupancy check - is
dropping every other line, and I do not yet know which. Two earlier
hypotheses died in the same investigation (the degraded image "losing" the
rules, and the merged band's median row), both because my probe ignored the
0.7 degree skew that the channel corrects before it looks.

271 tests.

### 10.38 The bisection: it was the occupancy check

Amendment, 2026-09-28. §10.37 left ten misses on `t1044-e` uncharacterised,
with one fact established: the ink is there. Every rule of the amounts ladder
(page y 388, 403, 418, 433, 448, 463 - fifteen points apart) is a full-width
run in the deskewed mask, yet only some reached the slot list. Four stages
stand between the two: banding, the text-row test, the cell-top test, and the
occupancy check.

**Bisected one stage at a time on that one form.** `_rules()` returns all six
rules, so banding, the text-row test and the vertical split are innocent.
`_is_section_divider` and `_is_cell_top` both answered False. `_is_occupied`
answered **True** for the rules at y 388 and 418 and False for their
neighbours - the named stage, with the decision printed for each rule.

**Why.** The CRA T1044 prints its line numbers in a black tab abutting each
amount box, and OCR ran the tab and the empty box beside it into one token:
`"100)a"`, with a bounding box spanning the whole row. So the box "already
had something written in it", and the blank was dropped.

Two rules now tell that apart, both about proportion rather than content,
because enumerating what OCR invents has failed three times already:

1. **A word that only laps over the edge began outside the blank**, and what
   begins outside it is the question, not the answer. Content has to lie at
   least half inside the slot.
2. **Five characters do not span a hundred points.** A glyph is about half
   its point size wide; twelve points each is nothing anyone typed. On a
   scan, a token that wide is the reader stretching a few glyphs across a
   blank.

| | §10.37 | now |
| --- | --- | --- |
| t1044-e | 0.792 (38 of 48) | **0.938 (45 of 48)**, misses 10 -> 3 |
| rc1-e | 0.750 | **1.000** |
| all 12 forms, ruled blanks | 0.798 (138/173) | **0.844 (146/173)** |
| against real write-on lines only | 0.841 | **0.890** |
| scan misses / vector phantoms | 26 / 9 | **18 / 9** |

**What it cost, stated.** The PDF corpus coverage fell 0.997 -> 0.982, and
the reason is the change working: the flat rung now finds narrow amount boxes
it used to skip, and Forma declines 84 of them by name ("31 characters do not
fit this 58-point box") rather than writing an answer that would print
truncated. Accuracy stays 1.000. Finding a blank and refusing it with a
reason is a better outcome than never seeing it.

Pinned by
`tests/test_ocr_channel.py::test_the_line_number_tab_does_not_make_an_amount_box_look_written_in`.
272 tests.

### 10.39 T1236: attribution first, on both rungs

Amendment, 2026-09-28. `t1236-e` was the lowest on the board at 0.725 and the
only form failing on both rungs - seven scan misses and seven vector
phantoms - so the two paths were instrumented separately before any predicate
was touched.

**Vector path, named: `_rules()` over-splits one printed line.** At y235.9 it
returns five fragments of a single rule - (21,117), (133,178), (177,384),
(307,591), (384,591) - two of which overlap. The 45-point `RR` sliver is
part of the registration-number row, repeated on six rows; the seventh
phantom is a full-width rule read as a blank. The structural ruler calls all
seven table borders, and the scan agrees by not seeing them.

**Scan path, named: `_split_at_verticals` only looked upwards.** Three stages
were exonerated by bisection before the fourth was found:

* the text-row test - disabling it changed nothing;
* the faint-rule guard - disabling it changed nothing;
* run detection - the ink is there.

What the scan sees at y190.8 is *one* line, x19-590, because the form draws
two abutting rules there: `x21-437` ("...enter on line 300") and `x436-519`
("$ ____"). They touch, so no scanner can tell them apart by ink alone. The
divider that separates them is a vertical at **x436.6 running from y190.5
DOWN to y213.4** - it is the top edge of the cell below - and the splitter
only ever looked above the rule. Looking both ways cut the merged run back
into the two cells the form actually has.

| | §10.38 | now |
| --- | --- | --- |
| t1236-e | 0.725 (37 of 51) | **0.843 (43 of 51)**, scan misses 7 -> **0** |
| t2-e | 0.750 | 0.792 |
| bc-coop-annual-report | 0.818 | 0.909 |
| all 12 forms, ruled blanks | 0.844 (146/173) | **0.890 (154/173)** |
| against real write-on lines only | 0.890 | **0.945** |
| scan misses / vector phantoms | 18 / 9 | **9 / 10** |

**A line worth marking.** The reference now owns **0.526** of what remains:
for the first time, more of the residual gap is the vector rung inventing
blanks than the scan rung missing them. The scan side of `t1236-e` is
perfect - every one of its eight unmatched blanks is a phantom - so the next
work on that form is on the vector path, at the stage named above.

Pinned by
`tests/test_ocr_channel.py::test_a_cell_divider_that_descends_splits_the_rule_too`
(a descending divider splits, a rising one still splits, a bare rule stays
whole). 273 tests.

### 10.40 One printed line, drawn four times

Amendment, 2026-09-28. The `RR` sliver on `t1236-e`, named to its stage.

**The stage: `_rules()` on the vector path returns the drawing primitives
raw.** The raster rung bands its segments by row and unions the overlapping
intervals inside each band - that machinery exists and is careful. The vector
rung had no equivalent: it collected every horizontal line and every thin
rectangle edge into a set and sorted it. So the CRA T1236's
registration-number row, which the form draws as a rule spanning two cells
laid over the cell boundaries themselves, arrived as five fragments of one
line at y235.9 with two of them overlapping.

**The rule, by proportion rather than enumeration.** A fragment more than
half covered by a longer one on the same line is the same mark drawn twice,
and the **shorter survives**: it is the cell, and the longer is the row it
sits in. Fragments that merely abut - the way real neighbouring cells do -
overlap by a point or two and are both kept, which is the distinction the
whole cell structure rests on. `(21,117) (133,178) (177,384) (307,591)
(384,591)` becomes `(21,117) (133,178) (177,384) (384,591)`: four cells, no
overlaps.

**It did not move the number, and that is worth saying.** The 12-form sweep
is unchanged - 154 of 173, 9 scan misses, 10 vector phantoms - because the
slot-level overlap guard from §10.34 was already suppressing this duplicate
one stage later. What the fix buys is correctness upstream of the slot list:
`_rules()` output also feeds the left-bound walk, `_right_bound`, and the
table-border test, and a phantom fragment sitting in that list distorts all
three. A repair that shows up in no metric is still a repair; claiming credit
for a number it did not move would not be.

Pinned by
`tests/test_flat_channel.py::test_one_printed_line_drawn_four_times_is_not_four_rules`.
274 tests. PDF corpus: accuracy 1.000, coverage 0.982.

### 10.41 The Golden ReDi list had no blank to find

Amendment, 2026-09-28. `golden-redi-projects` scored 0.000: one ruled blank
in the vector reading, none in the scan. With a single blank the cause has
nowhere to hide - and what it turned out to be is the opposite of the brief.

**The stage: the `re` arm of `_rules()` on the vector path.** A thin
rectangle whose height is under `_MAX_RULE_HEIGHT` and whose width clears
`_MIN_RULE_WIDTH` was taken as a rule. The document heads its table with
`rect x0-810 y107.2-109.5, fill slate` - a **2.25-point bar spanning all 810
points of the page**, on a landscape sheet listing grants *already awarded*:
columns for applicant, project title, expenses, requested, granted. It is a
published record, not an application form, and that bar was the only "blank"
it had.

**The rule, by proportion.** Edge to edge of the paper is the page's design,
not a place to write: a write-on rule sits inside the margins, because a
person has to be able to reach both of its ends with a pen. Across the whole
corpus exactly three slots ran edge to edge, and all three were design bars.

**So the blank was not detected - it was withdrawn, and the document with
it.** `golden-redi-projects` now raises the flat channel's own refusal, by
name: *"has a text layer but no blank lines Forma could identify."* That is
the correct answer for a list of grants already given out, and the honest
reading of its 0.000 was never that the scan rung was weak - it was that the
reference had invented the only thing being counted.

| | §10.40 | now |
| --- | --- | --- |
| forms in the sweep | 12 | **11** (one withdrawn, by name) |
| ruled blanks | 0.890 (154/173) | **0.895 (154/172)** |
| ruled-blank agreement | 0.433 | **0.554** |
| scan misses / vector phantoms | 9 / 10 | **8 / 10** |
| against real write-on lines only | 0.945 | **0.951** |
| tick boxes | 0.975 | 0.975 |
| PDF corpus | 1.000 / 0.982 | **1.000 / 0.982** |

The agreement jump is the same withdrawal seen from the other side: with
prose_ok forced on, that brochure had been contributing about thirty scan
"blanks" to the denominator and one to the numerator.

Pinned by `tests/test_flat_channel.py::test_a_page_wide_design_bar_is_not_a_blank`
and `::test_a_full_width_rule_inside_the_margins_is_still_a_blank` - the
second matters more, because government forms rule their fields nearly edge
to edge and those are exactly the blanks worth having. 276 tests.

### 10.42 A divider shorter than the band you look through

Amendment, 2026-09-28. `t2-e` - the CRA T2 corporation return, 392 slots and
the largest flat document in the corpus - sat at 0.792 with four scan misses.
Bisected to the slots they hide in, all four are the same shape: the vector
reads separate cells (`x264-372` and `x396-444` on the business-number row,
`x49-154` on two others) where the scan reads one long run.

**The stage: `_split_at_verticals`, and its definition of a divider.** The
cuts were the columns whose ink filled the probe band end to end
(`band.mean(axis=0) > 0.8`). The band is about a cell height - eighteen
points at this resolution - and the T2 divides those cells with strokes
**12.5 points tall**. Two thirds of the band is not "end to end", so not one
of them was found, and four cells arrived as one blank.

**The rule, by proportion.** A third of a cell height reaching *from the
rule* is a divider; a speck of scanner noise is not. Contiguity is measured
outward from the line itself, in both directions, because that is where a
real divider starts.

**And the old test stays, as the other half of an OR.** Requiring contiguity
alone cost the T1236 four cells - its dividers arrive nicked by JPEG, so they
are long but broken, exactly what the density test is good at. Contiguity
finds a short divider; density finds a long interrupted one; either will do.
That correction came out of the measurement, which is the argument for
re-running every form rather than the one being worked on.

| | §10.41 | now |
| --- | --- | --- |
| t2-e | 0.792 (19 of 24) | **0.958 (23 of 24)**, scan misses 4 -> **0** |
| ruled blanks, 11 forms | 0.895 (154/172) | **0.919 (158/172)** |
| ruled-blank agreement | 0.554 | 0.558 |
| against real write-on lines only | 0.951 | **0.975** |
| scan misses / vector phantoms | 8 / 10 | **4 / 10** |
| tick boxes | 0.975 | 0.975 |
| PDF corpus | 1.000 / 0.982 | **1.000 / 0.982** |

The reference now owns **0.714** of what is left. Four scan misses remain in
the whole corpus: three on `t1044-e` and one on `t3010-24e`.

Pinned by
`tests/test_ocr_channel.py::test_a_divider_shorter_than_the_probe_band_still_splits_a_rule`
(two thirds of the band splits, three pixels of noise does not). 277 tests.

### 10.43 The phantoms were mostly the ruler

Amendment, 2026-09-28. Eight "vector phantoms" on `t1236-e` were the largest
remaining error class. Bisected, six of them are not phantoms at all.

**The named stage is in the ruler, not the channel.** `is_table_border` in
`corpus/scansplit_check.py` called a rule a border when a parallel rule sat
within a row height **and a vertical stood at either end**. Every cell in a
row has a vertical at one end, including the ones people write in. The
T1236's registration-number row reads `BN/Registration number: [____] RR
[____]`, and the printed `RR` sits at **x119-131** - in the preceding
segment, not in the 45-point cell beside it. That cell is a real blank for
the four-digit suffix, and the ruler had been calling six of them borders. A
ruler that invents phantoms is as bad as a reader that invents blanks.

Both ends now, which is what a cell actually has. The attribution changes
shape completely:

| | §10.42 | now |
| --- | --- | --- |
| scan misses | 4 | **13** |
| vector phantoms | 10 | **1** |
| the reference owns | 0.714 of the gap | **0.071** |
| ruled blanks | 0.919 (158/172) | 0.919 (158/172) |
| against real write-on lines only | 0.975 | **0.924** |

The recall did not move and should not have: the same 158 blanks match. What
moved is the story about the other fourteen, and it moved against the scan
rung, which is where the work now is.

**The symmetric fix was tried and measured harmful.** Two of the eight are
real: the scan splits the gift rows at a divider the vector does not, because
the vector rung has no cut at verticals. Giving it the raster rung's cut took
`bc-coop-director-change` from 18 rules to 40 and its recall from 1.000 to
0.475 - a dense table's rules genuinely span the row, and you write across
them. Reverted, with the measurement recorded where the temptation lives.

**Six of the remaining misses are unreachable, not unfixed.** The T1236 marks
that row's cells by drawing three separate line primitives - x21-117,
x117-133, x133-178 - with **no divider between them**. In the PDF they are
three cells; on paper they are one continuous quarter-point line, and no
scanner can tell where one ends. The boundary exists only in the drawing
operators.

Pinned by `tests/test_ocr_channel.py::test_two_abutting_rules_are_one_line_on_paper`,
which holds both halves still: the vector keeps its cells, the scan reads one
line. 278 tests. PDF corpus: accuracy 1.000, coverage 0.982.

### 10.44 One blank ends where the next begins

Amendment, 2026-09-28. `t1044-e`'s three remaining misses were all the same
row shape: a totals line carrying **two** amount columns, `x411-489` and
`x510-588`, drawn twice each two points apart.

**The stage: the right-hand extension at the slot-building step.** A blank is
widened to the next vertical border (`_right_bound`) so an answer can use the
whole cell. With no border to stop at, the first column stretched to the page
margin - x411 to **x592** - straight over the second column, which was then
dropped by the overlap guard as a duplicate. One slot where the form has two,
and the scan, which sees two, matched neither.

**The rule, by proportion: a blank ends where the next rule on that line
begins.** The left-hand walk has always stopped at the previous rule on the
same baseline; the right-hand one now stops at the next. That is the same
sentence read backwards, and it was missing.

It found twenty real blanks the reference had been losing - the corpus's
ruled-blank count goes 172 to **192** - so the headline recall falls while
the reading improves:

| | §10.43 | now |
| --- | --- | --- |
| ruled blanks | 0.919 (158/172) | **0.901 (173/192)** |
| ruled-blank agreement | 0.558 | **0.611** |
| scan misses / vector phantoms | 13 / 1 | **17 / 2** |
| against real write-on lines only | 0.924 | 0.911 |
| tick boxes | 0.975 (195/200) | 0.975 |
| everything | 0.949 | 0.939 |
| PDF corpus | 1.000 / 0.982 | **1.000 / 0.979** |

A denominator that grows by twenty real blanks is worth more than two points
of recall: the blanks were always there, and Forma was writing one answer
across a column it should have offered twice. The PDF corpus moves the same
way and for the same reason - more narrow amount cells found, more of them
declined by name as too small for the answer, accuracy still 1.000.

**Is the rung finished, or running thin? Neither, and the honest answer is
that the reference is what is thin.** Seventeen scan misses remain: six on
`t1236-e` are unreachable by construction (§10.43), eight more are its new
second-column cells, and the rest are three forms with one or two each. But
every fix in the last four increments has *changed the denominator* - 172,
then 192 - which means the corpus is still telling us what a blank is. A
number that moves when you look harder is not yet a measurement of the
reader.

Pinned by `tests/test_flat_channel.py::test_a_blank_ends_where_the_next_one_begins`.
279 tests.

### 10.45 Measuring the reference against the form's author

Amendment, 2026-09-28. Every scan number in this project is scored against
the vector reading of the same page, and the last four increments each
changed what that reading thinks a blank is - 173 ruled blanks, then 172,
then 192. A reference that moves when you look harder is not a reference, so
the vector rung now gets measured too, against ground truth nobody here
wrote.

Three corpus forms exist twice - `rc1`, `t1044`, `t2`, once as the flat
English PDF and once as the fillable one - and the fillable twin's AcroForm
widgets are the **form author's own statement of where a person writes**.
`corpus/twin_check.py` reads the flat PDF with the vector rung and scores its
blanks against those widgets: recall is how many of the author's boxes Forma
offers, precision how many of Forma's blanks are boxes.

**The first measurement, and what the last increment did to it:**

| | before §10.44 | after |
| --- | --- | --- |
| author boxes | 488 | 488 |
| blanks offered | 388 | 433 |
| matched | 297 | **335** |
| **recall** | 0.609 | **0.686** |
| **precision** | 0.765 | **0.774** |
| rc1-e | 0.438 / 0.569 | 0.438 / 0.565 |
| t1044-e | 0.655 / 0.792 | **0.793** / 0.754 |
| t2-e | 0.718 / 0.892 | **0.837** / 0.902 |

So "one blank ends where the next begins" was a real improvement and not just
a larger denominator: against the author's own boxes it raised recall by
seventy-seven cases and precision with it. That is the question the scan
sweep could not answer about itself.

**What this says about the scan numbers.** The vector rung finds about two
thirds of the boxes a form's author drew, and about a quarter of what it
offers is not a box. Every scan figure in §10.38-§10.44 is scored against
that, which means the scan rung's real accuracy is unknown to within those
margins - not wrong, but not knowable from the scan sweep alone. The three
twin forms are the only place in the corpus where it can be known.

**Where the vector rung actually loses.** `rc1-e` is the weak form at 0.438:
its misses are boxes with no ruled line under them at all - a column of
address fields at `x510-591` repeated on every page, and table cells the
form draws with fills rather than strokes. Forma's flat rung looks for
*marks*; the author's boxes sit in white space that only the AcroForm knows
about. That is the next thing, and it is a detector gap rather than a bug.

279 tests. Scan sweep unchanged by this increment: ruled blanks 0.901
(173/192), tick boxes 0.975, 17 scan misses / 2 vector phantoms, PDF corpus
accuracy 1.000 / coverage 0.979.

### 10.46 The cells nobody drew a line under

Amendment, 2026-09-28. `rc1-e` scored 0.438 against its author's boxes -
much the worst of the three twins - and the new ruler could say exactly which
boxes it was missing. Two causes, and a third that was mine.

**Mine first: a "Clear Data" button is not a place to write.** The repeated
`x510-591` column I had called an address field is a pushbutton the form
repeats on every page. The ruler counted it as a missed blank on all
thirteen. Buttons are excluded now; the author-box count for the three twins
drops 488 -> 450, which is the ruler getting more honest rather than Forma
getting better.

**A lid has a cell below it and nothing above.** §10.36 taught the channel to
drop a table's top border - verticals starting at the rule and descending.
The RC1 draws **each row as its own stroked rectangle**, so at every interior
line there are borders starting exactly there, and the test threw away the
middle cell of every row. An interior line is the lid of one row *and the
floor of the next*, and the floor is where people write: a lid now also
requires that no border arrives from above.

**A stroked rectangle is a drawn cell, and its bottom edge is a line.**
`_rules()` read a rectangle only when it was thin enough to be a rule itself
(3 points). The RC1's rows are thirty points tall, so its cells had no rule
under them at all - 74 of the author's boxes had a mark beneath them that
Forma was not reading. A filled rectangle of that height is shading and stays
excluded.

| rc1-e, against its author's boxes | before | after |
| --- | --- | --- |
| author boxes (buttons excluded) | 178 | 163 |
| blanks offered | 138 | **194** |
| matched | 78 | **125** |
| **recall** | 0.438 | **0.767** |
| **precision** | 0.565 | **0.644** |

| all three twins | before | after |
| --- | --- | --- |
| recall | 0.686 | **0.871** |
| precision | 0.774 | **0.778** |
| t1044-e | 0.793 / 0.754 | 0.821 / 0.742 |
| t2-e | 0.837 / 0.902 | **0.957** / 0.891 |

`t2-e` at 0.957 recall is the headline the twins were built to produce: on
that form Forma now offers nineteen of every twenty boxes its author drew.

**Bounded, not closed.** 38 of the author's boxes on `rc1-e` are still
unoffered and **none of them is unreachable** - every one has a mark under it
now, so the remainder is detector work rather than physics. 69 blanks are
offered that are not boxes, which is where precision has to come from next.

Costs, stated: the scan sweep's denominator grew again (192 -> 215 ruled
blanks, recall 0.901 -> 0.860, agreement 0.611 -> 0.640) and the PDF corpus
coverage moved 0.979 -> 0.978 with accuracy still 1.000. The scan number
falling while the twin number rises is the expected shape - the reference is
finding more real blanks than the scan rung can see.

Pinned by `tests/test_flat_channel.py::test_a_drawn_cell_is_a_blank_but_a_shaded_one_is_not`.
280 tests.

### 10.47 What Forma offers that the author did not

Amendment, 2026-09-28. Recall against the twins moved 0.438 -> 0.767 on
`rc1-e` last increment; **precision is now the number carrying the ruler**,
and the 69 blanks Forma offered where the author drew no box were bisected
before anything was touched.

The account, each one checked against the page it came from rather than
assumed wrong - because a rule with no box could be the author's silence
rather than Forma's invention:

| cause | rc1-e | all three twins |
| --- | --- | --- |
| no author box within 30 points | 31 | 44 |
| text sits on it (heading or prose underline) | 26 | 35 |
| near boxes but not on their line | 7 | 18 |
| row the author boxed elsewhere | 5 | 12 |

**They are Forma over-offering, and the context says so.** Reading what sits
above each one: *"Part A – General business information (continued)"*, *"Part
A2 – Owners information"*, *"Note: Indicate if you are a listed financial
institution…"*, and a list of tick-box options (*Religious body / Financial
institution / Union / Hospital*). Those are headings, instructions and
choices - not questions with a line after them. The author's silence would
look like a caption that asks something; none of these do.
`corpus/twin_check.py` now records the breakdown in `history.jsonl`.

**One cause named a real defect, and only that one was changed.** The RC1
rules its page header in three pieces, all captioned *"Part A3 – Business
information"* because the heading sits to the left of all of them. A caption
can only answer one blank: three or more rules stacked inside a line and a
half, all claiming the same caption, are a heading band.

**And it immediately over-reached.** Applied to every field it deleted
eighteen real tick boxes - *"Yes / No / Not applicable"* is three boxes
sharing one question, which is the normal shape of a choice. Tick boxes are
exempt; the corpus caught it in one run.

| | before | after |
| --- | --- | --- |
| twin precision (all three) | 0.778 | **0.782** |
| rc1-e precision | 0.644 | **0.654** |
| twin recall | 0.871 | 0.871 |
| scan ruled blanks | 0.860 (185/215) | **0.889 (185/208)** |
| tick boxes | 0.975 (195/200) | 0.975 (195/200) |
| PDF corpus | 1.000 / 0.978 | **1.000 / 0.993** |

Three blanks removed on one form is a small return for an increment, and the
honest reading is that the other 66 are four different problems wearing one
number. The largest - 44 offered where no box is within thirty points - is a
form-shape question (headers, instruction blocks, option lists) rather than a
geometry one, and deserves its own increment rather than a rule bolted onto
this one.

Pinned by `tests/test_flat_channel.py::test_one_caption_cannot_answer_three_blanks`.
281 tests.

### 10.48 A caption names a thing; a note says something

Amendment, 2026-09-28. The lonely blanks - offered where the author drew no
box within thirty points - were read rather than assumed. What sits above
each one, across all three twins:

| cause | count |
| --- | --- |
| prose or instruction block | 33 |
| near boxes but not on their line | 24 |
| row the author boxed elsewhere | 12 |
| text sits on it | 11 |
| section heading band | 9 |
| a row answered by ticking, not writing | 7 |
| no author box within 30 points, unexplained | 13 |

`corpus/twin_check.py` classifies and records this in `history.jsonl`, so the
account is reproducible rather than an impression.

**One cause was fixed: the instruction block.** The CRA forms rule off their
notes - *"Note: If you are a non-resident corporation that has incorporated
outside of Canada…"*, *"** Except for a corporation that is, throughout the
year…"*, bulleted mailing addresses - and a line under a sentence is the
sentence's rule. A caption is short and names a thing; a note is long and
says something. Eighty characters lying **inside** the rule's own span - not
to its left, where captions live - is prose. The longest real caption in the
corpus runs about fifty.

**It cost four real blanks on its first run, and the reason is worth
keeping.** The T1044's totals lines read *"Gifts . . . . . . . . . . . ."* -
a caption plus a leader carrying the eye to the amount box - and counting the
dots made every one of them a paragraph. Leaders are stripped before the text
is measured.

| | before | after |
| --- | --- | --- |
| twin precision | 0.782 | **0.797** |
| twin recall | 0.871 | 0.864 |
| rc1-e | 0.767 / 0.654 | 0.755 / 0.665 |
| t1044-e | 0.821 / 0.742 | 0.821 / 0.754 |
| t2-e | 0.957 / 0.891 | 0.952 / 0.909 |
| scan ruled blanks | 0.889 (185/208) | 0.887 (180/203) |
| tick boxes | 0.975 (195/200) | **0.985 (197/200)** |
| PDF corpus | 1.000 / 0.993 | **1.000 / 0.993** |

Thirteen fewer wrong offers for three right ones is the trade, and it is the
one worth taking: an instruction block offered as a blank is a question about
a paragraph.

**Is rc1-e exhausted? No, and here is the number.** 40 of its author's 163
boxes are still unoffered and **none of them is unreachable** - every one has
a mark under it. 62 blanks are still offered that are not boxes, of which the
largest classes are now "near boxes but not on their line" (22 across the
twins) and thirteen genuinely unexplained. Those thirteen are the honest
remainder: not prose, not headings, not ticking rows, and no author box
nearby. Until they are read one by one, saying rc1-e is finished would be an
impression.

Pinned by `tests/test_flat_channel.py::test_a_line_under_a_note_is_not_a_blank_but_a_leader_line_is`.
282 tests.

### 10.49 The last thirteen, read one at a time

Amendment, 2026-09-28. Thirteen blanks had no story: offered where the author
drew no box within thirty points, and not prose, not a heading, not a row
answered by ticking. Read against their pages, every one of them had a cause
and none of them was mysterious.

| what it turned out to be | how many |
| --- | --- |
| a heading the text box had clipped ("art A1 – Ownership type…") | 2 |
| an instruction whose sentence starts in the other column | 3 |
| the RC1's reporting-period **reference table** - printed to consult, not to fill | 4 |
| "Program account types. **Tick only one.**" | 1 |
| the second edge of a boxed note, with nothing above or left of it | 1 |
| **the signature and date block on the T1044** | 2 |

**Two of the thirteen were not Forma's error at all.** The T1044's
`Authorized officer's signature` and the date line beside it are real places
to write, and the fillable twin has **no widget for either** - a signature
can never be an AcroForm field. That is the author's silence, exactly the
case the ruler was warned about, and it is the first time it has actually
turned up. It is recorded as its own cause rather than counted against Forma.

Three fixes to the **ruler**, none to the channel:

* a heading is carried by its dash and its section words as well as by the
  word "Part", because a text box clips ("art A1 – …");
* prose is read across the whole band, not the rule's own span - an
  instruction that starts in the left column arrived as its own tail
  ("…see T4117, Income Tax Guide to the"), short enough to look like a caption;
* a rule with nothing above it **and** nothing to its left has no caption
  because there is no question.

**Every non-box blank on all three twins now carries a named cause. The
unexplained class is zero**, from thirteen:

| cause | count |
| --- | --- |
| near boxes but not on their line | 22 |
| section heading band | 21 |
| prose or instruction block | 21 |
| row the author boxed elsewhere | 11 |
| text sits on it | 9 |
| a row answered by ticking, not writing | 8 |
| a rule with nothing to caption it | 3 |
| printed reference table | 3 |
| author's silence: signature block | 1 |
| **unexplained** | **0** |

No channel rule changed, so no number moved, and that is the honest result of
an increment spent on understanding rather than repair: twin recall **0.864**
/ precision **0.797**, scan ruled blanks **0.887** (180/203), tick boxes
**0.985** (197/200), PDF corpus **accuracy 1.000 / coverage 0.993**, 282
tests.

The table now says what to build next in order of size: 22 blanks sitting
near the author's boxes but off their line is a *geometry* question and the
biggest one left.

### 10.50 Near the box, but not on its line

Amendment, 2026-09-28. The 22 blanks offered near an author's box but off its
line were read one at a time before the rule was touched, and they are two
different things, not one.

**Twenty of them are not the same blank adrift.** The nearest author box is
already matched to a different blank of Forma's, the vertical gap is nine to
thirty points - a whole row - and the shapes disagree: Forma offers
`x20-592` where the author drew `x135-231`. They are **full-width rules on
rows whose real fields are narrow cells**.

**Two of them are the tolerance.** On the T1044 a blank sits 10.4 and 10.5
points from a box it plainly is, with complete overlap in x, and the ruler's
window was nine. The rows on these forms are fifteen points apart, so there
is nothing else to confuse them with; the window is twelve now, and both
became matches.

**What the twenty turned out to be, measured rather than guessed.** Stroke
width, across all three twins:

| | offers the author boxed | offers he did not |
| --- | --- | --- |
| thin rules (< 0.9pt) | 356 | 54 |
| thick rules (>= 0.9pt) | 33 | 44 |

Thickness alone is a coin toss - dropping every thick rule would cost
thirty-three real blanks. Thickness **and** width together is not:

| thick rules | boxed | not boxed |
| --- | --- | --- |
| spanning > 4/5 of the page | 1 | 7 |
| narrower | 32 | 37 |

A heavy rule running the width of the paper is a band between sections - the
line under "Certification", under a page header - and nobody writes on it.

**The threshold moved from four fifths to nine tenths, and the test suite is
why.** At four fifths the rule swallowed `celled.pdf`, the fixture that
exists precisely because Word exports table borders as individual segments at
the default stroke weight: a 500-point cell on a 595-point page is 0.84 of
it. A real table cell drawn the ordinary way must stay a blank.

| | before | after |
| --- | --- | --- |
| twin recall | 0.864 | **0.867** |
| twin precision | 0.797 | **0.823** |
| rc1-e | 0.755 / 0.665 | 0.748 / **0.713** |
| t1044-e | 0.821 / 0.754 | **0.857** / **0.787** |
| t2-e | 0.952 / 0.909 | 0.952 / 0.909 |
| scan ruled blanks | 0.887 (180/203) | 0.884 (176/199) |
| tick boxes | 0.985 (197/200) | 0.970 (197/203) |
| PDF corpus | 1.000 / 0.993 | **1.000 / 0.993** |

**What is left on rc1-e, with the number.** 41 of its author's 163 boxes are
unoffered and 49 blanks are offered that he did not box. Of those 49, the
largest classes are now section heading bands and instruction blocks that the
ruler can name but the channel does not yet refuse. Nothing on that form is
unexplained and nothing is unreachable - which is the honest state: rc1-e is
*understood*, not finished, and its recall of 0.748 is the number that says
so.

Pinned by `tests/test_flat_channel.py::test_a_heavy_rule_across_the_page_is_a_band_not_a_blank`.
283 tests.

### 10.51 Teaching the channel what the ruler already knew

Amendment, 2026-09-28. The ruler had been naming twenty-one rules on the CRA
RC1 as heading bands - *"Part A2 – Owners information"*, *"Part A – General
business information (continued)"* - and the channel kept offering them. The
test that should have caught them, `_is_section_divider`, reads typography: an
ALL-CAPS phrase is a heading. These headings are in sentence case.

So it reads what government forms actually do as well: they **number** their
sections and **carry them over the page break**. A caption that names a part
or says it is continuing is a heading whatever its case.

**One detail earned itself in the test.** The label cleaner strips the dash,
so *"Part A2 - Owners information"* arrives as *"Part A2 Owners
information"*. The first version required the dash and matched nothing; the
fixture caught it before the corpus did.

| | before | after |
| --- | --- | --- |
| rc1-e precision | 0.713 | **0.758** |
| rc1-e recall | 0.748 | 0.748 |
| twin precision | 0.823 | **0.842** |
| twin recall | 0.867 | 0.867 |
| t2-e | 0.952 / 0.909 | 0.952 / **0.913** |
| scan ruled blanks | 0.884 (176/199) | 0.884 (175/198) |
| tick boxes | 0.970 (197/203) | 0.970 |
| PDF corpus | 1.000 / 0.993 | **1.000 / 0.993** |

Ten wrong offers removed on rc1-e and not one right one - the best-shaped
trade of this run of increments.

**Is 0.748 the ceiling? No, and the class is already named.** Precision work
cannot move recall: the 41 author boxes rc1-e still does not offer are a
**recall** problem, and §10.46 established that every one of them has a mark
under it, so none is unreachable. What has NOT been done is reading those 41
one at a time the way the 13 and the 22 were read. Until that is done, 0.748
is the best this corpus supports *from the rules taught so far* - which is
not the same as the best it supports.

Pinned by `tests/test_flat_channel.py::test_a_rule_under_a_numbered_section_heading_is_not_a_blank`.
284 tests.

### 10.52 Forty-one boxes, read one at a time

Amendment, 2026-09-28. rc1-e offered nothing for forty-one of the boxes its
author drew. Each was read against its page before a rule was touched, and
they divide cleanly:

| | count |
| --- | --- |
| a rule exists there and the slot was dropped | 26 |
| art exists but no rule was recognised | 15 |

**The twenty-six: a caption printed inside its own cell.** Six of them are
the RC1's *"Care of (c/o)"* cells, and the rest are the same shape - a
bordered cell with its caption inside it. The occupancy test read that
caption as an answer already written, and dropped the cell. Looking for
content **after** the caption was a scan-only reading; the vector page needs
it exactly as much. That single line - `after` computed on both paths -
recovered six boxes on its own.

**And it immediately needed its other half.** With the cells offered, the
write anchor still sat at the cell's left edge, which would draw the answer
across the words *"Care of (c/o)"*. The anchor moves past the caption now.
The fixture caught that, not the corpus.

**The fifteen: cells narrower than forty points.** The RC1 rules 33-point
cells for a two-letter province and a four-digit suffix, and forty points
was the floor. Lowering it to thirty-two took the twin recall up - and the
**scan** rung down, from 0.884 to 0.842, because the same constant drove its
run detector. In vector art a short line is exactly what the form drew; on a
scan a short run is noise. The two minimums are separate now, which is the
whole finding.

| | before | after |
| --- | --- | --- |
| **rc1-e recall** | 0.748 | **0.804** |
| rc1-e precision | 0.758 | 0.762 |
| t2-e | 0.952 / 0.913 | **0.965** / 0.910 |
| t1044-e | 0.857 / 0.787 | 0.857 / 0.787 |
| **twin recall** | 0.867 | **0.893** |
| twin precision | 0.842 | 0.841 |
| scan ruled blanks | 0.884 (175/198) | 0.862 (175/203) |
| tick boxes | 0.970 (197/203) | 0.970 |
| PDF corpus | 1.000 / 0.993 | **1.000 / 0.991** |

rc1-e moves off 0.748 for the first time since the twins were built, and the
scan figure falls because the reference found five more real blanks that the
scan rung cannot see - the same shape as every denominator move in this run.

Pinned by `tests/test_flat_channel.py::test_a_caption_inside_its_own_cell_does_not_fill_it`
and `::test_a_thirty_three_point_cell_is_a_blank_in_vector_art`. 286 tests.

### 10.53 The fields that are tinted, not ruled

Amendment, 2026-09-28. `t1044-e` had not moved off 0.857 in three increments.
Reading its eight unoffered boxes one at a time answered why, and the answer
was not that the method had failed there: **it had not been applied**. Three
of the eight sit inside a **filled rectangle exactly the size of the box**,
and five more are on rows built the same way. The CRA tints its entry cells
instead of ruling each one; Forma was reading only the long line beneath the
whole row.

Measured before the fix, across the three twins: of the small shaded
rectangles on those pages (a line tall, less than 260 points wide), **247 sit
on a box the author drew and 3 do not**. That is not a heuristic, it is how
the form is built.

| | before | after |
| --- | --- | --- |
| **t1044-e** | 0.857 / 0.787 | **0.911** / 0.797 |
| **t2-e** | 0.965 / 0.910 | **0.991** / 0.912 |
| rc1-e | 0.804 / 0.762 | 0.804 / **0.771** |
| **twin recall** | 0.893 | **0.913** |
| twin precision | 0.841 | **0.847** |

t2-e now offers **229 of the 231 boxes** its author drew.

Two smaller repairs came out of the same measurement. A tinted cell sits a
point or two off the rule beneath it, so the "one line, one rule" grouping
widened from half a point to three, and the slot-level dedupe from three
points to five - which recovered 15 duplicate offers and took precision from
0.819 back to 0.844. And rules are now placed **narrowest first**: when a
row's rule and its cells share a baseline, whichever lands first wins the
overlap guard, and the cell is the more specific claim.

**rc1-e's remaining thirty-two, read one at a time:**

| | count |
| --- | --- |
| a wider slot already covers that row | 21 |
| a rule exists and the slot was dropped | 7 |
| no rule at all | 4 |

None of them moved this increment, and that is worth saying plainly: the
tinting class is not what rc1-e is made of. Its 21 are rows where Forma has
one slot spanning the row and the author has three or four cells inside it,
with no separate mark for each - which is the same question as §10.39's
abutting rules, on the vector side.

Cost, stated: the scan sweep's denominator grew again (203 -> 226 ruled
blanks; recall 0.862 -> 0.765) because the reference now finds every tinted
cell and the scan rung sees a tint as paper. The PDF corpus holds at accuracy
**1.000**, coverage 0.991 -> **0.990**.

Pinned by `tests/test_flat_channel.py::test_a_shaded_box_the_size_of_a_line_is_an_entry_cell`.
287 tests.

### 10.54 The boundaries were readable after all

Amendment, 2026-09-28. rc1-e had 21 boxes its author drew inside a single
row-spanning slot of Forma's, with no mark between them - or so §10.53
assumed. Checked rather than reasoned about: **the boundaries are there.**

| | count |
| --- | --- |
| a vertical at **both** ends of the box | 13 |
| a vertical at one end | 8 |
| no vertical at either end | 0 |

**Why they had not been used.** §10.43 tried cutting rules at every vertical
that crossed them and it was a disaster - `bc-coop-director-change` went from
1.000 to 0.475 - because a table's full-height column borders cross every row
line in it, and you write *across* those rows. That negative result was
recorded and it was the right call at the time.

The difference is measurable and it is the one the RC1's own geometry shows:
a **cell divider starts or ends AT the rule**, because it belongs to the cell
above or below it - `(222.0, 239.7, 270.2)` ending on a rule at y269 - while
a column border runs the height of the page. Cutting only at dividers bounded
by the rule takes the recall without repeating the disaster:
`bc-coop-director-change` holds at 0.889, not 0.475.

| | before | after |
| --- | --- | --- |
| **rc1-e** | 0.804 / 0.771 | **0.908** / 0.682 |
| **t1044-e** | 0.911 / 0.797 | **0.964** / 0.783 |
| t2-e | 0.991 / 0.912 | 0.991 / 0.884 |
| **twin recall** | 0.913 | **0.958** |
| twin precision | 0.847 | 0.791 |
| PDF corpus | 1.000 / 0.990 | **1.000 / 0.986** |

**The cost, stated plainly.** Precision fell 0.847 -> 0.791: sixty more
blanks offered, twenty of them boxes the author drew. For a form filler that
is the safer direction - an extra question costs a moment, a missed field
costs the application - but it is a real cost and the next increment's job.

**And the number this sweep has been quietly breaking.** The scan rung's
ruled-blank recall now reads 0.751, down from 0.884 three increments ago,
without the scan reader changing at all: every fix to the vector rung adds
real blanks to the denominator that a scan cannot see (a tint is paper, a
divider is a hairline). That figure is becoming unreadable as a measure of
the scan rung, and it needs decoupling - scoring the scan against what it
*can* see - before it means anything again.

Pinned by `tests/test_flat_channel.py::test_a_row_rule_is_cut_where_a_cell_divider_ends_on_it`,
which holds both halves: the divider cuts, the column border does not. 288 tests.

### 10.55 Two new grant bodies, and the reference that was too narrow

Amendment, 2026-09-28. The corpus had not grown since Castlegar while eleven
increments went deeper into three CRA forms. Two new real grant-body forms
are in it now, and adding them turned out to answer the question that was
asked alongside them.

**The forms.** The **Cowichan Valley Regional District**'s 2026 Sport
Scholarship application (26 fields) and the **City of Nanaimo**'s Downtown
Event Revitalization Fund grant (19 pages, 96 fields). Corpus: 65 -> **67
PDFs**, 29 web forms unchanged. Through all four rungs:

| | CVRD | Nanaimo |
| --- | --- | --- |
| fill + verify | 24/24 | 95/95 |
| review (answered / outstanding) | 24 / 2 | 81 / 15 |
| harvest (proposals / global keys) | 24 / 9 | 81 / 7 |
| scan at 300 dpi, vs the author's boxes | **26/26 = 1.000** | no fields on the sampled pages |

Neither exposed a fill defect - both write and verify perfectly - and that is
worth stating rather than hiding: a real 2026 grant form went through every
rung clean.

**The question they were asked with: is twin precision 0.791 Forma's number
or the three CRA twins'?** It was theirs, and the way to find out is that a
fillable form does not need a second file to be its own twin. Strip the
widgets out and the flat rung reads the page as a form it has never seen;
the widgets that were stripped are the author's own statement of where the
blanks are. `corpus/selftwin_check.py` does that for **49 fillable forms and
2,892 author boxes** - sixteen times the reference.

The first honest reading was **recall 0.591 / precision 0.708** against the
three twins' 0.958 / 0.791. Eleven increments of tuning had fitted three
forms.

**And it found one defect worth all of it.** `bc-soc-director-change` scored
**0.100**: ninety of its rules were being thrown away by the rule that reads
an ALL-CAPS caption as a section heading. The BC registries worksheets
caption every field in capitals - `LAST NAME`, `MAILING ADDRESS` - so the
typographic reading was discarding the form. It is self-calibrating now: if
most of the captions on a page are in capitals, being in capitals says
nothing.

| | before | after |
| --- | --- | --- |
| bc-soc-director-change | 0.100 / 0.562 | **0.922 / 0.883** |
| bc-com-incorporation | 0.143 / 0.692 | **0.524 / 0.892** |
| **self-twin recall (49 forms)** | 0.591 | **0.835** |
| **self-twin precision** | 0.708 | **0.753** |
| three-twin recall / precision | 0.958 / 0.791 | 0.958 / 0.791 |
| PDF corpus | 1.000 / 0.987 | **1.000 / 0.987** |

The three-twin numbers did not move at all, which is the clearest possible
statement of the problem they had: they could not see this.

Pinned by `tests/test_flat_channel.py::test_capitals_mean_nothing_on_a_form_that_shouts`,
which holds both halves - a shouting form keeps its fields, a quiet one still
loses its ALL-CAPS heading. 289 tests.

### 10.56 What only the wide reference could see

Amendment, 2026-09-28. With 49 forms in the reference instead of three, the
BC registries family was read the same way as rc1-e, and it found a rule of
mine that did not travel.

**§10.50's band rule was measured on three CRA forms, and it was wrong
elsewhere.** "A heavy rule running the width of the paper is a band" - thick
meaning a point or more. The BC registries worksheets **rule their fields**
at a full point and run them x29-583 on a 612-point page, which is 0.905 of
it. Fifteen real field rules on one page of `bc-com-incorporation` were being
thrown away as decoration.

Heavy is relative to the form, not to an absolute: a band is heavier than
**the weight this page rules its own fields with** (the commonest weight
among its rules, lightest on a tie). That is the same self-calibrating shape
as §10.55's capitals test, and for the same reason - a threshold learned from
three forms is a threshold learned from three forms.

| | before | after |
| --- | --- | --- |
| bc-com-incorporation | 0.524 / 0.692 | **0.563 / 0.877** |
| **self-twin recall (49 forms)** | 0.835 | **0.842** |
| self-twin precision | 0.753 | 0.752 |
| PDF corpus | 1.000 / 0.987 | **1.000 / 0.987** |

**A third grant body, end to end.** The **City of Nanaimo Culture Project
Grant** (17 pages, 94 fields) joins the corpus - **68 PDFs** now:

| | |
| --- | --- |
| fill + verify | 93/93, no failures |
| review | 82 answered, 12 outstanding, form recognised |
| harvest | 82 proposals, 5 global keys |
| self-twin | **0.925 recall / 0.914 precision** |

**Columbia Basin Trust, reported rather than worked around.** CBT proper is
still not in the corpus as a first-party document, and the fetches are on the
record: `ourtrust.org/grants-and-programs-directory/` and
`/grants-and-programs-directory/sponsorship/` and `/ihaveagrant/` all load
and contain **zero PDF links**; `/redi-grants-2/` returns 404; three guessed
upload paths return 404. CBT runs its programmes through an online portal.
What the corpus does hold of theirs is second-hand - the RDCK ReDi grant
guide and the Golden ReDi projects list - and that is the honest description
until a first-party form turns up.

Pinned by `tests/test_flat_channel.py::test_heavy_is_relative_to_what_the_form_rules_its_fields_with`.
290 tests.

### 10.57 The precision number was measuring the form, not the reader

Amendment, 2026-09-28. Precision sat at 0.752 with one cause twice the size
of any other - 408 blanks charged as "the author boxed this row elsewhere".
Taken apart rather than swept:

| | count |
| --- | --- |
| every box on that row is already matched - a real extra offer | 377 |
| an **unmatched** box shares the row: the scorer mispaired them | 31 |

And the 377, taken apart again:

| | count |
| --- | --- |
| **empty space on the row the author did not box** | 219 |
| a caption column the author did not box | 83 |
| overlaps a matched blank (over-split or duplicate) | 75 |

**Then the question worth asking: is the metric wrong?** For the largest
class it is. Of those over-offers, **267 sit in a column the author boxes on
another row of the same table** - the printed form rules every row of the
directors table, and the fillable version stops carrying widgets partway
down. On paper those cells are places to write. Charging Forma for offering
them measures the form, not the reader.

The ruler names that now - *"author's silence: a column boxed on another
row"*, the same family as the signature block of §10.49 - and reports both
numbers rather than quietly choosing one:

| 50 fillable forms, 2,972 author boxes | |
| --- | --- |
| recall | **0.844** (was 0.842) |
| precision, every extra blank charged | 0.756 |
| blanks that are the author's own silence | **371** |
| **precision counting only blanks the form does not want** | **0.851** |
| PDF corpus | **1.000 / 0.987** |

**What was tested and left alone.** The divider cut of §10.54 was suspected
of over-splitting; measured with it disabled the corpus reads recall 0.638 /
precision 0.765, so it buys two tenths of recall for one hundredth of
precision and stays. The same-row overlap guard was retuned from a quarter to
two fifths and then to a half: **no change at all** on the forms it was meant
to help, so it stays where it was. Both are recorded because a threshold
nobody measured is a threshold nobody should trust.

Pinned by
`tests/test_flat_channel.py::test_forma_offers_every_row_of_a_table_not_only_the_ones_the_author_boxed`.
290 tests.

**Columbia Basin Trust remains open**, not closed: their programme pages
carry no PDF at all (§10.56 lists the URLs and what each returned), so the
corpus still holds only second-hand CBT material. Worth another look whenever
a programme cycle opens.

### 10.58 A cell its own caption fills

Amendment, 2026-09-28. The caption-column over-offers - a blank offered where
the question is printed - were read one at a time. Twelve remained once
§10.57 had separated out the author's silence, and they are three different
things:

* **the province cell on the BC company forms**, where the form PRINTS "BC";
* **instruction text** read as a caption ("Operations at 1 877 526-1526, PO
  Box 943", "I request to inspect accounting records");
* **a caption with real space after it** - "Date:", "Municipality" - which
  Forma is right to offer and the author simply did not box.

**The mechanism, named.** The printed `BC` sits at ymid 169.9 and the
occupancy band runs 170.5 to 180.0: it misses by **six tenths of a point**.
So the letters were not seen as content, `_anchor_for` took them for a
caption, and the twenty points left over in a fifty-four point cell were
offered as somewhere to write. Forma would have printed an answer into the
gap beside the word "BC".

**The rule, by proportion.** If the caption fills the cell, the cell is not a
blank: a slot whose writable width is under thirty points *and* under 45 % of
the cell is refused. It keys on the fraction, not the size, so the RC1's
33-point province cells - where the caption is outside and the whole cell is
writable - are untouched.

| | before | after |
| --- | --- | --- |
| **strict precision (50 forms)** | 0.756 | **0.758** |
| precision on the honest denominator | 0.851 | **0.853** |
| **recall** | 0.844 | **0.844** |
| caption-column over-offers | 12 | **8** |
| PDF corpus | 1.000 / 0.987 | **1.000 / 0.987** |

Four wrong offers gone, none of the right ones. The eight that remain are the
third kind - a caption with genuine space after it - and offering those is
correct behaviour that the ruler charges against us because the author left
the cell unboxed.

Pinned by `tests/test_flat_channel.py::test_a_cell_its_own_caption_fills_is_not_a_blank`,
which runs against `corpus/pdf/bc-com-amalgamation.pdf` itself with its
widgets stripped - the printed form, not a drawing of one. 292 tests.

### 10.59 One field, drawn as a box, is one blank

Amendment, 2026-09-28. The seventy-five over-splits - blanks overlapping a
blank that already matched - were pulled and looked at:

| | count |
| --- | --- |
| the extra **contains** a matched blank | 61 |
| the extra sits **inside** a matched blank | 11 |
| they merely overlap | 3 |

**The sixty-one are one field read twice.** On `bc-com-director-change` the
pair is `x50-576` at y296.5 and `x45-576` at y304.2 - the line the answer
sits on, and the floor of the shallow box the form draws around it, **7.7
points below**. Forma was offering both: the answer and the box it lives in.

Two things were tried, and only the second worked, which is worth keeping.

**The grouping was bucketed, and that was a real flaw but not this one.**
`_without_covered` binned rules by `round(y / 3)`, so two readings of one
line at y100.4 and y101.6 fell on opposite sides of a bucket edge and neither
covered the other. It groups by sweep now - sort, then extend the group while
within three points. Corpus-wide it changed **nothing** (75 over-splits
before, 75 after), and it is still the right way to group.

**The fix is the pair rule.** Two rules within nine points whose spans
overlap by four fifths are one field, and the **upper** one survives, because
that is the line the answer sits on. Nine points is comfortably under the
fifteen a genuine row ladder uses - the T1044's amounts column - so a ladder
keeps every rung.

| 50 fillable forms | before | after |
| --- | --- | --- |
| **strict precision** | 0.758 | **0.772** |
| precision on the honest denominator | 0.853 | **0.854** |
| recall | 0.844 | 0.842 |
| blanks offered | 3,311 | **3,239** |
| PDF corpus | 1.000 / 0.987 | **1.000 / 0.987** |

Seventy-two fewer blanks offered for eight fewer matches: the strict number
moves furthest it has this session, and the count of author-silence blanks
falls 369 -> 309 because many of those duplicates were being excused rather
than removed.

Pinned by `tests/test_flat_channel.py::test_a_field_drawn_as_a_box_is_one_blank_not_two`,
which holds both halves - the boxed field gives one blank, the fifteen-point
ladder keeps two. 293 tests.

### 10.60 Giving the scan rung its own reference

Amendment, 2026-09-28. The scan rung's ruled-blank figure had been scored
against the **vector rung's reading of the same page**, and it fell from
0.884 to 0.751 in a week without the scan reader being touched. Every vector
fix - the tinted cells, the hairline dividers, the stroked cells - added real
blanks that a scan cannot see, and the scan rung was charged for each one.
The number had stopped being about scanning.

A fillable form's **widgets move for neither rung**. So the scan rung gets
the same reference the vector rung got in §10.45: degrade the form into a
scan, read it, and score against the author's own boxes.
`corpus/scanauthor_check.py`.

| the scan rung, measured against the forms' authors | |
| --- | --- |
| forms | 44 |
| author boxes | 1,573 |
| blanks found | 1,923 |
| **recall** | **0.861** |
| **precision** | **0.705** |

It was never as bad as its number said. 0.751 was a measure of how far the
two rungs had drifted apart, not of how well a scan is read.

`scan_harness.py` keeps its comparison and loses its claim: its header now
says what it is - **agreement between the rungs, not the scan rung's
accuracy** - and its summary line says so too. Where two readers disagree
about a page is still worth knowing; it is just a different question.

| | reference | today |
| --- | --- | --- |
| vector rung | the author's widgets (50 forms) | recall 0.842 / precision 0.772 |
| scan rung | the author's widgets (44 forms) | recall 0.861 / precision 0.705 |
| the two rungs | each other (13 forms) | agreement 0.736 |
| PDF corpus | itself | accuracy 1.000 / coverage 0.987 |

Pinned by
`tests/test_ocr_channel.py::test_the_scan_rung_is_scored_against_the_form_not_against_the_other_rung`,
which holds the property that makes the separation real: what the scan rung
finds does not change when the widgets are removed, so the widgets are an
independent reference for it.

**Columbia Basin Trust, by the routes named.** `ourtrust.org/document-library/`
is 404; `rdek.bc.ca/programsservices/grants/cbtcip/` is 404;
`engage.rdek.bc.ca/redi` carries no PDF; `rdkb.com/Regional-Government/Grants`
returns 403 to a plain fetch. The route that worked is the one CBT actually
uses: **the regional districts that administer its money**. `rdck.ca`'s ReDi
page carries 32 PDFs, and the **2026 RDCK ReDi application guide** - Columbia
Basin Trust money, current cycle - is now corpus document **69**. It is a
flat form: 55 blanks filled and verified, and the overlay channel declares
what it cannot read back, as §10.27 requires.

294 tests.

### 10.61 The scan rung's precision, taken apart

Amendment, 2026-09-28. 0.705 was the first precision figure that was really
about scanning, and it was still a mystery. Of the 1,923 blanks the scan
reader finds on 44 forms, 1,355 sit on a box the author drew. The other 568:

| what the scan found where the author drew no box | count |
| --- | --- |
| **the author boxes that column on another row** | **418** |
| both rungs find it independently | 81 |
| only the scan finds it | 69 |

**Three quarters of it is not a scan defect.** The largest class is the one
§10.57 named on the vector side: a form rules every row of its budget grid
and the fillable version carries widgets for only some of them. The Halifax
community grants form is the clearest case - ten cells in a five-row grid,
boxed in part. On paper every one of those cells is a place to write.

The second class is stronger still: **81 blanks that both rungs find
independently**, from a scan and from the vector art, where the author boxed
nothing. Two readers with nothing in common agreeing on a blank is better
evidence than one author's widget list.

That leaves **69 the scan alone sees** - one in twenty-eight of what it
finds - and those are the real scan artefacts.

| the scan rung, 44 forms | |
| --- | --- |
| recall | **0.861** |
| precision, every extra blank charged | 0.705 |
| **precision once the author's own silence stops counting** | **0.900** |

Pinned by
`tests/test_ocr_channel.py::test_the_scan_rung_reads_every_row_of_a_real_budget_table`,
which degrades page two of `corpus/pdf/halifax-community-grants.pdf` to a 300
dpi scan and requires the grid to come back as a column of rows - the
behaviour the strict number was charging as imprecision.

295 tests. Nothing about the reader changed this increment, so the figure is
where it was: what changed is that it is now a measurement with three named
parts instead of one number.

### 10.62 The sixty-nine the scan alone sees

Amendment, 2026-09-28. The blanks the scan reader finds that no author boxed
**and the vector rung does not see** are the only ones that can fairly be
called scan artefacts. There were sixty-nine. Grouped by what sits above
them:

| | count |
| --- | --- |
| an instruction sentence | 17 |
| short captions and footers ("Clear Data", "Yes No Yes No") | 17 |
| **off the edge of the page** | **14** |
| the BC registry contact block | 13 |
| a form title or statute line | 6 |

**Two were fixable in the reader, and both are now fixed.**

*The sentence that does not stop at the blank.* The registry header prints
`Telephone: 1 877 526-1526 Mailing Address: PO Box 9431 Stn Prov Govt...`
across the page, and the part of it lying inside any one rule - `9V3 Victoria
BC V8W 3E6`, twenty-three characters - passed for a caption. The prose test
now grows the run outwards while the words keep touching and judges the
sentence. **On a scan only:** applied to the vector page as well it cost
seven real blanks for four wrong ones, because a row of captions ("City
Province Postal code") also joins up when you grow it. Two bars, measured:
eighty characters inside the blank, a hundred and twenty across it.

*Nothing is written in the margin.* Of **2,991 boxes the form authors drew,
not one** sits within fourteen points of the top or bottom of its page, while
a scan's own border produced fourteen such blanks. The margin is refused.

| the scan rung, 44 forms | before | after |
| --- | --- | --- |
| **blanks only the scan sees** | 69 | **51** |
| strict precision | 0.705 | **0.713** |
| **precision once the author's silence stops counting** | 0.900 | **0.911** |
| recall | 0.861 | 0.860 |
| vector rung (unchanged, by design) | 0.842 / 0.772 | **0.842 / 0.772** |
| PDF corpus | 1.000 / 0.987 | **1.000 / 0.988** |

**What is left is not the reader's fault.** Thirty-six of the remaining
fifty-one are instruction sentences, contact blocks and statute lines - text
a scan reads as a caption above a rule that is really a paragraph rule. The
vector rung rejects those with signals a scan does not have: the caption's
own capitalisation, the stroke weight, the exact word positions. That is a
property of scanning, and the number that shows it is the gap between the two
rungs on the same forms: **0.911 against 0.854**.

Pinned by `tests/test_ocr_channel.py::test_nothing_is_written_in_the_margin`,
which degrades page one of `corpus/pdf/gst66-fill.pdf` and requires the
margin to stay empty, and by the scanned half of
`tests/test_flat_channel.py::test_a_line_under_a_note_is_not_a_blank_but_a_leader_line_is`.
296 tests.

### 10.63 Seventeen short captions, read one at a time

Amendment, 2026-09-28. The last unread class of scan-only blanks. All
seventeen, and they are three things:

| | count | |
| --- | --- | --- |
| **"Yes [] No []" rows on the Halifax grants form** | **10** | a reader defect |
| a form title in capitals, a footer, a section subtitle | 5 | prose the scan cannot tell from a caption |
| "Do not use this area" on the CRA T2 | 2 | an office-use block |

**The ten are one row shape, and it was fixable.** The Halifax form asks six
questions with `Yes [] No []`, ruling a line under each choice. Its tick
boxes sit at x403-415 and x474-486; the scan rung was offering the space
*beside* each of them - x417-479 and x489-551 - as somewhere to write. The
channel already skipped a cell with a tick box INSIDE it; a cell with one
against its **left edge** is answered by ticking just as surely.

| the scan rung, 44 forms | §10.62 | now |
| --- | --- | --- |
| **blanks only the scan sees** | 51 | **43** |
| strict precision | 0.713 | **0.718** |
| **precision once the author's silence stops counting** | 0.911 | **0.916** |
| recall | 0.860 | 0.860 |
| vector rung | 0.842 / 0.772 | **0.841 / 0.772** |

**The other seven are not the reader's to fix**, and the reason is specific:
`DISSOLUTION REQUEST BUSINESS CORPORATIONS ACT, section 316` is a title in
capitals, and `Do not use this area` is an instruction - both rejected on the
vector page by the capitals test and the paragraph test, both of which need
the text laid out exactly as the form set it. OCR gives neither. Forty-three
blanks in 1,885 - **one in forty-four** - is what that costs.

Across the six increments since the scan rung got its own reference, the
artefacts have gone 69 -> 43 and its honest precision 0.900 -> **0.916**,
with recall steady at 0.860 and the vector rung untouched.

Pinned by `tests/test_ocr_channel.py::test_a_tick_box_against_the_left_edge_answers_the_row`,
against page two of `corpus/pdf/halifax-community-grants.pdf` degraded to a
300 dpi scan. 297 tests.

### 10.64 The eighty-one both rungs agreed on

Amendment, 2026-09-28. The blanks that **both** readers find and no author
ever boxed are the strongest evidence class in the project - two readers with
nothing in common, one reading vector art and one reading a degraded scan,
agreeing on a blank. Eighty-one of them, read one at a time:

| | count |
| --- | --- |
| **the BC registries' title band** - "ANNUAL REPORT" over "SOCIETIES ACT, section 73" | 22 |
| a registry contact or instruction block | 14 |
| the RC4288's printed reasons table ("Reasons / Example(s) / Supporting documents") | 11 |
| the co-op inspection checklist ("A copy of the Certificate of Incorporation.") | 8 |
| page footers, form codes and odds | 26 |

**The largest class was fixable, and the fix had to look past the caption.**
The channel recovers the form's NAME as the caption - `ANNUAL REPORT` - and
the statute line sits between that and the rule, so a test on the label alone
matched nothing (measured: no change at all). Reading the band itself finds
it: a rule under `<something> ACT, section <n>` is a title band. Nobody
writes their answer on the Act.

| | before | after |
| --- | --- | --- |
| **vector strict precision** | 0.772 | **0.776** |
| vector precision, honest denominator | 0.854 | **0.859** |
| vector recall | 0.842 | 0.841 |
| **both-rungs-agree blanks** | 81 | **69** |
| scan precision, honest denominator | 0.916 | **0.917** |
| PDF corpus | 1.000 / 0.988 | **1.000 / 0.988** |

**The other three classes are not defects, and the evidence is the agreement
itself.** The RC4288's reasons table and the co-op's checklist are ruled on
every line: on paper a person *can* write in them, and two independent
readers say so. The author boxed tick marks instead. Charging Forma for
offering a line the form drew, that both readers see, and that a person could
write on, would be measuring the form's choice of widget - which is the same
mistake §10.57 corrected on the other side.

Pinned by `tests/test_flat_channel.py::test_the_line_under_a_statute_title_is_not_a_blank`.
298 tests.

### 10.65 Two bars for prose, one per rung

Amendment, 2026-09-28. The last reader-fixable class in the eighty-one: the
registry contact block. `Telephone: 1 877 526-1526 Mailing Address: PO Box
9431 Stn Prov Govt Victoria BC V8W 9V3...` runs across the page, and only a
fragment of it lands inside any one rule - `9V3 Victoria BC V8W 3E6`, short
enough to pass for a caption. §10.62 taught the scan rung to grow the run
outwards and judge the sentence; the vector rung was left alone because an
earlier measurement said it cost more than it gained.

**Re-measured on all 50 forms, and the earlier reading was right about the
bar, not about the rung.** At 120 characters across the blank the vector
reading loses six real blanks to remove eleven wrong ones - a bad trade. At
**170** it loses none and removes four.

So there are two bars, and each is what its rung can afford:

| | bar across the blank | why |
| --- | --- | --- |
| scan | 120 characters | OCR splits the sentence and the other rejections - capitals, stroke weight, exact word positions - are not available |
| vector | 170 characters | they are, so the test only has to catch what they miss |

| | before | after |
| --- | --- | --- |
| **vector strict precision** | 0.776 | **0.777** |
| vector precision, honest denominator | 0.859 | **0.860** |
| **vector recall** | 0.841 | **0.841** - unchanged |
| PDF corpus coverage | 0.988 | **0.989** |
| scan rung | 0.860 / 0.917 | **0.860 / 0.917** |

Four wrong offers for nothing, which is the whole of what this class was
worth on the vector side.

Pinned by
`tests/test_flat_channel.py::test_the_bar_for_prose_across_a_blank_is_higher_on_a_vector_page`,
which holds both bars: a 120-character address block is prose to a scan and a
caption to the vector reading, and a 170-character one is prose to both.
299 tests.

### 10.66 What the web number was measuring

Amendment, 2026-09-29. The web rung's ungated coverage had read **0.806**
for eighteen increments. Decomposed the way the PDF rungs were, its 167
refusals are:

| | count |
| --- | --- |
| **the page hides this field by its own conditions** | **150** |
| could not reach it: on a later step | 7 |
| the page replaced the control after the form was read | 4 |
| a date or time picker | 4 |
| the page never rendered the form | 1 |
| a control that cannot be brought into view | 1 |

**Nine tenths of the shortfall is the form saying "not you".** The corpus's
bursary form opens with six tick boxes - *which bursary are you applying
for?* - and its other twenty-two fields appear only once one is ticked. The
stand-in applicant answers **no** to every tick box, because an unchecked box
is not a fact (§7), so the gates stay shut and twenty-two fields are counted
against coverage.

Verified rather than assumed, three ways: on `bc-crns-impact-grant` the page
shows 26 of 50 fields and Forma writes 25 of them; on `cbt-contact` it shows
9 and Forma writes 9; and ticking the bursary form's first box reveals
`q7_ageEligibility7` immediately, which Forma then reads.

So the harness reports both numbers now, and says which is which:

| the ungated subset, 17 forms | |
| --- | --- |
| fields found | 863 |
| written / verified | 696 / 696 |
| accuracy | **1.000** |
| coverage over every field found | 0.806 |
| fields the page hides from this applicant | 150 |
| **coverage over the fields it does show** | **0.976** |

0.806 was measuring the forms' conditions; 0.976 measures the reader. That is
the same correction §10.57 made on the PDF side and §10.60 made for the scan
rung, and it is now made on all three.

Pinned by `tests/test_web_channel.py::test_a_field_revealed_by_a_tick_becomes_fillable`
and its fixture: `examples/awkward_form.html` now hides a "details of the
licensed area" field until the box above it is ticked, which is the commonest
shape in the whole web corpus. 300 tests.

### 10.67 The seventeen the web rung refuses for its own reasons

Amendment, 2026-09-29. With the form's own conditions accounted for (§10.66),
seventeen refusals remain on the ungated web corpus. Each was taken to its
page:

| | count | verdict |
| --- | --- | --- |
| a later step the form would not advance to | 7 | **page-truth** - the replay cannot complete the widget handshake |
| a control the page replaces after the form is read | 4 | **page-truth** - a picker rebuilds its own inputs |
| a date or time picker | 4 | **page-truth** - deliberate refusal, a human chooses |
| the page never rendered the form | 1 | **page-truth** - nothing is visible in the replay |
| a control outside its own page's viewport | 1 | **does not reproduce** |

**The seven, chased to the bottom.** `grant-unitedway-fund` will not advance
because two fields are required - `q76_typeA76` and `q90_typeA90` - and both
are **hidden mirror inputs** belonging to Configurable List widgets. Forma
does read those widgets: twenty of its hundred and fifty fields live inside
five widget iframes, and it fills them. The mirrors stay empty anyway, and
the reason is not Forma: calling the widget's own `JFCustomWidget.sendData()`
directly, from inside each widget frame, **also leaves them empty**. The
parent-side runtime that receives a widget's value and writes it into the
mirror does not run in a saved replay. No filler could pass that step here;
the live page would.

**The one that does not reproduce.** The Vancouver Foundation's widget iframe
is 150 points tall and its declaration box sits **1,359 points down inside
it**. Read against the form directly, Forma ticks the box and reads back
`True`. The refusal in the sweep was a moment's timing, not a limit - so the
capability is now pinned rather than left as a footnote.

That is the whole of the web rung's non-condition refusals: **sixteen are the
page telling the truth about itself, one was not real**.

| the web corpus today | |
| --- | --- |
| forms | 29 (17 ungated) |
| accuracy | **1.000** |
| coverage over every field found | 0.806 |
| **coverage over the fields the page shows** | **0.976** |
| refusals that are the reader's own limits | **0** |

Pinned by `tests/test_web_channel.py::test_a_control_far_below_a_short_frames_viewport_can_still_be_ticked`
with `examples/deep_frame.html`. 301 tests.

**Is the web rung exhausted? No - and the gap is the corpus, not the
reading.** Twelve of its twenty-nine forms are gated (login walls,
server-driven wizards, pages whose builder never renders offline) and score
nothing at all; the 0.976 is the other seventeen. Two of the classes above -
the widget mirror and the never-rendered page - are **replay artefacts that a
live page would not have**, and the honest way to close them is a live-page
run, which is the maintainer's call and has been left open since the first web
increment.

### 10.68 The twelve that score nothing

Amendment, 2026-09-29. The web rung's headline (accuracy 1.000, coverage
0.976 over shown fields) was measured on seventeen of twenty-nine forms. The
other twelve had never been taken apart. Two things were wrong with them, one
in the reader and one in the metric.

**The metric was dropping forms it could not explain.** The ungated subset was
`r.name not in GATED and r.attempted` - so any form that attempted nothing
fell out of the denominator silently. Five did. The partition is now total
(live / gated / closed) and prints an `UNEXPLAINED` line for any form that is
neither, because a metric that hides its own exclusions is measuring itself.

**Those five are closed, not empty.** They are JotForm's shut-form notice, and
the whole page is the granting body's own sentence - *"Applications are now
closed"*, *"The application deadline has passed"*, *"Round Four submissions are
closed"*. Forma resolved each to a zero-field spec and said nothing. It now
refuses by name and quotes the page back:

```
this form is closed, not empty - the page says: 'Applications are now
closed!'. There is nothing here to fill; the granting body reopens it on
its own schedule.
```

The rule needs two independent signals in one sentence - a closure phrase
**and** a subject noun (form, application, submission, round) - and may only
fire when **nothing on the page is fillable at all**, so a closing date
printed inside a live form cannot trigger it. Measured: the seventeen live
forms still find 863 fields, exactly as before.

**Four were filed under the wrong cause.** The REDI reporting forms were
recorded as credential-gated, their 414 refusals blamed on an access code.
Probing them, the access code does not block at all - *any* string advances
the wizard. What blocks is a single required widget mirror, `q153_typeA`, and
`JFCustomWidget.sendData()` called from inside its own frame reports `sent`
while the mirror stays empty. That is the **same replay artefact** as
`grant-unitedway-fund` (§10.67).

Those four remain scored apart, because live the access code *is* checked by
the server - but the recorded reason for their 414 refusals was wrong.

| the twelve | n | cause, by probe |
| --- | --- | --- |
| closed by the granting body | 5 | page-truth; now refused by name |
| required widget mirror (`q153_typeA`) | 4 | replay artefact - the parent-side runtime does not run offline |
| a real login wall | 1 | `cbt-golden-redi` serves no form at all |
| server-driven wizard | 1 | `bcgov-vehicle-disposal`: 78 inputs, 2 ever visible |
| Cards runtime never boots | 1 | `rdck-commdev-application`: *Start Filling* clicks, no card appears |

**The dominant cause in the whole web corpus is one thing.** 421 of its
refusals - 7 on the United Way form, 414 across the four REDI forms - are the
JotForm parent-side widget runtime failing to run in a saved page. Not one of
them is the reader. All of them would go away on a live page, which remains
the maintainer's call.

| the web corpus today | |
| --- | --- |
| forms | 29 = 17 live + 7 apart + **5 closed** |
| accuracy | **1.000** |
| coverage over the fields the page shows | **0.976** |
| forms dropped without an explanation | **0** (was 5) |

Pinned by `test_a_closed_form_is_refused_by_name_not_resolved_to_nothing` and
`test_a_live_form_that_merely_mentions_a_closing_date_still_resolves`.

### 10.69 Columbia Basin Trust, first-party at last

Amendment, 2026-09-29. Every acquisition route tried before failed
(§10.52): `ourtrust.org/document-library/` 404, the grants-directory pages
404 or carry no PDF link, and the regional-district mirrors are 403 or empty.
Changing the **route** rather than the target found it: the Trust does not
publish forms from a library page, it publishes them from its
**organization-type** pages, as `sdc_download` links and direct
`wp-content/uploads` files.

That yields four first-party CBT forms. All four are **`.docx`**, which is why
a PDF-shaped search never found them, and the one CBT document that *is* a PDF
(`CBDC_EOI2018_Final.pdf`, a Request for Expressions of Interest) is nine
pages of prose with **zero** ruled blanks and zero underscore runs - not a
form at all.

So the worksheet is rendered locally - `textutil` to HTML, Chromium to PDF -
and the corpus entry says so. It is **CBT's own Application Worksheet for the
Cultural and Prescribed Fire Program**, with CBT's own wording and structure;
the pagination is mine. Labelling it a CBT PDF would be dressing it up.

| `cbt-cultural-fire-worksheet` | |
| --- | --- |
| source | ourtrust.org `sdc_download/92140` (.docx), rendered locally |
| pages | 5 |
| blanks found | **43** |
| written / verified | 18 / 18 - **accuracy 1.000** |
| coverage | 0.419 |

**All 25 refusals are one cause, and it is not the reader.** Every one reads
*"31 characters do not fit this 33pt blank even at 5.5pt"*: the synthetic
persona pushes a 31-character string into budget-grid cells 33-73pt wide, and
Forma refuses rather than truncating - the behaviour the BC well form taught
it (README defect 3). Filling the same 43 blanks with a realistic cell value
gives **43/43, nothing refused**. The 0.419 measures the persona against a
budget grid, not the channel.

What the form *does* expose is labelling: a Word budget grid with stacked
header rows produces captions like `descriptions by of Start your Date
proposed End` - words interleaved across header rows. Pages 1, 2 and 5 yield
no blanks at all, correctly: their long-answer sections are headings followed
by empty space, with no border for a blank to be.

### 10.70 Does the closure rule hold off the corpus?

The rule in §10.68 was written against five JotForm notices, so it is worth
only what it does on text it was not fitted to. Scored against sixteen
held-out strings - closure wordings from Google Forms, Typeform and
SurveyMonkey, and hard negatives - it is **8/8 and 8/8**, including
*"Is the site closed to public access? (Y/N)"* and *"Applications close on
March 1"* left correctly alone.

Its safety does not rest on that phrase list, though: it rests on the
precondition that **nothing on the page is fillable**. A live form cannot
reach the rule however it is worded. The phrase list is English-only, and
that is a real limit rather than a hidden one.

### 10.71 Captions were read by x, not by line

Amendment, 2026-09-29. The CBT budget grid (§10.69) produced captions like
`descriptions by of Start your Date proposed End`. Named to a stage:
`_anchor_for` collects caption words by vertical midpoint into a fixed band
and `_join` then ordered them **by x alone**. There was no row grouping
anywhere in caption reading. On one printed line x-order *is* reading order,
so the defect was invisible; on two - which a stacked table header guarantees
- the rows interleave.

It was never measured, so the first move was a measure, and it needs no
ground truth: a caption is scrambled iff its words come from two or more
printed lines **and** their x-order differs from reading order. Counted over
the self-twin reference (`corpus/caption_check.py`, 63 forms):

| caption reads | 10,654 |
| --- | --- |
| spanning more than one printed row | 1,087 (0.102) |
| **interleaved - read in the wrong order** | **1,019** (0.096 of all captions, **0.937 of multi-row**) |
| reordered by the fix | 993 |

Nearly **one caption in ten** was scrambled, and **94 % of every multi-row
caption**. `_join` now reads row by row, then across. The gap rule that
separates a caption from earlier prose is a property of one printed line, so
it applies within a row rather than across rows. A single-row band is
byte-identical to before, which bounds the change to exactly the defect.

**The fix exposed a second defect underneath it.** Recall fell by three boxes,
all on one form. Traced: `t2-fill`, page 7, three cells of one CRA T2
schedule row. Read correctly they share the caption they always shared -
*"dividends from non-connected corporations (amount 2J from Schedule 3)"* -
and the **banner rule** (three rules stacked inside a line and a half, all
claiming one caption) deleted all three real boxes. The scramble had been
hiding the collision by giving them three different wrong names; one of those
names, `(amount 2J C from plus Schedule amount D) 3)`, is itself interleaved.

A banner spans the **page**. A column of cells sharing a question does not, so
the rule now requires the group to span at least half the page width. The RC1
page header that the rule was written for spans nearly all of it and is
unaffected.

| against the self-twin reference | before | after |
| --- | --- | --- |
| recall | 0.841 | **0.843** (+5 real boxes) |
| precision, every extra charged | 0.777 | 0.774 |
| precision once the author's silence stops counting | 0.860 | **0.860** |

Fourteen of the nineteen extra blanks are the author's own silence, which is
why the honest precision does not move. The scan rung, which shares this code,
moves by one box: recall 0.8601 -> 0.8595, honest precision 0.9173 -> 0.9166.

Pinned by parametrised tests over interleaved bands, over single-row bands
(which must not change), over the old ordering (the fixture must reproduce the
defect), and over the T2 schedule row itself.

### 10.72 A blank's width is a constraint, said before the question

Amendment, 2026-09-29. The CBT worksheet scored coverage 0.419 with all 25
refusals reading *"31 characters do not fit this 33pt blank even at 5.5pt"*.
That number was measuring the test persona, not the channel, and the same
artefact was dragging the corpus headline. Three defects underneath it, all
real:

**1. The channel knew the width and never said so.** It refuses at write
time, after a person has already answered. `FormField.max_length` now carries
what fits between the write point and the end of the blank, estimated from an
average glyph at the 5.5pt floor (`meta["width_limit"]` marks it an estimate,
not an authored `/MaxLen`). Core already turns `max_length` into *"(at most N
characters)"* and asks rather than autofilling something too long - so the
constraint moved from after the write to before the question. CBT's budget
cells report 11-14 characters, and the form goes **0.419 -> 1.000**.

**2. The corpus metric dropped what it could not fill.** "fields found"
printed `attempted`, which EXCLUDES anything declined before writing - so a
field moving from attempted to declined quietly left the denominator with
itself. The same fault as the web harness (§10.68). Both are printed now:
**5,189 found, 5,113 attempted**.

**3. The stand-in answered carelessly, and it looked like a channel defect.**
`Synthetic._value` exempted from the fit-the-box rule any field whose NAME
contained "month", "day" or "year" - meant for an ISO date the field itself
shortens, but it caught *"Monthly or Quarterly"* and *"substantive CCPCs at
any time in the tax year"*, so a 31-character answer went into a 16-point
blank. Only an ISO-shaped value is exempt now. Seven blanks across the corpus.

| the PDF corpus | before | after |
| --- | --- | --- |
| fields found | 5,120 (mislabelled) | **5,189** |
| attempted | 5,120 | 5,120 |
| written / verified | 5,024 | **5,120 / 5,120** |
| refused at write time | 96 | **0** |
| accuracy | 1.000 | **1.000** |
| coverage over attempted | 0.981 | **1.000** |
| coverage over found | - | **0.987** |

The 69 remaining declines are all **authored** limits, not persona artefacts:
32 AcroForm `/MaxLen` combs, 19 signatures, 18 tick boxes.

### 10.73 Was anything else masked by the scramble?

The banner-rule collision (§10.71) surfaced only because the wrong caption
ordering had been hiding it behind three different wrong names. That is a
reason to ask what else the scramble concealed, so the whole corpus was read
both ways and every caption-dependent behaviour compared:

| | old ordering | row-aware |
| --- | --- | --- |
| section-divider rejections | 166 | **166** |
| fields produced | 5,512 | **5,512** |
| forms whose field count differs | - | **0** |
| duplicate-label collisions | 1,847 | 1,849 (+2) |

Nothing else is masked. The two extra collisions cost no field - the counts
are identical, so they simply take suffixed keys.

One caption-dependent consumer did move, and it was the checker rather than
the reader. Harvest mis-keying went 0 -> 2, and both were artefacts:

* `_truth()` mapped **value -> one fact**, so a value two persona facts share
  let the later key silently overwrite the earlier. Each value now carries
  every fact it could have come from. (Dropping ambiguous values instead cut
  the checkable sample from 2,519 to 930 - measuring less, not more honestly.)
* The provider filled *"Date of Event"* and *"Start Date"* with `date.today`,
  so harvest proposed `event.date` for a value belonging to `date.today`.
  A date field now gets the persona's matching date, and `event.date` is
  judged the same thing as `project.start_date` - for this persona the project
  IS the event, and keying it that way poisons nothing.

Harvest is back to **0 mis-keys of 2,520 checkable**.

### 10.74 The web rung's author-widget reference

Amendment, 2026-09-29. Every PDF number is scored against the form author's
own widgets - ground truth that does not move when the reader changes
(§10.44, `selftwin_check.py`). The web rung had nothing of the kind. Its
0.976 is a FILL figure, it says nothing at all about the twelve forms that
fill nothing, and it therefore rested on a different class of evidence from
every figure beside it.

A web form's author-declared widgets are its own DOM controls. The author
wrote `<input>`, `<select>`, `<textarea>`; that declaration survives a form
that is closed, gated or half-rendered, and it does not move when Forma's
extractor changes. `corpus/webtwin_check.py` takes a CENSUS of them with its
own DOM walk and its own rules - deliberately not Forma's extraction JS,
because scoring Forma with its own ruler proves nothing.

| the twelve the fill harness scores nothing for | |
| --- | --- |
| author-declared controls | 556 |
| Forma offered | 553 |
| matched | **553** |
| **accuracy over fields FOUND** | **0.995** |
| ... over the forms Forma actually reads | **1.000** |
| **accuracy over fields ATTEMPTED** | **1.000** |

The three not found are a **login wall's own `log`, `pwd` and `rememberme`**
on `cbt-golden-redi`. They are real controls and they are not the form Forma
was pointed at; refusing that page is correct. They are scored apart and the
figure is printed both ways, because dropping them silently is the fault this
corpus has already had to fix twice.

**Three defects in the reference itself, found before its number was
believed.** Each would have flattered the reader:

1. **It counted controls nobody can type into.** The REDI forms compute their
   project number, their total expenses and their unused balance; four
   read-only boxes per form were charged against Forma as misses. `readOnly`
   is now excluded on the same ground as `disabled` - and as a read-only
   AcroForm widget.
2. **It read a different page than the fill numbers do.** Without the fill
   harness's init step, `rdck-commdev-application` declares 37 controls; with
   it, 82. Over-offer would have hidden in that gap, so the reference now runs
   the same init.
3. **It matched on names, and names are not identities.** `forms2.gov.bc.ca`
   names **33 separate question boxes `q`**, which collapsed into one
   signature and turned 37 fields into 5 - a perfect score hiding both
   over-offer and under-offer. Every control now carries a marker attribute,
   and the two sides are matched on element identity.

Pinned by three tests, one of which deliberately blinds the reader to a
single control and asserts the reference **notices** - a check that cannot
fail measures nothing.

### 10.75 A page's chrome is not its form

Amendment, 2026-09-29. `bcgov-vehicle-disposal` declared 37 fields and let
Forma reach two, which made it the largest block of author-declared fields
the reader could see but not touch. Taken apart, almost none of it was the
form:

| controls in the saved page | 37 |
| --- | --- |
| copies of the **site search box** (`name="q"`, action `/gov/search`, **33 separate `<form>` elements**) | 33 |
| the site **feedback** form (`message`, `clientEmail`, `consent`, action `/gov/feedback`) | 3 |
| controls belonging to the form the page is FOR (action `/forms/orbeon//fr/gov-pssg/MV2704/new`) | **1** |

Forma was offering the government's site-wide search box as a form field,
thirty-three times - and §10.74's reference counted those same boxes as
**ground truth**, so a reader that offered all 33 scored a perfect 1.000
against them. Two errors in the same direction, cancelling.

**The rule: a page's own form appears once; chrome repeats.** A form action
shared by three or more distinct `<form>` elements is site furniture - a
search box in the header and again in the footer, a newsletter panel on every
column - and never the form a person opened the page for. Counted by distinct
form ELEMENTS, never by fields: one form with 136 boxes in it is a form, not
136 repeats, and counting fields here discarded every REDI page whole in the
first draft. A control in no `<form>` at all is always kept, because that is
how most modern forms are built.

**The remainder, precisely.** Of MV2704's own questions, exactly **one**
control exists in the document - a `<select>`. The rest are not hidden, they
are **absent**: Orbeon renders each step server-side in response to a posted
event, so a saved copy holds the shell and nothing else. The four remaining
controls are all invisible because that runtime never boots offline, so the
reader still reaches **0 of 4** - one belonging to MV2704, three belonging to
a different form on the same page. How many questions MV2704 would show a
live applicant cannot be known from the snapshot, and answering it needs a
live-page run, which stays the maintainer's call.

| | before | after |
| --- | --- | --- |
| bcgov fields offered | 37 | **4** |
| web reference, author-declared controls | 556 | **523** |
| accuracy over fields FOUND | 0.995 | **0.994** |
| ... over the forms Forma reads | 1.000 | **1.000** |
| accuracy over fields ATTEMPTED | 1.000 | **1.000** |

Two live forms were carrying chrome too - `cbt-contact` 16 -> 12 fields,
`vanfdn-grant-seekers` 41 -> 29. The ungated headline moves **0.806 -> 0.817**
raw, and **0.976 -> 0.971** over the fields the page shows, because four of
the values Forma used to write and verify were **a site search box and a
feedback form**. A slightly worse number for a strictly better product.

**And the reference no longer takes Forma's word for anything.** §10.74
scored the login wall apart when *Forma refused the page* - letting the
reader set its own denominator, which is the one thing an independent
reference must not do. The census now judges a wall for itself, from a
password field in the same `<form>`, and chrome for itself, from the repeat
count. The wall figure is unchanged at 3; its provenance is not.

Checked across all twelve: the wall appears on **one** page only, and for a
specific reason - `cbt-golden-redi`'s snapshot *is* the login screen, the
grant form having never been served. The others are gated by a code, a server
or a widget, and their pages are the real forms.

### 10.76 A document that contains itself

Amendment, 2026-09-29. `rdck-commdev-application` declared 82 controls and
filled none, which made it the largest gap between what the reader found and
what it could touch. It does not declare 82. It declares **41**.

The page has three frames. Frame 0 is the form. Frame 1 is named
`customFieldFrame_75` - a custom-widget iframe whose `src` resolves back to
the page itself, so the browser loads **a second complete copy of the form
inside the first**. Frame 2 is that copy's `about:blank` child. The two
frames' control name-lists are identical, element for element.

So Forma offered every question twice, and would have asked a person every
question twice and written every answer twice. The author-widget reference
(§10.74) counted the duplicates as ground truth, so the reader scored a
perfect 1.000 against a page it was reading double - the **third** time this
corpus has produced two errors in the same direction that cancel.

**The rule: a frame repeating a document it already sits inside is recursion,
not a second form.** Only an ANCESTOR match counts. Two sibling iframes
showing the same URL may really be two copies a person must fill separately;
a frame repeating its own parent cannot be.

**The decomposition, complete.**

| `rdck-commdev-application` | |
| --- | --- |
| declared by the author (after de-duplication) | **41** |
| found / offered by Forma | **41** (1.000) |
| attempted | 40 |
| declined before writing | 1 - `q31_signatureOf`, a hand signature |
| written | **0** |
| **absent from the document** | **0** |
| **present but refused** | **40** |

Every one of the 41 is in the document and every one has a zero bounding box,
because their common ancestor - the `.jotform-form` element itself - is
`display: none`. The mechanism is named and it is not the reader: **JotForm's
Cards runtime never boots offline**, so no card is ever rendered and the form
wrapper is never shown. Pressing *Start Filling* clicks and no card appears.
Refusing to type into a control nobody can see is correct; the gap is the
replay, and closing it needs a live-page run, which stays the maintainer's call.

**The reference stopped inheriting the reader's frame list.** `census()`
walked `ch._frames` - Forma's own idea of which frames exist - so the moment
the channel skipped a frame the denominator followed it. It now walks
`page.frames` and applies its own ancestor rule, the same correction already
made for login walls and for chrome.

| the web reference | before | after |
| --- | --- | --- |
| author-declared controls | 523 | **482** |
| Forma offered | 520 | 479 |
| matched | 520 | **479** |
| accuracy over fields FOUND | 0.994 | **0.994** |
| ... over the forms Forma reads | 1.000 | **1.000** |
| accuracy over fields ATTEMPTED | 1.000 | **1.000** |

Pinned by `examples/self_embed.html` - a fixture, not a corpus page, so the
correction survives a corpus change - and verified to FAIL with the rule
disabled. The chrome rule of §10.75 was checked the same way: both its
fixture tests fail without it, and its corpus assertion is separately
skip-guarded.

### 10.77 The reference audits its own independence

Amendment, 2026-09-29. Three times in two increments the author-widget
reference counted something the reader had also got wrong, and the two errors
cancelled into a perfect 1.000:

| | the reader did | the reference did |
| --- | --- | --- |
| site search box, x33 (§10.75) | offered all 33 | counted all 33 as ground truth |
| login wall (§10.74) | refused the page | scored it apart **because Forma refused** |
| self-embedded frame (§10.76) | read the form twice | walked **Forma's** frame list |

The pattern is the finding, and waiting for a fourth instance is not a
method. Every remaining path by which the reader can reach the reference's
denominator was enumerated and then **measured**, not argued:

| hazard | today |
| --- | --- |
| the denominator moves when `resolve()` runs | **0** across all twelve |
| several fields resolving to ONE element (inflates precision) | **0** |

Both are now computed on every run and printed as an `independence audit`
line that reads `clean` or `SUSPECT`, because "zero today" is not "cannot
happen" - the collapse hazard is not hypothetical, `forms2.gov.bc.ca` turned
37 fields into 5 signatures before matching moved to per-element markers, and
that is exactly what a perfect score looked like from the outside.

The audit itself is pinned by a test that **doubles a spec's fields** and
asserts the collapse is seen - a guard nobody has watched fail is not a
guard.

What remains and cannot be measured away: the census can only see controls
that exist when it runs, so a page that renders lazily is read at one moment
by both sides. That is a shared blind spot rather than a cancelling error,
and it is named here rather than left implicit.

### 10.78 Live fetching is off

Ruling, 2026-09-29, verbatim: *"no live page runs please"*.

The web rung is scored entirely against the **51 stored snapshots** in
`corpus/web/`. Nothing in a check, a scoring pass, a milestone or a refresh
may fetch a live page. `corpus/websnap.py` - the only code that touches the
network - refuses unless `FORMA_ALLOW_LIVE_FETCH=1` is set deliberately, and
that is set only after the maintainer has approved a specific acquisition, asked for
in one line naming what it is and what it unblocks. The fetched copy is then
saved into the corpus and every later run scores against the saved copy.

A page the corpus does not have is an **honest gap, reported as a gap**. It
is never silently fetched, because a corpus that can grow whenever a number
is inconvenient measures nothing. This retires the acquisition route used for
the CBT hunt (§10.69) as well: no WebFetch, no WebSearch, no curl at a
third-party site.

The rule is written into `corpus/README.md` beside the snapshot policy, where
the next session meets it before running anything.

### 10.79 The PDF reference's independence

Amendment, 2026-09-29. The web reference was wrong three times because its
denominator moved with the reader (§10.77). The PDF reference had never been
asked the question, and recall **0.843** had been quoted throughout without
it. Asked now:

**The matching is sound.** `pair()` is strictly one-to-one - a blank cannot
answer two author boxes and a box cannot be answered twice - so the collapse
that inflated the web figure is structurally impossible here. Author boxes
come from PyMuPDF's widget table directly and never from Forma's channel.

**The denominator does move, and here is exactly how much.** `selftwin_check`
keeps only pages where BOTH sides found something:

```python
pages = {b["page"] for b in boxes} & {s["page"] for s in blanks}
```

So a page Forma reads badly takes the author's boxes off the board with it.
Measured: **19 author boxes of 2,991, across four forms** - mackenzie
(11 of 82), halifax (4 of 41), nanaimo-culture (2), nanaimo-event (2).

| self-twin recall | |
| --- | --- |
| over fields **ATTEMPTED** (pages Forma read) | **0.843** |
| over fields **FOUND** (every box the author drew) | **0.838** |

Both print on every run, with an `independence audit` line that currently
reads `COUPLED: 19 author boxes dropped because Forma found nothing on their
page, 0 boxes drawn twice`. The ATTEMPTED figure is scored on a denominator
the reader helped choose; the FOUND figure is not, and 0.838 is the one to
quote.

**The scan reference is not coupled.** `scanauthor_check` bounds its
denominator by a constant - the two pages it rasterises - not by what Forma
found, so its recall 0.860 / honest precision 0.917 stand as they are.

Pinned by tests that build a PDF whose author drew the same widget twice and
assert the reference **sees** the duplication, that distinct widgets are not
called duplicates (a guard that fires on honest input is worse than no
guard), and that count the page-filter shrinkage directly on synthetic input
rather than asserting it from source text.

**Is the corpus work finished, or just out of named hazards?** Out of named
hazards. Every reference now states what its denominator depends on, and two
of the three have been caught depending on the reader - so the honest
position is that the next defect is likelier to be in a ruler than in the
reader, and the rulers are where I would keep looking.

### 10.80 The web ruler's denominator, pinned to a constant

Amendment, 2026-09-29. Two of the three references in this corpus were caught
letting the reader choose their denominator (§10.77, §10.79), so the web
ruler was pinned rather than argued about.

`corpus/webtwin_baseline.py` counts each stored snapshot's author-declared
controls in a **plain Playwright context that never constructs a WebChannel,
never runs the harness's init step and never asks Forma anything**. The
result is frozen into `webtwin-baseline.json` and committed; every later run
scores against that constant and reports any movement in **both** directions.

| the twelve gated snapshots | |
| --- | --- |
| **frozen denominator** (no reader involved) | **482** |
| Forma offered | 479 |
| matched | 479 |
| **accuracy over the FROZEN denominator** | **0.994** |
| accuracy over fields ATTEMPTED (matched/offered) | **1.000** |

Beside the figures already standing: PDF self-twin recall **0.838** over
fields found, scan rung recall **0.860**, scan honest precision **0.917**.

**Two defects found while building it, both in my own tooling.**

1. **The route handler dropped a parameter.** Playwright calls a handler with
   `(route, request)`; mine took `(route, body=…)`, so the *request* bound to
   `body`, `fulfill()` was handed an unserialisable object and every routed
   request stalled. From outside it looked exactly like a browser that would
   not start - twenty minutes at 0% CPU with no Chromium process.
2. **The first frozen constant was a flake.** It recorded 80 controls for
   `rdck-redi-reporting-2024`; every run since gives 81. The page was still
   building a control when the census ran, and **a single transient sample
   had become the "constant"**. A number taken at a moment the page had not
   finished is not a constant, so the census now takes the count until it
   **repeats three times running** - the same settling rule the channel uses
   for widget frames. Two consecutive freezes now produce byte-identical
   files.

That second one is worth stating plainly: pinning a denominator to a constant
is only an improvement if the constant is reproducible. Freezing a flake
would have been *worse* than not freezing at all, because it would have
looked authoritative.

**The audit runs in both directions.** It flags shrinkage *and* growth, and
briefly read `SUSPECT: growth 1` on the flake before the settling rule landed
- which is how the flake was found. A one-directional audit is half an audit.

Pinned by tests that check shrinkage detection on synthetic input (including
a whole form vanishing, and growth correctly *not* counted as shrinkage),
that the committed constant is present and well-formed, and - by parsing the
module rather than grepping its prose - that the baseline imports nothing
from `forma.channels` and calls neither `WebChannel` nor `_finish_init`.

### 10.81 Where else could a transient look authoritative forever?

Amendment, 2026-09-29. The web ruler's first frozen constant was a flake
(§10.80) and nothing would have challenged it. Before freezing anything else,
the question was asked of the whole repo: **where else is a number sampled
once and then trusted?**

| candidate | verdict |
| --- | --- |
| `corpus/*-results.json` (14 files) | **outputs**, re-derived every run - not read back as truth |
| `corpus/webtwin-baseline.json` | the one committed *reference*; now settled (§10.80) |
| `corpus/history.jsonl` | an append-only log, never read as ground truth |
| hardcoded counts in browser tests (`== 41`, `== 3`) | browser-derived **constants baked into assertions** - the same shape |
| `PAGES = 2`, `_MIN_FONT`, rule thresholds | authored constants, not samples |

So the browser-derived assertions were the real exposure, and the honest way
to settle them is a measurement rather than an argument: **every one of the
29 stored web snapshots was resolved three times** and the field count
compared.

    forms whose field count is NOT stable over 3 runs: 0

All 29 stable, `rdck-redi-reporting-2024` included at 81 every time. So
Forma's reading is deterministic, the README's 1,325 fields is not a
transient, and the `== 41` assertion is now backed by a stability measurement
instead of a single sample. The flake was specific to a census that counted
**before the page had finished building**, which is what the settle rule
fixed - not a general instability in the reader.

### 10.82 The scan ruler's denominator, pinned

`corpus/scanauthor_baseline.py` counts the author-declared boxes for the
constant page set and freezes them into `scanauthor-baseline.json`.

| the scan reference | |
| --- | --- |
| **frozen denominator** (no reader involved) | **1,573** over 44 forms |
| **recall over the FROZEN denominator** | **0.860** |
| precision once the author's own silence stops counting | **0.917** |

Beside the others now standing on the same footing: web **0.994** over its
frozen 482, PDF self-twin **0.838** over fields found.

This rung was never *coupled* to the reader - its page set is a constant, not
whatever Forma found - so the freeze buys something different: it catches
**drift**, a corpus file changing under the reference without anyone
noticing. The audit is bidirectional (shrinkage, growth, and forms absent
from the constant) and reads `clean`.

Two details worth keeping:

- **The module imports nothing from `forma`, not even transitively.**
  `twin_check.author_boxes` would have been the obvious import, but
  `twin_check` pulls in `FlatPdfChannel` at module load - a denominator that
  loads the reader in order to count itself is not reader-independent. The
  widget read is duplicated deliberately, and a test parses the module's
  imports to keep it that way.
- **The settle rule REFUSES rather than freezing a moving number.** Reading
  an AcroForm is deterministic, so three identical reads should be immediate;
  if they ever are not, `settled()` raises rather than committing a number
  that only looked like a constant. That refusal is itself tested, with a
  count engineered never to repeat.

`PAGES` now exists in two modules, so a test asserts they have not drifted
apart - a constant anchoring the wrong page set measures nothing.

### 10.83 A stale baseline passes every audit

Amendment, 2026-09-29. Pinning a denominator to a committed constant
(§10.80, §10.82) creates a new way to be wrong: the constant stays put while
the corpus moves underneath it. Every audit keeps reading `clean`, because it
is comparing the constant with itself.

Both baselines now carry a **digest of the inputs they were derived from**,
and the suite checks constant against corpus on every run:

| check | how | cost |
| --- | --- | --- |
| scan denominator vs corpus | **recount every PDF** and compare exactly | 2.8s |
| scan corpus fingerprint | sha256 of each PDF vs the stored digest | instant |
| web denominator vs snapshots | sha256 of the twelve snapshots and their widget files | instant |

The scan side is recounted rather than fingerprinted because the count is
cheap - 70 PDFs in under three seconds - so the strongest available check is
the real one. The web side would need twelve browser launches, so it checks
the **inputs**: if a snapshot changes and the constant does not, that is
exactly the staleness worth catching.

**Proven to fail.** A drifted count, a changed PDF and a changed snapshot
were each injected in turn; all three tests failed, and passed again once
restored. A guard nobody has watched fail is not a guard - the same standard
applied to the collapse audit and the settle rule.

One test broke while landing this, and it is worth recording: the baseline
file gained a `corpus` key beside its `counts`, and
`test_the_frozen_denominator_is_committed_and_non_empty` was parsing the JSON
directly. A test that reaches past the accessor breaks on a format it has no
business knowing about; it reads through `load()` now.

### 10.84 The flat channel's rules, named and measured one at a time

Amendment, 2026-09-29. Asked whether the flat channel was accumulating hacky
rules, the honest answer was: each rule was measured against an independent
reference on the day it landed, and never again. Twenty-two decisions lived
inline in `flat.py` - a `continue` here, a `return` there - with no way to
list them, switch one off, or say which still paid for itself.

**They are now one enumerable set**, `forma.channels.flat_rules.RULES`: each
a `Rule` with a name, a stage (candidate / filter / placement / post), an
effect (add / drop / split / merge / order), the function that implements it,
and the one-line reason it exists. `flat.py` consults `on(name)` at every
decision point, and the inline predicates became named methods. An unknown
rule name is an **error**, not a default, because a typo that read as "on"
would make a rule impossible to ablate while every table reported it
measured.

**Behaviour-neutral, proven.** The exact output of `resolve()` - key, label,
kind, width limit, rect and baseline of every field - was snapshotted over
all 120 corpus documents (the 70 as published plus the 50 read as printed)
before the extraction and after it: **5,742 fields, 0 documents differing.**

**Measured on the real-form corpus, not the self-twin.** Two measurements,
both on documents exactly as their authors published them:

- *Labelled*: the three CRA forms published twice, flat and fillable -
  `rc1-e`, `t1044-e`, `t2-e` - whose fillable twins carry the CRA's own
  statement of where a person writes. **450 author boxes. That is the whole
  of the labelled real-form evidence for this channel.**
- *Footprint*: every real PDF the flat channel reads as published (20),
  unlabelled - how many blanks each rule adds or removes.

Phantoms are scored with the same discount every headline precision here
uses: a blank in a column the author boxed on another row, or on a signature
line, is the author's silence, not the reader's invention. It changed a
verdict. Scored raw, `cell-divider-cut` looked net **-20**; 29 of its 40
"phantoms" were the author's silence, and honestly scored it is net **+9**.

Every rule on: **430 / 450 real author boxes** on the labelled twins, recall
**0.956**, honest precision **0.838**; 1,135 blanks over the 20 real flat
PDFs.

| rule | stage | effect | boxes | phantoms | net | footprint | verdict |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| heavy-band | candidate | drop | +0 | -7 | +7 | -36 | PAYS |
| stroked-cell-floor | candidate | add | +51 | +20 | +31 | +113 | TRADE |
| shaded-cell | candidate | add | +6 | +0 | +6 | +143 | PAYS |
| edge-to-edge-bar | candidate | drop | +0 | +0 | +0 | -1 | SILENT |
| cell-divider-cut | candidate | split | +20 | +11 | +9 | +74 | TRADE |
| grid-column-cut | candidate | split | +0 | +0 | +0 | +6 | SILENT |
| twin-line | candidate | merge | -1 | +0 | -1 | -8 | **COSTS** |
| covered-fragment | candidate | merge | +0 | +0 | +0 | -6 | SILENT |
| underscore-blanks | candidate | add | +0 | +0 | +0 | +3 | SILENT |
| narrowest-first | filter | order | -8 | -2 | **-6** | -9 | TRADE |
| occupied | filter | drop | +0 | -10 | +10 | -116 | PAYS |
| section-divider | filter | drop | +0 | -11 | +11 | -20 | PAYS |
| paragraph-rule | filter | drop | -3 | -9 | +6 | -26 | TRADE |
| cell-top | filter | drop | +0 | -6 | +6 | -26 | PAYS |
| stop-at-next-cell | filter | order | +61 | +13 | +48 | +119 | TRADE |
| caption-fills-cell | filter | drop | +0 | +0 | +0 | -12 | SILENT |
| tick-inside-cell | filter | drop | +0 | -7 | +7 | -22 | PAYS |
| tick-at-left-edge | filter | drop | +0 | +0 | +0 | +0 | SILENT |
| margin | placement | drop | +0 | +0 | +0 | +0 | SILENT |
| same-position | placement | drop | +0 | +0 | +0 | +0 | SILENT |
| shared-paper | placement | drop | +0 | +0 | +0 | +2 | SILENT |
| banner | post | drop | -4 | +0 | -4 | -32 | **COSTS** |

**6 PAY, 5 TRADE, 2 COST, 9 are SILENT.** What that says, plainly:

- **The two biggest earners are the two least obvious.** `stop-at-next-cell`
  (+48 net) and `stroked-cell-floor` (+31) account for 112 of the 430 real
  boxes between them.
- **Three rules are net-negative on the labelled real forms**:
  `narrowest-first` (-6: it costs 8 real boxes to remove 2 phantoms),
  `banner` (-4: every phantom it removes was the author's silence anyway),
  and `twin-line` (-1). `narrowest-first`'s own comment credits it with 21
  RC1 boxes; since then `stop-at-next-cell` landed and does that job better,
  which is exactly the kind of decay this table exists to find. **None has
  been removed**: three CRA forms is thin ground to delete a rule on, and
  `banner` was written for `rc1-e`, which is one of the three.
- **Nine rules are silent on the only labelled real forms there are.** Some
  are genuinely inert on vector pages - `margin` and `same-position` move
  nothing at all, because `margin` was measured against scans and
  `_without_covered` now removes exact duplicates first. Others, including
  the `grid-column-cut` that just lifted self-twin recall by 153 boxes, act
  only on forms the three CRA twins do not resemble. **For those nine, the
  real-form accuracy claim rests on nothing labelled**, and the table says
  so rather than averaging it away.

`test_no_rule_has_regressed_on_the_real_form_corpus` re-ablates the labelled
twins on every suite run - all 23 configurations in parallel, about a minute
- and fails if any rule now accounts for fewer real boxes or more phantoms
than it did. Proven with a real injected regression, not only a synthetic
one: narrowing `stroked-cell-floor` failed the test naming the rule (+51 ->
+43), its knock-on through `stop-at-next-cell`, and the whole-set total
(430 -> 422). Improvement is not failure, and footprint drift on unlabelled
forms is reported rather than failed, because nothing can call it good or bad.

### 10.85 The corpus number was measured under a configuration nobody runs

Amendment, 2026-09-29. Three real grant forms were filled end to end through
the flat channel with the policy a user actually gets from `forma fill` and
the Hermes tool (`corpus/realforms_sweep.py`). Fill accuracy read 1.000 on
all three. It was hiding the largest failure this corpus has produced:

**a printed copy of SSHRC's institutional grant application came back with 3
of its 233 blanks filled** - zero refused, 230 "declined before writing".

The optional-question cap is a cliff, not a cap: with 60 or fewer unknown
optional fields it asks all of them; with 61 it asks **none**. It tells
questions from boilerplate by the author's REQUIRED flag - and the flat
channel cannot know required-ness at all, while not one of the 70 real PDFs
in the corpus sets the flag (§10.27). On every real PDF, then, "optional"
was the absence of information, and the cap dropped every field Forma did
not already know.

The corpus harness never saw it, because it lifts the cap - "corpus run:
attempt everything". It now has an `--as-shipped` mode, and under it the
same 70 documents told a different story:

| | coverage over fields found | declined before writing |
| --- | --- | --- |
| harness, cap lifted (the published headline) | 0.987 | 69 |
| **as shipped, before the fix** | **0.327** | **3,496** |
| as shipped, after the fix | **0.987** | 69 |

**The fix is narrow.** Only a form that marks some fields required has told
us the rest are optional. Where no field is marked required, the cap does not
act. A form that does mark fields required keeps the cap exactly as it was -
`test_huge_forms_do_not_ask_hundreds_of_optional_questions` still passes,
because its 200-field form has one required field, like the BC well form it
describes. `test_optional_cap_leaves_an_ordinary_municipal_form_askable`
already said the intent - *"it must not blank a 35-field permit where the
author marked nothing required"* - and only protected forms under sixty.

**The cost, stated plainly.** The cap existed to keep interviews usable, and
on a large form with no required flags Forma will now ask every question it
cannot answer - 230 on a first fill of the SSHRC application. On a grant
application those blanks are the job, and `--non-interactive` still leaves
unknowns blank rather than guessing. Bounding the interview some other way
(ask the first N in page order, report the rest as outstanding) is a product
decision, and is the maintainer's.

### 10.86 An instruction page is not a form page

With the cap fixed, the same SSHRC run wrote 233 values - and only **162 of
229** landed inside a box the SSHRC author drew. Looking at the filled pages
rather than the numbers: Forma had written **"S0071882" on a section rule
and "KRAS" three times into the header of *Example 1***, a worked example in
the instructions showing applicants how to enter their initials - and again
into the example's own answer row, straight after the printed sample
"A.J. Paul". Thirty-one values landed on the nine pages of instructions and
code tables the SSHRC author boxed nowhere.

Those thirty-one were **invisible to the self-twin reference**. It keeps only
pages where both sides found something, so over-offer on a page the author
left unboxed has never counted against precision. §10.79's independence
audit counted that filter's recall side (19 boxes) and missed its precision
side entirely.

Grant packages routinely bundle their guidelines with their form - both
Nanaimo grants are titled "Guidelines & Application Form" - so the question
was whether a page-level signal separates instructions from form, measured
with the author's boxes as truth (184 pages carrying blanks, 24 of them
boxed nowhere):

- **Words per blank, globally: no.** At >= 100 it would miss the page above
  (its worked-example table pulls it down to 39); at >= 60 it destroys 64
  real boxes, 27 of them on a dense CRA page whose 2,366 words are line
  captions.
- **Share of words in long lines: no.** It misses SSHRC's code tables -
  1,100+ words each, not one long line.
- **Words per blank against the document's OWN form pages: yes.** SSHRC's form
  pages run 2-8 words per blank, its instruction pages 39-409. Judged against
  the median of the document's pages carrying 10+ blanks, a ratio anywhere
  from 12 to 15 gives the same result - a plateau with cliffs either side -
  and 13 sits in the middle of it:

| | |
| --- | --- |
| phantom blanks removed | **42**, on 11 pages the author boxed nowhere |
| SSHRC instruction pages caught | **6 of 6** |
| real author boxes lost | **2** (rc1's Part A1 line 1; a `Date` on Mackenzie's declaration page) plus rc1's "for office use" box |

It is registered as the rule `instruction-page`, vector pages and text blanks
only because that is all the measurement covers, and a document with no page
dense enough to calibrate against is never touched.

**The real-form ablation gives it a less flattering verdict, and it stands as
measured: TRADE, net -1.** On the three labelled CRA twins it costs the same
two rc1 boxes and removes one phantom - those forms contain almost no
instruction pages, so they can see the rule's cost and not its benefit. The
benefit is on the real SSHRC application run end to end: 31 wrong writes gone,
0 real boxes lost, placement **0.707 -> 0.818**. Adding it also shifted four
neighbours' margins by one box each (`section-divider` PAYS -> TRADE among
them) - expected, since each figure is a rule's marginal contribution given
all the others, and a reminder that the verdicts describe the set.

| three real forms, end to end, shipped policy | written | verified | accuracy |
| --- | ---: | ---: | ---: |
| Columbia Basin Trust - cultural and prescribed fire worksheet | 43 | 43 | 1.000 |
| Government of Canada - SSHRC institutional grant (printed) | 202 | 202 | 1.000 - placement 0.818 |
| BC Government - co-op director change (**not a grant**) | 24 | 24 | 1.000 |

The corpus holds no BC Government grant application; the one BC grant
document is a programme guide the channel correctly declines as prose. That
leg of the sweep is a registry form standing in, labelled as such, until a
real one is acquired with maintainer approval.

Pinned by tests that each fail without their fix: the cap on a 233-field form
with no required flags; a fixture pairing a page of instructions and a worked
example with a form page (and proving it is this rule, not a neighbour, by
switching it off); a one-page document with nothing to calibrate against
left alone; and the printed SSHRC application offering nothing on its
instruction pages.

### 10.87 The 69 fields found and never written, one by one

Amendment, 2026-09-29. Coverage read 0.987 over the 5,186 fields the real
PDF corpus yields - so 69 were found and never written, and "accuracy 1.000"
said nothing about them, since it only counts what was written. Each was
taken individually, because a mislabelled member of a "deliberate" class is
exactly what a real miss looks like.

| | n | verdict |
| --- | ---: | --- |
| genuine signature widgets | 16 | **deliberate** - Forma never signs (`Forma._plan_field`, `matcher.looks_like_signature`) |
| Adobe Sign placeholders (`..._es_:signer:signature`) | 2 | **deliberate** - same rule |
| CRA date combs left blank | 32 | **real miss** |
| tick boxes handed a text suggestion by Forma | 18 | **real miss** |
| a checklist tick box read as a signature | 1 | **real miss** |

**Thirty-two date combs.** Every one held a valid date (`2026-09-26`) and
every one stated its own format - in its name (`DateYYYYMMDD_Comb`,
`DateMMDD_Comb`) or in its tooltip (*"Year 4 digits. Month 2 digits. Day 2
digits."*). A person writes `20260926`. Forma's date shaping only knew
patterns with separators, so the value measured ten characters against a
box of eight and was "left blank rather than clipped". It now reshapes a
whole ISO date into the order the field states - and nothing is guessed: a
bare mention of a part means nothing (*"Enter the fiscal **year**-end ...
Month 2 digits. Day 2 digits"* wants four characters of month and day), only
explicit `<part> N digits` pairs count, and their widths must add up to the
box's.

Underneath it, a second defect: **the PDF channel caps labels at 200
characters, and the CRA puts the format spec at the END of its tooltips.**
One is 227 characters and was cut at *"Date. Mo"*. Labels stay capped - they
feed questions, matching and harvest - and the whole tooltip is now kept in
the field's metadata for the parser.

**Eighteen tick boxes handed a text suggestion - by Forma.** The matcher reads
labels, not kinds: it offered the society's *name* for a box labelled "BC
Company", the *business number* for "corporation" and "charity", an *email*
for "No email", a *phone* for "No telephone", "BC" for "Financial
statements". A cooperative person taking Forma's own suggestion had it
refused at write time. There was already a rule two lines up - *"offering a
suggestion that would be silently clipped is worse than offering none"* -
and this is the same failure one step further: a suggestion the field cannot
hold at all is now withdrawn, with the reason given. Four of the eighteen
showed a plain `False` in a fresh probe; in the sequential corpus run, facts
learned from earlier forms gave them text suggestions, and they were fixed by
the same guard.

**One checklist item read as a signature.** BC's employment-standards
variance form has a box to tick if you attached *"Written signature, personal
phone number and email, for employees in support of the variance"*. The word
sent it to "Forma will not sign for you". A tick box cannot be signed.

| as shipped, 70 real PDFs | before | after |
| --- | ---: | ---: |
| fields found | 5,186 | 5,186 |
| written and verified | 5,117 | **5,168** |
| found and never written | 69 | **18 - every one a genuine signature** |
| accuracy (of written) | 1.000 | **1.000** |
| coverage over fields found | 0.987 | **0.997** |

The render audit re-read 32 more text fields from the page and found none
illegible: the combs print correctly, not merely store correctly.

**Would I stand behind 0.997?** Behind exactly what it measures - *of the
fields Forma finds, 99.7% are written and read back correctly, and every one
it leaves blank is a signature it must not make* - yes. Behind the sentence
a grant body would hear - *"Forma completes 99.7% of an application"* - no,
for three reasons that are all measured:

- **The denominator is what Forma found.** On printed and flat forms, Forma
  finds 0.951 of the author's boxes on the three labelled real twins and
  0.889 across the printed corpus. A blank it never found is absent from
  this number, not counted against it.
- **Verified is not correctly placed.** On the one form where placement can be
  scored, the printed SSHRC application, 0.818 of written values land inside
  a box the author drew; the other 36 are "written and verified" all the same.
- **The answers come from a stand-in** that replies to every question. The
  number measures Forma writing what it is given, not what a person would
  have to hand.

The honest completion figure for a printed grant application is bounded by
blank recall and placement - roughly 0.8 to 0.9 today - and that is the
number to quote at a grant body.

Pinned by `tests/test_coverage_gap.py`: fifteen tests across the three
families, each proven to fail with its own fix removed and only its own -
comb shaping (five), the full tooltip (one), the suggestion guard (one), the
tick-box signature guard (two) - and to pass restored.

### 10.88 What a scan of the saved corpus breaks

Amendment, 2026-09-29. A clean corpus is a friendly witness: 0.997 was
measured on 70 PDFs exactly as published, each read many times. With no new
document available (acquisition is the maintainer's call), the saved ones were
re-rendered the way a person actually hands a form over - printed and
scanned - and fed through the same flat/OCR path (`corpus/mutation_sweep.py`).

Two seeded variants per document - 200 dpi, +0.7 deg, noise 9, JPEG 55; and
150 dpi, -1.2 deg, noise 14, JPEG 45 - seeds from `crc32(name:variant)`, so
the same seed yields byte-identical pixels. First two pages of each, and the
clean baseline re-measured on the same cut. Offline, and tested as such.

**Two numbers, because the first one lies.** Coverage (written / found) says
how much of what the reader found was written. *Retained* says how many of the
text fields the clean read wrote were also written by the scan read **in the
same place** - paired one-to-one by position. A first draft compared counts
and called a scan that wrote 27 fields against the clean read's 24 "kept
1.12"; positions put the same case at 0.75.

| 140 scanned variants | coverage | delta | retained in place |
| --- | ---: | ---: | ---: |
| clean, whole documents (the quoted figure) | 0.997 | - | - |
| clean, same first-two-page cut | 0.997 | - | 1.000 |
| scan-200 | **0.985** | -0.012 | **0.822** |
| scan-150 | **0.990** | -0.007 | **0.770** |

**Coverage says scanning costs about one point. Retention says a scanned copy
loses 18-23% of what a clean read writes in the right place.** Both are true;
only the second describes what an applicant gets.

**Fixed, each pinned by a test that fails with only its fix removed:**

1. **The scan verifier refused legible values.** It OCR'd the raw crop - the
   value plus the printed rule under it, the scan's grey noise and nearby
   print - and Tesseract returned *nothing* for a crisp 10pt "Kootenay
   Riverside Arts Society" on a rule. Against the author's boxes, 65 such
   refusals sat on real blanks. It now reads back **only the ink it added**
   (unchanged pixels against the pristine page are whitened). Of 56 real
   values raw OCR failed, stripping rules would have rescued 5; ink-only
   rescues 55.
2. **...without letting overprints through.** Reading only our own ink would
   pass a value stamped over a caption. The first guard counted glyph-on-glyph
   collisions and did not work - two strings in one space mostly interleave;
   a value squarely over a caption scored 0.241, below what real blanks reach
   from descenders. The working one measures prior non-rule print inside the
   footprint our text occupies: real blanks never exceed 0.081, the stamped
   caption measures 0.223, and the limit is 0.12.
3. **The saved file kept ink the report said was not written.** An overlay
   cannot be un-drawn, so a value that failed verification stayed printed -
   the society's name across a section heading. The output is now rebuilt from
   the untouched document with only the marks that passed their own
   read-back; with no failures, it saves exactly as before.
4. **A bug introduced by fix 1, caught by the test for fix 3.** On failure,
   `read_field` returned the OCR text as "what the form reads" - which with
   ink-only read-back is exactly the value we wrote. Core compared, matched,
   and counted a rejected overprint as verified. It now returns what a person
   would see: "(printed over existing text on the form)", the raw read, or a
   plain statement that the page did not change.

**Still open, pinned by strict expected-failures:** one root cause, two
symptoms. BC Registries forms divide each row into cells with faint hairline
verticals, and a degraded scan loses them, so the row rule arrives uncut.

- `bc-coop-incorporation` at 200 dpi keeps **9 of 68** clean-read fields in
  place - the sweep's single biggest delta. One slot spans x28-582, captioned
  *"MAILING ADDRESS BC Canada"*, where the author drew Mailing address and
  Postal code separately; the delivery-address row below gets no slot at all.
- On `bc-soc-annual-report` and `bc-coop-dissolution`, a name box's caption
  merges with the neighbouring column's into *"NAME SIGNATURE"* and it is
  skipped as a signature - the safe outcome for a slot that may include the
  signature line.

**Weakest document class:** fillable registry forms whose cells are divided
by faint hairline rules - their rows arrive uncut on a scan. **Single biggest
delta:** `bc-coop-incorporation`, 68 -> 9 fields retained in place at 200 dpi.

The clean corpus is unchanged by all of this: 5,168 of 5,186, 0.997.

### 10.89 Faint dividers, recovered - and a diagnosis corrected

Amendment, 2026-09-29. §10.88 parked the sweep's biggest delta behind two
strict expected-failures and called them one root cause. They are fixed, and
fixing them showed the diagnosis was half wrong.

**`bc-coop-incorporation`: the scan reader could not see a faint divider at
all.** `scanprep.hairlines()` is directional: it finds a pixel darker than
the paper above and below it - a faint *horizontal* rule. Nothing looked for
one darker than the paper to its left and right. The BC Registries forms cut
each row into cells (*Mailing address | Province | Country | Postal code*)
with grey hairlines that a 200 dpi scan leaves at column contrast 55-64 over
paper at 0.3 - plainly visible, and plainly above the global threshold, so
the row arrived as one 554-point blank. The measured definition of a faint
line is the same in either direction, so `vhairlines()` is `hairlines()` on
the transposed image, and its output is used **only as divider evidence** in
`_split_at_verticals` - never to widen the ink mask, which also decides tick
boxes and text rows, and widening it there broke both before. A letter's stem
is short and does not start at the rule, so the splitter's contiguity test
still rejects it. Registered as the rule `faint-dividers` (scan only).

**`bc-soc-annual-report`: the row was already cut.** Switching `faint-dividers`
off does not break this test - the NAME | SIGNATURE divider is dark enough for
the ordinary mask. The defect was caption bleed: the name cell ends at x296,
the word *SIGNATURE* starts at x301, and the caption search allowed 8 points
of slack past a slot's right edge. Before dividers were reliable that slack
was harmless; once a scan slot's edge is a physical divider, a word starting
beyond it belongs to the next cell. On a scan, a caption must now overlap the
slot's own span; the vector path keeps its slack.

Each fix is proven by removal on its own: faint dividers off fails only the
coop test; the slack restored fails only the NAME test.

Both tests came off `xfail` and were **tightened**, not loosened: the NAME
test now also requires the signature cell to *still* be skipped - and found
that the row's third cell, *DATE SIGNED (YYYY MM DD)*, is now correctly
offered as a date - and the coop test requires Mailing address and Postal
code to land in *distinct* slots rather than merely "two or more".

| | before | after |
| --- | ---: | ---: |
| scan reference (44 forms) - recall | 0.860 | **0.913** |
| scan reference - precision / honest precision | 0.716 / 0.917 | 0.715 / 0.915 |
| sweep scan-200 - retained in place | 0.822 | **0.893** |
| sweep scan-150 - retained in place | 0.770 | **0.849** |
| `bc-coop-incorporation` @200 dpi | 9 / 68 | **52 / 68** |
| vector path over 120 documents | - | **byte-identical** |

The scan reference degrades at 300 dpi with its own seed, so its +0.053
recall is independent confirmation, and its precision barely moves - the
detector is not inventing cells. Coverage in the sweep dips slightly (0.985 ->
0.982, 0.990 -> 0.987) because more slots are found and a few do not verify;
retention is the number that describes what an applicant gets.

**Biggest single-document delta now:** `bc-com-incorporation` at 150 dpi, 22 of
40 clean-read fields kept in place (18 lost), down from `bc-coop-incorporation`'s
59.

### 10.90 The residual scan loss, taken apart

Amendment, 2026-09-29. After faint dividers were recovered (§10.89) the
sweep's largest single-document loss was `bc-com-incorporation` at 150 dpi,
22 of 40 clean-read fields kept in place. Taken apart, most of it was not a
scan loss at all.

**The metric was folding a flat-reader limit into "scan loss".** For a
fillable form, *retained* compares the scan read against the **AcroForm**
read. But a scan is read by the flat channel, and the flat channel has limits
that show on a perfect vector page too. Splitting every lost field by whether
the clean *printed* copy (vector, widgets removed) also loses it:

| | lost on the clean printed copy too (flat-reader limit) | lost only once scanned (scan degradation) |
| --- | ---: | ---: |
| scan-200 | 70 | 80 |
| scan-150 | 85 | 134 |
| `bc-com-incorporation` @150 | **11** | **7** |

Of `bc-com-incorporation`'s 18, eleven are rows such as *LAST NAME | FIRST NAME
| MIDDLE NAME* that have **no printed dividers** - one rule, three captions,
three author boxes. The flat reader offers one row-long slot even on vector,
and on the scan its ALL-CAPS three-header caption reads as a heading and
`section-divider` drops it. That is a flat-reader limit, recorded here, and not
something scanning did.

**The largest genuine scan loss is `bc-es-variance` at 150 dpi: 13 fields lost
only once scanned** (the clean printed copy finds all 23). One contiguous
block - Legal name, Trade name, the Primary / Mailing / Work-site address
rows, Telephone and Fax - bounded by **pale grey rules**. Measured on the
scan: those floors sit **9-10 grey levels below paper at 243**, under sensor
noise with a spread of 14. Pixel by pixel they are below the noise floor:
the ink mask never sees them, and `hairlines()` finds no row with even 40%
coverage at a margin of 25, or 8. Averaged along their length they stand out
plainly - every floor of that table (y255, 283, 328, 370, 413, 455 against
author boxes at 255, 284, 329, 370, 414, 456) is found once the scan is
smoothed along the row, stable across 20-30 pt windows at both 150 and
200 dpi.

**A crash found on the way, fixed.** Reading the scan reference through the
channel directly, `scanprep._isolated` indexed a box's far edge, which arrives
as an exclusive bound equal to the image width - IndexError, and
`bc-com-amalgamation`'s 265 dpi scan could not be read at all. The edges are
clamped into the image; pinned by a test that fails with the clamp removed.

**The detector, and its verdict.** `scanprep.hairlines_along` averages the
scan over 20 pt horizontally and applies the hairline test with paper
required on **both** sides; registered as `faint-rules-along` (scan only). It
was nearly thrown away, and the measurements that got it there are the
point:

| version | scan reference precision / honest | scan-only phantoms |
| --- | --- | ---: |
| before (no detector) | 0.715 / 0.915 | 64 |
| first draft - `hairlines` on a smoothed image | **0.541 / 0.764** | **357** |
| paper required on both sides | 0.601 / 0.818 | 242 |

Averaged along the row, every line of text becomes a dark band whose edge has
paper on one side, and letterhead crests became short 62-92 pt "rules" -
708 new slots on the reference. What separates a faint table floor from those
is **length**, so a rule found only this way must be long, swept over four
minimums on the reference read through the channel:

| minimum length | extra slots | author boxes gained | ~phantoms | `bc-es-variance` 150 / 200 dpi |
| ---: | ---: | ---: | ---: | ---: |
| 150 pt | +28 | +3 | 25 | 13 / 14 of 23 |
| 250 pt | +11 | +4 | 7 | 13 / 14 |
| 350 pt | +5 | +1 | 4 | 13 / 14 |
| **450 pt** | +5 | +3 | **2** | **13 / 14** |

**Kept at 450 pt, because it is the only length where the reference gains
author boxes with essentially no rise in phantoms, while the target recovers
fully (7 -> 13 at 150 dpi, 10 -> 14 at 200).** Stated limit: a pale rule
shorter than 450 pt stays invisible, and that is a real boundary of this fix,
not a claim that pale rules are solved. The scan reference at its native
300 dpi is unchanged by it (recall 0.913, precision 0.715, honest 0.915) -
there the pale rules are already visible pixel by pixel. The vector path is
byte-identical over 120 documents. Pinned by a test that fails with the rule
switched off.

**Re-measured with the detector at 450 pt** (sweep, 140 variants):

| | after §10.89 | after §10.90 |
| --- | ---: | ---: |
| clean, same first-two-page cut | 0.997 (2,381 / 2,388) | 0.997 (2,381 / 2,388) |
| scan-200 - coverage / retained in place | 0.982 / 0.893 | **0.983 / 0.895** (1,626 / 1,816) |
| scan-150 - coverage / retained in place | 0.987 / 0.849 | **0.987 / 0.852** (1,548 / 1,816) |
| `bc-es-variance` 150 / 200 dpi | 7 / 10 of 23 | **13 / 14 of 23** |

The aggregate barely moves - +4 and +6 fields - and that is the honest size of
this fix: one pale-rule table recovered on one form family. Most of what
remains is not scan degradation (see the split above).

**Biggest single-document delta now:** `bc-com-incorporation` at 150 dpi,
22 of 40 kept (18 lost) - 11 of which the flat reader loses on the clean
printed copy too (captions-only rows with no printed dividers).

Real-form ablation unchanged: 428 / 450 on the labelled twins (recall 0.951,
precision 0.781, 0.839 honest), 1,123 blanks over the 20 real flat PDFs;
`faint-rules-along` is **SILENT** there (vector forms). 25 rules: 5 PAYS,
7 TRADE, 2 COSTS, 11 SILENT.

Clean corpus as shipped, unmoved: 5,168 of 5,186 written and verified,
accuracy 1.000, coverage 0.997.

**Full suite: a named environment gap, not a pass.** The Playwright browser
cache (`~/Library/Caches/ms-playwright`) was deleted outside this session;
the suite passed with it earlier the same day. With the browser-dependent
tests deselected, **315 pass**. The other **63 fail only on the absent
Chromium**: 59 in `test_web_channel.py` and 3 in `test_session_auth.py`
cannot launch it, and `test_cli.py::test_doctor` fails on the doctor's own
`[FAIL] chromium` check. Nothing else is implicated. Restoring it is
`playwright install chromium` - a network download, which under the
no-live-fetch rule is the maintainer's to authorise. Until then the
web rung's figures in this document stand as last measured, and no web
number has been re-measured since.

### 10.91 Captions-only rows: the flat reader's largest known loss

Amendment, 2026-09-29. §10.90 found that 11 of `bc-com-incorporation`'s 18
scan losses happen on the clean printed copy too. Measured across every
fillable form in the corpus, printed (widgets removed) and read by the flat
channel with no scanning at all:

| author cells lost because ONE slot spans several boxed cells | |
| --- | ---: |
| **captions-only rows - no printed divider between the cells** | **211** |
| rows that are divided, but still arrive uncut | 50 |

The captions-only rows recur across **24 forms**: almost the whole BC
Registries family (companies, co-operatives, societies, extraprovincial
registration, name request), the CRA T2, T1044, RC1 and T2200, and both
Nanaimo grants. The shape is always the same - one printed rule, captions
such as *LAST NAME | FIRST NAME | MIDDLE NAME* printed above it, and nothing
drawn between them - while the form's author boxed each caption's cell.
Nothing on the page says where one blank ends and the next begins except the
captions themselves.

It is OPEN, pinned by a strict expected-failure on the real
`bc-com-amalgamation` row (page 3, y459) plus a guard that the row really is
read as one slot carrying all three captions - because a synthetic fixture
tried first was read as **no** blank at all (one all-caps caption on a quiet
page is taken for a heading), so it would have "failed as expected" for the
wrong reason.

This is now the single largest loss the flat reader carries, and it is a
reader limit rather than a scanning one: roughly five times the scan-only
loss on `bc-es-variance` that §10.90 fixed.

### 10.92 Captions-only rows, split where each caption begins

Amendment, 2026-09-29. §10.91 measured 211 author cells across 24 forms lost
because one printed rule carries several captions and no divider. The
captions themselves mark where each cell starts, and precisely: on
`bc-com-amalgamation` the author's cells begin at x42, 274 and 429 and the
captions at x43.2, 275.5 and 430.0, all on one line 28 pt above the rule,
separated by 114-194 pt while words within a caption sit ~2 pt apart.

`_split_at_captions` (rule `caption-split`) cuts a rule just before each later
caption cluster when every cluster sits on one line in the band the channel
already reads captions from (17-32 pt above), each is short (<= 5 words), they
are separated by more than 24 pt, the first starts within 40 pt of the rule,
and no piece is narrower than a rule can be. A piece cut this way reads its
caption strictly within its own span - otherwise the next caption, starting a
point past the cut, bleeds in through the vector path's 8 pt slack.

Two guards, each found on the labelled real forms and measured:

| guards | real twins: boxes / honest phantoms | printed corpus: matched / offered / precision |
| --- | ---: | ---: |
| none | +0 / **+3** | 2,703 / 3,537 / 0.764 |
| a yes/no answer is not a caption (`model.boolish`) | +0 / +1 | 2,704 / 3,535 / 0.765 |
| **and a bare number is a line number, not a caption** | **+0 / +0** | **2,704 / 3,534 / 0.765** |

Without them the rule cut rc1's *Yes | No* choice and T1044's amount row at
the line number *107* into phantoms. With both, it is SILENT on the three
labelled CRA twins - they have no captions-only rows for it to fix - and does
its work on the printed corpus:

| | before | after |
| --- | ---: | ---: |
| cells lost to captions-only rows | 211 | **166** (45 back) |
| cells lost in divided-but-uncut rows | 50 | **35** (15 back) |
| flat reference - matched / recall over fields found | 2,656 / 0.888 | **2,704 / 0.904** |
| flat reference - precision / honest precision | 0.768 / 0.851 | **0.765 / 0.850** |
| real twins - base | 428 / 450 | 428 / 450 |
| scan reference - recall / precision / honest | 0.913 / 0.715 / 0.915 | 0.916 / 0.713 / 0.916 |

**What still fails, and why.** Of the 166 left, **131 have no caption at a
cell's start at all** - a phone number boxed as area code and number under one
*Telephone* caption, for instance. There is nothing to cut at, so they are out
of this rule's reach by construction and are a different class. **34 have
captions 35-40 pt above the rule** in taller cells, beyond the 32 pt band.
Widening the band to 45 pt was measured and made things **worse** (2,696
matched against 2,704): the extra words broke the one-line and first-caption
tests on rows the narrower band splits correctly, and guarding the widened
band against the row above undid the divided rows on tinted CRA forms. It is
reverted; those 34 stay open. The remaining ~20 fail the cluster tests.

**An interaction the re-freeze does not hide.** With the split present,
`covered-fragment` moved from SILENT to **COSTS (-4)** on the real twins:
switching that older merge rule off would now gain four real boxes, because it
collapses fragments the split could use. A lead for the next increment.

The `bc-com-amalgamation` expected-failure is now an ordinary test, tightened
to require each slot on its own author cell with its own caption, and the old
guard is the removal proof: with `caption-split` off the row reverts to one
slot carrying all three captions.

Clean corpus as shipped: **5,208 fields found (up 22 - the split applies to
the corpus's real flat forms too), 5,190 written and verified, accuracy
1.000, coverage 0.997.** Every field the split adds on the clean corpus is
written and read back.

### 10.93 Does the caption split survive the rasteriser?

Amendment, 2026-09-29. §10.92 was measured on clean paper, but the loss was
found on scans - `bc-com-incorporation` at 150 dpi. Run through the scan
corpus as it landed, the split did **almost nothing**:

| clean-only split, on scans | cells lost to one-slot rows (off -> on) | author boxes kept (off -> on) |
| --- | ---: | ---: |
| scan-150 | 53 -> 53 | 1,360 -> 1,360 |
| scan-200 | 126 -> 123 | 1,427 -> 1,430 |

**Why: skew.** OCR words and rules arrive in page coordinates, and on a
-1.2 deg page a caption row drifts about 10 pt across its width - so the
split's "all on one line, in the caption band" test never passed, the row
kept its merged all-caps caption, and `section-divider` dropped it as a
heading. On a scan the heights are now compared in **straightened** space
(`ScanImage.from_page`), the same space the rest of the scan reader works in.
A second change - exempting cut pieces from the capitals test - was tried
and removed: with the rows split, capitals are the norm on those pages anyway,
and the test passes without it.

| after straightening | cells lost to one-slot rows | author boxes kept |
| --- | ---: | ---: |
| `bc-com-incorporation` 150 dpi | 2 -> 1 | **22 -> 32** |
| `bc-com-incorporation` 200 dpi | 0 -> 0 | **23 -> 35** |
| `bc-com-dissolution` 200 dpi | 4 -> 0 | 17 -> 21 |
| all `bc-com-*`, 150 / 200 dpi | 10 -> 9 / 8 -> 4 | 184 -> 194 / 192 -> 208 |
| **all forms, scan-150** | **53 -> 47** | **1,360 -> 1,376** |
| **all forms, scan-200** | **126 -> 76** | **1,427 -> 1,454** |

Beside the clean-corpus figure (§10.92: 211 -> 166 cells lost, 45 back), the
split now recovers 16 author boxes at 150 dpi and 27 at 200 dpi on scans,
including 10 and 12 on `bc-com-incorporation`, where the class was found.
Two forms lose ground at 150 dpi - `bc-es-talent-agency` 24 -> 22 and
`bc-es-parent-declaration` 27 -> 26. `bc-com-amalgamation` cannot be verified
on scans at all: its names rows are on page 3, and the scan corpus cuts every
form to two pages.

**What still drops on scans**, read row by row: two author boxes drawn at the
same position on `bc-com-director-change` (a reference artefact, not a missed
split); rows where only the first cell has a caption (the no-caption-per-cell
class, out of reach by construction); and rows like `bc-soc-incorp-form`'s
**PROV/STATE | COUNTRY**, where a caption does start each cell but the gap
between them is 21 pt, under the split's 24 pt minimum. That last one is not
scan-specific - the clean copy has the same 20 pt gap - and it is pinned by a
strict expected-failure with a guard that it fails for the stated reason.

**Is the captions-only class closed? No - not on clean paper and not on
scans.** On clean paper 45 of 211 cells came back and 166 remain, most of
them rows with no caption at each cell's start; on scans the split now holds
where it held on clean paper (`bc-com-incorporation` 22 -> 32 at 150 dpi),
but 47 and 76 cells are still lost to one-slot rows at 150 and 200 dpi, and
narrow cells (caption gaps under 24 pt) are missed on both.

The scan reference (44 forms, 300 dpi) under the straightened split: recall
**0.916 -> 0.926**, strict precision **0.713 -> 0.693**, honest precision
0.916 -> 0.912, scan-only blanks 64 -> 68. The recall gain costs two points
of strict precision - more pieces are offered and most of the extra fall in
columns the author boxed on another row - and 0.004 once that silence stops
counting. Stated rather than smoothed. Non-browser suite: 319 passed, 1
expected-failure (the narrow PROV/STATE row); the 63 browser tests remain
the named environment gap of §10.90.

### 10.94 The split's two regressions, the narrow row, and the residual counted

Amendment, 2026-09-29.

**The two 150 dpi regressions - cause, one line:** OCR read stray marks in the
caption band as `7" *""` and a dash, the split took each for a second caption
and cut the rule there, and the sliver overlapped the real neighbouring cell
enough for the shared-paper rule to drop it (*Apartment/suite*, *Country*,
*Middle name*). A caption now needs at least two letters; bare numbers stay in
the band so the line-number veto still sees them. **Both recovered:**
`bc-es-talent-agency` 24 -> 24 and `bc-es-parent-declaration` 27 -> 27 kept
with the split on (were 22 and 26). `_is_wordlike` alone would not do it - it
passes `7" *""`. Pinned per form; fails with the filter removed.

**The narrow row - split.** The 24 pt gap was a guess; measured across the
corpus with the author's boxes deciding which gaps separate cells:

| consecutive caption words | n | median | p1 | p5 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| within one caption | 1,935 | 2.2 pt | 1.3 | 1.5 | 8.3 |
| between two cells' captions | 933 | 107.8 pt | 11.9 | 18.7 | 300.8 |

At 24 pt the split missed 99 of the 933 between-cell gaps. From 12 to 16 pt
the within-caption false splits hold flat at 12 of 1,935 - a plateau - so the
minimum is now **14 pt**. `bc-soc-incorp-form`'s PROV/STATE | COUNTRY row
(21 pt) splits; its strict expected-failure is a plain assertion, and the old
guard is the removal proof (at 24 pt it reverts to one slot). The cost, stated:
on the labelled real twins **+0 boxes / +0 phantoms**; on the printed corpus
+1 author box for +10 blanks (precision 0.765 -> 0.763). Most of the 99 missed
gaps sit in rows that fail the split's other tests, so the aggregate barely
moves.

**Scan corpus with both fixes:** scan-150 cells lost to one-slot rows
53 -> **45**, author boxes kept 1,360 -> **1,380**; scan-200 126 -> **73**,
1,427 -> **1,454**; `bc-com-incorporation` 22 -> **33** at 150 dpi and
23 -> **35** at 200.

**The residual, counted - so "out of reach by construction" can be checked.**
For every cell still lost to a one-slot row: is there a caption (two or more
letters, 8-45 pt above) at that cell's start?

| still lost | total | no caption at the cell's start | **a caption starts the cell** |
| --- | ---: | ---: | ---: |
| clean | 201 | 135 | **66** |
| scan-150 | 45 | 22 | **23** |
| scan-200 | 73 | 49 | **24** |

The claim holds for about two-thirds of the clean residual and half the scan
residual, and is **false for the rest**: 66 clean cells have a caption at their
start and are still not split. Many sit outside the split's 17-32 pt band
(tall cells, captions set close to the rule); widening the band was measured
in §10.92 and made things worse, so they are reachable in principle, not by
this rule as it stands. "Out of reach" now means the 135 / 22 / 49, not the
whole residual.

**The ablation regression test fired, and was right to.** At 14 pt,
`cell-divider-cut`'s contribution on the labelled twins fell from +9 real
boxes to +7. The whole-set total did **not** move - 428 / 450, precision 0.781,
honest 0.839, identical to the freeze - so no real box was lost: the split now
cuts two rows that the divider cut would otherwise cut, and the older rule's
*marginal* value fell with the overlap. That is the only ground on which the
table was re-frozen. The consequence, stated: with the split present,
`cell-divider-cut` is **TRADE at net -3** on the real twins (+7 boxes, +10
honest phantoms) - a second lead beside `covered-fragment`.

Scan reference with both fixes: recall 0.926, strict precision **0.690**
(0.693 before the 14 pt gap), honest 0.911, scan-only 68. Non-browser suite:
322 passed; the 63 browser tests remain §10.90's named environment gap.

### 10.95 The reachable residual, attacked - and the metric that overstated it

Amendment, 2026-09-29.

**First, a correction to every class number in §10.91-§10.94.** The class
metric counted an author cell as "lost" whenever it lay under a slot spanning
two or more author cells - without checking whether some *other* slot had
already matched it. It had, often: `t1261`'s three name cells each have their
own slot at y380, and a full-width band 11 pt below them ("2. Foreign
address") fell inside the 12 pt matching window and was counted as swallowing
them. Recounted properly - a cell is lost only if **no slot pairs with it** -
the class is roughly half the size reported:

| cells genuinely lost to one-slot rows | clean | scan-150 | scan-200 |
| --- | ---: | ---: | ---: |
| no caption split | **102** (84 reachable / 18 no caption) | 31 (23 / 8) | 39 (23 / 16) |
| split at 14 pt (§10.94) | 50 (32 / 18) | 23 (16 / 7) | 25 (9 / 16) |
| **split + tall-cell fallback** | **40** (22 / 18) | **11** (4 / 7) | **21** (5 / 16) |

So the split recovers **62 of the 102** genuinely lost clean cells, and the
"no caption at the cell's start" share - reported as 135 - is **18**; the rest
was the artefact. §10.91's 211 and §10.94's 66 / 135 are superseded by this
table.

**The largest reachable cluster: tall cells.** Of the reachable cells the old
count flagged, the largest group by far had captions **32-45 pt above the
rule** - full-width captions-only rows in tall cells, each caption near the
lid at the same height (e.g. 39 / 39 / 39, 35 / 35 / 35). §10.92 showed that
simply widening the band made things worse, so the rule tried is a
**fallback** (`tall-caption-band`): only when the 17-32 pt band yields no
split, the 32-45 pt band is tried on its own, taking only words with no other
rule between them and this one. The refactor that made room for it was proven
neutral first (fallback off: 120 documents, 5,784 fields, none differing).

| tall-caption-band | before | after |
| --- | ---: | ---: |
| genuinely lost - clean / scan-150 / scan-200 | 50 / 23 / 25 | **40 / 11 / 21** |
| flat reference - matched / offered | 2,705 / 3,544 | **2,715 / 3,555** |
| flat reference - precision / honest | 0.763 / 0.850 | **0.764 / 0.851** |
| labelled real twins | 428 / 450 | 428 / 450 - **SILENT** (+0 / +0) |

Ten cells back on clean paper, twelve at 150 dpi, four at 200, for eleven more
blanks on the printed corpus - precision does not fall. Pinned on
`bc-coop-incorporation` page 2, y390: one slot matching 1 of the author's 3
cells becomes three slots matching 3 of 3; with the fallback off it reverts.

**What is left, counted.** 40 clean cells:

- **18 with no caption at the cell's start** - nothing to cut at; a caption
  split cannot reach them.
- **22 reachable**, scattered across eight forms (rc1 5, bc-com-director-change
  4, bc-xca-annual-report 4, five others 1-2 each). No cluster is large enough
  to justify another rule on its own. The largest sub-group is worth naming:
  **9 rows that the split logic cuts when replayed in isolation, yet whose
  cells are still lost** - so the pieces are made and then dropped downstream.
  That is the next lead. The rest fail single tests (fewer than two caption
  words in either band on 12 rows, one cluster on 3, a cluster over five words
  on 2, captions not on one line on 2).

**Two judgement calls from §10.94, recorded as such.**

1. **The ablation baseline was re-frozen to turn a red test green.** The test
   caught `cell-divider-cut` falling from +9 to +7 real boxes. I re-froze on
   the grounds that the whole-set base was unchanged (428 / 450, identical
   precision), reading the drop as overlap between two splitting rules rather
   than loss. That is an interpretation, not a measurement of which reading is
   right, and it left `cell-divider-cut` at net -3 on the real twins.
2. **Strict scan precision was traded for recall: 0.713 -> 0.690** on the scan
   reference, for recall 0.916 -> 0.926. Honest precision moved far less
   (0.916 -> 0.911), because most of the extra blanks fall in columns the
   author boxed on another row - but the strict number fell two points, and I
   chose to keep the change.

**...but not on the scan reference, and that is a third judgement call.** At
its native 300 dpi the fallback gains about one author box (recall 0.926 ->
0.927) and adds twelve scan-only blanks: strict precision **0.690 -> 0.685**,
honest **0.911 -> 0.903**. So the three references disagree - free on the
printed corpus, SILENT on the labelled real twins, a small precision cost on
the 300 dpi scans - and the sweep's 150 / 200 dpi scans recover 12 and 4
cells. I kept it on that balance. The ablation table was re-frozen to include
the new rule, on the same ground as before and only that ground: the base is
unchanged at 428 / 450 with identical precision.

### 10.96 The nine rows traced, three causes, all nine recovered

Amendment, 2026-09-30.

**§10.95's lead was wrong in its wording.** It said the nine rows' pieces
"are made and then dropped downstream". Traced one by one, only one of the
nine fits that description. The nine rows have **three separate causes, each
at a different stage**, and no single shared cause:

| rows | form, page, y | stage that loses the cell | the discarding condition |
| ---: | --- | --- | --- |
| 5 | rc1-fill p7 y318, p9 y303, p11 y336; t1044-fill p0 y327, p1 y459 | `resolve()`, the right-stretch | the author's last cell ("Postal or ZIP code", "Postal code") has a caption but **no rule of its own**; the previous rule's stretch ran under it to the margin, so the cell was never a candidate |
| 3 | bc-com-director-change p0 y447, y531; bc-soc-director-change p1 y98 | `_split_at_captions` | one caption row over a **table of rows** 18.5-21.5 pt apart: the top rule splits at the captions, but the rule under it has no caption of its own (the own-row guard sees the top rule in between), so it stays one 526 pt slot over three cells |
| 1 | bc-soc-amalgamation p1 y736 | `_is_section_divider` | two divider-cut cells captioned "PRIMARY EMAIL ADDRESS / ALTERNATE EMAIL ADDRESS" in capitals, on a page that otherwise captions in mixed case, so both were **thrown away as headings** (§10.95 filed this one at y747, the ruled band the paired slot came from) |

Three rules, one per cause, all registered in `flat_rules`:

- `caption-stops-stretch`: a stretch stops at a caption that starts past the
  rule's own end, in the 17-32 pt band and a caption's gap clear of the word
  before it. The captioned, unruled cell beyond it is offered as its own
  blank (`FlatPdfChannel._unruled_cell`).
- `stacked-row-cuts`: a rule 10-30 pt under a caption-split rule, the same
  width (±3 pt), with no word and no rule between them, takes the same cuts.
- `split-caption-not-heading`: a piece cut at its captions, or abutting
  another cell on its baseline, is a cell, so capitals over it do not make it
  a heading. It is the page-level `caps_common` test applied to one row.

**Before -> after** (three rules off -> on; every reference re-run, one at a
time):

| | before | after |
| --- | ---: | ---: |
| the nine rows | 0 / 9 recovered | **9 / 9** (0 unreachable) |
| genuinely lost, clean (§10.95 metric) | 40 (22 reachable / 18 no caption) | **23** (9 / 14) |
| genuinely lost, scan-150 / scan-200 | 11 / 21 | 11 / 21 - **no change** |
| flat reference, matched / offered | 2,715 / 3,555 | **2,761 / 3,624** |
| flat reference, recall | 0.914 | **0.930** |
| flat reference, precision strict / honest | 0.764 / 0.851 | **0.762 / 0.851** |
| labelled real twins | 428 / 450 (0.781 / 0.839) | **438 / 450** (0.782 / 0.842) |
| scan reference (300 dpi), recall | 0.927 (1,458 / 1,573) | **0.929** (1,461) |
| scan reference, precision strict / honest | 0.685 / 0.903 | **0.683 / 0.902** |
| blanks over the 20 real flat PDFs | 1,131 | 1,145 |

Seventeen clean cells come back, far more than the nine rows. The same
shapes recur elsewhere: +46 author boxes on the flat reference over 14 forms,
and **no form loses a match**. The biggest gains are rc1-fill +9,
bc-xca-registration +9, and bc-com-director-change, bc-soc-director-change and
bc-soc-amalgamation +4 each. On the twins all ten gained boxes come from
`caption-stops-stretch` (ablation: +10 boxes, +0 phantoms, PAYS). The other
two rules are SILENT there, because their rows are on the BC forms, not the
twins.

**The precision cost, named.** Strict precision on the flat reference falls
0.764 -> 0.762 and honest precision is unchanged. The phantoms concentrate on
three forms: rc66-fill (+5 blanks, +0 matched), nanaimo-culture-project-grant
(+8 blanks, +1 matched; that form's precision falls 0.914 -> 0.843) and
bc-es-complaint (+2, +0). On the 300 dpi scans the rules gain 3 author boxes
for 9 more blanks: strict 0.685 -> 0.683, honest 0.903 -> 0.902. The sweep's
150 / 200 dpi scans recover **nothing**. `_unruled_cell` measures heights in
page coordinates, not the straightened space the scan split uses, and none of
the sweep's residual cells has this shape. That is recorded, not fixed.

**Pinned.** tests/test_flat_channel.py, `_row_match`, has six row cases on
the printed copies. Each case is pinned both ways: on, every author cell on
the row is matched; off, the loss comes back (unruled cell: one fewer; stacked
row: one slot matching one cell; capitalised cells: 0 of 2). The off tests
are the removal proofs and stay in the suite.

**The ablation baseline was re-frozen, and this time on a measurement.** The
frozen-baseline test flagged `stop-at-next-cell` (+61 -> +43 real boxes) and
`cell-divider-cut` (+7 -> +6). With the three new rules switched off as well,
their marginals are **exactly +61 and +7 again**. The drop is credit shared
between overlapping rules, not a loss, and the base rose 428 -> 438. That is
the ground for re-freezing, at 30 rules: 7 PAYS, 5 TRADE, 3 COSTS, 15 SILENT.
§10.94's re-freeze rested on an interpretation; this one rests on the pairwise
measurement.

**Is the twins' SILENT for `tall-caption-band` sensitivity or absence?
Absence.** The fallback fires on **1 row of the 631 rules** across the three
twins (t1044-e p1 y648, cut into 2 pieces), and the author boxed **nothing** on
that row. The twins cannot move for this rule in either direction, so its
SILENT verdict says nothing about it. The evidence for it remains §10.95's
printed-corpus and sweep numbers.

**What is left, counted.** 23 clean cells: **14 with no caption at the cell's
start**, which no caption rule can reach, and **9 reachable**. The reachable
nine fail single caption tests (fewer than two caption words in either band,
one cluster only, or captions not on one line); none shares a downstream
cause with another.

### 10.97 The scan residual: its largest cluster is one printed row

Amendment, 2026-09-30.

**The suite, classified.** The non-browser run fails 63 tests, and all 63 are
the Chromium environment gap (§10.93). Run one at a time, each of the 62 in
test_web_channel.py and test_session_auth.py fails at browser launch with
"Executable doesn't exist". The "Sync API inside the asyncio loop" errors in
the full run come from earlier failed launches in the same process.
`test_doctor` fails because `forma doctor` exits 1 on the same missing
Chromium. One run showed 65 failures while the ablation freeze was rewriting
its baseline in parallel. The two extras did not reproduce in two reruns, and
their names were not captured.

**Largest cluster, by count: 7 of the 21 scan-200 cells, one printed row.**
Seven BC Societies forms print the same row:
"Pickup (Victoria only) / Contact Person ____ Telephone ____". It is **one
rule with both captions standing on it**. On the printed copy the captions
are 12.7 pt above the rule, and in straightened scan-200 space about 15 pt.
Either way that is under the 17-32 pt band the caption split reads.
"Telephone" starts about 200 pt of empty rule after "Contact Person". The
author boxes two cells, and the second starts just after "Telephone"
(x203-396 | x436-576). Every read offered one 527 pt slot: the printed copy
(where these cells sat in §10.96's "no caption at the cell's start" 14), the
scan-200 read (the lost Telephone cell) and the scan-150 read. The scan-150
read gave **no slot at all**, because an OCR'd tick box against the rule's
left edge refused the whole rule, so the class metric never counted it.

**The rule: `inline-caption-split`** (`_split_at_inline_captions`, measured
in straightened space on a scan). A caption standing on the rule (2-17 pt up)
cuts the rule where it starts, and names the piece after the cut, when it
starts after at least 60 pt of empty rule and leaves at least 100 pt after it.

**The first cut over-reached, measured before being kept.** With only a
30 pt tail and a 5-word limit, it gained **+10 author boxes for +130 blanks**
on the flat reference (precision 0.765 -> 0.741, honest 0.852 -> 0.824) and
cost +7 phantoms on the twins (COSTS). Three families made those phantoms:
letterhead lines ("www.bcreg.ca ... Victoria BC V8W 9V3", "COOPERATIVE
ASSOCIATION ACT"), tick-option rows ("[] Partnership [] Other"), and the
sentence half of "...of the Act. ____ Specify: ____". Four guards, one per
family: the cut caption has no digits, is not in capitals, carries no tick
box, and is at most 4 words, with 100 pt left after it. A piece whose on-rule
text ends in a full stop is not offered.

**Before -> after, the kept version** (inline split off -> on; stripped-file
jobs run one at a time):

| | before | after |
| --- | ---: | ---: |
| the 7-cell cluster, scan-200 | 0 / 7 | **7 / 7** |
| genuinely lost, scan-200 | 21 (5 reachable / 16 no caption) | **15** (6 / 9) |
| genuinely lost, scan-150 | 11 (4 / 7) | 11 (4 / 7) |
| genuinely lost, clean | 25 (9 / 16) | **13** (9 / 4) |
| sweep author boxes matched, scan-150 / scan-200 | 1,399 / 1,471 | **1,412 / 1,480** |
| flat reference, matched / offered | 2,754 / 3,602 | **2,765 / 3,625** |
| flat reference, precision strict / honest | 0.765 / 0.852 | **0.763 / 0.851** |
| scan reference (300 dpi), matched / found | 1,461 / 2,136 | **1,467 / 2,144** |
| scan reference, recall | 0.929 | **0.933** |
| scan reference, precision strict / honest | 0.684 / 0.903 | **0.684 / 0.903** |
| labelled real twins | 438 / 450 | 438 / 450 - SILENT (+0 / +0) |

On the 300 dpi scans the rule costs no precision. On the flat reference it
adds 11 author boxes for 23 blanks: strict precision -0.002, honest -0.001.
The scan-150 read gains **+13** author boxes although its class count does
not move, because those cells were on rows with no slot at all, outside the
class metric. **Two cells are lost to the rule, both named.** On t2200-fill
p2 "Telephone number" sits *inside* the author's cell (x144-234), so the cut
splits that cell, and the pieces' baseline falls outside the pairing window
(flat reference, one match). On t1044-fill p0 y236 on scan-200, the date
comb's "Year Month" captions stand on the rule and cut it (one cell).

**Pinned.** tests/test_flat_channel.py: the Telephone row on the printed copy
(2 of 2, and labelled "Telephone") and on the 200 dpi scan (2 of 2). With
`inline-caption-split` off, each falls back to 1 of 2.

**Is nanaimo's precision drop (0.914 -> 0.843, +8 blanks / +1 matched) an
over-reach or a real cell? An over-reach: 7 headings for 1 real cell, and not
by `caption-stops-stretch`,** which adds +0 on that form.
`split-caption-not-heading`'s abutting-cells clause added all 8. The budget
table's section headings ("PUBLIC FUNDING", "PRODUCTION EXPENSES", "MARKETING
AND PROMOTION", "TOTAL REVENUES", "TOTAL EXPENSES") sit over abutting cells
(x72-424 | 425-540), so the clause let them through as cells. Only one of the
eight slots, TOTAL EXPENSES at x426-539, pairs with an author box. The clause
now requires **each** abutting cell to be captioned at its own start, as
bc-soc-amalgamation's "PRIMARY EMAIL ADDRESS | ALTERNATE EMAIL ADDRESS" is. A
heading captions only the first. Pinned: "PRODUCTION EXPENSES" is not offered
(the test fails with the loose clause restored, and passes with it removed),
and bc-soc-amalgamation's pins still pass.

**That tightening has its own cost, and keeping it is a judgement call.**
Measured against §10.96's recorded run: **-7 author boxes and -22 blanks**
over six forms (nanaimo-event-revitalization -3 / -9, nanaimo-culture -1 / -8,
bc-coop-special-resolution, bc-xca-annual-report and bc-xca-registration -1 /
-1 each, bc-es-complaint 0 / -2). Precision goes 0.762 -> 0.765 and honest
0.851 -> 0.852. The loose clause was finding 7 real cells for 15 phantoms,
worse than the corpus's own ratio. A heading offered as a blank gets written
into, which is a visible error on the page, and I weighted that above the 7
cells. It is an interpretation, not a measurement.

**The ablation baseline was re-frozen at 31 rules** (8 PAYS, 5 TRADE,
3 COSTS, 15 SILENT), on the ground §10.95 used: the base is unchanged at
438 / 450 with identical precision (0.782 / 0.842). `inline-caption-split` is
SILENT on the twins, because none of the three twins prints this row.

**What is left on the scans, counted: 26 cells (15 scan-200, 11 scan-150).**
- 5, t1044-fill's totals column (x411-489 | x510-588, scan-200): OCR reads the
  dashed leader lines as text ("—_") or as one page-wide rule, so the cell's
  slot is either merged or 10 pt off its row.
- 6, comb cells 23 pt wide (bc-soc-continuation 3, bc-conversion-to-society
  2, t2-fill 1): narrower than any rule the split may cut (`_MIN_VECTOR_RULE`).
  No caption rule can reach these.
- 4, t2200-fill p1: two author rows 15 pt apart (y278 / y293) under one scan
  rule. There is one rule for two rows, and nothing to split.
- 3, bc-xca-annual-report's PROVINCE/STATE column (scan-150): the caption is
  47.6 pt up on the first row, outside both bands, and absent on the rest.
- 2, bc-soc-continuation p0 y281: the captions are garbled in OCR
  ("PROVSTAIE,", "ODED").
- 2, bc-coop-incorporation p1 y631 (scan-200): "MIDOLE NAME" / "LAST NAME" at
  18.7 / 20.8 pt. Reachable in principle, but not traced to the test that
  refuses them.
- 2, t1044-fill p0 y236 (both scans): the date comb. One of the two is the
  new loss above.
- 2, the author's own overlapping boxes (bc-coop-special-resolution x38-252
  and x42-256; bc-es-variance x58-558 and x228-558): one slot cannot pair
  with both. No rule can reach these.

### 10.98 The scan residual, second pass: three traces, one threshold measured

Amendment, 2026-09-30. Every number below comes from one five-configuration
run on the final code: current, and each new rule or the threshold changed
alone. The scan reference's `stripped()` copy now goes to its own directory.
Earlier scan-reference runs shared it with the self-twin run, which only
affects their honest figure: a torn read counted as zero silence.

**1. bc-coop-incorporation p1 y631 (scan-200): the one-line test refused
it.** The section heading "COMPLETING PARTY STATEMENT" sits 29.5 pt above the
rule, and "FIRST NAME / MIDOLE NAME / LAST NAME" 18.7 pt. Both lines fall in
the 17-32 pt band, so the band spans 10.8 pt against the 3 pt limit.
Nothing is in 32-45 pt, so the tall-band fallback cannot rescue it.

Rule `nearest-caption-line`: when both bands yield no split, retry on the line
nearest the rule, but only when the line above it is one cluster (a heading).
The first version had no heading guard. It also cut the letterhead rules
("BRITISH COLUMBIA | Cooperative Association Act", "Stn Prov Govt | Courier
Address: ... Blanshard Street"), costing 4 author boxes each on
bc-coop-special-resolution and bc-soc-address-change at 200 dpi. The guard
removed both losses: per form, nothing is lost on either sweep scan.

| nearest-caption-line | off | on |
| --- | ---: | ---: |
| the traced row (scan-200) | 1 / 3 | **3 / 3** |
| sweep matched, scan-150 / scan-200 | 1,413 / 1,481 | 1,414 / 1,483 |
| genuinely lost, scan-150 / scan-200 | 9 / 14 | 8 / 12 |
| scan reference, matched / found | 1,468 / 2,149 | 1,471 / 2,156 |
| scan reference, precision strict / honest | 0.683 / 0.903 | 0.682 / 0.904 |
| flat reference, matched / offered | 2,765 / 3,625 | 2,764 / 3,627 |
| flat reference, precision strict / honest | 0.763 / 0.851 | 0.762 / 0.850 |
| real twins | 438 / 450 | 438 / 450 (SILENT) |

The flat -1 is bc-coop-incorporation's printed copy (66 -> 65 matched, one
fewer blank). Which row it is has not been traced. The rule is kept on the
scan gains (+3 on the sweep, +3 on the scan reference). Pinned: the traced row matches 3 / 3 on, and 1 / 3 with the
rule off.

**2. The 6 comb cells and `_MIN_VECTOR_RULE`: lowered from 32 to 20 pt, they
recover 0 of 6 at a cost of 91 blanks for 8 author boxes on the flat reference
(precision 0.762 -> 0.746, honest 0.850 -> 0.845). The threshold stays at 32.**
The scan reference, the sweep's matched counts and the twins do not move at
20 pt. The reason is measured, not assumed: at all three comb rows
(bc-soc-continuation p0 y669, bc-conversion-to-society p0 y590, t2-fill p0
y179) the scan read finds no vertical divider and no caption at a cell's
start, at either threshold. With nothing to cut at, the threshold never gets
consulted.

**3. The 4 t2200-fill p1 cells: reachable by row geometry, 2 recovered, and
§10.97 described them wrongly.** They are not two author rows under one scan
rule. The table has three rows, each with its own scan rule (266.9 / 281.7 /
296.8 on scan-200). Each row has two cells, x60-141 | x144-468, which the
vector page draws as separate lines 3 pt apart, and at scan resolution that
gap is gone. Row 1 splits at its captions ("Amount | Type of expense"). Rows 2
and 3 should inherit the cut through `stacked-row-cuts`, and two scan
artefacts refused it:
- at 200 dpi, OCR reads the row's own rule ink plus the "$" as a single word
  "Bo" 416 pt wide, which trips the "nothing printed between" test;
- at 150 dpi, the first rule reads x63-455 against x62-470 below it, which
  fails the ±3 pt width test.

Rule `stacked-row-scan-tolerance` handles both. The rules need only overlap by
90% with every cut well inside. A word blocks only if it stands over the rule,
and at 25 pt per character or less. At 300 dpi the split rows then fell to the
`banner` rule, because every row carried the same OCR'd caption ("Bo") within
15 pt. Rule `stacked-not-banner`: rows that took their cuts from a caption row
are cells, not a heading band.

| | off | on |
| --- | ---: | ---: |
| t2200 table, scan-200 / scan-150 (6 cells each) | 5 / 3 | **6 / 4** |
| `stacked-row-scan-tolerance`: sweep matched 150 / 200 | 1,413 / 1,482 | 1,414 / 1,483 |
| - genuinely lost 150 / 200 | 10 / 13 | 8 / 12 |
| - scan reference matched / found | 1,470 / 2,151 | 1,471 / 2,156 |
| - scan reference strict / honest | 0.683 / 0.904 | 0.682 / 0.904 |
| - flat reference | 2,764 / 3,627 | unchanged |
| `stacked-not-banner`: scan reference matched / found | 1,468 / 2,152 | 1,471 / 2,156 |
| - scan reference strict / honest | 0.682 / 0.903 | 0.682 / 0.904 |
| - sweep and flat reference | - | unchanged |

Both rules are SILENT on the twins. The 2 cells left are row 3 at 150 dpi.
That row *is* split, but its pieces sit at baseline 282.4 against the
author's 293.3: the page drifts 5.3 pt and the slot baseline sits 6.3 pt above
its scan rule, an 11 pt offset on a 15 pt row pitch. The one-to-one pairing
inside the 12 pt window then gives each row's slots to the row above. That is
registration against the pitch, not a split, and no rule here reaches it.
Pinned: the scan-200 table at 6 / 6, and 5 / 6 with the tolerance off. At
300 dpi, rows 2-3 are offered as 4 slots, and 0 with `stacked-not-banner` off.

**The residual now: 20 cells (8 scan-150, 12 scan-200), from §10.97's 26.
Not exhausted. The next largest cluster is t1044-fill's totals column on
scan-200, 5 cells** (x411-489 | x510-588, p0 y390 / 495 / 591 / 741, p1
y57), where OCR reads the dashed leader lines as text or as one page-wide
rule. After it:
- bc-soc-continuation, 5 (3 comb, 2 garbled captions);
- bc-xca-annual-report's PROVINCE/STATE column, 3;
- bc-conversion-to-society's comb, 2;
- 1 each on t1044 (the date comb), t2-fill (comb), t2200-fill (the
  registration case above), and the two overlapping author boxes
  (bc-coop-special-resolution, bc-es-variance).

**Ablation re-frozen at 34 rules** (8 PAYS, 5 TRADE, 3 COSTS, 18 SILENT), on
§10.95's ground: the base is unchanged at 438 / 450 with identical precision
(0.782 / 0.842), and all four new rules are SILENT there.

**The suite on §10.98's frozen tree.** Run after that re-freeze, split the way
§10.97 split it (`-m "not browser"`, with test_web_channel.py and
test_session_auth.py run separately):
- **core: 347 passed, 1 failed.** The failure is `test_doctor`: `forma
  doctor` exits 1 on the missing Chromium.
- **web and session-auth: 26 passed, 62 failed.** Each of the 62 fails at
  browser launch with "Executable doesn't exist" when run on its own.

In total **373 passed, 63 failed**, and every failure is the Chromium
environment gap (§10.93). None is anything else.

### 10.99 The T1044 totals column: five cells, three causes

Amendment, 2026-09-30. The cluster §10.98 named next is t1044-fill's totals
column on the 200 dpi scan: 5 cells, x411-489 | x510-588. §10.98 guessed a
shared cause, a dashed leader read as text or as one page-wide rule. Traced
row by row, that guess is only partly right. There are three causes, and
each has its own rule:

- **p0 y591 - `rule-ink-token`.** OCR reads the amount box's own rule as a
  word, "—_—", exactly the rule's span. That token joins the dotted leader to
  its left into an 80-character "sentence", and `paragraph-rule` drops the
  rule. A token made only of dash and underscore marks is a rule read as
  text, and it no longer counts as a word.
- **p0 y390 and p1 y57 - `leader-not-divider`.** These rules sit 12-15 pt
  under "Part 2 - Amounts received" and "Part 4 - Remuneration". With the
  rule-ink token in the way, the label search reached those headings, and
  `section-divider` dropped each rule as a "Part N" divider. Each rule has a
  dotted leader running into it on its own line. OCR reads the leaders as
  "eee" or "......0000.", which the vector leader pattern does not match. A
  rule with a leader ending within 40 pt to its left is an amount box, not a
  divider.
- **p0 y495 and y741 - `double-rule-not-text`.** The totals are *double*
  underlined: two 0.5 pt lines 2 pt apart, with the page-wide rule 4 pt
  under them. The ink is plainly there, grey 0-70 in the cell columns, but
  `_looks_like_text_row` judges a run by the ink just above and below it. At
  200 dpi the two lines are 5.5 px apart, so each falls in the other's window
  and they condemn each other as text. A row the ink covers at least 90%
  across the run's span is a parallel rule, not letter bodies, and is left
  out of both windows.

**Before -> after** (all three off -> on; each rule was also measured alone):

| | before | after |
| --- | ---: | ---: |
| the 5-cell cluster (scan-200) | 0 / 5 | **5 / 5** |
| t1044-fill scan-200, matched of 56 | 46 | **54** |
| genuinely lost, scan-150 / scan-200 | 8 / 12 | 8 / **7** |
| sweep matched, scan-150 / scan-200 | 1,414 / 1,483 | **1,449 / 1,500** |
| sweep slots | 4,119 | 4,250 |
| scan reference (300 dpi), matched / found | 1,471 / 2,156 | **1,485 / 2,199** |
| scan reference, recall | 0.935 | **0.944** |
| scan reference, precision strict / honest | 0.682 / 0.904 | **0.675 / 0.903** |
| flat reference | 2,764 / 3,627, 0.762 / 0.850 | unchanged |
| real twins | 438 / 450 | 438 / 450 - all three SILENT |

Each rule alone: `double-rule-not-text` accounts for nearly all of it (scan
reference +13 matched / +42 found; sweep +35 / +12). `rule-ink-token` adds
+3 on the scan-200 sweep and nothing on the scan reference.
`leader-not-divider` adds +1 / +1 on the scan reference and +2 on the sweep,
and moves nothing on the vector pages.

**The precision cost, and keeping it is a judgement call.** Strict scan
precision falls 0.682 -> 0.675: 43 more blanks for 14 more author boxes. The
gains are t1044-fill +7, bc-soc-annual-report +5 and t1261 +2. The 29 extra
unmatched blanks spread over the bc-es-* family (+1 to +4 each), halifax (+5),
castlegar (+3), t1261 (+6) and single blanks elsewhere. Honest precision
moves only 0.904 -> 0.903, so the pairing files almost all of them as columns
the author boxed on another row - double-underlined totals the author did not
box on those forms. I kept the rule: +52 author boxes on the sweep and +14 on
the 300 dpi reference, for a strict 0.007.

**Pinned.** tests/test_flat_channel.py, `_t1044_totals`: all five cells are
offered on the scan-200 read. With each rule off, its own rows are lost again:
`rule-ink-token` y591, `leader-not-divider` y390 and p1 y57,
`double-rule-not-text` y495 and y741.

**The residual: 15 cells (8 scan-150, 7 scan-200), from §10.98's 20. Not
exhausted, but no cluster over 3 cells has a shape a rule can reach.**
- **Beyond any rule here, 9:**
  - 6 comb cells with no divider or caption to cut at (§10.98; lowering
    `_MIN_VECTOR_RULE` recovers none of them);
  - 2 overlapping author boxes;
  - 1 t2200 row lost to registration drift against a 15 pt row pitch.
- **Reachable in principle, 6:**
  - bc-xca-annual-report's PROVINCE/STATE column (scan-150), **3 cells - the
    next largest cluster**, with its caption 47.6 pt up, outside both bands,
    on the first row;
  - bc-soc-continuation's 2 garbled-OCR captions;
  - t1044-fill's date comb, 1.

**Ablation re-frozen at 37 rules** (8 PAYS, 5 TRADE, 3 COSTS, 21 SILENT) at
05:29, on §10.95's ground: the base is unchanged at 438 / 450 with identical
precision (0.782 / 0.842), and all three new rules are SILENT there.

**The suite on this frozen tree** (05:29-05:34, split as above):
- **core: 351 passed, 1 failed** (`test_doctor`, the missing Chromium);
- **web and session-auth: 26 passed, 62 failed**, and run one at a time,
  all 62 fail with "Executable doesn't exist".

In total **377 passed, 63 failed**, and every failure is the Chromium
environment gap. None is anything else.

### 10.100 The unseen-form lane, proven without a network

Amendment, 2026-09-30. The lane waiting on fetch approval
(corpus/README.md, "The unseen-form test") had never run on a document, and
its no-network guard had never refused anything. Both are now measured.

**1. The lane, end to end, on a held-out form.** The input is a copy of
halifax-community-grants.pdf (4 pages, fillable, a municipal grant body) under
a name the lane had never seen. It is a held-out *copy*: the channel's rules
were tuned on this corpus, so this proves the path, not generalisation.

    .venv/bin/python corpus/unseen_form.py <scratch>/holdout-halifax-community-grants.pdf

Exit 0, 0.4 s. The rung is flat-vector: a fillable PDF is run as its printed
copy and scored against its own widgets.
- **fields found 44 | written 44 | verified 44 | refused 0 | declined 0**
- **coverage 1.000**, beside the 0.997 baseline of the seen corpus
- **placement 30 / 39**: written text values inside a box the form's author
  drew (the other 5 are tick boxes)
- network attempts recorded: 0

What does not do quite what it says:
- "verified" is printed as `len(written)`, not counted separately. That is
  still honest, because `core._fill_one` only marks a field ok after the
  read-back agrees, so written and verified are one set. But it is not a
  second measurement. I checked independently instead: reading the saved
  output PDF, all **39 of 39** text values are at their slots.
- The docstring said subprocesses were "outside a Python-level guard". The
  negative test below shows that was a leak, not a caveat.

The held-out copy was removed from `pdf-incoming/` afterwards, which again
holds only its README.

**2. The guard, tested negatively.** Every target was a listener opened on
127.0.0.1, so a leak is proven by the listener *receiving* it, and nothing
could leave the machine even if the guard failed.

| route | original guard | with audit hook |
| --- | --- | --- |
| `socket.create_connection` | refused | refused |
| `socket.socket().connect` / `connect_ex` | refused | refused |
| `urllib.request.urlopen` | refused | refused |
| UDP `sendto` | refused | refused |
| `socket.getaddrinfo` | refused | refused |
| UDP `sendmsg` | **LEAKED - listener received it** | refused |
| C-level `_socket.socket().connect` | **LEAKED - listener received it** | refused |
| child process opening a connection | **LEAKED - listener received it** | refused |
| `socket.gethostbyname_ex` / `gethostbyaddr` | **not refused** (a real name would send a DNS query) | refused |

The original guard refused and recorded all six calls it patched, and had
three real leaks plus an unguarded lookup. The fix is CPython's audit hook.
The C socket code raises `socket.connect`, `socket.sendto`,
`socket.sendmsg`, `socket.getaddrinfo`, `socket.gethostbyname`,
`socket.gethostbyaddr` and `socket.getnameinfo` as audit events whichever
layer calls it, and process creation raises `subprocess.Popen`,
`os.system`, `os.posix_spawn`, `os.exec*`, `os.spawn*` and `os.fork`. A hook
cannot be removed, so it is installed once and refuses only while a guard is
armed. The Python patches stay as a first layer. With the hook, **all ten
routes are refused and recorded, and the listener received nothing.** After
the guard exits, a local connect, a C-level connect and a subprocess all work
again, so the hook does not leak into the rest of the process. The lane still
runs clean under it (same numbers as above, 0 attempts).

**Pinned.** tests/test_unseen_lane.py adds 6 tests, 17 in the file, all
passing:
- UDP `sendmsg`, C-level connect, child process and name lookups are each
  refused, recorded, and never received;
- a plain connect is refused before it arrives;
- the guard disarms.

With the original guard restored, exactly the four gap tests fail.

**No flat rule changed**, so there is no re-freeze. When the maintainer approves the
fetch, the document goes through a path that has now run end to end, and
behind a guard that has refused something.

### 10.101 The lane on every rung it can reach, and the two it cannot

Amendment, 2026-09-30. §10.100 proved the unseen-form lane on one rung, the
flat-vector read of a fillable PDF's printed copy, which is the rung the
corpus tuned. This runs the same command on a held-out copy for every other
rung. Each copy is a corpus document under a name the lane had never seen,
so it proves the path, not generalisation. All copies were removed from
`pdf-incoming/` afterwards, and it again holds only its README.

**What the lane could not do at all, before this pass:**
- **Scanned OCR was unreachable.** Pointed at a scan, the lane stopped with
  "retry with OCR enabled (--ocr)". `unseen_form.py` accepted exactly one
  argument and had no `--ocr`, although its own docstring mentioned it.
- **Once `--ocr` existed, my own §10.100 guard blocked it.** PyMuPDF finds
  Tesseract's language data by *spawning* `tesseract --list-langs`, and the
  hardened guard refuses every spawn. The lane reported it honestly (1
  attempt, exit 3). `no_network()` itself now resolves the path *before*
  arming, for every caller. The OCR itself runs in-process, so there are
  still no spawns inside the guard. The full suite caught that the first fix
  lived only in the lane's `main()`: `test_mutation_sweep.py::
  test_the_sweep_touches_no_network` failed, because the sweep also runs OCR
  inside the guard. That was a regression my §10.100 hardening introduced.
- **AcroForm was unreachable.** The lane forced the flat channel and turned
  every fillable PDF into a printed copy. So the path a user's own fillable
  copy actually takes, its widgets, was never exercised. It now has
  `--acroform`.
- **A document with no widgets could not be scored.** "Coverage 1.000" on
  such a form only says Forma wrote what it found, not that it found the
  author's cells. `--key <fillable twin>` now scores placement against a
  separate answer key, on the pages the document has. Without one, the
  report says "NOT SCORED" instead of saying nothing.
- **Web is unreachable, and stays so.** Quarantine accepts only `.pdf`, and
  the web channel needs the Chromium that is missing (§10.93); reinstalling
  it is the maintainer's to authorise. The 51 stored web snapshots are scored by
  `web_harness.py`, not by this lane.

**Per rung, on the final code.** Every run exited 0 with **0 network
attempts**.

| rung | command (held-out copy) | found | written = verified | refused | declined | coverage | placement |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| scanned OCR, 200 dpi | `holdout-scan-bc-society-incorporation.pdf --ocr --key corpus/pdf/bc-society-incorporation.pdf` | 99 | 97 | 1 | 1 | **0.980** | 73 / 93 (74 author boxes) |
| flat-vector, non-fillable | `holdout-rc1-e.pdf --key corpus/pdf/rc1-fill.pdf` | 382 | 382 | 0 | 0 | 1.000 | 159 / 246 (163 author boxes) |
| AcroForm | `holdout-sshrc-institutional-grant.pdf --acroform` | 166 | 166 | 0 | 0 | 1.000 | by construction (the form's own widgets) |
| flat-vector, printed copy (§10.100) | `holdout-halifax-community-grants.pdf` | 44 | 44 | 0 | 0 | 1.000 | 30 / 39 |

All paths are under the session scratch directory. The coverage baseline is
0.997, measured on the SEEN corpus.

**What each rung's numbers do and do not mean:**
- **"verified" is still `len(written)` on every rung.** It is honest, because
  `core._fill_one` marks a field ok only after its read-back agrees. On the
  scan that read-back is OCR of the ink region; on AcroForm it is the widget
  value. But it is not a second count, so each rung was checked
  independently against the saved file:
  - scan: **93 / 93** text values are at their slots, and the one refused
    field left no ink;
  - flat: **246 / 246**;
  - AcroForm: **166 / 166** widget values match.
- **Coverage near 1.000 is not accuracy.** It is written over found. The
  accuracy numbers are the placement column, and they are far lower: scan
  73 / 93 (0.785), rc1-e 159 / 246 (0.646).
- **The scan rung's one refusal is a real phantom.** A slot built on the
  "BRITISH COLUMBIA" letterhead rule was labelled "columbia". Forma wrote
  "KRAS" into it, OCR read back "nothing legible", and the verifier refused
  it. The refusal worked, but the slot should not exist. This is the scan
  letterhead class of §10.98, left as found.
- **AcroForm: 171 widgets and 166 fields is not a gap.** Three fields own
  several widgets (`get_institution_name` 4, `federated_affiliated` and
  `federated_affiliated_a` 2 each), and every widget name is surfaced.

**A real failure the scan rung exposed: a value written under its own rule.**
The independent check found one verified value, the society's name, drawn at
y183-197 under a slot whose floor is y184.5. OCR returned the in-cell caption
"SOCIETY'S" as a box 29 pt tall, and `_anchor_for`'s in-cell branch took that
box's bottom as the baseline. So the name went 9.4 pt *under* the rule,
across the next row's "PRIMARY EMAIL ADDRESS", and still passed read-back.

Rule `baseline-above-floor`: a value after an in-cell caption never sits
below the cell's floor. Fixing it exposed a second fault. Placed on their
rule, three side-by-side cells on bc-soc-amalgamation's 150 dpi scan, which
share one garbled OCR caption ("aMo"), fell within 15 pt of each other, and
`banner` deleted all three. `banner`'s own description says "rules
*stacked*", but it never checked stacking. Rule `banner-needs-stacking`: a
banner's rules must overlap one another.

| (both off -> both on) | before | after |
| --- | ---: | ---: |
| labelled real twins | 438 / 450 | **442 / 450** (+4 boxes, +0 phantoms) |
| twins precision strict / honest | 0.782 / 0.842 | 0.771 / 0.844 |
| flat reference, matched / offered | 2,764 / 3,627 | **2,799 / 3,685** |
| flat reference, precision strict / honest | 0.762 / 0.850 | 0.760 / 0.850 |
| scan reference (300 dpi), matched / found | 1,485 / 2,199 | **1,499 / 2,218** |
| scan reference, strict / honest | 0.675 / 0.903 | 0.676 / 0.904 |
| sweep matched, scan-150 / scan-200 | 1,449 / 1,500 | **1,457 / 1,511** |
| genuinely lost, scan-150 / scan-200 | 8 / 7 | 8 / 7 |

Each rule alone:
- **`banner-needs-stacking`** carries the twins (+4, PAYS in ablation) and
  the flat reference (+35 for +58 blanks). **`banner`'s standing "COSTS -4"
  on the twins was exactly this misfire:** it is now SILENT.
- **`baseline-above-floor`** gives +4 on the scan reference and +9 on the
  sweep, and nothing on vector pages. On the sweep it also moved 4 scan-150
  cells out, which is the banner fault above.

One measurement note: the self-twin reference's author-box count moved 2,969
-> 2,973. Its "attempted" denominator is coupled to the pages Forma reads
(its own independence audit says so). Which page the stacking rule newly
reads has not been traced. The "found" recall, which is not coupled, is the
one to quote.

**Pinned.**
- tests/test_unseen_lane.py adds 5 tests, 22 in the file: the AcroForm
  rung, scoring against a key, "NOT SCORED" without one, the scanned rung
  inside the guard with 0 attempts, and `--ocr --acroform` refused. Against
  the lane as it stood before this pass, exactly the four rung tests fail.
  With only the guard's tessdata pre-resolution removed, exactly two tests
  fail: the scanned-rung test and the mutation sweep's no-network test, both
  with the guard's refusal in their output.
- tests/test_flat_channel.py adds the society name on the 200 dpi scan (at
  or above its floor; 9 pt under it with the cap off), and the "aMo" row at
  150 dpi (3 slots; 0 with `banner-needs-stacking` off).

**Re-frozen, on a measurement.** The base rose 438 -> 442. One marginal
fell: `stroked-cell-floor` +60 -> +59 real boxes. With the two new rules
off, it is **exactly +60 again**, so that is shared credit, not a loss. 39
rules: 10 PAYS, 4 TRADE, 2 COSTS, 23 SILENT.

**The suite on this frozen tree** (ablation frozen 07:48; the guard fix
touches no flat rule, so the freeze stands), split as §10.98:
- **core: 366 passed, 1 failed** (`test_doctor`, the missing Chromium);
- **web and session-auth: 26 passed, 62 failed**, and run one at a time,
  all 62 fail with "Executable doesn't exist".

In total **392 passed, 63 failed**, every failure the Chromium gap. The one
non-Chromium failure an earlier run of this pass showed, the mutation sweep's
no-network test, is the regression named above, fixed and pinned.

**Two rungs are left, and neither can be closed from here.** Web needs the
Playwright Chromium reinstall, a network download that is the maintainer's to
authorise (§10.93). A genuinely unseen document of any rung needs explicit
approval to fetch one (corpus/README.md). The overlay, AcroForm and scanned
entries a fetched form would take have now each run end to end, behind a
guard that has refused something.

### 10.102 The browser rung closed with the installed Chrome, no download

Amendment, 2026-09-30. The last environment gap (§10.93) was 63 tests failing
with "Executable doesn't exist": bare `p.chromium.launch(headless=True)`
calls with no Playwright browser cache on disk. Restoring the cache is a
network download and requires maintainer approval. But Playwright can drive the Google
Chrome already installed here (154.0.8037.58) through its `chrome` channel,
with no cache and no network.

**What changed.** `src/forma/browser.py`, about 50 lines, has one rule. Try
the bundled Chromium *exactly as before*. Only if that fails with
"Executable doesn't exist", launch again with `channel="chrome"`. Any other
launch error is raised, not papered over. `FORMA_BROWSER_CHANNEL` overrides:
`chromium` / `bundled` forces the bundle with no fallback, and anything else
is passed as the Playwright channel.

The decision is behavioural, not a path check. Headless launches use a
separate `chromium_headless_shell` build, so "Chromium's executable exists"
does not mean "headless Chromium will launch".

Wired into the web channel (plain and persistent-profile launches), the
doctor and `webtwin_baseline.py`. The doctor now reports which browser ran,
e.g. `browser 154.0.8037.58 (chrome)`. `corpus/websnap.py`, the live
fetcher, is deliberately untouched.

**Numbers.**

| | last run with the bundled Chromium missing (§10.101) | system Chrome standing in |
| --- | ---: | ---: |
| test_web_channel + test_session_auth | 26 passed / 62 failed | **88 passed / 0 failed** |
| test_doctor | failed | **passed** |
| full suite (`-m "not browser"`, split) | 392 passed / 63 failed | **461 passed / 0 failed** |

Nothing is selected by `-m browser` (no test carries that mark), so every
browser test ran in both columns. **Chrome satisfied every test. No
Chrome-only difference showed up.**

**Proven, both ways.**
- With `FORMA_BROWSER_CHANNEL=chromium` forcing the bundle, exactly **63
  fail** again: 62 in the web and session files, plus `test_doctor`.
- `tests/test_browser_resolution.py`, 6 tests with a fake launcher, so the
  rules hold on any machine:
  - bundled is used unchanged when installed (no `channel` argument);
  - Chrome stands in when the bundle is missing, for persistent profiles too;
  - an unrelated launch error is raised;
  - the override names the channel;
  - forcing the bundle does not fall back.
- Live, `forma doctor` with the override set to `chromium` fails exactly as
  before, and set to `chrome` it launches.

**Not done, and why.** The web corpus figures (0.817 raw / 0.971 over shown
fields) were not re-run. `web_harness.py` replays snapshots at their real
URLs through route interception, and I have not shown that a request the
snapshot did not capture cannot reach the network. Live runs are off, so
that is a check to make before any replay, not an assumption. The Chromium
install ask stays parked with the maintainer, and nothing depends on it any more.

### 10.103 Replay isolation: there was none; now there is, and the web figures fall

Amendment, 2026-09-30. §10.102 ended on a claim it had not tested: that a
`web_harness` replay cannot reach the network for a request its snapshot did
not capture. Tested negatively, it could, and it did.

**The negative result.** I built a synthetic snapshot whose uncaptured
requests all target a listener on 127.0.0.1: stylesheet, script, image, an
image by hostname (DNS), `fetch`, iframe, `sendBeacon`, EventSource,
WebSocket and a preconnect. So a leak shows up as the listener receiving it,
and nothing could leave the machine. I ran it through the harness's own
`run_one`:

| replay shape | before | after |
| --- | --- | --- |
| `file://` snapshot | **listener received 10 requests** | 0, and 9 recorded as blocked |
| `serve_as` replay at a URL | **listener received 7 requests** | 0 |

**Cause.** The channel registered `route.fulfill` only for the URLs a
snapshot captured, and every other request went to the live network. The
browser is its own process, so no Python-level guard could ever have covered
it. The channel's comments claimed otherwise: "a replayed page that cannot
reach anyone" is the justification for `allow_submit_advance`, which lets a
replay press submit-type buttons. Without isolation, a replayed form whose
submit action was another path would have posted to the live organisation.

**The fix** is `WebChannel(offline=...)`. It is automatic for any local file
or `serve_as` replay, and never for a live URL. It has two layers, and each
covers what the other cannot:
- **Routing.** A catch-all route registered *first* aborts and records any
  non-`file:` / `data:` / `blob:` request. Playwright tries the most recently
  registered route first, so the snapshot's own routes still answer what they
  captured. A WebSocket route answers every socket locally, and service
  workers are blocked because they fetch outside routing.
- **Network stack.** Every request goes to a proxy that is not there, with
  loopback not exempted, and every hostname resolves to NOTFOUND. That
  covers preconnects, prefetches and anything routing never sees.

The first version closed the WebSocket from inside its route handler, which
deadlocks Playwright's sync API. A routed socket that never calls
`connect_to_server()` reaches no server anyway.

**Pinned.** tests/test_replay_isolation.py, 5 tests. The listener counts raw
TCP accepts, so a preconnect that never sends a request still counts.
- a `file://` snapshot, a `serve_as` replay, and the harness's `run_one`
  each leave the listener at 0;
- `offline=False` leaks (the removal proof, kept in the suite);
- a live URL is never treated as a replay.

With the pre-fix channel restored, exactly the three isolation tests fail.

**What went out live because of this, stated plainly:**
- **My own §10.102 run.** Run under isolation with a recorder, the 88 web and
  session tests attempt 29 uncaptured requests: 25 to `rdck.jotform.com`, 2
  to `www.gstatic.com`, 1 to `www2.gov.bc.ca`, and 1 to a test fixture host.
  So when I ran them against Chrome at about 08:40, those went out live,
  against the no-live-runs rule. They are static assets (scripts,
  stylesheets, images) plus one `rdck.jotform.com/events/form/…` request,
  which may have registered as a form view with RDCK's Jotform. No form data
  and no submission. Every earlier Chromium run of these tests did the same.
- **Every web-harness run before today.** The re-run below shows all 23
  forms that load at all attempting live requests, **1,008 in total**, to
  the forms' own hosts, Jotform's runtime and event endpoints, Google Fonts
  and Maps, and trackers (doubleclick, bing, adobedtm). The last such run is
  2026-09-29 12:43 in history.jsonl. Whether that came before or after the
  no-live-runs rule was set that day, the record does not say.

**The web figures, re-run behind the proof.** `.venv/bin/python
corpus/web_harness.py`: 29 forms, 5 min 42 s, every form isolated in its
own process.

| | before (live network filling snapshot gaps) | isolated |
| --- | ---: | ---: |
| accuracy of what is written | 1.000 | **1.000** |
| ungated coverage, raw (17 forms) | 0.817 | **0.600** (502 / 836) |
| coverage over the fields the page shows | 0.971 | **0.649** |
| whole corpus: found / written / refused | - | 1,314 / 505 / 809 |

**0.817 / 0.971 were not offline numbers.** They were measured with the
live internet supplying whatever the snapshots lacked, and they cannot be
reproduced from the snapshots alone. The loss is concentrated in Jotform
forms whose runtime was always served live:
- grant-scholarships-bursaries 71 -> 0 written;
- rdck-recreation-application 92 -> 0;
- rdck-extension-request 37 -> 7;
- the four rdck-redi-reporting forms 5 -> 0 each;
- vanfdn-grant-seekers 22 / 29 -> 9 / 13.

Several forms read *better* offline:
- bcgov-vehicle-disposal 0 -> 3;
- bc-crns-impact-grant 43 / 50 -> 55 / 58;
- cbt-contact 8 / 12 -> 10 / 11;
- canada-benefits-finder and formstack-contact-demo +1 and +2.

Why those read better is not yet traced. Nothing written was wrong in
either run. The per-form blocked count and hosts are now in
`web-results.json`.

**What would restore them is the maintainer's call.** Capturing the missing assets
means fetching them once. That is a fetch under the no-live-fetch rule, like
the parked unseen-form ask, and it is not asked here. Until then, **0.600 /
0.649 is the web corpus's honest offline figure**, and 0.817 / 0.971 should
not be quoted.

**Suite, after this pass** (split as §10.98): core **378 passed**, web and
session-auth **88 passed**, in total **466 passed, 0 failed**. Every web test
now runs isolated. The 88 pass offline exactly as they did with network access.

### 10.104 The scanned rung on a scan no scorer had seen

Amendment, 2026-09-30. §10.101's scanned-rung run used
`corpus/mutation/bc-society-incorporation-scan-200.pdf`. It was held out from
the lane, but the mutation sweep had scored that very file many times, so it
was not held out from the scorer. This pass uses scans no scorer has ever
been pointed at.

**The held-out documents.** Every existing scan, in the mutation sweep and
the scan reference, cuts a form's *first two pages*. So these are later
pages, never scanned:
- **halifax-community-grants p3-4** (15 author boxes);
- **mackenzie-community-grants p5-6** (57 author boxes).

The scans use settings none of those runs has used: 250 dpi, +1.5° skew,
noise σ11, JPEG q50, seed 4242. Each is image-only, with no widgets and no
text layer. Its answer key is the same two pages of the fillable original,
cut with `select()` so the widgets survive.

    .venv/bin/python corpus/unseen_form.py <scratch>/heldout/heldout-scan250-<form>-pN-M.pdf --ocr --key <scratch>/heldout/key-<form>-pN-M.pdf

| held-out scan | found | written = verified | refused | declined | coverage | placement (author boxes) | clean read of the same pages |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| halifax p3-4 | 27 | 24 | 2 | 1 | **0.889** | **10 / 22** | 15 found, 11 / 15 placed |
| mackenzie p5-6 | 79 | 72 | 7 | 0 | **0.911** | **50 / 70** | 67 found, 57 author boxes, 52 / 67 placed |

Both runs exited 0 with **0 network attempts**.

**Beside the rung's standing figure, which had to be re-measured first.** The
mutation sweep re-run today, 140 scanned variants of the seen corpus's first
two pages, gives **coverage 0.975 at 200 dpi and 0.980 at 150 dpi**, with
0.946 / 0.910 of the clean read's fields retained in place. That is up from
0.822 / 0.770 before this week's rules. The old 0.985 / 0.990 figures
predate those rules and no longer stand.

**The held-out scans read clearly worse than the seen corpus: 0.889 and
0.911 against 0.975.** That is the scanned rung's generalisation gap,
measured for the first time. By placement, the scan loses little against a
clean read of the same pages: 1 and 2 fewer author cells placed. It offers
7 and 3 more phantom slots, and the coverage drop comes from its refusals.

**What did not do what the code claims:**
- **"verified" is `len(written)` again.** It holds literally: reading the
  saved files independently, **22 / 22 and 70 / 70** verified values have
  their ink at the slot the report names. But verification proves *the ink*,
  not *the slot*. **12 of 22 and 20 of 70 verified values sit outside every
  box the author drew.** On mackenzie p6 they are written onto the budget
  table's headings ("PROPOSED BUDGET", "REVENUE", "EXPENSES") and the
  "BRITISH COLUMBIA" letterhead. OCR reads them back legibly, so they pass.
  The flat-vector rung has the same limit, only it is less often tested:
  §10.101's rc1-e placed 159 / 246.
- **The lane compared a scan against the wrong number.** It printed every
  rung's coverage beside 0.997, the *vector* read of the seen corpus. Each
  rung now prints its own standing figure: the scan rung the sweep's 0.975,
  and AcroForm "no standing figure" rather than a borrowed one.
- **The refusals did what they claim.** The 9 refusals are the overprint
  guard ("printed over existing" print, 7) and read-back mismatches (2), and
  none left ink: the saved-file check finds no refused value on the page.

**Pinned.** tests/test_unseen_lane.py regenerates the mackenzie held-out
scan inside the test from the corpus PDF and the same seed:
- the lane reads it behind the guard with 0 attempts, and every verified
  value's ink is at its slot (passing);
- no value is written onto a heading or the letterhead - a **strict
  expected failure (OPEN)**, so it flips loudly the day that is fixed.

**No flat rule changed**, so there is no re-freeze. The lane changed only
its reporting. Its 23 tests pass, plus the one expected failure.
