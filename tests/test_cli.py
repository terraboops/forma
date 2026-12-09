"""CLI driver smoke tests - exit codes are part of the contract."""
import json

import pytest

from forma.cli import main


def run(capsys, *argv):
    code = main(list(argv))
    return code, capsys.readouterr()


def test_resolve_json(capsys, tmp_path, grant_pdf):
    code, out = run(capsys, "--home", str(tmp_path), "resolve",
                    str(grant_pdf / "grant_form.pdf"), "--json")
    assert code == 0
    assert json.loads(out.out)["channel"] == "pdf"


def test_plan_human_readable(capsys, tmp_path, grant_pdf):
    code, out = run(capsys, "--home", str(tmp_path), "plan", str(grant_pdf / "grant_form.pdf"))
    assert code == 0 and "will ask" in out.out


def test_fill_non_interactive_without_answers_exits_2(capsys, tmp_path, grant_pdf):
    code, out = run(capsys, "--home", str(tmp_path), "fill",
                    str(grant_pdf / "grant_form.pdf"), "--non-interactive")
    assert code == 2
    assert json.loads(out.out)["status"] == "need_answers"


def test_fill_scanned_exits_3(capsys, tmp_path, grant_pdf):
    code, out = run(capsys, "--home", str(tmp_path), "fill",
                    str(grant_pdf / "scanned_form.pdf"), "--non-interactive")
    assert code == 3


def test_facts_set_get_forget(capsys, tmp_path):
    assert run(capsys, "--home", str(tmp_path), "facts", "set", "person.email", "a@b.ca")[0] == 0
    code, out = run(capsys, "--home", str(tmp_path), "facts", "get", "person.email")
    assert code == 0 and "a@b.ca" in out.out
    assert run(capsys, "--home", str(tmp_path), "facts", "forget", "person.email")[0] == 0
    assert run(capsys, "--home", str(tmp_path), "facts", "get", "person.email")[0] == 1


def test_forms_show_missing_exits_1(capsys, tmp_path):
    assert run(capsys, "--home", str(tmp_path), "forms", "show", "nope")[0] == 1


def test_doctor(capsys, tmp_path):
    code, out = run(capsys, "--home", str(tmp_path), "doctor")
    assert "playwright" in out.out and "pymupdf" in out.out
    assert code == 0
