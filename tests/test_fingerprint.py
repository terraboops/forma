"""Form identity: stable across URL/title churn, tolerant of small drift."""
from forma import fingerprint as fp
from forma.model import FieldKind, FormField, FormSpec


def spec(source, title, keys, channel="web"):
    return FormSpec(
        fingerprint="", channel=channel, source=source, title=title,
        fields=[FormField(key=k, kind=FieldKind.TEXT, required=True) for k in keys],
    )


def test_fingerprint_ignores_url_and_title():
    a = spec("https://city.ca/forms/parade-2025.aspx", "Parade Permit 2025", ["name", "date"])
    b = spec("https://city.ca/eservices/permit?id=88231", "Parade Permit 2026", ["name", "date"])
    assert fp.fingerprint(a) == fp.fingerprint(b)


def test_fingerprint_changes_with_structure():
    a = spec("u", "t", ["name", "date"])
    b = spec("u", "t", ["name", "date", "insurance"])
    assert fp.fingerprint(a) != fp.fingerprint(b)


def test_channel_separates_identity():
    a = spec("u", "t", ["name"], channel="web")
    b = spec("u", "t", ["name"], channel="pdf")
    assert fp.fingerprint(a) != fp.fingerprint(b)


def test_control_id_noise_is_normalized():
    a = spec("u", "t", ["ctl00_name", "date"])
    b = spec("u", "t", ["ctl12_name", "date"])
    assert fp.fingerprint(a) == fp.fingerprint(b)


def test_near_match_recognizes_a_drifted_form(lib):
    a = spec("u", "t", ["name", "date", "venue", "email"])
    a.fingerprint = fp.fingerprint(a)
    lib.remember_mapping(a.fingerprint, "name", fact_key="person.full_name")
    mem = lib.get_memory(a.fingerprint)
    mem.channel = "web"
    mem.field_keys = ["name", "date", "venue", "email"]
    lib.save_memory(mem)

    drifted = spec("u2", "t2", ["name", "date", "venue", "email", "insurance"])
    drifted.fingerprint = fp.fingerprint(drifted)
    found, score = fp.match_memory(lib, drifted)
    assert found is not None and 0.7 <= score < 1.0


def test_unrelated_form_is_not_matched(lib):
    a = spec("u", "t", ["name", "date"])
    a.fingerprint = fp.fingerprint(a)
    lib.remember_mapping(a.fingerprint, "name", fact_key="x")
    mem = lib.get_memory(a.fingerprint); mem.channel = "web"; mem.field_keys = ["name", "date"]
    lib.save_memory(mem)
    other = spec("u", "t", ["policy_number", "vehicle", "vin"])
    other.fingerprint = fp.fingerprint(other)
    found, _ = fp.match_memory(lib, other)
    assert found is None
