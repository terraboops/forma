"""Harvest: the fill loop run backwards, to kill the cold-start tax.

A form the user already filled in by hand is the cheapest library seed there is -
a set of answers they vouched for by submitting them.
"""
import pymupdf
import pytest

from forma.core import Forma, MappingAnswers, Policy
from forma.model import Decision

ANSWERS = {
    "org_name": "Riverside Arts Society", "contact_email": "hello@example.org",
    "amount_requested": "$7,500", "project_summary": "Community arts week.",
    "is_registered": "yes", "funding_stream": "Arts",
}


@pytest.fixture
def filled_pdf(lib, grant_pdf, tmp_path):
    """A completed form, as if the user had filled it last year."""
    out = tmp_path / "last_year.pdf"
    Forma(lib).run(str(grant_pdf / "grant_form.pdf"), MappingAnswers(ANSWERS),
                   submit=True, on_confirm=lambda _r: True,
                   channel_kwargs={"output": out})
    return out


def test_harvest_reads_values_out_of_a_completed_form(tmp_path, filled_pdf):
    fresh = Forma(__import__("forma").Library(tmp_path / "fresh"))
    report = fresh.harvest(str(filled_pdf))
    learned = {p.fact_key: p.value for p in report.accepted}
    assert learned["org.legal_name"] == "Riverside Arts Society"
    assert learned["person.email"] == "hello@example.org"
    assert learned["form.registered_non-profit"] is True


def test_empty_fields_are_not_learned(lib, grant_pdf, tmp_path):
    out = tmp_path / "partial.pdf"
    Forma(lib).run(str(grant_pdf / "grant_form.pdf"),
                   MappingAnswers({"org_name": "Only This",
                                   "contact_email": "", "amount_requested": ""}),
                   submit=True, on_confirm=lambda _r: True,
                   channel_kwargs={"output": out})
    import forma
    fresh = Forma(forma.Library(tmp_path / "fresh2"))
    report = fresh.harvest(str(out))
    assert [p.fact_key for p in report.accepted] == ["org.legal_name"]
    assert len(report.empty) >= 4        # the rest were blank, not facts


def test_unchecked_box_is_absence_of_evidence(lib, grant_pdf, tmp_path):
    out = tmp_path / "unchecked.pdf"
    Forma(lib).run(str(grant_pdf / "grant_form.pdf"),
                   MappingAnswers({**ANSWERS, "is_registered": "no"}),
                   submit=True, on_confirm=lambda _r: True,
                   channel_kwargs={"output": out})
    import forma
    fresh = Forma(forma.Library(tmp_path / "fresh3"))
    report = fresh.harvest(str(out))
    assert "form.registered_non-profit" not in [p.fact_key for p in report.accepted]


def test_unreviewed_harvest_is_not_born_confirmed(tmp_path, filled_pdf):
    """Provenance is not vouching: a bulk import must still be confirmed once."""
    import forma
    fresh = Forma(forma.Library(tmp_path / "fresh4"))
    spec, ch = fresh.resolve(str(filled_pdf))
    ch.close()
    report = fresh.propose(spec)
    for p in report.proposals:
        p.accepted = True
    report.reviewed = False
    fresh.commit_harvest(report)
    fact = fresh.lib.get_fact("org.legal_name")
    assert not fact.confirmed and fact.confidence < 0.8


def test_reviewed_harvest_makes_the_next_fill_free(tmp_path, filled_pdf, grant_pdf):
    """The whole point: harvest once, then a blank copy of that form needs no
    interview at all."""
    import forma
    home = tmp_path / "fresh5"
    Forma(forma.Library(home)).harvest(str(filled_pdf), review=lambda p: True)

    f2 = Forma(forma.Library(home))
    spec, ch = f2.resolve(str(grant_pdf / "grant_form.pdf"))
    try:
        plan, mem, score = f2.plan(spec)
        assert mem is not None and score == 1.0
        assert f2.questions(plan) == []
        assert {p.key for p in plan.to_fill} >= {"org_name", "contact_email"}
    finally:
        ch.close()


def test_conflict_is_surfaced_not_silently_overwritten(tmp_path, filled_pdf):
    import forma
    lib2 = forma.Library(tmp_path / "fresh6")
    lib2.put_fact("org.legal_name", "A Different Society", confidence=0.9)
    f = Forma(lib2)
    spec, ch = f.resolve(str(filled_pdf))
    ch.close()
    report = f.propose(spec)
    conflict = next(p for p in report.proposals if p.fact_key == "org.legal_name")
    assert conflict.status == "conflict"
    assert conflict.existing_value == "A Different Society"


def test_rejected_proposal_is_not_learned(tmp_path, filled_pdf):
    import forma
    f = Forma(forma.Library(tmp_path / "fresh7"))
    f.harvest(str(filled_pdf), review=lambda p: p.fact_key != "person.email")
    assert f.lib.get_fact("org.legal_name") is not None
    assert f.lib.get_fact("person.email") is None


def test_signature_is_never_harvested(tmp_path, grant_pdf):
    import forma
    f = Forma(forma.Library(tmp_path / "fresh8"))
    spec, ch = f.resolve(str(grant_pdf / "tricky_form.pdf"))
    ch.close()
    report = f.propose(spec)
    assert "signature" not in [p.field_key for p in report.proposals]


def test_huge_forms_do_not_ask_hundreds_of_optional_questions(lib):
    """A 281-field form has ~258 optional unknowns; offering each is unusable."""
    from forma.model import FieldKind, FormField, FormSpec
    fields = [FormField(key="req", label="Required thing", kind=FieldKind.TEXT, required=True)]
    fields += [FormField(key=f"opt{i}", label=f"Optional {i}", kind=FieldKind.TEXT)
               for i in range(200)]

    class Ch:
        name = "pdf"
        def open(self, s): self.s = s
        def resolve(self): return FormSpec("", "pdf", self.s, "Big", list(fields))
        def close(self): pass

    f = Forma(lib, channel_factory=lambda s, **k: Ch())
    spec, ch = f.resolve("/tmp/big.pdf")
    plan, _, _ = f.plan(spec)
    assert [q.key for q in f.questions(plan)] == ["req"]
    assert len(plan.skipped) == 200

    f2 = Forma(lib, Policy(max_optional_questions=None),
               channel_factory=lambda s, **k: Ch())
    spec2, _ = f2.resolve("/tmp/big.pdf")
    plan2, _, _ = f2.plan(spec2)
    assert len(f2.questions(plan2)) == 201


def test_small_forms_still_offer_their_optional_fields(lib, grant_pdf):
    f = Forma(lib)
    spec, ch = f.resolve(str(grant_pdf / "grant_form.pdf"))
    try:
        plan, _, _ = f.plan(spec)
        assert "project_summary" in [q.key for q in f.questions(plan)]
    finally:
        ch.close()


def test_a_typed_signature_is_never_harvested(lib, tmp_path):
    """Harvest must not learn someone's typed signature as a reusable fact."""
    from forma.model import FieldKind, FormField, FormSpec
    fields = [
        FormField(key="Signature of the Applicant", label="Signature of the Applicant",
                  kind=FieldKind.TEXT, current_value="Robin Alder"),
        FormField(key="Name of Applicant", label="Name of Applicant",
                  kind=FieldKind.TEXT, current_value="Robin Alder"),
    ]
    spec = FormSpec("f1_x", "pdf", "/tmp/x.pdf", "X", fields)
    report = Forma(lib).propose(spec)
    keys = [p.field_key for p in report.proposals]
    assert "Name of Applicant" in keys
    assert "Signature of the Applicant" not in keys


def test_optional_cap_leaves_an_ordinary_municipal_form_askable(lib):
    """The cap protects against 281-field monsters; it must not blank a
    35-field permit where the author marked nothing required."""
    from forma.model import FieldKind, FormField, FormSpec
    fields = [FormField(key=f"f{i}", label=f"Field {i}", kind=FieldKind.TEXT)
              for i in range(35)]

    class Ch:
        name = "pdf"
        def open(self, s): self.s = s
        def resolve(self): return FormSpec("", "pdf", self.s, "Permit", list(fields))
        def close(self): pass

    f = Forma(lib, channel_factory=lambda s, **k: Ch())
    spec, _ = f.resolve("/tmp/permit.pdf")
    plan, _, _ = f.plan(spec)
    assert len(f.questions(plan)) == 35


def test_form_artefacts_are_not_offered_as_facts(lib, tmp_path):
    """Found by harvesting the real corpus: 725 of 3,039 proposals were
    things like "0", "S" and "8" - the state a radio stores and the single
    characters a comb box holds, not answers anyone would type again. A
    review queue nobody will read is not a review."""
    from forma.core import Forma, Policy
    from forma.model import FieldKind, FormField, FormSpec

    spec = FormSpec(
        fingerprint="", channel="pdf", source="x.pdf", title="t",
        fields=[
            FormField(key="org", label="Organisation", kind=FieldKind.TEXT,
                      current_value="Kootenay Riverside Arts Society"),
            FormField(key="initial", label="Initial", kind=FieldKind.TEXT,
                      current_value="S"),
            FormField(key="group", label="Applicant type", kind=FieldKind.RADIO,
                      options=["0", "1"], current_value="0"),
            FormField(key="province", label="Province", kind=FieldKind.SELECT,
                      options=["BC", "AB"], current_value="BC"),
        ])
    report = Forma(lib, Policy()).propose(spec)
    offered = {p.field_key for p in report.proposals}
    assert offered == {"org", "province"}, offered
    assert "initial" in report.empty and "group" in report.empty


def test_a_harvested_value_keeps_its_own_key_unless_the_match_is_certain(lib):
    """The harvest of 2,314 real values mis-keyed none of them. That is the
    conservative rule doing its job: a value only claims a global fact key
    when the field's label says plainly what it is, and otherwise stays
    scoped to the form it came from."""
    from forma.core import Forma, Policy
    from forma.model import FieldKind, FormField, FormSpec

    spec = FormSpec(
        fingerprint="", channel="pdf", source="x.pdf", title="t",
        fields=[
            FormField(key="e", label="Email address", kind=FieldKind.TEXT,
                      current_value="grants@kootenayriversidearts.ca"),
            FormField(key="q7", label="Name of the community served",
                      kind=FieldKind.TEXT, current_value="Nelson"),
        ])
    report = Forma(lib, Policy()).propose(spec)
    keys = {p.field_key: p.fact_key for p in report.proposals}
    assert keys["e"] == "person.email"            # unmistakable
    assert keys["q7"].startswith("form.")         # not a claim about the user


def test_telephone_number_earns_the_global_phone_key(lib):
    """Measured on the corpus: of 2,099 harvested values kept form-scoped,
    29 had a label that plainly named the fact - and 27 of those were the
    single commonest way a government form asks for a phone. "Telephone" was
    an alias; "Telephone number" was not, so the value helped that one form
    and no other."""
    from forma import matcher
    from forma.core import Forma, Policy
    from forma.model import FieldKind, FormField, FormSpec

    for label in ("Telephone number", "Telephone Number", "Phone number"):
        assert matcher.exact_alias(
            FormField(key="p", label=label, kind=FieldKind.TEXT)) == "person.phone"

    spec = FormSpec(fingerprint="", channel="pdf", source="x.pdf", title="t",
                    fields=[FormField(key="Part 1 - Telephone number",
                                      label="Telephone number",
                                      kind=FieldKind.TEXT,
                                      current_value="250-352-4417")])
    report = Forma(lib, Policy()).propose(spec)
    assert report.proposals[0].fact_key == "person.phone"

    # and the bar for a NEW global key stays where it was: a bare "Name" on a
    # complaint form may be the employer's, so it is left scoped to the form.
    bare = FormField(key="n", label="Name", kind=FieldKind.TEXT)
    assert matcher.exact_alias(bare) is None


def test_the_cap_does_not_act_on_a_required_flag_the_form_never_set(lib):
    """Found end to end on a real SSHRC grant application, printed.

    The flat channel cannot know required-ness, and not one real PDF in the
    corpus sets the flag - so on those forms "optional" is the absence of
    information, not information. The cap dropped every field Forma did not
    already know: 3 of 233 blanks filled, and the corpus as shipped covered
    0.327 of its fields while the harness, which lifts the cap, said 0.987.
    """
    from forma.model import FieldKind, FormField, FormSpec
    fields = [FormField(key=f"f{i}", label=f"Field {i}", kind=FieldKind.TEXT)
              for i in range(233)]

    class Ch:
        name = "flat"
        def open(self, s): self.s = s
        def resolve(self): return FormSpec("", "flat", self.s, "SSHRC", list(fields))
        def close(self): pass

    f = Forma(lib, channel_factory=lambda s, **k: Ch())   # the SHIPPED policy
    spec, _ = f.resolve("/tmp/printed.pdf")
    plan, _, _ = f.plan(spec)
    assert len(f.questions(plan)) == 233
    assert not any("unknown optional" in p.reason for p in plan.skipped)
