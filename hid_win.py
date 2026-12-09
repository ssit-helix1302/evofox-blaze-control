"""Zero dependency Windows HID transport and pointer helpers for the EvoFox Blaze mouse."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import struct
from typing import List, Optional, Tuple

from hid_common import BaseEvoFoxMouseDevice, HidDeviceInfo, select_feature_interface
from protocol import (
    DEFAULT_REPORT_LEN,
    PIDS,
    REPORT_ID,
    SENSITIVITY_TO_SPI,
    VID,
)

DIGCF_PRESENT = 0x00000002
DIGCF_DEVICEINTERFACE = 0x00000010

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

SPI_SETWHEELSCROLLLINES = 0x0069
SPI_GETWHEELSCROLLLINES = 0x0068
SPI_GETMOUSESPEED = 0x0070
SPI_SETMOUSESPEED = 0x0071
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_size_t),
    ]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.ULONG),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


def _load_win32_libs():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    hid = ctypes.WinDLL("hid", use_last_error=True)

    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    hid.HidD_GetHidGuid.restype = None
    hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    hid.HidD_GetAttributes.restype = wintypes.BOOLEAN
    hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    hid.HidD_GetPreparsedData.restype = wintypes.BOOLEAN
    hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hid.HidD_FreePreparsedData.restype = wintypes.BOOLEAN
    hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    hid.HidP_GetCaps.restype = ctypes.c_long
    hid.HidD_GetProductString.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    hid.HidD_GetProductString.restype = wintypes.BOOLEAN
    hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    hid.HidD_SetFeature.restype = wintypes.BOOLEAN
    hid.HidD_GetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    hid.HidD_GetFeature.restype = wintypes.BOOLEAN

    setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID),
        wintypes.LPCWSTR,
        wintypes.HWND,
        wintypes.DWORD,
    ]
    setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        wintypes.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ]
    setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

    return kernel32, setupapi, hid


def enumerate_evofox_devices() -> List[HidDeviceInfo]:
    """Enumerate all matching EvoFox Blaze HID interfaces (VID 0x30FA, PID 0x1440/0x1E01)."""
    kernel32, setupapi, hid = _load_win32_libs()
    hid_guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(hid_guid))

    dev_info = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(hid_guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if not dev_info or dev_info == INVALID_HANDLE_VALUE:
        return []

    results: List[HidDeviceInfo] = []
    is_64bit = ctypes.sizeof(ctypes.c_void_p) == 8
    cb_detail = 8 if is_64bit else 6

    try:
        idx = 0
        iface_data = SP_DEVICE_INTERFACE_DATA()
        iface_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
        while setupapi.SetupDiEnumDeviceInterfaces(
            dev_info, None, ctypes.byref(hid_guid), idx, ctypes.byref(iface_data)
        ):
            idx += 1
            req_size = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                dev_info, ctypes.byref(iface_data), None, 0, ctypes.byref(req_size), None
            )
            if req_size.value < 6:
                continue
            buf = ctypes.create_string_buffer(req_size.value)
            struct.pack_into("<I", buf, 0, cb_detail)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                dev_info,
                ctypes.byref(iface_data),
                buf,
                req_size.value,
                ctypes.byref(req_size),
                None,
            ):
                continue
            raw_path = buf.raw[4:]
            path = raw_path.decode("utf-16le", errors="ignore").split("\x00", 1)[0]

            handle = kernel32.CreateFileW(
                path,
                0,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None,
            )
            if handle == INVALID_HANDLE_VALUE:
                continue
            try:
                attrs = HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
                if not hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
                    continue
                if attrs.VendorID != VID or attrs.ProductID not in PIDS:
                    continue

                prod_buf = ctypes.create_unicode_buffer(128)
                product_name = "EvoFox Blaze Gaming Mouse"
                if hid.HidD_GetProductString(handle, prod_buf, ctypes.sizeof(prod_buf)):
                    if prod_buf.value.strip():
                        product_name = prod_buf.value.strip()

                preparsed = ctypes.c_void_p()
                if not hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
                    continue
                try:
                    caps = HIDP_CAPS()
                    if hid.HidP_GetCaps(preparsed, ctypes.byref(caps)) >= 0:
                        results.append(
                            HidDeviceInfo(
                                path=path,
                                vid=attrs.VendorID,
                                pid=attrs.ProductID,
                                version=attrs.VersionNumber,
                                product_name=product_name,
                                usage_page=caps.UsagePage,
                                usage=caps.Usage,
                                feature_report_len=caps.FeatureReportByteLength,
                            )
                        )
                finally:
                    hid.HidD_FreePreparsedData(preparsed)
            finally:
                kernel32.CloseHandle(handle)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(dev_info)

    return results


def find_feature_interface() -> Optional[HidDeviceInfo]:
    """Find the vendor control interface (UsagePage=0xFF01, Usage=0x0001)."""
    return select_feature_interface(enumerate_evofox_devices)


class EvoFoxMouseDevice(BaseEvoFoxMouseDevice):
    """Windows HID Feature transport for reading/writing EvoFox Blaze mouse EEPROM."""

    def __init__(self, device_info: Optional[HidDeviceInfo] = None):
        super().__init__(device_info or find_feature_interface())
        self.handle = None
        self._kernel32, _, self._hid = _load_win32_libs()

    def open(self) -> None:
        if not self.info:
            raise RuntimeError("EvoFox Blaze mouse (VID 0x30FA, UsagePage 0xFF01) not found.")
        for access in (GENERIC_WRITE, GENERIC_READ | GENERIC_WRITE):
            h = self._kernel32.CreateFileW(
                self.info.path,
                access,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None,
            )
            if h != INVALID_HANDLE_VALUE:
                self.handle = h
                return
        err = ctypes.get_last_error()
        raise OSError(f"Failed to open HID device (Win32 error {err})")

    def close(self) -> None:
        if self.handle is not None and self.handle != INVALID_HANDLE_VALUE:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None

    def set_feature(self, payload: bytes) -> None:
        buf = ctypes.create_string_buffer(payload, len(payload))
        if not self._hid.HidD_SetFeature(self.handle, buf, len(payload)):
            err = ctypes.get_last_error()
            raise OSError(f"HidD_SetFeature failed (Win32 error {err})")

    def get_feature(self, report_id: int = REPORT_ID) -> bytes:
        buf = ctypes.create_string_buffer(self.report_len)
        buf[0] = bytes([report_id])
        if not self._hid.HidD_GetFeature(self.handle, buf, self.report_len):
            err = ctypes.get_last_error()
            raise OSError(f"HidD_GetFeature failed (Win32 error {err})")
        return bytes(buf.raw)

    def _os_pointer_reader(self) -> Tuple[int, int]:
        return get_os_pointer_settings()


def get_os_pointer_settings() -> Tuple[int, int]:
    """Read current Windows pointer speed (1..11) and scroll lines (1..11)."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    speed = wintypes.UINT(10)
    lines = wintypes.UINT(3)
    user32.SystemParametersInfoW(SPI_GETMOUSESPEED, 0, ctypes.byref(speed), 0)
    user32.SystemParametersInfoW(SPI_GETWHEELSCROLLLINES, 0, ctypes.byref(lines), 0)

    # Map the Windows 1..20 pointer speed scale back onto our 1..11 UI slider
    best_sens = min(SENSITIVITY_TO_SPI.keys(), key=lambda k: abs(SENSITIVITY_TO_SPI[k] - speed.value))
    best_sens = max(1, min(11, best_sens))
    scroll_val = max(1, min(11, int(lines.value)))
    return best_sens, scroll_val


def apply_os_pointer_settings(sensitivity_1_to_11: int, scroll_lines_1_to_11: int) -> None:
    """Apply Windows OS pointer speed and wheel scroll lines via SystemParametersInfoW."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    sens = max(1, min(11, int(sensitivity_1_to_11)))
    spi_speed = SENSITIVITY_TO_SPI[sens]
    scroll = max(1, min(11, int(scroll_lines_1_to_11)))

    user32.SystemParametersInfoW(
        SPI_SETMOUSESPEED,
        0,
        ctypes.c_void_p(spi_speed),
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    )
    user32.SystemParametersInfoW(
        SPI_SETWHEELSCROLLLINES,
        scroll,
        None,
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    )
