"""`attach(screen_share=True)`: the person's consent to capture through a
picker, given once per session (G#9).

On GNOME Wayland the only route to a picture of a window on the person's
own desktop is the ScreenCast portal. The first capture of each window
shows the person a picker, and later captures of it are silent (measured,
issue 9). The operator chose that this is opt-in and expressed at attach,
like `live` (D#111). These pin the neutral half: the gate at attach, what a
session says about it, and the level `Session.run` hands the backend.
Platform-neutral: the backend is stood in.
"""

from types import SimpleNamespace

import pytest

from ghostdriver.model.result import ErrorKind
from ghostdriver.session import SessionManager
from ghostdriver.tools import Toolbox


@pytest.fixture
def box():
    return Toolbox(SessionManager())


def _backend(monkeypatch, winapi):
    monkeypatch.setattr("ghostdriver.backends.current",
                        lambda: SimpleNamespace(winapi=winapi))


def test_not_asked_for_is_not_checked(box, monkeypatch):
    _backend(monkeypatch, SimpleNamespace())
    assert box._screen_share_or_error(False) == (False, None)


def test_a_backend_without_the_route_refuses_it(box, monkeypatch):
    """Windows and X11 capture without asking anyone, so the flag would
    authorise nothing there. Refused rather than accepted and ignored (D33)."""
    _backend(monkeypatch, SimpleNamespace())
    granted, error = box._screen_share_or_error(True)
    assert granted is False
    assert error["error"]["kind"] == ErrorKind.DENIED_BY_ENVIRONMENT.value


def test_a_route_that_is_unavailable_says_why(box, monkeypatch):
    _backend(monkeypatch, SimpleNamespace(
        screen_share_unavailable=lambda: "no ScreenCast portal on this bus"))
    granted, error = box._screen_share_or_error(True)
    assert granted is False
    assert "no ScreenCast portal" in error["error"]["message"]


def test_an_available_route_is_granted(box, monkeypatch):
    _backend(monkeypatch, SimpleNamespace(screen_share_unavailable=lambda: None))
    assert box._screen_share_or_error(True) == (True, None)


def _session(**kwargs):
    from ghostdriver.policy import ConsentSource, Grant, Tier
    from ghostdriver.session import Profile, Session

    grant = Grant(pid=1, allowed=True, source=next(iter(ConsentSource)))
    return Session(session_id="s", pid=1, tier=Tier.READ_ONLY,
                   profile=Profile.none(), grant=grant,
                   **kwargs)


def test_run_tells_the_backend_how_far_the_consent_goes():
    """Every call from a screen_share session may use a window already
    picked. Only a call that asks for it -- the capture tool -- may put
    the picker up."""
    from ghostdriver.backends import SCREEN_SHARE

    plain, shared = _session(), _session(screen_share=True)
    assert plain.run(SCREEN_SHARE.get) is None
    assert plain.run(SCREEN_SHARE.get, may_ask=True) is None
    assert shared.run(SCREEN_SHARE.get) == "silent"
    assert shared.run(SCREEN_SHARE.get, may_ask=True) == "ask"
    assert SCREEN_SHARE.get() is None


def test_the_level_travels_with_the_call_to_a_runner_thread():
    """A hidden desktop's runner moves the call to another thread. The
    level is set inside the call, so it goes with it."""
    import threading

    from ghostdriver.backends import SCREEN_SHARE

    def on_another_thread(fn):
        out = []
        worker = threading.Thread(target=lambda: out.append(fn()))
        worker.start()
        worker.join()
        return out[0]

    shared = _session(screen_share=True, runner=on_another_thread)
    assert shared.run(SCREEN_SHARE.get, may_ask=True) == "ask"


def test_the_summary_says_so():
    described = _session(screen_share=True).summary()
    assert "picker" in described["screen_share"]
    assert "screen_share" not in _session().summary()
