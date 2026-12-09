from .base import Channel, ChannelError, NotFillable

__all__ = ["Channel", "ChannelError", "NotFillable", "make_channel", "route"]


def route(source: str) -> str:
    """DESIGN §2 routing rule: pick the hands from the form's type."""
    s = str(source).strip()
    low = s.lower()
    if low.startswith(("http://", "https://")):
        return "web"
    if low.endswith(".pdf") or low.startswith("file://") and low.endswith(".pdf"):
        return "pdf"
    if low.endswith((".html", ".htm")):
        return "web"
    raise ChannelError(
        f"cannot route {source!r}: expected an http(s) URL, a .html file, or a .pdf"
    )


def make_channel(source: str, **kwargs):
    kind = route(source)
    if kind == "web":
        kwargs.pop("flat", None)
        kwargs.pop("prose_ok", None)
        from .web import WebChannel
        return WebChannel(**kwargs)
    # Opt-in, never automatic: the overlay channel cannot verify against a field
    # dictionary, so Forma does not silently downgrade to it.
    if kwargs.pop("flat", False) or kwargs.get("ocr"):
        kwargs.pop("flatten", None)
        from .flat import FlatPdfChannel
        return FlatPdfChannel(**{k: v for k, v in kwargs.items()
                                 if k in ("output", "suffix", "fontname", "fontsize",
                                          "ocr", "ocr_dpi", "prose_ok")})
    kwargs.pop("ocr", None)
    kwargs.pop("ocr_dpi", None)
    kwargs.pop("prose_ok", None)
    from .pdf import PdfChannel
    return PdfChannel(**kwargs)
