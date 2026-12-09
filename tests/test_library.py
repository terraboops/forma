"""forma-lib: plain files, versioning, dedup, confirmation, atomicity."""
import json

from forma.library import Library, normalize_key


def test_put_and_get_roundtrip_on_disk(lib, tmp_path):
    lib.put_fact("person.email", "a@b.ca", confidence=0.9)
    reopened = Library(lib.home)
    assert reopened.get_fact("person.email").value == "a@b.ca"
    # human-editable: it really is readable JSON on disk
    raw = json.loads((lib.home / "facts.json").read_text())
    assert raw["facts"]["person.email"]["value"] == "a@b.ca"


def test_facts_file_is_permission_gated(lib):
    lib.put_fact("person.email", "a@b.ca")
    assert oct((lib.home / "facts.json").stat().st_mode)[-3:] == "600"


def test_same_value_dedups_instead_of_versioning(lib):
    lib.put_fact("org.legal_name", "Riverside Arts", confidence=0.6)
    f = lib.put_fact("org.legal_name", "Riverside Arts", confidence=0.95)
    assert f.version == 1 and f.confidence == 0.95 and f.history == []


def test_correction_supersedes_and_resets_confirmation(lib):
    lib.put_fact("person.phone", "111")
    lib.touch_fact("person.phone")
    assert lib.get_fact("person.phone").confirmed
    f = lib.put_fact("person.phone", "222", source="correction")
    assert f.version == 2
    assert f.history[0]["value"] == "111"
    # a corrected fact must re-earn trust before it can auto-fill again
    assert not f.confirmed


def test_history_is_bounded(lib):
    for i in range(12):
        lib.put_fact("k", f"v{i}")
    assert len(lib.get_fact("k").history) == 5


def test_prune_drops_only_stale_unused_low_confidence(lib):
    import time
    lib.put_fact("junk", "x", confidence=0.1)
    lib.get_fact("junk").updated = time.time() - 900 * 86400
    lib._save_facts()
    lib.put_fact("keep", "y", confidence=0.9)
    dropped = lib.prune()
    assert dropped == ["junk"] and lib.get_fact("keep") is not None


def test_form_memory_roundtrip_and_index(lib):
    lib.remember_mapping("f1_abc", "email_field", fact_key="person.email", label="Email")
    mem = lib.get_memory("f1_abc")
    assert mem.mapping_for("email_field")["fact_key"] == "person.email"
    assert "f1_abc" in lib.index()["forms"]
    assert lib.find_form("f1_ab") == "f1_abc"


def test_rebuild_index_from_files(lib):
    lib.remember_mapping("f1_abc", "x", fact_key=None, value="lit")
    lib.index_path.unlink()
    assert lib.rebuild_index() == 1
    assert "f1_abc" in lib.index()["forms"]


def test_normalize_key():
    assert normalize_key("  Org Legal Name! ") == "org_legal_name"
