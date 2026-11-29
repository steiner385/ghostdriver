"""W9, as one JSON line: which Flatpak instance and application stand behind
the pid AT-SPI reports for a sandboxed app, without XRes (G#15, issue 15).

D#101 found that AT-SPI reports a sandboxed app's pid as its
`xdg-dbus-proxy`'s, and mapped windows to the real pid through XRes, an X
extension that a Wayland desktop does not offer for native clients. This
follows a route through `/proc` alone:

    proxy pid -> the a11y socket it listens on (/proc/<pid>/fd, /proc/net/unix)
              -> the instance whose sandbox binds that socket to
                 /run/flatpak/at-spi-bus (/proc/<child-pid>/mountinfo)
              -> the instance's application and its real pid

Run inside a session with `org.gnome.Calculator` installed from Flathub, as
the `ghostdriver-wayland` VM on thready has it (cairnea/infra#87):

    ~/gd-session python3 -m tests.linux_flatpak_identity_probe

Never imported.
"""

import json
import os
import re
import subprocess
import sys
import time

APP = "org.gnome.Calculator"


def _listening_paths(pid: int) -> set[str]:
    inodes = set()
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            found = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}"))
        except OSError:
            continue
        if found:
            inodes.add(found.group(1))
    paths = set()
    with open("/proc/net/unix") as table:
        next(table)
        for line in table:
            fields = line.split()
            if len(fields) >= 8 and fields[6] in inodes:
                paths.add(fields[7])
    return paths


def _bound_a11y_socket(child_pid: int) -> str | None:
    """The host-side file the instance sees as /run/flatpak/at-spi-bus."""
    with open(f"/proc/{child_pid}/mountinfo") as mounts:
        for line in mounts:
            fields = line.split()
            if fields[4] == "/run/flatpak/at-spi-bus":
                return fields[3]
    return None


def main() -> int:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    launched = subprocess.Popen(["flatpak", "run", APP],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(8)
    try:
        desktop = Atspi.get_desktop(0)
        a11y_pids = {}
        for index in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(index)
            if app is not None and "calculator" in (app.get_name() or ""):
                a11y_pids[app.get_name()] = app.get_process_id()
        instances = []
        listing = subprocess.run(
            ["flatpak", "ps", "--columns=instance,child-pid,application"],
            capture_output=True, text=True, check=False).stdout
        for line in listing.splitlines():
            instance, child, application = line.split("\t")
            instances.append({"instance": instance, "child_pid": int(child),
                              "application": application,
                              "a11y_socket": _bound_a11y_socket(int(child))})
        report = {"a11y_pids": a11y_pids, "instances": instances, "mapped": {}}
        for name, pid in a11y_pids.items():
            with open(f"/proc/{pid}/comm") as comm:
                report.setdefault("a11y_pid_comm", {})[name] = comm.read().strip()
            listens = _listening_paths(pid)
            for entry in instances:
                bound = entry["a11y_socket"]
                if bound and any(path.endswith(bound) for path in listens):
                    with open(f"/proc/{entry['child_pid']}/task/{entry['child_pid']}/children") as kids:
                        real = [int(k) for k in kids.read().split()]
                    report["mapped"][name] = {"instance": entry["instance"],
                                              "application": entry["application"],
                                              "real_pids": real}
        print(json.dumps(report), flush=True)
    finally:
        subprocess.run(["flatpak", "kill", APP], capture_output=True, check=False)
        launched.wait(timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
