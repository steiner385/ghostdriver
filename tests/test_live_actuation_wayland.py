"""Live actuation on a GNOME Wayland desktop (G#16): foreground-only.

Measured in the `ghostdriver-wayland` VM (issue 16): Mutter's
`org.gnome.Mutter.RemoteDesktop` answers a plain session-bus client, with no
portal dialog, and `NotifyKeyboardKeysym` typed into the focused GTK entry.
While a session runs, the shell shows "Stop Screen Sharing". The pointer
cannot be read on Wayland (G#13), so the operator chose a guard on the
foreground alone, with every result saying the pointer went unwatched.

Pure: the desktop calls are injected or stood in, as in
`test_live_actuation.py`. The import is inside each test so this module
does not bind a platform at collection.
"""

import pytest


def _live():
    from ghostdriver.backends.linux import live
    return live


def test_without_a_pointer_sampler_the_guard_watches_the_foreground_alone():
    live = _live()
    calls = []
    ok = live.commit_value(
        99, "0.2", live_window=0x40000001,
        active=lambda: 0x40000001, cursor=None,
        write=lambda h, t: calls.append("write") or True,
        focus=lambda h: calls.append("focus") or True,
        enter=lambda: calls.append("enter") or True,
    )
    assert ok is True
    assert calls == ["write", "focus", "enter"]


def test_a_foreground_change_still_aborts_without_a_pointer():
    live = _live()
    fronts = iter([0x40000001, 0x40000001, 0x40000009])
    calls = []
    with pytest.raises(live.LiveActuationAborted, match="foreground window changed"):
        live.commit_value(
            99, "0.2", live_window=0x40000001,
            active=lambda: next(fronts), cursor=None,
            write=lambda h, t: calls.append("write") or True,
            focus=lambda h: calls.append("focus") or True,
            enter=lambda: calls.append("enter") or True,
        )
    assert "enter" not in calls


def test_a_focus_that_did_not_land_declines_before_the_enter():
    """A real Enter goes to whatever has focus. If the field did not get it
    (GTK4 refuses AT-SPI `grab_focus`, measured), the Enter would land
    somewhere else in the window, so the commit declines instead."""
    live = _live()
    calls = []
    ok = live.commit_value(
        99, "0.2", live_window=0x40000001,
        active=lambda: 0x40000001, cursor=None,
        write=lambda h, t: calls.append("write") or True,
        focus=lambda h: True,
        focused=lambda h: False,
        enter=lambda: calls.append("enter") or True,
    )
    assert ok is False
    # Not even written: a value shown without its Enter is not committed.
    assert calls == []


def test_on_wayland_the_defaults_are_atspi_and_mutters_keyboard(monkeypatch):
    live = _live()
    from ghostdriver.backends.linux import input as linux_input
    from ghostdriver.backends.linux import remote_input, tree

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(tree, "active_frame", lambda: (4242, 0x40000001))
    monkeypatch.setattr(tree, "is_focused", lambda handle: True)
    monkeypatch.setattr(linux_input, "set_text_via_editable", lambda h, t: True)
    monkeypatch.setattr(linux_input, "focus_via_component", lambda h: True)
    sent = []
    monkeypatch.setattr(remote_input, "press_keysym", lambda ks: sent.append(ks) or True)

    assert live.commit_value(99, "0.2", live_window=0x40000001) is True
    assert sent == [remote_input.XK_RETURN]


def test_the_live_window_on_wayland_is_the_targets_front_frame(monkeypatch):
    from ghostdriver.backends.linux import tree, winapi

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(tree, "enumerate_process", lambda pid: [])
    monkeypatch.setattr(tree, "active_frame", lambda: (4242, 0x40000001))
    assert winapi.resolve_live_window(4242) == 0x40000001
    assert winapi.resolve_live_window(5555) == 0


def test_a_withheld_element_is_verified_by_confirmation_not_by_its_empty_read():
    """Found by W11 in the VM: a GTK3 entry withheld by class (D#34b) reads
    back "", so set_value reported a commit that visibly landed as "no
    effect". It is now confirmed by a yes/no, which discloses nothing."""
    from ghostdriver.tools.set_value import element_shows

    assert element_shows(lambda: "0.2", "0.2", lambda: False) is True
    assert element_shows(lambda: "", "0.2", lambda: True) is True
    assert element_shows(lambda: "", "0.2", lambda: None) is False  # no answer is no match
    assert element_shows(lambda: "0.1", "0.2", lambda: True) is False  # a real read wins
    assert element_shows(lambda: "", "", lambda: False) is True


def test_a_caller_that_injects_every_step_never_asks_the_desktop(monkeypatch):
    """Windows CI has no Xlib, and asking the session type with no session
    environment probes X. A fully injected commit must not ask at all."""
    live = _live()
    from ghostdriver.backends.linux import session_type

    def no_desktop(*a, **k):
        raise AssertionError("asked the desktop")
    monkeypatch.setattr(session_type, "display_server", no_desktop)
    assert live.commit_value(
        99, "0.2", live_window=1, active=lambda: 1, cursor=lambda: (0, 0),
        write=lambda h, t: True, focus=lambda h: True, enter=lambda: True) is True
