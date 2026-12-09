"""forma-browser — the hands for web forms (Playwright).

Design constraints this file exists to satisfy:

* DESIGN §7.1  Forma owns its own Playwright browser.
* DESIGN §7.3  Pre-authenticate, never store passwords. Solved with a
               *persistent context* (a real on-disk profile Forma owns) plus a
               one-time headed `forma login`. Forma stores cookies the browser
               itself wrote; it never sees or keeps a password.
* Risk #1      Controlled inputs, shadow DOM, iframes, per-field-type handlers.
* Risk #2      Detect a login re-render so we never mistake a login page for
               the form.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..model import boolish as _boolish
from ..model import truthy as _truthy_shared
from ..model import FieldKind, FillResult, FormField, FormSpec
from .base import ChannelError

# How long to ask "can this field be typed into at all?" before giving up.
_PROBE_MS = 400
# Ceiling on any single write. A field that cannot take a value in this long
# is not going to: say so and move on rather than stalling the whole form.
_ACTION_MS = 2500

# JS that walks one frame and describes every fillable control.
# Runs inside the page so it can see computed labels and open shadow roots.
_EXTRACT_JS = r"""
() => {
  const out = [];
  const seenRadio = new Set();

  const deepRoots = (root, acc) => {
    acc.push(root);
    const walker = root.querySelectorAll ? root.querySelectorAll('*') : [];
    for (const el of walker) {
      if (el.shadowRoot) deepRoots(el.shadowRoot, acc);
    }
    return acc;
  };

  const labelFor = (el) => {
    // resolve against the element's own root so shadow-DOM labels are found
    const rt = el.getRootNode();
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map(id => {
        const n = (rt.getElementById ? rt.getElementById(id) : null) || document.getElementById(id);
        return n ? n.textContent : '';
      }).join(' ').trim();
      if (t) return t;
    }
    if (el.id) {
      const l = rt.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && l.textContent.trim()) return l.textContent.trim();
    }
    let p = el.closest('label');
    if (p && p.textContent.trim()) return p.textContent.trim();
    p = el.closest('.field, .form-group, .form-row, li, td, div');
    if (p) {
      const l = p.querySelector('label, .label, legend');
      if (l && l.textContent.trim()) return l.textContent.trim();
    }
    return el.placeholder || el.name || el.id || '';
  };

  const selectorFor = (el) => {
    if (el.id && document.querySelectorAll(`[id="${CSS.escape(el.id)}"]`).length <= 1)
      return `#${CSS.escape(el.id)}`;
    if (el.name) {
      const same = document.querySelectorAll(`${el.tagName.toLowerCase()}[name="${CSS.escape(el.name)}"]`);
      if (same.length === 1) return `${el.tagName.toLowerCase()}[name="${CSS.escape(el.name)}"]`;
      return `${el.tagName.toLowerCase()}[name="${CSS.escape(el.name)}"]`;
    }
    const parent = el.parentElement;
    if (!parent) return el.tagName.toLowerCase();
    const idx = Array.from(parent.children).indexOf(el) + 1;
    return `${el.tagName.toLowerCase()}:nth-child(${idx})`;
  };

  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    if (el.type === 'hidden') return false;
    return true;
  };

  const roots = deepRoots(document, []);
  for (const root of roots) {
    const nodes = root.querySelectorAll('input, textarea, select, [role="combobox"], [contenteditable="true"]');
    for (const el of nodes) {
      // A field on a later step of a wizard is not visible yet, and skipping
      // it means reading the form as its first screen: the BC Government's
      // vehicle disposal form has 76 fields and showed 4. Hidden-but-real
      // fields are kept; whether they can be typed into RIGHT NOW is decided
      // at write time, which already knows how to say "not on this step".
      if (el.disabled || el.readOnly) continue;
      if ((el.getAttribute('type') || '').toLowerCase() === 'hidden') continue;
      if (!visible(el) && !(el.name || el.id)) continue;
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (tag === 'input' && ['submit','button','reset','image'].includes(type)) continue;

      let kind = 'text', options = [], value = null, key = el.name || el.id || '';
      let datepart = null;
      let groupLabel = null;
      if (tag === 'select') {
        kind = 'select';
        options = Array.from(el.options).filter(o => o.value !== '').map(o => o.textContent.trim());
        value = el.value;
      } else if (tag === 'textarea') {
        kind = 'textarea'; value = el.value;
      } else if (el.getAttribute('role') === 'combobox') {
        // A drawn combobox: a button or input that opens a listbox somewhere
        // else in the DOM. Its options are readable through aria-controls /
        // aria-owns, which is how a screen reader finds them too.
        kind = 'select';
        const listId = el.getAttribute('aria-controls') || el.getAttribute('aria-owns');
        let list = listId ? document.getElementById(listId) : null;
        if (!list) {
          const near = el.closest('.field, .form-group, li, div');
          list = near ? near.querySelector('[role="listbox"]') : null;
        }
        options = list
          ? Array.from(list.querySelectorAll('[role="option"]'))
              .map(o => (o.textContent || '').trim()).filter(Boolean)
          : [];
        value = (el.value || el.textContent || '').trim();
        key = key || el.getAttribute('aria-label') || '';
      } else if (el.getAttribute('contenteditable') === 'true') {
        kind = 'textarea'; value = el.textContent;
        key = key || el.getAttribute('aria-label') || el.getAttribute('name') || '';
      } else if (type === 'radio') {
        if (!el.name) continue;
        // A matrix question names its cells q49_x[row][col]: one radio per
        // cell, so a naive read makes every CELL its own one-option question.
        // The question is the ROW, and its options are the columns.
        const cell = el.name.match(/^(.*\[\d+\])\[\d+\]$/);
        const groupName = cell ? cell[1] : el.name;
        if (seenRadio.has(groupName)) continue;
        seenRadio.add(groupName);
        kind = 'radio';
        const root = el.getRootNode();
        const group = cell
          ? root.querySelectorAll(`input[type="radio"][name^="${CSS.escape(groupName)}["]`)
          : root.querySelectorAll(`input[type="radio"][name="${CSS.escape(el.name)}"]`);
        // a normal radio shows its choice in a label; a matrix cell's label
        // is an empty styled box and the choice is the input's value
        const choiceOf = r => (cell ? (r.value || labelFor(r))
                                    : (labelFor(r) || r.value) || '').trim();
        options = Array.from(group).map(choiceOf).filter(Boolean);
        const on = Array.from(group).find(r => r.checked);
        value = on ? choiceOf(on) : null;
        key = groupName;
        if (cell) {
          // the row's own header is the question
          const tr = el.closest('tr');
          const head = tr ? tr.querySelector('th, td') : null;
          if (head && head.textContent.trim()) groupLabel = head.textContent.trim();
        }
        // the group's own label is the one in the container that does NOT
        // point at any individual radio
        const ids = new Set(Array.from(group).map(r => r.id).filter(Boolean));
        const box = el.closest('.field, .form-group, fieldset, li, td, div');
        if (box) {
          const gl = Array.from(box.querySelectorAll('label, legend'))
            .find(l => !l.getAttribute('for') || !ids.has(l.getAttribute('for')));
          if (gl && gl.textContent.trim()) groupLabel = gl.textContent.trim();
        }
      } else if (type === 'checkbox') {
        kind = 'checkbox'; value = el.checked;
      } else if (['email','tel','url','number','date','file'].includes(type)) {
        kind = type; value = type === 'file' ? null : el.value;
        // A date split into three boxes: the parts are typed "tel", so a
        // phone number goes cheerfully into the year. Name the part instead.
        const part = (el.name || '').match(/\[(month|day|year)\]$/i);
        if (part) { kind = 'number'; datepart = part[1].toLowerCase(); }
      } else {
        kind = 'text'; value = el.value;
      }

      const label = groupLabel || labelFor(el);
      key = key || label || `field_${out.length}`;
      out.push({
        key, label, kind, options, value,
        required: !!(el.required || el.getAttribute('aria-required') === 'true'),
        maxLength: (el.maxLength && el.maxLength > 0) ? el.maxLength : 0,
        placeholder: el.placeholder || '',
        // A form builder can advertise the shape it wants in an attribute
        // rather than a placeholder ("#[#][#]-2025"), and then rewrite what
        // you typed to fit it. Reading it is the difference between asking
        // for the right shape and writing a value the page silently mangles.
        mask: (el.getAttribute('maskvalue') || el.getAttribute('data-mask')
               || el.getAttribute('data-inputmask') || ''),
        selector: selectorFor(el),
        // Widgets repeat inputs with the same name ("input", "input", ...).
        // Without knowing which match this is, every row of a repeating list
        // points at the first row - so filling row two silently overwrites
        // row one.
        selectorIndex: (() => {
          try {
            const all = [...(el.getRootNode()).querySelectorAll(selectorFor(el))];
            return Math.max(all.indexOf(el), 0);
          } catch (e) { return 0; }
        })(),
        // Which <form> owns this control, by its action. A page's own form
        // appears ONCE; site chrome repeats - the BC government's vehicle
        // disposal page carries 33 copies of the site search box through its
        // header and footer markup, and every one was offered as a question.
        formAction: (() => {
          const f = el.closest('form');
          return f ? (f.getAttribute('action') || '') : null;
        })(),
        formIndex: (() => {
          const f = el.closest('form');
          if (!f) return null;
          const all = [...document.querySelectorAll('form')];
          return all.indexOf(f);
        })(),
        tag, type,
        widget: el.getAttribute('role') === 'combobox' ? 'combobox'
              : (el.getAttribute('contenteditable') === 'true' ? 'contenteditable'
                                                              : 'native'),
      });
    }
  }
  return { title: document.title, fields: out,
           hasPassword: !!document.querySelector('input[type="password"]') };
}
"""

# Controls that move to the NEXT step of a multi-page form. Deliberately
# narrow, and deliberately not overlapping _SUBMIT_SELECTORS: the last step's
# button says "Submit", and advancing must never be able to press it.
_NEXT_SELECTORS = [
    ".form-pagebreak-next",                     # JotForm
    'button:has-text("Next")', 'input[type="button"][value="Next"]',
    'a:has-text("Next")',
    'button:has-text("Continue")', 'input[type="button"][value="Continue")"]',
    '[aria-label="Next"]', '[data-action="next"]', ".nf-next", ".ginput-next",
    # the Government of Canada design system's "this moves you on" button
    ".btn-call-to-action",
]
# Labels that mean "this finishes the form", whatever the button's class or
# type says. A call-to-action button labelled "CLICK HERE TO APPLY" is the
# submission, and pressing it in a replay wipes the answers; pressing it live
# would file the application.
_NEVER_CLICK = ("submit", "send", "pay", "delete", "confirm and submit",
                "apply", "finish", "complete", "done", "confirm", "sign")

_SUBMIT_SELECTORS = [
    'button[type="submit"]', 'input[type="submit"]',
    'button:has-text("Submit")', 'button:has-text("Send")',
    'button:has-text("Apply")', 'button:has-text("Continue")',
]



# The granting body's own way of saying "not now". A closed form is not an
# empty form, and Forma used to resolve one to a silent zero-field spec.
_CLOSED_SAYS = re.compile(
    r"(?:\b(?:is|are|now|currently)\b\s+)*"
    r"(?:closed|unavailable|not accepting|no longer (?:available|accepting|open))"
    r"|deadline (?:has )?passed", re.I)
_CLOSED_SUBJECT = re.compile(
    r"\b(form|application|applications|submission|submissions|intake|"
    r"registration|grant|survey|round|nomination|nominations)\b", re.I)


def _closed_notice(text: str) -> str:
    """The page's own sentence saying the form is shut, or ""."""
    for part in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        part = " ".join(part.split())
        if not part or len(part) > 240:
            continue
        if _CLOSED_SAYS.search(part) and _CLOSED_SUBJECT.search(part):
            return part
    return ""



def _repeats_ancestor(frame) -> bool:
    """Is this frame a second copy of a document it already sits inside?"""
    url = (frame.url or "").split("#")[0]
    if not url or url == "about:blank":
        return False
    seen = frame.parent_frame
    while seen is not None:
        if (seen.url or "").split("#")[0] == url:
            return True
        seen = seen.parent_frame
    return False


class WebChannel:
    name = "web"

    def __init__(
        self,
        *,
        user_data_dir: str | Path | None = None,
        headless: bool = True,
        timeout_ms: int = 15000,
        screenshot_dir: str | Path | None = None,
        allow_login_page: bool = False,
        settle_ms: int = 80,
        route_map: dict[str, str] | None = None,
        serve_as: str | None = None,
        allow_submit_advance: bool = False,
        offline: bool | None = None,
    ):
        self.user_data_dir = Path(user_data_dir) if user_data_dir else None
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else None
        self.allow_login_page = allow_login_page
        self.settle_ms = settle_ms
        # Offline replay for saved pages: {url substring -> local html file}.
        # A form builder's custom widget is served from another origin, so a
        # snapshot of the outer page alone cannot load it. This serves the
        # saved widget in its place. Empty for any live run, which is the only
        # kind that matters outside the corpus.
        self.route_map = dict(route_map or {})
        # Serve a saved page AS its own URL. A form builder's widget talks to
        # the page that embeds it over postMessage, and both sides check the
        # other's origin: a page opened from disk has origin "null", the
        # handshake is refused, and the widget never builds its fields.
        # Replaying the saved document under its real address makes the
        # origins line up. Nothing is fetched from the form itself - and,
        # since §10.103, nothing else either (see `offline`).
        self.serve_as = serve_as
        # Some wizards advance with a control that is technically
        # type="submit" - the Government of Canada benefits finder moves on
        # with a button labelled "Find benefits". Pressing one on a live form
        # could send an application, so the default is never to, and this is
        # opt-in for a replayed page - which can reach no one only because
        # `offline` isolates it (§10.103); before that, a submit whose action
        # was another path would have gone out live.
        self.allow_submit_advance = allow_submit_advance
        # A REPLAY must not reach the network - and routing alone never made
        # sure of it. The routes above only answer the URLs the snapshot
        # captured; every other request a saved page makes (its analytics,
        # fonts, a form action on another path) fell straight through to the
        # live internet. Tested negatively against a local listener, a
        # snapshot leaked ten of ten such requests (DESIGN.md §10.103).
        # Offline is automatic for a local file or a serve_as replay; None
        # means "decide from the source", which a live URL never trips.
        self.offline = offline
        self.blocked: list[str] = []
        self._pw = None
        self._ctx = None
        self._browser = None
        self.page = None
        self._locators: dict[str, tuple[int, str, str]] = {}   # key -> (frame_idx, selector, kind)
        self._frames: list[Any] = []
        self._widgets: dict[str, str] = {}
        self._page_errors: list[str] = []
        self._submit_typed_next = ""
        self._server_step = ""

    # ---------- lifecycle ----------

    def _is_replay(self, source: str) -> bool:
        if self.offline is not None:
            return self.offline
        s = str(source)
        return bool(self.serve_as) or not s.startswith(("http://", "https://"))

    def open(self, source: str) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover
            raise ChannelError("playwright is not installed: pip install playwright && playwright install chromium") from exc
        from .. import browser as _browser
        replay = self._is_replay(source)
        # Isolation in the NETWORK STACK, under the routes: every request
        # goes to a proxy that is not there (loopback included - Chrome
        # exempts it by default), and every host name resolves to nothing.
        # This catches what routing cannot see: preconnects, prefetches,
        # sockets opened before a route is consulted.
        iso = ({"proxy": {"server": "http://127.0.0.1:9"},
                "args": ["--proxy-bypass-list=<-loopback>",
                         "--host-resolver-rules=MAP * ~NOTFOUND"]}
               if replay else {})
        self._pw = sync_playwright().start()
        if self.user_data_dir:
            # Persistent profile = the user's pre-authenticated session survives
            # between processes without Forma ever holding a password.
            self.user_data_dir.mkdir(parents=True, exist_ok=True)
            self._ctx, self.browser_used = _browser.launch_persistent_context(
                self._pw, str(self.user_data_dir), headless=self.headless,
                **({"service_workers": "block"} if replay else {}), **iso
            )
            self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        else:
            self._browser, self.browser_used = _browser.launch(
                self._pw, headless=self.headless, **iso)
            # Service workers fetch outside page routing: blocked on replay.
            self._ctx = self._browser.new_context(
                **({"service_workers": "block"} if replay else {}))
            self.page = self._ctx.new_page()
        self._ctx.set_default_timeout(self.timeout_ms)
        if replay:
            # Registered FIRST: Playwright tries the most recently registered
            # matching route first, so the snapshot's own routes below still
            # answer what they captured, and this refuses everything else.
            def _refuse(route, _request=None):
                url = route.request.url
                if url.startswith(("file:", "data:", "blob:", "about:")):
                    route.continue_()
                    return
                self.blocked.append(url[:160])
                route.abort("blockedbyclient")
            self._ctx.route("**/*", _refuse)
            # A routed WebSocket that never calls connect_to_server() is
            # answered here and reaches no server. (Closing it from inside
            # the handler deadlocks the sync API.)
            self._ctx.route_web_socket(
                "**/*", lambda ws: self.blocked.append(ws.url[:160]))
        for pattern, local in self.route_map.items():
            body = Path(local).read_text(encoding="utf-8", errors="ignore")
            kind = {".js": "application/javascript", ".css": "text/css",
                    ".json": "application/json"}.get(Path(local).suffix,
                                                     "text/html; charset=utf-8")
            # Match the widget DOCUMENT and nothing under it. A prefix match
            # also swallowed the widget's own "min/scripts.min.js", served it
            # the page's HTML, and the widget died on "Unexpected token '<'"
            # with an empty container - which looked exactly like a handshake
            # that never completed.
            self._ctx.route(
                re.compile(re.escape(pattern) + r"(?:\?[^#]*)?$"),
                lambda route, _request=None, _b=body, _t=kind: route.fulfill(
                    status=200, content_type=_t, body=_b),
            )
        target = _as_url(source)
        if self.serve_as:
            body = Path(source).read_text(encoding="utf-8", errors="ignore")
            self._ctx.route(
                re.compile(re.escape(self.serve_as) + r"/?$"),
                lambda route, _request=None, _b=body: route.fulfill(
                    status=200, content_type="text/html; charset=utf-8", body=_b),
            )
            target = self.serve_as
        self.page.on("pageerror", lambda exc: self._page_errors.append(str(exc)[:160]))
        self.page.goto(target, wait_until="domcontentloaded")
        try:
            self.page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass  # networkidle never settles on polling apps; not fatal

    def close(self) -> None:
        for closer in (self._ctx, self._browser):
            try:
                if closer:
                    closer.close()
            except Exception:
                pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass

    # ---------- resolve ----------

    def _settle_widgets(self, budget_ms: int = 9000) -> None:
        """Let embedded widgets finish building before reading the form.

        A form-builder widget renders only after its iframe has asked the
        page for its settings and been answered, which takes a beat longer
        than the page's own load. Reading the form too early finds an empty
        container, and the fields the widget owns look like fields that do
        not exist - which is how a form that scores 0.97 alone scored 0.14
        in a batch, purely because the machine was busier.
        """
        try:
            embedded = self.page.evaluate(
                "() => document.querySelectorAll('iframe').length")
        except Exception:
            embedded = 0
        if not embedded and len(self.page.frames) < 2:
            return
        # Under load the frames are not even attached yet when the page
        # "loads": a form that scores 0.94 alone scored 0.18 in a batch
        # because its widgets had not started. Wait for the frames to exist
        # before waiting for them to settle.
        waited_for_frames = 0
        while embedded and len(self.page.frames) < 2 and waited_for_frames < budget_ms:
            self.page.wait_for_timeout(300)
            waited_for_frames += 300
        waited, last, stable = 0, -1, 0
        while waited < budget_ms:
            try:
                count = sum(
                    f.evaluate("() => document.querySelectorAll("
                               "'input,select,textarea').length")
                    for f in self.page.frames[1:])
            except Exception:
                return
            if count and count == last:
                # one quiet tick is not settled: a widget builds its inputs in
                # bursts, and stopping at the first pause cost a form six of
                # its twenty widget fields whenever the machine was busy.
                stable += 1
                if stable >= 2:
                    return
            else:
                stable = 0
            last = count
            self.page.wait_for_timeout(300)
            waited += 300

    def resolve(self) -> FormSpec:
        self._settle_widgets()
        # A document that contains ITSELF is not two forms. RDCK's community
        # development application embeds a custom-widget iframe whose src
        # resolves back to the page, so the same 41 controls appeared twice
        # and Forma offered 82 - every question asked, and written, twice.
        # Only an ANCESTOR match counts: two sibling iframes showing the same
        # URL may really be two copies a person must fill separately, while a
        # frame repeating a document it is already inside is recursion.
        self._frames = [f for f in self.page.frames if not _repeats_ancestor(f)]
        fields: list[FormField] = []
        title = self.page.title()
        login_signal = False
        self._locators.clear()
        for idx, frame in enumerate(self._frames):
            try:
                data = frame.evaluate(_EXTRACT_JS)
            except Exception:
                continue  # cross-origin frame we cannot script (recaptcha etc.)
            if idx == 0:
                title = data.get("title") or title
            if data.get("hasPassword"):
                login_signal = True
            for d in data.get("fields", []):
                key = d["key"] if idx == 0 else f"frame{idx}.{d['key']}"
                if any(f.key == key for f in fields):
                    key = f"{key}#{len(fields)}"
                kind = FieldKind(d["kind"]) if d["kind"] in FieldKind._value2member_map_ else FieldKind.UNKNOWN
                # A drawn combobox and a contenteditable box are fillable -
                # they were refused wholesale as "custom widgets", which is
                # what capped this channel's coverage.
                fields.append(FormField(
                    key=key, label=_clean(d.get("label", "")), kind=kind,
                    required=bool(d.get("required")), options=d.get("options") or [],
                    placeholder=d.get("placeholder", ""), current_value=d.get("value"),
                    max_length=int(d.get("maxLength") or 0),
                    locator=d["selector"], page=idx,
                    meta={"tag": d.get("tag"), "type": d.get("type"),
                          "widget": d.get("widget"), "datepart": d.get("datepart"),
                          "mask": d.get("mask") or "",
                          "form_action": d.get("formAction"),
                          "form_index": d.get("formIndex")},
                ))
                self._locators[key] = (idx, d["selector"], kind.value,
                                       int(d.get("selectorIndex") or 0))
                self._widgets[key] = d.get("widget") or "native"

        # A page's CHROME is not its form. A form action repeated across the
        # page belongs to site furniture - a search box in the header and
        # again in the footer, a newsletter box on every panel - and never to
        # the form a person opened the page for, which appears once. Below
        # three copies this cannot tell a repeat from a coincidence, so it
        # stays silent; a control in no <form> at all is always kept, because
        # that is how most modern forms are built.
        # Counted by distinct FORM ELEMENTS sharing an action, never by
        # fields: one form with three fields in it is a form, not a repeat,
        # and counting fields here would have discarded every REDI reporting
        # page whole.
        chrome: dict[str, set] = {}
        for f in fields:
            action = f.meta.get("form_action")
            if action:
                chrome.setdefault(action, set()).add(
                    (f.page, f.meta.get("form_index")))
        repeated = {a for a, forms in chrome.items() if len(forms) >= 3}
        if repeated:
            fields = [f for f in fields
                      if f.meta.get("form_action") not in repeated]
            self._locators = {k: v for k, v in self._locators.items()
                              if k in {f.key for f in fields}}

        # Risk #2: a stale session re-renders as a login page. Refuse loudly.
        if login_signal and not self.allow_login_page:
            texty = " ".join(f.human().lower() for f in fields)
            if any(w in texty for w in ("password", "sign in", "log in", "login")):
                raise ChannelError(
                    "this page looks like a login screen, not the form "
                    "(a password field is present). Run `forma login <url>` to "
                    "authenticate first, then re-point Forma at the form."
                )
        # A form the body has CLOSED is not a form with no fields in it.
        # Only fires when nothing on the page is fillable, so a closing date
        # printed inside a live form cannot trigger it.
        if not fields:
            try:
                body = self._frames[0].evaluate(
                    "document.body ? document.body.innerText : ''")
            except Exception:
                body = ""
            notice = _closed_notice(f"{title}. {body}")
            if notice:
                raise ChannelError(
                    f"this form is closed, not empty - the page says: "
                    f"{notice!r}. There is nothing here to fill; the granting "
                    f"body reopens it on its own schedule.")
        return FormSpec(fingerprint="", channel="web", source=self.page.url,
                        title=_clean(title), fields=fields,
                        meta={"frames": len(self._frames),
                              "captcha": self.captcha()})

    # ---------- per-field-type handlers (Risk #4) ----------

    def _locate(self, key: str):
        if key not in self._locators:
            raise ChannelError(f"unknown field {key!r}")
        idx, selector, kind, spot = self._locators[key]
        frame = self._frames[idx]
        return frame, selector, kind, spot

    @staticmethod
    def _one(frame, selector: str, spot: int = 0):
        """The element this field means - not merely the first that matches."""
        loc = frame.locator(selector)
        return loc.nth(spot) if spot else loc.first

    def set_field(self, key: str, value: Any) -> FillResult:
        frame, selector, kind, spot = self._locate(key)

        if self._widgets.get(key) == "combobox":
            return self._set_combobox(frame, selector, key, value)
        blocked = self._not_interactable(frame, selector, spot)
        if blocked:
            return FillResult(key, False, value, None, blocked)
        # Bring the field into view, the way a person scrolls to it - but only
        # once it is known to be worth reaching. Scrolling to every field
        # before checking cost 2.5 seconds each on a form with 79 of them.
        try:
            self._one(frame, selector, spot).scroll_into_view_if_needed(
                timeout=_PROBE_MS)
        except Exception:
            pass
        try:
            if kind == FieldKind.CHECKBOX.value:
                loc = self._one(frame, selector, spot)
                el_id = loc.get_attribute("id")
                if _boolish(value) is None:
                    return FillResult(key, False, value, None,
                                      f"{value!r} is not a yes or no: Forma "
                                      "will not read an answer it does not "
                                      "understand as 'leave the box clear'")
                if _truthy(value):
                    if not self._tick(frame, loc, el_id):
                        return FillResult(key, False, value, None,
                                          "could not tick this box: the page "
                                          "covers the input and the label does "
                                          "not respond")
                else:
                    try:
                        loc.uncheck(timeout=_ACTION_MS)
                    except Exception:
                        loc.uncheck(timeout=_ACTION_MS, force=True)
            elif kind == FieldKind.RADIO.value:
                if not self._check_radio(frame, key, value):
                    return FillResult(key, False, value, None,
                                      f"no radio option matching {value!r}")
            elif kind == FieldKind.SELECT.value:
                loc = self._one(frame, selector, spot)
                try:
                    loc.select_option(label=str(value), timeout=_ACTION_MS)
                except Exception:
                    loc.select_option(value=str(value), timeout=_ACTION_MS)
            elif kind == FieldKind.FILE.value:
                paths = value if isinstance(value, (list, tuple)) else [value]
                missing = [p for p in paths if not Path(str(p)).exists()]
                if missing:
                    return FillResult(key, False, value, None, f"file not found: {missing}")
                self._one(frame, selector, spot).set_input_files(
                    [str(p) for p in paths], timeout=_ACTION_MS)
            elif kind == FieldKind.UNKNOWN.value:
                return FillResult(key, False, value, None,
                                  "custom widget (combobox/contenteditable) - "
                                  "not supported in MVP, escalate to a human")
            else:
                loc = self._one(frame, selector, spot)
                if kind == FieldKind.NUMBER.value and str(value).strip():
                    # A number input silently refuses anything else, and
                    # Playwright raises "Cannot type text into
                    # input[type=number]" - which reads like a Forma bug
                    # rather than what it is: the wrong answer for this field.
                    try:
                        float(str(value).replace(",", "").replace("$", "").strip())
                    except ValueError:
                        return FillResult(
                            key, False, value, None,
                            f"this field only accepts a number, and {value!r} "
                            "is not one")
                # No click first: click waits for the element to be a POINTER
                # target, and a form whose inputs sit under a sticky header or
                # an invisible overlay then burns the whole timeout on every
                # field (the RDCK reporting form: 8 seconds each, 135 fields).
                # fill() needs the element visible, enabled and editable - the
                # things that actually matter - and drives the browser's real
                # input pipeline, so React controlled inputs still see genuine
                # input+change events.
                loc.fill("", timeout=_ACTION_MS)
                loc.fill(str(value), timeout=_ACTION_MS)
                loc.dispatch_event("change")
            if self._is_picker(frame, selector, spot):
                # A date or time picker component re-renders whatever it is
                # given: the value goes in and the component puts its own back.
                # Formstack's React picker does exactly this. Reporting it as a
                # mismatch is true but unhelpful; naming the control tells the
                # person what they have to do themselves.
                frame.page.wait_for_timeout(self.settle_ms)
                shown = self.read_field(key)
                if str(shown or "").strip() != str(value).strip():
                    return FillResult(
                        key, False, value, None,
                        "this is a date or time picker: it replaces a typed "
                        "value with its own, so a human has to choose from it")
            return FillResult(key, True, value, None, "")
        except Exception as exc:
            note = str(exc)
            if ("cannot be filled" in note or "not an <input>" in note
                    or "Element is not" in note):
                # The element we recorded is not the element that is there
                # now: a picker component re-rendered its parts between
                # reading the form and writing to it. Saying "Locator.fill
                # failed" describes our tooling; saying the page moved
                # describes what happened.
                return FillResult(
                    key, False, value, None,
                    "the page replaced this control after the form was read - "
                    "it is part of a component that re-renders, so a human has "
                    "to set it")
            if "outside of the viewport" in note or "not stable" in note:
                # The element is attached and even "visible" by the DOM's
                # reckoning, but it is not somewhere a person could reach:
                # the Vancouver Foundation's Gravity form has checkboxes
                # sitting 8,600 pixels above the top of their own frame.
                # Forcing the click would answer a question nobody can see.
                return FillResult(
                    key, False, value, None,
                    "this control cannot be brought into view - it sits "
                    "outside its own page's viewport, so a human has to "
                    "scroll to it before it can be answered")
            return FillResult(key, False, value, None, f"{type(exc).__name__}: {exc}")

    def _is_picker(self, frame, selector: str, spot: int = 0) -> bool:
        """Is this control part of a date/time picker component?"""
        try:
            return bool(self._one(frame, selector, spot).evaluate(
                """el => /picker|datepicker|timepicker/i.test(
                     (el.className || '') + ' ' + (el.id || '')
                     + ' ' + ((el.closest('[class]') || {}).className || ''))
                   || el.getAttribute('role') === 'spinbutton'"""))
        except Exception:
            return False

    def _not_interactable(self, frame, selector: str, spot: int = 0) -> str:
        """Why this field cannot be typed into right now, if it cannot.

        A multi-page form keeps its later steps in the DOM but hidden, and
        Playwright's actionability wait then burns the WHOLE timeout on every
        one of them before failing. The RDCK reporting form has 135 fields
        across several steps: at 15 seconds each that is twenty-five minutes
        of waiting to be told what one cheap check says immediately.
        """
        try:
            loc = self._one(frame, selector, spot)
            if frame.locator(selector).count() == 0:
                return "no element matches this field any more"
            if not loc.is_visible(timeout=_PROBE_MS):
                return ("not visible on the current step of this form - "
                        "advance to its step and fill it there")
            if not loc.is_enabled(timeout=_PROBE_MS):
                return "disabled on this page"
            if loc.is_editable(timeout=_PROBE_MS) is False and \
                    loc.evaluate("el => el.tagName") == "INPUT":
                return "read-only on this page"
        except Exception:
            return ""          # if the probe itself fails, let the write try
        return ""

    @staticmethod
    def _tick(frame, loc, element_id: str | None) -> bool:
        """Turn a radio or checkbox on, styled or not.

        Form builders draw their own control on top of the real input and
        leave the input underneath it, unclickable. `check()` then waits for a
        hit target that will never arrive and fails on the timeout. The label
        is what a person clicks, so click that instead when the input itself
        will not take it.
        """
        try:
            loc.check(timeout=_ACTION_MS)
            return True
        except Exception:
            pass
        if element_id:
            lab = frame.locator(f'label[for="{element_id}"]')
            if lab.count():
                try:
                    lab.first.click(timeout=_ACTION_MS)
                    return bool(loc.is_checked())
                except Exception:
                    pass
        try:                      # last resort: tick it in the DOM directly
            loc.check(timeout=_ACTION_MS, force=True)
            return True
        except Exception:
            return False

    def _set_combobox(self, frame, selector: str, key: str, value: Any) -> FillResult:
        """Operate a combobox a form builder drew itself.

        These were refused wholesale as "custom widgets", which is what capped
        this channel's coverage - a drawn dropdown is not exotic, it is what
        every design system ships. It is operated the way a person operates
        it: open it, then pick the option whose text matches. If it takes
        typing instead, type. If it does neither, say so - an inert div with
        role="combobox" and nothing behind it is not fillable by anyone.
        """
        want = str(value).strip()
        control = frame.locator(selector).first
        try:
            control.click(timeout=_ACTION_MS)
        except Exception:
            try:
                control.focus(timeout=_ACTION_MS)
            except Exception:
                pass
        frame.page.wait_for_timeout(self.settle_ms + 60)
        option = self._combobox_option(frame, control, want)
        if option is not None:
            try:
                option.click(timeout=_ACTION_MS)
                return FillResult(key, True, value, None, "")
            except Exception:
                pass
        # an editable combobox (input role="combobox"): type it
        try:
            if control.evaluate("el => el.tagName") == "INPUT":
                control.fill(str(value), timeout=_ACTION_MS)
                frame.page.wait_for_timeout(self.settle_ms + 60)
                option = self._combobox_option(frame, control, want)
                if option is not None:
                    option.click(timeout=_ACTION_MS)
                return FillResult(key, True, value, None, "")
        except Exception:
            pass
        return FillResult(
            key, False, value, None,
            "this is a drawn combobox with no option matching "
            f"{value!r} and no text input behind it - a human has to operate it")

    @staticmethod
    def _combobox_option(frame, control, want: str):
        """The open listbox option whose text matches, if one is showing."""
        want = want.strip().lower()
        try:
            list_id = (control.get_attribute("aria-controls")
                       or control.get_attribute("aria-owns"))
        except Exception:
            list_id = None
        scopes = []
        if list_id:
            scopes.append(f'#{list_id} [role="option"]')
        scopes += ['[role="listbox"] [role="option"]', '[role="option"]',
                   'li[data-value]', '.select-option, .dropdown-item']
        for sel in scopes:
            try:
                opts = frame.locator(sel)
                count = min(opts.count(), 60)
            except Exception:
                continue
            for i in range(count):
                opt = opts.nth(i)
                try:
                    if not opt.is_visible(timeout=_PROBE_MS):
                        continue
                    text = (opt.inner_text() or "").strip().lower()
                    val = (opt.get_attribute("data-value") or "").strip().lower()
                except Exception:
                    continue
                if want and want in (text, val):
                    return opt
        return None

    def _check_radio(self, frame, key: str, value: Any) -> bool:
        name = key.split(".")[-1]
        group = frame.locator(f'input[type="radio"][name="{name}"]')
        n = group.count()
        if not n and name.endswith("]"):
            # a matrix row: its cells are name[row][0], name[row][1], ...
            group = frame.locator(f'input[type="radio"][name^="{name}["]')
            n = group.count()
        want = str(value).strip().lower()
        for i in range(n):
            r = group.nth(i)
            label = (r.get_attribute("aria-label") or "").strip().lower()
            val = (r.get_attribute("value") or "").strip().lower()
            rid = r.get_attribute("id")
            text = ""
            if rid:
                lab = frame.locator(f'label[for="{rid}"]')
                if lab.count():
                    text = (lab.first.inner_text() or "").strip().lower()
            if want in (label, val, text):
                return self._tick(frame, r, rid)
        return False

    def read_field(self, key: str) -> Any:
        frame, selector, kind, spot = self._locate(key)
        # Let the app's own render loop run before we believe the DOM. A React
        # controlled input reverts a value that was set without real events, and
        # it reverts on the next tick - not synchronously (Risk #1).
        if self.settle_ms:
            try:
                self.page.wait_for_timeout(self.settle_ms)
            except Exception:
                pass
        loc = self._one(frame, selector, spot)
        if self._widgets.get(key) == "contenteditable":
            # not an <input>: its value is what it shows
            return (loc.inner_text() or "").strip()
        if self._widgets.get(key) == "combobox":
            try:
                chosen = frame.locator('[role="option"][aria-selected="true"]')
                if chosen.count():
                    return (chosen.first.inner_text() or "").strip()
            except Exception:
                pass
            try:
                return (loc.input_value() if loc.evaluate("el => el.tagName") == "INPUT"
                        else (loc.inner_text() or "").strip())
            except Exception:
                return (loc.inner_text() or "").strip()
        if kind == FieldKind.CHECKBOX.value:
            return loc.is_checked()
        if kind == FieldKind.RADIO.value:
            name = key.split(".")[-1]
            group = frame.locator(f'input[type="radio"][name="{name}"]')
            if not group.count() and name.endswith("]"):
                group = frame.locator(f'input[type="radio"][name^="{name}["]')
            for i in range(group.count()):
                r = group.nth(i)
                if r.is_checked():
                    rid = r.get_attribute("id")
                    if rid:
                        lab = frame.locator(f'label[for="{rid}"]')
                        if lab.count():
                            text = (lab.first.inner_text() or "").strip()
                            # a matrix cell's label is empty - it is a styled
                            # box in a grid, and the answer is its value
                            if text:
                                return text
                    return r.get_attribute("value")
            return None
        if kind == FieldKind.FILE.value:
            return loc.evaluate("el => el.files ? el.files.length : 0")
        if kind == FieldKind.SELECT.value:
            return loc.evaluate(
                "el => el.selectedOptions.length ? el.selectedOptions[0].textContent.trim() : ''"
            )
        return loc.input_value()

    # ---------- commit ----------

    def captcha(self) -> str:
        """Which human-proof gate this form carries, if any.

        A CAPTCHA does not stop Forma filling the form - it stops anything
        finishing it. Saying so when the form is read is the difference
        between a person knowing they have to press the last button
        themselves and finding out after the fact.
        """
        try:
            found = self.page.evaluate("""() => {
              if (document.querySelector('.g-recaptcha, [data-sitekey], '
                  + 'iframe[src*="recaptcha"]')) return 'reCAPTCHA';
              if (document.querySelector('.h-captcha, iframe[src*="hcaptcha"]'))
                return 'hCaptcha';
              if (document.querySelector('iframe[src*="turnstile"], .cf-turnstile'))
                return 'Turnstile';
              return '';
            }""")
        except Exception:
            return ""
        return found or ""

    def visible_keys(self) -> set[str]:
        """Which of this form's fields can be typed into right now."""
        live: set[str] = set()
        for key in self._locators:
            try:
                frame, selector, _kind, spot = self._locate(key)
                loc = self._one(frame, selector, spot)
                if frame.locator(selector).count() and loc.is_visible(timeout=_PROBE_MS):
                    live.add(key)
            except Exception:
                continue
        return live

    def validation_errors(self) -> list[dict]:
        """What the page says is wrong, and which field it is saying it about.

        When a multi-step form refuses to advance it is not being coy: it has
        rendered the reason next to the offending field. Reading that back
        turns "the form would not advance" into something a person can act
        on - and it is the only way to learn about a required field Forma
        cannot even see, such as a custom widget.
        """
        js = """() => {
          const out = [];
          const seen = new Set();
          const describe = (holder, text) => {
            if (!text || text.length > 160) return;
            const input = holder.querySelector('input,select,textarea');
            let name = input ? (input.name || input.id) : null;
            if (!name) {
              const lab = holder.querySelector('label, .form-label, legend');
              name = (lab ? lab.innerText.trim().slice(0, 40) : '') || holder.id || null;
            }
            // A question answered by a form-builder widget has an iframe
            // where its input would be. Naming the widget is the difference
            // between "a field is required" and "the Spreadsheet to Form
            // widget wants an access code".
            let widget = null;
            const fr = holder.querySelector('iframe');
            if (fr) {
              let host = '';
              try { host = new URL(fr.src, location.href).host; } catch (e) {}
              widget = (fr.title || '').trim() || host || 'an embedded widget';
            }
            const key = name + '|' + text;
            if (seen.has(key)) return;
            seen.add(key);
            out.push({field: name, message: text, widget: widget,
                      visible: input ? input.offsetParent !== null : null});
          };
          // the field the page has MARKED as wrong comes first: it is the one
          // a person would go and fix
          document.querySelectorAll(
            '.form-line-error, [class*="-error"], [class*="error-"], ' +
            '[aria-invalid="true"]').forEach(holder => {
            const msg = holder.querySelector(
              '.form-error-message, [role="alert"], .error-message, .nf-error-msg');
            const text = (msg ? msg.innerText : holder.getAttribute('data-error') || '').trim();
            if (text) describe(holder, text);
          });
          // then anything else that reads like an error, for forms that do
          // not mark the field itself
          document.querySelectorAll(
            '.form-error-message, [role="alert"], .error-message, .nf-error-msg'
          ).forEach(el => {
            const holder = el.closest('li, .form-line, .field, .nf-field-container, div') || el;
            describe(holder, (el.innerText || '').trim());
          });
          return out.slice(0, 12);
        }"""
        try:
            return list(self.page.evaluate(js) or [])
        except Exception:
            return []

    def advance_refusal(self) -> str:
        """Why advancing stopped short, when it stopped on purpose."""
        if self._server_step:
            return ("this form is driven by its server: pressing next posts to "
                    f"{self._server_step} and waits for the next step to come "
                    "back, so a saved copy has only the first screen")
        if self._submit_typed_next:
            return (f"this form advances with a submit-typed control "
                    f"({self._submit_typed_next!r}); Forma will not press a "
                    "submit button, because on a live form that sends the "
                    "application")
        return ""

    def has_next_control(self) -> bool:
        """Does this form have a next-step control at all?

        A field that is out of reach on a paginated form is on a later step.
        A field that is out of reach on a form with no steps is hidden by the
        form's own conditions - it would only ever appear for an applicant
        those conditions apply to - and calling that "a later step" is a lie
        about why it was not filled.
        """
        if self._submit_typed_next:
            return True          # there is a way forward; we declined to press it
        for sel in _NEXT_SELECTORS:
            try:
                loc = self.page.locator(sel)
                for i in range(min(loc.count(), 8)):
                    if loc.nth(i).is_visible(timeout=_PROBE_MS):
                        return True
            except Exception:
                continue
        return False

    def add_row(self, key: str) -> list[str]:
        """Add another row to the repeating list this field belongs to.

        A form-builder list widget ("+ Add another community") starts with one
        row and grows on demand. Its later rows do not exist until something
        presses that button, so a form asking for five communities offers one
        pair of boxes and no way to answer it. Returns the keys of the fields
        that appeared, which is how the caller knows the row is there.
        """
        if key not in self._locators:
            raise ChannelError(f"unknown field {key!r}")
        idx = self._locators[key][0]
        frame = self._frames[idx]
        before = set(self._locators)
        for sel in ('button.add', '.add-row', 'button[class*="add"]',
                    '[role="button"][class*="add"]', 'a[class*="add"]'):
            try:
                loc = frame.locator(sel)
                count = min(loc.count(), 4)
            except Exception:
                continue
            for i in range(count):
                control = loc.nth(i)
                try:
                    if not control.is_visible(timeout=_PROBE_MS):
                        continue
                    control.click(timeout=_ACTION_MS)
                except Exception:
                    continue
                frame.page.wait_for_timeout(self.settle_ms + 250)
                self._reindex(idx)
                fresh = [k for k in self._locators if k not in before]
                if fresh:
                    return fresh
        return []

    def _reindex(self, idx: int) -> None:
        """Re-read one frame's fields, keeping the keys already known."""
        frame = self._frames[idx]
        try:
            data = frame.evaluate(_EXTRACT_JS)
        except Exception:
            return
        used = set(self._locators)
        for d in data.get("fields", []):
            key = d["key"] if idx == 0 else f"frame{idx}.{d['key']}"
            selector = d["selector"]
            spot = int(d.get("selectorIndex") or 0)
            if any(k for k, v in self._locators.items()
                   if v[0] == idx and v[1] == selector and v[3] == spot):
                continue                      # already known, same match
            while key in used:
                key = f"{key}#{len(used)}"
            kind = (FieldKind(d["kind"]) if d["kind"] in FieldKind._value2member_map_
                    else FieldKind.UNKNOWN)
            self._locators[key] = (idx, selector, kind.value,
                                   int(d.get("selectorIndex") or 0))
            self._widgets[key] = d.get("widget") or "native"
            used.add(key)

    def page_errors(self) -> list[str]:
        """Uncaught exceptions the page has thrown since the last read.

        A form whose own Next handler throws does not advance and does not
        complain: the exception aborts the handler before it can render a
        validation message. From outside that is indistinguishable from a
        button that does nothing, which is how a stall stays a description
        instead of a cause.
        """
        seen, self._page_errors = list(self._page_errors), []
        return seen

    def advance(self) -> bool:
        """Move to the next step of a multi-page form, if there is one.

        Returns True only when the step actually changed - that is, when
        fields that could not be typed into before can be now. A button that
        does nothing, or a validation error that keeps the page where it is,
        has to read as "no progress" or the caller loops forever.

        This never presses Submit. The next-step controls are an explicit
        allowlist, and any control whose text looks like a submission is
        skipped even if it matches one: on the last step of a JotForm the
        "next" slot IS the submit button, and pressing it would send an
        application to a granting body.
        """
        # Let every field on this step re-validate before asking to move on.
        # A date split across three boxes is validated on each box's change,
        # so the day is judged while the month and year are still empty - and
        # the "must not be in the past" it complains about is never retracted
        # once the rest arrives.
        try:
            self.page.evaluate("""() => {
              document.querySelectorAll('input,select,textarea').forEach(el => {
                if (el.offsetParent === null) return;
                el.dispatchEvent(new Event('change', {bubbles: true}));
              });
            }""")
            self.page.wait_for_timeout(self.settle_ms)
        except Exception:
            pass
        before = self.visible_keys()
        # Watch for the form asking its server for the next step. A
        # server-driven wizard (XForms and friends) renders each step on the
        # server and posts to fetch it, so a saved copy has only the first
        # screen however carefully it is replayed.
        asked: list[str] = []
        def _watch(request, _sink=asked):
            if request.method in ("POST", "PUT") or request.resource_type in (
                    "xhr", "fetch"):
                _sink.append(request.url[:90])
        try:
            self.page.on("request", _watch)
        except Exception:
            pass
        for sel in _NEXT_SELECTORS:
            try:
                loc = self.page.locator(sel)
                count = loc.count()
            except Exception:
                continue
            for i in range(count):
                control = loc.nth(i)
                try:
                    if not control.is_visible(timeout=_PROBE_MS):
                        continue
                    label = " ".join(filter(None, [
                        (control.inner_text() or "").strip(),
                        (control.get_attribute("value") or "").strip(),
                        (control.get_attribute("aria-label") or "").strip(),
                    ])).lower()
                    if any(word in label for word in _NEVER_CLICK):
                        continue
                    if (control.get_attribute("type") or "").lower() == "submit" \
                            and not self.allow_submit_advance:
                        self._submit_typed_next = label or "(unlabelled)"
                        continue
                    control.click(timeout=_ACTION_MS)
                except Exception:
                    continue
                self.page.wait_for_timeout(self.settle_ms + 250)
                if self.visible_keys() - before:
                    return True
        # A step that animates in is not a step that failed. Give the page a
        # moment and look once more before reporting no progress - without
        # this, a form whose next button works but renders slowly reads as a
        # dead end, and every field beyond it is written off.
        try:
            self.page.wait_for_timeout(600)
        except Exception:
            pass
        moved = bool(self.visible_keys() - before)
        try:
            self.page.remove_listener("request", _watch)
        except Exception:
            pass
        if not moved and asked:
            self._server_step = asked[0]
        return moved

    def commit(self, *, submit: bool) -> dict[str, Any]:
        info: dict[str, Any] = {"submitted": False, "url": self.page.url}
        shot = self._screenshot("before-submit" if submit else "dry-run")
        if shot:
            info["screenshot"] = str(shot)
        gate = self.captcha()
        if gate:
            info["captcha"] = gate
        if gate and submit:
            # Pressing submit behind a CAPTCHA either fails or - worse -
            # succeeds because someone else solved it. Either way it is not
            # Forma's to press.
            info["error"] = (f"this form is protected by {gate}: a human has "
                             "to pass it, so Forma will not press submit")
            return info
        if not submit:
            return info
        for sel in _SUBMIT_SELECTORS:
            loc = self.page.locator(sel)
            try:
                if loc.count() and loc.first.is_enabled():
                    loc.first.click()
                    try:
                        self.page.wait_for_load_state("networkidle", timeout=self.timeout_ms)
                    except Exception:
                        pass
                    info.update(submitted=True, clicked=sel, url=self.page.url)
                    after = self._screenshot("after-submit")
                    if after:
                        info["screenshot_after"] = str(after)
                    return info
            except Exception:
                continue
        info["error"] = "no submit control found"
        return info

    def _screenshot(self, tag: str):
        if not self.screenshot_dir:
            return None
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        path = self.screenshot_dir / f"{tag}.png"
        try:
            self.page.screenshot(path=str(path), full_page=True)
            return path
        except Exception:
            return None


def _as_url(source: str) -> str:
    s = str(source)
    if s.startswith(("http://", "https://", "file://")):
        return s
    return Path(s).resolve().as_uri()


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())[:200]


_truthy = _truthy_shared
