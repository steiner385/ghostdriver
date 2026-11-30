"""An `expect` condition still works where the foreground cannot be read.

`expect` first tries a cheap corroboration: does a window of the target, of
the expected class, hold the front? On a Wayland desktop the foreground
cannot be read through X (D#215, G#13), and the backend refuses. That
refusal reached the caller as the action's result, so `set_value(...,
expect=...)` against Bambu Studio in the VM failed before it touched
anything. The corroboration is a shortcut: when the platform cannot answer
it, the condition is decided by resolving the locator, as it would be
anyway. Platform-neutral: the backend is stood in.
"""

from types import SimpleNamespace

from ghostdriver.backends import UnsupportedPlatform
from ghostdriver.session import SessionManager
from ghostdriver.tools import Toolbox


def _refusing_foreground():
    raise UnsupportedPlatform("this call reads the desktop through X11")


def test_an_unreadable_foreground_falls_back_to_resolving_the_locator(monkeypatch):
    box = Toolbox(SessionManager())
    monkeypatch.setattr("ghostdriver.backends.current", lambda: SimpleNamespace(
        winapi=SimpleNamespace(foreground_window=_refusing_foreground)))
    found = iter([[], [SimpleNamespace(handle=1)]])
    monkeypatch.setattr(box, "_resolve", lambda session, where, all_windows: next(found))
    session = SimpleNamespace(session_id="s", pid=1, run=lambda fn: fn())

    condition, described = box._expectation(session, {"locator": "class=frame"})

    assert "class=frame" in described
    assert condition.check() is True
