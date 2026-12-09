"""The unseen-form lane: ready to run in one command, and provably offline.

Acquiring a form from a body the corpus has never met is the user's call under
the no-live-fetch rule (corpus/README.md). These tests prove the lane is
ready the moment a document exists locally, and that running it can touch no
network of any kind.
"""
from __future__ import annotations

import socket
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "corpus"))
import unseen_form  # noqa: E402


@pytest.fixture
def lane(tmp_path, monkeypatch):
    """Point the lane's quarantine, output and library at a scratch area."""
    monkeypatch.setattr(unseen_form, "INCOMING", tmp_path / "incoming")
    monkeypatch.setattr(unseen_form, "OUT", tmp_path / "out")
    monkeypatch.setattr(unseen_form, "HOME_UNSEEN", tmp_path / "home")
    return tmp_path


def _flat_form(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, label in enumerate(["Organization name:", "Contact person:",
                               "Email:", "Amount requested:"]):
        y = 100 + i * 40
        page.insert_text((60, y), label, fontsize=10)
        page.draw_line(pymupdf.Point(170, y + 2), pymupdf.Point(520, y + 2))
    doc.save(str(path))
    doc.close()
    return path


def _fillable_form(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, label in enumerate(["Organization name", "Contact person"]):
        y = 100 + i * 40
        page.insert_text((60, y), label + ":", fontsize=10)
        page.draw_line(pymupdf.Point(170, y + 2), pymupdf.Point(520, y + 2))
        w = pymupdf.Widget()
        w.field_name = label
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect = pymupdf.Rect(170, y - 12, 520, y + 2)
        page.add_widget(w)
    doc.save(str(path))
    doc.close()
    return path


def test_one_command_fills_a_supplied_form_and_prints_it_beside_the_baseline(
        lane, capsys):
    pdf = _flat_form(lane / "community-foundation.pdf")
    assert unseen_form.main([str(pdf)]) == 0
    out = capsys.readouterr().out
    assert "fields found 4 | written 4" in out
    assert "real-forms baseline, SEEN corpus: 0.997" in out
    assert "network attempts during the run: 0" in out
    # quarantined, not silently added to the corpus
    assert (lane / "incoming" / "community-foundation.pdf").exists()


def test_a_fillable_form_runs_as_a_printed_copy_and_is_placement_scored(
        lane, capsys):
    pdf = _fillable_form(lane / "fillable-grant.pdf")
    assert unseen_form.main([str(pdf)]) == 0
    out = capsys.readouterr().out
    assert "run as a printed copy" in out
    assert "placement:" in out


def test_the_whole_fill_path_makes_no_network_attempt(lane):
    """Recorded, not inferred: a refusal swallowed inside would still count."""
    pdf = unseen_form.quarantine(str(_flat_form(lane / "f.pdf")))
    with unseen_form.no_network() as attempts:
        row = unseen_form.run(pdf)
    assert "error" not in row, row
    assert attempts == [], f"the fill path tried the network: {attempts}"


@pytest.mark.parametrize("call", [
    lambda: socket.create_connection(("example.org", 443), timeout=1),
    lambda: socket.getaddrinfo("example.org", 443),
    lambda: socket.gethostbyname("example.org"),
    lambda: socket.socket().connect(("93.184.216.34", 80)),
])
def test_the_guard_blocks_every_socket_entry_point(call):
    """It must refuse before a packet - or a DNS query - leaves."""
    with unseen_form.no_network() as attempts:
        with pytest.raises(unseen_form.NetworkRefused):
            call()
    assert len(attempts) == 1


def test_the_guard_restores_the_socket_module():
    before = (socket.socket.connect, socket.create_connection,
              socket.getaddrinfo, socket.gethostbyname)
    with unseen_form.no_network():
        pass
    after = (socket.socket.connect, socket.create_connection,
             socket.getaddrinfo, socket.gethostbyname)
    assert before == after


@pytest.mark.parametrize("source", [
    "https://example.org/grant-application.pdf",
    "http://example.org/form.pdf",
    "www.example.org/form.pdf",
])
def test_a_url_is_refused_never_fetched(lane, source):
    with unseen_form.no_network() as attempts:
        with pytest.raises(SystemExit, match="never\\s+fetches"):
            unseen_form.quarantine(source)
    assert attempts == []


# --- the guard, tested NEGATIVELY against a real listener (DESIGN.md §10.100)
# Every target is a socket this test opens on 127.0.0.1, so a leak is proven
# by the listener receiving it - and nothing can leave the machine even if
# the guard fails. The first four routes went straight past the original
# Python-level patches.

@pytest.fixture
def listener():
    import threading
    tcp = socket.socket(); tcp.bind(("127.0.0.1", 0)); tcp.listen(8); tcp.settimeout(0.2)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); udp.bind(("127.0.0.1", 0))
    udp.settimeout(0.2)
    got: list[str] = []
    stop = threading.Event()

    def accept():
        while not stop.is_set():
            try:
                c, _ = tcp.accept(); got.append("tcp"); c.close()
            except OSError:
                pass
            try:
                udp.recvfrom(64); got.append("udp")
            except OSError:
                pass
    t = threading.Thread(target=accept, daemon=True); t.start()
    yield tcp.getsockname()[1], udp.getsockname()[1], got
    stop.set(); t.join(); tcp.close(); udp.close()


def _refused_and_silent(fn, got):
    import time
    with unseen_form.no_network() as attempts:
        with pytest.raises(unseen_form.NetworkRefused):
            fn()
    time.sleep(0.5)
    assert got == [], "the listener received it: the guard leaked"
    assert attempts, "refused, but not recorded"


def test_a_udp_sendmsg_is_refused(listener):
    _tport, uport, got = listener
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    _refused_and_silent(lambda: s.sendmsg([b"x"], [], 0, ("127.0.0.1", uport)), got)


def test_a_c_level_socket_connect_is_refused(listener):
    import _socket
    tport, _uport, got = listener
    _refused_and_silent(lambda: _socket.socket().connect(("127.0.0.1", tport)), got)


def test_a_child_process_is_refused(listener):
    import subprocess
    tport, _uport, got = listener
    code = f"import socket; socket.create_connection(('127.0.0.1', {tport}))"
    _refused_and_silent(lambda: subprocess.run([sys.executable, "-c", code], timeout=10), got)


def test_every_name_lookup_is_refused(listener):
    _tport, _uport, got = listener
    for lookup in (lambda: socket.gethostbyname_ex("localhost"),
                   lambda: socket.gethostbyaddr("127.0.0.1")):
        _refused_and_silent(lookup, got)


def test_a_plain_connect_is_refused_before_it_arrives(listener):
    tport, _uport, got = listener
    _refused_and_silent(lambda: socket.create_connection(("127.0.0.1", tport), timeout=1), got)


def test_the_guard_disarms_when_the_run_ends(listener):
    import time
    tport, _uport, got = listener
    with unseen_form.no_network():
        pass
    socket.create_connection(("127.0.0.1", tport), timeout=1).close()
    time.sleep(0.5)
    assert got == ["tcp"]


# --- every rung through the lane (DESIGN.md §10.101) -------------------------
# The lane used to reach one rung: it forced the flat channel and turned every
# fillable PDF into a printed copy, so a user's own AcroForm path was never
# exercised; its error told the user to retry with --ocr, a flag it did not
# accept; and once the guard refused process spawns, OCR could not run at all
# because PyMuPDF spawns `tesseract --list-langs` to find its language data.

def test_the_acroform_rung_fills_the_forms_own_widgets(lane, capsys):
    pdf = _fillable_form(lane / "fillable-grant.pdf")
    assert unseen_form.main([str(pdf), "--acroform"]) == 0
    out = capsys.readouterr().out
    assert "rung: acroform" in out and "run as a printed copy" not in out
    assert "fields found 2 | written 2 | verified 2" in out
    assert "widgets on the form: 2" in out
    assert "network attempts during the run: 0" in out


def test_a_form_without_widgets_is_scored_against_a_supplied_key(lane, capsys):
    key = _fillable_form(lane / "key.pdf")
    flat = lane / "printed.pdf"
    doc = pymupdf.open(str(key))
    for page in doc:
        for w in list(page.widgets() or []):
            page.delete_widget(w)
    doc.save(str(flat)); doc.close()
    assert unseen_form.main([str(flat), "--key", str(key)]) == 0
    out = capsys.readouterr().out
    assert "placement: 2/2" in out and "key key.pdf" in out


def test_without_a_key_an_unscorable_form_says_so(lane, capsys):
    pdf = _flat_form(lane / "no-widgets.pdf")
    assert unseen_form.main([str(pdf)]) == 0
    assert "placement: NOT SCORED" in capsys.readouterr().out


def test_the_scanned_rung_runs_inside_the_guard_with_no_attempt(lane, capsys, monkeypatch):
    try:
        pymupdf.get_tessdata()
    except Exception:
        pytest.skip("no local Tesseract")
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    src = _flat_form(lane / "to-scan.pdf")
    doc = pymupdf.open(str(src)); pix = doc[0].get_pixmap(dpi=200)
    scan = pymupdf.open(); page = scan.new_page(width=doc[0].rect.width, height=doc[0].rect.height)
    page.insert_image(page.rect, pixmap=pix); scan.save(str(lane / "scanned.pdf")); scan.close(); doc.close()
    code = unseen_form.main([str(lane / "scanned.pdf"), "--ocr"])
    out = capsys.readouterr().out
    assert "network attempts during the run: 0" in out, out
    assert code == 0 and "rung: scanned OCR" in out and "fields found" in out


def test_ocr_and_acroform_together_are_refused(lane, capsys):
    pdf = _fillable_form(lane / "x.pdf")
    assert unseen_form.main([str(pdf), "--ocr", "--acroform"]) == 2


# --- a scan no scorer had seen (DESIGN.md §10.104) ---------------------------
# mackenzie-community-grants pages 5-6, never scanned by any scorer (they all
# cut the first two pages), degraded with settings none of them used.

def _heldout_scan(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))
    try:
        pymupdf.get_tessdata()
    except Exception:
        pytest.skip("no local Tesseract")
    from make_scan_fixtures import degrade
    src = Path(__file__).resolve().parent.parent / "corpus" / "pdf" / "mackenzie-community-grants.pdf"
    if not src.exists():
        pytest.skip("corpus not present")
    doc = pymupdf.open(str(src)); doc.select([4, 5])
    key = tmp_path / "key.pdf"; doc.save(str(key)); doc.close()
    scan = tmp_path / "heldout-scan.pdf"
    degrade(key, scan, dpi=250, skew_deg=1.5, noise_sigma=11.0, jpeg_quality=50, seed=4242)
    return scan, key


def _heldout_run(tmp_path):
    from forma.core import Forma, Policy
    from forma.library import Library
    from harness import Synthetic, seed_library
    scan, _key = _heldout_scan(tmp_path)
    lib = Library(tmp_path / "home"); seed_library(lib)
    out = tmp_path / "filled.pdf"
    with unseen_form.no_network() as attempts:
        r = Forma(lib, Policy()).run(
            str(scan), Synthetic(), submit=True, learn=False,
            channel_kwargs={"flat": True, "ocr": True, "output": str(out)},
            on_confirm=lambda _r: True)
    return r, out, attempts


def test_a_never_scanned_page_is_read_behind_the_guard_and_its_ink_is_where_reported(tmp_path):
    r, out, attempts = _heldout_run(tmp_path)
    assert attempts == []
    slots = {f.key: f for f in r.spec.fields}
    doc = pymupdf.open(str(out))
    ok = [x for x in r.report.results if x.ok and slots[x.key].kind.value != "checkbox"]
    assert len(ok) >= 60
    for x in ok:
        f = slots[x.key]
        a, b, c, d = f.meta["rect"]
        near = " ".join(w[4] for w in doc[f.page].get_text("words")
                        if a - 4 <= w[0] <= c + 4 and b - 6 <= w[3] <= d + 6)
        assert str(x.written).split()[0] in near, (x.key, x.written)


@pytest.mark.xfail(strict=True, reason="OPEN (§10.104): on a scan, a budget "
                   "table's headings and the letterhead are offered as blanks, "
                   "written into, and pass read-back - verification proves the "
                   "ink, not the slot")
def test_no_value_is_written_onto_a_heading_of_the_heldout_scan(tmp_path):
    r, _out, _attempts = _heldout_run(tmp_path)
    headings = {"PROPOSED BUDGET", "REVENUE", "EXPENSES", "BRITISH COLUMBIA"}
    slots = {f.key: f for f in r.spec.fields}
    on_headings = [x.key for x in r.report.results
                   if x.ok and slots[x.key].label.strip().upper() in headings]
    assert on_headings == []
