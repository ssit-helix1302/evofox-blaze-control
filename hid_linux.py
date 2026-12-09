"""Zero dependency Linux hidraw transport for the EvoFox Blaze gaming mouse.

Reads sysfs hidraw metadata and HID report descriptors, then uses hidraw ioctl calls
to send and receive Feature Report 0x07 packets directly through /dev/hidraw*.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import fcntl
except ImportError:  # Lets Windows users import and unit test the descriptor parser and mock ioctl
    fcntl = None  # type: ignore[assignment]

from hid_common import BaseEvoFoxMouseDevice, HidDeviceInfo, select_feature_interface
from protocol import (
    DEFAULT_REPORT_LEN,
    FEATURE_USAGE,
    FEATURE_USAGE_PAGE,
    PIDS,
    REPORT_ID,
    VID,
)

# Standard Linux hidraw ioctl definitions from <linux/hidraw.h>:
# HIDIOCSFEATURE(len) writes a feature report, HIDIOCGFEATURE(len) reads one back
_IOC_WRITE_READ = 3


def hidioc_sfeature(length: int) -> int:
    return (_IOC_WRITE_READ << 30) | ((length & 0x3FFF) << 16) | (ord("H") << 8) | 0x06


def hidioc_gfeature(length: int) -> int:
    return (_IOC_WRITE_READ << 30) | ((length & 0x3FFF) << 16) | (ord("H") << 8) | 0x07


def parse_hid_uevent(text: str) -> Tuple[int, int, str]:
    """Parse (vid, pid, product_name) from sysfs /device/uevent content."""
    vid = 0
    pid = 0
    name = "EvoFox Blaze Gaming Mouse"
    for line in text.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k == "HID_ID":
            # Format: 0003:000030FA:00001440
            parts = v.split(":")
            if len(parts) >= 3:
                try:
                    vid = int(parts[1], 16)
                    pid = int(parts[2], 16)
                except ValueError:
                    pass
        elif k == "HID_NAME" and v:
            name = v
    return vid, pid, name


def parse_hid_report_descriptor(desc: bytes) -> List[Tuple[int, int, int]]:
    """Return a list of (usage_page, usage, max_feature_report_len_bytes) per top level Collection."""
    collections: List[Tuple[int, int, int]] = []
    usage_page = 0
    report_id = 0
    report_size = 0
    report_count = 0
    local_usages: List[int] = []
    depth = 0
    app_up = 0
    app_usage = 0
    feature_bits: Dict[int, int] = {}

    pos = 0
    n = len(desc)
    while pos < n:
        b0 = desc[pos]
        if b0 == 0xFE:  # Long item
            if pos + 1 >= n:
                break
            dsize = desc[pos + 1]
            pos += 3 + dsize
            continue

        bsize_code = b0 & 0x03
        dsize = 4 if bsize_code == 3 else bsize_code
        btype = (b0 >> 2) & 0x03
        btag = (b0 >> 4) & 0x0F
        if pos + 1 + dsize > n:
            break
        uval = int.from_bytes(desc[pos + 1 : pos + 1 + dsize], "little", signed=False)
        pos += 1 + dsize

        if btype == 1:  # Global
            if btag == 0:
                usage_page = uval
            elif btag == 7:
                report_size = uval
            elif btag == 8:
                report_id = uval
            elif btag == 9:
                report_count = uval
        elif btype == 2:  # Local
            if btag == 0:
                local_usages.append(uval)
        elif btype == 0:  # Main
            if btag == 10:  # Collection
                if depth == 0:
                    app_up = usage_page
                    app_usage = local_usages[0] if local_usages else 0
                depth += 1
                local_usages.clear()
            elif btag == 12:  # End Collection
                depth = max(0, depth - 1)
                if depth == 0:
                    best_len = 0
                    if REPORT_ID in feature_bits:
                        best_len = 1 + ((feature_bits[REPORT_ID] + 7) // 8)
                    elif feature_bits:
                        rid, bits = max(feature_bits.items(), key=lambda kv: kv[1])
                        best_len = (1 if rid else 0) + ((bits + 7) // 8)
                    collections.append((app_up, app_usage, best_len))
                    feature_bits.clear()
            elif btag == 11:  # Feature
                feature_bits[report_id] = feature_bits.get(report_id, 0) + (report_size * report_count)
                local_usages.clear()
            else:
                local_usages.clear()

    return collections


def enumerate_evofox_devices(
    sys_hidraw_root: str = "/sys/class/hidraw",
    dev_root: str = "/dev",
) -> List[HidDeviceInfo]:
    """Enumerate EvoFox Blaze hidraw interfaces from sysfs."""
    root = Path(sys_hidraw_root)
    if not root.exists():
        return []

    results: List[HidDeviceInfo] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        uevent_path = entry / "device" / "uevent"
        rdesc_path = entry / "device" / "report_descriptor"
        if not uevent_path.exists():
            continue
        try:
            vid, pid, product_name = parse_hid_uevent(uevent_path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if vid != VID or pid not in PIDS:
            continue

        usage_page = 0
        usage = 0
        feat_len = DEFAULT_REPORT_LEN
        if rdesc_path.exists():
            try:
                cols = parse_hid_report_descriptor(rdesc_path.read_bytes())
                if cols:
                    matched = [c for c in cols if c[0] == FEATURE_USAGE_PAGE and c[1] == FEATURE_USAGE]
                    picked = matched[0] if matched else cols[0]
                    usage_page, usage, raw_flen = picked
                    feat_len = max(DEFAULT_REPORT_LEN, raw_flen)
            except OSError:
                pass

        results.append(
            HidDeviceInfo(
                path=f"{dev_root}/{entry.name}",
                vid=vid,
                pid=pid,
                version=0,
                product_name=product_name,
                usage_page=usage_page,
                usage=usage,
                feature_report_len=feat_len,
            )
        )
    return results


def find_feature_interface() -> Optional[HidDeviceInfo]:
    """Find the vendor control interface (UsagePage=0xFF01, Usage=0x0001)."""
    return select_feature_interface(enumerate_evofox_devices)


class EvoFoxMouseDevice(BaseEvoFoxMouseDevice):
    """Linux hidraw ioctl Feature transport for EvoFox Blaze mouse EEPROM."""

    def __init__(self, device_info: Optional[HidDeviceInfo] = None, ioctl_fn=None):
        super().__init__(device_info or find_feature_interface())
        self.fd: Optional[int] = None
        self._ioctl = ioctl_fn or (fcntl.ioctl if fcntl is not None else None)

    def open(self) -> None:
        if not self.info:
            raise RuntimeError("EvoFox Blaze mouse (VID 0x30FA, UsagePage 0xFF01) not found.")
        try:
            self.fd = os.open(self.info.path, os.O_RDWR)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM):
                raise PermissionError(
                    f"Permission denied opening {self.info.path}. "
                    "Install 99-evofox-blaze.rules to /etc/udev/rules.d/ and reload udev."
                ) from exc
            raise

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def set_feature(self, payload: bytes) -> None:
        if self._ioctl is None:
            raise RuntimeError("fcntl module is unavailable on this platform")
        buf = bytearray(payload)
        self._ioctl(self.fd, hidioc_sfeature(len(buf)), buf, True)

    def get_feature(self, report_id: int = REPORT_ID) -> bytes:
        if self._ioctl is None:
            raise RuntimeError("fcntl module is unavailable on this platform")
        buf = bytearray(self.report_len)
        buf[0] = report_id & 0xFF
        self._ioctl(self.fd, hidioc_gfeature(self.report_len), buf, True)
        return bytes(buf)


def get_os_pointer_settings() -> Tuple[int, int]:
    """Return fallback pointer defaults on Linux since OS pointer tweaking only applies on Windows."""
    return (6, 3)


def apply_os_pointer_settings(sensitivity_1_to_11: int, scroll_lines_1_to_11: int) -> None:
    """Leave OS pointer settings untouched on Linux; all hardware settings live in mouse EEPROM."""
    return None
