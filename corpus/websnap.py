"""Snapshot a real web form for local, offline test-filling.

    .venv/bin/python corpus/websnap.py name=https://...

Nothing is submitted and nothing is typed into the live site: the page is
loaded read-only and its markup saved, along with any widget iframes it
embeds (a form builder serves those from another origin, and a snapshot that
keeps only the outer page cannot load them - which measures the snapshot
rather than the agent).

A form builder's custom widget lives in an iframe from another origin. A
snapshot that keeps only the outer page cannot load it, so the widget is
empty, the form's own validator says "required", and the form will not
advance - which measures the snapshot, not Forma.

LIVE FETCHING IS OFF (2026-09-29: "no live page runs please").

This script is the only thing in the corpus that touches the network, and it
is now REFUSED BY DEFAULT. The 51 snapshots already in corpus/web/ are the
ground truth for the web rung; every check scores against those. A page the
corpus does not have is an honest gap, reported as a gap - it is never
quietly fetched to fill the hole.

Acquiring a genuinely new page needs maintainer approval first, asked in one
line naming what it is and what it unblocks. Once approved, it is fetched
ONCE with FORMA_ALLOW_LIVE_FETCH=1 set deliberately, the copy is saved into
the corpus, and every run afterwards scores against the saved copy - so no
scoring pass, check or refresh ever reaches the network again.
"""
import os
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

if os.environ.get("FORMA_ALLOW_LIVE_FETCH") != "1":
    raise SystemExit(
        "websnap is refused: live page fetching is off for this project "
        "(2026-09-29 - 'no live page runs please').\n"
        "The 51 snapshots in corpus/web/ are the ground truth; a missing page "
        "is an honest gap, named as such, never silently fetched.\n"
        "If a genuinely new page is needed, ask the maintainer first, in one line, "
        "naming what it is and what it unblocks. Only after approval, "
        "run this once with FORMA_ALLOW_LIVE_FETCH=1 and commit the saved "
        "copy, so every later run scores offline."
    )

OUT = Path(__file__).resolve().parent / "web"
# name=url pairs on the command line, or these by default.
TARGETS = {
    "rdck-redi-reporting": "https://rdck.jotform.com/261466744599272",
    "rdck-extension-request": "https://rdck.jotform.com/250626306411245",
}
if len(sys.argv) > 1:
    TARGETS = dict(a.split("=", 1) for a in sys.argv[1:])

_ASSET_HOSTS = ("cdn.jotfor.ms", "widgets.jotform.io", "app-widgets.jotform.io",
                "code.jquery.com", "cdnjs.cloudflare.com", "jotform.io",
                "js.jotform.com", "cdn.jotform.io")


def _keep_asset(response, sink: dict) -> None:
    if response.request.resource_type not in ("script", "stylesheet"):
        return
    if not any(h in response.url for h in _ASSET_HOSTS):
        return
    if response.status != 200 or response.url in sink:
        return
    try:
        body = response.body()
    except Exception:
        return
    if 0 < len(body) <= 4_000_000:
        sink[response.url] = body


def _raw_of(response, url: str):
    """The document's own bytes, if this response IS the document."""
    if response.request.resource_type != "document":
        return None
    if response.url.rstrip("/") != url.rstrip("/"):
        return None
    try:
        return response.text()
    except Exception:
        return None


with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="en-CA", viewport={"width": 1280, "height": 1600})
    for name, url in TARGETS.items():
        page = ctx.new_page()
        # Keep the RAW document the server sent, not the DOM after its scripts
        # have run. A form builder's init enhances the markup in place, and a
        # snapshot taken afterwards is already-initialised: replayed, the init
        # sees state it did not create, skips the enhancement, and the form's
        # own validator throws when the Next button calls a method that was
        # never attached.
        raw = {"html": None}
        assets: dict[str, bytes] = {}
        page.on("response", lambda r: raw.__setitem__("html", _raw_of(r, url)))
        # Keep the scripts and stylesheets the page and its widgets pull from
        # CDNs. Without them a replay depends on someone else's network: the
        # same form measured 0.97 one run and 0.18 the next because a widget's
        # script did not arrive, and every asset still answered 200.
        page.on("response", lambda r: _keep_asset(r, assets))
        try:
            page.goto(url, wait_until="networkidle", timeout=60000)
        except Exception:
            # Some pages keep a connection open forever (analytics, chat
            # widgets) and never go quiet. The document is what matters.
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        frames = [f for f in page.frames if f != page.main_frame and f.url.startswith("http")]
        saved = {}
        for i, fr in enumerate(frames):
            try:
                body = ctx.request.get(fr.url, timeout=30000).text()
            except Exception as exc:
                print(f"  widget {i} unfetchable: {type(exc).__name__}", flush=True)
                continue
            # NB: no <base> tag. The page is replayed at its own URL, so the
            # widget's relative assets resolve exactly as they do live - and
            # a <base> at the ORIGIN breaks them, because
            # "min/scripts.min.js" under /multipleTextFields/ is a different
            # file from the one at the root. That one tag was why a replayed
            # widget loaded a script that was not its own and rendered
            # nothing.
            fname = f"{name}.widget{i}.html"
            (OUT / fname).write_text(body, encoding="utf-8")
            saved[fr.url] = fname
            print(f"  widget {i}: {len(body)}B -> {fname}  ({fr.url[:60]})", flush=True)
        import json as _json
        asset_dir = OUT / f"{name}.assets"
        asset_map = {}
        if assets:
            asset_dir.mkdir(exist_ok=True)
            import hashlib
            for u, body in assets.items():
                ext = ".js" if u.split("?")[0].endswith(".js") else ".css"
                fname = hashlib.sha1(u.encode()).hexdigest()[:16] + ext
                (asset_dir / fname).write_bytes(body)
                asset_map[u.split("?")[0]] = f"{name}.assets/{fname}"
            print(f"  cached {len(asset_map)} asset(s)", flush=True)
        (OUT / f"{name}.widgets.json").write_text(_json.dumps(
            {"page": url,
             "widgets": {re.sub(r"\?.*$", "", u): f for u, f in saved.items()},
             "assets": asset_map},
            indent=2))
        html = raw["html"] or page.content()
        # No <base> here either: the harness replays this document at its own
        # address, so every relative and root-relative URL in it resolves the
        # way it does live. Read-only GETs for stylesheets and scripts; the
        # form document itself comes from disk and nothing is ever sent.
        for src, fname in saved.items():
            # the URL appears both raw and HTML-escaped in the markup
            html = html.replace(src, fname).replace(src.replace("&", "&amp;"), fname)
        (OUT / f"{name}.html").write_text(html, encoding="utf-8")
        print(f"OK {name}: {len(html)}B, {len(saved)} widget(s) inlined", flush=True)
        page.close()
    b.close()
