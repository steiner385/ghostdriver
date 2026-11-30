"""Live tests that run only in the `ghostdriver-wayland` VM (G#18).

`python -m tests.wayland_vm` restores the VM to a clean snapshot, copies this
tree in, and runs this module inside its GNOME Wayland session. Each test
here takes the desktop over and drives real input through `ydotool`, which is
why it skips anywhere else (`in_wayland_vm`).

Each test runs its work in a separate process (a `tests/linux_*_probe.py`),
the same reason as `tests/test_linux_wayland_live.py`: a process has one
accessibility bus for its whole life.

New Wayland measurements belong here as tests, not as scripts run once by
hand. A measurement written down this way is re-checked on every run.
"""

import json
import os
import subprocess
import sys

import pytest

from tests.conftest import in_wayland_vm, on_linux

pytestmark = [on_linux, in_wayland_vm, pytest.mark.slow]


def probe(module: str, timeout: float = 180) -> dict:
    """Run `tests.<module>` in its own process and return its JSON line."""
    done = subprocess.run(
        [sys.executable, "-m", f"tests.{module}"], capture_output=True, text=True,
        timeout=timeout, env=dict(os.environ, PYTHONPATH="src", GHOSTDRIVER_TRACE="0"))
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("{")), None)
    if line is None:
        pytest.fail(f"{module} printed no report (exit {done.returncode}):\n"
                    f"stdout: {done.stdout[-800:]}\nstderr: {done.stderr[-800:]}")
    return json.loads(line)


@pytest.fixture(scope="module")
def selftest() -> dict:
    return probe("linux_wayland_vm_probe")


def test_the_vm_session_is_wayland(selftest):
    assert selftest["display_server"] == "wayland"


def test_atspi_reaches_a_native_wayland_app(selftest):
    assert selftest["enumerated"] == [True, True]


def test_ydotool_input_is_real_input(selftest):
    """Alt+Tab from `ydotool` moved the front from one fixture to the other.
    Without this, every input-driven test here would be measuring nothing."""
    assert selftest["front_before_is_a_fixture"]
    assert selftest["front_after_is_a_fixture"]
    assert selftest["alt_tab_moved_the_front"]
