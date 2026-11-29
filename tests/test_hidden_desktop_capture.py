"""Capture inside a hidden desktop photographs the hidden desktop (W6).

The capture is `convert x:<xid>`, a separate process, and it was started
with this process's own environment: the operator's `DISPLAY`. Inside a
hidden desktop, the xid belongs to the nested Xwayland. Measured on dobby
(GNOME 50.1, Wayland): `capture` timed out after 20s asking `:0` for
`:2`'s window, and `ink_fraction` reported 0.0, "paints nothing". Given
the nested `DISPLAY` and cookie, the same command returned the fixture's
520x540 frame in 0.03s.

Display connections in this process were already routed per claimant
(D#40f, #217). These pin the same routing for the processes the capture
starts. Platform-neutral: `subprocess.run` is stood in.
"""

import os
import types

import pytest


@pytest.fixture
def runs(monkeypatch):
    from ghostdriver.backends.linux import desktop_claim, reading

    monkeypatch.setattr(desktop_claim, "_environments", {})
    monkeypatch.setattr(desktop_claim, "_owner", None)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XAUTHORITY", "/operator/cookie")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    desktop_claim.register("hd-capture", DISPLAY=":2", XAUTHORITY="/nested/cookie",
                           DBUS_SESSION_BUS_ADDRESS="unix:path=/b",
                           AT_SPI_BUS_ADDRESS="unix:path=/a")
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(kwargs.get("env"))
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"stood in")
    monkeypatch.setattr(reading.subprocess, "run", fake_run)
    return seen


def _display_of(env):
    """What a child process started with `env` would connect to."""
    env = os.environ if env is None else env
    return env.get("DISPLAY"), env.get("XAUTHORITY")


def test_a_capture_inside_a_hidden_desktop_asks_its_display(runs):
    from ghostdriver.backends.linux import desktop_claim, reading

    with desktop_claim.desktop("hd-capture"), pytest.raises(reading.CaptureError):
        reading.capture_xid(0x400004)
    assert _display_of(runs[0]) == (":2", "/nested/cookie")


def test_ink_inside_a_hidden_desktop_asks_its_display(runs):
    from ghostdriver.backends.linux import desktop_claim, reading

    with desktop_claim.desktop("hd-capture"):
        reading.ink_fraction_xid(0x400004)
    assert _display_of(runs[0]) == (":2", "/nested/cookie")


def test_a_capture_on_the_operators_desktop_asks_the_operators_display(runs):
    from ghostdriver.backends.linux import reading

    with pytest.raises(reading.CaptureError):
        reading.capture_xid(0x400004)
    assert _display_of(runs[0]) == (":0", "/operator/cookie")
