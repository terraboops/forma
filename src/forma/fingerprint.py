"""Stable form identity.

Risk #3 (Kimi): government form URLs churn — a permit form can move from
`/forms/parade-2025.aspx` to `/eservices/permit?id=88231` between fills, and the
page title often carries a session id or a year. So the fingerprint is computed
from the *field structure*, never the URL and never the title.

Because conditional/multi-step forms legitimately gain and lose fields, an exact
fingerprint miss falls back to a Jaccard similarity match against remembered
forms — recognition degrades gracefully instead of falling off a cliff.
"""
from __future__ import annotations

import hashlib
import re

from . import geometry
from .library import Library, FormMemory
from .model import FormSpec

_NOISE = re.compile(
    r"""(
        [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}   # uuid
        | \b\d{4,}\b                                                    # long digit runs
        | ctl\d+ | \$ctl\d+                                             # ASP.NET control ids
    )""",
    re.VERBOSE | re.IGNORECASE,
)
_WS = re.compile(r"[\s_\-]+")


def normalize_token(text: str) -> str:
    t = _NOISE.sub("", str(text or "").lower())
    t = _WS.sub(" ", t).strip()
    return t


def field_signature(key: str, kind: str, required: bool) -> str:
    return f"{normalize_token(key)}|{kind}|{int(bool(required))}"


def signature_set(spec: FormSpec) -> list[str]:
    return sorted(
        field_signature(f.key, f.kind.value, f.required) for f in spec.fields
    )


def fingerprint(spec: FormSpec) -> str:
    """Identity from whatever the channel can promise.

    Field names for an AcroForm or a web page; slot POSITIONS for a scan, whose
    names are OCR output and therefore differ between two scans of the same
    sheet of paper.
    """
    if geometry.has_geometry(spec):
        return geometry.fingerprint(spec)
    sigs = signature_set(spec)
    digest = hashlib.sha256(("\n".join([spec.channel] + sigs)).encode()).hexdigest()
    return f"f1_{digest[:24]}"


def similarity(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def match_memory(
    lib: Library, spec: FormSpec, *, threshold: float = 0.7,
    geo_threshold: float = 0.55,
    geo_min_shared: int = 8,
) -> tuple[FormMemory | None, float]:
    """Exact fingerprint first, then nearest structural neighbour."""
    exact = lib.get_memory(spec.fingerprint)
    if exact is not None:
        return exact, 1.0

    if geometry.has_geometry(spec):
        # Compare where the blanks are, not what OCR called them.
        sigs = geometry.signature(spec)
        best_geo, best_geo_score, best_shared = None, 0.0, 0
        for fp in lib.index().get("forms", {}):
            mem = lib.get_memory(fp)
            if mem is None or mem.channel != spec.channel or not mem.geometry:
                continue
            score, shared = geometry.containment(sigs, mem.geometry)
            if score > best_geo_score:
                best_geo, best_geo_score, best_shared = mem, score, shared
        # A ratio alone is not enough on a sparse form, so a minimum number of
        # blanks must actually line up as well.
        if (best_geo is not None and best_geo_score >= geo_threshold
                and best_shared >= geo_min_shared):
            return best_geo, best_geo_score
        return None, best_geo_score

    sigs = signature_set(spec)
    best: FormMemory | None = None
    best_score = 0.0
    for fp in lib.index().get("forms", {}):
        mem = lib.get_memory(fp)
        if mem is None or mem.channel != spec.channel:
            continue
        known = mem.field_keys or list(mem.mappings.keys())
        score = similarity(
            [normalize_token(s.split("|")[0]) for s in sigs],
            [normalize_token(k) for k in known],
        )
        if score > best_score:
            best, best_score = mem, score
    if best is not None and best_score >= threshold:
        return best, best_score
    return None, best_score
