"""forma-tool - the Hermes wrapper (DESIGN §2, layer 2 driver).

A single JSON-in / JSON-out entry point so an agent can drive Forma without
parsing human CLI output:

    echo '{"action":"plan","source":"https://..."}' | forma tool

Design rule enforced here rather than trusted to the caller: a submit requires
BOTH `submit: true` and `approved_by_user: true`. An agent cannot approve on
the user's behalf by setting one flag (DESIGN §3.6, §5).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .channels import ChannelError, NotFillable, route
from .core import Forma, MappingAnswers, NeedAnswers, Policy
from .library import Library, default_home
from .model import jsonable


def _home(req: dict[str, Any]) -> Path:
    return Path(req["home"]) if req.get("home") else default_home()


def _forma(req: dict[str, Any]) -> Forma:
    policy = Policy()
    if "min_confidence" in req:
        policy.min_confidence = float(req["min_confidence"])
    if req.get("ask_optional"):
        policy.max_optional_questions = None
    return Forma(Library(_home(req)), policy)


def _channel_kwargs(req: dict[str, Any], source: str) -> dict[str, Any]:
    if route(source) == "web":
        return {
            "user_data_dir": _home(req) / "profiles" / req.get("profile", "default"),
            "headless": not req.get("headed", False),
            "screenshot_dir": req.get("screenshot_dir"),
        }
    return {"output": req.get("out"), "flatten": bool(req.get("flatten", False)),
            "flat": bool(req.get("flat", False)),
            "ocr": bool(req.get("ocr", False)),
            # An agent that wants the overlay rung pointed at a programme guide
            # has to say so in as many words, exactly as a human does.
            "prose_ok": bool(req.get("force_flat", False))}


def handle(req: dict[str, Any]) -> dict[str, Any]:
    action = req.get("action")
    if action in (None, "help"):
        return {
            "status": "ok",
            "actions": ["doctor", "resolve", "plan", "fill", "harvest", "facts",
                        "fact_set", "forms", "form_show"],
            "flow": "plan -> ask the user the returned questions -> "
                    "fill with {answers} -> review summary -> "
                    "fill again with submit+approved_by_user to send",
        }

    if action == "doctor":
        from .cli import build_parser, cmd_doctor
        import io, contextlib
        args = build_parser().parse_args(["--home", str(_home(req)), "doctor"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cmd_doctor(args)
        return {"status": "ok" if code == 0 else "degraded", "report": buf.getvalue().splitlines()}

    if action in ("facts", "fact_set", "forms", "form_show"):
        lib = Library(_home(req))
        if action == "facts":
            return {"status": "ok",
                    "facts": {k: jsonable(v) for k, v in lib.all_facts().items()}}
        if action == "fact_set":
            fact = lib.put_fact(req["key"], req["value"], label=req.get("label", ""),
                                confidence=float(req.get("confidence", 0.9)),
                                source=req.get("source", "hermes"))
            return {"status": "ok", "fact": jsonable(fact)}
        if action == "forms":
            return {"status": "ok", "forms": lib.index().get("forms", {})}
        fp = lib.find_form(req["key"]) or req["key"]
        mem = lib.get_memory(fp)
        return ({"status": "ok", "form": jsonable(mem)} if mem
                else {"status": "error", "error": f"no memory for {req['key']!r}"})

    source = req.get("source")
    if not source:
        return {"status": "error", "error": "source is required"}
    f = _forma(req)

    try:
        if action == "resolve":
            spec, channel = f.resolve(source, **_channel_kwargs(req, source))
            try:
                return {"status": "ok", "form": jsonable(spec)}
            finally:
                channel.close()

        if action == "plan":
            spec, channel = f.resolve(source, **_channel_kwargs(req, source))
            try:
                plan, mem, score = f.plan(spec, overrides=req.get("set") or {})
                return {
                    "status": "ok",
                    "fingerprint": spec.fingerprint,
                    "title": spec.title,
                    "channel": spec.channel,
                    "recognized": mem is not None,
                    "recognition_score": round(score, 3),
                    "autofill": [{"key": p.key, "value": p.value, "source": p.source,
                                  "confidence": p.confidence, "reason": p.reason}
                                 for p in plan.to_fill],
                    "questions": [q.to_dict() for q in f.questions(plan)],
                    "skip": [{"key": p.key, "reason": p.reason} for p in plan.skipped],
                }
            finally:
                channel.close()

        if action == "harvest":
            spec, channel = f.resolve(source, **_channel_kwargs(req, source))
            try:
                report = f.propose(spec)
            finally:
                channel.close()
            if not req.get("accept"):
                # default: propose only, so the user reviews before anything is learned
                return {"status": "review_harvest", "fingerprint": spec.fingerprint,
                        "title": spec.title,
                        "proposals": [p.to_dict() for p in report.proposals],
                        "empty_fields": len(report.empty),
                        "hint": "show the user these values; re-call with "
                                "{'accept': [field_key, ...]} for the ones they confirm"}
            accept = set(req["accept"]) if req["accept"] is not True else None
            for p in report.proposals:
                p.accepted = True if accept is None else (p.field_key in accept)
            report.reviewed = True
            f.commit_harvest(report, name=req.get("name", ""))
            return {"status": "ok", **report.summary()}

        if action == "fill":
            submit = bool(req.get("submit")) and bool(req.get("approved_by_user"))
            if req.get("submit") and not req.get("approved_by_user"):
                note = ("submit requested without approved_by_user - ran as a dry "
                        "run. Show the user the summary and re-call with "
                        "approved_by_user:true.")
            else:
                note = ""
            provider = MappingAnswers(req.get("answers") or {},
                                      accept_suggestions=bool(req.get("accept_suggestions")))
            result = f.run(
                source, provider,
                overrides=req.get("set") or {},
                submit=submit,
                learn=not req.get("no_learn", False),
                name=req.get("name", ""),
                channel_kwargs=_channel_kwargs(req, source),
            )
            out = {"status": "ok", **result.summary()}
            if note:
                out["note"] = note
            return out

        return {"status": "error", "error": f"unknown action {action!r}"}

    except NeedAnswers as exc:
        return {
            "status": "need_answers",
            "fingerprint": exc.spec.fingerprint,
            "title": exc.spec.title,
            "questions": [q.to_dict() for q in exc.questions],
            "hint": "ask the user these one at a time, then re-call fill with "
                    "{'answers': {key: value}}",
        }
    except NotFillable as exc:
        return {"status": "not_fillable", "error": str(exc)}
    except ChannelError as exc:
        return {"status": "channel_error", "error": str(exc)}


def main(args=None) -> int:
    payload = getattr(args, "payload", None) if args is not None else None
    raw = payload if payload else sys.stdin.read()
    try:
        req = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        print(json.dumps({"status": "error", "error": f"bad JSON: {exc}"}))
        return 1
    if args is not None and getattr(args, "home", None) and "home" not in req:
        req["home"] = str(args.home)
    resp = handle(req)
    print(json.dumps(resp, indent=2, default=str))
    return 0 if resp.get("status") in ("ok", "need_answers") else 1


if __name__ == "__main__":
    raise SystemExit(main())
