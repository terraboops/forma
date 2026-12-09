import pytest

from forma.channels import route
from forma.channels.base import ChannelError
from forma.matcher import best_candidate, exact_alias
from forma.model import FieldKind, FormField


@pytest.mark.parametrize("source,expected", [
    ("https://city.ca/permit", "web"),
    ("http://127.0.0.1:8000/f.html", "web"),
    ("/tmp/grant.pdf", "pdf"),
    ("./examples/form.html", "web"),
])
def test_routing(source, expected):
    assert route(source) == expected


def test_routing_rejects_unknown():
    with pytest.raises(ChannelError):
        route("/tmp/whatever.docx")


def test_heuristic_suggests_email():
    f = FormField(key="contact_email", label="Contact email", kind=FieldKind.EMAIL)
    key, score = best_candidate(f)
    assert key == "person.email" and score > 0.6


def test_exact_alias_is_stricter_than_the_suggester():
    """A fuzzy hit is enough to SUGGEST but not to mint a shared fact key."""
    f = FormField(key="emergency", label="Emergency contact name", kind=FieldKind.TEXT)
    key, score = best_candidate(f)
    assert key == "person.full_name" and score > 0.6     # suggestible
    assert exact_alias(f) is None                        # but not a global key


def test_exact_alias_splits_composite_labels():
    f = FormField(key="organizer", label="Organizer / Society name", kind=FieldKind.TEXT)
    assert exact_alias(f) == "org.legal_name"


def test_input_type_is_an_unambiguous_hint():
    f = FormField(key="x7", label="Reach you at", kind=FieldKind.TEL)
    assert exact_alias(f) == "person.phone"


# --- found in the real Nelson / RDEK corpus ---------------------------------

@pytest.mark.parametrize("key,label", [
    ("Signature5_es_:signer:signature", ""),          # Adobe Sign convention
    ("Signature of the Applicant", "Signature of the Applicant"),
    ("Signature", "Signature"),
    ("sig_block", "Sign here"),
])
def test_text_fields_on_a_signature_line_are_treated_as_signatures(key, label):
    """Municipal PDFs put signature lines in plain TEXT fields. Typing a name
    into one is forging a signature."""
    from forma.matcher import looks_like_signature
    assert looks_like_signature(FormField(key=key, label=label, kind=FieldKind.TEXT))


@pytest.mark.parametrize("key,label", [
    ("Date", "Date"),
    ("sig_date", "Signature Date"),
    ("Name of Applicant", "Name of Applicant"),
    ("printed_name", "Printed Name"),
])
def test_ordinary_fields_near_a_signature_are_still_fillable(key, label):
    from forma.matcher import looks_like_signature
    assert not looks_like_signature(FormField(key=key, label=label, kind=FieldKind.TEXT))
