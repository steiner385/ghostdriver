"""A real keystroke on a GNOME Wayland desktop, through Mutter (G#16).

Measured in the `ghostdriver-wayland` VM (issue 16):
`org.gnome.Mutter.RemoteDesktop` answers a plain session-bus client, with no
portal dialog, unlike `Shell.Screenshot`, `Introspect` and `PointerLocator`.
`NotifyKeyboardKeysym` typed into the focused GTK entry. While a session
runs, the shell's top bar shows "Stop Screen Sharing", which the person can
see and press.

Used only by live actuation (D#111), which already requires the operator's
consent at attach and the target's window in front. One session per
keystroke, stopped at once, so the indicator is up for an instant.
"""

from __future__ import annotations

_NAME = "org.gnome.Mutter.RemoteDesktop"
_PATH = "/org/gnome/Mutter/RemoteDesktop"
_TIMEOUT_MS = 5000

#: X keysyms, which is what `NotifyKeyboardKeysym` takes.
XK_RETURN = 0xFF0D


def press_keysym(keysym: int) -> bool:
    """Press and release `keysym` in the focused window. True when Mutter
    accepted both; False when the session could not be had."""
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    try:
        session = bus.call_sync(_NAME, _PATH, _NAME, "CreateSession", None, None,
                                0, _TIMEOUT_MS, None).unpack()[0]
    except Exception:
        return False
    try:
        bus.call_sync(_NAME, session, f"{_NAME}.Session", "Start", None, None,
                      0, _TIMEOUT_MS, None)
        for pressed in (True, False):
            bus.call_sync(_NAME, session, f"{_NAME}.Session", "NotifyKeyboardKeysym",
                          GLib.Variant("(ub)", (keysym, pressed)), None, 0,
                          _TIMEOUT_MS, None)
        return True
    except Exception:
        return False
    finally:
        try:
            bus.call_sync(_NAME, session, f"{_NAME}.Session", "Stop", None, None,
                          0, _TIMEOUT_MS, None)
        except Exception:
            pass
