"""A Flatpak's a11y proxy pid is mapped to its application through /proc
(G#20), on a fake /proc and runtime directory shaped like the one measured
in the `ghostdriver-wayland` VM with `org.gnome.Calculator` (G#15).

Gated to Linux: the fake tree uses symlinks for `/proc/<pid>/fd`.
"""

import json
import os

import pytest

from tests.conftest import on_linux

pytestmark = on_linux

PROXY, CHILD, APP, HELPER = 12008, 12011, 12012, 12020
SOCKET = "a11y-bus-proxy-M1INZ3"


PROXY_EXE = "/usr/bin/xdg-dbus-proxy"


def _tree(tmp_path, *, bound=SOCKET, proxy_comm="xdg-dbus-proxy",
          proxy_exe=PROXY_EXE, listen_dir=None):
    proc, runtime = tmp_path / "proc", tmp_path / "run"
    listen_dir = listen_dir or f"{runtime}/.dbus-proxy"
    (proc / str(PROXY) / "fd").mkdir(parents=True)
    (proc / str(PROXY) / "comm").write_text(proxy_comm + "\n")
    os.symlink(proxy_exe, proc / str(PROXY) / "exe")
    os.symlink("socket:[4242]", proc / str(PROXY) / "fd" / "5")
    os.symlink("/dev/null", proc / str(PROXY) / "fd" / "0")
    (proc / "net").mkdir()
    (proc / "net" / "unix").write_text(
        "Num RefCount Protocol Flags Type St Inode Path\n"
        f"0000: 00000002 00000000 00010000 0001 01 4242 {listen_dir}/{SOCKET}\n"
        "0000: 00000002 00000000 00010000 0001 01 4243 /run/user/1000/.dbus-proxy/other\n")
    for pid, kids in ((CHILD, f"{APP}"), (APP, f"{HELPER}"), (HELPER, "")):
        (proc / str(pid) / "task" / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "task" / str(pid) / "children").write_text(kids)
    (proc / str(CHILD) / "mountinfo").write_text(
        f"612 600 0:44 /.dbus-proxy/{bound} /run/flatpak/at-spi-bus rw - tmpfs tmpfs rw\n"
        "613 600 0:44 /.dbus-proxy/session-bus-proxy-X /run/flatpak/bus rw - tmpfs tmpfs rw\n")
    # The socket file, and the sandbox's view of it: one inode, as measured
    # (dev=62 ino=282 on both sides in the VM).
    (runtime / ".dbus-proxy").mkdir(parents=True)
    (runtime / ".dbus-proxy" / SOCKET).write_text("")
    (proc / str(CHILD) / "root" / "run" / "flatpak").mkdir(parents=True)
    os.link(runtime / ".dbus-proxy" / SOCKET,
            proc / str(CHILD) / "root" / "run" / "flatpak" / "at-spi-bus")
    instance = runtime / ".flatpak" / "516748618"
    instance.mkdir(parents=True)
    (instance / "info").write_text("[Application]\nname=org.gnome.Calculator\n"
                                   "runtime=runtime/org.gnome.Platform/x86_64/51\n")
    (instance / "bwrapinfo.json").write_text(json.dumps({"child-pid": CHILD}))
    (runtime / ".flatpak" / "516748618-private").mkdir()
    (runtime / ".flatpak" / "org.gnome.Calculator").mkdir()
    return str(proc), str(runtime)


def _identify(proc, runtime):
    from ghostdriver.backends.linux import sandbox

    return sandbox.identify(PROXY, proc=proc, runtime=runtime,
                            proxy_binaries=(PROXY_EXE,))


def test_the_proxy_maps_to_its_application_and_real_processes(tmp_path):
    from ghostdriver.backends.linux import sandbox

    proc, runtime = _tree(tmp_path)
    found = _identify(proc, runtime)
    assert found == sandbox.Sandbox(app_id="org.gnome.Calculator",
                                    instance="516748618", real_pids=(APP, HELPER))


def test_a_pid_that_is_not_a_proxy_is_not_a_sandbox(tmp_path):
    proc, runtime = _tree(tmp_path, proxy_comm="gnome-calculator",
                          proxy_exe="/app/bin/gnome-calculator")
    assert _identify(proc, runtime) is None


@pytest.mark.parametrize("bound", ["a11y-bus-proxy-OTHER1"])
def test_a_proxy_no_instance_binds_is_not_guessed(tmp_path, bound):
    """Another instance's socket is not this proxy's: None, not the nearest
    instance (D33)."""
    proc, runtime = _tree(tmp_path, bound=bound)
    assert _identify(proc, runtime) is None


def test_no_runtime_directory_is_no_sandbox(tmp_path):
    proc, _ = _tree(tmp_path)
    assert _identify(proc, str(tmp_path / "absent")) is None


def test_a_process_that_only_calls_itself_xdg_dbus_proxy_is_not_one(tmp_path):
    """`comm` is the process's own choice (PR_SET_NAME); the image is not.
    A same-user process renaming itself must not borrow an approved app's
    identity (security review of G#20)."""
    proc, runtime = _tree(tmp_path, proxy_exe="/home/someone/fake-proxy")
    assert _identify(proc, runtime) is None


def test_a_socket_with_the_same_name_elsewhere_is_not_the_instances(tmp_path):
    """Matched on the full path under the runtime directory, which only one
    process can be bound to, not on the basename, which anyone can copy."""
    proc, runtime = _tree(tmp_path, listen_dir="/tmp")
    assert _identify(proc, runtime) is None


def test_a_socket_rebound_at_the_same_path_is_not_the_instances(tmp_path):
    """A same-user process that unlinks the instance's socket and binds its
    own at that path makes a new inode. The sandbox still has the old one
    mounted, so the two are not the same file (security review of G#20)."""
    proc, runtime = _tree(tmp_path)
    socket = tmp_path / "run" / ".dbus-proxy" / SOCKET
    socket.unlink()
    socket.write_text("")  # a new file at the same path
    assert _identify(proc, runtime) is None


def test_a_listening_path_with_whitespace_is_not_matched(tmp_path):
    """`/proc/net/unix` separates fields with spaces; a path containing one
    could be read as something else. Such a path is never matched."""
    from ghostdriver.backends.linux import sandbox

    proc, _ = _tree(tmp_path)
    (tmp_path / "proc" / "net" / "unix").write_text(
        "Num RefCount Protocol Flags Type St Inode Path\n"
        "0000: 00000002 00000000 00010000 0001 01 4242 /run/x y/a11y-bus-proxy-M1INZ3\n")
    assert sandbox._listening(PROXY, proc) == set()
