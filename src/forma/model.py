"""Core data model for Forma.

Deliberately dependency-free: nothing here imports Playwright, PyMuPDF, or any
channel. The brain (`forma.core`) speaks only this vocabulary, which is what
lets the same interview/fill/verify/learn loop run over web and PDF hands.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Iterable


class FieldKind(str, Enum):
    """Per-field-type handling is a design requirement (Risk #4), so the kind
    is a first-class enum rather than a free string."""

    TEXT = "text"
    TEXTAREA = "textarea"
    EMAIL = "email"
    TEL = "tel"
    URL = "url"
    NUMBER = "number"
    DATE = "date"
    SELECT = "select"
    RADIO = "radio"
    CHECKBOX = "checkbox"
    FILE = "file"
    SIGNATURE = "signature"
    UNKNOWN = "unknown"


@dataclass
class FormField:
    """One resolvable input on a form, channel-independent."""

    key: str                      # stable within the form (name/id/pdf field name)
    label: str = ""
    kind: FieldKind = FieldKind.UNKNOWN
    required: bool = False
    options: list[str] = field(default_factory=list)   # select/radio choices
    placeholder: str = ""
    current_value: Any = None
    max_length: int = 0           # 0 = no limit the channel knows of
    locator: str = ""             # channel-private handle (css selector / pdf xref)
    page: int = 0                 # PDF page or web step index
    meta: dict[str, Any] = field(default_factory=dict)

    def human(self) -> str:
        return self.label or self.placeholder or self.key


@dataclass
class FormSpec:
    """The resolved shape of a form + its stable identity."""

    fingerprint: str
    channel: str                  # "web" | "pdf"
    source: str                   # url or file path
    title: str = ""
    fields: list[FormField] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def by_key(self, key: str) -> FormField | None:
        for f in self.fields:
            if f.key == key:
                return f
        return None


class Decision(str, Enum):
    AUTOFILL = "autofill"   # confident enough to fill without asking
    ASK = "ask"             # escalate to the interview (the default)
    SKIP = "skip"           # optional + unknown; leave blank


@dataclass
class PlannedField:
    field: FormField
    decision: Decision
    value: Any = None
    source: str = ""        # "fact:org.legal_name" / "memory" / "interview" / ""
    confidence: float = 0.0
    reason: str = ""

    @property
    def key(self) -> str:
        return self.field.key


@dataclass
class FillPlan:
    spec: FormSpec
    planned: list[PlannedField] = field(default_factory=list)

    @property
    def to_fill(self) -> list[PlannedField]:
        return [p for p in self.planned if p.decision is Decision.AUTOFILL]

    @property
    def questions(self) -> list[PlannedField]:
        return [p for p in self.planned if p.decision is Decision.ASK]

    @property
    def skipped(self) -> list[PlannedField]:
        return [p for p in self.planned if p.decision is Decision.SKIP]


@dataclass
class FillResult:
    key: str
    ok: bool
    written: Any = None
    read_back: Any = None
    error: str = ""
    warning: str = ""   # filled, but something about the result needs saying


@dataclass
class VerifyReport:
    results: list[FillResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failures(self) -> list[FillResult]:
        return [r for r in self.results if not r.ok]


@dataclass
class Question:
    """One focused interview question — the design mandates one at a time."""

    key: str
    prompt: str
    kind: FieldKind = FieldKind.UNKNOWN
    required: bool = True
    options: list[str] = field(default_factory=list)
    suggestion: Any = None
    suggestion_reason: str = ""
    max_length: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        return d


def now() -> float:
    return time.time()


def jsonable(obj: Any) -> Any:
    """Recursively convert dataclasses/enums into JSON-safe values."""
    if isinstance(obj, Enum):
        return obj.value
    if hasattr(obj, "__dataclass_fields__"):
        return {k: jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    return obj


_YES = ("1", "true", "yes", "y", "on", "checked", "x", "t")
_NO = ("", "0", "false", "no", "n", "off", "unchecked", "f", "none", "n/a")


def boolish(v: Any) -> bool | None:
    """Yes, no, or *that is not an answer to a tick box*.

    `truthy` has to return a bool, so it reads anything it does not recognise
    as "no". That is the right reading for verification and the wrong one for
    a write: answering "BC" to a checkbox then leaves the box clear and the
    read-back agrees, so a silently discarded answer verifies as a success.
    Returning None for the unrecognised case lets a channel refuse instead.
    """
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        text = v.strip().lower()
        if text in _YES:
            return True
        if text in _NO:
            return False
        return None
    return bool(v)


def truthy(v: Any) -> bool:
    """One definition of 'checked' shared by the core and every channel, so
    verification can't disagree with the fill about what "no" means."""
    return boolish(v) is True


def coalesce(values: Iterable[Any]) -> Any:
    for v in values:
        if v not in (None, ""):
            return v
    return None
