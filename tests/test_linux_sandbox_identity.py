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


def _tree(tmp_path, *, bound=SOCKET, proxy_comm="xdg-dbus-proxy"):
    proc, runtime = tmp_path / "proc", tmp_path / "run"
    (proc / str(PROXY) / "fd").mkdir(parents=True)
    (proc / str(PROXY) / "comm").write_text(proxy_comm + "\n")
    os.symlink("socket:[4242]", proc / str(PROXY) / "fd" / "5")
    os.symlink("/dev/null", proc / str(PROXY) / "fd" / "0")
    (proc / "net").mkdir()
    (proc / "net" / "unix").write_text(
        "Num RefCount Protocol Flags Type St Inode Path\n"
        f"0000: 00000002 00000000 00010000 0001 01 4242 /run/user/1000/.dbus-proxy/{SOCKET}\n"
        "0000: 00000002 00000000 00010000 0001 01 4243 /run/user/1000/.dbus-proxy/other\n")
    for pid, kids in ((CHILD, f"{APP}"), (APP, f"{HELPER}"), (HELPER, "")):
        (proc / str(pid) / "task" / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "task" / str(pid) / "children").write_text(kids)
    (proc / str(CHILD) / "mountinfo").write_text(
        f"612 600 0:44 /.dbus-proxy/{bound} /run/flatpak/at-spi-bus rw - tmpfs tmpfs rw\n"
        "613 600 0:44 /.dbus-proxy/session-bus-proxy-X /run/flatpak/bus rw - tmpfs tmpfs rw\n")
    instance = runtime / ".flatpak" / "516748618"
    instance.mkdir(parents=True)
    (instance / "info").write_text("[Application]\nname=org.gnome.Calculator\n"
                                   "runtime=runtime/org.gnome.Platform/x86_64/51\n")
    (instance / "bwrapinfo.json").write_text(json.dumps({"child-pid": CHILD}))
    (runtime / ".flatpak" / "516748618-private").mkdir()
    (runtime / ".flatpak" / "org.gnome.Calculator").mkdir()
    return str(proc), str(runtime)


def test_the_proxy_maps_to_its_application_and_real_processes(tmp_path):
    from ghostdriver.backends.linux import sandbox

    proc, runtime = _tree(tmp_path)
    found = sandbox.identify(PROXY, proc=proc, runtime=runtime)
    assert found == sandbox.Sandbox(app_id="org.gnome.Calculator",
                                    instance="516748618", real_pids=(APP, HELPER))


def test_a_pid_that_is_not_a_proxy_is_not_a_sandbox(tmp_path):
    from ghostdriver.backends.linux import sandbox

    proc, runtime = _tree(tmp_path, proxy_comm="gnome-calculator")
    assert sandbox.identify(PROXY, proc=proc, runtime=runtime) is None


@pytest.mark.parametrize("bound", ["a11y-bus-proxy-OTHER1"])
def test_a_proxy_no_instance_binds_is_not_guessed(tmp_path, bound):
    """Another instance's socket is not this proxy's: None, not the nearest
    instance (D33)."""
    from ghostdriver.backends.linux import sandbox

    proc, runtime = _tree(tmp_path, bound=bound)
    assert sandbox.identify(PROXY, proc=proc, runtime=runtime) is None


def test_no_runtime_directory_is_no_sandbox(tmp_path):
    from ghostdriver.backends.linux import sandbox

    proc, _ = _tree(tmp_path)
    assert sandbox.identify(PROXY, proc=proc, runtime=str(tmp_path / "absent")) is None
