"""The web rung's author-widget reference - the twin of selftwin_check.py.

On the PDF side the form author's own AcroForm widgets are ground truth: strip
them, read the page as if it were printed, and score what Forma found against
what the author drew. The number moves only when the reader changes.

The web rung had no such reference. Its 0.976 is a FILL figure - of the fields
the page shows, how many were written and verified - which says nothing about
the twelve forms that fill nothing at all, and rests on a different class of
evidence from every PDF number.

A web form's author-declared widgets are its own DOM controls. The author
wrote `<input>`, `<select>`, `<textarea>`; that declaration does not move when
Forma's extractor changes, and it survives on a form that is closed, gated or
half-rendered. So the reference is a CENSUS of those controls, taken here with
its own DOM walk and its own dedup rules - deliberately not Forma's extraction
JS, because scoring Forma with its own ruler would prove nothing.

Two numbers, the same pair selftwin_check prints:

  over fields FOUND      matched / author-declared controls   (recall)
  over fields ATTEMPTED  matched / fields Forma offered       (precision)

Nothing here touches the network: every page is a saved copy.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

from forma.channels.web import WebChannel  # noqa: E402

from web_harness import GATED, _finish_init, _routes  # noqa: E402

WEB = ROOT / "web"

# The twelve that the fill harness scores nothing for: seven credential-gated
# or server-driven, five closed by the granting body (DESIGN.md §10.68).
CLOSED = {"grant-community-action", "grant-community-flash", "grant-cpf-bcyukon",
          "grant-micro-impact", "grant-theresa-jan2026"}
TWELVE = sorted(GATED | CLOSED)

# The author's declaration, counted independently of Forma. A control the
# author wrote is one a person could be asked to fill, so: no submit or reset
# buttons, no disabled control, no hidden input (a mirror is not a question),
# no READ-ONLY control - the REDI forms compute their project number, their
# total expenses and their unused balance, and a box a person cannot type in
# is not a question however real the element is, which is the same ground on
# which `disabled` is excluded and the same as a read-only AcroForm widget -
# and a radio group is ONE field however many buttons carry its name, the
# same rule the PDF side applies to a widget group sharing a /V.
_CENSUS = r"""
() => {
  const KINDS = 'input,select,textarea,[contenteditable=""],[contenteditable="true"]';
  const SKIP = new Set(['submit','button','reset','image','hidden']);
  const out = [];
  const radios = new Set();
  let n = 0;
  const visit = (root) => {
    root.querySelectorAll(KINDS).forEach(el => {
      // Every control gets a MARKER, so the two sides are matched on element
      // identity rather than on a name. This page names 33 separate question
      // boxes `q`, and matching by name collapsed them into one - which hid
      // both over-offer and under-offer behind a perfect score.
      let id = el.getAttribute('data-forma-census');
      if (id === null) { id = String(n++); el.setAttribute('data-forma-census', id); }
      const tag = el.tagName.toLowerCase();
      const type = (el.type || '').toLowerCase();
      let keep = true;
      if (tag === 'input' && SKIP.has(type)) keep = false;
      if (el.disabled || el.readOnly) keep = false;
      if (tag === 'input' && type === 'radio') {
        const g = el.name || el.id || '';
        if (radios.has(g)) keep = false; else radios.add(g);
      }
      // A LOGIN WALL's own controls are real elements that are not the form
      // this page was opened for. The census decides that for itself - from
      // a password field in the same <form> - because keying it on "Forma
      // refused the page" would let the reader set its own denominator,
      // which is the one thing an independent reference must never do.
      const owner = el.closest('form');
      const wall = !!(owner && owner.querySelector('input[type="password"]'))
                   || type === 'password';
      // Site CHROME is not the form this page was opened for. A page's own
      // form appears once; a search box in the header and again in the footer
      // repeats. Judged here from the page itself - the BC government's
      // vehicle disposal snapshot carries 33 copies of the site search box,
      // and counting them as author questions let a reader that offered all
      // 33 score a perfect 1.000 against them.
      out.push({id: id, keep: keep, wall: wall, tag: tag, type: type,
                action: owner ? (owner.getAttribute('action') || '') : null,
                formIndex: owner ? [...document.querySelectorAll('form')].indexOf(owner) : null,
                name: el.name || '', id_attr: el.id || ''});
    });
    root.querySelectorAll('*').forEach(el => {
      if (el.shadowRoot) visit(el.shadowRoot);
    });
  };
  visit(document);
  return out;
}
"""


def _repeats_ancestor(frame) -> bool:
    """A frame showing a document it already sits inside is recursion.

    RDCK's application embeds a widget iframe whose src resolves back to the
    page, so the same 41 controls appear twice. Judged HERE as well as in the
    channel, and from the page rather than from Forma's frame list: a
    reference that inherits the reader's idea of which frames exist is not a
    reference.
    """
    url = (frame.url or "").split("#")[0]
    if not url or url == "about:blank":
        return False
    up = frame.parent_frame
    while up is not None:
        if (up.url or "").split("#")[0] == url:
            return True
        up = up.parent_frame
    return False


def census(ch) -> tuple[dict[str, set[str]], dict[str, dict]]:
    """Mark every control; return the author's QUESTIONS and a lookup."""
    keep: set[str] = set()
    wall: set[str] = set()
    chrome: set[str] = set()
    every: dict[str, dict] = {}
    forms_by_action: dict[tuple, set] = {}
    # Every frame the PAGE has, not every frame Forma kept.
    for frame in ch.page.frames:
        if _repeats_ancestor(frame):
            continue
        idx = id(frame)
        try:
            for rec in frame.evaluate(_CENSUS):
                tag = f"{idx}:{rec['id']}"
                every[tag] = rec
                if rec["keep"]:
                    keep.add(tag)
                    if rec.get("wall"):
                        wall.add(tag)
                    if rec.get("action"):
                        forms_by_action.setdefault(
                            (idx, rec["action"]), set()).add(rec["formIndex"])
        except Exception:
            continue          # a cross-origin frame neither side can read
    # Counted by distinct FORM ELEMENTS sharing an action, never by controls:
    # one form with three boxes is a form, not a repeat.
    repeated = {k for k, forms in forms_by_action.items() if len(forms) >= 3}
    for tag in list(keep):
        rec = every[tag]
        idx = int(tag.split(":", 1)[0])
        if rec.get("action") and (idx, rec["action"]) in repeated:
            chrome.add(tag)
    keep -= chrome
    wall &= keep
    return {"keep": keep, "wall": wall, "chrome": chrome}, every


def offered(ch, spec) -> set[str]:
    """Forma's fields, by the marker on the element each one points at."""
    out: set[str] = set()
    for f in spec.fields:
        try:
            frame, selector, _kind, spot = ch._locate(f.key)
            mark = ch._one(frame, selector, spot).evaluate(
                "el => el.getAttribute('data-forma-census')")
            out.add(f"{id(frame)}:{mark}" if mark is not None
                    else f"unmarked:{f.key}")
        except Exception:
            out.add(f"unresolvable:{f.key}")   # offered but not locatable
    return out


_BASELINE: dict | None = None


def _baseline() -> dict:
    """The frozen per-snapshot denominator, or {} if it has not been made."""
    global _BASELINE
    if _BASELINE is None:
        f = ROOT / "webtwin-baseline.json"
        _BASELINE = json.loads(f.read_text()) if f.exists() else {}
    return _BASELINE


def one(path: Path) -> dict:
    routes, serve_as = _routes(path)
    ch = WebChannel(headless=True, route_map=routes, serve_as=serve_as,
                    allow_submit_advance=True)
    row = {"form": path.stem}
    try:
        ch.open(str(path))
        # The same init the fill harness runs. Without it this would score a
        # DIFFERENT page state from the one the coverage numbers come from -
        # bcgov-vehicle-disposal declares 5 controls before its wizard boots
        # and 37 after - and over-offer would hide in exactly that gap.
        try:
            _finish_init(ch)
        except Exception:
            pass
        before_keep = len(census(ch)[0]["keep"])
        try:
            spec = ch.resolve()
        except Exception as exc:          # closed / login wall: no fields
            row["note"] = f"{type(exc).__name__}: {exc}"[:70]
            spec = None
        # Marked first: the markers must be on the page before Forma's
        # locators are resolved against it.
        marks, every = census(ch)
        # DRIFT: did reading the page change what the page declares? A
        # reference whose denominator moves when the reader runs is not
        # independent of the reader, and three separate defects in this
        # corpus were hidden because reference and reader were wrong in the
        # same direction at once. Measured every run rather than argued.
        row["drift"] = len(marks["keep"]) - before_keep
        author = marks["keep"]
        fields = offered(ch, spec) if spec is not None else set()
        # COLLAPSE: several of Forma's fields resolving to ONE element. It
        # under-counts what Forma offered, which INFLATES precision - and it
        # really happened: forms2.gov.bc.ca turned 37 fields into 5 before
        # matching moved to per-element markers.
        row["collapsed"] = (len(spec.fields) - len(fields)) if spec else 0
        def _describe(tags):
            out = []
            for t in sorted(tags)[:6]:
                r = every.get(t)
                out.append(f"{r['tag']}:{r['type']}:{r['name'] or r['id_attr']}"
                           if r else t)
            return out
        # The FROZEN denominator: what this snapshot declares, counted once
        # in a plain browser with no reader involved and committed to
        # webtwin-baseline.json. If the live census comes in under it, the
        # denominator has started depending on the reader.
        row["frozen"] = _baseline().get(path.stem)
        row |= {"refused": bool(row.get("note")),
                "author": len(author), "wall": len(marks["wall"]),
                "chrome": len(marks["chrome"]),
                "offered": len(fields),
                "matched": len(author & fields),
                "missed": _describe(author - fields),
                "extra": _describe(fields - author)}
    except Exception as exc:              # noqa: BLE001
        row["error"] = f"{type(exc).__name__}: {exc}"[:70]
    finally:
        try:
            ch.close()
        except Exception:
            pass
    return row


def main(argv: list[str]) -> int:
    names = TWELVE
    if argv:
        names = [n for n in names if any(a in n for a in argv)]
    rows = [one(WEB / f"{n}.html") for n in names if (WEB / f"{n}.html").exists()]

    print(f"\n{'form':<30} {'author':>7} {'offered':>8} {'matched':>8} "
          f"{'found':>7} {'attempt':>8}  note")
    for r in rows:
        a, o, m = r.get("author", 0), r.get("offered", 0), r.get("matched", 0)
        print(f"{r['form'][:29]:<30} {a:>7} {o:>8} {m:>8} "
              f"{(m / a if a else 0):>7.3f} {(m / o if o else 0):>8.3f}  "
              f"{(r.get('error') or r.get('note') or '')[:34]}")
    A = sum(r.get("author", 0) for r in rows)
    O = sum(r.get("offered", 0) for r in rows)
    M = sum(r.get("matched", 0) for r in rows)
    # Controls on a page Forma refuses BY NAME - a login wall's own username
    # and password, a closed form's notice. They are real elements and they
    # are not the form Forma was pointed at, so they are reported rather than
    # quietly dropped, and the figure is given both ways.
    apart = sum(r.get("wall", 0) for r in rows)
    reach = A - apart
    print(f"\nweb self-twin: {len(rows)} forms the fill harness scores nothing for")
    print(f"author-declared controls {A} | Forma offered {O} | matched {M}")
    print(f"of those, {apart} sit on a page Forma refuses by name "
          f"(a login wall's own log/pwd, judged by the CENSUS from a password "
          f"field in the same form - not by Forma refusing) - scored apart")
    print(f"accuracy over fields FOUND (matched/author-declared)  {M / A if A else 0:.3f}")
    print(f"  ... over the forms Forma actually reads                "
          f"{M / reach if reach else 0:.3f}")
    print(f"accuracy over fields ATTEMPTED (matched/offered)      {M / O if O else 0:.3f}")
    # Shrinkage against the frozen constant, per form.
    frozen_known = [r for r in rows if r.get("frozen") is not None]
    F = sum(r["frozen"] for r in frozen_known)
    shrunk = sum(max(r["frozen"] - r.get("author", 0), 0) for r in frozen_known)
    # Growth matters too: a control that exists only after the harness's init
    # step is still a denominator the reader's machinery helped choose, even
    # though it moves the figure the unflattering way. A one-directional
    # audit is half an audit.
    grew = sum(max(r.get("author", 0) - r["frozen"], 0) for r in frozen_known)
    drift = sum(abs(r.get("drift", 0)) for r in rows)
    collapsed = sum(r.get("collapsed", 0) for r in rows)
    if frozen_known:
        print(f"\nfrozen denominator (webtwin_baseline.py, no reader involved) "
              f"{F} over {len(frozen_known)} snapshots")
        print(f"accuracy over the FROZEN denominator                  "
              f"{M / F if F else 0:.3f}")
    else:
        print("\nNO FROZEN BASELINE: run corpus/webtwin_baseline.py --freeze")
    verdict = "clean" if not (drift or collapsed or shrunk or grew) else "SUSPECT"
    print(f"independence audit [{verdict}]: denominator moved by reading "
          f"{drift}, fields collapsing onto one element {collapsed}, "
          f"shrinkage against the frozen constant {shrunk}, growth {grew}")
    if drift or collapsed:
        print("  a perfect score here may be reader and reference wrong together")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "webtwin",
            "forms": len(rows), "author": A, "offered": O, "matched": M,
            "apart": apart,
            "accuracy_found": round(M / A, 4) if A else 0.0,
            "accuracy_found_readable": round(M / reach, 4) if reach else 0.0,
            "accuracy_attempted": round(M / O, 4) if O else 0.0,
            "drift": drift, "collapsed": collapsed,
            "frozen": F, "shrunk": shrunk, "grew": grew,
            "accuracy_frozen": round(M / F, 4) if F else 0.0,
        }) + "\n")
    (ROOT / "webtwin-results.json").write_text(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
