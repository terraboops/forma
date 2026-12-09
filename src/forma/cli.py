"""forma CLI - the human driver (DESIGN §1, layer 2)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .channels import ChannelError, NotFillable, route
from .core import Forma, InteractiveAnswers, MappingAnswers, NeedAnswers, Policy
from .library import Library, default_home
from .model import Decision, jsonable


def _lib(args) -> Library:
    return Library(args.home)


def _forma(args) -> Forma:
    policy = Policy()
    if getattr(args, "min_confidence", None) is not None:
        policy.min_confidence = args.min_confidence
    if getattr(args, "trust_unconfirmed", False):
        policy.require_confirmed = False
    if getattr(args, "skip_optional", False):
        policy.ask_optional = False
    if getattr(args, "ask_optional", False):
        policy.max_optional_questions = None
    return Forma(_lib(args), policy)


def profile_dir(home: Path | None, name: str) -> Path:
    return (Path(home) if home else default_home()) / "profiles" / name


def _channel_kwargs(args, source: str) -> dict[str, Any]:
    if route(source) == "web":
        return {
            "user_data_dir": profile_dir(args.home, args.profile),
            "headless": not getattr(args, "headed", False),
            "screenshot_dir": getattr(args, "screenshots", None),
        }
    return {
        "output": getattr(args, "out", None),
        "flatten": getattr(args, "flatten", False),
        "flat": getattr(args, "flat", False),
        "prose_ok": getattr(args, "force_flat", False),
        "ocr": getattr(args, "ocr", False),
    }


def _parse_sets(pairs: list[str] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"--set expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k.strip()] = v
    return out


# ---------------- commands ----------------

def cmd_resolve(args) -> int:
    f = _forma(args)
    spec, channel = f.resolve(args.source, **_channel_kwargs(args, args.source))
    try:
        if args.json:
            print(json.dumps(jsonable(spec), indent=2))
        else:
            print(f"{spec.title or '(untitled)'}  [{spec.channel}]")
            print(f"fingerprint: {spec.fingerprint}")
            mem = f.lib.get_memory(spec.fingerprint)
            print(f"known form:  {'yes, filled %dx' % mem.fills if mem else 'no'}")
            print(f"{len(spec.fields)} field(s):")
            for fl in spec.fields:
                req = "*" if fl.required else " "
                opts = f"  options={fl.options}" if fl.options else ""
                print(f"  {req} {fl.key:<28} {fl.kind.value:<9} {fl.human()[:40]}{opts}")
    finally:
        channel.close()
    return 0


def cmd_plan(args) -> int:
    f = _forma(args)
    spec, channel = f.resolve(args.source, **_channel_kwargs(args, args.source))
    try:
        plan, mem, score = f.plan(spec, overrides=_parse_sets(args.set))
        payload = {
            "fingerprint": spec.fingerprint,
            "title": spec.title,
            "channel": spec.channel,
            "recognized": mem is not None,
            "recognition_score": round(score, 3),
            "autofill": [
                {"key": p.key, "value": p.value, "source": p.source,
                 "confidence": p.confidence, "reason": p.reason}
                for p in plan.to_fill
            ],
            "questions": [q.to_dict() for q in f.questions(plan)],
            "skip": [{"key": p.key, "reason": p.reason} for p in plan.skipped],
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"{spec.title or spec.source}  [{spec.channel}]  {spec.fingerprint}")
            print(f"recognized: {payload['recognized']} ({payload['recognition_score']})")
            print(f"\nwill auto-fill ({len(payload['autofill'])}):")
            for a in payload["autofill"]:
                print(f"  {a['key']:<28} = {a['value']!r}   <- {a['source']} ({a['reason']})")
            print(f"\nwill ask ({len(payload['questions'])}):")
            for q in payload["questions"]:
                sug = f"   [suggest {q['suggestion']!r}]" if q["suggestion"] else ""
                print(f"  {q['key']:<28} {q['prompt']}{sug}")
            print(f"\nwill skip ({len(payload['skip'])}):")
            for s in payload["skip"]:
                print(f"  {s['key']:<28} {s['reason']}")
    finally:
        channel.close()
    return 0


def cmd_fill(args) -> int:
    f = _forma(args)
    answers: dict[str, Any] = {}
    if args.answers:
        answers = json.loads(Path(args.answers).read_text())
    provider = (
        MappingAnswers(answers, accept_suggestions=args.accept_suggestions)
        if args.non_interactive else InteractiveAnswers()
    )
    if answers and not args.non_interactive:
        provider = _ChainProvider(MappingAnswers(answers, args.accept_suggestions),
                                  InteractiveAnswers())

    def confirm(result) -> bool:
        # DESIGN §3.6 / §5: explicit approval before anything goes to a third party.
        # In --json mode the review goes to stderr so stdout stays parseable.
        out = (lambda m: print(m, file=sys.stderr)) if args.json else print
        out("\n--- review before submit ---")
        for r in result.report.results:
            mark = "ok " if r.ok else "FAIL"
            out(f"  [{mark}] {r.key:<28} = {r.written!r}")
        for r in result.report.failures:
            out(f"  ! {r.key}: {r.error}")
        if args.yes:
            out("(--yes given: approving)")
            return True
        return input("\nsubmit this form? [y/N] ").strip().lower() in ("y", "yes")

    try:
        result = f.run(
            args.source, provider,
            overrides=_parse_sets(args.set),
            submit=args.submit,
            learn=not args.no_learn,
            name=args.name or "",
            channel_kwargs=_channel_kwargs(args, args.source),
            on_confirm=confirm if args.submit else None,
        )
    except NeedAnswers as exc:
        print(json.dumps({
            "status": "need_answers",
            "fingerprint": exc.spec.fingerprint,
            "questions": [q.to_dict() for q in exc.questions],
        }, indent=2))
        return 2
    except NotFillable as exc:
        print(json.dumps({"status": "not_fillable", "error": str(exc)}, indent=2))
        return 3
    except ChannelError as exc:
        print(json.dumps({"status": "channel_error", "error": str(exc)}, indent=2))
        return 4

    summary = result.summary()
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"\nform: {result.spec.title or result.spec.source}")
        print(f"fingerprint: {result.spec.fingerprint} (recognized={result.recognized})")
        for r in result.report.results:
            print(f"  [{'ok ' if r.ok else 'FAIL'}] {r.key:<28} = {r.written!r}")
        for r in result.report.failures:
            print(f"  ! {r.key}: {r.error}")
        for r in result.report.results:
            if r.warning:
                print(f"  ~ {r.key}: {r.warning}")
        # What the PAGE shows, which the field dictionary cannot tell you.
        illegible = [k for k, rep in (result.evidence or {}).items()
                     if not rep.get("ok")]
        if illegible:
            print(f"\n{len(illegible)} value(s) are stored but do not render "
                  f"legibly in their box:")
            for k in illegible[:10]:
                rep = result.evidence[k]
                print(f"  ? {k:<28} page shows {rep.get('page_shows','')!r}")
        print(f"submitted: {result.submitted}  {result.commit}")
    return 0 if result.report.ok else 1


class _ChainProvider:
    def __init__(self, *providers):
        self.providers = providers

    def answer(self, q):
        last: Exception | None = None
        for p in self.providers:
            try:
                return p.answer(q)
            except KeyError as exc:
                last = exc
        raise last or KeyError(q.key)


def cmd_harvest(args) -> int:
    """Seed the library from a form the user already filled in."""
    f = _forma(args)
    spec, channel = f.resolve(args.source, **_channel_kwargs(args, args.source))
    try:
        report = f.propose(spec)
    finally:
        channel.close()

    if not report.proposals:
        print(f"nothing to harvest: {len(report.empty)} field(s), all empty")
        return 1

    if args.yes:
        # unreviewed bulk import: accepted, but NOT born confirmed
        for p in report.proposals:
            p.accepted = True
        report.reviewed = False
    else:
        print(f"{spec.title or spec.source}  [{spec.channel}]")
        print(f"{len(report.proposals)} value(s) found, {len(report.empty)} field(s) empty.\n")
        for p in report.proposals:
            if p.status == "same":
                print(f"  = {p.fact_key:<28} {p.value!r}  (already known)")
                p.accepted = True
                continue
            if p.status == "conflict":
                print(f"  ! {p.fact_key:<28} {p.existing_value!r} -> {p.value!r}")
                prompt = "    replace the known value? [y/N] "
            else:
                print(f"  + {p.fact_key:<28} {p.value!r}")
                prompt = f"    learn as {p.fact_key}? [Y/n] "
            ans = input(prompt).strip().lower()
            p.accepted = (ans in ("y", "yes")) if p.status == "conflict" else (ans != "n")
        report.reviewed = True

    f.commit_harvest(report, name=args.name or "")
    s = report.summary()
    if args.json:
        print(json.dumps(s, indent=2))
    else:
        c = s["counts"]
        print(f"\nlearned {len(s['learned'])} fact(s): "
              f"{c['new']} new, {c['same']} confirmed, {c['conflict']} corrected"
              f"{'' if report.reviewed else ' (unreviewed - will still be asked once)'}")
        print(f"form remembered as {spec.fingerprint}")
    return 0


def cmd_login(args) -> int:
    """One-time manual login into Forma's own persistent profile.

    This is the answer to DESIGN §7.3's open item: Forma does not try to reuse
    the user's live Chrome profile (locked by the running browser, and a privacy
    blast radius). It owns a profile, the user logs into it by hand once, and the
    cookies the site writes are what persist. No password ever reaches Forma.
    """
    from .channels.web import WebChannel
    prof = profile_dir(args.home, args.profile)
    ch = WebChannel(user_data_dir=prof, headless=False, allow_login_page=True)
    print(f"opening {args.url} in profile {prof}")
    ch.open(args.url)
    try:
        input("log in in the browser window, then press Enter here... ")
        print(f"current url: {ch.page.url}")
        print(f"session saved to {prof}")
    finally:
        ch.close()
    return 0


def cmd_facts(args) -> int:
    lib = _lib(args)
    if args.action == "list":
        facts = lib.all_facts()
        if args.json:
            print(json.dumps({k: jsonable(v) for k, v in facts.items()}, indent=2))
        else:
            if not facts:
                print("(library is empty)")
            for k, fct in sorted(facts.items()):
                flag = "confirmed" if fct.confirmed else "unconfirmed"
                print(f"{k:<28} = {fct.value!r}   ({flag}, conf {fct.confidence:.2f}, "
                      f"used {fct.uses}x, v{fct.version})")
    elif args.action == "get":
        fct = lib.get_fact(args.key)
        print(json.dumps(jsonable(fct), indent=2) if fct else f"no fact {args.key!r}")
        return 0 if fct else 1
    elif args.action == "set":
        fct = lib.put_fact(args.key, args.value, label=args.label or "",
                           confidence=args.confidence, source="cli")
        print(f"{fct.key} = {fct.value!r} (v{fct.version}, conf {fct.confidence})")
    elif args.action == "forget":
        print("forgotten" if lib.forget_fact(args.key) else f"no fact {args.key!r}")
    elif args.action == "prune":
        dropped = lib.prune()
        print(f"pruned {len(dropped)}: {dropped}")
    return 0


def cmd_forms(args) -> int:
    lib = _lib(args)
    if args.action == "list":
        forms = lib.index().get("forms", {})
        if args.json:
            print(json.dumps(forms, indent=2))
        else:
            if not forms:
                print("(no remembered forms)")
            for fp, m in forms.items():
                print(f"{fp}  {m.get('channel',''):<4} fills={m.get('fills',0):<3} "
                      f"{m.get('name','')}")
    elif args.action == "show":
        fp = lib.find_form(args.key) or args.key
        mem = lib.get_memory(fp)
        if mem is None:
            print(f"no memory for {args.key!r}")
            return 1
        print(json.dumps(jsonable(mem), indent=2))
    elif args.action == "reindex":
        print(f"reindexed {lib.rebuild_index()} form(s)")
    elif args.action == "forget":
        fp = lib.find_form(args.key) or args.key
        p = lib.memory_dir / f"{fp}.json"
        if p.exists():
            p.unlink()
            lib.rebuild_index()
            print(f"forgot {fp}")
        else:
            print(f"no memory for {args.key!r}")
            return 1
    return 0


def cmd_doctor(args) -> int:
    lib = _lib(args)
    checks: list[tuple[str, bool, str]] = []
    checks.append(("library home", lib.home.exists(), str(lib.home)))
    try:
        import playwright  # noqa: F401
        ok_pw = True
        detail = "installed"
    except ImportError:
        ok_pw, detail = False, "pip install playwright"
    checks.append(("playwright", ok_pw, detail))
    if ok_pw:
        try:
            from playwright.sync_api import sync_playwright

            from .browser import launch
            with sync_playwright() as p:
                b, which = launch(p, headless=True)
                v = b.version
                b.close()
            checks.append(("browser", True, f"{v} ({which})"))
        except Exception as exc:
            checks.append(("browser", False, f"{exc} (run: playwright install chromium, "
                                             "or install Google Chrome)"))
    try:
        import pymupdf
        checks.append(("pymupdf", True, pymupdf.__doc__ or "installed"))
    except ImportError:
        checks.append(("pymupdf", False, "pip install pymupdf"))
    checks.append(("facts", True, f"{len(lib.all_facts())} fact(s)"))
    checks.append(("forms", True, f"{len(lib.index().get('forms', {}))} remembered"))
    profiles = sorted(p.name for p in (lib.home / "profiles").glob("*")) if (lib.home / "profiles").exists() else []
    checks.append(("browser profiles", True, ", ".join(profiles) or "(none - run `forma login`)"))
    bad = 0
    for name, ok, detail in checks:
        bad += 0 if ok else 1
        print(f"[{'ok ' if ok else 'FAIL'}] {name:<18} {detail}")
    return 0 if bad == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser("forma", description="fill forms from a learned answer library")
    p.add_argument("--version", action="version", version=f"forma {__version__}")
    p.add_argument("--home", type=Path, default=None, help="library dir (default ~/.forma or $FORMA_HOME)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp, *, browser=True):
        sp.add_argument("source", help="form URL, .html file, or .pdf path")
        sp.add_argument("--json", action="store_true")
        sp.add_argument("--profile", default="default", help="browser profile to use")
        sp.add_argument("--headed", action="store_true", help="show the browser")
        sp.add_argument("--screenshots", type=Path, default=None)
        sp.add_argument("--out", type=Path, default=None, help="PDF output path")
        sp.add_argument("--flatten", action="store_true", help="flatten filled PDF")
        sp.add_argument("--ocr", action="store_true",
                        help="OCR a scanned PDF to find its blanks (implies "
                             "--flat; needs Tesseract; accuracy varies)")
        sp.add_argument("--flat", action="store_true",
                        help="treat a non-fillable PDF as a flat form and draw "
                             "answers onto the page (weaker verification)")
        sp.add_argument("--force-flat", action="store_true",
                        help="overlay-fill even when the document reads as prose "
                             "rather than a form (a guide, a brochure)")
        sp.add_argument("--min-confidence", type=float, default=None)
        sp.add_argument("--trust-unconfirmed", action="store_true",
                        help="relax escalation: allow auto-fill from unconfirmed facts")
        sp.add_argument("--skip-optional", action="store_true",
                        help="don't offer optional fields we know nothing about")
        sp.add_argument("--ask-optional", action="store_true",
                        help="offer every optional field, however many there are")

    sp = sub.add_parser("resolve", help="read a form's fields"); add_common(sp); sp.set_defaults(func=cmd_resolve)
    sp = sub.add_parser("plan", help="show what would be filled vs asked"); add_common(sp)
    sp.add_argument("--set", action="append", help="key=value override")
    sp.set_defaults(func=cmd_plan)

    sp = sub.add_parser("fill", help="interview, fill, verify, learn"); add_common(sp)
    sp.add_argument("--set", action="append", help="key=value override")
    sp.add_argument("--answers", type=Path, help="JSON file of {field_key: value}")
    sp.add_argument("--non-interactive", action="store_true",
                    help="never prompt; exit 2 with the questions instead")
    sp.add_argument("--accept-suggestions", action="store_true",
                    help="take library suggestions without asking (relaxes escalation)")
    sp.add_argument("--submit", action="store_true", help="submit/save after confirmation")
    sp.add_argument("--yes", action="store_true", help="skip the interactive confirm prompt")
    sp.add_argument("--no-learn", action="store_true")
    sp.add_argument("--name", default="", help="name to remember this form by")
    sp.set_defaults(func=cmd_fill)

    sp = sub.add_parser("harvest", help="seed the library from an already-filled form")
    add_common(sp)
    sp.add_argument("--yes", action="store_true",
                    help="accept everything without review (facts stay unconfirmed)")
    sp.add_argument("--name", default="", help="name to remember this form by")
    sp.set_defaults(func=cmd_harvest)

    sp = sub.add_parser("login", help="one-time manual login into Forma's profile")
    sp.add_argument("url")
    sp.add_argument("--profile", default="default")
    sp.set_defaults(func=cmd_login)

    sp = sub.add_parser("facts", help="inspect/edit the answer library")
    sp.add_argument("action", choices=["list", "get", "set", "forget", "prune"])
    sp.add_argument("key", nargs="?")
    sp.add_argument("value", nargs="?")
    sp.add_argument("--label", default="")
    sp.add_argument("--confidence", type=float, default=0.9)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_facts)

    sp = sub.add_parser("forms", help="inspect remembered forms")
    sp.add_argument("action", choices=["list", "show", "forget", "reindex"])
    sp.add_argument("key", nargs="?")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_forms)

    sp = sub.add_parser("doctor", help="check the install")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("tool", help="JSON-in/JSON-out driver for Hermes")
    sp.add_argument("payload", nargs="?", help="JSON request (default: read stdin)")
    sp.set_defaults(func=_cmd_tool)
    return p


def _cmd_tool(args) -> int:
    from .tool import main as tool_main
    return tool_main(args)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except NotFillable as exc:
        print(f"not fillable: {exc}", file=sys.stderr)
        return 3
    except ChannelError as exc:
        print(f"channel error: {exc}", file=sys.stderr)
        return 4
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
