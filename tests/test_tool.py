"""forma-tool: the JSON contract Hermes drives."""
import json

from forma.tool import handle

ANSWERS = {
    "org_name": "Riverside Arts Society", "contact_email": "hello@example.org",
    "amount_requested": "$7,500", "project_summary": "Community arts week.",
    "is_registered": "yes", "funding_stream": "Arts",
}


def req(home, **kw):
    return handle({"home": str(home), **kw})


def test_help_describes_the_flow(tmp_path):
    r = req(tmp_path, action="help")
    assert r["status"] == "ok" and "plan" in r["actions"]


def test_plan_returns_questions(tmp_path, grant_pdf):
    r = req(tmp_path, action="plan", source=str(grant_pdf / "grant_form.pdf"))
    assert r["status"] == "ok" and r["recognized"] is False
    assert {q["key"] for q in r["questions"]} >= {"org_name", "contact_email"}


def test_fill_without_answers_escalates(tmp_path, grant_pdf):
    r = req(tmp_path, action="fill", source=str(grant_pdf / "grant_form.pdf"))
    assert r["status"] == "need_answers"
    assert "ask the user" in r["hint"]


def test_submit_needs_both_flags(tmp_path, grant_pdf):
    out = tmp_path / "o.pdf"
    r = req(tmp_path, action="fill", source=str(grant_pdf / "grant_form.pdf"),
            answers=ANSWERS, submit=True, out=str(out))
    assert r["submitted"] is False and not out.exists()
    assert "approved_by_user" in r["note"]

    r2 = req(tmp_path, action="fill", source=str(grant_pdf / "grant_form.pdf"),
             answers=ANSWERS, submit=True, approved_by_user=True, out=str(out))
    assert r2["submitted"] is True and out.exists()


def test_scanned_pdf_reports_not_fillable(tmp_path, grant_pdf):
    r = req(tmp_path, action="fill", source=str(grant_pdf / "scanned_form.pdf"))
    assert r["status"] == "not_fillable"


def test_facts_roundtrip(tmp_path):
    assert req(tmp_path, action="fact_set", key="person.email",
               value="a@b.ca")["fact"]["value"] == "a@b.ca"
    assert req(tmp_path, action="facts")["facts"]["person.email"]["value"] == "a@b.ca"


def test_forms_listing_after_a_fill(tmp_path, grant_pdf):
    req(tmp_path, action="fill", source=str(grant_pdf / "grant_form.pdf"),
        answers=ANSWERS, name="Nelson grant")
    forms = req(tmp_path, action="forms")["forms"]
    assert len(forms) == 1
    fp = next(iter(forms))
    assert req(tmp_path, action="form_show", key=fp)["form"]["name"] == "Nelson grant"


def test_response_is_json_serializable(tmp_path, grant_pdf):
    r = req(tmp_path, action="resolve", source=str(grant_pdf / "grant_form.pdf"))
    json.dumps(r)


def test_unknown_action_is_an_error(tmp_path):
    assert req(tmp_path, action="explode")["status"] == "error"


def test_error_when_source_missing(tmp_path):
    assert req(tmp_path, action="plan")["status"] == "error"


def test_force_flat_is_the_agents_way_of_insisting(tmp_path, monkeypatch):
    """The prose gate applies to the Hermes path too: an agent that wants the
    overlay rung pointed at a programme guide has to ask for it explicitly."""
    from forma.tool import _channel_kwargs
    assert _channel_kwargs({"flat": True}, "x.pdf")["prose_ok"] is False
    assert _channel_kwargs({"flat": True, "force_flat": True},
                           "x.pdf")["prose_ok"] is True
