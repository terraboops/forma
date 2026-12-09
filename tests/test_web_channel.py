"""forma-browser against a deliberately hostile real page (examples/hard_form.html).

Covers the Risk #1 list: React-style controlled inputs, shadow DOM, a
same-origin iframe, radios, checkboxes, selects, and a custom div-combobox that
must be refused rather than faked.
"""
import pytest
from pathlib import Path

from forma.channels.base import ChannelError
from forma.channels.web import WebChannel
from forma.core import Forma, MappingAnswers
from forma.model import FieldKind

ANSWERS = {
    "organizer": "Riverside Arts Society",
    "contact_email": "hello@example.org",
    "contact_phone": "250-555-0142",
    "event_name": "Riverside Summer Parade 2026",
    "event_date": "2026-07-18",
    "attendance": "1200",
    "venue": "Baker Street",
    "road_closure": "Yes",
    "alcohol": "no",
    "description": "Annual summer parade down Baker Street.",
    "emergency": "Avery Lindqvist",
    "frame1.ins_policy": "POL-99321",
}


@pytest.fixture
def form_url(server):
    return f"{server}/hard_form.html"


def test_resolve_finds_fields_across_shadow_dom_and_iframes(form_url):
    ch = WebChannel()
    ch.open(form_url)
    try:
        spec = ch.resolve()
        keys = {f.key for f in spec.fields}
        assert "emergency" in keys                 # inside a shadow root
        assert "frame1.ins_policy" in keys         # inside an iframe
        assert spec.title == "Nelson Special Event Permit Application"
        by = {f.key: f for f in spec.fields}
        assert by["venue"].options == ["Civic Hall", "Lakeside Park", "Baker Street"]
        assert by["road_closure"].label == "Road closure required?"
        assert by["road_closure"].options == ["Yes", "No"]
        assert by["organizer"].required and not by["contact_phone"].required
        # A drawn combobox is read as a select now - its options come from the
        # listbox it controls - but an INERT one (no listbox, no input) is
        # still refused rather than faked. See the widget tests below.
        assert by["Ward (custom widget)"].kind is FieldKind.SELECT
    finally:
        ch.close()


def test_controlled_input_survives_the_render_loop(form_url):
    """The page reverts any value written without genuine input events."""
    ch = WebChannel()
    ch.open(form_url)
    try:
        ch.resolve()
        assert ch.set_field("organizer", "Riverside Arts Society").ok
        ch.page.wait_for_timeout(200)     # let the 30ms revert loop run
        assert ch.read_field("organizer") == "Riverside Arts Society"
    finally:
        ch.close()


def test_naive_value_assignment_would_have_failed(form_url):
    """Proves the fixture is actually hostile - a plain .value write is reverted."""
    ch = WebChannel()
    ch.open(form_url)
    try:
        ch.resolve()
        ch.page.evaluate("document.getElementById('organizer').value = 'Naive Write'")
        ch.page.wait_for_timeout(200)
        assert ch.read_field("organizer") == ""
    finally:
        ch.close()


def test_an_inert_widget_is_escalated_not_faked(form_url):
    """A div with role="combobox" and nothing behind it - no listbox, no
    input - cannot be operated by anyone, and Forma says so instead of
    pretending the value went in."""
    ch = WebChannel()
    ch.open(form_url)
    try:
        ch.resolve()
        res = ch.set_field("Ward (custom widget)", "Ward 3")
        assert not res.ok
        assert "a human has to operate it" in res.error
    finally:
        ch.close()


def test_full_fill_verifies_every_field(lib, form_url):
    r = Forma(lib).run(form_url, MappingAnswers(ANSWERS))
    assert r.report.ok, [ (f.key, f.error) for f in r.report.failures ]
    filled = {res.key for res in r.report.results}
    assert "emergency" in filled and "frame1.ins_policy" in filled
    assert len(filled) == 12


def test_second_fill_asks_nothing(lib, form_url):
    Forma(lib).run(form_url, MappingAnswers(ANSWERS), name="permit")
    r2 = Forma(lib).run(form_url, MappingAnswers({}))
    assert r2.recognized and r2.report.ok
    assert all(p.source.startswith("fact:") for p in r2.plan.to_fill)
    assert len(r2.plan.to_fill) == 12


def test_submit_requires_approval_and_actually_submits(lib, form_url):
    r = Forma(lib).run(form_url, MappingAnswers(ANSWERS), submit=True,
                       on_confirm=lambda _r: True)
    assert r.submitted and r.commit["clicked"]


def test_bad_select_option_is_reported(form_url):
    ch = WebChannel()
    ch.open(form_url)
    try:
        ch.resolve()
        res = ch.set_field("venue", "Nonexistent Venue")
        assert not res.ok
    finally:
        ch.close()


def test_login_page_is_detected_and_refused(server):
    ch = WebChannel()
    ch.open(f"{server}/login_page.html")
    try:
        with pytest.raises(ChannelError) as exc:
            ch.resolve()
        assert "login" in str(exc.value).lower()
    finally:
        ch.close()


def test_file_upload_field(form_url, tmp_path):
    doc = tmp_path / "site_plan.pdf"
    doc.write_bytes(b"%PDF-1.4\n%%EOF\n")
    ch = WebChannel()
    ch.open(form_url)
    try:
        ch.resolve()
        assert ch.set_field("site_plan", str(doc)).ok
        assert ch.read_field("site_plan") == 1
        missing = ch.set_field("site_plan", str(tmp_path / "nope.pdf"))
        assert not missing.ok and "file not found" in missing.error
    finally:
        ch.close()


def test_a_refused_page_does_not_take_the_next_one_down(server, tmp_path):
    """Found by the web corpus: the first page was a login wall, Forma
    refused it correctly - and every form after it died with "Playwright Sync
    API inside the asyncio loop". Only run() had a finally: to close the
    channel, so a failure inside resolve() leaked the browser driver and the
    next sync_playwright().start() could not run."""
    from forma.core import Forma
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    with pytest.raises(ChannelError):
        f.resolve(f"{server}/login_page.html", headless=True)
    # the very next resolve has to work, in the same process
    spec, channel = f.resolve(f"{server}/hard_form.html", headless=True)
    try:
        assert spec.fields
    finally:
        channel.close()


# ---------------------------------------------------------------------------
# Regressions found by the web corpus (corpus/web_harness.py) on real public
# grant forms: JotForm, Ninja Forms, a municipal portal.
# ---------------------------------------------------------------------------

def test_an_input_under_an_overlay_is_still_filled(server):
    """Found on the RDCK reporting form: Forma clicked a field before typing
    into it, click waits for a POINTER target, and a page whose inputs sit
    under a banner made every field burn the full timeout - 8 seconds each
    across 135 fields. fill() needs the element visible, enabled and editable,
    which is what actually matters."""
    import time
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        t0 = time.time()
        res = ch.set_field("organisation", "Kootenay Riverside Arts Society")
        assert res.ok, res.error
        assert time.time() - t0 < 5, "a covered input should not stall the run"
        assert ch.read_field("organisation") == "Kootenay Riverside Arts Society"
    finally:
        ch.close()


def test_a_number_field_refuses_text_with_a_readable_reason(server):
    """Playwright says "Cannot type text into input[type=number]", which reads
    like a Forma bug rather than what it is: the wrong answer for this field."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        res = ch.set_field("participants", "412 Victoria Street")
        assert not res.ok
        assert "only accepts a number" in res.error
        assert ch.set_field("participants", "640").ok
    finally:
        ch.close()


def test_a_masked_phone_is_not_reported_as_a_failed_write(server, tmp_path):
    """The page accepts "250-352-4417" and shows "(250) 352-4417". Comparing
    the punctuation reported every masked field on the form as broken."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/awkward_form.html",
                   MappingAnswers({"phone": "250-352-4417",
                                   "organisation": "Kootenay Riverside Arts Society",
                                   "participants": "640",
                                   "request": "Extension",
                                   "agree": True}),
                   channel_kwargs={"headless": True})
    phone = next(r for r in result.report.results if r.key == "phone")
    assert phone.ok, phone.error
    assert "(250)" in str(phone.read_back)      # the page really did reformat it


def test_a_styled_radio_is_ticked_through_its_label(server):
    """Form builders draw their own control over the real input and leave the
    input underneath, unclickable. check() waits for a hit target that never
    arrives; the label is what a person clicks."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        assert ch.set_field("request", "Extension").ok
        assert ch.read_field("request") == "Extension"
        assert ch.set_field("agree", True).ok
        assert ch.read_field("agree") is True
    finally:
        ch.close()


def test_a_field_on_a_later_step_is_named_not_waited_on(server):
    """A multi-step form keeps its later steps in the DOM but hidden. Forma
    fills one step; the rest have to be reported, not waited for."""
    import time
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        t0 = time.time()
        res = ch.set_field("later", "x")
        assert not res.ok
        assert "not visible on the current step" in res.error
        assert time.time() - t0 < 3
    finally:
        ch.close()


# --- multi-step traversal --------------------------------------------------

def _multistep_answers():
    return {
        "contact": "Avery Lindqvist",
        "phone": "250-352-4417",
        "completed": "2026-09-26",
        "project": "Riverside Winter Concert Series",
        "participants": "640",
        "spent": "18500",
        "notes": "Six free concerts at the Riverside Hall.",
    }


def test_traversal_fills_the_later_steps(server, tmp_path):
    """The web corpus measured step one: 135 of 217 fields sat behind a Next
    button and were never touched."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/multistep_form.html",
                   MappingAnswers(_multistep_answers()),
                   channel_kwargs={"headless": True})
    done = {r.key for r in result.report.results if r.ok}
    assert {"contact", "phone", "completed"} <= done        # step 1
    assert {"project", "participants"} <= done              # step 2
    assert {"spent", "notes"} <= done                       # step 3


def test_traversal_never_presses_submit(server, tmp_path):
    """On the last step the "next" slot IS the submit button. Pressing it
    would send an application to a granting body."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/multistep_form.html",
                   MappingAnswers(_multistep_answers()),
                   channel_kwargs={"headless": True})
    assert result.submitted is False
    assert "SUBMITTED" not in str(result.commit)


def test_a_field_format_hint_is_honoured(server):
    """"(000) 000-0000" and "MM-DD-YYYY" are the form telling you what shape
    it wants. Ignoring it is how a multi-step form refuses to advance: the
    value is right and the punctuation is not."""
    from forma.core import _shaped_for
    from forma.model import FieldKind, FormField

    phone = FormField(key="phone", kind=FieldKind.TEL, placeholder="(000) 000-0000")
    date = FormField(key="d", kind=FieldKind.TEXT, placeholder="MM-DD-YYYY")
    assert _shaped_for(phone, "250-352-4417") == "(250) 352-4417"
    assert _shaped_for(date, "2026-09-26") == "09-26-2026"
    # digits that do not fit the mask are left alone rather than mangled
    assert _shaped_for(phone, "250-4417") == "250-4417"
    assert _shaped_for(date, "next spring") == "next spring"


def test_a_step_that_will_not_advance_reports_the_pages_reason(server, tmp_path):
    """"The form would not advance" is not actionable. The page has already
    rendered the reason next to the offending field."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    answers = _multistep_answers()
    answers["phone"] = " "               # supplied, but the form rejects it
    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/multistep_form.html",
                   MappingAnswers(answers), channel_kwargs={"headless": True})
    stuck = [r for r in result.report.results
             if not r.ok and "could not reach" in (r.error or "")]
    assert stuck, [r.error for r in result.report.results if not r.ok]
    assert "required" in stuck[0].error.lower()


def test_a_drawn_combobox_is_operated_the_way_a_person_operates_it(server):
    """Refusing every "custom widget" was what capped this channel's
    coverage. A drawn dropdown is not exotic - it is what every design system
    ships - and it is operated by opening it and picking the option whose
    text matches."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        spec = ch.resolve()
        stream = next(f for f in spec.fields if f.key == "stream")
        assert stream.options == ["Community Arts", "Heritage", "Recreation"]
        assert ch.set_field("stream", "Heritage").ok
        assert ch.read_field("stream") == "Heritage"
        # and the page's own hidden mirror really was updated
        assert ch.page.input_value("#stream_value") == "heritage"
    finally:
        ch.close()


def test_a_contenteditable_box_takes_text(server):
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        spec = ch.resolve()
        assert next(f for f in spec.fields if f.key == "summary").kind is FieldKind.TEXTAREA
        assert ch.set_field("summary", "Six free winter concerts.").ok
        assert ch.read_field("summary") == "Six free winter concerts."
    finally:
        ch.close()


# --- form-builder widgets served from another origin -----------------------

def test_a_field_inside_a_widget_iframe_is_reachable(server, tmp_path):
    """The RDCK reporting form's second step is gated by a JotForm widget
    served from app-widgets.jotform.io. Refusing that whole class is what
    capped this channel's coverage; the widget's own input is just an input in
    another frame."""
    widget = tmp_path / "widget.html"
    widget.write_text(
        '<!doctype html><meta charset="utf-8"><title>Spreadsheet to Form</title>'
        '<input id="access-code" aria-label="Access code">', encoding="utf-8")
    page = tmp_path / "host.html"
    page.write_text(
        '<!doctype html><meta charset="utf-8"><title>Host</title>'
        '<label for="name">Name</label><input id="name" name="name">'
        '<iframe title="Spreadsheet to Form" src="https://widgets.example/w/">'
        "</iframe>", encoding="utf-8")

    ch = WebChannel(headless=True,
                    route_map={"https://widgets.example/w/": str(widget)})
    ch.open(str(page))
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.key.endswith("access-code"))
        assert ch.set_field(key, "RDCK-2026-0455").ok
        assert ch.read_field(key) == "RDCK-2026-0455"
    finally:
        ch.close()


def test_a_blocking_widget_is_named_in_the_reason(server, tmp_path):
    """"A field is required" is not actionable when the field is a widget.
    The page knows what the widget is called."""
    page = tmp_path / "blocked.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><title>Blocked</title>
      <div class="form-line form-line-error" id="id_153">
        <label>Project number</label>
        <iframe title="Spreadsheet to Form" src="about:blank"></iframe>
        <span class="form-error-message">This field is required.</span>
      </div>""", encoding="utf-8")
    ch = WebChannel(headless=True)
    ch.open(str(page))
    try:
        errs = ch.validation_errors()
        assert errs, "the page's own error was not read back"
        assert errs[0]["widget"] == "Spreadsheet to Form"
        assert "required" in errs[0]["message"].lower()
    finally:
        ch.close()


def test_a_matrix_question_is_one_question_per_row(server, tmp_path):
    """Found on the United Way community fund form: a matrix names its cells
    q49_x[row][col], one radio per cell, so a naive read made every CELL its
    own one-option question - and then answered each of them with the
    organisation's name."""
    page = tmp_path / "matrix.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><title>Matrix</title>
      <table>
        <tr><th>Rows</th><th>Yes</th><th>No</th><th>N/A</th></tr>
        <tr><th>Registered with AGLC?</th>
          <td><input type="radio" name="q49_x[0][0]" value="Yes" id="a0"><label for="a0"></label></td>
          <td><input type="radio" name="q49_x[0][1]" value="No" id="a1"><label for="a1"></label></td>
          <td><input type="radio" name="q49_x[0][2]" value="N/A" id="a2"><label for="a2"></label></td></tr>
        <tr><th>Licence in good standing?</th>
          <td><input type="radio" name="q49_x[1][0]" value="Yes" id="b0"><label for="b0"></label></td>
          <td><input type="radio" name="q49_x[1][1]" value="No" id="b1"><label for="b1"></label></td>
          <td><input type="radio" name="q49_x[1][2]" value="N/A" id="b2"><label for="b2"></label></td></tr>
      </table>""", encoding="utf-8")
    ch = WebChannel(headless=True)
    ch.open(str(page))
    try:
        spec = ch.resolve()
        rows = [f for f in spec.fields if f.key.startswith("q49_x")]
        assert [f.key for f in rows] == ["q49_x[0]", "q49_x[1]"]
        assert rows[0].options == ["Yes", "No", "N/A"]
        assert "AGLC" in rows[0].label
        assert ch.set_field("q49_x[1]", "No").ok
        assert ch.read_field("q49_x[1]") == "No"
    finally:
        ch.close()


def test_a_format_hint_in_the_label_counts_too(server):
    """The RDCK extension request prints its mask in the label, not the
    placeholder - "Organization Phone Format: (000) 000-0000" - and its
    validator refuses Next without the punctuation. Missing that cost every
    field on every later step."""
    from forma.core import _format_hint, _shaped_for
    from forma.model import FieldKind, FormField

    f = FormField(key="phone", kind=FieldKind.TEL,
                  label="Organization Phone Format: (000) 000-0000")
    assert _format_hint(f) == "(000) 000-0000"
    assert _shaped_for(f, "250-352-4417") == "(250) 352-4417"
    # a placeholder still wins when there is one
    g = FormField(key="d", kind=FieldKind.TEXT, placeholder="MM-DD-YYYY",
                  label="Date Format: (000) 000-0000")
    assert _format_hint(g) == "MM-DD-YYYY"


def test_conditional_fields_are_not_called_a_later_step(server, tmp_path):
    """A form with no Next button has no later steps: its hidden fields are
    hidden by its own conditions and would appear only for an applicant those
    conditions apply to. Calling that "a later step" is a lie about why the
    field was not filled."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    page = tmp_path / "conditional.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><title>Conditional</title>
      <label for="kind">Applicant type</label>
      <input id="kind" name="kind">
      <div id="extra" style="display:none">
        <label for="charity">Charity number</label><input id="charity" name="charity">
      </div>""", encoding="utf-8")
    f = Forma(Library(tmp_path / "home"))
    result = f.run(str(page), MappingAnswers({"kind": "Society", "charity": "884215073RR0001"}),
                   channel_kwargs={"headless": True})
    hidden = next(r for r in result.report.results if r.key == "charity")
    assert not hidden.ok
    assert "hidden by the form's own conditions" in hidden.error
    assert "later step" not in hidden.error


def test_a_step_that_animates_in_is_not_a_dead_end(server, tmp_path):
    """The next button worked and the step rendered 400ms later; checking
    once, immediately, reported no progress and wrote off every field beyond
    it."""
    page = tmp_path / "slow.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><title>Slow</title>
      <div><label for="a">First</label><input id="a" name="a"></div>
      <div id="s2" style="display:none"><label for="b">Second</label><input id="b" name="b"></div>
      <button type="button" class="next">Next</button>
      <script>document.querySelector('.next').addEventListener('click', () => {
        setTimeout(() => { document.getElementById('s2').style.display = 'block'; }, 400);
      });</script>""", encoding="utf-8")
    ch = WebChannel(headless=True)
    ch.open(str(page))
    try:
        ch.resolve()
        assert ch.advance() is True
    finally:
        ch.close()


def test_a_styled_choice_is_verified_by_its_value_not_its_casing(tmp_path, server):
    """A styled radio whose label is an empty box reads back as its value
    ("yes") while the option a person sees says "Yes". The page's own casing
    is not a failed write."""
    from forma.core import _values_agree
    from forma.model import FieldKind, FormField

    f = FormField(key="r", kind=FieldKind.RADIO, options=["Yes", "No"])
    assert _values_agree(f, "Yes", "yes")
    assert not _values_agree(f, "Yes", "no")


# --- the parent <-> widget handshake, replayed ------------------------------

def _widget_replay(tmp_path):
    root = Path(__file__).resolve().parent.parent / "examples" / "widget"
    return {"route_map": {"https://widgets.example/w/": str(root / "widget.html"),
                          "https://widgets.example/w/app.js": str(root / "app.js")},
            "host": str(root / "host.html"),
            "page_url": "https://forms.example/report"}


def test_a_replayed_widget_never_builds_its_fields_from_disk(tmp_path):
    """The shape of the bug, stated as a test: a form-builder widget asks the
    page that embeds it for its settings and both sides check the other's
    origin. A page opened from disk has origin "null", the reply never comes,
    and the widget renders an empty container - which is what made 112 fields
    on the United Way form look unreachable."""
    cfg = _widget_replay(tmp_path)
    ch = WebChannel(headless=True, route_map=cfg["route_map"])
    ch.open(cfg["host"])
    try:
        spec = ch.resolve()
        assert not [f for f in spec.fields if f.key.endswith("project")]
    finally:
        ch.close()


def test_the_handshake_completes_when_the_page_is_replayed_at_its_own_url(tmp_path):
    """Serving the saved document AS its own URL lines the origins up, the
    widget gets its settings, builds its field - and Forma fills it and reads
    it back. Nothing is fetched from the form and nothing is sent to it."""
    cfg = _widget_replay(tmp_path)
    ch = WebChannel(headless=True, route_map=cfg["route_map"],
                    serve_as=cfg["page_url"])
    ch.open(cfg["host"])
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.key.endswith("project"))
        assert ch.set_field(key, "RDCK-2026-0455").ok
        assert ch.read_field(key) == "RDCK-2026-0455"
        assert ch.page.url == cfg["page_url"]
    finally:
        ch.close()


def test_the_widgets_value_reaches_the_parents_mirror_and_next_accepts_it(tmp_path):
    """The path this channel could not prove: a widget's value has to land in
    the hidden input the PAGE keeps for it, because that - not anything
    inside the frame - is what the step is validated against. Proven on the
    real United Way replay (q25_typeA25, q26_typeA26 and q33_typeA33 all fill
    and the step advances); this is the same path in miniature."""
    cfg = _widget_replay(tmp_path)
    ch = WebChannel(headless=True, route_map=cfg["route_map"],
                    serve_as=cfg["page_url"])
    ch.open(cfg["host"])
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.key.endswith("project"))
        assert ch.page.input_value("#mirror") == ""     # nothing mirrored yet
        assert ch.advance() is False                    # so the step refuses
        assert "required" in ch.validation_errors()[0]["message"].lower()

        assert ch.set_field(key, "RDCK-2026-0455").ok
        ch.page.wait_for_timeout(200)
        assert ch.page.input_value("#mirror") == "RDCK-2026-0455"
        assert ch.advance() is True                     # and now it accepts
        assert "budget" in ch.visible_keys()
    finally:
        ch.close()


def test_a_replay_must_not_swallow_the_widgets_own_script(tmp_path):
    """A route that matches the widget document by PREFIX also matches
    "app.js" underneath it, serves the HTML in its place, and the widget dies
    on "Unexpected token '<'" with an empty container. That is what made four
    JotForm widgets on the United Way form render nothing."""
    cfg = _widget_replay(tmp_path)
    # the document route alone - exactly the shape that used to over-match
    ch = WebChannel(headless=True,
                    route_map={"https://widgets.example/w/":
                               cfg["route_map"]["https://widgets.example/w/"]},
                    serve_as=cfg["page_url"])
    ch.open(cfg["host"])
    try:
        # app.js is NOT in the route map, so it 404s rather than being served
        # the page's HTML: the widget still builds nothing, but the reason is
        # an honest missing file, not a mis-served one.
        spec = ch.resolve()
        assert not [f for f in spec.fields if f.key.endswith("project")]
    finally:
        ch.close()


def test_a_form_whose_own_validator_throws_is_named_not_described(server, tmp_path):
    """The RDCK recreation grant stalls after step one with no validation
    message, no required-empty field and Next enabled. The cause is an
    uncaught exception inside JotForm's own validation -
    "input.validateNumberInputs is not a function" - which aborts the handler
    before it can render an error or advance. From outside that is
    indistinguishable from a button that does nothing."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/throwing_form.html",
                   MappingAnswers({"name": "Kootenay Riverside Arts Society",
                                   "budget": "18500"}),
                   channel_kwargs={"headless": True})
    stuck = next(r for r in result.report.results if r.key == "budget")
    assert not stuck.ok
    assert "the page's own script threw" in stuck.error
    assert "validateNumberInputs" in stuck.error


def test_page_errors_are_reported_once(server):
    """The reader drains what it reports, so a later step is not blamed for
    an exception thrown three steps ago."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/throwing_form.html")
    try:
        ch.resolve()
        ch.advance()
        first = ch.page_errors()
        assert any("validateNumberInputs" in e for e in first)
        assert ch.page_errors() == []
    finally:
        ch.close()


def test_a_row_can_be_added_to_a_list_widget_and_reaches_the_mirror(tmp_path):
    """A builder's list widget ("+ Add another community") starts with one
    row and grows on demand, so a form asking for five communities offers one
    pair of boxes and no way to answer it. Proven on the real United Way
    replay: add a row, fill both, and q53_typeA53 carries both as JSON."""
    cfg = _widget_replay(tmp_path)
    ch = WebChannel(headless=True, route_map=cfg["route_map"],
                    serve_as=cfg["page_url"])
    ch.open(cfg["host"])
    try:
        spec = ch.resolve()
        row1 = [f.key for f in spec.fields if f.key.startswith("frame1.input")]
        assert len(row1) == 2, row1

        row2 = ch.add_row(row1[0])
        assert len(row2) == 2, row2
        for key, value in zip(row1 + row2, ["Nelson", "640", "Kaslo", "120"]):
            assert ch.set_field(key, value).ok, key
        ch.page.wait_for_timeout(250)

        # every box holds its OWN value - before the selector carried a
        # position, all four rows wrote into the first input
        assert [ch.read_field(k) for k in row1 + row2] == \
               ["Nelson", "640", "Kaslo", "120"]
        mirror = ch.page.input_value("#rows_mirror")
        assert mirror.count("community") == 2, mirror
        assert "Kaslo" in mirror
    finally:
        ch.close()


def test_a_replay_can_finish_the_form_s_own_init(server, tmp_path):
    """The RDCK recreation grant stalls because JotForm's init throws in
    handlePages on a replayed page, skipping everything after it - including
    the routines that attach the validators. The Next button then calls a
    method that was never attached and throws instead of validating.

    The corpus finishes that init by calling the builder's OWN routines once
    the page has settled. Nothing is invented: it is the page's code, run in
    the order the page intended."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    answers = {"name": "Kootenay Riverside Arts Society", "amount": "18500",
               "budget": "Six free winter concerts."}

    # without the init finished, the stall is reported with its cause
    f = Forma(Library(tmp_path / "a"))
    stalled = f.run(f"{server}/broken_init_form.html", MappingAnswers(answers),
                    channel_kwargs={"headless": True})
    budget = next(r for r in stalled.report.results if r.key == "budget")
    assert not budget.ok
    assert "the page's own script threw" in budget.error
    assert "validateNumber" in budget.error

    # with it finished, the step validates and the later field is reachable
    f2 = Forma(Library(tmp_path / "b"))
    done = f2.run(f"{server}/broken_init_form.html", MappingAnswers(answers),
                  channel_kwargs={"headless": True},
                  on_ready=lambda ch: ch.page.evaluate(
                      "() => { App.attachValidators(); }"))
    budget2 = next(r for r in done.report.results if r.key == "budget")
    assert budget2.ok, budget2.error
    assert budget2.read_back == "Six free winter concerts."


def test_init_tail_can_be_taken_from_the_pages_own_source(server, tmp_path):
    """The scholarships form aborts its init the same way the recreation
    grant does, but the piece it loses -
    `Element.prototype.triggerEvent` - is assigned in the tail of init
    rather than in a routine anything can call: re-entering init never
    reaches it, because init's body is bound to a ready event that has
    already fired. The definition is taken from the page's own script text
    and evaluated. Nothing is invented."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    answers = {"name": "Kootenay Riverside Arts Society", "amount": "18500",
               "budget": "Six free winter concerts."}
    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/broken_init_form.html", MappingAnswers(answers),
                   channel_kwargs={"headless": True},
                   on_ready=lambda ch: ch.page.evaluate(
                       "() => { App.attachValidators();"
                       "        (0, eval)(window.__tailSource); }"))
    assert next(r for r in result.report.results if r.key == "budget").ok
    # the prototype method really is the page's own, not one we wrote
    ch_errors = [r.error for r in result.report.results if not r.ok]
    assert not any("triggerEvent" in (e or "") for e in ch_errors), ch_errors


def test_a_submit_typed_next_button_is_refused_by_default(server, tmp_path):
    """New class, found on the Government of Canada benefits finder: the
    wizard advances with a control that is technically type="submit",
    labelled "Find benefits". Pressing one on a live form could send an
    application, so the default is to refuse and say so."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/submit_wizard.html",
                   MappingAnswers({"topic": "Retirement", "age": "64"}),
                   channel_kwargs={"headless": True})
    age = next(r for r in result.report.results if r.key == "age")
    assert not age.ok
    assert "submit-typed control" in age.error
    assert "find benefits" in age.error.lower()


def test_a_replay_may_advance_through_it_but_never_presses_submit(server, tmp_path):
    """A replayed page cannot reach anyone, so the corpus opts in - and even
    then a control whose label reads like a submission is left alone."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/submit_wizard.html",
                   MappingAnswers({"topic": "Retirement", "age": "64"}),
                   channel_kwargs={"headless": True, "allow_submit_advance": True})
    age = next(r for r in result.report.results if r.key == "age")
    assert age.ok, age.error
    assert age.read_back == "64"
    assert result.submitted is False
    assert "SUBMITTED" not in str(result.commit)


def test_a_server_driven_wizard_is_named_not_guessed(server, tmp_path):
    """New class, found on the BC Government's vehicle disposal form (Orbeon
    XForms): each step is rendered by the server in response to a posted
    event, so a saved copy has only the first screen however carefully it is
    replayed. "The form would not advance" is true and useless; naming the
    post is what tells a person the copy is not the problem."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    f = Forma(Library(tmp_path / "home"))
    result = f.run(f"{server}/server_wizard.html",
                   MappingAnswers({"applicant": "Kootenay Riverside Arts Society",
                                   "plate": "ABC 123"}),
                   channel_kwargs={"headless": True})
    plate = next(r for r in result.report.results if r.key == "plate")
    assert not plate.ok
    assert "driven by its server" in plate.error
    assert "xforms-server" in plate.error
    # and the field that WAS on this screen still went in
    assert next(r for r in result.report.results if r.key == "applicant").ok


def test_a_form_behind_a_captcha_is_filled_but_never_submitted(server, tmp_path):
    """Columbia Basin Trust's contact form carries a reCAPTCHA. It does not
    stop Forma filling the form - it stops anything finishing it - so the
    gate is reported when the form is read, and submit is refused rather than
    pressed blindly."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/captcha_form.html")
    try:
        spec = ch.resolve()
        assert spec.meta.get("captcha") == "reCAPTCHA"
        assert ch.set_field("name", "Kootenay Riverside Arts Society").ok
        info = ch.commit(submit=True)
        assert info["submitted"] is False
        assert "reCAPTCHA" in info["error"]
        assert "will not press submit" in info["error"]
    finally:
        ch.close()


def test_a_control_out_of_reach_is_refused_not_forced(server):
    """Found on the Vancouver Foundation's Gravity form: checkboxes sitting
    8,600 pixels above the top of their own frame. They are attached and
    "visible" by the DOM's reckoning, and Playwright refuses to click them.
    Forcing it would answer a question nobody can see."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/offscreen_form.html")
    try:
        ch.resolve()
        res = ch.set_field("agree", False)
        assert not res.ok
        assert "cannot be brought into view" in res.error
        assert "scroll to it" in res.error
        # a field that IS reachable on the same page still goes in
        assert ch.set_field("name", "Kootenay Riverside Arts Society").ok
    finally:
        ch.close()


def test_a_date_picker_that_rejects_typing_is_named(server):
    """Found on Formstack: a React date picker takes the typed value, puts
    its own back, and verification reports a mismatch. True, but it does not
    tell the person what to do. The control is named instead."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/picker_form.html")
    try:
        ch.resolve()
        res = ch.set_field("when", "2026-09-26")
        assert not res.ok
        assert "date or time picker" in res.error
        assert "choose from it" in res.error
        # an ordinary field beside it is unaffected
        assert ch.set_field("name", "Kootenay Riverside Arts Society").ok
    finally:
        ch.close()


def test_a_date_split_into_named_boxes_gets_its_part(server):
    """Formstack names the boxes outright - Month, Day, Year, Hours, Minutes,
    Meridiem - where JotForm used name[month]. A form that splits a date is
    asking for its parts however it spells them."""
    from forma.core import _shaped_for
    from forma.model import FieldKind, FormField

    def part(name):
        return FormField(key=name, label=name, kind=FieldKind.TEXTAREA)

    assert _shaped_for(part("Month"), "2026-09-26 09:30") == "09"
    assert _shaped_for(part("Day"), "2026-09-26 09:30") == "26"
    assert _shaped_for(part("Year"), "2026-09-26 09:30") == "2026"
    assert _shaped_for(part("Hours"), "2026-09-26 09:30") == "09"
    assert _shaped_for(part("Minutes"), "2026-09-26 09:30") == "30"
    assert _shaped_for(part("Meridiem"), "2026-09-26 09:30") == "AM"


def test_a_single_page_form_is_filled_without_traversal(server, tmp_path):
    """Cognito Forms produced no new failure class - the first builder that
    did not - and that is worth holding in place: a plain single-page form
    with a select, a masked phone and an email is filled end to end and every
    value reads back. If a later change breaks the simple case while chasing
    an exotic one, this is what says so."""
    from forma.core import Forma, MappingAnswers
    from forma.library import Library

    page = tmp_path / "plain.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><title>Plain</title>
      <label for="first">First</label><input id="first" name="first">
      <label for="email">Email</label><input id="email" name="email" type="email">
      <label for="phone">Phone</label><input id="phone" name="phone" type="tel">
      <label for="province">Province</label>
      <select id="province" name="province">
        <option value="">Choose</option><option>BC</option><option>AB</option>
      </select>""", encoding="utf-8")

    f = Forma(Library(tmp_path / "home"))
    result = f.run(str(page), MappingAnswers({
        "first": "Avery", "email": "grants@kootenayriversidearts.ca",
        "phone": "250-352-4417", "province": "BC"}),
        channel_kwargs={"headless": True})
    assert [r.ok for r in result.report.results] == [True] * 4
    assert {r.key for r in result.report.results if r.ok} == \
           {"first", "email", "phone", "province"}


def test_a_form_gated_on_an_attachment_moves_once_the_file_is_there(server, tmp_path):
    """Half the web corpus asks for an attachment - 31 upload fields across
    14 real forms - and every one was skipped, so the upload path had never
    run on a real form at all. A file field is still not something Forma goes
    looking for: the person nominates the document, and then a form that
    wants it gets it."""
    from forma.core import Forma, MappingAnswers, Policy
    from forma.library import Library

    budget = tmp_path / "budget.pdf"
    budget.write_bytes(b"%PDF-1.4\n% a real enough file\n")

    # without a nominated document the form stops, and says why
    plain = Forma(Library(tmp_path / "a"))
    stuck = plain.run(f"{server}/upload_gated_form.html",
                      MappingAnswers({"org": "Kootenay Riverside Arts Society",
                                      "notes": "Six free winter concerts."}),
                      channel_kwargs={"headless": True})
    # a file field is not attempted at all without a nominated document: it
    # is outstanding work for a human, and the plan says so
    skipped = next(p for p in stuck.plan.skipped if p.key == "budget")
    assert "needs a file to attach" in skipped.reason
    assert not any(r.key == "notes" and r.ok for r in stuck.report.results)

    # with one, the upload lands and the step it was gating opens
    policy = Policy()
    policy.attachment = str(budget)
    armed = Forma(Library(tmp_path / "b"), policy)
    done = armed.run(f"{server}/upload_gated_form.html",
                     MappingAnswers({"org": "Kootenay Riverside Arts Society",
                                     "notes": "Six free winter concerts."}),
                     channel_kwargs={"headless": True})
    assert next(r for r in done.report.results if r.key == "budget").ok
    assert next(r for r in done.report.results if r.key == "notes").ok


def test_a_saved_page_keeps_the_answers_typed_into_it(server, tmp_path):
    """The mismatch the resume run found: a typed value lives in the
    element's value PROPERTY, and serialising the DOM writes attributes. A
    page saved without copying one to the other comes back blank - which
    measures the snapshot, not the resume."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/hard_form.html")
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.kind is FieldKind.TEXT)
        assert ch.set_field(key, "Kootenay Riverside Arts Society").ok
        naive = ch.page.content()
        assert "Kootenay Riverside Arts Society" not in naive   # the trap

        ch.page.evaluate("""() => {
          document.querySelectorAll('input, textarea').forEach(el => {
            if (el.tagName === 'TEXTAREA') el.textContent = el.value;
            else el.setAttribute('value', el.value);
          });
        }""")
        saved = ch.page.content()
        assert "Kootenay Riverside Arts Society" in saved
    finally:
        ch.close()


def test_a_web_tick_box_refuses_an_answer_it_cannot_read_as_yes_or_no(server):
    """The same defect the PDF corpus review exposed, on the other channel:
    any string that is not a recognisable yes was read as a no, so the box
    stayed clear and the read-back agreed with it. Both hands refuse now."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        bad = ch.set_field("agree", "Nova Scotia")
        assert not bad.ok and "is not a yes or no" in bad.error
        assert ch.read_field("agree") is False       # and it was left alone
        assert ch.set_field("agree", "yes").ok and ch.read_field("agree") is True
    finally:
        ch.close()


def test_the_channel_reads_a_mask_the_page_only_advertises_in_an_attribute(server):
    """The RDCK extension request declares maskvalue="#[#][#]-2025" and
    rewrites whatever else you type: Forma wrote a project number and the
    page read back "007-2025" - a wrong value in a required field, found at
    verify time. The hand has to hand that shape to the brain."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        spec = ch.resolve()
        f = spec.by_key("projectNumber")
        assert f.meta["mask"] == "#[#][#]-2025"
        # and an unmasked field says so rather than inventing one
        assert spec.by_key("phone").meta["mask"] == ""
    finally:
        ch.close()


def test_a_field_revealed_by_a_tick_becomes_fillable(server):
    """The web rung's ungated coverage sat at 0.806 for eighteen increments,
    and 150 of its 167 refusals are one cause: the page HIDES the field.
    Measured on the corpus's bursary form - six tick boxes choose which
    bursary you are applying for, and the other 22 fields appear only once
    one is ticked. The stand-in applicant answers "no" to every tick box, so
    the gates stay shut and the fields are counted against coverage.

    This pins the capability that makes the reading honest: when the gate IS
    answered, the field behind it is visible and fillable.
    """
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        ch.resolve()
        assert "extra_detail" not in set(ch.visible_keys())
        assert ch.set_field("agree", True).ok
        ch.page.wait_for_timeout(200)
        assert "extra_detail" in set(ch.visible_keys())
        assert ch.set_field("extra_detail", "A beer garden until 9pm").ok
        assert ch.read_field("extra_detail") == "A beer garden until 9pm"
    finally:
        ch.close()


def test_a_control_far_below_a_short_frames_viewport_can_still_be_ticked(server):
    """One of the seventeen non-condition refusals on the web corpus was
    "this control cannot be brought into view - it sits outside its own
    page's viewport". Read against the real form it does not stand: the
    Vancouver Foundation's widget iframe is 150 points tall and the box sits
    1,359 points down inside it, and Forma ticks it and reads it back.

    This holds that shape: a frame far shorter than its content.
    """
    ch = WebChannel(headless=True)
    ch.open(f"{server}/deep_frame.html")
    try:
        spec = ch.resolve()
        key = next(f.key for f in spec.fields if f.key.endswith("declare"))
        assert ch.set_field(key, True).ok
        assert ch.read_field(key) is True
    finally:
        ch.close()


def test_a_closed_form_is_refused_by_name_not_resolved_to_nothing(server):
    """A form the granting body has shut is not a form with no fields."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/closed_form.html")
    try:
        with pytest.raises(ChannelError) as exc:
            ch.resolve()
        assert "closed, not empty" in str(exc.value)
        # it quotes the page's own words back rather than inventing a summary
        assert "Applications are now closed" in str(exc.value)
    finally:
        ch.close()


def test_a_live_form_that_merely_mentions_a_closing_date_still_resolves(server):
    """The rule may only fire when nothing on the page is fillable."""
    ch = WebChannel(headless=True)
    ch.open(f"{server}/awkward_form.html")
    try:
        spec = ch.resolve()
        assert spec.fields
    finally:
        ch.close()


# Wordings from platforms and bodies that are NOT in the corpus: the closure
# rule was written against five JotForm notices, so it is only worth
# anything if it holds on text it was not fitted to.
HELD_OUT_CLOSED = [
    "This form is no longer accepting responses.",
    "Sorry, this form is closed to new submissions.",
    "The survey is now closed. Thank you for your interest.",
    "Registration for this intake is closed.",
    "This grant round is currently unavailable.",
    "Nominations are now closed.",
    "We are no longer open for applications at this time.",
    "The submission deadline passed on 30 June 2026.",
]

HELD_OUT_LIVE = [
    "Applications close on March 1, 2026 at 4:30pm.",
    "Describe how the project will continue after the funding period.",
    "The office is closed on statutory holidays.",
    "Our 2026 intake is open. Apply below.",
    "Has your organisation closed any programs in the past year?",
    "Please upload your most recent year-end financial statements.",
    "Deadline: applications received after the deadline will not be considered.",
    "Is the site closed to public access? (Y/N)",
]


@pytest.mark.parametrize("text", HELD_OUT_CLOSED)
def test_closure_rule_recognises_wordings_it_was_not_fitted_to(text):
    from forma.channels.web import _closed_notice
    assert _closed_notice(text), text


@pytest.mark.parametrize("text", HELD_OUT_LIVE)
def test_closure_rule_leaves_live_form_text_alone(text):
    from forma.channels.web import _closed_notice
    assert not _closed_notice(text), text


# ---------------------------------------------------------------------------
# The web rung's author-widget reference (DESIGN.md §10.74). A form author's
# declared controls are ground truth that does not move when Forma's
# extractor changes - the web equivalent of a stripped AcroForm's widgets.
# ---------------------------------------------------------------------------

def _webtwin():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    from webtwin_check import census, offered
    return census, offered


class _Spec:
    def __init__(self, fields):
        self.fields = fields


def test_the_author_widget_reference_agrees_with_the_reader(server):
    census, offered = _webtwin()
    ch = WebChannel(headless=True)
    ch.open(f"{server}/hard_form.html")
    try:
        spec = ch.resolve()
        marks, _every = census(ch)
        author = marks["keep"]
        got = offered(ch, spec)
        assert author, "the census found no author-declared controls"
        assert author <= got, f"missed: {sorted(author - got)}"
    finally:
        ch.close()


def test_the_reference_can_actually_fail(server):
    """A check that cannot fail measures nothing.

    Hide one control from the reader and the reference must notice - this is
    what stops the 1.000 being an artefact of the machinery.
    """
    census, offered = _webtwin()
    ch = WebChannel(headless=True)
    ch.open(f"{server}/hard_form.html")
    try:
        spec = ch.resolve()
        marks, _every = census(ch)
        author = marks["keep"]
        blinkered = offered(ch, _Spec(spec.fields[:-1]))
        assert len(author & blinkered) < len(author)
    finally:
        ch.close()


def test_a_control_nobody_can_type_into_is_not_an_author_question(server):
    """readonly and disabled are excluded on the same ground.

    The REDI forms compute their project number, their total expenses and
    their unused balance; counting those against the reader invented four
    misses per form.
    """
    census, _offered = _webtwin()
    ch = WebChannel(headless=True)
    ch.open(f"{server}/hard_form.html")
    try:
        ch.resolve()
        ch.page.evaluate(
            "() => { const i = document.createElement('input');"
            " i.type = 'text'; i.name = 'computed_total'; i.readOnly = true;"
            " document.body.appendChild(i); }")
        marks, every = census(ch)
        readonly = [t for t in every
                    if every[t].get("name") == "computed_total"]
        assert readonly, "the census did not see the control at all"
        assert not (set(readonly) & marks["keep"]), \
            "a read-only box was counted as a question"
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# A page's CHROME is not its form (DESIGN.md §10.75). The BC government's
# vehicle disposal page carries 33 copies of the site search box through its
# header and footer markup; every one was offered as a question, and the
# author-widget reference counted them as ground truth, so a reader offering
# all 33 scored a perfect 1.000 against them.
# ---------------------------------------------------------------------------

def test_a_search_box_repeated_through_the_page_is_not_a_question(server):
    ch = WebChannel(headless=True)
    ch.open(f"{server}/chrome_page.html")
    try:
        keys = {f.key for f in ch.resolve().fields}
        assert keys == {"org", "contact", "email"}, keys
    finally:
        ch.close()


def test_one_form_with_several_fields_is_a_form_not_a_repeat(server):
    """Counted by distinct FORM ELEMENTS, never by fields.

    Counting fields here discarded every REDI reporting page whole - one form
    with 136 boxes in it looked like 136 repeats of one action.
    """
    ch = WebChannel(headless=True)
    ch.open(f"{server}/chrome_page.html")
    try:
        fields = ch.resolve().fields
        # the real form has three fields and ONE action; it survives
        actions = {f.meta.get("form_action") for f in fields}
        assert actions == {"/grants/apply"}
        assert len(fields) == 3
    finally:
        ch.close()


def test_the_vehicle_disposal_page_offers_only_its_own_form(server):
    """The precise remainder on bcgov-vehicle-disposal (DESIGN.md §10.75)."""
    page = Path(__file__).resolve().parent.parent / "corpus" / "web" / "bcgov-vehicle-disposal.html"
    if not page.exists():
        pytest.skip("corpus not present")
    ch = WebChannel(headless=True)
    ch.open(str(page))
    try:
        fields = ch.resolve().fields
        actions = [f.meta.get("form_action") or "" for f in fields]
        # the 33 copies of the site search box are gone
        assert not any("/gov/search" in a for a in actions), actions
        # and the one control the real form does put in the page is kept
        assert any("MV2704" in a for a in actions), actions
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# A document that contains ITSELF is not two forms (DESIGN.md §10.76).
# RDCK's community development application embeds a custom-widget iframe whose
# src resolves back to the page, so the same 41 controls appeared twice and
# Forma offered 82 - every question asked, and written, twice.
# ---------------------------------------------------------------------------

def test_a_form_embedded_in_itself_is_not_asked_twice(server):
    ch = WebChannel(headless=True)
    ch.open(f"{server}/self_embed.html")
    try:
        fields = ch.resolve().fields
        keys = [f.key for f in fields]
        assert len(fields) == 3, keys
        assert not any(k.startswith("frame") for k in keys), keys
    finally:
        ch.close()


def test_the_rdck_application_declares_41_controls_not_82(server):
    """The corpus case the fixture above stands in for."""
    page = Path(__file__).resolve().parent.parent / "corpus" / "web" / "rdck-commdev-application.html"
    if not page.exists():
        pytest.skip("corpus not present")
    ch = WebChannel(headless=True)
    ch.open(str(page))
    try:
        assert len(ch.resolve().fields) == 41
    finally:
        ch.close()


def test_the_independence_audit_notices_fields_collapsing_onto_one_element(server):
    """Several fields resolving to ONE element inflates precision.

    It is not hypothetical: forms2.gov.bc.ca names 33 question boxes `q`, and
    matching by name turned 37 fields into 5 signatures - a perfect score
    over a page being read wrong. The audit has to see that, or a fourth
    instance hides the same way.
    """
    _census, offered = _webtwin()
    ch = WebChannel(headless=True)
    ch.open(f"{server}/hard_form.html")
    try:
        spec = ch.resolve()
        doubled = _Spec(list(spec.fields) + list(spec.fields))
        sigs = offered(ch, doubled)
        collapsed = len(doubled.fields) - len(sigs)
        assert collapsed >= len(spec.fields), (
            "the audit did not notice duplicate fields sharing one element")
    finally:
        ch.close()


# ---------------------------------------------------------------------------
# The web ruler's denominator is pinned to a CONSTANT (DESIGN.md §10.80).
# Two of three references in this corpus were caught letting the reader choose
# their denominator, so this one is frozen into webtwin-baseline.json by a
# plain browser with no WebChannel involved, and any shrinkage is a failure.
# ---------------------------------------------------------------------------

def _shrinkage(frozen: dict, censused: dict) -> int:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    return sum(max(frozen[k] - censused.get(k, 0), 0) for k in frozen)


@pytest.mark.parametrize("frozen,censused,expected", [
    ({"a": 10, "b": 5}, {"a": 10, "b": 5}, 0),     # denominator held
    ({"a": 10, "b": 5}, {"a": 8, "b": 5}, 2),      # the reader shrank it
    ({"a": 10, "b": 5}, {"a": 10}, 5),             # a whole form vanished
    ({"a": 10}, {"a": 12}, 0),                     # growth is not shrinkage
])
def test_shrinkage_against_the_frozen_denominator_is_detected(
        frozen, censused, expected):
    assert _shrinkage(frozen, censused) == expected


def test_the_frozen_denominator_is_committed_and_non_empty():
    """The constant must exist, or the reference has no anchor at all.

    Read through load() rather than parsing the file: the baseline carries a
    corpus digest beside its counts now, and a test that reaches past the
    accessor breaks on a format it has no business knowing about.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
    import webtwin_baseline
    if not webtwin_baseline.BASELINE.exists():
        pytest.skip("baseline not generated in this checkout")
    frozen = webtwin_baseline.load()
    assert frozen, "the frozen denominator is empty"
    assert all(isinstance(v, int) and v >= 0 for v in frozen.values())


def test_the_baseline_is_built_without_a_webchannel():
    """The anchor is only an anchor if the reader never touched it.

    Checked against the CODE, not the prose - the first version of this test
    failed on the module's own docstring saying it never constructs one.
    """
    import ast
    src = (Path(__file__).resolve().parent.parent / "corpus"
           / "webtwin_baseline.py").read_text()
    tree = ast.parse(src)
    imported, called = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                imported.add(f"{node.module}.{a.name}")
        elif isinstance(node, ast.Import):
            for a in node.names:
                imported.add(a.name)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            called.add(node.func.id)
    assert not any("forma.channels" in m for m in imported), imported
    assert "WebChannel" not in called, called
    assert "_finish_init" not in called, called
