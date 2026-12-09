"""A replayed page reaches no network (DESIGN.md §10.103).

Tested NEGATIVELY. Every request the snapshot did not capture targets a
listener this test opens on 127.0.0.1, so a leak is proven by the listener
receiving it - and nothing can leave the machine even if isolation fails.
Before §10.103 a file:// snapshot leaked 10 of 10 such requests and a
serve_as replay 7, because routing only ever answered the captured URLs.
"""
from __future__ import annotations

import json
import socketserver
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))


@pytest.fixture
def listener():
    """Counts every TCP connection, whether or not it becomes a request -
    a preconnect opens a socket and says nothing."""
    accepted: list[str] = []

    class H(socketserver.BaseRequestHandler):
        def handle(self):
            accepted.append("tcp")
            try:
                self.request.settimeout(0.5)
                data = self.request.recv(2048)
                if data:
                    accepted.append(data.split(b"\r\n", 1)[0].decode("latin-1"))
                    self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            except OSError:
                pass

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1], accepted
    srv.shutdown()


def _snapshot(d: Path, port: int) -> Path:
    html = f"""<!doctype html><html><head>
<link rel="preconnect" href="http://127.0.0.1:{port}/">
<link rel="stylesheet" href="http://127.0.0.1:{port}/style.css">
<script src="http://127.0.0.1:{port}/script.js"></script></head><body>
<form><label for=n>Organization name</label><input id=n name=n></form>
<img src="http://127.0.0.1:{port}/img.png"><img src="http://localhost:{port}/host.png">
<iframe src="http://127.0.0.1:{port}/frame"></iframe>
<script>
fetch("http://127.0.0.1:{port}/fetch").catch(()=>{{}});
try{{navigator.sendBeacon("http://127.0.0.1:{port}/beacon","x")}}catch(e){{}}
try{{new EventSource("http://127.0.0.1:{port}/events")}}catch(e){{}}
try{{new WebSocket("ws://127.0.0.1:{port}/ws")}}catch(e){{}}
</script></body></html>"""
    p = d / "snapshot.html"
    p.write_text(html)
    return p


def _open(source, **kw):
    from forma.channels.web import WebChannel
    ch = WebChannel(headless=True, **kw)
    try:
        ch.open(str(source))
        ch.page.wait_for_timeout(1500)
        return list(ch.blocked)
    finally:
        ch.close()


def test_a_file_snapshot_reaches_nothing(tmp_path, listener):
    port, accepted = listener
    blocked = _open(_snapshot(tmp_path, port))
    time.sleep(0.5)
    assert accepted == [], f"the listener received {accepted}: the replay leaked"
    assert len(blocked) >= 8, blocked            # refused, and recorded


def test_a_serve_as_replay_reaches_nothing_but_its_own_page(tmp_path, listener):
    port, accepted = listener
    page = _snapshot(tmp_path, port)
    blocked = _open(page, serve_as=f"http://127.0.0.1:{port}/form")
    time.sleep(0.5)
    assert accepted == [], f"the listener received {accepted}"
    assert blocked


def test_through_the_harness_too(tmp_path, listener):
    """The corpus harness's own entry point, not just the channel."""
    import web_harness
    from forma.core import Forma
    from forma.library import Library
    from harness import seed_library
    port, accepted = listener
    page = _snapshot(tmp_path, port)
    lib = Library(tmp_path / "home"); seed_library(lib)
    rep = web_harness.run_one(page, Forma(lib))
    time.sleep(0.5)
    assert rep.fields == 1 and rep.verified == 1
    assert accepted == [], f"the listener received {accepted}"


def test_without_isolation_the_same_snapshot_leaks(tmp_path, listener):
    """The removal proof, kept in the suite: offline=False is the old
    behaviour, and the listener hears from the page."""
    port, accepted = listener
    _open(_snapshot(tmp_path, port), offline=False)
    time.sleep(0.5)
    assert any(a.startswith("GET ") for a in accepted), accepted


def test_a_live_url_is_not_treated_as_a_replay():
    from forma.channels.web import WebChannel
    assert WebChannel()._is_replay("https://example.org/form") is False
    assert WebChannel(serve_as="https://example.org/form")._is_replay("/tmp/x.html") is True
    assert WebChannel()._is_replay("/tmp/x.html") is True
