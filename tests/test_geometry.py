"""Geometric form and slot identity.

An AcroForm gets identity free from its field names. A scan has none: labels
come from OCR, and OCR renames things between two passes over the same sheet
("Length of Residency" / "LengthofResidency"). Identity therefore has to come
from where the blanks are, not what they are called.
"""
import pytest

from forma import geometry
from forma.model import FieldKind, FormField, FormSpec


def field(key, page=0, x=0.1, y=0.2, w=0.5, label=""):
    return FormField(key=key, label=label or key, kind=FieldKind.TEXT,
                     meta={"geo": [page, x, y, w]})


def spec(fields, channel="flat"):
    return FormSpec(fingerprint="", channel=channel, source="/tmp/x.pdf",
                    title="X", fields=fields)


def test_geometry_is_read_off_a_field():
    g = geometry.of_field(field("a", x=0.25, y=0.4, w=0.3))
    assert (g.page, g.x, g.y, g.w) == (0, 0.25, 0.4, 0.3)


def test_a_field_without_geometry_is_ignored():
    assert geometry.of_field(FormField(key="a", kind=FieldKind.TEXT)) is None
    assert geometry.has_geometry(spec([FormField(key="a", kind=FieldKind.TEXT)])) is False


def test_fingerprint_ignores_labels_entirely():
    """The whole point: OCR renaming a blank must not change the form."""
    a = spec([field("length_of_residency"), field("home_phone", y=0.3)])
    b = spec([field("lengthofresidency"), field("HomePhone:", y=0.3)])
    assert geometry.fingerprint(a) == geometry.fingerprint(b)


def test_fingerprint_changes_when_the_layout_changes():
    a = spec([field("x", y=0.20), field("y", y=0.30)])
    b = spec([field("x", y=0.20), field("y", y=0.55)])
    assert geometry.fingerprint(a) != geometry.fingerprint(b)


def test_small_jitter_survives_quantisation():
    """A point or two of scanner crop must not change identity."""
    a = spec([field("a", x=0.201, y=0.402), field("b", x=0.201, y=0.502)])
    b = spec([field("a", x=0.203, y=0.404), field("b", x=0.203, y=0.504)])
    assert geometry.fingerprint(a) == geometry.fingerprint(b)


def test_containment_answers_a_different_question_than_jaccard():
    """Two scans of one page legitimately detect different numbers of blanks:
    noise changes how many faint rules are picked up. Jaccard reads that as a
    different form; containment reads it as the same form seen less completely.
    """
    remembered = [f"p0:r{i:03d}:c10:w20" for i in range(60)]
    seen = remembered[:31] + [f"p0:r{900+i}:c10:w20" for i in range(17)]
    assert geometry.overlap(seen, remembered) < 0.45
    ratio, shared = geometry.containment(seen, remembered)
    assert ratio > 0.6 and shared == 31


def test_containment_reports_the_raw_count_too():
    """A ratio alone is dangerous on sparse forms - three blanks can hit 1.0 by
    coincidence - so callers can require a minimum number of real matches."""
    ratio, shared = geometry.containment(["a", "b", "c"], ["a", "b", "c", "d"])
    assert ratio == 1.0 and shared == 3


# --- slot alignment ---------------------------------------------------------

def _entry(geo):
    return {"fact_key": "person.email", "geo": geo, "hits": 1}


def test_alignment_reattaches_a_renamed_slot():
    fields = [field("lengthofresidency", x=0.20, y=0.40)]
    remembered = {"length_of_residency": _entry([0, 0.201, 0.402, 0.5])}
    assert geometry.align(fields, remembered) == {
        "lengthofresidency": "length_of_residency"}


def test_alignment_refuses_a_slot_that_is_too_far_away():
    fields = [field("a", x=0.20, y=0.40)]
    remembered = {"b": _entry([0, 0.20, 0.85, 0.5])}
    assert geometry.align(fields, remembered) == {}


def test_alignment_is_one_to_one():
    """A spurious extra blank detected in one scan must not steal another
    blank's identity."""
    fields = [field("real", x=0.20, y=0.400), field("spurious", x=0.20, y=0.404)]
    remembered = {"stored": _entry([0, 0.20, 0.401, 0.5])}
    result = geometry.align(fields, remembered)
    assert list(result.values()) == ["stored"]
    assert result == {"real": "stored"}


def test_alignment_prefers_the_nearest_candidate():
    fields = [field("a", x=0.20, y=0.400)]
    remembered = {"far": _entry([0, 0.20, 0.415, 0.5]),
                  "near": _entry([0, 0.20, 0.401, 0.5])}
    assert geometry.align(fields, remembered) == {"a": "near"}


def test_alignment_does_not_cross_pages():
    fields = [field("a", page=1, x=0.2, y=0.4)]
    remembered = {"b": _entry([0, 0.2, 0.4, 0.5])}
    assert geometry.align(fields, remembered) == {}
