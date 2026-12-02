from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from InstaAddict.core import device_facade
from InstaAddict.core.device_facade import DeviceFacade, Timeout


def _connect(scale):
    backend = Mock()
    config = None if scale is None else SimpleNamespace(timeout_scale=scale)
    with (
        patch.object(device_facade, "args", config),
        patch.object(device_facade.uiautomator2, "connect", return_value=backend),
    ):
        DeviceFacade(None, "com.instagram.android")
    return backend


@pytest.mark.parametrize("scale", [None, 1, "1", "bad", 0, -2, "nan", "inf"])
def test_idle_waits_untouched_unless_scale_is_changed(scale):
    assert not _connect(scale).jsonrpc.setConfigurator.called


def test_idle_waits_dropped_when_scale_is_changed():
    _connect(2).jsonrpc.setConfigurator.assert_called_once_with(
        {"waitForIdleTimeout": 0, "waitForSelectorTimeout": 0}
    )


@pytest.mark.parametrize("scale", [0, -1, "bad", "nan", "inf"])
def test_invalid_scale_never_breaks_timeouts(scale):
    with patch.object(device_facade, "args", SimpleNamespace(timeout_scale=scale)):
        for _ in range(20):
            assert 1.0 <= DeviceFacade.View.get_ui_timeout(Timeout.SHORT) <= 2.0


def test_scale_divides_waits_and_zero_stays_zero():
    with patch.object(device_facade, "args", SimpleNamespace(timeout_scale=2)):
        for _ in range(20):
            assert 3.0 <= DeviceFacade.View.get_ui_timeout(Timeout.LONG) <= 4.0
        assert DeviceFacade.View.get_ui_timeout(Timeout.ZERO) == 0
