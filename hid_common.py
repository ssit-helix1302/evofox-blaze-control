"""Shared HID transport and EEPROM protocol layer for the EvoFox Blaze mouse."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable, Optional, Tuple

from protocol import (
    DEFAULT_REPORT_LEN,
    FEATURE_USAGE,
    FEATURE_USAGE_PAGE,
    MouseConfig,
    REPORT_ID,
    build_commit_packets,
    build_eeprom_read_byte_packet,
    build_eeprom_read_setup_packets,
    build_eeprom_write_packets,
    decode_eeprom_config,
    encode_eeprom_config,
    encode_full_eeprom,
)


@dataclass
class HidDeviceInfo:
    path: str
    vid: int
    pid: int
    version: int
    product_name: str
    usage_page: int
    usage: int
    feature_report_len: int


class BaseEvoFoxMouseDevice:
    """Hardware neutral EEPROM read, write, commit, and verify layer."""

    def __init__(self, device_info: Optional[HidDeviceInfo] = None):
        self.info = device_info

    @property
    def report_len(self) -> int:
        if self.info and self.info.feature_report_len >= DEFAULT_REPORT_LEN:
            return self.info.feature_report_len
        return DEFAULT_REPORT_LEN

    def open(self) -> None:  # pragma: no cover (implemented by the OS backend)
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover (implemented by the OS backend)
        raise NotImplementedError

    def __enter__(self) -> "BaseEvoFoxMouseDevice":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def set_feature(self, payload: bytes) -> None:  # pragma: no cover
        raise NotImplementedError

    def get_feature(self, report_id: int = REPORT_ID) -> bytes:  # pragma: no cover
        raise NotImplementedError

    def read_eeprom(self, addr: int, length: int) -> bytes:
        out = bytearray()
        # The mouse firmware expects reads in small chunks of at most 8 bytes at a time
        offset = 0
        while offset < length:
            chunk_len = min(8, length - offset)
            cur_addr = addr + offset
            for pkt, delay in build_eeprom_read_setup_packets(cur_addr, chunk_len, self.report_len):
                self.set_feature(pkt)
                if delay:
                    time.sleep(delay)
            for idx in range(chunk_len):
                self.set_feature(build_eeprom_read_byte_packet(cur_addr, idx, chunk_len, self.report_len))
                time.sleep(0.002)
                resp = self.get_feature(REPORT_ID)
                out.append(resp[1])
            time.sleep(0.002)
            self.set_feature(bytes([REPORT_ID, 0x18, 0x00] + [0] * (self.report_len - 3)))
            offset += chunk_len
        return bytes(out)

    def write_eeprom(self, addr: int, data: bytes) -> None:
        for pkt, delay in build_eeprom_write_packets(addr, data, self.report_len):
            self.set_feature(pkt)
            if delay:
                time.sleep(delay)

    def commit(self) -> None:
        for pkt, delay in build_commit_packets(self.report_len):
            self.set_feature(pkt)
            if delay:
                time.sleep(delay)

    def _os_pointer_reader(self) -> Tuple[int, int]:
        return (6, 3)

    def read_config(self, extended: bool = False) -> Tuple[MouseConfig, bytes]:
        raw_len = 0x2D0 if extended else 0x40
        raw = self.read_eeprom(0x00, raw_len)
        cfg = decode_eeprom_config(raw)
        sens, scroll = self._os_pointer_reader()
        cfg.os_sensitivity = sens
        cfg.os_scroll_lines = scroll
        return cfg, raw

    def apply_config(
        self,
        cfg: MouseConfig,
        base_eeprom: Optional[bytes] = None,
        verify: bool = True,
    ) -> bytes:
        try:
            self.get_feature(REPORT_ID)
        except OSError:
            pass
        if base_eeprom is None:
            base_eeprom = self.read_eeprom(0x00, 0x40)
        new_mem = encode_eeprom_config(base_eeprom, cfg)
        # Write the profile byte, then walk through the 64 byte header block in 8 byte slices, clear 0x7F, and commit
        self.write_eeprom(0x01, bytes([new_mem[0x01]]))
        for offset in range(0x08, 0x40, 8):
            self.write_eeprom(offset, bytes(new_mem[offset : offset + 8]))
        self.write_eeprom(0x7F, b"\x00")
        self.commit()

        if verify:
            time.sleep(0.02)
            readback = self.read_eeprom(0x00, 0x40)
            checked_offsets = (
                [0x01, 0x13, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1C, 0x1D, 0x1E]
                + list(range(0x20, 0x34))
                + [0x3A, 0x3E, 0x3F]
            )
            mismatches = [
                f"0x{off:02X}(wrote {new_mem[off]:02X}, read {readback[off]:02X})"
                for off in checked_offsets
                if readback[off] != new_mem[off]
            ]
            if mismatches:
                raise RuntimeError("EEPROM verify mismatch: " + ", ".join(mismatches[:8]))
            return readback
        return bytes(new_mem)

    def apply_full_config(
        self,
        cfg: MouseConfig,
        base_eeprom: Optional[bytes] = None,
        include_macros: bool = True,
        verify: bool = True,
    ) -> bytes:
        """Write the full configuration including profiles, buttons, reactive LEDs, and macros."""
        try:
            self.get_feature(REPORT_ID)
        except OSError:
            pass
        if base_eeprom is None:
            base_eeprom = self.read_eeprom(0x00, 0x2D0)
        new_mem, segments = encode_full_eeprom(base_eeprom, cfg, include_macros=include_macros)
        for seg_addr, seg_data in segments:
            for pos in range(0, len(seg_data), 8):
                self.write_eeprom(seg_addr + pos, seg_data[pos : pos + 8])
        self.write_eeprom(0x7F, b"\x00")
        self.commit()

        if verify:
            time.sleep(0.02)
            readback_len = 0xA0 if len(segments) > 2 else 0x40
            readback = self.read_eeprom(0x00, readback_len)
            checked_offsets = (
                [0x01, 0x13, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1C, 0x1D, 0x1E]
                + list(range(0x20, 0x34))
                + [0x3A, 0x3E, 0x3F]
            )
            if cfg.profiles is not None and readback_len >= 0xA0:
                checked_offsets += list(range(0x08, 0x11)) + list(range(0x44, 0x6C))
            if cfg.led_mode == 12 and cfg.react_enabled is not None and readback_len >= 0xA0:
                checked_offsets += list(range(0x98, 0xA0))
            mismatches = [
                f"0x{off:02X}(wrote {new_mem[off]:02X}, read {readback[off]:02X})"
                for off in checked_offsets
                if readback[off] != new_mem[off]
            ]
            if mismatches:
                raise RuntimeError("EEPROM verify mismatch: " + ", ".join(mismatches[:8]))
            return readback
        return bytes(new_mem[:0x2D0])


def select_feature_interface(
    enumerate_fn: Callable[[], list[HidDeviceInfo]],
) -> Optional[HidDeviceInfo]:
    """Select the vendor control interface (UsagePage=0xFF01, Usage=0x0001)."""
    for dev in enumerate_fn():
        if dev.usage_page == FEATURE_USAGE_PAGE and dev.usage == FEATURE_USAGE:
            return dev
    return None
