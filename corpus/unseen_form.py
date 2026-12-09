"""One unseen form, end to end through the flat channel - with no network.

    .venv/bin/python corpus/unseen_form.py corpus/pdf-incoming/<file>.pdf
        [--ocr | --acroform] [--key <fillable twin.pdf>]

The fleet wants a real form from a body the corpus has never met (not CBT,
BC Government or Government of Canada). Acquiring one is the user's call under
the no-live-fetch rule, so this lane does the rest: given ONE local PDF, it
quarantines a copy in corpus/pdf-incoming/, fills it through the flat channel
with the policy users actually get, and prints its numbers beside the
real-forms baseline.

A fillable PDF is run as a PRINTED COPY (widgets removed - what a person
holds after printing), exactly as the SSHRC application was, and its own
widgets then score where the ink landed.

No network, by construction: the run happens inside `no_network()`, which
replaces the socket module's entry points with a refusal AND arms an audit
hook that refuses every socket connect/send/lookup raised from C and every
process spawn - so a code path that tried to reach anything would fail loudly
rather than quietly succeed. Tested negatively against a local listener
(DESIGN.md §10.100). A URL is refused as input.
"""
from __future__ import annotations

import os
import shutil
import socket
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

INCOMING = ROOT / "pdf-incoming"
OUT = ROOT / "out" / "unseen"
HOME_UNSEEN = ROOT / "home-unseen"

# The real-forms corpus as shipped: 5,168 of 5,186 fields written, the 18 left
# blank all genuine signatures (DESIGN.md §10.87). Measured on SEEN forms.
BASELINE = 0.997
# Each rung beside ITS OWN standing figure. The lane used to print a scan's
# coverage beside 0.997 - the vector read of the seen corpus - which flattered
# nothing and compared nothing (DESIGN.md §10.104). Scanned OCR: the mutation
# sweep, 140 scanned variants of the seen corpus's first two pages, re-run
# 2026-09-30 (0.975 at 200 dpi, 0.980 at 150 dpi).
STANDING = {
    "flat-vector": (BASELINE, "real-forms baseline, SEEN corpus"),
    "scanned OCR": (0.975, "scan rung, mutation sweep at 200 dpi, SEEN pages"),
    "acroform": (None, "no standing figure for this rung"),
}


class NetworkRefused(RuntimeError):
    """Something in the fill path tried to reach the network."""


# The Python-level patches below were tested negatively (DESIGN.md §10.100)
# against a listener on 127.0.0.1: they refuse the six calls they replace,
# and a UDP `sendmsg`, a connect on the C-level `_socket.socket`, and a child
# process all went straight past them - three real leaks - while
# `gethostbyname_ex` resolved names unrefused. CPython raises an AUDIT EVENT
# from the C socket code whichever layer calls it, and on every process
# spawn; a hook sees all of them. A hook cannot be removed, so it is
# installed once and only refuses while a guard is active.
_ARMED: list[list[str]] = []
_AUDITED = ("socket.connect", "socket.sendto", "socket.sendmsg",
            "socket.getaddrinfo", "socket.gethostbyname",
            "socket.gethostbyaddr", "socket.getnameinfo",
            "subprocess.Popen", "os.system", "os.posix_spawn", "os.exec",
            "os.spawn", "os.fork", "os.forkpty")
_HOOKED = False


def _audit(event: str, args: tuple) -> None:
    if _ARMED and event in _AUDITED:
        _ARMED[-1].append(f"{event} {repr(args)[:60]}")
        raise NetworkRefused(
            f"the unseen-form lane touches no network and starts no process: "
            f"{event} refused (corpus/README.md)")


@contextmanager
def no_network():
    """Block every socket entry point in this process for the duration.

    Name resolution is blocked too, so an attempt fails before a single
    packet - or a DNS query - leaves the machine. Every attempt is also
    RECORDED in the list this yields: a refusal some inner `except` swallowed
    would otherwise be invisible, and "it finished cleanly" is not proof that
    nothing tried.
    """
    attempts: list[str] = []

    def refuse(*a, **_k):
        attempts.append(repr(a[1:] if a and isinstance(a[0], socket.socket)
                             else a)[:80])
        raise NetworkRefused(
            "the unseen-form lane touches no network: live fetching is off "
            "for this project (corpus/README.md)")
    saved = {
        "connect": socket.socket.connect,
        "connect_ex": socket.socket.connect_ex,
        "sendto": socket.socket.sendto,
        "create_connection": socket.create_connection,
        "getaddrinfo": socket.getaddrinfo,
        "gethostbyname": socket.gethostbyname,
    }
    socket.socket.connect = refuse
    socket.socket.connect_ex = refuse
    socket.socket.sendto = refuse
    socket.create_connection = refuse
    socket.getaddrinfo = refuse
    socket.gethostbyname = refuse
    # PyMuPDF finds Tesseract's language data by SPAWNING `tesseract
    # --list-langs`, which the armed hook refuses: every OCR run inside the
    # guard failed - the lane's scanned rung and the mutation sweep alike
    # (DESIGN.md §10.101). Resolve it once, BEFORE arming; OCR itself runs
    # in-process. No Tesseract installed is left for OCR to report.
    if not os.environ.get("TESSDATA_PREFIX"):
        try:
            import pymupdf
            os.environ["TESSDATA_PREFIX"] = pymupdf.get_tessdata()
        except Exception:                                  # noqa: BLE001
            pass
    global _HOOKED
    if not _HOOKED:
        sys.addaudithook(_audit)
        _HOOKED = True
    _ARMED.append(attempts)
    try:
        yield attempts
    finally:
        _ARMED.pop()
        socket.socket.connect = saved["connect"]
        socket.socket.connect_ex = saved["connect_ex"]
        socket.socket.sendto = saved["sendto"]
        socket.create_connection = saved["create_connection"]
        socket.getaddrinfo = saved["getaddrinfo"]
        socket.gethostbyname = saved["gethostbyname"]


def quarantine(source: str) -> Path:
    """A local copy in pdf-incoming/. A URL is refused, never fetched."""
    if "://" in source or source.lower().startswith(("www.", "http")):
        raise SystemExit(
            f"refused: {source!r} is not a local file. This lane never "
            "fetches; acquiring a document is the user's call (corpus/README.md).")
    src = Path(source).expanduser().resolve()
    if not src.is_file():
        raise SystemExit(f"no such file: {src}")
    if src.suffix.lower() != ".pdf":
        raise SystemExit(f"not a PDF: {src.name}")
    INCOMING.mkdir(parents=True, exist_ok=True)
    dest = INCOMING / src.name
    if src != dest.resolve():
        shutil.copy2(src, dest)
    return dest


def quarantine_key(source: str) -> Path:
    """An answer key is read in place: local, a PDF, never fetched."""
    if "://" in source or source.lower().startswith(("www.", "http")):
        raise SystemExit(f"refused: {source!r} is not a local file.")
    src = Path(source).expanduser().resolve()
    if not src.is_file() or src.suffix.lower() != ".pdf":
        raise SystemExit(f"not a local PDF: {src}")
    return src


def run(path: Path, *, ocr: bool = False, key: Path | None = None,
        acroform: bool = False) -> dict:
    """Fill one form and score it.

    Default: the flat channel, a fillable PDF as its printed copy, scored
    against its own widgets. `ocr` reads an image-only scan (the rung a
    fetched grant form most often arrives as). `key` scores a document that
    has no widgets of its own against a separate answer key - a fillable
    twin. `acroform` fills a fillable PDF through its widgets, the way a
    user's own copy would be filled, and scores it against those widgets.
    """
    import pymupdf
    from forma.core import Forma, Policy
    from forma.library import Library

    from harness import Synthetic, seed_library
    from realforms_sweep import placement, printed_copy
    from twin_check import author_boxes

    doc = pymupdf.open(str(path))
    try:
        fillable = any(True for p in doc for _ in (p.widgets() or []))
        pages = doc.page_count
    finally:
        doc.close()
    OUT.mkdir(parents=True, exist_ok=True)
    target = path if acroform else (printed_copy(path) if fillable else path)
    shutil.rmtree(HOME_UNSEEN, ignore_errors=True)      # no memory of other forms
    lib = Library(HOME_UNSEEN)
    seed_library(lib)
    forma = Forma(lib, Policy())                         # the SHIPPED policy
    out = OUT / f"{path.stem}-filled.pdf"
    row: dict = {"form": path.name, "pages": pages,
                 "printed_copy": fillable and not acroform,
                 "rung": ("acroform" if acroform else "scanned OCR" if ocr
                          else "flat-vector")}
    kwargs: dict = ({"output": str(out)} if acroform
                    else {"flat": True, "output": str(out), "ocr": ocr})
    try:
        result = forma.run(str(target), Synthetic(), submit=True, learn=False,
                           channel_kwargs=kwargs,
                           on_confirm=lambda _r: True)
    except Exception as exc:          # noqa: BLE001 - a refusal is a result
        row["error"] = f"{type(exc).__name__}: {exc}"
        return row
    res = result.report.results
    written = [r for r in res if r.ok]
    row |= {
        "found": len(result.spec.fields),
        "written": len(written),
        "verified": len(written),
        "refused": [f"{r.key}: {r.error[:90]}" for r in res if not r.ok],
        "declined": [f"{p.key}: {p.reason[:90]}" for p in result.plan.skipped],
        "out": str(out),
    }
    if acroform:
        row["widgets"] = sum(1 for _p in pymupdf.open(str(path)) for _w in (_p.widgets() or []))
    answers = key if key is not None else (path if fillable and not acroform else None)
    if answers is not None:
        slots = {f.key: f for f in result.spec.fields}
        ink = []
        for r in written:
            f = slots.get(r.key)
            if f is not None and f.kind.value != "checkbox":
                ink.append({"key": r.key, "page": f.page,
                            "x0": f.meta["rect"][0], "x1": f.meta["rect"][2],
                            "y": f.meta["baseline"]})
        boxes = author_boxes(answers)
        # score only the pages this document has: a scan cut to two pages
        # is not charged for the rest of its twin
        boxes = [b for b in boxes if b["page"] < pages]
        row["placement"] = placement(ink, boxes)
        row["answer_key"] = answers.name
        row["author_boxes"] = len(boxes)
    return row


def report(row: dict) -> None:
    print(f"\nunseen form: {row['form']} ({row['pages']} pages, rung: "
          f"{row.get('rung', 'flat-vector')}"
          f"{', run as a printed copy' if row['printed_copy'] else ''})")
    if "error" in row:
        print(f"  NOT FILLED: {row['error']}")
        return
    cov = row["written"] / row["found"] if row["found"] else 0.0
    print(f"  fields found {row['found']} | written {row['written']} | "
          f"verified {row['verified']} | refused {len(row['refused'])} | "
          f"declined {len(row['declined'])}")
    figure, what = STANDING.get(row.get("rung", "flat-vector"), STANDING["flat-vector"])
    print(f"  coverage over fields found: {cov:.3f}   "
          f"({what}{f': {figure:.3f}' if figure is not None else ''})")
    if "widgets" in row:
        print(f"  widgets on the form: {row['widgets']} (fields found {row['found']})")
        print("  placement: by construction - values are written into the form's "
              "own widgets and read back from them")
    elif row.get("placement"):
        p = row["placement"]
        print(f"  placement: {p['inside_author_box']}/{p['written']} written "
              f"values inside a box the form's author drew "
              f"({row['author_boxes']} author boxes, key {row['answer_key']})")
    elif "error" not in row:
        print("  placement: NOT SCORED - no answer key (no widgets, no --key)")
    for line in (row["declined"] + row["refused"])[:12]:
        print(f"    - {line}")
    print(f"  filled copy: {row['out']}")


def main(argv: list[str]) -> int:
    ocr = "--ocr" in argv
    acroform = "--acroform" in argv
    key = None
    rest = [a for a in argv if a not in ("--ocr", "--acroform")]
    if "--key" in rest:
        i = rest.index("--key")
        if i + 1 >= len(rest):
            print("--key needs a local fillable PDF")
            return 2
        key = quarantine_key(rest[i + 1])
        del rest[i:i + 2]
    if len(rest) != 1 or (ocr and acroform):
        print(__doc__.split("\n\n")[0])
        print("usage: corpus/unseen_form.py <local file.pdf> "
              "[--ocr | --acroform] [--key <fillable twin.pdf>]")
        return 2
    path = quarantine(rest[0])
    if ocr and not os.environ.get("TESSDATA_PREFIX"):
        # no_network() resolves Tesseract's data before arming; say plainly
        # when there is no Tesseract to find, rather than failing inside.
        import pymupdf
        try:
            pymupdf.get_tessdata()
        except Exception as exc:                          # noqa: BLE001
            print(f"--ocr needs a local Tesseract install: {exc}")
            return 2
    with no_network() as attempts:
        row = run(path, ocr=ocr, key=key, acroform=acroform)
    report(row)
    print(f"  network attempts during the run: {len(attempts)}")
    if attempts:
        print("  NETWORK WAS ATTEMPTED - this run is not trustworthy:")
        for a in attempts:
            print(f"    {a}")
        return 3
    return 0 if "error" not in row else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
