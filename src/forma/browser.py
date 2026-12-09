"""Which browser Playwright drives.

The bundled Chromium (`playwright install chromium`) when it is there, exactly
as before; the Google Chrome already installed on the machine when it is not.
Playwright can drive an installed Chrome through its `channel`, with no
download - and a download is not always ours to make (DESIGN.md §10.102).

FORMA_BROWSER_CHANNEL overrides the choice: `chromium` (or `bundled`) forces
the bundled build, anything else is passed as the Playwright channel
(`chrome`, `msedge`, `chrome-beta`, ...).
"""
from __future__ import annotations

import os
from typing import Any

FALLBACK_CHANNEL = "chrome"


def _missing(exc: Exception) -> bool:
    return "Executable doesn't exist" in str(exc)


def _forced() -> str | None:
    """The override, or None to try bundled first."""
    v = os.environ.get("FORMA_BROWSER_CHANNEL", "").strip()
    return v or None


def _call(launcher, *args, **kwargs):
    forced = _forced()
    if forced and forced.lower() not in ("chromium", "bundled"):
        return launcher(*args, channel=forced, **kwargs), forced
    try:
        return launcher(*args, **kwargs), "bundled chromium"
    except Exception as exc:
        if forced or not _missing(exc):
            raise
        # The bundled build is not installed: stand in the system Chrome.
        return launcher(*args, channel=FALLBACK_CHANNEL, **kwargs), FALLBACK_CHANNEL


def launch(pw: Any, **kwargs) -> tuple[Any, str]:
    """(browser, which) - `which` says what actually launched."""
    return _call(pw.chromium.launch, **kwargs)


def launch_persistent_context(pw: Any, user_data_dir: str, **kwargs) -> tuple[Any, str]:
    return _call(pw.chromium.launch_persistent_context, user_data_dir, **kwargs)
