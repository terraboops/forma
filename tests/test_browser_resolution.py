"""Which browser Playwright drives (DESIGN.md §10.102).

Bundled Chromium exactly as before when it is installed; the system Chrome
when it is not; FORMA_BROWSER_CHANNEL overrides. Tested with a fake launcher,
so the rules hold on machines with either browser, or neither.
"""
from __future__ import annotations

import pytest

from forma import browser


class FakeLauncher:
    def __init__(self, bundled_missing: bool):
        self.bundled_missing = bundled_missing
        self.calls: list[dict] = []

    def __call__(self, *args, **kwargs):
        self.calls.append(kwargs)
        if "channel" not in kwargs and self.bundled_missing:
            raise RuntimeError("BrowserType.launch: Executable doesn't exist at /x")
        return object()


class FakePW:
    def __init__(self, launcher):
        self.chromium = type("C", (), {"launch": launcher,
                                       "launch_persistent_context": launcher})()


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.delenv("FORMA_BROWSER_CHANNEL", raising=False)


def test_bundled_chromium_is_used_unchanged_when_installed():
    fake = FakeLauncher(bundled_missing=False)
    _b, which = browser.launch(FakePW(fake), headless=True)
    assert which == "bundled chromium"
    assert fake.calls == [{"headless": True}]          # no channel: as before


def test_the_system_chrome_stands_in_when_the_bundle_is_missing():
    fake = FakeLauncher(bundled_missing=True)
    _b, which = browser.launch(FakePW(fake), headless=True)
    assert which == "chrome"
    assert fake.calls[-1] == {"headless": True, "channel": "chrome"}


def test_a_persistent_profile_falls_back_the_same_way():
    fake = FakeLauncher(bundled_missing=True)
    _c, which = browser.launch_persistent_context(FakePW(fake), "/profile", headless=True)
    assert which == "chrome" and fake.calls[-1]["channel"] == "chrome"


def test_any_other_launch_error_is_not_papered_over():
    def broken(*a, **k):
        raise RuntimeError("Target page, context or browser has been closed")
    with pytest.raises(RuntimeError, match="has been closed"):
        browser.launch(FakePW(broken), headless=True)


def test_the_override_names_the_channel(monkeypatch):
    monkeypatch.setenv("FORMA_BROWSER_CHANNEL", "msedge")
    fake = FakeLauncher(bundled_missing=False)
    _b, which = browser.launch(FakePW(fake), headless=True)
    assert which == "msedge" and fake.calls == [{"headless": True, "channel": "msedge"}]


def test_forcing_bundled_does_not_fall_back(monkeypatch):
    monkeypatch.setenv("FORMA_BROWSER_CHANNEL", "chromium")
    with pytest.raises(RuntimeError, match="Executable doesn't exist"):
        browser.launch(FakePW(FakeLauncher(bundled_missing=True)), headless=True)
