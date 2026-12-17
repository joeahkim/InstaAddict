from types import SimpleNamespace

import pytest

from InstaAddict.core import views

CLS = next(
    c for c in vars(views).values() if isinstance(c, type) and "open_video" in vars(c)
)


class _Video:
    def __init__(self):
        self.clicks = 0

    def click(self):
        self.clicks += 1


class _Device:
    def __init__(self):
        self.backs = 0

    def back(self):
        self.backs += 1


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(views, "sleep", lambda s: None, raising=False)
    monkeypatch.setattr(
        views.DeviceFacade, "sleep_mode", staticmethod(lambda *a, **k: None)
    )


def _view(in_feed_viewer, viewer_open_after_click):
    obj = CLS.__new__(CLS)
    obj.device = _Device()
    obj.video = _Video()
    state = {"open": False}
    obj._is_video_in_fullscreen = lambda: (in_feed_viewer, obj.video)

    def reel_viewer_open():
        return state["open"]

    obj._is_reel_viewer_open = reel_viewer_open
    original_click = obj.video.click

    def click():
        original_click()
        state["open"] = viewer_open_after_click

    obj.video.click = click
    return obj


def test_default_behaviour_unchanged_for_non_reels():
    obj = _view(in_feed_viewer=True, viewer_open_after_click=True)
    assert obj.open_video() is True
    assert obj.video.clicks == 0


def test_reel_in_feed_viewer_opens_reel_viewer():
    obj = _view(in_feed_viewer=True, viewer_open_after_click=True)
    assert obj.open_video(prefer_reel_viewer=True) is True
    assert obj.video.clicks == 1
    assert obj._reel_viewer_stacked is True


def test_reel_viewer_not_opening_keeps_old_behaviour():
    obj = _view(in_feed_viewer=True, viewer_open_after_click=False)
    assert obj.open_video(prefer_reel_viewer=True) is True
    assert not getattr(obj, "_reel_viewer_stacked", False)


def test_close_presses_back_twice_when_feed_viewer_still_showing():
    obj = _view(in_feed_viewer=True, viewer_open_after_click=True)
    obj.open_video(prefer_reel_viewer=True)
    obj.close_video()
    assert obj.device.backs == 2


def test_close_presses_back_once_when_grid_is_showing():
    obj = _view(in_feed_viewer=True, viewer_open_after_click=True)
    obj.open_video(prefer_reel_viewer=True)
    obj._is_video_in_fullscreen = lambda: (False, None)
    obj.close_video()
    assert obj.device.backs == 1
