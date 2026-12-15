import logging
import re
import string
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from enum import Enum, auto
from inspect import stack
from math import isfinite
from os import getcwd, listdir
from random import randint, uniform
from re import search
from subprocess import PIPE, run
from time import sleep
from typing import Optional

import uiautomator2

from InstaAddict.core.utils import random_sleep

logger = logging.getLogger(__name__)

args = None


def load_config(config):
    global args
    args = config.args


def _timeout_scale() -> float:
    """--timeout-scale as a positive finite float; 1.0 when unset or invalid."""
    try:
        scale = float(args.timeout_scale) if args is not None else 1.0
    except (AttributeError, TypeError, ValueError):
        return 1.0
    if not isfinite(scale) or scale <= 0:
        return 1.0
    return scale


def create_device(device_id, app_id):
    try:
        return DeviceFacade(device_id, app_id)
    except ImportError as e:
        logger.error(str(e))
        return None


def get_device_info(device):
    info = device.get_info()
    logger.debug(f"Phone Name: {info['productName']}, SDK Version: {info['sdkInt']}")
    if int(info["sdkInt"]) < 19:
        logger.warning("Only Android 4.4+ (SDK 19+) devices are supported!")
    logger.debug(f"Screen dimension: {info['displayWidth']}x{info['displayHeight']}")
    logger.debug(
        f"Screen resolution: {info['displaySizeDpX']}x{info['displaySizeDpY']}"
    )
    logger.debug(f"Device ID: {device.deviceV2.serial}")


class Timeout(Enum):
    ZERO = auto()
    TINY = auto()
    SHORT = auto()
    MEDIUM = auto()
    LONG = auto()


class SleepTime(Enum):
    ZERO = auto()
    TINY = auto()
    SHORT = auto()
    DEFAULT = auto()


class Location(Enum):
    CUSTOM = auto()
    WHOLE = auto()
    CENTER = auto()
    BOTTOM = auto()
    RIGHT = auto()
    LEFT = auto()
    BOTTOMRIGHT = auto()
    LEFTEDGE = auto()
    RIGHTEDGE = auto()
    TOPLEFT = auto()


class Direction(Enum):
    UP = auto()
    DOWN = auto()
    RIGHT = auto()
    LEFT = auto()


class Mode(Enum):
    TYPE = auto()
    PASTE = auto()


class DeviceFacade:
    IG_OPEN_CHECK_TTL = 30.0
    # How long to wait between foreground-app re-checks after a not-open
    # reading, and how many times to re-check, so a transient window-manager
    # misread during a fullscreen transition (stories/reels) does not kill
    # the session. A real crash/close persists across all re-checks.
    APP_OPEN_RECHECK_DELAY = 1.0
    APP_OPEN_RECHECK_ATTEMPTS = 3

    def __init__(self, device_id, app_id):
        self.device_id = device_id
        self.app_id = app_id
        self._last_ig_open_check = float("-inf")
        self._last_ig_open_result = False
        try:
            if device_id is None or "." not in device_id:
                self.deviceV2 = uiautomator2.connect(
                    "" if device_id is None else device_id
                )
            else:
                self.deviceV2 = uiautomator2.connect_adb_wifi(f"{device_id}")
            # Instagram never reaches the idle state, so uiautomator's idle wait
            # stalls every find(). Only drop it when the user opted into faster
            # waits with --timeout-scale != 1; the default stays unchanged.
            if _timeout_scale() != 1.0:
                self.deviceV2.jsonrpc.setConfigurator(
                    {"waitForIdleTimeout": 0, "waitForSelectorTimeout": 0}
                )
        except ImportError:
            raise ImportError("Please install uiautomator2: pip3 install uiautomator2")

    def _ig_open_check_ttl(self) -> float:
        try:
            scale = float(args.timeout_scale) if args is not None else 1.0
        except (AttributeError, TypeError, ValueError):
            scale = 1.0
        if not isfinite(scale) or scale <= 0:
            scale = 1.0
        return self.IG_OPEN_CHECK_TTL / scale

    def _get_current_app(self):
        try:
            return self.deviceV2.app_current()["package"]
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)

    def _ig_is_opened(self) -> bool:
        # app_current() can take several seconds on some devices: its fast
        # mCurrentFocus regex no longer matches and it falls back to a slow
        # `dumpsys activity top` call. find() runs this check on every UI
        # lookup, so cache the result for a short time. A closed/crashed
        # app is still detected within the TTL, without paying the heavy
        # call on each selector.
        now = time.monotonic()
        if (
            not self._last_ig_open_result
            or now - self._last_ig_open_check >= self._ig_open_check_ttl()
        ):
            self._last_ig_open_result = self._get_current_app() == self.app_id
            self._last_ig_open_check = now
        return self._last_ig_open_result

    def check_if_ig_is_opened(func):
        def wrapper(self, **kwargs):
            avoid_lst = ["choose_cloned_app", "check_if_crash_popup_is_there"]
            caller = stack()[1].function
            # The first reading can also fail while the uiautomator stub is
            # restarting; treat that as not-open so it enters the re-check
            # loop below instead of escaping as an unhandled JsonRpcError.
            try:
                ig_opened = self._ig_is_opened()
            except DeviceFacade.JsonRpcError:
                ig_opened = False
            if not ig_opened and caller not in avoid_lst:
                # app_current() can transiently report a different package
                # while a fullscreen view (stories/reels viewer) is settling,
                # and it can briefly fail (JsonRpcError) while the uiautomator
                # stub is restarting itself. Re-check a few times and only treat
                # it as a crash when Instagram is still not in the foreground
                # after the last attempt.
                current_app = None
                for attempt in range(DeviceFacade.APP_OPEN_RECHECK_ATTEMPTS):
                    sleep(DeviceFacade.APP_OPEN_RECHECK_DELAY)
                    try:
                        current_app = self._get_current_app()
                    except DeviceFacade.JsonRpcError:
                        continue
                    if current_app == self.app_id:
                        logger.debug(
                            "Foreground re-check recovered after a transient"
                            f" flip on attempt {attempt + 1}; Instagram is still open."
                        )
                        self._last_ig_open_result = True
                        self._last_ig_open_check = time.monotonic()
                        break
                else:
                    logger.debug(
                        f"Foreground app is '{current_app}', expected '{self.app_id}' "
                        f"after {DeviceFacade.APP_OPEN_RECHECK_ATTEMPTS} re-checks."
                    )
                    self._last_ig_open_check = float("-inf")
                    raise DeviceFacade.AppHasCrashed(
                        "App has crashed / has been closed!"
                    )
            return func(self, **kwargs)

        return wrapper

    @check_if_ig_is_opened
    def find(
        self,
        index=None,
        **kwargs,
    ):
        try:
            view = self.deviceV2(**kwargs)
            if index is not None and view.count > 1:
                view = self.deviceV2(**kwargs)[index]
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)
        return DeviceFacade.View(view=view, device=self.deviceV2)

    def back(self, modulable: bool = True):
        logger.debug("Press back button.")
        self.deviceV2.press("back")
        random_sleep(modulable=modulable)

    def start_screenrecord(self, output="debug_0000.mp4", fps=20):
        import imageio

        def _run_MOD(self):
            from collections import deque
            from time import sleep

            import numpy as np

            try:
                frames = deque(maxlen=self._fps * 30)
                if hasattr(self._d, "path2url"):
                    pipelines = [
                        self._pipe_limit,
                        self._pipe_convert,
                        self._pipe_resize,
                    ]
                    _iter = self._iter_minicap()
                    for p in pipelines:
                        _iter = p(_iter)
                    for im in _iter:
                        frames.append(im)
                else:
                    interval = 1 / max(self._fps, 1)
                    while not self._stop_event.is_set():
                        frames.append(np.asarray(self._d.screenshot()))
                        sleep(interval)

                if self.crash:
                    with imageio.get_writer(self._filename, fps=self._fps) as wr:
                        for frame in frames:
                            wr.append_data(frame)
            except Exception as e:
                logger.warning(f"Screen recording failed: {e}")
            finally:
                self._done_event.set()

        def stop_MOD(self, crash=True):
            """
            stop record and finish write video
            Returns:
                bool: whether video is recorded.
            """
            if self._running:
                self.crash = crash
                self._stop_event.set()
                ret = self._done_event.wait(30.0)

                # reset
                self._stop_event.clear()
                self._done_event.clear()
                self._running = False
                return ret

        from uiautomator2 import screenrecord as _sr

        _sr.Screenrecord._run = _run_MOD
        _sr.Screenrecord.stop = stop_MOD
        mp4_files = [f for f in listdir(getcwd()) if f.endswith(".mp4")]
        if mp4_files:
            last_mp4 = mp4_files[-1]
            debug_number = "{0:0=4d}".format(int(last_mp4[-8:-4]) + 1)
            output = f"debug_{debug_number}.mp4"
        self.deviceV2.screenrecord(output, fps)
        logger.warning("Screen recording has been started.")

    def stop_screenrecord(self, crash=True):
        if self.deviceV2.screenrecord.stop(crash=crash):
            logger.warning("Screen recorder has been stopped successfully!")

    def screenshot(self, path=None):
        if path is None:
            return self.deviceV2.screenshot()
        else:
            self.deviceV2.screenshot(path)

    def dump_hierarchy(self, path):
        xml_dump = self.deviceV2.dump_hierarchy()
        with open(path, "w", encoding="utf-8") as outfile:
            outfile.write(xml_dump)

    def press_power(self):
        self.deviceV2.press("power")
        sleep(2)

    def is_screen_locked(self):
        data = run(
            f"adb -s {self.deviceV2.serial} shell dumpsys window",
            encoding="utf-8",
            stdout=PIPE,
            stderr=PIPE,
            shell=True,
        )
        if data != "":
            flag = search("mDreamingLockscreen=(true|false)", data.stdout)
            return flag is not None and flag.group(1) == "true"
        else:
            logger.debug(
                f"'adb -s {self.deviceV2.serial} shell dumpsys window' returns nothing!"
            )
            return None

    def _is_keyboard_show(self):
        data = run(
            f"adb -s {self.deviceV2.serial} shell dumpsys input_method",
            encoding="utf-8",
            stdout=PIPE,
            stderr=PIPE,
            shell=True,
        )
        if data != "":
            flag = search("mInputShown=(true|false)", data.stdout)
            return flag.group(1) == "true"
        else:
            logger.debug(
                f"'adb -s {self.deviceV2.serial} shell dumpsys input_method' returns nothing!"
            )
            return None

    def is_alive(self):
        try:
            self.deviceV2.info
            return True
        except Exception:
            return False

    def wake_up(self):
        """Make sure agent is alive or bring it back up before starting."""
        if self.deviceV2 is not None:
            attempts = 0
            while not self.is_alive() and attempts < 5:
                self.get_info()
                attempts += 1

    def unlock(self):
        self.swipe(Direction.UP, 0.8)
        sleep(2)
        logger.debug(f"Screen locked: {self.is_screen_locked()}")
        if self.is_screen_locked():
            self.swipe(Direction.RIGHT, 0.8)
            sleep(2)
            logger.debug(f"Screen locked: {self.is_screen_locked()}")

    def screen_off(self):
        self.deviceV2.screen_off()

    def get_orientation(self):
        try:
            return self.deviceV2._get_orientation()
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)

    def window_size(self):
        """return (width, height)"""
        try:
            self.deviceV2.window_size()
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)

    def swipe(self, direction: Direction, scale=0.5):
        """Swipe finger in the `direction`.
        Scale is the sliding distance. Default to 50% of the screen width
        """
        swipe_dir = ""
        if direction == Direction.UP:
            swipe_dir = "up"
        elif direction == Direction.RIGHT:
            swipe_dir = "right"
        elif direction == Direction.LEFT:
            swipe_dir = "left"
        elif direction == Direction.DOWN:
            swipe_dir = "down"

        logger.debug(f"Swipe {swipe_dir}, scale={scale}")

        try:
            self.deviceV2.swipe_ext(swipe_dir, scale=scale)
            DeviceFacade.sleep_mode(SleepTime.TINY)
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)

    def swipe_points(self, sx, sy, ex, ey, random_x=True, random_y=True):
        if random_x:
            sx = int(sx * uniform(0.85, 1.15))
            ex = int(ex * uniform(0.85, 1.15))
        if random_y:
            ey = int(ey * uniform(0.98, 1.02))
        sy = int(sy)
        try:
            logger.debug(f"Swipe from: ({sx},{sy}) to ({ex},{ey}).")
            self.deviceV2.swipe_points([[sx, sy], [ex, ey]], uniform(0.2, 0.5))
            DeviceFacade.sleep_mode(SleepTime.TINY)
        except Exception as e:
            raise DeviceFacade.JsonRpcError(e)

    def get_info(self):
        import time

        last_exc = None
        for attempt in range(5):
            try:
                return self.deviceV2.info
            except Exception as e:
                last_exc = e
                time.sleep(1)
        raise DeviceFacade.JsonRpcError(last_exc)

    @staticmethod
    def sleep_mode(mode):
        mode = SleepTime.DEFAULT if mode is None else mode
        if mode == SleepTime.DEFAULT:
            random_sleep()
        elif mode == SleepTime.TINY:
            random_sleep(0, 1)
        elif mode == SleepTime.SHORT:
            random_sleep(1, 2)
        elif mode == SleepTime.ZERO:
            pass

    class View:
        deviceV2 = None  # uiautomator2
        viewV2 = None  # uiautomator2
        # Stale-selector-engine detection (openatx/uiautomator2#689):
        # when the selector RPC misses repeatedly but dump_hierarchy still
        # sees nodes, exists() falls back to matching the dumped hierarchy.
        # The streak/window is engine health shared by all views, not
        # per-element state, hence class-level.
        _MISS_STREAK = 0
        _STALE_UNTIL = 0.0  # time.monotonic() deadline of proven-stale window
        _STALE_MISS_THRESHOLD = 3
        _STALE_WINDOW = 2.0

        def __init__(self, view, device):
            self.viewV2 = view
            self.deviceV2 = device

        def __iter__(self):
            children = []
            try:
                iterator = self.viewV2.__iter__()
                while True:
                    try:
                        item = next(iterator)
                    except StopIteration:
                        break
                    children.append(DeviceFacade.View(view=item, device=self.deviceV2))
                return iter(children)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def ui_info(self):
            try:
                return self.viewV2.info
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def get_desc(self):
            try:
                return self.viewV2.info["contentDescription"]
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def child(self, *args, **kwargs):
            try:
                view = self.viewV2.child(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def sibling(self, *args, **kwargs):
            try:
                view = self.viewV2.sibling(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def left(self, *args, **kwargs):
            try:
                view = self.viewV2.left(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def right(self, *args, **kwargs):
            try:
                view = self.viewV2.right(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def up(self, *args, **kwargs):
            try:
                view = self.viewV2.up(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def down(self, *args, **kwargs):
            try:
                view = self.viewV2.down(*args, **kwargs)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)
            return DeviceFacade.View(view=view, device=self.deviceV2)

        def click_gone(self, maxretry=3, interval=1.0):
            try:
                self.viewV2.click_gone(maxretry, interval)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def click(self, mode=None, sleep=None, coord=None, crash_report_if_fails=True):
            if coord is None:
                coord = []
            mode = Location.WHOLE if mode is None else mode
            if mode == Location.WHOLE:
                x_offset = uniform(0.15, 0.85)
                y_offset = uniform(0.15, 0.85)

            elif mode == Location.LEFT:
                x_offset = uniform(0.15, 0.4)
                y_offset = uniform(0.15, 0.85)

            elif mode == Location.LEFTEDGE:
                x_offset = uniform(0.1, 0.2)
                y_offset = uniform(0.40, 0.60)

            elif mode == Location.CENTER:
                x_offset = uniform(0.4, 0.6)
                y_offset = uniform(0.15, 0.85)

            elif mode == Location.RIGHT:
                x_offset = uniform(0.6, 0.85)
                y_offset = uniform(0.15, 0.85)

            elif mode == Location.RIGHTEDGE:
                x_offset = uniform(0.8, 0.9)
                y_offset = uniform(0.40, 0.60)

            elif mode == Location.BOTTOMRIGHT:
                x_offset = uniform(0.8, 0.9)
                y_offset = uniform(0.8, 0.9)

            elif mode == Location.TOPLEFT:
                x_offset = uniform(0.05, 0.15)
                y_offset = uniform(0.05, 0.25)
            elif mode == Location.CUSTOM:
                try:
                    logger.debug(f"Single click ({coord[0]},{coord[1]})")
                    self.deviceV2.click(coord[0], coord[1])
                    DeviceFacade.sleep_mode(sleep)
                    return
                except Exception as e:
                    if crash_report_if_fails:
                        raise DeviceFacade.JsonRpcError(e)
                    else:
                        logger.debug("Trying to press an object that is already gone.")

            else:
                x_offset = 0.5
                y_offset = 0.5

            try:
                visible_bounds = self.get_bounds()
                x_abs = int(
                    visible_bounds["left"]
                    + (visible_bounds["right"] - visible_bounds["left"]) * x_offset
                )
                y_abs = int(
                    visible_bounds["top"]
                    + (visible_bounds["bottom"] - visible_bounds["top"]) * y_offset
                )

                logger.debug(
                    f"Single click in ({x_abs},{y_abs}). Surface: ({visible_bounds['left']}-{visible_bounds['right']},{visible_bounds['top']}-{visible_bounds['bottom']})"
                )
                try:
                    self.viewV2.click(
                        self.get_ui_timeout(Timeout.LONG),
                        offset=(x_offset, y_offset),
                    )
                except Exception as selector_error:
                    # selector engine lost the node (stale cache):
                    # re-dump and tap the coordinates only if the
                    # node is still there under them
                    node = self._matching_dump_node()
                    bounds = self._node_bounds(node) if node is not None else None
                    if bounds is None or not (
                        bounds["left"] <= x_abs <= bounds["right"]
                        and bounds["top"] <= y_abs <= bounds["bottom"]
                    ):
                        raise selector_error
                    logger.debug(
                        "Click via selector failed; tapping coordinates from hierarchy dump."
                    )
                    self.deviceV2.click(x_abs, y_abs)
                    DeviceFacade.sleep_mode(sleep)

            except Exception as e:
                if crash_report_if_fails:
                    raise DeviceFacade.JsonRpcError(e)
                else:
                    logger.debug("Trying to press an object that is already gone.")

        def click_retry(self, mode=None, sleep=None, coord=None, maxretry=2):
            """return True if successfully open the element, else False"""
            if coord is None:
                coord = []
            self.click(mode, sleep, coord)

            while maxretry > 0:
                # we wait a little more before try again
                random_sleep(2, 4, modulable=False)
                if not self.exists():
                    return True
                logger.debug("UI element didn't open. Trying again.")
                self.click(mode, sleep, coord)
                maxretry -= 1
            if not self.exists():
                return True
            logger.warning("Failed to open the UI element!")
            return False

        def double_click(self, padding=0.3, obj_over=0):
            """Double click randomly in the selected view using padding
            padding: % of how far from the borders we want the double
                    click to happen.
            """
            visible_bounds = self.get_bounds()
            horizontal_len = visible_bounds["right"] - visible_bounds["left"]
            vertical_len = visible_bounds["bottom"] - max(
                visible_bounds["top"], obj_over
            )
            horizontal_padding = int(padding * horizontal_len)
            vertical_padding = int(padding * vertical_len)
            random_x = int(
                uniform(
                    visible_bounds["left"] + horizontal_padding,
                    visible_bounds["right"] - horizontal_padding,
                )
            )
            random_y = int(
                uniform(
                    visible_bounds["top"] + vertical_padding,
                    visible_bounds["bottom"] - vertical_padding,
                )
            )

            time_between_clicks = uniform(0.050, 0.140)

            try:
                logger.debug(
                    f"Double click in ({random_x},{random_y}) with t={int(time_between_clicks*1000)}ms. Surface: ({visible_bounds['left']}-{visible_bounds['right']},{visible_bounds['top']}-{visible_bounds['bottom']})."
                )
                self.deviceV2.double_click(
                    random_x, random_y, duration=time_between_clicks
                )
                DeviceFacade.sleep_mode(SleepTime.DEFAULT)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def scroll(self, direction):
            try:
                if direction == Direction.UP:
                    self.viewV2.scroll.toBeginning(max_swipes=1)
                else:
                    self.viewV2.scroll.toEnd(max_swipes=1)
            except DeviceFacade.JsonRpcError:
                raise
            except Exception as e:
                # uiautomator2's scroll requires the widget tree to expose
                # android:id/list; newer Instagram lists (e.g. the hashtag
                # likers sheet) don't, and the call fails with
                # UiObjectNotFoundError before moving at all. Fall back to a
                # plain full-screen swipe so the flow keeps advancing.
                logger.debug(
                    f"Selector scroll failed ({e.__class__.__name__}), "
                    "falling back to a full-screen swipe."
                )
                try:
                    self.deviceV2.swipe_ext(
                        "up" if direction == Direction.UP else "down",
                        scale=0.5,
                    )
                    DeviceFacade.sleep_mode(SleepTime.TINY)
                except Exception as swipe_error:
                    raise DeviceFacade.JsonRpcError(swipe_error)

        def fling(self, direction):
            try:
                if direction == Direction.UP:
                    self.viewV2.fling.toBeginning(max_swipes=5)
                else:
                    self.viewV2.fling.toEnd(max_swipes=5)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        # Selector keys this matcher can evaluate against a dump node.
        # Anything else (index, instance, ...) makes the matcher return
        # False: fail closed, never looser than the real selector.
        _DUMP_MATCHABLE_EXACT = {
            "resourceId": "resource-id",
            "text": "text",
            "description": "content-desc",
            "className": "class",
            "packageName": "package",
        }
        _DUMP_MATCHABLE_STARTSWITH = {
            "textStartsWith": "text",
            "descriptionStartsWith": "content-desc",
        }
        _DUMP_MATCHABLE_CONTAINS = {
            "textContains": "text",
            "descriptionContains": "content-desc",
        }
        # uiautomator's *Matches uses full-string matching (the on-device
        # UiSelector regex is anchored), not re.search semantics.
        _DUMP_MATCHABLE_MATCHES = {
            "resourceIdMatches": "resource-id",
            "textMatches": "text",
            "descriptionMatches": "content-desc",
            "classNameMatches": "class",
            "packageNameMatches": "package",
        }
        # Boolean node attributes; dump nodes carry them as "true"/"false".
        _DUMP_MATCHABLE_BOOL = {
            "checkable": "checkable",
            "checked": "checked",
            "clickable": "clickable",
            "longClickable": "long-clickable",
            "scrollable": "scrollable",
            "enabled": "enabled",
            "focusable": "focusable",
            "focused": "focused",
            "selected": "selected",
        }

        def _selector_matches_node(self, node) -> bool:
            """Match this view's selector against a hierarchy-dump node.

            Fails closed: any selector key that cannot be evaluated
            faithfully (index, instance, childOrSibling chains, unknown
            keys, invalid regex) makes the whole match False, so the
            fallback is never looser than the real selector engine.
            """
            selector = getattr(self.viewV2, "selector", None)
            if not isinstance(selector, dict):
                return False
            if selector.get("childOrSibling") or selector.get("childOrSiblingSelector"):
                # chained child/sibling lookups cannot be matched
                # reliably against a flat hierarchy dump
                return False
            for key in selector:
                if key in ("mask",):
                    continue
                if key not in (
                    set(self._DUMP_MATCHABLE_EXACT)
                    | set(self._DUMP_MATCHABLE_STARTSWITH)
                    | set(self._DUMP_MATCHABLE_CONTAINS)
                    | set(self._DUMP_MATCHABLE_MATCHES)
                    | set(self._DUMP_MATCHABLE_BOOL)
                ):
                    # e.g. index/instance: the Nth match cannot be
                    # resolved from a single flat dump
                    return False
            for field, node_attr in self._DUMP_MATCHABLE_EXACT.items():
                want = selector.get(field)
                if want is None:
                    continue
                if (node.get(node_attr) or "") != want:
                    return False
            for field, node_attr in self._DUMP_MATCHABLE_STARTSWITH.items():
                want = selector.get(field)
                if want is None:
                    continue
                if not (node.get(node_attr) or "").startswith(want):
                    return False
            for field, node_attr in self._DUMP_MATCHABLE_CONTAINS.items():
                want = selector.get(field)
                if want is None:
                    continue
                if want not in (node.get(node_attr) or ""):
                    return False
            for field, node_attr in self._DUMP_MATCHABLE_MATCHES.items():
                pattern = selector.get(field)
                if pattern is None:
                    continue
                got = node.get(node_attr) or ""
                try:
                    if not re.fullmatch(pattern, got):
                        return False
                except re.error:
                    return False
            for field, node_attr in self._DUMP_MATCHABLE_BOOL.items():
                want = selector.get(field)
                if want is None:
                    continue
                got = node.get(node_attr)
                if isinstance(want, str):
                    want = want.lower() == "true"
                if (got or "").lower() != ("true" if want else "false"):
                    return False
            return True

        def _dump_hierarchy_safe(self):
            try:
                return self.deviceV2.dump_hierarchy()
            except Exception:
                return None

        def _matching_dump_node(self):
            """First node matching this selector in a fresh hierarchy
            dump, or None. dump_hierarchy keeps working while the
            selector RPC returns false negatives (#689)."""
            xml_dump = self._dump_hierarchy_safe()
            if xml_dump is None:
                return None
            try:
                root = ET.fromstring(xml_dump)
            except ET.ParseError:
                return None
            for node in root.iter("node"):
                if self._selector_matches_node(node):
                    return node
            return None

        def _exists_via_hierarchy(self):
            return self._matching_dump_node() is not None

        def exists(self, ui_timeout=None, ignore_bug: bool = False):
            try:
                # Currently, the methods left, right, up and down from
                # uiautomator2 return None when a Selector does not exist.
                # All other selectors return an UiObject with exists() == False.
                # We will open a ticket to uiautomator2 to fix this inconsistency.
                if self.viewV2 is None:
                    return False
                exists: bool = self.viewV2.exists(self.get_ui_timeout(ui_timeout))
                if (
                    hasattr(self.viewV2, "count")
                    and not exists
                    and self.viewV2.count >= 1
                ):
                    logger.debug(
                        f"UIA2 BUG: exists() returned False, but there are {self.viewV2.count} element(s)!"
                    )
                    if ignore_bug:
                        return "BUG!"
                    # More info about that: https://github.com/openatx/uiautomator2/issues/689"
                    return False
                if exists:
                    DeviceFacade.View._MISS_STREAK = 0
                    return True
                DeviceFacade.View._MISS_STREAK += 1
                stale_window_active = time.monotonic() < DeviceFacade.View._STALE_UNTIL
                if (
                    DeviceFacade.View._MISS_STREAK
                    >= DeviceFacade.View._STALE_MISS_THRESHOLD
                    or stale_window_active
                ):
                    if self._exists_via_hierarchy():
                        DeviceFacade.View._STALE_UNTIL = (
                            time.monotonic() + DeviceFacade.View._STALE_WINDOW
                        )
                        logger.debug(
                            "Selector engine reported not-found but the hierarchy dump"
                            " contains a matching node; treating the view as present"
                            " (stale uiautomator selector cache)."
                        )
                        return True
                    # a dump that finds nothing is strong evidence the
                    # element is genuinely absent: reset the streak so
                    # polling loops don't pay for a dump on every miss
                    DeviceFacade.View._MISS_STREAK = 0
                return exists
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def count_items(self) -> int:
            try:
                return self.viewV2.count
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def wait(self, ui_timeout=Timeout.MEDIUM):
            try:
                return self.viewV2.wait(timeout=self.get_ui_timeout(ui_timeout))
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def wait_gone(self, ui_timeout=None):
            try:
                return self.viewV2.wait_gone(timeout=self.get_ui_timeout(ui_timeout))
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def is_above_this(self, obj2) -> Optional[bool]:
            obj1 = self.viewV2
            obj2 = obj2.viewV2
            try:
                if obj1.exists() and obj2.exists():
                    return obj1.info["bounds"]["top"] < obj2.info["bounds"]["top"]
                else:
                    return None
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def _node_bounds(self, node):
            m = re.match(
                r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", "")
            )
            if not m:
                return None
            left, top, right, bottom = (int(v) for v in m.groups())
            return {"left": left, "top": top, "right": right, "bottom": bottom}

        def _bounds_via_hierarchy(self):
            """Bounds of the first dump node matching this selector, or None."""
            xml_dump = self._dump_hierarchy_safe()
            if xml_dump is None:
                return None
            try:
                root = ET.fromstring(xml_dump)
            except ET.ParseError:
                return None
            for node in root.iter("node"):
                if self._selector_matches_node(node):
                    return self._node_bounds(node)
            return None

        def get_bounds(self) -> dict:
            try:
                return self.viewV2.info["bounds"]
            except Exception as e:
                bounds = self._bounds_via_hierarchy()
                if bounds is not None:
                    logger.debug(
                        "get_bounds: selector engine failed; using hierarchy dump bounds."
                    )
                    return bounds
                raise DeviceFacade.JsonRpcError(
                    f"UiObjectNotFound and no hierarchy fallback bounds: {e}"
                ) from e

        def get_height(self) -> int:
            bounds = self.get_bounds()
            return bounds["bottom"] - bounds["top"]

        def get_width(self):
            bounds = self.get_bounds()
            return bounds["right"] - bounds["left"]

        def get_property(self, prop: str):
            try:
                return self.viewV2.info[prop]
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def is_scrollable(self):
            try:
                if self.viewV2.exists():
                    return self.viewV2.info["scrollable"]
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        @staticmethod
        def get_ui_timeout(ui_timeout: Timeout) -> float:
            ui_timeout = Timeout.ZERO if ui_timeout is None else ui_timeout
            if ui_timeout == Timeout.ZERO:
                return 0
            elif ui_timeout == Timeout.TINY:
                base = uniform(0.1, 0.5)
            elif ui_timeout == Timeout.SHORT:
                base = uniform(1.0, 2.0)
            elif ui_timeout == Timeout.MEDIUM:
                base = uniform(3.0, 5.0)
            elif ui_timeout == Timeout.LONG:
                base = uniform(6.0, 8.0)
            else:
                base = uniform(3.0, 5.0)
            return max(0.1, base / _timeout_scale())

        def get_text(self, error=True, index=None):
            try:
                text = (
                    self.viewV2.info["text"]
                    if index is None
                    else self.viewV2[index].info["text"]
                )
                if text is not None:
                    return text
            except Exception as e:
                if error:
                    raise DeviceFacade.JsonRpcError(e)
                else:
                    return ""
            logger.debug("Object exists but doesn't contain any text.")
            return ""

        def get_selected(self) -> bool:
            try:
                if self.viewV2.exists():
                    info = self.viewV2.info
                    return info["selected"]
                logger.debug(
                    "Object has disappeared! Probably a short video that was already liked."
                )
                return True
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

        def set_text(self, text: str, mode: Mode = Mode.TYPE) -> None:
            punct_list = string.punctuation
            try:
                if mode == Mode.PASTE:
                    self.viewV2.set_text(text)
                else:
                    self.click(sleep=SleepTime.SHORT)
                    self.deviceV2.clear_text()
                    random_sleep(0.3, 1, modulable=False)
                    start = datetime.now()
                    sentences = text.splitlines()
                    for j, sentence in enumerate(sentences, start=1):
                        word_list = sentence.split()
                        n_words = len(word_list)
                        for n, word in enumerate(word_list, start=1):
                            i = 0
                            n_single_letters = randint(1, 3)
                            for char in word:
                                if i < n_single_letters:
                                    self.deviceV2.send_keys(char, clear=False)
                                    # random_sleep(0.01, 0.1, modulable=False, logging=False)
                                    i += 1
                                else:
                                    if word[-1] in punct_list:
                                        self.deviceV2.send_keys(word[i:-1], clear=False)
                                        # random_sleep(0.01, 0.1, modulable=False, logging=False)
                                        self.deviceV2.send_keys(word[-1], clear=False)
                                    else:
                                        self.deviceV2.send_keys(word[i:], clear=False)
                                    # random_sleep(0.01, 0.1, modulable=False, logging=False)
                                    break
                            if n < n_words:
                                self.deviceV2.send_keys(" ", clear=False)
                                # random_sleep(0.01, 0.1, modulable=False, logging=False)
                        if j < len(sentences):
                            self.deviceV2.send_keys("\n")

                    typed_text = self.viewV2.get_text()
                    if typed_text != text:
                        logger.warning(
                            "Failed to write to the text field. Trying the fallback method."
                        )
                        self.viewV2.set_text(text)
                    else:
                        logger.debug(
                            f"Text typed in: {(datetime.now()-start).total_seconds():.2f}s"
                        )
                DeviceFacade.sleep_mode(SleepTime.SHORT)
            except Exception as e:
                raise DeviceFacade.JsonRpcError(e)

    class JsonRpcError(Exception):
        pass

    class AppHasCrashed(Exception):
        pass
