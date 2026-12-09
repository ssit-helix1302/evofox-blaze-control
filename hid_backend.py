"""Choose the right HID transport for the current operating system (Windows Win32 HID or Linux hidraw)."""

from __future__ import annotations

import sys

from hid_common import HidDeviceInfo

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")

if IS_WINDOWS:
    from hid_win import (
        EvoFoxMouseDevice,
        apply_os_pointer_settings,
        enumerate_evofox_devices,
        find_feature_interface,
        get_os_pointer_settings,
    )
elif IS_LINUX:
    from hid_linux import (
        EvoFoxMouseDevice,
        apply_os_pointer_settings,
        enumerate_evofox_devices,
        find_feature_interface,
        get_os_pointer_settings,
    )
else:
    # Provide harmless fallback stubs on unsupported platforms so imports still work cleanly
    from hid_common import BaseEvoFoxMouseDevice as EvoFoxMouseDevice  # type: ignore[assignment]

    def enumerate_evofox_devices():
        return []

    def find_feature_interface():
        return None

    def get_os_pointer_settings():
        return (6, 3)

    def apply_os_pointer_settings(sensitivity_1_to_11: int, scroll_lines_1_to_11: int) -> None:
        return None


def os_pointer_supported() -> bool:
    return IS_WINDOWS


__all__ = [
    "IS_LINUX",
    "IS_WINDOWS",
    "EvoFoxMouseDevice",
    "HidDeviceInfo",
    "apply_os_pointer_settings",
    "enumerate_evofox_devices",
    "find_feature_interface",
    "get_os_pointer_settings",
    "os_pointer_supported",
]
