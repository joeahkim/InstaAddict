import re
from types import SimpleNamespace

from InstaAddict.core import views

APP = "com.instagram.android:id/"

IDS = SimpleNamespace(
    PROFILE_HEADER_AVATAR_CONTAINER_TOP_LEFT_STUB=APP + "profile_avatar_stub",
    ROW_PROFILE_HEADER_IMAGEVIEW=APP + "row_profile_header_imageview",
    SERP_JOURNEY_HEADER_QUERY_TEXT=APP + "serp_journey_header_query_text",
    CHIPS_TAB_BAR_CONTAINER=APP + "chips_tab_bar_container",
    FIXED_TABBAR_TABS_CONTAINER=APP + "fixed_tabbar_tabs_container",
    IMAGE_BUTTON=APP + "image_button",
    IMAGE_PREVIEW=APP + "image_preview",
)


class _Obj:
    def __init__(self, present):
        self._present = present

    def exists(self, timeout=None):
        return self._present


class _FakeDevice:
    def __init__(self, ids):
        self.ids = list(ids)

    def find(self, **kwargs):
        pattern = kwargs.get("resourceIdMatches")
        present = bool(pattern) and any(re.search(pattern, i) for i in self.ids)
        return _Obj(present)

    def get_info(self):
        return {"displayWidth": 720, "displayHeight": 1462}

    def swipe_points(self, *args, **kwargs):
        pass


def _search_view(monkeypatch, present_ids):
    monkeypatch.setattr(views, "ResourceID", IDS, raising=False)
    sv = views.SearchView.__new__(views.SearchView)
    sv.device = _FakeDevice(present_ids)
    return sv


def test_tab_bar_overview_counts_as_serp(monkeypatch):
    sv = _search_view(
        monkeypatch,
        [IDS.FIXED_TABBAR_TABS_CONTAINER, APP + "row_search_user_container"],
    )
    assert sv._isOnSerpPage("blogger-followers") is True


def test_opened_profile_is_not_serp(monkeypatch):
    sv = _search_view(
        monkeypatch, [IDS.FIXED_TABBAR_TABS_CONTAINER, IDS.ROW_PROFILE_HEADER_IMAGEVIEW]
    )
    assert sv._isOnSerpPage("blogger-followers") is False


def test_tab_bar_alone_is_not_serp_for_hashtag_jobs(monkeypatch):
    sv = _search_view(monkeypatch, [IDS.FIXED_TABBAR_TABS_CONTAINER])
    assert sv._isOnSerpPage("hashtag-likers-top") is False
