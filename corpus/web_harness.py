"""Web corpus: real public forms, filled locally, never submitted.

The pages are snapshotted from the live sites (see corpus/web/*.html) and
filled from the local copy. That is deliberate: typing into a live third-party
form can reach the organisation that published it - JotForm records partial
entries - and the standing rule on this project is that nothing is ever
submitted to anyone. A snapshot has the real markup, the real field names and
the real labels, which is what the channel is being measured on.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from dataclasses import dataclass, field as dfield
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from forma.channels import ChannelError, NotFillable  # noqa: E402
from forma.core import Forma, Policy  # noqa: E402
from forma.library import Library  # noqa: E402
from forma.model import FieldKind  # noqa: E402

from harness import HOME, PERSONA, Synthetic, seed_library  # noqa: E402

ATTACHMENT = ROOT / "attachments" / "budget.pdf"


def _attachment() -> str:
    """A real document to hand a form that asks for one.

    Half the corpus asks for an attachment - 31 upload fields across 14 forms
    - and until now every one was skipped, so the upload path had never been
    exercised on a real form at all.
    """
    if not ATTACHMENT.exists():
        ATTACHMENT.parent.mkdir(parents=True, exist_ok=True)
        import pymupdf
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((60, 90), "Kootenay Riverside Arts Society", fontsize=14)
        page.insert_text((60, 120), "Project budget - Riverside Winter Concerts",
                         fontsize=11)
        page.insert_text((60, 150), "Total requested: $18,500", fontsize=11)
        doc.save(str(ATTACHMENT))
        doc.close()
    return str(ATTACHMENT)

WEB = ROOT / "web"

# Replay scaffolding, not product behaviour.
#
# JotForm's own initialisation throws part-way through on a replayed page -
# `handlePages` sets textContent on a node that is null there - and everything
# after it is skipped, including the routines that attach the validators to
# number, date and grading inputs. The form then looks fine and its Next
# button throws "input.validateNumberInputs is not a function" instead of
# validating, which is the silent stall.
#
# So after the page settles, the replay calls the builder's OWN enhancement
# routines - the ones init did not reach. No behaviour is invented: this is
# the page's code, run in the order the page intended.
_FINISH_INIT = r"""() => {
  if (!window.JotForm) return [];
  // Only step in when the symptom is actually present. A form whose init
  // finished normally is left alone: re-running init on a healthy page
  // resets the widgets it had already set up, which cost one form in this
  // corpus 97% coverage when the shim ran unconditionally.
  const broken = [...document.querySelectorAll('.form-number-input')]
      .some(el => typeof el.validateNumberInputs !== 'function')
    || typeof Element.prototype.triggerEvent !== 'function';
  if (!broken) return ['already initialised'];
  const done = [];
  // JotForm's init defines most of its behaviour part-way through its own
  // body - Element.prototype.triggerEvent, the date and number validators -
  // and on a replayed page it throws in handlePages before reaching any of
  // it. Stand handlePages aside for one call, let init run to the end, then
  // put it back. Everything that runs is the page's own code.
  // Re-running init() itself is NOT safe: on a form whose init did finish,
  // it tears down widgets that were already set up (it cost one form in this
  // corpus 97% coverage). Only the attach routines are called - the ones the
  // aborted init never reached.
  // Some of init's work is not in a callable routine at all: the tail of
  // init assigns Element.prototype.triggerEvent directly, and re-entering
  // init never reaches it (its body is bound to a ready event that has
  // already fired). Take the definition from the page's own script text and
  // evaluate it - the builder's code, not ours.
  if (typeof Element.prototype.triggerEvent !== 'function') {
    const src = [...document.scripts]
      .map(s => s.src).filter(u => /jotform\.forms\.js/.test(u))[0];
    if (src) {
      done.push(fetch(src).then(r => r.text()).then(text => {
        const at = text.indexOf('Element.prototype.triggerEvent=function');
        if (at < 0) return 'triggerEvent: not in source';
        let depth = 0, end = -1;
        for (let i = text.indexOf('{', at); i < text.length; i++) {
          if (text[i] === '{') depth++;
          else if (text[i] === '}' && --depth === 0) { end = i; break; }
        }
        if (end < 0) return 'triggerEvent: unbalanced';
        (0, eval)(text.slice(at, end + 1));
        return 'triggerEvent';
      }).catch(e => 'triggerEvent: ' + String(e).slice(0, 40)));
    }
  }
  ['initNumberInputs', 'initSpinnerInputs', 'initGradingInputs',
   'initDateV2Inputs', 'initOtherV2Options',
   'handleDateTimeChecks'].forEach(fn => {
    try { if (typeof JotForm[fn] === 'function') { JotForm[fn](); done.push(fn); } }
    catch (e) { /* a routine this form does not need */ }
  });
  return Promise.all(done);
}"""


# Forms that cannot be filled by anyone without a credential the granting
# body issues, or that are closed. They are kept in the corpus because
# refusing them correctly is behaviour worth measuring, but they are scored
# apart: mixing them in measures the gate, not the agent.
# Why each scored-apart form scores nothing, established by direct probe
# (DESIGN.md §10.68) rather than assumed from its refusal message. Four of
# these were filed under "credential gate" and are not: the access code
# does not block in replay at all.
WHY_APART = {
    "rdck-redi-reporting": "one required widget mirror (q153_typeA) the replay cannot fill",
    "rdck-redi-reporting-2025": "one required widget mirror (q153_typeA) the replay cannot fill",
    "rdck-redi-reporting-2024": "one required widget mirror (q153_typeA) the replay cannot fill",
    "rdck-redi-reporting-2023": "one required widget mirror (q153_typeA) the replay cannot fill",
    "cbt-golden-redi": "a genuine login wall: no form is served at all",
    "bcgov-vehicle-disposal": "server-driven wizard: 78 inputs, 2 ever visible",
    "rdck-commdev-application": "JotForm Cards runtime never boots offline; "
                                "'Start Filling' clicks and no card appears",
}

GATED = {"rdck-redi-reporting", "rdck-redi-reporting-2025",
         "rdck-redi-reporting-2024", "rdck-redi-reporting-2023",
         "cbt-golden-redi",
         # a server-driven wizard: each step is rendered by forms2.gov.bc.ca
         # in response to a posted event, so a saved copy has only its first
         # screen. Scored apart for the same reason as a login wall.
         "bcgov-vehicle-disposal",
         # the replay never renders this one: its builder hides the form until
         # an init step that does not complete offline, so it measures the
         # snapshot rather than the agent
         "rdck-commdev-application"}


@dataclass
class WebReport:
    name: str
    fields: int = 0
    attempted: int = 0
    verified: int = 0
    refused: int = 0
    skipped: list[str] = dfield(default_factory=list)
    failed: list[dict] = dfield(default_factory=list)
    error: str = ""
    seconds: float = 0.0
    # Requests the snapshot did not capture, refused by the replay's
    # isolation (DESIGN.md §10.103). Before it existed these went live.
    blocked: int = 0
    blocked_hosts: list[str] = dfield(default_factory=list)

    @property
    def wrote(self) -> int:
        return self.attempted - self.refused

    @property
    def accuracy(self) -> float:
        return self.verified / self.wrote if self.wrote else 0.0

    @property
    def coverage(self) -> float:
        return self.wrote / self.attempted if self.attempted else 0.0


_REFUSALS = ("signature", "is not one of", "no radio state", "holds at most",
             "not fillable", "disabled", "read-only",
             "not visible on the current step", "no element matches",
             "not supported in MVP", "could not reach this field",
             "hidden by the form's own conditions", "needs a file to attach",
             "the page never rendered this form",
             "cannot be brought into view", "date or time picker",
             "replaced this control after the form was read",
             "is not a yes or no")


def _routes(path: Path) -> tuple[dict[str, str], str | None]:
    """Saved widget iframes for this page, if any.

    A form builder's custom widget is served from another origin; a snapshot
    of the outer page alone cannot load it, so the widget comes up empty, the
    form's own validator says "required" and the form will not advance - which
    measures the snapshot, not Forma. The widget document is saved alongside
    the page and served in its place.
    """
    manifest = path.with_suffix(".widgets.json")
    if not manifest.exists():
        return {}, None
    data = json.loads(manifest.read_text())
    widgets = data.get("widgets", data if "page" not in data else {})
    routes = {url: str(path.parent / local) for url, local in widgets.items()}
    # The scripts and stylesheets the page and its widgets would otherwise
    # fetch from a CDN. Serving them from the snapshot is what makes two runs
    # of this corpus produce the same number.
    routes.update({url: str(path.parent / local)
                   for url, local in (data.get("assets") or {}).items()})
    return routes, data.get("page")


_REASK_WIDGETS = r"""() => {
  // Ask every embedded widget to introduce itself again.
  //
  // A widget asks the page for its settings as soon as its script runs. Serve
  // that script from the snapshot instead of a CDN and it runs sooner - often
  // before the page has registered the listener that answers - so the widget
  // waits forever and builds nothing. Over the network the delay hid the race
  // and the same form measured 0.97 one run and 0.18 the next.
  //
  // Reloading the frames once the page is ready puts the question after the
  // answer. Nothing is faked: the widget asks and the page replies, in order.
  const frames = [...document.querySelectorAll('iframe')].filter(f => f.src);
  frames.forEach(f => { const src = f.src; f.src = 'about:blank'; f.dataset.reask = src; });
  return frames.length;
}"""

_RESTORE_WIDGETS = r"""() => {
  const frames = [...document.querySelectorAll('iframe[data-reask]')];
  frames.forEach(f => { f.src = f.dataset.reask; delete f.dataset.reask; });
  return frames.length;
}"""


def _finish_init(channel) -> None:
    page = getattr(channel, "page", None)
    if page is None:
        return
    try:
        page.evaluate(_FINISH_INIT)
    except Exception:
        pass
    try:
        if page.evaluate(_REASK_WIDGETS):
            page.wait_for_timeout(300)
            page.evaluate(_RESTORE_WIDGETS)
            page.wait_for_timeout(2500)
            channel.resolve()          # re-read: the widgets have fields now
    except Exception:
        pass


def run_one(path: Path, forma: Forma) -> WebReport:
    rep = WebReport(name=path.stem)
    t0 = time.time()
    try:
        provider = Synthetic()
        routes, serve_as = _routes(path)
        # submit=False: for the web channel "submit" means pressing the page's
        # own button. It is never set here, and the two-flag gate in the tool
        # layer exists for the same reason.
        # A repeating list starts with one row: give it a second so the fill
        # exercises the row-adding path the way a real application would.
        opened: list = []
        result = forma.run(str(path), provider, submit=False, learn=True,
                           on_ready=lambda ch: (opened.append(ch), _finish_init(ch)),
                           channel_kwargs={"headless": True,
                                           "route_map": routes,
                                           "serve_as": serve_as,
                                           # replay only: nothing here can
                                           # reach the organisation
                                           "allow_submit_advance": True})
        rep.fields = len(result.spec.fields)
        if opened:
            from urllib.parse import urlparse
            urls = getattr(opened[0], "blocked", [])
            rep.blocked = len(urls)
            rep.blocked_hosts = sorted({urlparse(u).hostname or "?" for u in urls})
        rep.skipped = [f"{p.key}: {p.reason}" for p in result.plan.skipped]
        for r in result.report.results:
            rep.attempted += 1
            if r.ok:
                rep.verified += 1
            elif any(m in (r.error or "") for m in _REFUSALS):
                rep.refused += 1
                rep.failed.append({"key": r.key, "wrote": repr(r.written)[:50],
                                   "error": "REFUSED " + r.error[:240]})
            else:
                rep.failed.append({"key": r.key, "wrote": repr(r.written)[:50],
                                   "error": r.error[:120]})
    except (NotFillable, ChannelError) as exc:
        rep.error = f"{type(exc).__name__}: {exc}"[:110]
    except Exception as exc:  # noqa: BLE001
        rep.error = f"{type(exc).__name__}: {exc}"[:110]
        rep.failed.append({"key": "-", "wrote": "", "error": traceback.format_exc(limit=2)})
    finally:
        rep.seconds = round(time.time() - t0, 1)
    return rep


def _run_isolated(path: Path) -> dict:
    """Measure one form in its own process.

    Forms that embed widgets came out differently depending on what had been
    measured before them in the same process - one scored 0.94 alone and 0.14
    when it followed another form, because its widget frames never built
    anything. Whatever the shared state is (browser teardown, a throttled
    CDN), it is the harness's problem and not the agent's: give each form a
    clean process and the number means what it says.
    """
    import subprocess
    try:
        out = subprocess.run(
            [sys.executable, str(Path(__file__)), "--one", str(path)],
            capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        # A form that will not finish is a result, not a reason to lose the
        # whole run: record it and carry on.
        return {"name": path.stem, "error": "timed out after 240s",
                "fields": 0, "attempted": 0, "verified": 0, "refused": 0,
                "skipped": [], "failed": [], "seconds": 240.0}
    for line in reversed(out.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return {"name": path.stem, "error": (out.stderr or "no result")[-90:],
            "fields": 0, "attempted": 0, "verified": 0, "refused": 0,
            "skipped": [], "failed": [], "seconds": 0.0}


def main(argv: list[str]) -> int:
    # Start from the seeded persona every run. Learning between forms is
    # real behaviour and worth having, but carrying it between RUNS makes the
    # number depend on what was measured yesterday: a visa expiry learned as
    # a past date once made a form reject every later attempt, and the
    # measurement moved for reasons that had nothing to do with the code.
    import shutil
    shutil.rmtree(HOME, ignore_errors=True)
    lib = Library(HOME)
    seed_library(lib)
    policy = Policy()
    policy.max_optional_questions = None
    forma = Forma(lib, policy)

    # "-resume" is a half-filled SNAPSHOT of a form already in the corpus,
    # saved by resume_check.py. Counting it twice would make the corpus one
    # form larger than the number of real forms in it, and the count is only
    # worth anything if it is honest.
    pages = sorted(p for p in WEB.glob("*.html")
                   if ".widget" not in p.name and not p.stem.endswith(("-resume", "-resumed")))
    if argv:
        pages = [p for p in pages if any(a in p.name for a in argv)]
    reports = []
    for page in pages:
        data = _run_isolated(page)
        rep = WebReport(name=data.get("name", page.stem))
        for k, v in data.items():
            if hasattr(rep, k):
                setattr(rep, k, v)
        reports.append(rep)

    # Every form must land in exactly one bucket. The old rule dropped any
    # form that attempted nothing - which silently removed five CLOSED
    # grant forms from the denominator instead of naming them. A metric
    # that hides its own exclusions is measuring itself.
    walled = [r for r in reports if r.name in GATED]
    closed = [r for r in reports
              if r not in walled and "is closed, not empty" in r.error]
    live = [r for r in reports if r not in walled and r not in closed]
    orphans = [r.name for r in live if not r.attempted]
    att = sum(r.attempted for r in reports)
    ver = sum(r.verified for r in reports)
    ref = sum(r.refused for r in reports)
    skp = sum(len(r.skipped) for r in reports)
    wrote = att - ref
    # A field the page HIDES is not a field Forma failed to fill: the form
    # itself is saying it does not apply to this applicant. 150 of the 167
    # refusals on the ungated subset are that, and counting them against
    # coverage measures the form's conditions rather than the reader - the
    # same mistake §10.57 corrected on the PDF side.
    hidden = sum(1 for r in live for f in r.failed
                 if "hidden by the form's own conditions" in f["error"])
    u_att = sum(r.attempted for r in live)
    u_wrote = sum(r.wrote for r in live)
    u_ver = sum(r.verified for r in live)
    print(f"\n{'form':<28} {'flds':>5} {'wrote':>6} {'ok':>5} {'refus':>6} "
          f"{'acc':>6}  notes")
    for r in reports:
        wrong = len(r.failed) - r.refused
        note = r.error or (f"{wrong} wrong" if wrong else "")
        print(f"{r.name[:27]:<28} {r.fields:>5} {r.wrote:>6} {r.verified:>5} "
              f"{r.refused:>6} {r.accuracy:>6.2f}  {note[:44]}")
    print(f"\nweb corpus: {len(reports)} forms | fields found {att} | "
          f"written {wrote} | verified {ver} | refused {ref}\n"
          f"accuracy (of written) {ver / wrote if wrote else 0:.3f} | "
          f"coverage (written/found) {wrote / att if att else 0:.3f}\n"
          f"declined before writing: {skp}\n"
          f"ungated subset ({len(live)} forms): fields {u_att} | written {u_wrote} | "
          f"verified {u_ver}\n"
          f"accuracy {u_ver / u_wrote if u_wrote else 0:.3f} | "
          f"coverage {u_wrote / u_att if u_att else 0:.3f}")
    for r in walled:
        print(f"   apart: {r.name:<28} {WHY_APART.get(r.name, 'UNEXPLAINED')}")
    print(f"scored apart: {len(walled)} credential-gated or server-driven, "
          f"{len(closed)} CLOSED by the granting body "
          f"({', '.join(r.name for r in closed)})")
    if orphans:
        print(f"UNEXPLAINED (found nothing, said nothing): {orphans}")
    reachable = u_att - hidden
    print(f"fields the page HIDES from this applicant: {hidden} | "
          f"coverage over the fields it does show: "
          f"{u_wrote / reachable if reachable else 0:.3f}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "web",
            "forms": len(reports), "fields_found": att, "written": wrote,
            "verified": ver, "refused": ref, "skipped_upstream": skp,
            "accuracy": round(ver / wrote, 4) if wrote else 0.0,
            "coverage": round(wrote / att, 4) if att else 0.0,
            "ungated_forms": len(live),
            "gated_forms": len(walled), "closed_forms": len(closed),
            "unexplained_forms": orphans,
            "ungated_fields": u_att, "ungated_written": u_wrote,
            "ungated_accuracy": round(u_ver / u_wrote, 4) if u_wrote else 0.0,
            "ungated_coverage": round(u_wrote / u_att, 4) if u_att else 0.0,
            "ungated_hidden": hidden,
            "ungated_coverage_reachable": (round(u_wrote / (u_att - hidden), 4)
                                           if u_att - hidden else 0.0),
        }) + "\n")
    (ROOT / "web-results.json").write_text(json.dumps(
        [r.__dict__ | {"accuracy": round(r.accuracy, 3),
                       "coverage": round(r.coverage, 3)} for r in reports], indent=2))
    return 0


def _one(path: Path) -> int:
    """Measure a single form and print its report as one JSON line."""
    lib = Library(HOME)
    seed_library(lib)
    policy = Policy()
    policy.max_optional_questions = None
    policy.attachment = _attachment()
    rep = run_one(path, Forma(lib, policy))
    print(json.dumps(rep.__dict__))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--one":
        raise SystemExit(_one(Path(sys.argv[2])))
    raise SystemExit(main(sys.argv[1:]))
