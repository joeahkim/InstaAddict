"""Regression tests for the stale-uiautomator2 hierarchy fallbacks.

uiautomator2's selector RPC can go stale (openatx/uiautomator2#689): every
selector query reports not-found / raises UiObjectNotFoundError while
dump_hierarchy keeps returning the real view tree. These tests simulate that
state with fakes and assert the DeviceFacade.View fallbacks:

- exists(): a couple of isolated misses cost nothing (no dump); after the
  miss threshold (or inside an already-proven stale window) a dump-proven
  match returns True. A dump that finds nothing resets the streak.
- get_bounds(): falls back to bounds parsed from the dump node, and keeps
  the original exception in the final error.
- click(): taps the absolute coordinates only when a fresh dump still
  shows the node under them; otherwise re-raises.
- The dump matcher fails closed: selector keys it cannot evaluate
  faithfully (index, instance, unknown keys) never match, while the
  keys the codebase uses (textStartsWith, clickable, enabled,
  *Matches with full-string semantics) are honored.

Run: python -m pytest test/test_stale_uiautomator_fallback.py -q
"""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from InstaAddict.core.device_facade import DeviceFacade

# Minimal hierarchy around IG's tab bar (resource IDs as shipped in
# com.instagram.android 440.0.0.46.86; trimmed from a crash dump).
# tab_bar_shadow coexists with tab_bar in real dumps: only full-string
# regex matching may tell them apart.
HIERARCHY = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout"
        package="com.instagram.android" content-desc="" checkable="false"
        checked="false" clickable="false" enabled="true" focusable="false"
        focused="false" scrollable="false" long-clickable="false"
        password="false" selected="false" bounds="[0,0][1440,2960]">
    <node index="1" text="" resource-id="com.instagram.android:id/tab_bar"
          class="android.widget.LinearLayout" package="com.instagram.android"
          content-desc="" checkable="false" checked="false" clickable="false"
          enabled="true" focusable="false" focused="false" scrollable="false"
          long-clickable="false" password="false" selected="false"
          bounds="[0,2704][1440,2759]">
      <node index="2" text=""
            resource-id="com.instagram.android:id/tab_bar_shadow"
            class="android.widget.FrameLayout" package="com.instagram.android"
            content-desc="" checkable="false" checked="false" clickable="false"
            enabled="true" focusable="false" focused="false" scrollable="false"
            long-clickable="false" password="false" selected="false"
            bounds="[0,2680][1440,2704]"/>
      <node index="3" text=""
            resource-id="com.instagram.android:id/profile_tab"
            class="android.widget.FrameLayout" package="com.instagram.android"
            content-desc="Profile" checkable="false" checked="false"
            clickable="true" enabled="true" focusable="true" focused="false"
            scrollable="false" long-clickable="false" password="false"
            selected="false" bounds="[1152,2704][1440,2759]"/>
    </node>
    <node index="4" text="some_other_user's row"
          resource-id="com.instagram.android:id/row_search_user_username"
          class="android.widget.TextView" package="com.instagram.android"
          content-desc="" checkable="false" checked="false" clickable="false"
          enabled="true" focusable="false" focused="false" scrollable="false"
          long-clickable="false" password="false" selected="false"
          bounds="[0,100][1440,200]"/>
  </node>
</hierarchy>
"""

TAB_BAR_BOUNDS = {"left": 0, "top": 2704, "right": 1440, "bottom": 2759}


class StaleSelector:
    """Simulates the stale uiautomator2 selector: exists() is always False
    and info/click raise like UiObjectNotFoundError."""

    def __init__(self, **selector):
        self.selector = dict(selector) or {
            "resourceIdMatches": "(?i)(com.instagram.android:id/tab_bar)",
            "className": "android.widget.LinearLayout",
        }

    def exists(self, timeout=0):
        return False

    @property
    def count(self):
        return 0

    @property
    def info(self):
        raise RuntimeError("UiObjectNotFoundException (stale selector)")

    def click(self, *args, **kwargs):
        raise RuntimeError("UiObjectNotFoundException (stale selector)")


class FreshSelector(StaleSelector):
    """Healthy selector: the node is found through the normal RPC."""

    def __init__(self, info_raises=False, **selector):
        super().__init__(**selector)
        self._info_raises = info_raises

    def exists(self, timeout=0):
        return True

    @property
    def info(self):
        if self._info_raises:
            raise RuntimeError("UiObjectNotFoundException (stale selector)")
        return {"bounds": dict(TAB_BAR_BOUNDS)}

    def click(self, *args, **kwargs):
        if getattr(self, "_click_raises", False):
            raise RuntimeError("UiObjectNotFoundException (stale selector)")
        return True


class FakeDevice:
    def __init__(self, hierarchy=HIERARCHY):
        self.hierarchy = hierarchy
        self.dump_count = 0
        self.taps = []

    def dump_hierarchy(self):
        self.dump_count += 1
        return self.hierarchy

    def click(self, x, y):
        self.taps.append((x, y))


@pytest.fixture(autouse=True)
def _stable_view_helpers(monkeypatch):
    """Neutralize randomized timeout scaling / sleeps for determinism,
    scoped to each test via monkeypatch (no session-wide mutation)."""
    monkeypatch.setattr(
        DeviceFacade.View, "get_ui_timeout", staticmethod(lambda t: 0)
    )
    monkeypatch.setattr(DeviceFacade, "sleep_mode", staticmethod(lambda s: None))
    DeviceFacade.View._MISS_STREAK = 0
    DeviceFacade.View._STALE_UNTIL = 0.0
    yield
    DeviceFacade.View._MISS_STREAK = 0
    DeviceFacade.View._STALE_UNTIL = 0.0


def make_view(selector, device):
    return DeviceFacade.View(view=selector, device=device)


def test_healthy_engine_never_dumps():
    device = FakeDevice()
    view = make_view(FreshSelector(), device)
    assert view.exists() is True
    assert device.dump_count == 0
    assert DeviceFacade.View._MISS_STREAK == 0


def test_isolated_misses_do_not_dump():
    device = FakeDevice()
    view = make_view(StaleSelector(), device)
    # below the threshold: plain False, no hierarchy dump
    assert view.exists() is False
    assert view.exists() is False
    assert device.dump_count == 0


def test_stale_engine_falls_back_after_threshold():
    device = FakeDevice()
    view = make_view(StaleSelector(), device)
    assert view.exists() is False
    assert view.exists() is False
    # third consecutive miss: dump proves the node is there
    assert view.exists() is True
    assert device.dump_count == 1


def test_stale_window_skips_threshold():
    device = FakeDevice()
    view = make_view(StaleSelector(), device)
    # open a stale window manually (as a previous dump-proven hit would)
    DeviceFacade.View._STALE_UNTIL = time.monotonic() + 60.0
    assert view.exists() is True
    assert device.dump_count == 1


def test_dump_that_finds_nothing_resets_streak():
    device = FakeDevice(hierarchy=HIERARCHY.replace("tab_bar\"", "nope\""))
    view = make_view(
        StaleSelector(
            resourceIdMatches="(?i)(com.instagram.android:id/tab_bar)",
            className="android.widget.LinearLayout",
        ),
        device,
    )
    # 3 misses -> dump runs but finds nothing -> back to False, streak reset
    assert view.exists() is False
    assert view.exists() is False
    assert view.exists() is False
    assert device.dump_count == 1
    # next polling round must pay for a dump only after 3 more misses,
    # not on every single miss
    assert view.exists() is False
    assert view.exists() is False
    assert device.dump_count == 1


def test_textstartswith_other_users_row_does_not_match():
    device = FakeDevice()
    view = make_view(
        StaleSelector(
            resourceId="com.instagram.android:id/row_search_user_username",
            textStartsWith="target_user",
        ),
        device,
    )
    DeviceFacade.View._MISS_STREAK = 10  # force the fallback path
    assert view.exists() is False
    assert device.dump_count == 1  # dump was consulted and rejected


def test_clickable_true_rejects_non_clickable_node():
    device = FakeDevice()
    # tab_bar node exists but is clickable="false"
    view = make_view(
        StaleSelector(
            resourceId="com.instagram.android:id/tab_bar",
            clickable=True,
        ),
        device,
    )
    DeviceFacade.View._MISS_STREAK = 10
    assert view.exists() is False


def test_clickable_true_matches_clickable_node():
    device = FakeDevice()
    view = make_view(
        StaleSelector(
            resourceId="com.instagram.android:id/profile_tab",
            clickable=True,
            enabled="true",
        ),
        device,
    )
    DeviceFacade.View._MISS_STREAK = 10
    assert view.exists() is True


def test_instance_selector_never_falls_back():
    device = FakeDevice()
    view = make_view(
        StaleSelector(
            resourceId="com.instagram.android:id/tab_bar",
            instance=1,
        ),
        device,
    )
    DeviceFacade.View._MISS_STREAK = 10
    assert view.exists() is False
    assert device.dump_count == 1


def test_index_selector_never_falls_back():
    device = FakeDevice()
    view = make_view(
        StaleSelector(
            resourceIdMatches="(?i)(com.instagram.android:id/tab_bar)",
            index=-1,
        ),
        device,
    )
    DeviceFacade.View._MISS_STREAK = 10
    assert view.exists() is False


def test_matches_is_full_string_not_search():
    # uiautomator's *Matches anchors the regex: tab_bar must not match
    # tab_bar_shadow (partial-match semantics would accept it).
    device = FakeDevice()
    view = make_view(
        StaleSelector(
            resourceIdMatches="com.instagram.android:id/tab_bar",
        ),
        device,
    )
    node = view._matching_dump_node()
    assert node is not None
    assert node.get("resource-id") == "com.instagram.android:id/tab_bar"

    shadow_view = make_view(
        StaleSelector(
            resourceIdMatches="com.instagram.android:id/tab_bar_shadow",
        ),
        device,
    )
    shadow_node = shadow_view._matching_dump_node()
    assert shadow_node is not None
    assert shadow_node.get("resource-id").endswith("tab_bar_shadow")


def test_get_bounds_falls_back_to_dump():
    device = FakeDevice()
    view = make_view(StaleSelector(), device)
    assert view.get_bounds() == TAB_BAR_BOUNDS


def test_get_bounds_chains_original_error():
    device = FakeDevice(hierarchy="<hierarchy></hierarchy>")
    view = make_view(StaleSelector(), device)
    with pytest.raises(DeviceFacade.JsonRpcError) as excinfo:
        view.get_bounds()
    assert "UiObjectNotFound" in str(excinfo.value)
    assert "stale selector" in str(excinfo.value)  # original message kept
    assert excinfo.value.__cause__ is not None


def test_click_taps_coordinates_when_node_still_present():
    device = FakeDevice()
    view = make_view(StaleSelector(), device)
    view.click()
    assert len(device.taps) == 1
    x, y = device.taps[0]
    assert TAB_BAR_BOUNDS["left"] <= x <= TAB_BAR_BOUNDS["right"]
    assert TAB_BAR_BOUNDS["top"] <= y <= TAB_BAR_BOUNDS["bottom"]


def test_click_reraises_when_node_is_gone():
    # the element disappeared between bounds computation and the
    # selector click: the fresh dump must not find it, and the
    # original error must surface
    device = FakeDevice(hierarchy="<hierarchy></hierarchy>")
    view = make_view(FreshSelector(info_raises=True), device)
    with pytest.raises(DeviceFacade.JsonRpcError):
        view.click()


def test_click_reraises_when_node_moved_away():
    # node still in the dump but at other coordinates: the computed
    # tap point no longer lies inside its bounds -> re-raise
    device = FakeDevice()
    view = make_view(FreshSelector(), device)
    view.viewV2.selector = {
        "resourceId": "com.instagram.android:id/profile_tab",
        "clickable": True,
    }
    view.viewV2._click_raises = True
    with pytest.raises(DeviceFacade.JsonRpcError):
        view.click()
    assert device.taps == []
