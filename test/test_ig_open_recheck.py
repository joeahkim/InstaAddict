from unittest.mock import Mock, patch

import pytest

from InstaAddict.core import device_facade
from InstaAddict.core.device_facade import DeviceFacade

IG = {"package": "com.instagram.android"}
FOREIGN = {"package": "com.android.systemui"}


def _make_device():
    backend = Mock()
    with patch.object(device_facade.uiautomator2, "connect", return_value=backend):
        return DeviceFacade(None, "com.instagram.android")


def test_transient_foreign_reading_recovers_without_crash():
    device = _make_device()
    device.deviceV2.app_current.side_effect = [FOREIGN, IG]
    with patch.object(device_facade, "sleep") as sleeper:
        device.find(text="after flip")  # must not raise
    assert device.deviceV2.app_current.call_count == 2
    sleeper.assert_called_with(DeviceFacade.APP_OPEN_RECHECK_DELAY)
    assert device._last_ig_open_result is True


def test_json_rpc_error_on_first_reading_enters_recheck():
    device = _make_device()
    device.deviceV2.app_current.side_effect = [RuntimeError("stub restarting"), IG]
    with patch.object(device_facade, "sleep"):
        device.find(text="after restart")  # must not raise
    assert device.deviceV2.app_current.call_count == 2
    assert device._last_ig_open_result is True


def test_every_reading_failing_ends_in_app_has_crashed():
    device = _make_device()
    device.deviceV2.app_current.side_effect = RuntimeError("stub is dead")
    with patch.object(device_facade, "sleep") as sleeper:
        with pytest.raises(DeviceFacade.AppHasCrashed):
            device.find(text="dead")
    attempts = DeviceFacade.APP_OPEN_RECHECK_ATTEMPTS
    assert device.deviceV2.app_current.call_count == 1 + attempts
    assert sleeper.call_count == attempts
    assert device._last_ig_open_check == float("-inf")
