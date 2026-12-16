from types import SimpleNamespace

from InstaAddict.core import views


class _View:
    def __init__(self, exists):
        self._exists = exists

    def exists(self, *_a, **_k):
        return self._exists


def _posts_view(monkeypatch, reels_open=True, back_closes=True):
    monkeypatch.setattr(
        views, "ResourceID", views.resources("com.instagram.android"), raising=False
    )
    state = {"open": reels_open, "backs": 0}

    def find(**kw):
        rid = kw.get("resourceIdMatches", "")
        is_marker = "clips_author_username" in rid or "clips_viewer" in rid or "clips_video" in rid
        return _View(state["open"] and is_marker)

    def back(modulable=True):
        state["backs"] += 1
        if back_closes:
            state["open"] = False

    obj = views.PostsViewList.__new__(views.PostsViewList)
    obj.device = SimpleNamespace(find=find, back=back)
    return obj, state


def test_leave_reels_viewer_presses_back_until_closed(monkeypatch):
    obj, state = _posts_view(monkeypatch, reels_open=True, back_closes=True)
    assert obj._leave_reels_viewer() is True
    assert state["backs"] == 1


def test_leave_reels_viewer_noop_when_not_in_reels(monkeypatch):
    obj, state = _posts_view(monkeypatch, reels_open=False)
    assert obj._leave_reels_viewer() is False
    assert state["backs"] == 0


def test_leave_reels_viewer_gives_up_after_three_backs(monkeypatch):
    obj, state = _posts_view(monkeypatch, reels_open=True, back_closes=False)
    assert obj._leave_reels_viewer() is False
    assert state["backs"] == 3
