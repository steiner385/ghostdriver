"""The VM fixture's self-test, as one JSON line (G#18).

What every test in `tests/test_wayland_vm_live.py` leans on: the session is
Wayland, AT-SPI reaches a native-Wayland GTK app, and input from `ydotool`
is real input (Alt+Tab moves the front). Run inside the VM's session, in its
own process, so the pytest process keeps its one accessibility bus.

Never imported.
"""

import json
import os
import subprocess
import sys
import time

ALT_TAB = ("56:1", "15:1", "15:0", "56:0")


def main() -> int:
    from ghostdriver.backends import current
    from ghostdriver.backends.linux import session_type, tree

    def fixture() -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-m", "tests.fixtureapp_gtk", "--quit-after", "60000"],
            env=dict(os.environ, GDK_BACKEND="wayland"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    first = fixture()
    time.sleep(3)
    second = fixture()
    time.sleep(5)
    try:
        report = {
            "display_server": session_type.display_server(),
            "enumerated": [bool(current().enumerate_process(p.pid))
                           for p in (first, second)],
        }
        front_before = tree.active_frame()
        subprocess.run(["ydotool", "key", *ALT_TAB], capture_output=True, check=False)
        time.sleep(1.5)
        front_after = tree.active_frame()
        pids = {first.pid, second.pid}
        report["front_before_is_a_fixture"] = bool(front_before and front_before[0] in pids)
        report["front_after_is_a_fixture"] = bool(front_after and front_after[0] in pids)
        report["alt_tab_moved_the_front"] = (
            front_before is not None and front_after is not None
            and front_before[0] != front_after[0])
        print(json.dumps(report), flush=True)
    finally:
        first.kill()
        second.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
