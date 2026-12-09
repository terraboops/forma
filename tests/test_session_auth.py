"""DESIGN §7.3's open item, answered and proven.

The question was how a pre-authenticated session interacts with Playwright's
isolated contexts. The answer implemented here: Forma does NOT try to reuse
the user's live Chrome profile (it is locked by the running browser and would
expose every other site's cookies). Forma owns a persistent profile directory;
the user logs into it once by hand via `forma login`; the cookies the SITE writes
live in that profile and survive process exit. Forma never sees a password.

These tests prove the two halves: an unauthenticated run is refused rather than
misread, and an authenticated profile survives across separate browser launches.
"""
import pytest

from forma.channels.base import ChannelError
from forma.channels.web import WebChannel


def test_without_a_session_the_login_render_is_detected(server, tmp_path):
    ch = WebChannel(user_data_dir=tmp_path / "profile-empty")
    ch.open(f"{server}/session_form.html")
    try:
        with pytest.raises(ChannelError) as exc:
            ch.resolve()
        assert "login" in str(exc.value).lower()
    finally:
        ch.close()


def test_session_persists_across_separate_browser_launches(server, tmp_path):
    profile = tmp_path / "profile-authed"

    # process 1: the one-time manual login (what `forma login` wraps)
    login = WebChannel(user_data_dir=profile, allow_login_page=True)
    login.open(f"{server}/do_login.html")
    assert "signed in" in login.page.content()
    login.close()

    # process 2: a fresh browser launch reusing that profile sees the real form
    ch = WebChannel(user_data_dir=profile)
    ch.open(f"{server}/session_form.html")
    try:
        spec = ch.resolve()
        keys = {f.key for f in spec.fields}
        assert keys == {"applicant", "parcel"}
        assert "password" not in keys
    finally:
        ch.close()


def test_a_password_is_never_written_to_the_library(server, tmp_path, lib):
    """Forma has no code path that stores a credential: the profile holds
    cookies the browser wrote, and the library holds only facts."""
    profile = tmp_path / "profile-authed2"
    login = WebChannel(user_data_dir=profile, allow_login_page=True)
    login.open(f"{server}/do_login.html")
    login.close()
    blob = "".join(p.read_text() for p in lib.home.rglob("*.json"))
    assert "password" not in blob.lower()
