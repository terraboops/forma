# Real-form corpus

Public forms from the Government of Canada, the Province of BC, regional
districts and municipal / foundation grant programmes, used to stress-test
Forma against documents nobody designed for it.

**Nothing here is ever submitted anywhere.** `harness.py` fills local copies
with synthesized data for a fictional non-profit (Kootenay Riverside Arts
Society) and writes the results to `corpus/out/`. For a PDF, "submit" means
"write the filled file to disk" - no network call is made after the download.

## Running it

    .venv/bin/python corpus/harness.py            # whole corpus
    .venv/bin/python corpus/harness.py bc- t2     # only matching names

## What it measures

| number | meaning |
|---|---|
| **fields found** | slots the channel resolved |
| **written** | fields Forma actually put a value into |
| **verified** | of those, how many read back correct |
| **refused** | fields Forma declined, with a reason (too long for the box, /MaxLen, signature) |
| **accuracy** | verified / written - is what it wrote right? |
| **coverage** | written / found - how much of the form could it do? |
| **render audit** | filled copy is *baked* (appearances become page content) and the text is re-extracted from each widget's rectangle - an independent check that /V readback cannot fake |

A refusal is deliberately not scored as an error. Declining to write, and
saying why, is the behaviour the design asks for; writing the wrong thing is
not.

## Result (run 7, 2026-09-27)

    64 documents (9 correctly declined) | fields found 4649 | written 4604
    accuracy (of written) 1.000 | coverage (written/found) 0.990
    render audit: 2756 text fields re-read from the page, 325 not legible
    - every one of the 325 was already flagged by Forma's own warning
    declined before writing: 14, all of them signature fields

Fields *fell* by 87 between runs 4 and 5, which is the point: those were
dark-filled section markers being offered as tick boxes, and squares inside
combs. Fewer fields, all of them real.

Every run appends a line to `history.jsonl`, so the accuracy figure is a
series rather than an impression:

| run | documents | fields found | written | accuracy | coverage |
|---|---|---|---|---|---|
| 1 (before fixes) | 20 | 1721 | 1721 | 0.703 | - |
| 1 (after fixes) | 43 | 3123 | 2880 | 1.000 | 0.922 |
| 2 (+5 forms, /MaxLen upstream) | 48 | 3343 | 3276 | 1.000 | 0.980 |
| 3 (drawn tick boxes) | 48 | 3849 | 3782 | 1.000 | 0.983 |
| 4 (+11 documents, field height) | 59 | 4460 | 4397 | 1.000 | 0.986 |
| 5 (section markers rejected) | 59 | 4373 | 4329 | 1.000 | 0.990 |
| 7 (+5 federal forms) | 64 | 4649 | 4604 | 1.000 | 0.990 |

Run 3 found **506 more fields on the same 48 documents**: tick boxes drawn as
rectangles instead of typed as glyphs, which the vector rung had never looked
for (45 fields on the T1235 where there were 27, 81 on the T1236 where there
were 69, 314 on the RC1 where there were 167).

Coverage rose in run 2 because `/MaxLen` moved upstream: a field that holds
four characters now *asks* for four characters instead of being offered
thirty-one and refusing them at write time.

Starting point on the same corpus, before the fixes below: **accuracy 0.703**.

The remaining 67 refusals are overlay slots too narrow for the value - an
honest "this will not fit on the printed line" rather than a smear across the
next column.

## Defects the corpus found

Each one has a regression test. In order of how much accuracy it cost:

1. **`bool('Off')` is `True`** - an unchecked box reads back from pymupdf as
   the *string* `'Off'`, so every box deliberately left clear was reported as
   ticked. 320 false failures, and the same confusion would have silently
   passed a form that ticked itself. (`read_field` now uses the shared
   `truthy()`.)
2. **Radio groups offered one choice out of five.** A group is one field name
   with one kid widget per choice, each owning a different on-state; reading
   only the first widget made the rest unreachable.
3. **Writing a radio turned the whole group off.** Copying the chosen state
   into every kid left the group reading `Off` - an answered question that
   looked unanswered.
4. **Clearing a radio kid with the string `"Off"` turned it ON.** pymupdf
   reads any non-empty string as "select this". Found by *rendering* the
   Halifax grants form and looking at it: all six options in a "select one"
   group were drawn ticked while /V readback said the right one was chosen.
   The off value is `False`.
5. **`/AS` written as a name with a space in it.** An appearance keyed
   `/Community#20histories` must be selected by exactly that name; pymupdf
   stores the decoded `/Community histories`, which a strict reader truncates
   at `Community` and then finds no appearance to draw.
6. **Combobox options arrive as `("BC", "British Columbia")` pairs.** Passing
   the pair through raised `TypeError`; the export value is what belongs in
   /V, the label is what a human recognises, and either should match.
7. **Shrink-to-fit silently skipped when the form's font is unmeasurable.**
   The BC Name Request sets its fields in MinionPro, `get_text_length` refuses
   it, and the exception was swallowed - so a 31-character answer sat
   perfectly in a 27pt box and printed as `Koot`. Helvetica is now used as a
   measuring proxy, and the warning says so.
8. **`/MaxLen` ignored.** GST44 splits a business number across comb boxes of
   9, 2 and 4 characters. The field dictionary happily held all 15 while the
   page printed 9 - a wrong business number on a tax form. Now refused.
9. **Overlay fill had a 36pt floor on the available width**, so a narrow
   table cell believed it had room and the answer was drawn straight across
   the next column. An overlay has no clipping box, so it now declines.
10. **The render audit is now part of the PDF channel, not just the harness.**
    `PdfChannel.render_reports` bakes a throwaway copy and re-reads each
    widget's rectangle, and `forma fill` prints what the page could not show.
    Defects 4, 7 and 8 were all invisible to /V readback.
11. **Shrink-to-fit only ever measured width.** The BC employment-standards
    variance application carries a "Carrying on business as Trade Name" field
    500 points wide and **2.2 points tall**. The value is stored perfectly,
    `/V` reads back perfectly, and the page shows `Ko`. Height is now checked
    first - and for a multiline field it is the only check that means
    anything - with a warning when a field is too short to print its value at
    any size. A font size of 0 ("auto") is no longer assumed to be 12pt.
12. **No "is this a form?" check on the overlay rung.** The 51-page BC gaming
    grants booklet yielded 60 "slots" - table borders and underlined links -
    and every one was filled with the applicant's name. Opting into overlay
    fill is not opting into writing on a brochure; `--force-flat` overrides.

## What the corpus says about the problem, not the code

- **Hybrid XFA is the norm** for Government of Canada fillable PDFs: an XFA
  packet plus real AcroForm widgets. Refusing anything with XFA in it would
  drop RC1, T2, T1044 and GST44. Only *dynamic* XFA (no widgets at all -
  T3010, T1235, T1236) is genuinely unfillable, and Forma says so.
- **Regional grant applications have largely left PDF.** Columbia Basin
  Trust, RDCK ReDi and the Kootenay community foundations all run online
  portals (JotForm, Google Forms, custom); what remains as PDF is guides and
  funded-project lists. The PDF corpus therefore leans federal and
  provincial, where the forms are still documents.
- **And what is left is often not a PDF at all.** The Trust's own ReDi
  pre-application worksheet, the nearest thing it publishes to a form, is a
  Word `.doc`. It is in the corpus converted (`cbt-redi-worksheet.pdf`,
  rendered from the `.doc` via textutil and PyMuPDF's Story) and clearly
  labelled as such: the layout is the converter's, not the Trust's. Forma
  declines it, correctly - the questions are prose and the answers go into an
  online portal. The three grant-body documents added in run 4 (`cbt-redi-
  worksheet`, `rdn-d69-recreation-grant`, `golden-redi-projects`) are all
  correct declines for the same reason: they are guides, criteria and funded-
  project lists, not forms with blanks.
- **Some hosts will not serve a robot, but they will serve a browser.**
  canada.ca stopped answering for `/content/dam/cra-arc/formspubs/` after the
  first batch: curl over HTTP/2 got `INTERNAL_ERROR`, curl over HTTP/1.1 got
  000, ranged requests, browser headers and a Referer all got 000, and
  Playwright's `APIRequestContext.get` - a real browser's network stack - got
  a 20-second timeout on all 25 URLs. What worked was navigating to the file
  as a *document*: Chromium treats it as a download, and
  `page.expect_download()` captured all five forms (T2200, RC66, GST66,
  RC4288, T1261) on the first or second try. The edge rule is about the
  request kind, not the client. vancouver.ca and rdos.bc.ca answer 403 and
  remain unfetched.

## The scan rung on real layouts (`scan_harness.py`)

The OCR rung had only ever been measured on fixtures I drew myself. This takes
real forms out of the corpus, degrades them into scans (render, tilt 0.7
degrees, add sensor noise, JPEG at quality 55) and asks how much of the form
survives, scoring by position against the vector reading of the same page.
`--dpi=` sets both the resolution the scan is captured at and the resolution
Forma reads it at; a 200 dpi scan upsampled to 300 gains nothing, so the two
only mean anything together.

    .venv/bin/python corpus/scan_harness.py --dpi=300 t1235-e t1236-e

### 200 vs 300 dpi: the hypothesis was wrong

"Small table cells are a few pixels of ink at 200 dpi and the JPEG eats them,
so raise the resolution" was the obvious next experiment. It does not work:

| dpi | vector blanks | scan blanks | matched | recall | precision | tick boxes |
|---|---|---|---|---|---|---|
| 200 | 137 | 65 | 60 | **0.438** | 0.923 | 30 -> 30 |
| 300 | 137 | 64 | 59 | **0.431** | 0.922 | 30 -> 30 |

Within noise, and if anything slightly worse. Higher resolution gives
Tesseract *more* to hallucinate along a printed rule, and the occupancy test -
deliberately conservative, because a blank that looks filled is hidden rather
than offered - then withholds the blank. **A scan of a dense government form
loses about three fifths of its blanks at any resolution**, and resolution is
not the lever.

Measured on the rule rather than on the write anchor, which is the honest
comparison: the anchor is derived from where OCR thought the caption ended, so
scoring detection with it conflates "did it find the blank" with "did it read
the caption the same way". Anchor accuracy is reported separately as drift,
and is 0.2-3.6 points median per form.

### What the experiment did find

Three defects, none of them about resolution, all now fixed and tested:

1. **The ringing filter counted distinct characters case-sensitively.** At 300
   dpi the noise along a rule comes out as `EeeEEE`, which is one letter in
   two cases - it passed the "not a single repeated character" test, hid six
   real blanks on the T1236, and would have hidden them at any resolution that
   produced that string.
2. **OCR noise was read as an in-cell caption.** `eee` sitting mid-rule became
   the caption, and the write anchor followed it **425 points along a
   571-point blank** - into the next column. The occupancy test had a
   structural noise rule; the anchor path did not. It does now, and the median
   drift on the T1236 went from 38.2 points to 2.5.
3. **Seven "tick boxes" that were never tick boxes.** The BC co-operative
   annual report labels its sections with a black square holding a white
   letter, and the vector rung offered all seven as checkboxes. The *scan*
   rung had been refusing them all along, because it checks whether the box is
   empty. A tick box is an outline - stroked, with no fill or a white one - so
   a dark-filled square is now rejected in the vector path too.

With (3) fixed the tick-box line reads **30 -> 30**: every real tick box in the
three forms survives the scan, at both resolutions.

**This harness has now found a defect in the stronger rung twice.** First the
eighteen drawn Yes/No boxes on the T1235 that the vector path walked past;
then these seven section markers it should have walked past. Both times ground
truth was the vector reading, the scan disagreed, and the scan was right. See
DESIGN 10.4.

## Coming back to a half-filled form (`resume_check.py`)

    .venv/bin/python corpus/resume_check.py

Fills part of a real application, leaves it, and comes back:

    pdf  halifax-community-grants.pdf   wrote 5 | on return answered  9,
                                        outstanding 55 | kept 5/5 |
                                        recognised True (filled 1x)
    web  grant-sctf-community.html      wrote 5 | on return answered 14,
                                        outstanding 42 | kept 5/5 |
                                        recognised True (filled 1x)

    resumed state matches what was written: 10/10

The PDF persists by itself - the written copy is reopened later, with no
scaffolding at all. No web builder in this corpus persists a half-fill in the
browser (six were tested by filling a field and reloading; none came back),
because their save-and-resume lives on their servers, so the web round trip
saves the page as it stood and reopens that. It is the same question asked of
the same markup, and it is labelled as what it is rather than counted as more
than it is.

## The web corpus (`web_harness.py`)

Every other number here is PDF. This is the web channel measured the same way,
on real public grant forms: two RDCK JotForms, the BC CRNS community impact
grant (Ninja Forms), the Town of Golden ReDi portal (Columbia Basin Trust) and
the City of Kamloops grant application.

**Nothing is submitted, and nothing is typed into a live site.** The pages are
snapshotted from the live sites and filled from the local copy - deliberately,
because typing into a live third-party form can reach the organisation that
published it (JotForm records partial entries), and the standing rule is that
nothing is ever submitted to anyone. The snapshot has the real markup, the
real field names, the real labels and the real client-side behaviour, which is
what the channel is being measured on.

### Live fetching is OFF (2026-09-29)

Her words: *"no live page runs please"*. This is a standing rule, not a
preference for one session, and it is written here so it cannot be quietly
re-enabled.

- **The 51 stored snapshots in `corpus/web/` ARE the ground truth** for the
  web rung. Every check - the fill harness, the author-widget reference,
  everything downstream - scores against those and only those.
- **A missing snapshot is an honest gap, named as such.** A check that needs
  a page the corpus does not have reports the gap. It never reaches for the
  network to fill the hole, because a corpus that can quietly grow when a
  number is inconvenient is not a corpus.
- **Acquisition is covered too.** If a genuinely new page or document is
  needed, stop and ask the maintainer in one line, naming what it is and what it
  unblocks. Only after approval: fetch it ONCE, save the copy here, and
  make every later run score against the saved copy - so the runs themselves
  never touch the network.
- `corpus/websnap.py` is the only thing that fetches, and it now **refuses by
  default**. It runs only with `FORMA_ALLOW_LIVE_FETCH=1` set deliberately,
  after approval.

This also retires the route the CBT hunt used: no `WebFetch`, no `WebSearch`,
no `curl` at a third-party site, as part of a check or a scoring pass or a
refresh.

    .venv/bin/python corpus/web_harness.py

### Result (run 2, 2026-09-27, with multi-step traversal)

    5 forms | fields found 217 | written 78 | verified 77 | refused 139
    accuracy (of written) 0.987 | coverage (written/found) 0.359

| form | fields | written | verified | accuracy | note |
|---|---|---|---|---|---|
| bc-crns-impact-grant | 46 | 36 | 36 | 1.00 | single step |
| rdck-extension-request | 43 | **37** | 36 | 0.97 | 7 -> 37 with traversal |
| kamloops-scd-grant | 2 | 1 | 1 | 1.00 | portal stub |
| rdck-redi-reporting | 135 | 4 | 4 | 1.00 | blocked, see below |
| cbt-golden-redi | - | - | - | - | login wall, correctly refused |

| run | forms | fields | written | accuracy | coverage |
|---|---|---|---|---|---|
| 1 (step one only) | 5 | 217 | 44 | 0.977 | 0.203 |
| 2 (multi-step traversal) | 5 | 217 | 78 | 0.987 | 0.359 |
| 3 (widgets: combobox, iframe) | 5 | 218 | 78 | 0.987 | 0.358 |
| 4 (+14 forms, ungated scored apart) | 19 | 895 | 274 | 0.993 | 0.306 (ungated 0.551) |
| 5 (widget handshake, +2 RDCK forms) | 21 | 995 | 326 | 0.994 | 0.328 (ungated 0.584) |
| 6 (widget mirror, +1 RDCK form) | 22 | 1148 | 480 | 0.998 | 0.418 (ungated **0.676**) |

Run 17 exercised the upload shape: 31 file fields across 14 real forms that
had only ever been skipped. `Policy.attachment` nominates a document, and the
corpus attaches a generated `corpus/attachments/budget.pdf` - verified by
reading the page's own `input.files[0].name` back. The upload-gated fixture
that carries the regression test is `examples/upload_gated_form.html`, a
fixture and labelled as one; the real gating case is the United Way fund,
whose required upload blocks its step.

Run 16 added the seventh builder, Cognito Forms (the live form behind its own
grant-application template - a demo, labelled as one, because no grant body's
Cognito instance was reachable without credentials). 19 fields, coverage
1.00, accuracy 1.00, and the first builder to expose no new failure class.

Run 15 added the sixth builder, Formstack (`demo.formstack.com` - the
vendor's own demo form, not a funder's: no grant body's Formstack instance
was reachable without credentials, and the README says so rather than
dressing it up). 32 fields, coverage 0.84, accuracy 1.00 after two fixes.

Run 14 added the fifth builder - Gravity Forms, via the Vancouver
Foundation - and with it the "out of reach" class: a control that is
attached, enabled and visible, and still somewhere no person could click.

Run 13 added the Government of Canada visa wizard (coverage 1.00) and
Columbia Basin Trust's contact form, and with them the CAPTCHA rule: the form
is filled, the gate is named, and submit is refused rather than pressed.

Run 12 added the first BC Government form - the vehicle disposal application
on `forms2.gov.bc.ca`, an Orbeon XForms wizard - and with it the
**server-driven** refusal class. It also fixed a defect that form exposed:
the extractor was reading a wizard as its first screen (76 controls, 4
fields).

Run 11 added the first non-JotForm form - the Government of Canada benefits
finder, 26 fields, **0.962 coverage** - and with it a new refusal class: a
wizard that advances with a control that is technically `type="submit"`.

Run 10 took the last piece of a broken init out of the page's own source -
`Element.prototype.triggerEvent`, which is assigned in init's tail rather
than in any callable routine - and stopped carrying learned facts between
runs. Ungated coverage **0.753 -> 0.815**; the scholarships form went from
0.33 to 0.90 with its stall gone.

Run 9 finished the builder's own initialisation on replayed forms that had
thrown part-way through it - ungated coverage **0.676 -> 0.753**, and the
RDCK recreation grant went from 0.23 to 0.61 with its stall gone.

Run 8 added row-adding on list widgets and positional selectors; the totals
did not move, because the one corpus form with a list widget already reached
its step limit elsewhere. What it fixed is real all the same: before it,
every row of a repeating list addressed the *first* row's input.

Run 7 (same totals) is the one where the stalls got names rather than
descriptions: three forms that refused to advance without a word now report
the exception the page's own script threw.

Run 6 is the one where the widgets started working: the United Way community
fund went from 20 fields written to **141 of 146**, because a widget's value
now reaches the hidden input the page keeps for it and the step's Next
accepts it.

Run 3 moved the wall, not the number: the widget's input is now reachable
(the corpus gained a field for it) and the drawn-combobox class is fillable,
but the one real widget in this corpus is gated by an access code, so the
fields behind it stay out of reach. **Coverage is capped by a credential, not
by a capability.**

**The RDCK reporting form stops after step one, and the reason is now exact.**
Its second step is gated by a JotForm widget served from
`app-widgets.jotform.io`. Two separate things were in the way, and only one
of them was Forma's:

- *The measurement.* A snapshot of the outer page cannot load a widget from
  another origin, so the widget came up empty and the form refused to advance
  - which measures the snapshot, not the agent. The snapshotter now saves the
  widget document alongside the page (`*.widget0.html` plus a
  `*.widgets.json` manifest) and the harness serves it in place through the
  channel's `route_map`. The saved page also carries a `<base href>` at its
  origin, because a JotForm page is full of root-relative URLs that resolve
  to `file:///s/static/...` and fail when opened from disk - which took the
  widget iframe down with them. The page's stylesheets and scripts are then
  fetched from the live origin: read-only GETs, no form data anywhere.
- *The capability.* With the widget loaded, its input is simply an input in
  another frame, and Forma fills it: `frame1.access-code` takes a value and
  reads it back. The widget class is no longer a wall.

What remains is neither: the widget is **"Autofill from Excel"** - an access
code box and an "Auto Complete Fields" button that fetches RDCK's project
spreadsheet. Without a code issued by RDCK nobody can satisfy it, human or
agent, and guessing at someone's data service is not something Forma should
do. So the form reports precisely why it stops:

    q153_typeA: This field is required. (answered by a widget: Spreadsheet to Form)

The single remaining miss is a JotForm input mask that rewrites a project
number into its own pattern; Forma reports the mismatch rather than
pretending the write landed.

### Defects the web corpus found

Each has a regression test against `examples/awkward_form.html`, which
reproduces the shapes these real forms use.

1. **One bad page took the whole corpus down.** The first form was a login
   wall - refused correctly - and every form after it died with "Playwright
   Sync API inside the asyncio loop". Only `run()` had a `finally:` to close
   the channel, so a failure inside `resolve()` leaked the browser driver.
2. **Clicking before typing.** Forma clicked a field before filling it, and
   `click()` waits for a POINTER target. On a form whose inputs sit under a
   sticky banner that is the full timeout, per field: 8 seconds each across
   135 fields, twenty-five minutes to fill one form. `fill()` needs the
   element visible, enabled and editable - the things that actually matter.
3. **No fast answer to "can this field be typed into at all?"** A hidden step
   is not an error to wait for. A 400ms probe now answers it immediately, and
   every action carries a 2.5s ceiling instead of the 15s default.
4. **A number input given an address.** The browser refuses it outright and
   Playwright says "Cannot type text into input[type=number]", which reads
   like a Forma bug. The planner now treats field *shape* the way it treats
   `/MaxLen`: a value that cannot go in is not proposed, it is asked for.
5. **An input mask read as a failed write.** A phone field that accepts
   "250-352-4417" and shows "(250) 352-4417" has stored exactly what it was
   given. Verification compares TEL fields by digits.
6. **Measuring step one and calling it the form.** Filling only what is on
   screen is not filling a multi-page form. Traversal now fills what it can
   reach, asks the channel to advance, and tries the rest - up to twelve
   steps. Advancing is the channel's business, because it is the only part
   that knows a Next button from a Submit button, and the next-step controls
   are an explicit allowlist with submit-like labels excluded: on the last
   step of a JotForm the "next" slot IS the submit button.
7. **Ignoring the format the form asks for.** "(000) 000-0000" and
   "MM-DD-YYYY" in a placeholder are the page telling you what shape it
   wants, and a validator that does not get it refuses to advance - so one
   unpunctuated phone number hides every field on every later step. Only
   punctuation is moved; digits that do not fit the mask are left alone.
8. **"The form would not advance" is not actionable.** The page has already
   rendered the reason next to the offending field, so Forma reads it back
   and quotes it, preferring the message pinned to a field over the
   page-level banner.
9. **Refusing every "custom widget".** A drawn combobox is not exotic - it is
   what every design system ships - and it was refused wholesale along with
   genuine oddities. Forma now reads a `role="combobox"` control's options
   from the listbox it controls and operates it the way a person does: open
   it, pick the option whose text matches, or type if it takes typing. A
   `contenteditable` box is a textarea. An *inert* widget - a div with
   `role="combobox"` and nothing behind it - is still refused, with a reason
   that says a human has to operate it.
10. **A widget's own input was out of reach.** Once its iframe loads, the
   field inside it is just a field in another frame, and the channel already
   walks frames. What was missing was the frame.
11. **"A field is required" when the field is a widget.** The page knows what
   the widget is called; the blocking reason now names it.
12. **The parent-widget handshake never completed in replay.** A form
    builder's widget asks the page that embeds it for its settings, and the
    widget checks who is answering. A page opened from disk has origin
    "null", the reply is dropped, and the widget renders an empty container -
    which is what made 112 fields on the United Way form look unreachable.
    The saved document is now replayed *at its own URL* (`serve_as`), the
    origins line up, and a field inside a replayed JotForm widget is filled
    and read back. Nothing is fetched from the form; nothing is ever sent.
13. **A `<base href>` broke the widgets it was meant to rescue.** The
    snapshotter injected one so root-relative URLs resolved from disk.
    Replaying at the real URL makes it unnecessary - and harmful:
    `min/scripts.min.js` under `/multipleTextFields/` is a different file
    from the one at the origin root, so the widget loaded a script that was
    not its own and built nothing.
14. **Junk answers became facts about the user.** `person.phone` became "2" -
    one character picked up from a matrix cell - and every later form that
    wanted a phone wrote "2" into it and was rejected by the page's own mask.
    A global fact now has to be long enough to be an answer and to fit the
    shape the field advertises.
15. **Matrix questions.** A grid names its cells `q[row][col]`, one radio per
    cell, so a naive read made every CELL its own one-option question. The
    question is the row; its options are the columns.
16. **A format hint in the LABEL.** "Organization Phone Format: (000)
    000-0000" is the page saying what it wants just as surely as a
    placeholder, and its validator refuses Next without it.
17. **A step that animates in read as a dead end.** Checked once, 400ms too
    early, and every field beyond it written off.
18. **An attachment treated as an answer.** Forma put the organisation's name
    into a file input. A file field wants a document a human chooses.
19. **Three different diagnoses that look identical from outside:** a later
    step the form will not advance to, a field hidden by the form's own
    conditions, and a form the page never rendered at all. Only the first is
    Forma's problem to solve, and only the second is about the applicant.
20. **A styled radio that cannot be clicked.**

## Harvest against the corpus (2026-09-27)

`corpus/harvest_check.py` runs the harvest path over every filled PDF in
`out/` and scores each proposed fact against the persona ground truth. Row
recorded in `history.jsonl` as `kind: "harvest"`.

| | |
| --- | --- |
| filled forms harvested | 55 |
| proposals offered | 2,773 |
| checkable against the persona | 2,314 |
| claimed the right global fact key | 215 |
| kept form-scoped (claims nothing) | 2,099 |
| **mis-keyed** | **0** (rate 0.000) |

Mis-keying is the only defect of the three outcomes: a wrong global key
poisons every later form that asks the same question. Form-scoped keys are
the conservative answer, not a miss.

Defects this run found, both now pinned:

21. **Form artefacts offered as facts.** 725 proposals were values no human
    supplied - `'1500'`, `'S'`, `'0'`, `'V4'` - single characters out of comb
    boxes and the digits a radio stores internally. Filtered by `_is_noise()`.
22. **Overlay-filled PDFs correctly refuse harvest** (no AcroForm to read
    back), rather than re-reading Forma's own drawing as evidence.

## review() across the corpus (2026-09-27)

`corpus/review_check.py` reviews each form blank, fills it, and reviews the
written copy. Row in `history.jsonl` as `kind: "review"`.

| | |
| --- | --- |
| forms swept | 64 |
| AcroForm entries scored | 46 |
| values written | 1,116 |
| read back under their own key | 1,116 (1.000) |
| **re-asked although already answered** | **0** |
| partition failures (a field in no bucket, or two) | 0 |
| overlay (flat/scan) forms | 9 — 223 values the channel cannot read back, 9/9 now say so |

Defects found and pinned:

23. **A tick box accepted "BC"** and left itself clear, and the read-back
    agreed - a discarded answer verifying as a successful write. `boolish()`
    now separates *no* from *not an answer*; both channels refuse the latter.
24. **A dropdown's blank `/Opt " "` counted as an answer.** Ten fields across
    gst66, rc66 and t1044 reported *filled* by the fill and *outstanding* by
    the review of the same file.
25. **The overlay channel reviewed by guesswork** - 223 written values listed
    as outstanding, because drawing on the page moves the blanks. It declares
    the limit now instead of reporting it as blankness.

## Headline re-run on the corrected fill path (2026-09-27)

64 documents (9 correctly declined) | fields found 4,596 | written 4,554 |
verified 4,554 | refused 42 | declined before writing 67
**accuracy 1.000 | coverage 0.991** | render audit 2,725 re-read, 323 not legible

Two consecutive full sweeps print identical per-form numbers.

26. **A dropdown read back its export code** ("AB") while the option offered
    was the label ("Alberta") - twelve correct writes reported as mismatches.
27. **resolve() and read_field() disagreed** about that same field, so nine
    written values came back from review() looking unwritten.
28. **A fact written into a tick box** is now declined at plan time, not
    refused at write time: "Part 1 - No email" matched person.email on
    keywords alone, on nineteen corpus fields.
29. **The harness remembered the previous run** - it seeded the library but
    never wiped it, so three forms drifted between identical sweeps.

## Web sweep on the corrected fill path (2026-09-27)

29 real forms | fields found 1,414 | written 716 | verified 716 | refused 698
**accuracy 1.000 | coverage 0.506**
ungated subset (17 forms): 863 fields | 696 written | **accuracy 1.000 |
coverage 0.806**

30. **A format hint kept in an attribute.** `maskvalue="#[#][#]-2025"` on a
    required field: Forma wrote a project number and the page rewrote it to
    "007-2025". Masks are read off the element now, used to shape what fits
    and to phrase the question for what does not.
31. **An all-symbol mask fell through the shaper** - "#" is not alphanumeric -
    and was then judged against itself, which would have refused every
    masked phone field.
32. **The corpus was counting a form twice**: the half-filled `-resumed`
    snapshot of grant-sctf-community. Excluded; 29 real forms.

## Cold start on real forms (2026-09-27)

`corpus/coldstart_check.py`: empty library -> harvest a filled application ->
fill the blank original with an applicant who answers nothing.
Row in `history.jsonl` as `kind: "coldstart"`.

| | |
| --- | --- |
| forms | 8 (Halifax, Mackenzie, BC ES x2, CRA x4) |
| fields | 488 |
| facts harvested | 304 |
| auto-filled with no interview | 402 |
| written / verified | 402 / 402 |
| forms recognised on the second pass | 8 / 8 |
| questions raised (and refused) | 83 |

Cross-form: 226 facts from seven other real forms, held-out form correctly
not recognised, **0 auto-filled** (a fact is not permission), 3 of 96
questions arrive with an answer to confirm.

33. **A question answered from the library.** "How long has the organization
    operated in the community" was offered the org's legal name on keyword
    containment alone. A question takes an answer, not a stored fact.

## Does the form-scoped harvest deserve a global key? (2026-09-27)

`corpus/crosskey_check.py`, row in `history.jsonl` as `kind: "crosskey"`.
Judged against the persona and a lexicon written in the checker, not against
Forma's own alias table.

| | |
| --- | --- |
| form-scoped values judged | 2,072 |
| the form never named the field | 37 (0.018) |
| labelled, but not that fact | 2,033 (0.981) |
| **label names the fact (a miss)** | **2 (0.001)**, from 29 before the fix |

34. **"Telephone number" was not an alias** - "telephone" was, "phone number"
    was, and the commonest phrasing on a government form was neither. 27
    values across the corpus helped one form each and no other; global keys
    went 216 -> 243.
35. **A four-letter label matched by sitting inside an alias** - "Pres" (the
    president's name) was offered the organisation's legal name, because
    "pres" is inside "presenting organization".

The two remaining misses are a bare "Name" on a complaint form, correctly
refused: it may be the employer's, and a wrong global key poisons every later
form.

## Can position name a field the form never named? (2026-09-27)

`corpus/geoname_check.py`, row in `history.jsonl` as `kind: "geoname"`.
Ruler: the form author's own /TU labels, hidden and recovered - 1,579 fields.

| | rule A | rule B |
| --- | --- | --- |
| recovers the author's label | 0.438 | 0.421 |
| **names something different** | **0.402** | **0.391** |
| nothing recovered | 0.161 | 0.188 |

**Not shipped.** A label mints global fact keys, and the corpus mis-keys 0 of
2,315 values today; a 40% wrong-name rate to reach 37 values is a bad trade.

36. **The first ruler was invalid** - scoring the caption against the persona
    fact of the value in the box assumes the box was filled correctly, and on
    nameless fields it was not. "Address:", "Contact Person:" and "Phone
    Number:" were read correctly and scored as wrong.

## The scan rung on real forms (2026-09-27)

`corpus/scan_harness.py --dpi=300`, 12 corpus forms degraded to scans, every
blank matched **by position** against the vector reading of the same page.

| | recall | agreement |
| --- | --- | --- |
| tick boxes | **0.995** (202/203) | 0.922 |
| ruled blanks | **0.555** (127/229) | 0.591 |
| everything | 0.762 | 0.758 |

37. **The published scan number was a fixture's.** README claimed precision
    1.00 / recall 1.00 on ruled blanks from one synthetic form while the
    corpus recorded 0.550. Both are stated now, each labelled.
38. **Tick boxes were scored by count, not position** - "30 found, 30 in the
    original" says nothing about whether they are the same thirty.
39. **One blank read as two fields.** A table cell's top border is the row
    above's bottom border; the CRA T1235 header row gave fourteen slots for
    seven boxes. Same question asked twice, written twice.

## Who owns the ruled-blank gap (2026-09-27)

`corpus/scansplit_check.py`, row in `history.jsonl` as `kind: "scansplit"`.
Every ruled blank the scan missed, attributed per form to the scan reader or
to the vector reference. Ruler: the fillable twin's widgets where one exists
(rc1, t1044, t2), the page's own vector art otherwise.

195 vector rules | 124 matched | **53 scan misses** | **18 vector phantoms**
recall as reported 0.636 | against real blanks only **0.701** |
the reference owns **0.254** of the gap.

Worst two, unfixed: `t1235-e` 0.056 (a comb row: the scan merges it into one
run, the vector rung splits it into nine phantoms - both wrong) and
`bc-coop-director-change` 0.333 (twelve scan misses, zero phantoms).

40. **Two blanks sharing paper** - 116 overlapping pairs across the corpus.
    Fixed; ruled-blank recall 0.555 -> 0.636, PDF coverage 0.992 -> 0.995.
41. **A 6.2pt tick box was below the floor.** Found by adding the City of
    Castlegar grants-in-aid form (corpus document 65): the scan missed four
    of the author's own boxes. Floor 7.0 -> 6.0, that form 0.833 -> 1.000,
    box agreement on the other twelve 0.922 -> 0.881.

## Hairline table rules (2026-09-28)

| 12 forms, 300 dpi | before | after |
| --- | --- | --- |
| bc-coop-director-change | 0.333 (6/18) | **1.000 (18/18)** |
| ruled blanks, all forms | 0.636 | **0.733** |
| against real write-on lines only | 0.701 | **0.808** |
| scan misses | 53 | 34 |
| ruled-blank agreement | 0.577 | 0.461 (the cost) |

42. **A 0.25pt rule is below a global threshold.** The BC co-operative forms
    rule their tables with quarter-point strokes, which land near grey 120
    on grey 165 paper - above an Otsu threshold set by the grey 32 text. Now
    found by local vertical contrast (`scanprep.hairlines`).
43. **Widening the ink mask broke three other readers** (tick boxes, text
    rows, vertical splits). Faint rules are a separate source.

## The T2 regression and the T1235 comb row (2026-09-28)

| 12 forms, 300 dpi | before | after |
| --- | --- | --- |
| t2-e | 0.680 (17/25) | **0.760 (19/25)** |
| t1235-e | 0.056 (1/18) | no ruled blanks - all nine were a table's lid |
| ruled blanks, all forms | 0.733 | **0.797** |
| against real write-on lines only | 0.808 | **0.839** |
| scan misses / vector phantoms | 34 / 18 | **27 / 9** |
| PDF corpus coverage | 0.995 | **0.997** |

44. **A faint detection moved a printed rule.** The contrast test fires on
    the pale continuation of a table border, so two T2 rules arrived 11 and
    16 points left of where they are - and the left edge of a slot is where
    Forma starts writing. Solid ink is now final; faint fills gaps only.
45. **A table's lid offered as nine blanks.** The T1235's first row is the
    top border of a 378-point-tall table. Verticals START at a lid and PASS
    THROUGH a row separator; only the separator has a row above it to write
    on.

## t1044-e (2026-09-28)

| 12 forms, 300 dpi | before | after |
| --- | --- | --- |
| t1044-e | 0.784 (40/51) | **0.792 (38/48)**, misses 11 -> 10 |
| ruled blanks, all forms | 0.797 | **0.798** |
| against real write-on lines only | 0.839 | **0.841** |
| scan misses / vector phantoms | 27 / 9 | **26 / 9** |

46. **A line drawn twice, two points apart, was two blanks.** Exact-duplicate
    rejection missed it; 492.5 and 494.5 are the same line.
47. **The scorer was first-come-first-served** and invented misses: a rule
    13.6pt away claimed a scan line another rule sat 1.4pt from. Both
    scorers now pair globally nearest first.

Open, uncharacterised: ten misses remain on t1044-e. The ink IS in the
deskewed mask for all four rules of its 15pt amounts ladder, but only
alternate ones reach the slot list.

## The bisection on t1044-e (2026-09-28)

Named stage: **the occupancy check**. `_rules()` returns all six rules of the
amounts ladder, `_is_section_divider` and `_is_cell_top` both say False, and
`_is_occupied` says True for exactly the dropped ones - OCR merged the black
line-number tab and the empty amount box into one token, "100)a", whose box
spans the whole row.

| 12 forms, 300 dpi | before | after |
| --- | --- | --- |
| t1044-e | 0.792 (38/48) | **0.938 (45/48)** |
| rc1-e | 0.750 | **1.000** |
| ruled blanks, all forms | 0.798 | **0.844** |
| against real write-on lines only | 0.841 | **0.890** |
| scan misses / vector phantoms | 26 / 9 | **18 / 9** |
| PDF corpus coverage | 0.997 | 0.982 (the cost - see below) |

48. **A tab lapping over the edge read as content.** What begins outside the
    blank is the question, not the answer: content must lie at least half
    inside the slot.
49. **A five-character token spanning a hundred points read as content.** A
    glyph is about half its point size wide; on a scan, twelve points each
    is OCR stretching glyphs across a blank.

The coverage fall is the change working: the flat rung now finds narrow
amount boxes it used to skip, and declines 84 of them by name rather than
printing a truncated answer. Accuracy stays 1.000.

## t1236-e, attributed on both rungs (2026-09-28)

| 12 forms, 300 dpi | before | after |
| --- | --- | --- |
| t1236-e | 0.725 (37/51) | **0.843 (43/51)**, scan misses 7 -> **0** |
| ruled blanks, all forms | 0.844 | **0.890** |
| against real write-on lines only | 0.890 | **0.945** |
| scan misses / vector phantoms | 18 / 9 | **9 / 10** |

50. **The raster splitter only looked upwards.** Two abutting rules merged
    into one 570-point blank; the divider between them descends from the
    rule (it is the top edge of the cell below). Now looks both ways.

Named but not yet fixed - the vector path on this form: `_rules()` returns
five fragments of one printed line at y235.9, two of them overlapping, and
the 45pt "RR" sliver repeats on six rows. All eight of t1236-e's remaining
unmatched blanks are phantoms; its scan side is perfect.

## The RR sliver (2026-09-28)

Named stage: **the vector `_rules()`**, which returned drawing primitives raw
while the raster rung unions its segments. One line at y235.9 arrived as five
fragments, two overlapping.

51. **One printed line drawn four times was four rules.** A fragment more
    than half covered by a longer one is the same mark twice; the shorter
    survives (it is the cell, the longer is the row). Abutting cells overlap
    by a point or two and are both kept.

The 12-form number is unchanged - 154/173 ruled blanks, 9 scan misses, 10
vector phantoms, PDF corpus 1.000 accuracy / 0.982 coverage - because the
slot-level overlap guard was already suppressing this duplicate one stage
later. The fix matters upstream: `_rules()` also feeds the left-bound walk,
`_right_bound` and the table-border test.

## golden-redi-projects (2026-09-28)

Named stage: the `re` arm of the vector `_rules()`. The document's only
"blank" was a 2.25pt slate bar spanning all 810 points of a landscape page -
the header rule of a list of grants ALREADY AWARDED. Not a form.

52. **A page-wide design bar read as a blank.** Edge to edge of the paper is
    the page's design; a write-on rule sits inside the margins. Three slots
    in the whole corpus ran edge to edge and all three were design bars.

| 300 dpi sweep | before | after |
| --- | --- | --- |
| forms | 12 | **11** (golden-redi-projects refused by name) |
| ruled blanks | 0.890 (154/173) | **0.895 (154/172)** |
| ruled-blank agreement | 0.433 | **0.554** |
| scan misses / vector phantoms | 9 / 10 | **8 / 10** |
| against real write-on lines only | 0.945 | **0.951** |
| PDF corpus | 1.000 / 0.982 | 1.000 / 0.982 |

## t2-e (2026-09-28)

Named stage: **`_split_at_verticals`** - it cut only at columns inked end to
end across an 18pt probe band, and the CRA T2 divides its cells with 12.5pt
strokes. Four cells arrived as one blank.

53. **A divider shorter than the probe band was invisible.** Contiguity is
    now measured outward from the rule (a third of a cell height counts),
    OR-ed with the old end-to-end density test - which the T1236 still needs,
    because its dividers are long but nicked by JPEG.

| 11 forms, 300 dpi | before | after |
| --- | --- | --- |
| t2-e | 0.792 (19/24) | **0.958 (23/24)**, scan misses 4 -> 0 |
| ruled blanks | 0.895 (154/172) | **0.919 (158/172)** |
| against real write-on lines only | 0.951 | **0.975** |
| scan misses / vector phantoms | 8 / 10 | **4 / 10** |
| PDF corpus | 1.000 / 0.982 | 1.000 / 0.982 |

Four scan misses remain in the whole corpus: three on t1044-e, one on
t3010-24e. The reference owns 0.714 of the residual gap.

## The phantoms were mostly the ruler (2026-09-28)

Named stage: **`is_table_border` in `corpus/scansplit_check.py`** - it called
a rule a border when a vertical stood at EITHER end, which every cell in a
row has. Six of the T1236's 45pt registration-number cells are real blanks:
the printed "RR" sits at x119-131, in the segment before them.

| 11 forms, 300 dpi | §10.42 | now |
| --- | --- | --- |
| scan misses | 4 | **13** |
| vector phantoms | 10 | **1** |
| the reference owns | 0.714 of the gap | **0.071** |
| ruled blanks | 0.919 (158/172) | 0.919 (158/172) |
| PDF corpus | 1.000 / 0.982 | 1.000 / 0.982 |

54. **The ruler called real blanks table borders.** Both ends now, not
    either.
55. **Tried and reverted, with the measurement:** giving the vector rung the
    raster rung's cut at verticals took bc-coop-director-change from 1.000
    to 0.475.

Six of t1236-e's remaining misses are unreachable: its cell boundaries are
separate drawing primitives with no divider, so on paper the row is one
continuous line.

## t1044-e's last three (2026-09-28)

Named stage: **the right-hand extension** in slot building. A blank widens to
the next vertical border; with no border to stop at, the first amount column
stretched to the page margin over the second, which the overlap guard then
dropped. A blank now ends where the next rule on that line begins - the
mirror of the left-hand walk, which always stopped at the previous rule.

56. **A blank swallowed the column beside it.** Twenty real blanks recovered;
    the corpus ruled-blank count goes 172 -> 192.

| 11 forms, 300 dpi | §10.43 | now |
| --- | --- | --- |
| ruled blanks | 0.919 (158/172) | **0.901 (173/192)** |
| agreement | 0.558 | **0.611** |
| scan misses / vector phantoms | 13 / 1 | **17 / 2** |
| write-on lines only | 0.924 | 0.911 |
| tick boxes | 0.975 | 0.975 |
| PDF corpus | 1.000 / 0.982 | **1.000 / 0.979** |

## The vector rung vs the form's author (2026-09-28)

`corpus/twin_check.py`, row in `history.jsonl` as `kind: "twin"`. Three forms
exist in the corpus twice - flat and fillable - and the fillable twin's
widgets are the author's own statement of where a person writes.

| | before §10.44 | after |
| --- | --- | --- |
| author boxes | 488 | 488 |
| blanks offered | 388 | 433 |
| matched | 297 | **335** |
| recall | 0.609 | **0.686** |
| precision | 0.765 | **0.774** |

Per form (recall / precision): rc1-e 0.438 / 0.565, t1044-e 0.793 / 0.754,
t2-e 0.837 / 0.902.

This is the measurement the scan sweep cannot make about itself: every scan
figure is scored against the vector reading, which finds about two thirds of
the author's boxes and offers about a quarter that are not boxes.

Open: rc1-e's misses are boxes with **no ruled line under them** - an address
column at x510-591 on every page, and cells drawn with fills rather than
strokes. The flat rung looks for marks; those boxes sit in white space.

## rc1-e's missing cells (2026-09-28)

| rc1-e vs its author's boxes | before | after |
| --- | --- | --- |
| author boxes (buttons excluded) | 178 | 163 |
| blanks offered | 138 | **194** |
| matched | 78 | **125** |
| recall | 0.438 | **0.767** |
| precision | 0.565 | **0.644** |

| all three twins | before | after |
| --- | --- | --- |
| recall | 0.686 | **0.871** |
| precision | 0.774 | **0.778** |

57. **A stroked rectangle's bottom edge was not read as a rule.** The RC1
    draws each table row as one 30pt stroked rectangle; its cells had no
    line under them. Filled rectangles of that height stay excluded - they
    are shading.
58. **The lid test threw away every interior row line.** A lid has a cell
    below and nothing above; an interior line is also the floor of the row
    above, which is where people write.
59. **Ruler defect: a "Clear Data" pushbutton counted as a missed blank**,
    on all thirteen pages of the RC1.

Bounded: 38 author boxes on rc1-e are still unoffered and none is
unreachable - all have a mark under them. 69 offered blanks are not boxes.

Cost: scan ruled blanks 0.901 (173/192) -> 0.860 (185/215), agreement 0.611
-> 0.640; PDF corpus 1.000 / 0.979 -> 1.000 / 0.978.

## The 69 blanks the author did not box (2026-09-28)

Bisected before any code change; recorded in `history.jsonl` under
`kind: "twin"` as `extra_causes`.

| cause | rc1-e | all twins |
| --- | --- | --- |
| no author box within 30pt | 31 | 44 |
| text sits on it (heading or prose underline) | 26 | 35 |
| near boxes but not on their line | 7 | 18 |
| row the author boxed elsewhere | 5 | 12 |

Confirmed over-offering, not the author's silence: what sits above them is
"Part A2 - Owners information", "Note: Indicate if you are a listed
financial institution...", and tick-box option lists.

60. **One caption captioning three stacked rules is a heading band.** The
    RC1 rules its page header in three pieces.
61. **That rule deleted eighteen real tick boxes** on its first run - "Yes /
    No / Not applicable" is three boxes sharing one question. Tick boxes are
    exempt.

| | before | after |
| --- | --- | --- |
| twin precision | 0.778 | **0.782** |
| rc1-e precision | 0.644 | **0.654** |
| scan ruled blanks | 0.860 (185/215) | **0.889 (185/208)** |
| PDF corpus | 1.000 / 0.978 | **1.000 / 0.993** |

## The lonely blanks, read (2026-09-28)

Recorded in `history.jsonl` under `kind: "twin"` as `extra_causes`:

| cause | count (all twins) |
| --- | --- |
| prose or instruction block | 33 |
| near boxes but not on their line | 24 |
| row the author boxed elsewhere | 12 |
| text sits on it | 11 |
| section heading band | 9 |
| a row answered by ticking, not writing | 7 |
| unexplained | 13 |

62. **A line under a sentence is the sentence's rule.** 80 characters inside
    the rule's own span is prose; the longest real caption in the corpus is
    about fifty.
63. **Dot leaders counted as prose** on the first run and cost four real
    blanks - "Gifts . . . . . . . . . ." is a caption plus a leader.

| | before | after |
| --- | --- | --- |
| twin precision | 0.782 | **0.797** |
| twin recall | 0.871 | 0.864 |
| scan ruled blanks | 0.889 | 0.887 |
| tick boxes | 0.975 | **0.985** |
| PDF corpus | 1.000 / 0.993 | 1.000 / 0.993 |

rc1-e is NOT exhausted: 40 author boxes unoffered (none unreachable), 62
non-box blanks offered, 13 of them unexplained.

## The last thirteen (2026-09-28)

All thirteen unexplained over-offers read one by one; the unexplained class
is now **zero**. Recorded in `history.jsonl` under `kind: "twin"`.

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
| unexplained | 0 |

64. **Ruler: a clipped heading was unreadable** - "art A1 - ..." lost its
    "P" to the text box, so headings are carried by the dash and the section
    words too.
65. **Ruler: prose was read only over the rule's own span**, so an
    instruction starting in the left column arrived as a short tail.
66. **The author's silence, found for the first time:** the T1044's
    signature and date lines are real blanks with no widget in the fillable
    twin, because a signature can never be an AcroForm field.

No channel change, so no number moved: twin 0.864 / 0.797, scan ruled blanks
0.887 (180/203), tick boxes 0.985, PDF corpus 1.000 / 0.993.

## The 22 near-but-off-line blanks (2026-09-28)

Twenty are full-width rules on rows whose real fields are narrow cells; two
were the ruler's tolerance (10.4 and 10.5pt from the box they plainly are).

Measured before fixing - stroke width across the three twins:

| | boxed | not boxed |
| --- | --- | --- |
| thin (<0.9pt) | 356 | 54 |
| thick (>=0.9pt) | 33 | 44 |
| thick AND wider than 4/5 of the page | 1 | 7 |

67. **A heavy rule across the page is a band, not a blank.** Threshold set at
    nine tenths of the page, not four fifths: at four fifths it swallowed a
    Word-style table cell (500pt on a 595pt page), which is a real blank.
68. **Ruler tolerance was nine points** where the rows are fifteen apart;
    twelve now.

| | before | after |
| --- | --- | --- |
| twin recall | 0.864 | **0.867** |
| twin precision | 0.797 | **0.823** |
| rc1-e | 0.755 / 0.665 | 0.748 / **0.713** |
| scan ruled blanks | 0.887 | 0.884 |
| PDF corpus | 1.000 / 0.993 | 1.000 / 0.993 |

rc1-e: 41 author boxes unoffered, 49 non-box blanks offered, none
unexplained and none unreachable.

## The channel learns the band test (2026-09-28)

69. **A numbered or continued section heading is a band.** The ALL-CAPS test
    could not see "Part A2 - Owners information"; government forms number
    their sections and carry them over the page break.
70. **The label cleaner strips the dash**, so the caption arrives as "Part A2
    Owners information" - the first version of the rule required the dash and
    matched nothing.

| | before | after |
| --- | --- | --- |
| rc1-e precision | 0.713 | **0.758** |
| rc1-e recall | 0.748 | 0.748 |
| twin precision | 0.823 | **0.842** |
| twin recall | 0.867 | 0.867 |
| scan ruled blanks | 0.884 | 0.884 |
| PDF corpus | 1.000 / 0.993 | 1.000 / 0.993 |

Ten wrong offers removed on rc1-e, no right ones lost. Still open on that
form: the 41 author boxes it does not offer - a recall class, never yet read
one at a time.

## The 41 unoffered boxes on rc1-e (2026-09-28)

Read one at a time: 26 had a rule that the slot builder dropped, 15 had art
but no recognised rule.

71. **A caption printed inside its own cell** made the cell read as already
    written in - six "Care of (c/o)" cells among them. Looking for content
    after the caption was scan-only; the vector page needs it too.
72. **The write anchor then had to move past that caption**, or the answer
    is drawn across the question. The fixture caught it, not the corpus.
73. **Cells narrower than 40pt were invisible.** The RC1 rules 33pt cells;
    the vector minimum is 32pt now and the scan minimum stays 40pt, because
    lowering it there took the scan rung from 0.884 to 0.842.

| | before | after |
| --- | --- | --- |
| rc1-e recall | 0.748 | **0.804** |
| rc1-e precision | 0.758 | 0.762 |
| twin recall | 0.867 | **0.893** |
| twin precision | 0.842 | 0.841 |
| scan ruled blanks | 0.884 (175/198) | 0.862 (175/203) |
| PDF corpus | 1.000 / 0.993 | 1.000 / 0.991 |

## Fields marked by tint (2026-09-28)

Measured first: of the small shaded rectangles on the three twins, **247 sit
on an author box and 3 do not**.

74. **A shaded box the size of a line is an entry cell.** The CRA tints its
    fields instead of ruling each one; Forma read only the row's line.
75. **A tinted cell sits a point or two off its rule** - rule grouping
    widened to 3pt, slot dedupe to 5pt (15 duplicate offers removed).
76. **Rules are placed narrowest first**, so a cell wins the overlap guard
    against the row rule above it.

| | before | after |
| --- | --- | --- |
| t1044-e | 0.857 / 0.787 | **0.911** / 0.797 |
| t2-e | 0.965 / 0.910 | **0.991** / 0.912 |
| rc1-e | 0.804 / 0.762 | 0.804 / **0.771** |
| twin recall | 0.893 | **0.913** |
| twin precision | 0.841 | **0.847** |
| scan ruled blanks | 0.862 (175/203) | 0.765 (173/226) |
| PDF corpus | 1.000 / 0.991 | 1.000 / 0.990 |

rc1-e's remaining 32, read one at a time: 21 rows where one slot spans what
the author split into cells, 7 rules whose slot was dropped, 4 with no rule.

## rc1-e's 21 rows: the boundaries were readable (2026-09-28)

Checked, not assumed: 13 of the 21 boxes have a vertical at both ends, 8 at
one, 0 at neither.

77. **A cell divider starts or ends ON the rule**; a column border runs the
    height of the page. Cutting only at the former takes the recall without
    repeating the 10.43 disaster (bc-coop-director-change holds at 0.889).

| | before | after |
| --- | --- | --- |
| rc1-e | 0.804 / 0.771 | **0.908** / 0.682 |
| t1044-e | 0.911 / 0.797 | **0.964** / 0.783 |
| twin recall | 0.913 | **0.958** |
| twin precision | 0.847 | 0.791 |
| scan ruled blanks | 0.765 (173/226) | 0.751 (187/249) |
| PDF corpus | 1.000 / 0.990 | 1.000 / 0.986 |

Open: twin precision is now the weak half, and the scan rung's ruled-blank
figure has fallen from 0.884 to 0.751 without the scan reader changing -
every vector fix adds blanks a scan cannot see. It needs decoupling.

## Two new grant bodies, and a much wider reference (2026-09-28)

Corpus 65 -> **67 PDFs**: the Cowichan Valley Regional District 2026 Sport
Scholarship (26 fields) and the City of Nanaimo Downtown Event Revitalization
Fund grant (19 pages, 96 fields). Both fill and verify perfectly; CVRD also
reads 26/26 of its author's boxes off a 300 dpi scan.

`corpus/selftwin_check.py` - **every fillable form is its own twin**: strip
the widgets, read the page with the flat rung, score against the widgets that
were stripped. 49 forms, 2,892 author boxes, sixteen times the three-twin
reference.

78. **An ALL-CAPS caption is not always a heading.** The BC registries
    worksheets caption every field in capitals, and the typographic rule was
    throwing away 90 real blanks on one page of bc-soc-director-change
    (recall 0.100). Self-calibrating now.

| | before | after |
| --- | --- | --- |
| bc-soc-director-change | 0.100 / 0.562 | **0.922 / 0.883** |
| bc-com-incorporation | 0.143 / 0.692 | **0.524 / 0.892** |
| self-twin recall (49 forms) | 0.591 | **0.835** |
| self-twin precision | 0.708 | **0.753** |
| three-twin recall / precision | 0.958 / 0.791 | unchanged |
| PDF corpus | 1.000 / 0.987 | 1.000 / 0.987 |

## The BC registries family, re-read (2026-09-28)

79. **The band rule did not travel.** §10.50's "heavy" was absolute (>=1pt,
    >9/10 of the page) and the BC registries worksheets rule their FIELDS
    that way - 15 real rules on one page of bc-com-incorporation were thrown
    away. Heavy is now relative to the weight the page rules its own fields
    with.

| | before | after |
| --- | --- | --- |
| bc-com-incorporation | 0.524 / 0.692 | **0.563 / 0.877** |
| self-twin recall (49 forms) | 0.835 | **0.842** |
| self-twin precision | 0.753 | 0.752 |
| PDF corpus | 1.000 / 0.987 | 1.000 / 0.987 |

Corpus 67 -> **68 PDFs**: City of Nanaimo Culture Project Grant (17 pages,
94 fields) - fill 93/93, review 82/12, harvest 82 proposals, self-twin
**0.925 / 0.914**.

**Columbia Basin Trust, on the record:** ourtrust.org's grants directory,
sponsorship and "I have a grant" pages all load with ZERO pdf links;
/redi-grants-2/ returns 404; three guessed upload paths return 404. CBT runs
its programmes through an online portal, so what the corpus holds of theirs
is second-hand (the RDCK ReDi guide, the Golden ReDi projects list).

## Precision, taken apart (2026-09-28)

408 blanks were charged as "the author boxed this row elsewhere". 377 are
real extra offers, 31 are the scorer mispairing. Of the 377: 219 in empty
space on the row, 83 in a caption column, 75 overlapping a matched blank.

**And 267 of them sit in a column the author boxes on another row of the same
table** - the printed form rules every row, the fillable version stops
carrying widgets partway down. Those are real blanks, and the ruler was
wrong to charge them.

80. **The metric was measuring the form, not the reader.** New cause:
    "author's silence: a column boxed on another row", scored apart like the
    signature block.

| 50 fillable forms, 2,972 author boxes | |
| --- | --- |
| recall | **0.844** |
| precision, every extra blank charged | 0.756 |
| author's-silence blanks | 371 |
| **precision counting only blanks the form does not want** | **0.851** |
| PDF corpus | 1.000 / 0.987 |

Measured and left alone: the §10.54 divider cut (disabling it gives recall
0.638 / precision 0.765 - it stays), and the same-row overlap guard (0.25 ->
0.4 -> 0.55 changed nothing).

## The caption-column class (2026-09-28)

Twelve remained after the author's-silence split, and they were three things:
the BC company forms PRINT "BC" in the province cell; instruction text read
as a caption; and captions with real space after them ("Date:",
"Municipality") that Forma is right to offer.

81. **A cell its own caption fills is not a blank.** The printed "BC" sits
    six tenths of a point above the occupancy band, so it was taken for a
    caption and the 20pt left of a 54pt cell offered as a blank. A slot whose
    writable width is under 30pt AND under 45% of the cell is refused.

| | before | after |
| --- | --- | --- |
| strict precision (50 forms) | 0.756 | **0.758** |
| precision on the honest denominator | 0.851 | **0.853** |
| recall | 0.844 | 0.844 |
| caption-column over-offers | 12 | **8** |
| PDF corpus | 1.000 / 0.987 | 1.000 / 0.987 |

Pinned against the real corpus form (bc-com-amalgamation.pdf, widgets
stripped). Next: the 75 over-splits.

## The over-splits (2026-09-28)

75 cases: 61 where the extra contains a matched blank, 11 inside one, 3
merely overlapping. The 61 are one field read twice - the line the answer
sits on (x50-576) and the floor of the shallow box around it (x45-576), 7.7pt
below.

82. **One field drawn as a box is one blank.** Two rules within 9pt whose
    spans overlap by 4/5 are one field; the upper survives. Nine points is
    under the fifteen a real row ladder uses.
83. **Rule grouping was bucketed** (`round(y/3)`), so two readings of one
    line could fall either side of a bucket edge. It sweeps now - a real
    flaw, though it changed nothing corpus-wide.

| 50 fillable forms | before | after |
| --- | --- | --- |
| strict precision | 0.758 | **0.772** |
| precision on the honest denominator | 0.853 | **0.854** |
| recall | 0.844 | 0.842 |
| blanks offered | 3,311 | **3,239** |
| PDF corpus | 1.000 / 0.987 | 1.000 / 0.987 |

## The scan rung gets its own reference (2026-09-28)

`corpus/scanauthor_check.py`: degrade a fillable form into a scan, read it,
score against the author's widgets - a reference that moves for neither rung.

| the scan rung vs the forms' authors | |
| --- | --- |
| forms / author boxes | 44 / 1,573 |
| recall | **0.861** |
| precision | **0.705** |

84. **The scan number was measuring drift, not scanning.** Scored against
    the vector rung it fell 0.884 -> 0.751 while the scan reader was
    untouched. `scan_harness.py` now reports AGREEMENT between the rungs and
    says so in its header.

| | reference | today |
| --- | --- | --- |
| vector rung | author widgets (50 forms) | 0.842 / 0.772 |
| scan rung | author widgets (44 forms) | 0.861 / 0.705 |
| the two rungs | each other (13 forms) | agreement 0.736 |
| PDF corpus | itself | 1.000 / 0.987 |

Corpus 68 -> **69 PDFs**: the **2026 RDCK ReDi application guide** - Columbia
Basin Trust money, current cycle, found through the regional district that
administers it. Flat form: 55 blanks filled and verified.

## The scan rung's precision, decomposed (2026-09-28)

Of the 1,923 blanks the scan reader finds on 44 forms, 1,355 sit on an author
box. The other 568:

| | count |
| --- | --- |
| **the author boxes that column on another row** | **418** |
| both rungs find it independently | 81 |
| only the scan finds it | 69 |

85. **Three quarters of the scan rung's "imprecision" is the author's
    silence** - a budget grid ruled on every row and boxed on only some. The
    Halifax form is the clearest case.
86. **81 blanks are found independently by both rungs** where the author
    boxed nothing; two readers with nothing in common agreeing is better
    evidence than a widget list.

| the scan rung, 44 forms | |
| --- | --- |
| recall | **0.861** |
| precision, every extra blank charged | 0.705 |
| precision once the author's silence stops counting | **0.900** |

Only **69 of 1,923** are blanks the scan alone sees - the real artefacts.

## The 69 the scan alone sees (2026-09-28)

| | count |
| --- | --- |
| an instruction sentence | 17 |
| short captions and footers | 17 |
| **off the edge of the page** | **14** |
| the BC registry contact block | 13 |
| a form title or statute line | 6 |

87. **A sentence does not stop at the edge of the blank.** The registry
    header's address block runs across the page; the fragment inside one
    rule ("9V3 Victoria BC V8W 3E6") passed for a caption. The prose test
    grows the run on scans only - on vector pages it cost 7 real blanks for
    4 wrong ones.
88. **Nothing is written in the margin.** Of 2,991 author boxes, NOT ONE is
    within 14pt of the top or bottom of its page; a scan's border made 14.

| the scan rung, 44 forms | before | after |
| --- | --- | --- |
| blanks only the scan sees | 69 | **51** |
| strict precision | 0.705 | **0.713** |
| precision once the author's silence stops counting | 0.900 | **0.911** |
| recall | 0.861 | 0.860 |
| vector rung (unchanged by design) | 0.842 / 0.772 | 0.842 / 0.772 |
| PDF corpus | 1.000 / 0.987 | 1.000 / 0.988 |

Of the 51 left, 36 are prose the vector rung rejects with signals a scan does
not have (capitalisation, stroke weight, exact word positions) - a property
of scanning, and the gap between the rungs shows it: 0.911 against 0.854.

## The last seventeen (2026-09-28)

| | count | |
| --- | --- | --- |
| "Yes [] No []" rows on the Halifax form | 10 | a reader defect, fixed |
| a title in capitals, a footer, a subtitle | 5 | prose a scan cannot tell from a caption |
| "Do not use this area" on the CRA T2 | 2 | an office-use block |

89. **A tick box against the left edge answers the row.** The channel skipped
    a cell with a tick box inside it; "Yes [] No []" puts the box beside the
    rule instead, and the scan offered the space next to each one.

| the scan rung, 44 forms | before | after |
| --- | --- | --- |
| blanks only the scan sees | 51 | **43** |
| strict precision | 0.713 | **0.718** |
| precision once the author's silence stops counting | 0.911 | **0.916** |
| recall | 0.860 | 0.860 |
| vector rung | 0.842 / 0.772 | 0.841 / 0.772 |

The remaining 43 are one in forty-four of what the scan finds: titles and
instructions that the vector rung rejects using the exact layout the form
set, which OCR does not preserve.

## The 81 both rungs agreed on (2026-09-28)

| | count |
| --- | --- |
| **the BC registries' title band** ("ANNUAL REPORT" / "SOCIETIES ACT, section 73") | 22 |
| a registry contact or instruction block | 14 |
| the RC4288's printed reasons table | 11 |
| the co-op inspection checklist | 8 |
| footers, form codes and odds | 26 |

90. **A rule under a statute line is a title band.** The caption the channel
    recovers is the form's NAME, so the statute line has to be read from the
    band - a test on the label alone matched nothing.

| | before | after |
| --- | --- | --- |
| vector strict precision | 0.772 | **0.776** |
| vector precision, honest denominator | 0.854 | **0.859** |
| vector recall | 0.842 | 0.841 |
| both-rungs-agree blanks | 81 | **69** |
| scan precision, honest denominator | 0.916 | **0.917** |
| PDF corpus | 1.000 / 0.988 | 1.000 / 0.988 |

The reasons table and the checklist are NOT defects: they are ruled on every
line, a person can write in them, and two independent readers say so. The
author chose tick boxes.

## Two bars for prose (2026-09-28)

91. **The prose-across-a-blank bar differs by rung**, measured on 50 forms:
    at 120 characters the vector reading loses 6 real blanks to remove 11
    wrong ones; at 170 it loses none and removes 4. Scans keep the lower bar
    because OCR splits the sentence and the other rejections are unavailable.

| | before | after |
| --- | --- | --- |
| vector strict precision | 0.776 | **0.777** |
| vector precision, honest denominator | 0.859 | **0.860** |
| vector recall | 0.841 | 0.841 |
| PDF corpus | 1.000 / 0.988 | **1.000 / 0.989** |
| scan rung | 0.860 / 0.917 | 0.860 / 0.917 |

## What the web number was measuring (2026-09-29)

The ungated coverage of 0.806 decomposed - 167 refusals:

| | count |
| --- | --- |
| **the page hides this field by its own conditions** | **150** |
| on a later step | 7 |
| the control was replaced after the form was read | 4 |
| a date or time picker | 4 |
| the page never rendered the form | 1 |
| cannot be brought into view | 1 |

92. **Nine tenths of the shortfall is the form's own conditions.** The
    bursary form's 22 hidden fields appear only once one of six tick boxes
    is ticked, and the stand-in applicant answers "no" to every box.
    Verified: bc-crns shows 26 of 50 fields and Forma writes 25; cbt-contact
    shows 9 and Forma writes 9; ticking the bursary gate reveals the field
    behind it at once.

| the ungated subset, 17 forms | |
| --- | --- |
| accuracy | **1.000** |
| coverage over every field found | 0.806 |
| fields the page hides | 150 |
| **coverage over the fields it does show** | **0.976** |

## The 17 non-condition web refusals (2026-09-29)

| | count | verdict |
| --- | --- | --- |
| a later step the form would not advance to | 7 | page-truth (replay cannot complete the widget handshake) |
| a control the page replaces after reading | 4 | page-truth |
| a date or time picker | 4 | page-truth (deliberate refusal) |
| the page never rendered the form | 1 | page-truth |
| a control outside its own viewport | 1 | **does not reproduce** |

93. **The United Way form's two required mirrors cannot be filled in
    replay.** Calling the widget's own JFCustomWidget.sendData() from inside
    each frame leaves them empty too: the parent-side runtime that writes a
    widget's value into its mirror does not run offline.
94. **A control 1,359pt down a 150pt-tall iframe IS reachable.** Forma ticks
    it and reads back True; the sweep's refusal was timing.

Web corpus: 29 forms (17 ungated), accuracy **1.000**, coverage 0.806 over
every field found and **0.976** over the fields the page shows. Refusals that
are the reader's own limits: **0**.

Not exhausted: 12 of the 29 forms are gated and score nothing, and two of the
classes above are replay artefacts a live page would not have.

## The 12 forms that score nothing (2026-09-29)

| | n | cause, established by probe |
| --- | --- | --- |
| CLOSED by the granting body | 5 | page-truth; now refused by name |
| required widget mirror `q153_typeA` | 4 | replay artefact, same as grant-unitedway-fund |
| a real login wall | 1 | cbt-golden-redi serves no form |
| server-driven wizard | 1 | bcgov-vehicle-disposal: 78 inputs, 2 visible |
| Cards runtime never boots | 1 | rdck-commdev-application |

95. **A closed form resolved to a silent zero-field spec.** Five corpus pages
    are nothing but the granting body's own "applications are now closed"
    notice. Forma now refuses by name and quotes the page; the rule needs a
    closure phrase AND a subject noun in one sentence, and can only fire when
    nothing on the page is fillable.
96. **The harness dropped any form that attempted nothing.** Five forms fell
    out of the denominator with no explanation. The partition is now total and
    prints UNEXPLAINED for anything that is neither live, gated nor closed.
97. **The four REDI forms were filed under the wrong cause.** Their 414
    refusals were blamed on an access code; any string advances the wizard.
    The blocker is one required widget mirror the replay cannot populate.

421 of the web corpus's refusals - 7 United Way + 414 REDI - are ONE cause:
the JotForm parent-side widget runtime not running in a saved page. None is
the reader.

## Columbia Basin Trust, first-party (2026-09-29)

`cbt-cultural-fire-worksheet.pdf` - CBT's Application Worksheet for the
Cultural and Prescribed Fire Program, from ourtrust.org `sdc_download/92140`.
CBT publishes it as **.docx**; the PDF in the corpus is rendered locally
(textutil -> HTML -> Chromium). CBT's wording and structure, my pagination -
it is not a CBT-issued PDF and is not labelled as one. Source .docx kept at
`attachments/cbt-cultural-fire-worksheet.source.docx`.

| | |
| --- | --- |
| blanks found | 43 |
| written / verified | 18 / 18, accuracy 1.000 |
| coverage | 0.419 |

All 25 refusals are ONE cause: a 31-character synthetic value into budget
cells 33-73pt wide. Forma refuses rather than truncating. Re-filled with a
realistic cell value: **43/43, 0 refused**.

The only CBT document published as a PDF, CBDC_EOI2018_Final.pdf, is a
9-page Request for Expressions of Interest with 0 ruled blanks and 0
underscore runs - prose, not a form.

98. **Closure rule scored off-corpus.** 8/8 held-out closure wordings caught
    (Google Forms, Typeform, SurveyMonkey), 8/8 live-form negatives left
    alone. Pinned as parametrised tests.

## Caption interleaving (2026-09-29)

`caption_check.py` - 63 forms of the self-twin reference, no ground truth
needed: a caption is scrambled iff its words span >1 printed row AND their
x-order differs from reading order.

| caption reads | 10,654 |
| --- | --- |
| spanning >1 printed row | 1,087 (0.102) |
| INTERLEAVED | **1,019** (0.096 of all, 0.937 of multi-row) |
| reordered by the fix | 993 |

99. **Caption words were ordered by x alone.** No row grouping existed, so a
    band spanning two printed lines interleaved them. 94% of all multi-row
    captions were scrambled. `_join` now reads row by row, then across; a
    single-row band is byte-identical to before.
100. **The banner rule deleted three real T2 boxes.** Once three cells of one
     schedule row shared their (correct) caption, the heading-band rule took
     them for a banner. A banner spans the page, so the rule now requires the
     group to span half the page width.

Self-twin: recall 0.841 -> **0.843**, strict precision 0.777 -> 0.774, honest
precision 0.860 -> **0.860**. Scan rung moves by one box (recall 0.8601 ->
0.8595, honest precision 0.9173 -> 0.9166).

## Width-appropriate values (2026-09-29)

101. **A blank's width was never stated before the question.** The channel
     refuses at write time; `FormField.max_length` now carries what fits,
     estimated at the 5.5pt floor (`meta["width_limit"]` marks it an estimate,
     not an authored /MaxLen). CBT worksheet 0.419 -> 1.000.
102. **"fields found" printed `attempted`.** Anything declined before writing
     left the denominator with itself. Both are printed now.
103. **The provider exempted any field NAMED month/day/year from the
     fit-the-box rule.** "Monthly or Quarterly" got a 31-character answer.
     Only ISO-shaped values are exempt now.
104. **`_truth()` let one persona value map to one fact.** A shared value let
     the later key overwrite the earlier, charging harvest with a mis-key for
     picking the other good fact. Values now carry every fact they could
     come from.
105. **The provider filled "Date of Event" with date.today.** Date fields now
     get the persona's matching date.

PDF corpus: **5,189 found / 5,113 attempted / 5,120 written / 5,120 verified**,
accuracy **1.000**, coverage **1.000** over attempted and **0.987** over found,
**0** write-time refusals. The 69 declines are authored limits: 32 AcroForm
/MaxLen combs, 19 signatures, 18 tick boxes.

Masking audit (whole corpus read both orderings): section-divider rejections
166 vs 166, fields 5,512 vs 5,512, forms differing 0, duplicate-label
collisions 1,847 vs 1,849. Nothing else was masked by the scramble.
Harvest: **0 mis-keys of 2,520 checkable**.

## The web rung's author-widget reference (2026-09-29)

`webtwin_check.py` - the web twin of `selftwin_check.py`, run over the 12
forms the fill harness scores nothing for. Ground truth is the author's own
DOM controls, censused independently of Forma's extractor and matched on a
per-element marker.

| author-declared controls | 556 |
| --- | --- |
| Forma offered | 553 |
| matched | **553** |
| accuracy over fields FOUND | **0.995** |
| ... over the forms Forma reads | **1.000** |
| accuracy over fields ATTEMPTED | **1.000** |

The 3 not found are a login wall's own log/pwd/rememberme on cbt-golden-redi
- real controls, not the form - scored apart and printed both ways.

106. **The reference counted read-only controls as questions.** The REDI
     forms compute project number, total expenses and unused balance; 4 boxes
     per form were charged against the reader. Excluded now, as `disabled`
     already was.
107. **The reference read a different page state than the fill numbers.**
     rdck-commdev-application declares 37 controls before init and 82 after.
     It now runs the harness's init.
108. **The reference matched on names.** forms2.gov.bc.ca names 33 separate
     question boxes `q`; they collapsed to one signature, turning 37 fields
     into 5 and hiding both over- and under-offer behind a perfect score.
     Matching is per-element now.

## bcgov-vehicle-disposal, taken apart (2026-09-29)

| controls in the saved page | 37 |
| --- | --- |
| copies of the site search box (33 separate <form>s, action /gov/search) | 33 |
| the site feedback form (/gov/feedback) | 3 |
| controls belonging to MV2704, the form the page is FOR | **1** |

109. **Forma offered a site search box as a form field, 33 times.** A form
     action shared by 3+ distinct <form> elements is site chrome. Counted by
     form ELEMENTS, never by fields - counting fields discarded every REDI
     page whole in the first draft.
110. **The reference counted that same chrome as ground truth**, so a reader
     offering all 33 scored 1.000 against them. Two errors cancelling.
111. **The reference scored the login wall apart when FORMA refused the
     page** - letting the reader set its own denominator. The census now
     judges walls (a password field in the same form) and chrome (the repeat
     count) on its own authority. The wall count is unchanged at 3; only one
     of the twelve pages has one, because cbt-golden-redi's snapshot IS the
     login screen.

Remainder: of MV2704's questions exactly 1 control exists in the document;
the rest are ABSENT, not hidden - Orbeon renders each step server-side. The
reader reaches 0 of 4, and what a live applicant would see needs a live run.

Web reference now: author-declared 523 | offered 520 | matched 520 |
**0.994 over fields FOUND**, 1.000 over the forms Forma reads,
**1.000 over fields ATTEMPTED**.
Ungated web: coverage 0.806 -> **0.817** raw, 0.976 -> **0.971** over shown
fields, because 4 values Forma used to write were chrome.

## rdck-commdev-application, taken apart (2026-09-29)

It does not declare 82 controls. It declares **41**. Frame 1 is named
`customFieldFrame_75` - a custom-widget iframe whose src resolves back to the
page, so the browser loads a second complete copy of the form inside the
first. The two frames' control name-lists are identical, element for element.

| declared by the author (de-duplicated) | **41** |
| --- | --- |
| found / offered | 41 (1.000) |
| attempted | 40 |
| declined before writing | 1 (q31_signatureOf, a hand signature) |
| written | 0 |
| **absent from the document** | **0** |
| **present but refused** | **40** |

Mechanism: every control has a zero bounding box because their common
ancestor, the `.jotform-form` element, is `display:none` - JotForm's Cards
runtime never boots offline, so no card is rendered. "Start Filling" clicks
and nothing appears. Refusing to type into a control nobody can see is
correct; the gap is the replay.

112. **A document that contains itself was read twice.** Forma offered 82 for
     41 and would have asked a person every question twice. A frame repeating
     a document it already sits inside is recursion; only an ANCESTOR match
     counts, since two sibling iframes on one URL may be two real copies.
     Pinned by `examples/self_embed.html`, verified to fail without the fix.
113. **The reference inherited the reader's frame list.** `census()` walked
     `ch._frames`, so the denominator followed the moment the channel skipped
     a frame. It walks `page.frames` with its own ancestor rule now - the
     third time this correction has been needed (walls, chrome, frames).

Web reference: author-declared **482** | offered 479 | matched 479 |
**0.994 over fields FOUND**, 1.000 over the forms Forma reads,
**1.000 over fields ATTEMPTED**.
Web corpus total fields 1,365 -> **1,325**; the ungated headline is unchanged
(0.817 raw, 0.971 over shown fields) because this form is gated.

## The reference audits its own independence (2026-09-29)

Three times the reference counted something the reader also got wrong and the
errors cancelled into 1.000: the 33 search boxes, the login wall scored apart
*because Forma refused*, and the self-embedded frame read from Forma's own
frame list. Waiting for a fourth is not a method.

| hazard | today |
| --- | --- |
| denominator moves when resolve() runs | **0** of 12 |
| fields collapsing onto one element (inflates precision) | **0** |

114. **The independence audit is now printed every run** as `clean` or
     `SUSPECT`. The collapse hazard is real, not hypothetical:
     forms2.gov.bc.ca turned 37 fields into 5 signatures, and that is what a
     perfect score looked like from outside. Pinned by a test that doubles a
     spec's fields and asserts the collapse is seen.

Named and not measurable away: the census only sees controls that exist when
it runs, so a lazily-rendered page is read at one moment by both sides - a
shared blind spot rather than a cancelling error.

## The PDF reference's independence (2026-09-29)

`pair()` is strictly one-to-one, so the collapse that inflated the web figure
cannot happen here, and author boxes come from PyMuPDF's widget table, never
from Forma's channel. But the denominator DOES move: selftwin keeps only
pages where both sides found something, so a page Forma reads badly takes the
author's boxes with it.

| self-twin recall | |
| --- | --- |
| over fields ATTEMPTED (pages Forma read) | **0.843** |
| over fields FOUND (every box the author drew) | **0.838** |

115. **19 author boxes of 2,991 were dropped because Forma found nothing on
     their page** - mackenzie 11 of 82, halifax 4 of 41, nanaimo-culture 2,
     nanaimo-event 2. Both denominators print every run with an
     `independence audit` line reading COUPLED. 0.838 is the figure to quote.
116. **The scan reference is NOT coupled**: scanauthor bounds its denominator
     by a constant (the 2 pages it rasterises), not by what Forma found.
     Recall 0.860 / honest precision 0.917 stand.

Pinned by tests that build a PDF with the same widget drawn twice and assert
the duplication is seen, that distinct widgets are not called duplicates, and
that count the page-filter shrinkage on synthetic input.

## The web ruler's frozen denominator (2026-09-29)

`webtwin_baseline.py` counts each stored snapshot's author-declared controls
in a plain Playwright context with no WebChannel, no harness init and no
Forma. Frozen into `webtwin-baseline.json` and committed; later runs score
against the constant and report movement in BOTH directions.

| frozen denominator (no reader involved) | **482** |
| --- | --- |
| Forma offered / matched | 479 / 479 |
| accuracy over the FROZEN denominator | **0.994** |
| accuracy over fields ATTEMPTED | **1.000** |

Beside the standing figures: PDF self-twin recall **0.838** over fields
found, scan recall **0.860**, scan honest precision **0.917**.

117. **My route handler dropped Playwright's `request` parameter**, so the
     request bound to `body` and every routed request stalled - which looked
     like a browser that would not start (20 min at 0% CPU, no Chromium).
118. **The first frozen constant was a flake**: 80 controls for
     rdck-redi-reporting-2024, 81 on every run since. The census now counts
     until the number repeats 3 times running; two freezes are byte-identical.
     Freezing a flake is worse than not freezing, because it looks
     authoritative.
119. **The audit reports growth as well as shrinkage.** It read
     `SUSPECT: growth 1` on the flake, which is how the flake was caught.

## The scan ruler's frozen denominator (2026-09-29)

`scanauthor_baseline.py` counts author-declared boxes for the constant page
set and freezes them to `scanauthor-baseline.json`.

| frozen denominator (no reader involved) | **1,573** over 44 forms |
| --- | --- |
| recall over the FROZEN denominator | **0.860** |
| precision once the author's silence stops counting | **0.917** |

Alongside: web **0.994** over its frozen 482, PDF self-twin **0.838** over
fields found.

120. **Audited the whole repo for "a sample that looks authoritative
     forever".** The *-results.json files are outputs, not truth; history is
     a log; the real exposure was browser-derived counts baked into test
     assertions. All 29 web snapshots were resolved 3x: **0 flap**. Forma's
     reading is deterministic; the flake was a census counting before the
     page finished.
121. **The scan baseline imports nothing from forma, even transitively** -
     twin_check loads FlatPdfChannel at import, so the widget read is
     duplicated on purpose. Pinned by parsing the module's imports.
122. **settled() REFUSES a number that never repeats** rather than freezing
     it. Tested with a count engineered never to settle.
123. **PAGES now lives in two modules**; a test asserts they match, since a
     constant anchoring the wrong page set measures nothing.

## Stale-baseline checks in the suite (2026-09-29)

Pinning a denominator creates a new way to be wrong: the constant stays put
while the corpus moves under it, and every audit keeps reading `clean`.

| check | how | cost |
| --- | --- | --- |
| scan denominator vs corpus | recount every PDF, compare exactly | 2.8s |
| scan corpus fingerprint | sha256 per PDF vs stored digest | instant |
| web denominator vs snapshots | sha256 of the 12 snapshots + widget files | instant |

124. **Both baselines now carry a digest of their inputs.** The scan side is
     recounted outright (cheap); the web side checks inputs, since a
     re-census is twelve browser launches.
125. **All three checks were proven to FAIL** on an injected drifted count, a
     changed PDF and a changed snapshot, and to pass once restored.
126. **A test that parsed the baseline JSON directly broke** when the file
     gained a `corpus` key. It reads through `load()` now.

## The flat channel's rules, named and ablated (2026-09-29)

All 22 blank-detection decisions are one enumerable set
(`forma.channels.flat_rules.RULES`), each gated in flat.py by `on(name)`.
Extraction proven behaviour-neutral: 120 documents, 5,742 fields, 0 differing.

`ablation_check.py` switches each rule off on the REAL-FORM corpus - the 3
labelled CRA twins (450 author boxes) plus the footprint on all 20 real flat
PDFs - and attributes the difference. Every rule on: 430/450, recall 0.956,
honest precision 0.838.

**6 PAY, 5 TRADE, 2 COST, 9 SILENT** (full table in DESIGN.md §10.84).

127. **Three rules are net-negative on the labelled real forms**:
     narrowest-first (-6), banner (-4), twin-line (-1). Reported, not
     removed - 3 CRA forms is thin ground, and banner was written for rc1-e.
128. **Nine rules are SILENT on the only labelled real forms there are.** For
     them the real-form accuracy claim rests on nothing labelled.
129. **Honest phantom scoring changed a verdict**: cell-divider-cut looked net
     -20 raw; 29 of its 40 phantoms were the author's silence; net +9.
130. **The suite re-ablates on every run** (~1 min, parallel) and fails if a
     rule accounts for fewer real boxes or more phantoms. Proven with a real
     injected regression in stroked-cell-floor (+51 -> +43, total 430 -> 422).

## Three real grant forms, end to end (2026-09-29)

`realforms_sweep.py` fills CBT, GoC (SSHRC, printed) and BC Gov forms with the
policy users actually get, then checks where the ink landed.

131. **The optional-question cap was a cliff that fired on every real PDF.**
     No real PDF sets the required flag, so everything read as optional and
     >60 unknowns meant NONE asked: SSHRC 3 of 233 filled. As shipped, the
     corpus covered **0.327** of its fields; the harness (cap lifted) said
     0.987. Fixed narrowly - the cap only acts where the form marks something
     required. Harness gained `--as-shipped`; both modes now read 0.987.
132. **The self-twin reference was blind to over-offer on pages the author
     boxed nowhere** - its page filter's precision side. 31 SSHRC values sat
     there, invisible.
133. **Forma filled in SSHRC's instructions**: "KRAS" into a worked example,
     "S0071882" on a section rule. New rule `instruction-page`: a page is
     judged against its OWN document's form pages (ratio 13, plateau 12-15).
     42 phantoms removed, 2 real boxes lost across the printed forms; SSHRC
     placement 0.707 -> 0.818. Real-form ablation verdict: TRADE, net -1 (the
     CRA twins see its cost, not its benefit) - recorded as measured.

| as shipped | fields found | written | verified | accuracy | coverage/found |
| --- | ---: | ---: | ---: | ---: | ---: |
| PDF corpus, 70 documents | 5,186 | 5,117 | 5,117 | **1.000** | **0.987** |

BC Government leg: no BC Government grant application exists in the corpus;
a registry form stands in, labelled as not a grant.

## The 69 found-but-unwritten fields, one by one (2026-09-29)

| | n | verdict |
| --- | ---: | --- |
| genuine signature widgets | 16 | deliberate - Forma never signs |
| Adobe Sign placeholders | 2 | deliberate - same rule |
| CRA date combs left blank | 32 | real miss |
| tick boxes handed a text suggestion by Forma | 18 | real miss |
| a checklist tick box read as a signature | 1 | real miss |

134. **Date combs**: Forma's date shaping only knew separated patterns, so
     "2026-09-26" (10) met a YYYYMMDD comb (8) and was left blank. It now
     reshapes to the order the field states - only explicit "<part> N digits"
     pairs or a format token in the name, and only when widths add up.
135. **The PDF channel cut tooltips at 200 characters**, and the CRA puts the
     format spec last. The full tooltip is kept in field metadata.
136. **Forma suggested text facts for tick boxes** (the org name for "BC
     Company", an email for "No email"). A suggestion the field cannot hold
     is now withdrawn, extending the existing too-long rule.
137. **A checklist tick box mentioning "signature" was skipped as one.** A tick
     box cannot be signed.

As shipped, 70 real PDFs: 5,186 found, **5,168 written and verified**,
accuracy **1.000**, coverage over found **0.997**; the 18 unwritten are all
genuine signatures. Web corpus unchanged by these fixes.

What 0.997 is NOT: the share of an application completed. Its denominator is
what Forma found (blank recall 0.951 on the real twins, 0.889 across printed
forms), "verified" is not "correctly placed" (0.818 on printed SSHRC), and the
answers come from a stand-in. The completion figure to quote is ~0.8-0.9.

## Coverage gap, re-run after the fixes (2026-09-29)

`coverage_gap_check.py` compares a fresh `harness.py --as-shipped` run with
`coverage-gap-baseline.json`, the 69 fields found-but-unwritten BEFORE the
§10.87 fixes, field by field:

| pre-fix class | n | now |
| --- | ---: | --- |
| deliberate: Forma never signs | 18 | still dropped, deliberately |
| real miss: date comb | 32 | **fixed** |
| real miss: text suggestion on a tick box | 18 | **fixed** |
| real miss: tick box read as a signature | 1 | **fixed** |

Coverage over fields found: **0.987 -> 0.997** (5,168 of 5,186 written and
verified). Real misses still open: **0**. Fields unwritten now that were not
on the pre-fix list: **0**. (The "identical" figures reported alongside were
the web corpus, re-run only to confirm the core fixes did not disturb it.)

## The unseen-form test: a named, honest gap (2026-09-29)

**What was wanted.** The fleet asked for one real form from a body outside
Columbia Basin Trust, the BC Government and the Government of Canada - a
document no run has ever seen - filled end to end through the flat channel,
to find out what it breaks.

**Why it has not happened.** Acquiring a genuinely new document is reserved
to the maintainer by the no-live-fetch rule above. Nothing already on disk qualifies:
the stray PDFs from earlier sessions are printed web pages, a Nanaimo grant
already in the corpus, and RDCK guides and project lists. The one-line ask -
*approval to fetch ONE unseen grant application PDF from a non-CBT / BC Gov /
GoC grant or non-profit body, save it once, and score only the saved copy* -
**has been sent and is awaiting her reply.** It is parked here so it is not
asked again. (An earlier ask, for a BC Government grant application, is also
unanswered.)

**What the numbers therefore mean.** Every figure in this README is measured
on the SEEN corpus only: 0.997 coverage over fields found on the 70 real
PDFs, the web corpus unchanged at 0.817 raw / 0.971 over shown fields. None
of it has been tested against a form Forma has never met, and it should not
be quoted as if it had.

**The lane is ready.** The moment a document exists locally - fetched once
with maintainer approval, or dropped in manually - one command runs it:

    .venv/bin/python corpus/unseen_form.py path/to/form.pdf

It copies the file into `corpus/pdf-incoming/` (quarantine: not part of the
70-document corpus until deliberately moved into `corpus/pdf/`), fills it
through the flat channel with the policy users actually get (a fillable PDF
as a printed copy, placement-scored against its own widgets), and prints
fields found / written / verified / refused / declined with coverage beside
the 0.997 baseline.

It cannot touch the network: the run executes inside `no_network()`, which
patches the socket module's entry points AND arms an audit hook that refuses
every socket connect / send / name lookup raised from C and every process
spawn, recording each attempt. The first version, patches only, was tested
negatively against a local listener and leaked on UDP `sendmsg`, a C-level
`_socket` connect and a child process (DESIGN.md §10.100); the hook closes
all three. A URL argument is refused outright. A run that attempted the
network exits 3 and says so, even if the refusal was swallowed somewhere
inside and the fill otherwise "succeeded" - proven by injecting a hidden DNS
lookup. `tests/test_unseen_lane.py` (17 tests) pins all of it, including a
negative test of every route against a listener on 127.0.0.1.

## Perturbation sweep: the saved corpus, scanned (2026-09-29)

`mutation_sweep.py` - 70 saved PDFs x 2 seeded scan variants = **140 variants**,
offline, first two pages each, clean baseline re-measured on the same cut.

| | coverage | delta | retained in place |
| --- | ---: | ---: | ---: |
| clean (whole docs / same cut) | 0.997 / 0.997 | - | 1.000 |
| scan-200 | 0.985 | -0.012 | **0.822** |
| scan-150 | 0.990 | -0.007 | **0.770** |

Coverage hides the drop; retention shows it: a scanned copy loses 18-23% of
what a clean read writes in place.

138. **The scan verifier refused legible values** (raw-crop OCR read the rule
     and noise, not the ink). Now reads back only the ink it added.
139. **Overprint guard**: prior non-rule print under the value's footprint,
     limit 0.12 (real blanks <= 0.081). A glyph-collision first draft did not
     work and was replaced.
140. **The saved file kept ink the report said was not written.** Output is
     rebuilt from the pristine page with only verified marks.
141. **read_field echoed our own ink back on failure** (introduced by 138,
     caught by the test for 140) - a rejected overprint counted as verified.

OPEN (strict xfail): faint hairline cell dividers lost on scans - rows arrive
uncut. Weakest class: registry forms with hairline-divided cells. Biggest
delta: bc-coop-incorporation, 68 -> 9 retained at 200 dpi.

## Faint dividers recovered on scans (2026-09-29)

142. **The scan reader had no faint-VERTICAL detector.** `hairlines()` only
     finds lines darker than the paper above/below. `vhairlines()` is the
     same function on the transposed image, used only as divider evidence
     (rule `faint-dividers`, scan only). bc-coop-incorporation @200 dpi:
     **9 -> 52 of 68** retained in place.
143. **Correction to §10.88:** the NAME | SIGNATURE failure was NOT the same
     root cause. That row was already cut; the word SIGNATURE bled 5pt across
     the divider through 8pt of caption slack. On scans a caption must now
     overlap the slot's own span. Each fix proven by removal on its own.

Both former strict xfails pass as ordinary, tightened tests. Scan reference
recall 0.860 -> **0.913** (precision 0.716 -> 0.715); sweep retained in place
scan-200 0.822 -> **0.893**, scan-150 0.770 -> **0.849**. Vector path
byte-identical over 120 documents; clean corpus unmoved at 0.997. Biggest
single-document delta now: bc-com-incorporation @150, 22 of 40 kept.

## Environment gap: Playwright's browser is missing (2026-09-29)

`~/Library/Caches/ms-playwright` was deleted outside the session. 315 tests
pass with the browser-dependent ones deselected; 63 fail only because Chromium
is absent (59 web, 3 session, test_doctor). Restoring it
(`playwright install chromium`) is a network download and requires maintainer approval. Web
figures stand as last measured and have not been re-run since.

**Correction (2026-09-30, DESIGN.md §10.103): replays were never isolated.**
The channel only fulfilled URLs a snapshot captured; everything else went to
the live network - 1,008 requests across 23 snapshots on a harness run,
including trackers and Jotform event endpoints, and 29 (28 third-party) from
the web tests when run against Chrome in §10.102. Replays are now isolated in
both the router and the network stack, proven against a local listener. The
web figures quoted elsewhere in this file (0.817 raw / 0.971 over shown) were
measured with the live internet filling the snapshots' gaps; **isolated, they
are 0.600 raw / 0.649 over shown, accuracy still 1.000.** Restoring them means
capturing the missing assets - a fetch, and the maintainer's call.

**Closed without the download (2026-09-30, DESIGN.md §10.102).** Playwright
can drive the Google Chrome already installed here (154.0.8037.58) through
its `chrome` channel. `src/forma/browser.py` tries the bundled Chromium
exactly as before and, only on "Executable doesn't exist", stands in the
system Chrome; `FORMA_BROWSER_CHANNEL` overrides (`chromium` forces the
bundle, anything else names a channel). The web channel, `forma doctor` and
`webtwin_baseline.py` use it; `websnap.py`, the live fetcher, is untouched.
All 63 now pass against Chrome - suite 461 passed, 0 failed - and forcing the
bundle back brings exactly those 63 failures back. The Chromium install ask
is still parked with the maintainer and no longer blocks anything. The web corpus
figures have still not been re-run: replaying snapshots has not yet been
shown to be unable to reach the network, and live runs are off.

## Captions-only rows (2026-09-29)

On clean printed copies, 211 author cells across 24 forms are lost because one
printed rule carries several captions (LAST NAME | FIRST NAME | MIDDLE NAME)
with no divider, and the flat reader offers it as one blank. Plus 50 cells in
divided rows that still arrive uncut. OPEN - pinned by a strict xfail on the
real bc-com-amalgamation row, with a guard that it fails for the stated
reason. The flat reader's largest known loss.
