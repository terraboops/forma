"""Geometric form and slot identity, for channels whose labels are unreliable.

An AcroForm has stable machine-readable field names, so identity comes free. A
scan has neither names nor a stable text layer: labels come out of OCR, and OCR
output moves between runs of the *same document* - "Length of Residency" one
time, "LengthofResidency" the next. Any identity derived from those strings
drifts, so a re-scanned form neither re-identifies as the same form nor keeps
its field mappings.

What does not drift is where the blanks are on the page. Two things are built
from that here:

* a **form fingerprint** over coarsely quantised slot positions, so the same
  document re-identifies across separate scans;
* **slot alignment** by nearest position, so each remembered mapping finds its
  slot again even when the label changed underneath it.

Alignment deliberately does NOT use the quantised tokens: a slot sitting near a
bucket boundary flips between runs, which is tolerable when matching a whole
form by Jaccard overlap but not when deciding which blank an answer belongs in.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable

# Quantisation for the FORM fingerprint. Coarse on purpose: residual deskew
# error, scanner crop and JPEG jitter all move a slot by a point or two.
_Y_BUCKETS = 100      # 1% of page height  (~8pt on Letter)
_X_BUCKETS = 50       # 2% of page width   (~12pt)
_W_BUCKETS = 20       # 5% of page width

# Tolerance for matching one slot to another, as a fraction of the page.
DEFAULT_TOLERANCE = 0.025


@dataclass(frozen=True)
class SlotGeometry:
    page: int
    x: float          # left edge, 0..1 of page width
    y: float          # baseline, 0..1 of page height
    w: float          # width, 0..1 of page width

    def token(self) -> str:
        return (f"p{self.page}"
                f":r{int(self.y * _Y_BUCKETS):03d}"
                f":c{int(self.x * _X_BUCKETS):02d}"
                f":w{int(self.w * _W_BUCKETS):02d}")

    def as_list(self) -> list[float]:
        return [self.page, round(self.x, 5), round(self.y, 5), round(self.w, 5)]

    def distance(self, other: "SlotGeometry") -> float:
        if self.page != other.page:
            return float("inf")
        return ((self.x - other.x) ** 2 + (self.y - other.y) ** 2) ** 0.5


def from_list(values) -> SlotGeometry | None:
    try:
        page, x, y, w = values
        return SlotGeometry(int(page), float(x), float(y), float(w))
    except (TypeError, ValueError):
        return None


def of_field(field) -> SlotGeometry | None:
    """Geometry a channel recorded on a field, if any."""
    return from_list((field.meta or {}).get("geo") or [])


def has_geometry(spec) -> bool:
    return any(of_field(f) is not None for f in spec.fields)


def signature(spec) -> list[str]:
    tokens = [g.token() for g in (of_field(f) for f in spec.fields) if g is not None]
    return sorted(tokens)


def fingerprint(spec) -> str:
    digest = hashlib.sha256(
        ("\n".join([spec.channel, "geo"] + signature(spec))).encode()).hexdigest()
    return f"g1_{digest[:24]}"


def overlap(a: Iterable[str], b: Iterable[str]) -> float:
    """Jaccard - how similar two token sets are."""
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def containment(a: Iterable[str], b: Iterable[str]) -> tuple[float, int]:
    """How much of the SMALLER set the other explains, plus the raw overlap.

    Jaccard is the wrong question for two scans of one sheet of paper. Noise
    changes how many faint rules the detector picks up, so the same page yielded
    61 slots on one pass and 48 on another: 31 tokens matched, but Jaccard read
    31/78 = 0.40 and called it a different form. Containment asks the question
    that actually matters - is this page's layout accounted for by the one we
    remember - and gives 31/48 = 0.65.

    The count is returned alongside because a ratio alone is dangerous on small
    sets: two forms with three blanks each can hit 1.0 by coincidence.
    """
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0, 0
    shared = len(sa & sb)
    return shared / min(len(sa), len(sb)), shared


def align(
    fields,
    remembered: dict[str, dict[str, Any]],
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> dict[str, str]:
    """Map current field keys -> remembered mapping keys, by position.

    Greedy nearest-neighbour on the closest pairs first, one-to-one: a slot may
    only claim one remembered mapping and vice versa, so a spurious extra slot
    detected in one run cannot steal another slot's identity.
    """
    current = [(f.key, of_field(f)) for f in fields]
    current = [(k, g) for k, g in current if g is not None]
    stored = []
    for key, entry in remembered.items():
        g = from_list((entry or {}).get("geo") or [])
        if g is not None:
            stored.append((key, g))
    if not current or not stored:
        return {}

    pairs = []
    for ck, cg in current:
        for sk, sg in stored:
            d = cg.distance(sg)
            if d <= tolerance:
                pairs.append((d, ck, sk))
    pairs.sort()

    out: dict[str, str] = {}
    used_current: set[str] = set()
    used_stored: set[str] = set()
    for _d, ck, sk in pairs:
        if ck in used_current or sk in used_stored:
            continue
        out[ck] = sk
        used_current.add(ck)
        used_stored.add(sk)
    return out
