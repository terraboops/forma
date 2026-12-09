"""Leave a form half-filled, come back to it, and see what Forma says.

A grant application is not filled in one sitting. This exercises the return
trip on both channels:

  * a real PDF, which persists by itself - fill some of it, close the file,
    reopen the written copy later;
  * a real web form, whose builder keeps save-and-resume on its own server
    and so cannot be resumed offline: the half-filled page is saved as it
    stood and reopened, which is the same question asked of the same markup.

Nothing is submitted and nothing leaves the machine.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

from forma.core import Forma, MappingAnswers, Policy  # noqa: E402
from forma.library import Library  # noqa: E402

from harness import HOME, Synthetic, seed_library  # noqa: E402
from web_harness import _routes  # noqa: E402

PDF = ROOT / "pdf" / "halifax-community-grants.pdf"
WEB = ROOT / "web" / "grant-sctf-community.html"


def _forma() -> Forma:
    shutil.rmtree(HOME, ignore_errors=True)
    lib = Library(HOME)
    seed_library(lib)
    policy = Policy()
    policy.max_optional_questions = None
    return Forma(lib, policy)


def pdf_round_trip(f: Forma) -> dict:
    out = ROOT / "out" / "resumed-halifax.pdf"
    spec, channel = f.resolve(str(PDF))
    keys = [x.key for x in spec.fields if x.kind.value == "text"][:5]
    channel.close()
    answers = dict(zip(keys, ["Kootenay Riverside Arts Society", "Avery Lindqvist",
                              "412 Victoria Street", "Nelson", "250-352-4417"]))
    first = f.run(str(PDF), MappingAnswers(answers), submit=True,
                  on_confirm=lambda _r: True, channel_kwargs={"output": str(out)})
    wrote = {r.key: r.written for r in first.report.results if r.ok}

    back = f.review(str(out))
    answered = dict(back.answered)
    kept = [k for k in wrote if str(answered.get(k, "")).strip() == str(wrote[k]).strip()]
    return {"channel": "pdf", "form": PDF.name, "wrote": len(wrote),
            "answered": len(back.answered), "outstanding": len(back.outstanding),
            "recognized": back.recognized, "filled_before": back.filled_before,
            "kept": len(kept), "of": len(wrote)}


def web_round_trip(f: Forma) -> dict:
    routes, serve_as = _routes(WEB)
    channel_kwargs = {"headless": True, "route_map": routes, "serve_as": serve_as}

    # Sitting one: fill part of the form through the normal path, so Forma
    # learns it the way it learns any form it has worked on.
    spec, channel = f.resolve(str(WEB), **channel_kwargs)
    keys = [x.key for x in spec.fields
            if x.kind.value in ("text", "email", "textarea")][:5]
    channel.close()
    answers = dict(zip(keys, ["Kootenay Riverside Arts Society", "Avery Lindqvist",
                              "grants@kootenayriversidearts.ca",
                              "Riverside Winter Concert Series", "Nelson"]))
    # answer everything it asks, the way the corpus does, so the run
    # completes and Forma learns the form
    class _Known(Synthetic):
        def answer(self, q):
            return answers.get(q.key) or super().answer(q)

    first = f.run(str(WEB), _Known(), submit=False,
                  channel_kwargs=channel_kwargs)
    wrote = {r.key: r.written for r in first.report.results
             if r.ok and r.key in answers}

    # Then the applicant walks away. These builders keep save-and-resume on
    # their own servers, so there is nothing offline to come back to - the
    # page is saved as it stood instead, which asks the same question of the
    # same markup.
    spec2, channel = f.resolve(str(WEB), **channel_kwargs)
    try:
        for key, value in wrote.items():
            channel.set_field(key, value)
        # A typed value lives in the element's value PROPERTY; serialising the
        # DOM writes attributes. Without copying one to the other every answer
        # is lost and the "resumed" form comes back blank - which measures the
        # snapshot, not the resume.
        channel.page.evaluate("""() => {
          document.querySelectorAll('input, textarea, select').forEach(el => {
            if (el.tagName === 'TEXTAREA') { el.textContent = el.value; return; }
            if (el.tagName === 'SELECT') {
              [...el.options].forEach(o => {
                if (o.selected) o.setAttribute('selected', 'selected');
                else o.removeAttribute('selected');
              });
              return;
            }
            if (el.type === 'checkbox' || el.type === 'radio') {
              if (el.checked) el.setAttribute('checked', 'checked');
              else el.removeAttribute('checked');
              return;
            }
            el.setAttribute('value', el.value);
          });
        }""")
        halfway = WEB.with_name("grant-sctf-community-resumed.html")
        halfway.write_text(channel.page.content(), encoding="utf-8")
    finally:
        channel.close()

    back = f.review(str(halfway), **channel_kwargs)
    answered = dict(back.answered)
    kept = [k for k in wrote if str(answered.get(k, "")).strip() == str(wrote[k]).strip()]
    return {"channel": "web", "form": WEB.name, "wrote": len(wrote),
            "answered": len(back.answered), "outstanding": len(back.outstanding),
            "recognized": back.recognized, "filled_before": back.filled_before,
            "kept": len(kept), "of": len(wrote)}


def main() -> int:
    f = _forma()
    rows = [pdf_round_trip(f), web_round_trip(f)]
    for r in rows:
        print(f"{r['channel']:<4} {r['form'][:34]:<36} wrote {r['wrote']:>3} | "
              f"on return answered {r['answered']:>3}, outstanding "
              f"{r['outstanding']:>3} | kept {r['kept']}/{r['of']} | "
              f"recognised {r['recognized']} (filled {r['filled_before']}x)")
    kept = sum(r["kept"] for r in rows)
    of = sum(r["of"] for r in rows)
    print(f"\nresumed state matches what was written: {kept}/{of}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "resume",
            "rows": rows, "kept": kept, "of": of,
        }) + "\n")
    return 0 if kept == of else 1


if __name__ == "__main__":
    raise SystemExit(main())
