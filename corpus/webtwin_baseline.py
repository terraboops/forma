"""A frozen denominator for the web rung's author-widget reference.

The reference (webtwin_check.py) censuses a page that Forma has opened and
initialised. Even with the census walking the page's own frames and applying
its own rules, the NUMBER it arrives at is taken from a page the reader has
already touched - and two of the three references in this corpus have now
been caught letting the reader choose their denominator (DESIGN.md §10.77,
§10.79).

So the denominator is pinned to a CONSTANT. This module counts each stored
snapshot's author-declared controls in a plain Playwright context that never
constructs a WebChannel, never runs the harness's init step, and never asks
Forma anything. The result is frozen into webtwin-baseline.json and committed;
every later run compares the live census against that constant and reports
any shrinkage.

    .venv/bin/python corpus/webtwin_baseline.py --freeze

Nothing here touches the network: every page is a stored local copy, served
from disk (see corpus/README.md, "Live fetching is OFF").
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from web_harness import _routes  # noqa: E402
from webtwin_check import _CENSUS, TWELVE, _repeats_ancestor  # noqa: E402

WEB = ROOT / "web"
BASELINE = ROOT / "webtwin-baseline.json"


def _as_url(path: Path) -> str:
    return path.resolve().as_uri()



def _count(page) -> int:
    """Author-declared questions visible to the census right now."""
    keep = 0
    for frame in page.frames:
        if _repeats_ancestor(frame):
            continue
        try:
            recs = frame.evaluate(_CENSUS)
        except Exception:
            continue
        by_action: dict[str, set] = {}
        for r in recs:
            if r["keep"] and r.get("action"):
                by_action.setdefault(r["action"], set()).add(r["formIndex"])
        repeated = {a for a, f in by_action.items() if len(f) >= 3}
        for r in recs:
            if not r["keep"]:
                continue
            if r.get("action") and r["action"] in repeated:
                continue              # site chrome
            keep += 1
    return keep


def _settled(page, tries: int = 12, need: int = 3) -> int:
    """The count once it has stopped changing.

    One quiet reading is not settled - a form builder adds its controls in
    bursts - so the same number has to come back `need` times running.
    """
    last, same = None, 0
    for _ in range(tries):
        n = _count(page)
        if n == last:
            same += 1
            if same >= need:
                return n
        else:
            same = 0
        last = n
        page.wait_for_timeout(250)
    return last or 0


def snapshot_census(path: Path) -> int:
    """Author-declared questions in this snapshot, with no reader involved."""
    from playwright.sync_api import sync_playwright

    routes, serve_as = _routes(path)
    with sync_playwright() as pw:
        from forma.browser import launch
        browser, _which = launch(pw, headless=True)
        ctx = browser.new_context()
        ctx.set_default_timeout(15000)
        for pattern, local in routes.items():
            body = Path(local).read_text(encoding="utf-8", errors="ignore")
            kind = {".js": "application/javascript", ".css": "text/css",
                    ".json": "application/json"}.get(
                        Path(local).suffix, "text/html; charset=utf-8")
            # Playwright calls a route handler with (route, request). Without
            # the second parameter the REQUEST binds to `body`, fulfill() is
            # handed an unserialisable object, and every routed request stalls
            # - which looked exactly like a browser that would not start.
            ctx.route(re.compile(re.escape(pattern) + r"(?:\?[^#]*)?$"),
                      lambda route, _request=None, _b=body, _t=kind:
                      route.fulfill(status=200, content_type=_t, body=_b))
        target = _as_url(path)
        if serve_as:
            body = path.read_text(encoding="utf-8", errors="ignore")
            ctx.route(re.compile(re.escape(serve_as) + r"/?$"),
                      lambda route, _request=None, _b=body: route.fulfill(
                          status=200, content_type="text/html; charset=utf-8",
                          body=_b))
            target = serve_as
        page = ctx.new_page()
        try:
            page.goto(target, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            # SETTLE before counting. The first freeze recorded 80 controls
            # for rdck-redi-reporting-2024 and every run since gives 81: the
            # page was still building one when the census ran, and a single
            # flaky sample had become the "constant". A constant taken at a
            # moment the page had not finished is not a constant, so the
            # count is taken until it repeats.
            counted = _settled(page)
            return counted

        finally:
            ctx.close()
            browser.close()


def corpus_digest() -> dict[str, str]:
    """A fingerprint of the snapshots the frozen counts came from.

    Re-censusing twelve pages in a browser is minutes, so the suite checks
    the INPUTS instead: if a snapshot changes and the constant does not, the
    baseline is stale and every audit would keep reading `clean` while
    measuring the wrong thing.
    """
    out: dict[str, str] = {}
    for name in TWELVE:
        for f in sorted(WEB.glob(f"{name}.*")):
            if f.is_file():
                out[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
    return out


def load() -> dict[str, int]:
    if not BASELINE.exists():
        return {}
    data = json.loads(BASELINE.read_text())
    return data.get("counts", {})


def load_digest() -> dict[str, str]:
    if not BASELINE.exists():
        return {}
    return json.loads(BASELINE.read_text()).get("corpus", {})


def main(argv: list[str]) -> int:
    freeze = "--freeze" in argv
    names = [a for a in argv if not a.startswith("-")] or TWELVE
    out: dict[str, int] = {} if freeze else load()
    print(f"{'form':<32}{'declared':>10}")
    for n in names:
        p = WEB / f"{n}.html"
        if not p.exists():
            # A snapshot the corpus does not have is an honest gap. It is
            # never fetched to fill the hole.
            print(f"{n[:31]:<32}{'NO SNAPSHOT':>10}")
            continue
        try:
            n_ctrl = snapshot_census(p)
        except Exception as exc:          # noqa: BLE001
            print(f"{n[:31]:<32}  ERROR {type(exc).__name__}: {exc}"[:70])
            continue
        out[n] = n_ctrl
        print(f"{n[:31]:<32}{n_ctrl:>10}")
    if freeze:
        BASELINE.write_text(json.dumps(
            {"counts": out, "corpus": corpus_digest()},
            indent=2, sort_keys=True) + "\n")
        print(f"\nfrozen to {BASELINE.name}: {sum(out.values())} controls "
              f"over {len(out)} snapshots")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
