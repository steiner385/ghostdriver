"""Which Flatpak application stands behind the pid AT-SPI reports (G#20).

AT-SPI reports a sandboxed application with the pid of its
`xdg-dbus-proxy` (D#101), so everything keyed by pid sees the proxy:
`psutil` names it, its command line is `xdg-dbus-proxy --args=N`, and its
executable is `/usr/bin/xdg-dbus-proxy`, which is the same for every
Flatpak. D#101 reached the real process through XRes, an X extension that a
native Wayland client never touches. G#15 measured a route through `/proc`
alone, which serves Wayland and X11 alike:

    the proxy's listening a11y socket  (/proc/<pid>/fd -> /proc/net/unix)
      == the file the instance binds to /run/flatpak/at-spi-bus
         (/proc/<child-pid>/mountinfo)
    -> the instance (/run/user/<uid>/.flatpak/<n>/: `info`, `bwrapinfo.json`)
    -> its application id, and the real processes under its child-pid

Every step is a read by the same user; nothing is spawned. A pid that is not
a proxy, or a proxy no instance claims, is answered None, never guessed.

Neither link trusts what a process says about itself (security review):
the proxy is known by the image it runs (`/proc/<pid>/exe`), not by `comm`,
which any process may set. Its socket is matched by its full path under
the runtime directory, not by a basename any process could copy elsewhere.
And the file at that path must be the very file the instance has mounted
(same device and inode, seen through `/proc/<child-pid>/root`): a process
that unlinked the instance's socket and bound its own at the same path made
a new inode, which the sandbox does not have.
"""

from __future__ import annotations

import configparser
import json
import os
import re
from dataclasses import dataclass

#: Where distributions install the proxy. A process whose image is not one
#: of these is not a Flatpak's a11y proxy, whatever it calls itself.
PROXY_BINARIES = ("/usr/bin/xdg-dbus-proxy", "/usr/libexec/xdg-dbus-proxy",
                  "/usr/lib/flatpak/xdg-dbus-proxy")
A11Y_MOUNT = "/run/flatpak/at-spi-bus"


@dataclass(frozen=True)
class Sandbox:
    """A Flatpak instance, as seen from its a11y proxy."""

    app_id: str
    instance: str
    #: The application's own processes: the instance's child-pid's
    #: descendants, which are what the person would call "the app".
    real_pids: tuple[int, ...]


def identify(pid: int, *, proc: str = "/proc", runtime: str | None = None,
             proxy_binaries: tuple[str, ...] = PROXY_BINARIES) -> Sandbox | None:
    """The Flatpak instance whose a11y proxy is `pid`, or None."""
    try:
        image = os.readlink(f"{proc}/{pid}/exe")
    except OSError:
        return None
    if image not in proxy_binaries:
        return None
    listening = _listening(pid, proc)
    if not listening:
        return None
    runtime = runtime or f"/run/user/{os.getuid()}"
    for instance, app_id, child in _instances(runtime):
        bound = _a11y_bind(child, proc)
        if bound is None:
            continue
        # The mount's root is relative to the runtime tmpfs it came from.
        path = os.path.normpath(f"{runtime}/{bound}")
        if path in listening and _same_file(path, f"{proc}/{child}/root{A11Y_MOUNT}"):
            return Sandbox(app_id=app_id, instance=instance,
                           real_pids=tuple(_descendants(child, proc)))
    return None


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def _same_file(a: str, b: str) -> bool:
    """Whether two paths name one file. Unreadable is not the same (fail
    closed)."""
    try:
        first, second = os.stat(a), os.stat(b)
    except OSError:
        return False
    return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


def _listening(pid: int, proc: str) -> set[str]:
    """The Unix socket paths `pid` holds open."""
    inodes = set()
    fd_dir = f"{proc}/{pid}/fd"
    try:
        fds = os.listdir(fd_dir)
    except OSError:
        return set()
    for fd in fds:
        try:
            found = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(f"{fd_dir}/{fd}"))
        except OSError:
            continue
        if found:
            inodes.add(found.group(1))
    paths = set()
    for line in _read(f"{proc}/net/unix").splitlines()[1:]:
        # The path is everything after the seventh field. A path with
        # whitespace in it is not one this module will match on.
        fields = line.split(None, 7)
        if len(fields) == 8 and fields[6] in inodes:
            path = fields[7].rstrip("\n")
            if not any(c.isspace() for c in path):
                paths.add(path)
    return paths


def _instances(runtime: str) -> list[tuple[str, str, int]]:
    """(instance, application id, child-pid) for each running instance."""
    root = f"{runtime}/.flatpak"
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = []
    for name in names:
        if not name.isdigit():
            continue
        info = configparser.ConfigParser(interpolation=None)
        try:
            info.read_string(_read(f"{root}/{name}/info"))
            app_id = info.get("Application", "name")
            child = int(json.loads(_read(f"{root}/{name}/bwrapinfo.json"))["child-pid"])
        except (configparser.Error, ValueError, KeyError, TypeError):
            continue
        out.append((name, app_id, child))
    return out


def _a11y_bind(child: int, proc: str) -> str | None:
    """The host-side file the instance sees as /run/flatpak/at-spi-bus."""
    for line in _read(f"{proc}/{child}/mountinfo").splitlines():
        fields = line.split()
        if len(fields) > 4 and fields[4] == A11Y_MOUNT:
            return fields[3]
    return None


def _descendants(pid: int, proc: str) -> list[int]:
    """Every process under `pid`, not including it, from each thread's
    `children` file (a child may have been forked by any thread)."""
    out: list[int] = []
    frontier = [pid]
    while frontier:
        parent = frontier.pop()
        try:
            tasks = os.listdir(f"{proc}/{parent}/task")
        except OSError:
            continue
        for task in tasks:
            for kid in _read(f"{proc}/{parent}/task/{task}/children").split():
                if kid.isdigit() and int(kid) not in out:
                    out.append(int(kid))
                    frontier.append(int(kid))
    return out
