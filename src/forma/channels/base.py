"""The Channel boundary — Forma's 'hands'.

The core never imports Playwright or PyMuPDF; it only ever holds a Channel.
That is what makes the routing rule (web URL -> forma-browser, .pdf ->
forma-pdf) a one-line decision instead of a fork in the loop.
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from ..model import FormSpec, FillResult


class ChannelError(RuntimeError):
    pass


class NotFillable(ChannelError):
    """Raised for a scanned / non-AcroForm PDF: explicitly out of MVP scope."""


@runtime_checkable
class Channel(Protocol):
    name: str

    def open(self, source: str) -> None: ...
    def resolve(self) -> FormSpec: ...
    def set_field(self, key: str, value: Any) -> FillResult: ...
    def read_field(self, key: str) -> Any: ...
    def commit(self, *, submit: bool) -> dict[str, Any]: ...
    def close(self) -> None: ...
