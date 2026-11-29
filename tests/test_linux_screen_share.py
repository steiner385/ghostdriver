"""The portal capture's decisions, with the portal stood in (G#9, issue 9).

What the person sees -- the picker, its timing, the token -- was measured
live on dobby and is recorded in issue 9. What is pinned here is what this
code does with the portal's answers: when it may ask, how it checks the
person's pick, what it keeps, and how a read without consent reports.

Gated to Linux: the subject is the Linux backend, and the trim runs the
real ImageMagick `convert` on a synthetic window with a shadow.
"""

import shutil
import subprocess

import pytest

from tests.conftest import on_linux

pytestmark = [on_linux, pytest.mark.skipif(shutil.which("convert") is None,
                                           reason="ImageMagick convert is not installed")]

FRAME = 0x40000001


def _shadowed_window(width, height, *, margin=12):
    """A monitor-sized transparent PNG with an opaque window top-left and a
    half-transparent shadow round it -- the shape the portal sends."""
    w, h = width + 2 * margin, height + 2 * margin
    done = subprocess.run(
        ["convert", "-size", "400x300", "xc:none",
         "-fill", "rgba(0,0,0,0.4)", "-draw", f"rectangle 0,0 {w - 1},{h - 1}",
         "-fill", "rgb(240,240,240)",
         "-draw", f"rectangle {margin},{margin} {margin + width - 1},{margin + height - 1}",
         "png:-"], capture_output=True, check=True)
    return done.stdout


@pytest.fixture
def shared(monkeypatch):
    from ghostdriver.backends.linux import screen_share, tree

    monkeypatch.setattr(screen_share, "_TOKENS", {})
    monkeypatch.setattr(tree, "frame_handle_of", lambda handle: FRAME)
    monkeypatch.setattr(tree, "frame_size", lambda frame: (120, 80))
    calls = []

    def cast(token, *, timeout):
        calls.append((token, timeout))
        return _shadowed_window(*shared.window), "token-1"
    monkeypatch.setattr(screen_share, "_cast", cast)
    shared.window = (120, 80)
    shared.calls = calls
    return shared


def test_the_first_capture_asks_and_keeps_the_token(shared):
    from ghostdriver.backends.linux import screen_share

    png, width, height = screen_share.window_png(FRAME + 5, ask=True)
    assert (width, height) == (120, 80)
    assert png.startswith(b"\x89PNG")
    assert shared.calls == [(None, screen_share.PICK_TIMEOUT_S)]
    assert screen_share._TOKENS == {FRAME: "token-1"}


def test_a_picked_window_is_captured_silently_after(shared):
    from ghostdriver.backends.linux import screen_share

    screen_share.window_png(FRAME, ask=True)
    screen_share.window_png(FRAME, ask=False)
    assert shared.calls[1] == ("token-1", screen_share.SILENT_TIMEOUT_S)


def test_a_read_never_puts_the_picker_up(shared):
    """Only the capture tool may ask. A read that wanted pixels says it
    could not look -- `UnsupportedPlatform`, which `read` turns into
    `ink: null` -- rather than answering from no picture."""
    from ghostdriver.backends import UnsupportedPlatform
    from ghostdriver.backends.linux import screen_share

    with pytest.raises(UnsupportedPlatform):
        screen_share.window_png(FRAME, ask=False)
    assert shared.calls == []


def test_a_pick_of_another_window_is_refused_and_not_kept(shared):
    """The person chooses the window, not this code. A frame whose size is
    not the target's is someone else's window, and its token is not kept,
    so the next capture asks again."""
    from ghostdriver.backends.linux import screen_share

    shared.window = (300, 200)
    with pytest.raises(screen_share.CaptureError) as refused:
        screen_share.window_png(FRAME, ask=True)
    assert "300x200" in str(refused.value) and "120x80" in str(refused.value)
    assert screen_share._TOKENS == {}


def test_the_shadow_is_not_part_of_the_window(shared):
    """Measured: plain `-trim` kept the shadow (538x590 for a 520x572
    window); the 99% alpha threshold gave the window exactly."""
    from ghostdriver.backends.linux import screen_share

    _, width, height = screen_share._opaque(_shadowed_window(120, 80))
    assert (width, height) == (120, 80)


def test_capture_window_uses_the_portal_only_with_consent(shared, monkeypatch):
    """No xid, a Wayland desktop: with `screen_share` the portal answers;
    without it, the refusal is what it was (D#215)."""
    from ghostdriver.backends import SCREEN_SHARE
    from ghostdriver.backends.linux import reading, session_type

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(reading, "_toplevel_xid", lambda handle: None)
    with pytest.raises(session_type.X11Only):
        reading.capture_window(FRAME)
    token = SCREEN_SHARE.set("ask")
    try:
        _, width, height = reading.capture_window(FRAME, region=(10, 10, 50, 30))
    finally:
        SCREEN_SHARE.reset(token)
    assert (width, height) == (40, 20)


def test_ink_reads_the_picked_window(shared, monkeypatch):
    from ghostdriver.backends import SCREEN_SHARE
    from ghostdriver.backends.linux import reading, screen_share

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(reading, "_toplevel_xid", lambda handle: None)
    screen_share.window_png(FRAME, ask=True)
    token = SCREEN_SHARE.set("silent")
    try:
        ink = reading.ink_fraction(FRAME)
    finally:
        SCREEN_SHARE.reset(token)
    assert ink == 0.0  # a flat window: one colour, no ink


def test_an_empty_first_frame_is_not_the_window():
    """Measured on dobby: a fresh stream's first buffer was the canvas with
    alpha 0 everywhere. It is skipped, not trimmed to 0x0 and blamed on the
    person's pick."""
    from ghostdriver.backends.linux import screen_share

    assert not screen_share._drawn(bytes(4 * 64))
    assert screen_share._drawn(bytes(4 * 63) + b"\xff\xff\xff\xff")


def test_a_raw_frame_becomes_a_png_of_its_size():
    from ghostdriver.backends.linux import screen_share

    png = screen_share._png_of_rgba(b"\x10\x20\x30\xff" * (8 * 6), 8, 6)
    assert png.startswith(b"\x89PNG")
    assert screen_share._opaque(png)[1:] == (8, 6)
