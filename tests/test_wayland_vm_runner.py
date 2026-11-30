"""The VM runner's local half (G#18), without reaching the VM.

`tests/wayland_vm.py` ships this tree to the `ghostdriver-wayland` VM and runs
the live Wayland tests there. These pin what it ships and what it runs, with
every remote call stood in. Platform-neutral.
"""

import io
import tarfile

from tests import wayland_vm


def test_the_tree_shipped_is_src_tests_and_pyproject_without_caches():
    with tarfile.open(fileobj=io.BytesIO(wayland_vm._tree()), mode="r:gz") as archive:
        names = archive.getnames()
    assert "pyproject.toml" in names
    assert "src/ghostdriver/__init__.py" in names
    assert "tests/test_wayland_vm_live.py" in names
    assert not [n for n in names if "__pycache__" in n]


def test_a_run_restores_unless_told_to_reuse_and_runs_the_live_set(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(wayland_vm, "_restore", lambda: calls.append("restore"))
    monkeypatch.setattr(wayland_vm, "_address", lambda: "10.0.0.2")

    class Done:
        returncode = 0
        stdout = b"log"

    def run(argv, **kwargs):
        calls.append(argv[-1])
        return Done()
    monkeypatch.setattr(wayland_vm.subprocess, "run", run)

    assert wayland_vm.main(["--log-dir", str(tmp_path)]) == 0
    assert calls[0] == "restore"
    command = next(c for c in calls if "pytest" in c)
    assert "GHOSTDRIVER_LIVE_WAYLAND=1" in command
    assert "GHOSTDRIVER_WAYLAND_VM=inside" in command
    for path in wayland_vm.DEFAULT_TESTS:
        assert path in command

    calls.clear()
    wayland_vm.main(["--reuse", "--log-dir", str(tmp_path), "tests/test_x.py"])
    assert "restore" not in calls
    assert "tests/test_x.py" in next(c for c in calls if "pytest" in c)
