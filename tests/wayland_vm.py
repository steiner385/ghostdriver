"""Run the Wayland live tests in the `ghostdriver-wayland` VM (G#18).

    python -m tests.wayland_vm                 # restore, sync, run the default set
    python -m tests.wayland_vm --reuse         # skip the restore (quick iteration)
    python -m tests.wayland_vm -- tests/test_wayland_vm_live.py -k live

The VM is an LXD virtual machine on thready (cairnea/infra
`hosts/thready/ghostdriver-vm`). It runs GNOME Shell 50.1 in an
auto-logged-in Wayland session, with `ydotoold` for synthetic input. The
desktop is nobody's, so the tests that take a desktop over
(`GHOSTDRIVER_LIVE_WAYLAND=1`) are safe to run there. They are not safe on a
person's desktop, which is why they skip everywhere else.

Each run:
1. restores the VM to its `clean` snapshot and waits for the session (about
   75s, measured), so every run starts from the same desktop;
2. copies this tree's `src`, `tests` and `pyproject.toml` to `~/ghostdriver`;
3. runs pytest inside the logged-in session (`~/gd-session`) with
   `GHOSTDRIVER_LIVE_WAYLAND=1`;
4. copies the log back, prints where, and exits with pytest's code.

Not a test module and never imported by one: it reaches another machine.
"""

from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

VM = os.environ.get("GHOSTDRIVER_WAYLAND_VM", "ghostdriver-wayland")
HOST = os.environ.get("GHOSTDRIVER_WAYLAND_VM_HOST", "thready")
USER = "ubuntu"
SNAPSHOT = "clean"
READY_TIMEOUT_S = 240
DEFAULT_TESTS = ["tests/test_linux_wayland_live.py", "tests/test_wayland_vm_live.py"]
ROOT = Path(__file__).resolve().parent.parent
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]


def _host(command: str, *, check: bool = True, timeout: float = 600) -> str:
    done = subprocess.run([*SSH, HOST, command], capture_output=True, text=True,
                          timeout=timeout, check=False)
    if check and done.returncode != 0:
        sys.exit(f"on {HOST}: `{command}` failed: {done.stderr.strip()[:400]}")
    return done.stdout


def _address() -> str:
    address = _host(f"lxc list {VM} -c4 -f csv").split(" ")[0].strip()
    if not address:
        sys.exit(f"{VM} on {HOST} has no IPv4 address; is it running?")
    return address


def _guest(address: str) -> list[str]:
    return [*SSH, "-o", "StrictHostKeyChecking=accept-new", "-J", HOST, f"{USER}@{address}"]


def _restore() -> None:
    started = time.monotonic()
    print(f"restoring {VM} to {SNAPSHOT!r}...", flush=True)
    _host(f"lxc restore {VM} {SNAPSHOT}")
    # Ready means: sshd answers, the GNOME session has published its
    # environment (gd-session reads it), and ydotoold is running.
    ready = 'echo "$XDG_SESSION_TYPE" "$WAYLAND_DISPLAY"; systemctl is-active ydotoold'
    while time.monotonic() - started < READY_TIMEOUT_S:
        try:
            address = _address()
            state = subprocess.run(
                [*_guest(address), f"~/gd-session sh -c '{ready}'"],
                capture_output=True, text=True, timeout=30, check=False).stdout.split()
        except subprocess.TimeoutExpired:
            state = []
        if state[:1] == ["wayland"] and state[-1:] == ["active"]:
            print(f"session ready after {time.monotonic() - started:.0f}s", flush=True)
            return
        time.sleep(3)
    sys.exit(f"{VM}'s Wayland session was not ready within {READY_TIMEOUT_S}s")


def _tree() -> bytes:
    """`src`, `tests` and `pyproject.toml`, as a tar.gz, without caches."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name in ("src", "tests", "pyproject.toml"):
            archive.add(ROOT / name, arcname=name,
                        filter=lambda info: None if "__pycache__" in info.name else info)
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--reuse", action="store_true",
                        help="skip restoring the clean snapshot")
    parser.add_argument("--log-dir", default=os.environ.get("TMPDIR", "/tmp"),
                        help="where to put the run's log (default: $TMPDIR)")
    parser.add_argument("pytest_args", nargs="*",
                        help="passed to pytest (default: the Wayland live tests)")
    args = parser.parse_args(argv)

    if not args.reuse:
        _restore()
    guest = _guest(_address())
    subprocess.run([*guest, "rm -rf ~/ghostdriver && mkdir -p ~/ghostdriver "
                    "&& tar xzf - -C ~/ghostdriver"], input=_tree(), check=True)
    selection = " ".join(args.pytest_args or DEFAULT_TESTS)
    remote = ("~/gd-session env GHOSTDRIVER_LIVE_WAYLAND=1 GHOSTDRIVER_WAYLAND_VM=inside "
              f"~/venv/bin/python -m pytest -p no:cacheprovider -rsfE {selection} 2>&1 "
              "| tee ~/wayland-vm-run.log; exit ${PIPESTATUS[0]}")
    done = subprocess.run([*guest, f"bash -c '{remote}'"], check=False)
    log = Path(args.log_dir) / f"wayland-vm-{time.strftime('%Y%m%d-%H%M%S')}.log"
    fetched = subprocess.run([*guest, "cat ~/wayland-vm-run.log"], capture_output=True,
                             check=False)
    log.write_bytes(fetched.stdout)
    print(f"\nlog: {log}\npytest exit code in {VM}: {done.returncode}", flush=True)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
