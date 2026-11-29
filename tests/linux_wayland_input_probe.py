"""W5 and W8, as one JSON line: what a GNOME Wayland desktop says about the
pointer and the front while synthetic input moves both (G#13, issue 13).

Run inside a GNOME Wayland session with `ydotoold` listening, as the
`ghostdriver-wayland` VM on thready provides (cairnea/infra#87):

    ~/gd-session python3 -m tests.linux_wayland_input_probe

It starts two GTK fixtures, one native on Wayland and one on Xwayland, then
moves the pointer and sends Alt+Tab through `ydotool`, sampling every channel
that might report either. Never imported; a separate process because it
drives the real input of the session it runs in.
"""

import json
import os
import subprocess
import sys
import threading
import time

MOVES = ((200, 0), (0, 150), (-200, 0), (0, -150))
ALT_TAB = ("56:1", "15:1", "15:0", "56:0")


def _fixture(backend: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "tests.fixtureapp_gtk", "--quit-after", "120000"],
        env=dict(os.environ, GDK_BACKEND=backend),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _drive(done: threading.Event) -> None:
    def ydotool(*args: str) -> None:
        subprocess.run(["ydotool", *args], capture_output=True, check=False)
    for _ in range(4):
        for dx, dy in MOVES:
            ydotool("mousemove", "-x", str(dx), "-y", str(dy))
            time.sleep(0.3)
        ydotool("key", *ALT_TAB)
        time.sleep(1.5)
    done.set()


def main() -> int:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    from Xlib import display as xdisplay

    from ghostdriver.backends.linux import tree

    fixtures = [_fixture("wayland"), _fixture("x11")]
    time.sleep(6)
    try:
        x = xdisplay.Display(os.environ["DISPLAY"])
        root = x.screen().root
        net_active = x.intern_atom("_NET_ACTIVE_WINDOW")
        counts = {"atspi_mouse": 0, "locator_signal": 0}

        def bump(key: str) -> None:
            counts[key] += 1

        listener = Atspi.EventListener.new(lambda _event: bump("atspi_mouse"))
        for kind in ("mouse:abs", "mouse:rel", "mouse:button"):
            listener.register(kind)
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.signal_subscribe(None, "org.freedesktop.a11y.PointerLocator",
                             "PointerPositionChanged", None, None, 0,
                             lambda *_a: bump("locator_signal"))
        try:
            bus.call_sync("org.freedesktop.a11y.Manager", "/org/freedesktop/a11y/Manager",
                          "org.freedesktop.a11y.PointerLocator", "QueryPointer",
                          None, None, 0, 2000, None)
            locator = "answered"
        except Exception as exc:
            locator = str(exc).split(":")[-1].strip()

        done = threading.Event()
        threading.Thread(target=_drive, args=(done,), daemon=True).start()
        samples = []
        context = GLib.MainContext.default()
        while not done.is_set():
            pointer = root.query_pointer()
            active = root.get_full_property(net_active, 0)
            samples.append({"xy": (pointer.root_x, pointer.root_y),
                            "x_active": active.value[0] if active else None,
                            "front": tree.active_frame()})
            until = time.monotonic() + 0.2
            while time.monotonic() < until:
                if not context.iteration(False):
                    time.sleep(0.01)

        names = {}
        for xid in {s["x_active"] for s in samples if s["x_active"]}:
            window = x.create_resource_object("window", xid)
            title = window.get_full_property(x.intern_atom("_NET_WM_NAME"), 0)
            names[hex(xid)] = title.value.decode() if title else None
        report = {
            "fixture_pids": {"wayland": fixtures[0].pid, "x11": fixtures[1].pid},
            "samples": len(samples),
            "x_pointer_positions": len({s["xy"] for s in samples}),
            "locator_query": locator, **counts,
            "front_vs_x_active": sorted({(str(s["front"]), hex(s["x_active"] or 0))
                                         for s in samples}),
            "x_active_names": names,
        }
        print(json.dumps(report), flush=True)
    finally:
        for fixture in fixtures:
            fixture.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
