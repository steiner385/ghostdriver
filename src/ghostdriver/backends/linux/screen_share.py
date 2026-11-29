"""Capture on the person's own GNOME Wayland desktop, through the ScreenCast
portal, when the session was attached with `screen_share` (G#9).

Measured on dobby (GNOME 50.1, issue 9), with the operator present:

* `org.gnome.Shell.Screenshot` and `org.gnome.Shell.Introspect` answer
  AccessDenied to any caller not on GNOME's allowlist. Without Introspect
  there is no mutter window id, so Mutter's own `RecordWindow` can record
  only the focused window, which is the person's.
* The portal, asked for one WINDOW source with `persist_mode=2`, shows the
  person a picker. The stream is that window alone, top-left on a
  transparent buffer the size of the monitor. The `restore_token` it returns
  makes the next capture of the *same* window silent (Start in 0.04s). A
  restarted target is a new window, and the picker comes back.
* Trimmed at a 99% alpha threshold, the frame is exactly the AT-SPI frame's
  size (520x572 both), which is how a pick is checked: the person chooses
  the window, not this code, so the choice is verified before it is trusted.

Each capture opens a portal session and closes it after one frame, so the
sharing indicator is up for about a tenth of a second, not for the session.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from typing import Any

from .. import UnsupportedPlatform
from . import session_type
from .reading import CaptureError

#: How long a capture that may ask waits for the person to pick. The picker
#: is theirs to answer; this only bounds how long a tool call blocks.
PICK_TIMEOUT_S = 120.0
#: How long a silent capture waits for the portal. A restored window answered
#: in 0.04s; a token that no longer restores puts the picker up instead,
#: which a silent capture must not leave on the person's screen.
SILENT_TIMEOUT_S = 2.0
#: How long to wait for a frame with the window drawn in it.
FRAME_TIMEOUT_S = 5.0
#: Alpha above which a pixel is the window's, not its shadow's (measured).
OPAQUE_THRESHOLD = "99%"

_PORTAL = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_CAST = "org.freedesktop.portal.ScreenCast"
_WINDOW = 2
_PERSIST_UNTIL_REVOKED = 2
_CURSOR_HIDDEN = 1

#: The restore token for each frame handle a person has picked. A handle
#: names one window of one process (tree paths start at the pid), so a
#: restarted target has no token and is asked about again, as measured.
_TOKENS: dict[int, str] = {}
_LOCK = threading.Lock()


class NotPickedYet(UnsupportedPlatform):
    """A silent capture of a window the person has not picked. Only the
    capture tool may put the picker up; a read that wanted pixels reports
    it could not look, rather than an answer from no picture."""


def unavailable() -> str | None:
    """Why `screen_share` cannot work here, or None when it can."""
    if session_type.display_server() != "wayland":
        return ("this desktop is not a Wayland session; capture works here "
                "without asking anyone")
    if shutil.which("convert") is None:
        return "ImageMagick's convert is not installed"
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        if Gst.ElementFactory.find("pipewiresrc") is None:
            return "GStreamer's pipewiresrc is not installed (gstreamer1.0-pipewire)"
        types = _portal().get_cached_property("AvailableSourceTypes")
    except Exception as exc:  # every cause is the same answer
        return f"the ScreenCast portal cannot be reached: {exc}"
    if types is None or not types.unpack() & _WINDOW:
        return "the ScreenCast portal on this desktop cannot share a single window"
    return None


def window_png(handle: int, *, ask: bool) -> tuple[bytes, int, int]:
    """The window holding `handle`, as PNG bytes with its size.

    `ask` is whether the picker may be put up for a window not picked yet.
    """
    from . import tree

    frame = tree.frame_handle_of(handle)
    if frame is None:
        raise CaptureError("this handle is not in a window the tree knows")
    want = tree.frame_size(frame)
    with _LOCK:
        token = _TOKENS.get(frame)
    if token is None and not ask:
        raise NotPickedYet(
            "the person has not picked this window for screen_share yet; a "
            "capture call puts the picker up, and later reads use it (G#9)")
    png, token_out = _cast(token, timeout=PICK_TIMEOUT_S if token is None else SILENT_TIMEOUT_S)
    png, width, height = _opaque(png)
    if (width, height) != want:
        with _LOCK:
            _TOKENS.pop(frame, None)
        raise CaptureError(
            f"the window shared is {width}x{height}, and the target's window "
            f"is {want[0]}x{want[1]}: the person picked another window, or "
            "the target was resized since. Nothing was kept; capture again "
            "and pick the target's window.")
    if token_out:
        with _LOCK:
            _TOKENS[frame] = token_out
    return png, width, height


def _opaque(png: bytes) -> tuple[bytes, int, int]:
    """`png` cropped to its opaque pixels: the window without its shadow.

    A frame with no transparent margin at all -- a maximized window -- is
    the window entire: the alpha mask is then constant, and trimming a
    constant image gives 0x0.
    """
    opaque, full_width, full_height = _convert(
        ["png:-", "-format", "%[opaque] %w %h", "info:-"], png).decode().split()
    if opaque == "true":
        return png, int(full_width), int(full_height)
    box = _convert(["png:-", "-alpha", "extract", "-threshold", OPAQUE_THRESHOLD,
                    "-format", "%@", "info:-"], png).decode().strip()
    try:
        size, _, _ = box.partition("+")
        width, height = (int(v) for v in size.split("x"))
    except ValueError as exc:
        raise CaptureError(f"the shared frame has no opaque window in it ({box!r})") from exc
    return _convert(["png:-", "-crop", box, "+repage", "png:-"], png), width, height


def _convert(args: list[str], data: bytes) -> bytes:
    try:
        done = subprocess.run(["convert", *args], input=data, capture_output=True,
                              timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CaptureError(f"the capture command failed: {exc}") from exc
    if done.returncode != 0 or not done.stdout:
        raise CaptureError("the shared frame could not be processed: "
                           + done.stderr.decode("utf-8", "replace").strip()[:300])
    return done.stdout


# --- the portal and the stream: live only, measured on dobby (issue 9) -------


def _portal() -> Any:
    from gi.repository import Gio

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return Gio.DBusProxy.new_sync(bus, 0, None, _PORTAL, _PORTAL_PATH, _CAST, None)


def _cast(token: str | None, *, timeout: float) -> tuple[bytes, str | None]:
    """One frame of one window through the portal, and the token that
    restores it. The session is closed before returning, whatever happened."""
    from gi.repository import GLib

    context = GLib.MainContext.new()
    context.push_thread_default()
    try:
        portal = _portal()
        requests = _Requests(portal, context)
        made = requests.call("CreateSession", lambda handle: GLib.Variant(
            "(a{sv})", ({**handle, "session_handle_token": GLib.Variant(
                "s", f"ghostdriver{os.getpid()}_{requests.serial()}")},)), 10.0)
        session = made["session_handle"]
        try:
            options = {"types": GLib.Variant("u", _WINDOW),
                       "multiple": GLib.Variant("b", False),
                       "cursor_mode": GLib.Variant("u", _CURSOR_HIDDEN),
                       "persist_mode": GLib.Variant("u", _PERSIST_UNTIL_REVOKED)}
            if token:
                options["restore_token"] = GLib.Variant("s", token)
            requests.call("SelectSources", lambda handle: GLib.Variant(
                "(oa{sv})", (session, {**options, **handle})), 10.0)
            started = requests.call("Start", lambda handle: GLib.Variant(
                "(osa{sv})", (session, "", handle)), timeout)
            streams = started.get("streams") or []
            if not streams:
                raise CaptureError("the portal shared no window")
            fd = _pipewire_fd(portal, session)
            return _one_frame(fd, streams[0][0]), started.get("restore_token")
        finally:
            portal.get_connection().call_sync(
                _PORTAL, session, "org.freedesktop.portal.Session", "Close",
                None, None, 0, -1, None)
    finally:
        context.pop_thread_default()


class _Requests:
    """Portal calls answer on a Request object's `Response` signal."""

    def __init__(self, portal: Any, context: Any) -> None:
        self._portal, self._context = portal, context
        self._bus = portal.get_connection()
        self._sender = self._bus.get_unique_name()[1:].replace(".", "_")
        self._n = 0

    def serial(self) -> int:
        self._n += 1
        return self._n

    def call(self, method: str, args: Any, timeout: float) -> dict:
        from gi.repository import GLib

        token = f"ghostdriver{os.getpid()}_{self.serial()}"
        path = f"{_PORTAL_PATH}/request/{self._sender}/{token}"
        answer: dict[str, Any] = {}

        def on_response(_c, _s, _p, _i, _n, params):
            answer["code"], answer["results"] = params.unpack()

        sub = self._bus.signal_subscribe(_PORTAL, "org.freedesktop.portal.Request",
                                         "Response", path, None, 0, on_response)
        try:
            self._portal.call_sync(
                method, args({"handle_token": GLib.Variant("s", token)}), 0, -1, None)
            deadline = time.monotonic() + timeout
            while "code" not in answer and time.monotonic() < deadline:
                if not self._context.iteration(False):
                    time.sleep(0.01)
        finally:
            self._bus.signal_unsubscribe(sub)
        if "code" not in answer:
            raise CaptureError(
                f"no answer from the portal's {method} within {timeout:.0f}s"
                + ("; the picker was left unanswered" if method == "Start" else ""))
        if answer["code"] == 1:
            raise CaptureError("the person declined to share the window")
        if answer["code"] != 0:
            raise CaptureError(f"the portal's {method} failed (code {answer['code']})")
        return answer["results"]


def _pipewire_fd(portal: Any, session: str) -> int:
    from gi.repository import GLib

    reply, fds = portal.call_with_unix_fd_list_sync(
        "OpenPipeWireRemote", GLib.Variant("(oa{sv})", (session, {})),
        0, -1, None, None)
    return fds.get(reply.unpack()[0])


def _one_frame(fd: int, node: int) -> bytes:
    """The first frame with the window in it, as PNG bytes.

    Not simply the first frame: measured on dobby, a fresh stream's first
    buffer can be the monitor-sized canvas with nothing drawn yet, alpha 0
    everywhere, and trimming that gave 0x0 for a window that was there.
    """
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    Gst.init(None)
    pipeline = Gst.parse_launch(
        f"pipewiresrc fd={fd} path={node} always-copy=true ! videoconvert ! "
        "video/x-raw,format=RGBA ! appsink name=sink sync=false max-buffers=1 drop=true")
    try:
        pipeline.set_state(Gst.State.PLAYING)
        sink = pipeline.get_by_name("sink")
        deadline = time.monotonic() + FRAME_TIMEOUT_S
        while time.monotonic() < deadline:
            sample = sink.emit("try-pull-sample", Gst.SECOND // 4)
            if sample is None:
                continue
            caps = sample.get_caps().get_structure(0)
            width, height = caps.get_value("width"), caps.get_value("height")
            buffer = sample.get_buffer()
            rgba = bytes(buffer.extract_dup(0, buffer.get_size()))
            if _drawn(rgba):
                return _png_of_rgba(rgba, width, height)
        raise CaptureError(
            f"the shared window sent no frame with anything drawn in it within "
            f"{FRAME_TIMEOUT_S:.0f}s")
    finally:
        pipeline.set_state(Gst.State.NULL)
        os.close(fd)


def _drawn(rgba: bytes) -> bool:
    """Whether any pixel of an RGBA buffer is not fully transparent."""
    alpha = rgba[3::4]
    return alpha != bytes(len(alpha))


def _png_of_rgba(rgba: bytes, width: int, height: int) -> bytes:
    return _convert(["-size", f"{width}x{height}", "-depth", "8", "rgba:-", "png:-"], rgba)
