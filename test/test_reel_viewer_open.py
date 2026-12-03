from types import SimpleNamespace

from InstaAddict.core import views


class _View:
    def __init__(self, exists):
        self._exists = exists

    def exists(self, *_a, **_k):
        return self._exists


def _viewer(monkeypatch, container=False, sidebar_heart=False):
    monkeypatch.setattr(
        views, "ResourceID", views.resources("com.instagram.android"), raising=False
    )

    def find(**kw):
        if "descriptionMatches" in kw:  # find_reels_like_button
            return _View(sidebar_heart)
        return _View(container)

    obj = views.OpenedPostView.__new__(views.OpenedPostView)
    obj.device = SimpleNamespace(find=find)
    return obj


def test_open_when_container_present(monkeypatch):
    assert _viewer(monkeypatch, container=True)._is_reel_viewer_open() is True


def test_open_when_only_sidebar_heart_present(monkeypatch):
    assert _viewer(monkeypatch, sidebar_heart=True)._is_reel_viewer_open() is True


def test_closed_when_neither_present(monkeypatch):
    assert not _viewer(monkeypatch)._is_reel_viewer_open()
