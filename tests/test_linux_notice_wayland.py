"""The operator notice on a Wayland desktop is a GNOME notification (G#11).

The X11 notice is an override-redirect window, and on Wayland its
connection is refused (D#215), so `await_human` put nothing on the
person's screen there. Measured on dobby (GNOME 50.1, issue 11):

* `org.freedesktop.Notifications` is the operator's own gnome-shell, and a
  notification never moved AT-SPI's active frame.
* A critical notification with a `later` action was seen as a popup. Two
  runs that also set `resident=true` were never seen.
* Clicking Later sent `ActionInvoked(id, "later")`, then
  `NotificationClosed(id, 2)`.

These pin what the notice does with the bus. Gated to Linux: the subject is
the Linux backend. The bus is stood in.
"""

import pytest

from tests.conftest import on_linux

pytestmark = on_linux


class _Bus:
    """Records Notify/CloseNotification; delivers signals on demand."""

    def __init__(self):
        self.calls = []
        self.handlers = []

    def notify(self, args):
        self.calls.append(("Notify", args))
        return 42

    def close(self, nid):
        self.calls.append(("CloseNotification", nid))

    def subscribe(self, handler):
        self.handlers.append(handler)

    def pump(self, seconds):
        import time
        time.sleep(seconds)

    def emit(self, name, *params):
        for handler in self.handlers:
            handler(name, params)


@pytest.fixture
def bus(monkeypatch):
    from ghostdriver.backends.linux import notice

    fake = _Bus()
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(notice, "_NotificationBus", lambda: fake)
    return fake


def _shown():
    from ghostdriver.backends.linux import notice

    shown = notice.OperatorNotice("Sign in to the vendor portal, please.")
    shown.show()
    return shown


def test_the_ask_is_a_critical_notification_with_later(bus):
    shown = _shown()
    try:
        assert shown.hwnd == 42
        (name, args), = bus.calls
        assert name == "Notify"
        assert args["summary"] == "ghostdriver is waiting for you"
        assert "Sign in to the vendor portal" in args["body"]
        assert args["actions"] == ["later", "Later"]
        assert args["urgency"] == 2
        assert args["expire_timeout"] == 0
        # Two runs with `resident` were never seen (issue 11).
        assert "resident" not in args
    finally:
        shown.close()


def test_later_defers_the_ask(bus):
    shown = _shown()
    try:
        bus.emit("ActionInvoked", 41, "later")  # someone else's notification
        assert not shown.deferred
        bus.emit("ActionInvoked", 42, "later")
        assert shown.deferred
    finally:
        shown.close()


def test_close_withdraws_it(bus):
    shown = _shown()
    shown.close()
    assert bus.calls[-1] == ("CloseNotification", 42)
    assert shown.hwnd == 0


def test_a_notification_that_cannot_be_posted_is_not_reported_shown(monkeypatch):
    """`await_human` reports `notice_shown` from `hwnd`; a bus that refuses
    must leave it 0 rather than claim a notice nobody sees."""
    from ghostdriver.backends.linux import notice

    def no_bus():
        raise RuntimeError("no notification daemon")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(notice, "_NotificationBus", no_bus)
    shown = notice.OperatorNotice("anything")
    shown.show()
    assert shown.hwnd == 0
    shown.close()
