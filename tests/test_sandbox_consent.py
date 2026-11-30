"""A Flatpak target is consented to as itself, not as its D-Bus proxy (G#20).

AT-SPI reports a Flatpak by its `xdg-dbus-proxy` pid (D#101). Standing
consent is keyed by executable, and the proxy's executable is the same for
every Flatpak, so an operator who declared the image they were shown
approved or restricted every sandboxed application at once. Where the
backend can name the application behind the proxy, the image is
`flatpak:<app-id>`.

Platform-neutral: the backend's hook is stood in.
"""

import json
import os
from types import SimpleNamespace

import pytest

from ghostdriver.consent import StandingApprovals, sandbox_of

PROXY = os.getpid()  # any live pid; the hook decides what it is
CALCULATOR = {"app_id": "org.gnome.Calculator", "real_pids": [PROXY]}


@pytest.fixture
def sandboxed(monkeypatch):
    def install(answer):
        winapi = SimpleNamespace(sandbox_identity=lambda pid: answer if pid == PROXY else None)
        monkeypatch.setattr("ghostdriver.backends.current",
                            lambda: SimpleNamespace(winapi=winapi))
    return install


def test_a_sandboxed_target_is_named_by_its_application(sandboxed):
    sandboxed(CALCULATOR)
    assert StandingApprovals.executable(PROXY) == "flatpak:org.gnome.Calculator"


def test_any_other_target_is_its_executable(sandboxed):
    import psutil

    sandboxed(None)
    assert StandingApprovals.executable(PROXY) == psutil.Process(PROXY).exe()


def test_a_backend_without_the_hook_changes_nothing(monkeypatch):
    """Windows has no Flatpaks and no hook: the pid is taken as itself."""
    monkeypatch.setattr("ghostdriver.backends.current",
                        lambda: SimpleNamespace(winapi=SimpleNamespace()))
    assert sandbox_of(PROXY) is None


def _declared(tmp_path, document):
    path = tmp_path / "standing-consent.json"
    path.write_text(json.dumps(document))
    return StandingApprovals.load(path)


def test_an_application_id_can_be_declared(sandboxed, tmp_path):
    sandboxed(CALCULATOR)
    standing = _declared(tmp_path, {"allow": ["flatpak:org.gnome.Calculator"]})
    grant = standing.decide(PROXY)
    assert grant is not None and grant.allowed


def test_declaring_the_proxy_no_longer_approves_every_flatpak(sandboxed, tmp_path):
    """The over-broad declaration fails closed: the target is asked about."""
    sandboxed(CALCULATOR)
    standing = _declared(tmp_path, {"allow": ["/usr/bin/xdg-dbus-proxy"]})
    assert standing.decide(PROXY) is None


def test_the_consent_question_names_the_real_application(sandboxed):
    from ghostdriver.session import SessionManager
    from ghostdriver.tools import Toolbox

    sandboxed(CALCULATOR)
    name, command_line = Toolbox(SessionManager())._real_process(
        PROXY, "xdg-dbus-proxy", ["xdg-dbus-proxy", "--args=74"])
    assert name == "org.gnome.Calculator"
    assert command_line != ["xdg-dbus-proxy", "--args=74"]
