"""The brain, tested with a fake channel - no browser, no PDF, no network.

That this file can exist at all is the point of the standalone-core decision
(DESIGN §1): the interview/escalation logic is testable without any hands.
"""
import pytest

from forma import fingerprint as fp
from forma.core import Forma, MappingAnswers, NeedAnswers, Policy, InteractiveAnswers
from forma.model import Decision, FieldKind, FillResult, FormField, FormSpec, VerifyReport


class FakeChannel:
    """A form in a dict. Records what was written; verification reads it back."""

    name = "web"

    def __init__(self, fields, *, mangle=None, fail=()):
        self._fields = fields
        self.values = {}
        self.mangle = mangle or {}
        self.fail = set(fail)
        self.committed = None

    def open(self, source):
        self.source = source

    def resolve(self):
        return FormSpec(fingerprint="", channel="web", source=self.source,
                        title="Fake Form", fields=list(self._fields))

    def set_field(self, key, value):
        if key in self.fail:
            return FillResult(key, False, value, None, "channel refused")
        self.values[key] = self.mangle.get(key, value)
        return FillResult(key, True, value, None, "")

    def read_field(self, key):
        return self.values.get(key)

    def commit(self, *, submit):
        self.committed = submit
        return {"submitted": submit}

    def close(self):
        pass


def make(fields, **kw):
    ch = FakeChannel(fields, **kw)
    return ch, (lambda source, **_: ch)


F_NAME = FormField(key="organizer", label="Organization name", kind=FieldKind.TEXT, required=True)
F_MAIL = FormField(key="email", label="Contact email", kind=FieldKind.EMAIL, required=True)
F_OPT = FormField(key="notes", label="Anything else", kind=FieldKind.TEXTAREA, required=False)


def test_unknown_required_field_escalates(lib):
    ch, factory = make([F_NAME])
    f = Forma(lib, channel_factory=factory)
    with pytest.raises(NeedAnswers) as exc:
        f.run("http://x", MappingAnswers({}))
    assert [q.key for q in exc.value.questions] == ["organizer"]


def test_known_fact_alone_does_not_autofill(lib):
    """The locked rule: a fact in the library is NOT permission to fill a field
    on a form we have never filled. It becomes a suggestion."""
    lib.put_fact("person.email", "a@b.ca", confidence=1.0)
    lib.touch_fact("person.email")
    ch, factory = make([F_MAIL])
    f = Forma(lib, channel_factory=factory)
    spec, _ = f.resolve("http://x")
    plan, mem, _ = f.plan(spec)
    assert plan.to_fill == []
    q = f.questions(plan)[0]
    assert q.suggestion == "a@b.ca" and "person.email" in q.suggestion_reason


def test_remembered_mapping_autofills_second_time(lib):
    ch, factory = make([F_MAIL])
    f = Forma(lib, channel_factory=factory)
    r1 = f.run("http://x", MappingAnswers({"email": "a@b.ca"}))
    assert r1.report.ok and not r1.recognized
    ch2, factory2 = make([F_MAIL])
    f2 = Forma(lib, channel_factory=factory2)
    r2 = f2.run("http://x", MappingAnswers({}))
    assert r2.recognized
    assert [p.source for p in r2.plan.to_fill] == ["fact:person.email"]
    assert ch2.values["email"] == "a@b.ca"


def test_unconfirmed_fact_is_asked_not_filled(lib):
    """Confirmation gate: a mapping to a fact that has never been used must
    still escalate."""
    ch, factory = make([F_MAIL])
    f = Forma(lib, channel_factory=factory)
    f.run("http://x", MappingAnswers({"email": "a@b.ca"}))
    lib.get_fact("person.email").uses = 0
    lib._save_facts()
    ch2, factory2 = make([F_MAIL])
    with pytest.raises(NeedAnswers):
        Forma(lib, channel_factory=factory2).run("http://x", MappingAnswers({}))


def test_low_confidence_fact_is_asked(lib):
    ch, factory = make([F_MAIL])
    f = Forma(lib, channel_factory=factory)
    f.run("http://x", MappingAnswers({"email": "a@b.ca"}))
    fact = lib.get_fact("person.email"); fact.confidence = 0.4; lib._save_facts()
    with pytest.raises(NeedAnswers):
        Forma(lib, channel_factory=make([F_MAIL])[1]).run("http://x", MappingAnswers({}))


def test_mapping_to_a_deleted_fact_never_guesses(lib):
    ch, factory = make([F_MAIL])
    Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"email": "a@b.ca"}))
    lib.forget_fact("person.email")
    ch2, factory2 = make([F_MAIL])
    f2 = Forma(lib, channel_factory=factory2)
    spec, _ = f2.resolve("http://x")
    plan, _, _ = f2.plan(spec)
    assert plan.to_fill == []
    assert "is gone" in plan.questions[0].reason


def test_optional_unanswered_is_left_blank_not_blocking(lib):
    ch, factory = make([F_NAME, F_OPT])
    r = Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"organizer": "Riverside Arts"}))
    assert r.report.ok
    assert [p.key for p in r.plan.skipped] == ["notes"]
    assert "notes" not in ch.values


def test_all_optional_and_nothing_answered_still_escalates(lib):
    ch, factory = make([F_OPT])
    with pytest.raises(NeedAnswers):
        Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({}))


def test_verification_catches_a_lying_form(lib):
    """App state != DOM (Risk #1): if the form silently rewrites the value we
    must report a failure, not success."""
    ch, factory = make([F_NAME], mangle={"organizer": "something else"})
    r = Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"organizer": "Riverside Arts"}))
    assert not r.report.ok
    assert "verify mismatch" in r.report.failures[0].error


def test_failed_field_is_not_learned(lib):
    ch, factory = make([F_NAME], fail=["organizer"])
    Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"organizer": "Riverside Arts"}))
    assert lib.get_fact("org.legal_name") is None


def test_nothing_is_submitted_without_approval(lib):
    ch, factory = make([F_NAME])
    r = Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"organizer": "P"}))
    assert r.submitted is False and ch.committed is False


def test_confirm_callback_can_veto_a_submit(lib):
    ch, factory = make([F_NAME])
    r = Forma(lib, channel_factory=factory).run(
        "http://x", MappingAnswers({"organizer": "P"}), submit=True,
        on_confirm=lambda result: False,
    )
    assert r.submitted is False and ch.committed is False


def test_confirm_callback_can_approve(lib):
    ch, factory = make([F_NAME])
    r = Forma(lib, channel_factory=factory).run(
        "http://x", MappingAnswers({"organizer": "P"}), submit=True,
        on_confirm=lambda result: True,
    )
    assert r.submitted is True and ch.committed is True


def test_override_wins_and_is_learned(lib):
    ch, factory = make([F_NAME])
    r = Forma(lib, channel_factory=factory).run(
        "http://x", MappingAnswers({}), overrides={"organizer": "One-off Society"})
    assert ch.values["organizer"] == "One-off Society"
    assert lib.get_fact("org.legal_name").value == "One-off Society"


def test_correction_repoints_the_mapping(lib):
    ch, factory = make([F_NAME])
    f = Forma(lib, channel_factory=factory)
    spec, _ = f.resolve("http://x")
    spec.fingerprint = fp.fingerprint(spec)
    plan, _, _ = f.plan(spec)
    f.interview(plan, MappingAnswers({"organizer": "Wrong Name"}))
    report = f.execute(ch, plan)
    f.learn(spec, plan, report, corrections={"organizer": "Right Name"})
    assert lib.get_fact("org.legal_name").value == "Right Name"
    assert lib.get_memory(spec.fingerprint).mappings["organizer"]["corrections"] == 1


def test_interactive_provider_takes_the_suggested_default(lib):
    lib.put_fact("person.email", "a@b.ca", confidence=1.0)
    lib.touch_fact("person.email")
    ch, factory = make([F_MAIL])
    typed = InteractiveAnswers(reader=lambda prompt: "", writer=lambda m: None)
    r = Forma(lib, channel_factory=factory).run("http://x", typed)
    assert ch.values["email"] == "a@b.ca"


def test_relaxed_policy_can_autofill_unconfirmed(lib):
    """Escalation is the default, but it is a policy - and the policy is one
    object, not scattered ifs."""
    ch, factory = make([F_MAIL])
    f = Forma(lib, channel_factory=factory)
    f.run("http://x", MappingAnswers({"email": "a@b.ca"}))
    lib.get_fact("person.email").uses = 0
    lib._save_facts()
    relaxed = Forma(lib, Policy(require_confirmed=False), channel_factory=make([F_MAIL])[1])
    r = relaxed.run("http://x", MappingAnswers({}))
    assert r.report.ok


def test_run_is_logged_for_audit(lib):
    ch, factory = make([F_NAME])
    Forma(lib, channel_factory=factory).run("http://x", MappingAnswers({"organizer": "P"}))
    assert list(lib.runs_dir.glob("*.json"))


# --- /MaxLen upstream: ask for a length the field can store -----------------

def _limited_spec(limit=4):
    from forma.model import FieldKind, FormField, FormSpec
    return FormSpec(
        fingerprint="", channel="pdf", source="x.pdf", title="t",
        fields=[FormField(key="initials", label="Initials", kind=FieldKind.TEXT,
                          required=True, max_length=limit)],
    )


def test_a_value_too_long_for_the_field_becomes_a_question(lib):
    """Found on the SSHRC institutional grant: the library's answer is 31
    characters and the box holds 4. Refusing at write time is late - by then
    the run has decided the field was handled."""
    lib.put_fact("org.legal_name", "Kootenay Riverside Arts Society",
                 label="Org name")
    lib.touch_fact("org.legal_name")
    f = Forma(lib, Policy())
    spec = _limited_spec()
    spec.fields[0].key = "org_name"
    spec.fields[0].label = "Organization name"
    plan, _, _ = f.plan(spec)
    assert not plan.to_fill                      # nothing proposed
    q = f.questions(plan)[0]
    assert "at most 4 characters" in q.prompt
    assert q.max_length == 4
    assert q.suggestion is None                  # and no clippable suggestion
    assert "too long" in q.suggestion_reason


def test_an_overlong_interview_answer_is_left_blank_not_clipped(lib):
    f = Forma(lib, Policy())
    plan, _, _ = f.plan(_limited_spec())
    f.interview(plan, MappingAnswers({"initials": "Kootenay Riverside Arts Society"}))
    assert not plan.to_fill
    skipped = plan.skipped[0]
    assert "holds 4" in skipped.reason      # and insisting does not clip it


def test_a_value_that_fits_is_unaffected(lib):
    f = Forma(lib, Policy())
    plan, _, _ = f.plan(_limited_spec())
    f.interview(plan, MappingAnswers({"initials": "AL"}))
    assert [p.value for p in plan.to_fill] == ["AL"]


def test_a_short_answer_to_a_limited_field_does_not_overwrite_the_real_fact(lib):
    """"Organization name" in a 4-character box wants an abbreviation. That
    abbreviation must not become the library's answer for the organization's
    name everywhere else."""
    lib.put_fact("org.legal_name", "Kootenay Riverside Arts Society", label="Org name")
    lib.touch_fact("org.legal_name")
    f = Forma(lib, Policy())
    spec = _limited_spec()
    spec.fields[0].key = "org_code"
    spec.fields[0].label = "Organization name"
    plan, _, _ = f.plan(spec)
    f.interview(plan, MappingAnswers({"org_code": "KRAS"}))
    f.learn(spec, plan, VerifyReport([FillResult("org_code", True, "KRAS", "KRAS", "")]))
    assert lib.get_fact("org.legal_name").value == "Kootenay Riverside Arts Society"


def test_an_attachment_is_left_for_a_human(lib):
    """Found on a foundation grant form: Forma put the organisation's name
    into a file input, and Playwright said "file not found: ['Kootenay
    Riverside Arts Society']". A file field wants a document somebody has to
    choose; the library holds answers, not files."""
    from forma.model import FieldKind, FormField, FormSpec

    spec = FormSpec(fingerprint="", channel="web", source="x.html", title="t",
                    fields=[FormField(key="file", label="Supporting documents",
                                      kind=FieldKind.FILE, required=True)])
    f = Forma(lib, Policy())
    plan, _, _ = f.plan(spec)
    assert not plan.to_fill and not plan.questions
    assert "needs a file to attach" in plan.skipped[0].reason
    # ... unless a path is handed over for this run
    plan2, _, _ = f.plan(spec, overrides={"file": "/tmp/budget.pdf"})
    assert [p.value for p in plan2.to_fill] == ["/tmp/budget.pdf"]


def test_a_junk_answer_does_not_become_a_fact_about_user(lib):
    """The web corpus watched person.phone become "2" - one character picked
    up from a matrix cell - after which every form that wanted a phone number
    wrote "2" into it and was rejected by the page's own mask."""
    from forma.core import _plausible_global
    from forma.model import FieldKind, FormField

    phone = FormField(key="p", kind=FieldKind.TEL, label="Phone",
                      placeholder="(000) 000-0000")
    assert not _plausible_global(phone, "2")
    assert not _plausible_global(phone, "250-4417")      # too few digits for the mask
    assert _plausible_global(phone, "250-352-4417")
    assert not _plausible_global(FormField(key="n", label="Name"), "x")


def test_a_date_split_across_three_boxes_gets_the_right_piece(lib):
    """JotForm splits a date into month/day/year inputs typed "tel", so a
    phone number went cheerfully into the year and the form answered "Enter a
    valid date" and refused to advance."""
    from forma.core import _shaped_for
    from forma.model import FieldKind, FormField

    parts = {p: FormField(key=f"q16_projectStart[{p}]", kind=FieldKind.NUMBER,
                          label=f"Project Start Date: {p.title()}")
             for p in ("year", "month", "day")}
    assert _shaped_for(parts["year"], "2026-09-26") == "2026"
    assert _shaped_for(parts["month"], "2026-09-26") == "09"
    assert _shaped_for(parts["day"], "2026-09-26") == "26"
    # anything that is not a date is left exactly as it came
    assert _shaped_for(parts["year"], "next spring") == "next spring"


def test_a_choice_field_is_never_offered_a_value_it_cannot_hold(lib):
    """A remembered fact put the organisation's name into a matrix row whose
    only answers were Yes/No/N/A, and the step came back "Every row is
    required"."""
    from forma.model import FieldKind, FormField, FormSpec

    spec = FormSpec(fingerprint="", channel="web", source="x.html", title="t",
                    fields=[FormField(key="row", label="Registered with AGLC?",
                                      kind=FieldKind.RADIO, required=True,
                                      options=["Yes", "No", "N/A"])])
    lib.put_fact("org.legal_name", "Kootenay Riverside Arts Society")
    lib.touch_fact("org.legal_name")
    f = Forma(lib, Policy())
    plan, _, _ = f.plan(spec)
    assert not plan.to_fill                     # not proposed
    f.interview(plan, MappingAnswers({"row": "Kootenay Riverside Arts Society"}))
    assert not plan.to_fill                     # and not written when insisted on
    assert "only takes one of" in plan.skipped[0].reason


def test_coming_back_to_a_half_filled_form_reports_where_it_stands(lib, tmp_path):
    """A grant application is not filled in one sitting. Proven on the real
    Halifax community grants PDF: five fields written, the file closed, and
    the written copy reopened later - Forma recognises the form, reports the
    nine answers now in it and the fifty-five things still outstanding, and
    every value it wrote comes back unchanged."""
    import pymupdf

    from forma.channels.pdf import PdfChannel

    src = tmp_path / "grant.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i, (name, label) in enumerate([("org", "Organisation"),
                                       ("contact", "Contact name"),
                                       ("amount", "Amount requested"),
                                       ("summary", "Describe the project")]):
        w = pymupdf.Widget()
        w.field_name = name
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect = pymupdf.Rect(50, 50 + 40 * i, 400, 70 + 40 * i)
        w.field_value = ""
        w.field_label = label
        page.add_widget(w)
    doc.save(src)
    doc.close()

    f = Forma(lib, Policy())
    out = tmp_path / "grant-filled.pdf"
    first = f.run(str(src), MappingAnswers({"org": "Kootenay Riverside Arts Society",
                                            "contact": "Avery Lindqvist"}),
                  submit=True, on_confirm=lambda _r: True,
                  channel_kwargs={"output": str(out)})
    wrote = {r.key: r.written for r in first.report.results if r.ok}
    assert len(wrote) == 2

    back = f.review(str(out))
    answered = dict(back.answered)
    # what was written is what comes back
    assert answered["org"] == "Kootenay Riverside Arts Society"
    assert answered["contact"] == "Avery Lindqvist"
    # and the rest is named as still to do, not quietly forgotten
    assert set(back.outstanding) == {"amount", "summary"}
    assert back.recognized and back.filled_before == 1


def test_an_untouched_form_has_nothing_answered(lib, tmp_path):
    """The other half of the same claim: review reads the form in front of
    it, not Forma's memory of what it meant to do."""
    import pymupdf

    src = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_name = "org"
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.rect = pymupdf.Rect(50, 50, 400, 70)
    w.field_value = ""
    page.add_widget(w)
    doc.save(src)
    doc.close()

    back = Forma(lib, Policy()).review(str(src))
    assert back.answered == []
    assert "org" in back.outstanding


def _one_field_pdf(path, kind, name, **kw):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_type = kind
    w.field_name = name
    w.rect = pymupdf.Rect(50, 50, 300, 70)
    for k, v in kw.items():
        setattr(w, k, v)
    page.add_widget(w)
    doc.save(str(path))
    doc.close()
    return path


def test_a_tick_box_refuses_an_answer_it_cannot_read_as_yes_or_no(tmp_path):
    """Found by reviewing the filled corpus. `truthy` has to return a bool,
    so it read "BC" as "no": the box was left clear, the read-back agreed,
    and a discarded answer verified as a successful write. A value that is
    not a yes or a no is refused now, with the reason said out loud."""
    import pymupdf
    from forma.channels.pdf import PdfChannel

    src = _one_field_pdf(tmp_path / "box.pdf", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, "agree")
    ch = PdfChannel(output=str(tmp_path / "out.pdf"))
    ch.open(str(src))
    ch.resolve()

    bad = ch.set_field("agree", "BC")
    assert not bad.ok and "is not a yes or no" in bad.error
    # and the two real answers still work, both ways round
    assert ch.set_field("agree", "yes").ok and ch.read_field("agree") is True
    assert ch.set_field("agree", "no").ok and ch.read_field("agree") is False
    ch.close()


def test_a_dropdowns_blank_option_is_not_a_choice(tmp_path):
    """Every CRA province dropdown in the corpus opens with /Opt " " - the
    form's own way of drawing "nothing chosen". Offering it let the planner
    "answer" the field with a blank and call it filled, while review then
    correctly reported the very same field as outstanding. Ten fields across
    three federal forms said filled and blank at once."""
    import pymupdf
    from forma.channels.pdf import PdfChannel

    src = _one_field_pdf(tmp_path / "prov.pdf", pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
                         "province", choice_values=[" ", "AB", "BC"])
    ch = PdfChannel()
    ch.open(str(src))
    spec = ch.resolve()
    assert spec.by_key("province").options == ["AB", "BC"]
    ch.close()


def test_review_says_when_a_channel_cannot_read_its_own_answers(lib, tmp_path):
    """An overlay draws answers onto the page: there is no field to read a
    value out of, and the drawing itself moves the blanks. Reviewing nine
    flat-filled corpus forms therefore listed 223 written values as still
    outstanding. Reporting that with no warning is worse than saying nothing,
    so the report now carries the caveat."""
    import pymupdf

    src = tmp_path / "flat.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i, label in enumerate(("Name", "Organization", "Phone", "Email")):
        y = 100 + i * 40
        page.insert_text((60, y), f"{label}: ______________________", fontsize=12)
    doc.save(src)
    doc.close()

    back = Forma(lib, Policy()).review(str(src), flat=True)
    assert back.values_readable is False
    assert "cannot read its own answers back" in back.caveat
    assert back.summary()["caveat"] == back.caveat

    # an AcroForm makes the opposite, stronger claim
    import pymupdf as _p
    acro = _one_field_pdf(tmp_path / "acro.pdf", _p.PDF_WIDGET_TYPE_TEXT, "org")
    strong = Forma(lib, Policy()).review(str(acro))
    assert strong.values_readable is True and strong.caveat == ""


def test_review_puts_every_field_in_exactly_one_bucket(lib, grant_pdf):
    """The invariant the corpus sweep checks on all sixty-four forms: a field
    that falls between answered, outstanding and optional-blank is a field
    nobody is ever told about."""
    back = Forma(lib, Policy()).review(str(grant_pdf / "grant_form.pdf"))
    keys = ([k for k, _ in back.answered] + back.outstanding + back.optional_blank)
    assert len(keys) == len(back.spec.fields) == len(set(keys))


def test_an_address_is_never_planned_into_a_tick_box(lib, tmp_path):
    """Nineteen corpus fields had a fact written into a checkbox because the
    label matched on keywords alone - "Part 1 - No email" matched
    person.email. The channel refuses that now, but refusing at write time is
    late: the run has already decided the field was handled. It is asked."""
    from forma.model import FieldKind, FormField, FormSpec

    spec = FormSpec(
        fingerprint="", channel="pdf", source="x.pdf", title="t",
        fields=[FormField(key="no_email", label="Part 1 - No email",
                          kind=FieldKind.CHECKBOX, required=True)])
    f = Forma(lib, Policy())
    p = f.plan(spec)[0].planned[0]
    assert p.decision is not Decision.AUTOFILL
    assert f._wrong_shape(spec.fields[0], "avery@kootenayriversidearts.ca") == (
        "this is a tick box: the answer can only be yes or no")
    # a real answer to a tick box is still a real answer
    assert f._wrong_shape(spec.fields[0], True) == ""
    assert f._wrong_shape(spec.fields[0], "no") == ""


def test_a_mask_in_an_attribute_is_a_format_hint_like_any_other(lib):
    """The RDCK extension request advertises its shape only in an attribute -
    maskvalue="#[#][#]-2025" - and rewrites anything else to fit. Forma wrote
    a project number and the page read back "007-2025": a wrong value in a
    required field, discovered at verify time with the applicant long gone."""
    from forma.core import _fits_mask, _shaped_for
    from forma.model import FieldKind, FormField

    num = FormField(key="q3_projectNumber", label="Project Number",
                    kind=FieldKind.TEXT, meta={"mask": "#[#][#]-2025"})
    assert Forma._wrong_shape(num, "S0071882") == (
        "this field is masked: the answer has to look like ###-2025")
    assert Forma._wrong_shape(num, "007-2025") == ""     # and a real one passes
    assert _fits_mask("7-2025", "#[#][#]-2025")          # optional digits
    assert not _fits_mask("1234-2025", "#[#][#]-2025")

    # The same attribute makes a phone land punctuated instead of refused:
    # "#" is not alphanumeric, so an all-symbol mask used to fall through
    # unshaped and then be judged against itself.
    phone = FormField(key="phone", label="Phone", kind=FieldKind.TEL,
                      meta={"mask": "(###) ###-####"})
    assert _shaped_for(phone, "250-352-4417") == "(250) 352-4417"
    assert Forma._wrong_shape(phone, "250-352-4417") == ""


def test_a_question_is_not_answered_from_the_library(lib):
    """Found by the cold-start run: "How long has the organization operated
    in the community" was offered the organisation's legal name, because the
    word "organization" is in it. A suggestion is not a fill, but a wrong
    default is still a wrong answer somebody may accept."""
    from forma import matcher
    from forma.model import FieldKind, FormField

    prose = FormField(key="q7", kind=FieldKind.TEXTAREA,
                      label="How long has the organization operated in the community")
    assert matcher.best_candidate(prose) == (None, 0.0)

    # the field that really is the organisation's name still matches
    named = FormField(key="org", kind=FieldKind.TEXT, label="Organization name")
    key, score = matcher.best_candidate(named)
    assert key in ("org.name", "org.legal_name") and score > 0.5

    # and a question mark is enough on its own
    asked = FormField(key="q8", kind=FieldKind.TEXT,
                      label="What is your organization hoping to achieve?")
    assert matcher.best_candidate(asked) == (None, 0.0)


def test_a_four_letter_label_is_not_matched_by_sitting_inside_an_alias(lib):
    """The Mackenzie grant asks for the president, vice-president, secretary
    and treasurer by name, in boxes labelled "Pres", "Vice Pres" and so on.
    "pres" sits inside the alias "presenting organization", so the president
    box was offered the organisation's legal name."""
    from forma import matcher
    from forma.model import FieldKind, FormField

    assert matcher.best_candidate(
        FormField(key="p", label="Pres", kind=FieldKind.TEXT)) == (None, 0.0)
    # containment the other way round is still a real signal
    key, score = matcher.best_candidate(
        FormField(key="o", label="Applicant organization name",
                  kind=FieldKind.TEXT))
    assert key in ("org.name", "org.legal_name") and score > 0.5
