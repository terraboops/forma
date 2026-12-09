import functools
import http.server
import socket
import threading
from pathlib import Path

import pytest

from forma.library import Library

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def lib(tmp_path) -> Library:
    return Library(tmp_path / "lib")


@pytest.fixture(scope="session")
def server():
    """Serve examples/ so iframes are same-origin (file:// blocks them)."""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(EXAMPLES))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()


@pytest.fixture(scope="session")
def grant_pdf(tmp_path_factory):
    import sys
    sys.path.insert(0, str(EXAMPLES))
    from make_pdf_fixtures import fillable, scanned, tricky
    d = tmp_path_factory.mktemp("pdfs")
    fillable(d / "grant_form.pdf")
    scanned(d / "scanned_form.pdf")
    tricky(d / "tricky_form.pdf")
    return d
