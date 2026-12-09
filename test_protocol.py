"""Unit tests for the EvoFox Blaze HID EEPROM protocol and Linux hidraw parser."""

import unittest

from protocol import (
    CODE_TO_DPI,
    DPI_TO_CODE,
    DPI_VALUES,
    LED_MODE_FEATURES,
    POLLING_HZ_TO_REG,
    ButtonBinding,
    DpiStage,
    MacroDef,
    MacroStep,
    MouseConfig,
    build_commit_packets,
    build_eeprom_read_byte_packet,
    build_eeprom_read_setup_packets,
    build_eeprom_write_packets,
    compile_macro_bytecode,
    decode_eeprom_config,
    default_eeprom_image,
    default_full_eeprom_image,
    encode_eeprom_config,
    encode_full_eeprom,
    load_preset_json,
    save_preset_json,
    snap_dpi,
)


class ProtocolTests(unittest.TestCase):
    def test_dpi_table_bijection_and_skip_0x0b(self):
        self.assertEqual(len(DPI_VALUES), 23)
        self.assertEqual(DPI_VALUES[0], 200)
        self.assertEqual(DPI_VALUES[-1], 12800)
        self.assertNotIn(0x0B, CODE_TO_DPI)
        for dpi in DPI_VALUES:
            code = DPI_TO_CODE[dpi]
            self.assertEqual(CODE_TO_DPI[code], dpi)

    def test_snap_dpi(self):
        self.assertEqual(snap_dpi(100), 200)
        self.assertEqual(snap_dpi(1250), 1200)
        self.assertEqual(snap_dpi(20000), 12800)

    def test_polling_rate_encoding(self):
        self.assertEqual(POLLING_HZ_TO_REG, {125: 0x07, 250: 0x03, 500: 0x01, 1000: 0x00})

    def test_eeprom_roundtrip_preserves_unrelated_bytes(self):
        base = bytearray(default_eeprom_image())
        # Put sentinel button mapping, 0x3A feature byte & USER1 color that should not be clobbered
        base[0x08:0x11] = bytes([0x01, 0x03, 0x02, 0x15, 0x14, 0x06, 0x0F, 0x0E, 0x09])
        base[0x23] = 0xA0 | (base[0x23] & 0x0F)  # high nibble user color 1 R = 0xA
        base[0x3A] = 0x6B

        cfg = MouseConfig(
            active_profile=2,
            polling_rate_hz=1000,
            active_dpi_stage=4,
            dpi_stages=[
                DpiStage(True, 400, 15, 0, 0),
                DpiStage(False, 800, 0, 15, 0),
                DpiStage(True, 1600, 0, 0, 15),
                DpiStage(True, 3200, 15, 15, 0),
                DpiStage(True, 6400, 0, 15, 15),
                DpiStage(True, 12800, 15, 0, 15),
            ],
            led_mode=11,
            led_brightness=6,
            led_speed=5,
            led_color=(3, 12, 9),
        )

        encoded = encode_eeprom_config(bytes(base), cfg)
        decoded = decode_eeprom_config(bytes(encoded))

        self.assertEqual(decoded.active_profile, 2)
        self.assertEqual(decoded.polling_rate_hz, 1000)
        self.assertEqual(decoded.active_dpi_stage, 4)
        self.assertEqual(decoded.led_mode, 11)
        self.assertEqual(decoded.led_brightness, 6)
        self.assertEqual(decoded.led_speed, 5)
        self.assertEqual(decoded.led_color, (3, 12, 9))
        for exp, got in zip(cfg.dpi_stages, decoded.dpi_stages):
            self.assertEqual((exp.enabled, exp.dpi, exp.r, exp.g, exp.b), (got.enabled, got.dpi, got.r, got.g, got.b))

        # Check unrelated button bytes, 0x3A & USER1 high nibble preserved
        self.assertEqual(encoded[0x08:0x11], base[0x08:0x11])
        self.assertEqual(encoded[0x23] >> 4, 0x0A)
        self.assertEqual(encoded[0x3A], 0x6B)

        # Verify bit 4 packing for DPI codes >= 0x10 (stages 4=6400 maps to 0x11, 5=12800 maps to 0x18)
        self.assertEqual(encoded[0x13], 0b110000)
        self.assertEqual(encoded[0x1E], 0x00)  # 1000 Hz
        self.assertEqual(encoded[0x18], 0x18 | 4)

    def test_hid_packet_builders(self):
        wr = build_eeprom_write_packets(0x08, b"\xAA\xBB")
        self.assertEqual(len(wr), 4)
        self.assertEqual(wr[0][0], bytes([0x07, 0x18, 0x03, 0x00, 0x08, 0x00, 0xAA, 0x01]))
        self.assertEqual(wr[1][0], bytes([0x07, 0x18, 0x03, 0x01, 0x08, 0x00, 0xBB, 0x01]))
        self.assertEqual(wr[2][0], bytes([0x07, 0x18, 0x09, 0x00, 0x08, 0x00, 0x00, 0x01]))
        self.assertEqual(wr[3][0], bytes([0x07, 0x18, 0x00, 0x00, 0x08, 0x00, 0x00, 0x00]))

        rd_setup = build_eeprom_read_setup_packets(0x18, 2)
        self.assertEqual(len(rd_setup), 3)
        self.assertEqual(rd_setup[0][0], bytes([0x07, 0x18, 0x03, 0x00, 0x18, 0x00, 0x00, 0x01]))
        self.assertEqual(rd_setup[2][0], bytes([0x07, 0x18, 0x00, 0x00, 0x18, 0x00, 0x00, 0x00]))
        self.assertEqual(
            build_eeprom_read_byte_packet(0x18, 1, 2),
            bytes([0x07, 0x18, 0x05, 0x01, 0x18, 0x00, 0x00, 0x01]),
        )

        cm = build_commit_packets()
        self.assertEqual(cm[0][0], bytes([0x07, 0x18, 0x10, 0, 0, 0, 0, 0]))
        self.assertEqual(cm[1][0], bytes([0x07, 0x18, 0x00, 0, 0, 0, 0, 0]))

    def test_write_chunks_never_exceed_8_bytes(self):
        payload = bytes(range(24))
        pkts = build_eeprom_write_packets(0x08, payload)
        # 3 chunks of 8 bytes: each chunk emits 8 write + 1 flush + 1 zero = 10 packets
        self.assertEqual(len(pkts), 30)
        flush_pkts = [p for p, _ in pkts if p[2] == 0x09]
        self.assertEqual([p[4] for p in flush_pkts], [0x08, 0x10, 0x18])
        self.assertTrue(all(p[7] <= 7 for p, _ in pkts))

    def test_led_modes_special_encoding(self):
        base = default_eeprom_image()
        # Mode 12 (Button Response): hw_mode=1, bit3=1 gives 0x98 | bright, and 0x33 bit7=0
        cfg12 = MouseConfig(led_mode=12, led_brightness=2)
        enc12 = encode_eeprom_config(bytes(base), cfg12)
        self.assertEqual(enc12[0x1C], 0x98 | 2)
        self.assertEqual(enc12[0x33] & 0x80, 0)
        dec12 = decode_eeprom_config(bytes(enc12))
        self.assertEqual((dec12.led_mode, dec12.led_brightness), (12, 2))

        # Mode 13 (LED Off): keeps base mode (7) and sets bright=7 giving 0xF7
        cfg13 = MouseConfig(led_mode=13, led_brightness=0)
        enc13 = encode_eeprom_config(bytes(base), cfg13)
        self.assertEqual(enc13[0x1C], 0xF7)
        dec13 = decode_eeprom_config(bytes(enc13))
        self.assertEqual(dec13.led_mode, 13)

        # Static (2) + custom RGB color
        cfg2 = MouseConfig(led_mode=2, led_brightness=0, led_color=(0, 15, 8))
        enc2 = encode_eeprom_config(bytes(base), cfg2)
        self.assertEqual(enc2[0x1C], 0xA0)
        self.assertEqual(enc2[0x1D], 0xFF)
        self.assertEqual((enc2[0x20] >> 4, enc2[0x21] >> 4, enc2[0x22] >> 4), (0, 15, 8))

    def test_apply_config_8byte_chunks_and_verify(self):
        from hid_common import BaseEvoFoxMouseDevice, HidDeviceInfo

        dev = BaseEvoFoxMouseDevice(
            HidDeviceInfo(
                path="mock",
                vid=0x30FA,
                pid=0x1440,
                version=0,
                product_name="Mock Blaze",
                usage_page=0xFF01,
                usage=0x0001,
                feature_report_len=8,
            )
        )
        eeprom = bytearray(default_eeprom_image())
        writes = []
        committed = []

        def fake_get_feature(rid=0x07):
            return bytes([rid, 0, 0, 0, 0, 0, 0x02, 0])

        def fake_read_eeprom(addr, length):
            return bytes(eeprom[addr : addr + length])

        def fake_write_eeprom(addr, data):
            self.assertLessEqual(len(data), 8)
            writes.append((addr, bytes(data)))
            if addr + len(data) <= len(eeprom):
                eeprom[addr : addr + len(data)] = data

        def fake_commit():
            committed.append(True)

        dev.get_feature = fake_get_feature
        dev.read_eeprom = fake_read_eeprom
        dev.write_eeprom = fake_write_eeprom
        dev.commit = fake_commit

        target = MouseConfig(polling_rate_hz=1000, active_dpi_stage=3, led_mode=2, led_brightness=0, led_color=(0, 15, 0))
        result = dev.apply_config(target, verify=True)

        self.assertEqual([a for a, _ in writes], [0x01, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x7F])
        self.assertEqual([len(d) for _, d in writes], [1, 8, 8, 8, 8, 8, 8, 8, 1])
        self.assertEqual(writes[-1], (0x7F, b"\x00"))
        self.assertEqual(committed, [True])
        decoded = decode_eeprom_config(result)
        self.assertEqual(decoded.polling_rate_hz, 1000)
        self.assertEqual(decoded.active_dpi_stage, 3)
        self.assertEqual(decoded.led_mode, 2)
        self.assertEqual(decoded.led_color, (0, 15, 0))

    def test_led_mode_features_and_0x3a_roundtrip(self):
        self.assertEqual(set(LED_MODE_FEATURES.keys()), set(range(14)))
        # Comet Streak (5): brightness, speed, 7 colors, symmetry, 3 directions
        f5 = LED_MODE_FEATURES[5]
        self.assertTrue(f5["brightness"] and f5["speed"] and f5["colors"] and f5["symmetry"])
        self.assertEqual(f5["directions"], (0, 1, 2))
        # Star Trek (9) & LED Off (13): zero subsettings
        for mid in (9, 13):
            f = LED_MODE_FEATURES[mid]
            self.assertFalse(f["brightness"] or f["speed"] or f["colors"] or f["symmetry"] or f["directions"] or f["reactive"])
        # Button Response (12): reactive only
        self.assertTrue(LED_MODE_FEATURES[12]["reactive"])

        base = default_eeprom_image()
        palette = [(15, 0, 0), (0, 15, 0), (0, 0, 15), (15, 15, 0), (0, 15, 15), (15, 0, 15), (12, 6, 1)]
        cfg = MouseConfig(
            led_mode=5,
            led_brightness=2,
            led_speed=4,
            led_color=palette[0],
            led_user_colors=palette,
            led_color_mask=0b0101011,
            led_symmetry=True,
            led_direction=2,
            fire_time=85,
        )
        enc = encode_eeprom_config(bytes(base), cfg)
        # 0x3A: sym=1(0x40) | dir=2(0x20) | mode=5 = 0x65
        self.assertEqual(enc[0x3A], 0x65)
        self.assertEqual(enc[0x1A], 85)
        dec = decode_eeprom_config(bytes(enc))
        self.assertEqual((dec.led_mode, dec.led_symmetry, dec.led_direction, dec.fire_time), (5, True, 2, 85))
        self.assertEqual(dec.led_user_colors, palette)
        self.assertEqual(dec.led_color_mask, 0b0101011)

    def test_full_eeprom_buttons_reactive_and_macros(self):
        from hid_common import BaseEvoFoxMouseDevice, HidDeviceInfo

        cfg = MouseConfig(active_profile=1, led_mode=12, fire_time=60)
        cfg.ensure_extended()
        assert cfg.profiles is not None
        # Profile 1 button 4 (Forward at slot 3): Ctrl+C (0x10, mods=1, key=0x06)
        cfg.profiles[1][3] = ButtonBinding(k_act=0x10, hid_mods=0x01, hid_key=0x06)
        # Profile 1 slot 8 (Fire): Macro 0 while held (0x0D)
        cfg.macros.append(
            MacroDef(
                name="Quick Burst",
                steps=[
                    MacroStep(kind="key_down", code=0x04, delay_ms=15),
                    MacroStep(kind="delay", delay_ms=200),
                    MacroStep(kind="key_up", code=0x04, delay_ms=10),
                ],
            )
        )
        cfg.profiles[1][8] = ButtonBinding(k_act=0x0D, macro_index=0, macro_repeat_mode=0, macro_repeat_count=1)
        cfg.react_enabled = [True, False, True, True, False, True, True, False]
        cfg.react_types = [0, 1, 2, 3, 0, 1, 2, 3]

        bc = compile_macro_bytecode(cfg.macros[0])
        self.assertIn(0xF6, bc)
        self.assertEqual(bc[-1], 0x00)

        full_mem, segs = encode_full_eeprom(bytes(default_full_eeprom_image()), cfg, include_macros=True)
        # 0x400 macro stream starts at 0x0400 in pointer table 0x70..0x71
        self.assertEqual(full_mem[0x6E] | (full_mem[0x6F] << 8), 0x0400)
        self.assertEqual(full_mem[0x70] | (full_mem[0x71] << 8), 0x0400)
        self.assertEqual(full_mem[0x400 : 0x400 + len(bc)], bc)

        dec = decode_eeprom_config(bytes(full_mem))
        assert dec.profiles is not None
        self.assertEqual(dec.profiles[1][3].k_act, 0x10)
        self.assertEqual((dec.profiles[1][3].hid_mods, dec.profiles[1][3].hid_key), (0x01, 0x06))
        self.assertEqual(dec.profiles[1][8].k_act, 0x0D)
        self.assertEqual(dec.react_enabled, cfg.react_enabled)
        self.assertEqual(dec.react_types, [0, 0, 2, 3, 0, 1, 2, 0])

        # Verify apply_full_config writes strictly <= 8 byte chunks and verifies cleanly
        dev = BaseEvoFoxMouseDevice(
            HidDeviceInfo("mock", 0x30FA, 0x1440, 0, "Mock Blaze", 0xFF01, 0x0001, 8)
        )
        eeprom = bytearray(default_full_eeprom_image())
        writes = []
        dev.get_feature = lambda rid=0x07: bytes([rid, 0, 0, 0, 0, 0, 2, 0])
        dev.read_eeprom = lambda a, l: bytes(eeprom[a : a + l])

        def fake_wr(addr, data):
            self.assertLessEqual(len(data), 8)
            writes.append((addr, len(data)))
            eeprom[addr : addr + len(data)] = data

        dev.write_eeprom = fake_wr
        dev.commit = lambda: None

        dev.apply_full_config(cfg, bytes(eeprom), include_macros=True, verify=True)
        self.assertEqual(writes[-1], (0x7F, 1))
        self.assertEqual(eeprom[0x08 + 3], 0x10)  # Active profile 1 copied to 0x08..0x10

    def test_preset_json_roundtrip(self):
        import tempfile
        import os

        cfg = MouseConfig(active_profile=2, led_mode=5, led_symmetry=True, led_direction=2)
        cfg.ensure_extended()
        cfg.macros.append(MacroDef(name="Jump", steps=[MacroStep(kind="key_down", code=0x2C, delay_ms=15)]))
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "preset.json")
            save_preset_json(p, cfg)
            loaded = load_preset_json(p)
        self.assertEqual((loaded.active_profile, loaded.led_mode, loaded.led_symmetry, loaded.led_direction), (2, 5, True, 2))
        self.assertEqual(len(loaded.macros), 1)
        self.assertEqual(loaded.macros[0].name, "Jump")

    def test_linux_hidraw_enumeration_descriptor_and_ioctl(self):
        from pathlib import Path
        import tempfile
        import hid_backend
        from hid_linux import (
            EvoFoxMouseDevice as LinuxMouseDevice,
            HidDeviceInfo,
            enumerate_evofox_devices as linux_enum,
            hidioc_gfeature,
            hidioc_sfeature,
            parse_hid_report_descriptor,
            parse_hid_uevent,
        )

        # Standard Linux <linux/hidraw.h> ioctl codes for an 8 byte feature report
        self.assertEqual(hidioc_sfeature(8), 0xC0084806)
        self.assertEqual(hidioc_gfeature(8), 0xC0084807)

        # Vendor HID descriptor: UsagePage(0xFF01), Usage(0x01), Collection(App),
        # ReportID(0x07), LogicalMin(0), LogicalMax(255), ReportSize(8), ReportCount(7), Feature(Data,Var,Abs), EndCollection
        vendor_rdesc = bytes(
            [
                0x06, 0x01, 0xFF,  # Usage Page (Vendor Defined 0xFF01)
                0x09, 0x01,        # Usage (0x01)
                0xA1, 0x01,        # Collection (Application)
                0x85, 0x07,        # Report ID (7)
                0x15, 0x00,        # Logical Minimum (0)
                0x26, 0xFF, 0x00,  # Logical Maximum (255)
                0x75, 0x08,        # Report Size (8)
                0x95, 0x07,        # Report Count (7)
                0xB1, 0x02,        # Feature (Data,Var,Abs)
                0xC0,              # End Collection
            ]
        )
        # Mouse descriptor: Generic Desktop (0x01), Mouse (0x02)
        mouse_rdesc = bytes([0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0xC0])

        self.assertEqual(parse_hid_report_descriptor(vendor_rdesc), [(0xFF01, 0x0001, 8)])
        self.assertEqual(parse_hid_report_descriptor(mouse_rdesc), [(0x0001, 0x0002, 0)])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, uev, rdesc in [
                ("hidraw0", "HID_ID=0003:000030FA:00001440\nHID_NAME=USB GAMING MOUSE\n", mouse_rdesc),
                ("hidraw1", "HID_ID=0003:00001234:00005678\nHID_NAME=Other\n", vendor_rdesc),
                ("hidraw2", "HID_ID=0003:000030FA:00001440\nHID_NAME=USB GAMING MOUSE\n", vendor_rdesc),
            ]:
                dev_dir = root / name / "device"
                dev_dir.mkdir(parents=True)
                (dev_dir / "uevent").write_text(uev, encoding="utf-8")
                (dev_dir / "report_descriptor").write_bytes(rdesc)

            vid, pid, pname = parse_hid_uevent("HID_ID=0003:000030FA:00001440\nHID_NAME=USB GAMING MOUSE\n")
            self.assertEqual((vid, pid, pname), (0x30FA, 0x1440, "USB GAMING MOUSE"))

            found = linux_enum(sys_hidraw_root=str(root), dev_root="/dev")
            self.assertEqual(len(found), 2)
            vendor_iface = [d for d in found if d.usage_page == 0xFF01 and d.usage == 0x0001]
            self.assertEqual(len(vendor_iface), 1)
            self.assertEqual(vendor_iface[0].path, "/dev/hidraw2")
            self.assertEqual(vendor_iface[0].feature_report_len, 8)

        # Mocked Linux ioctl check
        calls = []

        def fake_ioctl(fd, req, buf, mutate=False):
            calls.append((fd, req, bytes(buf), mutate))
            if req == hidioc_gfeature(8):
                buf[1] = 0x5A
            return 0

        ldev = LinuxMouseDevice(
            HidDeviceInfo("/dev/hidraw2", 0x30FA, 0x1440, 0, "USB GAMING MOUSE", 0xFF01, 0x0001, 8),
            ioctl_fn=fake_ioctl,
        )
        ldev.fd = 99
        ldev.set_feature(b"\x07\x18\x10\x00\x00\x00\x00\x00")
        resp = ldev.get_feature(0x07)
        self.assertEqual(calls[0][:2], (99, hidioc_sfeature(8)))
        self.assertEqual(calls[1][:2], (99, hidioc_gfeature(8)))
        self.assertEqual(resp[:2], b"\x07\x5A")
        self.assertTrue(hasattr(hid_backend, "EvoFoxMouseDevice"))
        self.assertTrue(hasattr(hid_backend, "os_pointer_supported"))


if __name__ == "__main__":
    unittest.main()
