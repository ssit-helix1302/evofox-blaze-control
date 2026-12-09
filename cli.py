"""Lightweight command line interface for configuring the EvoFox Blaze mouse (polling rate, DPI, LED)."""

from __future__ import annotations

import argparse
import sys

from hid_backend import EvoFoxMouseDevice, find_feature_interface
from protocol import DPI_VALUES, LED_DIRECTION_NAMES, LED_MODES, PROFILE_NAMES, DpiStage, snap_dpi


def main() -> int:
    parser = argparse.ArgumentParser(
        description="EvoFox Blaze minimal CLI configurator (VID 0x30FA, PID 0x1440 / 0x1E01)"
    )
    parser.add_argument("--status", action="store_true", help="Read and print current mouse config")
    parser.add_argument("--hz", type=int, choices=[125, 250, 500, 1000], help="Set polling rate (Hz)")
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 4, 5, 6], help="Set active DPI stage (1-6)")
    parser.add_argument(
        "--set-dpi",
        nargs="+",
        type=int,
        metavar="DPI",
        help="Set DPI for stages 1..N (200..12800)",
    )
    parser.add_argument("--led-off", action="store_true", help="Turn mouse LED off")
    parser.add_argument(
        "--led-mode",
        type=int,
        choices=range(0, 14),
        metavar="0..13",
        help="Set LED mode index (0..13; 13=Off)",
    )
    parser.add_argument("--brightness", type=int, choices=range(0, 8), help="Set LED brightness (0..6 active, 7=off)")
    parser.add_argument("--speed", type=int, choices=range(0, 8), help="Set LED speed (0..7)")
    parser.add_argument("--led-color", metavar="#RRGGBB", help="Set primary/static LED RGB hex color")
    parser.add_argument("--profile", type=int, choices=[1, 2, 3, 4], help="Set active profile (1..4)")
    parser.add_argument("--symmetry", type=int, choices=[0, 1], help="Enable (1) or disable (0) LED symmetry")
    parser.add_argument(
        "--direction",
        type=int,
        choices=[0, 1, 2, 3],
        help="LED direction (0=Clockwise, 1=Anti Clockwise, 2=Two way, 3=Overwrite)",
    )
    parser.add_argument("--fire-time", type=int, metavar="MS", help="Rapid fire / double-click speed (1..255)")
    parser.add_argument("--debug", action="store_true", help="Print HID info and raw EEPROM hex dump")
    args = parser.parse_args()

    info = find_feature_interface()
    if not info:
        print("EvoFox Blaze mouse (VID 0x30FA, UsagePage 0xFF01) not detected.", file=sys.stderr)
        print(f"Supported DPI steps: {DPI_VALUES}", file=sys.stderr)
        return 1

    try:
        with EvoFoxMouseDevice(info) as dev:
            cfg, raw = dev.read_config()
            if args.debug:
                print(
                    f"[DEBUG] Path={info.path} UsagePage=0x{info.usage_page:04X} "
                    f"Usage=0x{info.usage:04X} FeatureLen={info.feature_report_len}"
                )
                print("[DEBUG] EEPROM before:", raw.hex(" "))
            changed = False

            if args.hz is not None:
                cfg.polling_rate_hz = args.hz
                changed = True
            if args.stage is not None:
                cfg.active_dpi_stage = args.stage - 1
                changed = True
            if args.set_dpi:
                for idx, val in enumerate(args.set_dpi[:6]):
                    cfg.dpi_stages[idx].dpi = snap_dpi(val)
                    cfg.dpi_stages[idx].enabled = True
                changed = True
            if args.led_off:
                cfg.led_mode = 13
                changed = True
            elif args.led_mode is not None:
                cfg.led_mode = args.led_mode
                changed = True
            if args.brightness is not None:
                cfg.led_brightness = args.brightness
                changed = True
            if args.speed is not None:
                cfg.led_speed = args.speed
                changed = True
            if args.led_color is not None:
                cfg.led_color = DpiStage.rgb4_from_hex(args.led_color)
                if cfg.led_user_colors:
                    cfg.led_user_colors[0] = cfg.led_color
                changed = True
            if args.profile is not None:
                cfg.active_profile = args.profile - 1
                changed = True
            if args.symmetry is not None:
                cfg.led_symmetry = bool(args.symmetry)
                changed = True
            if args.direction is not None:
                cfg.led_direction = args.direction
                changed = True
            if args.fire_time is not None:
                cfg.fire_time = max(1, min(255, args.fire_time))
                changed = True

            if changed:
                new_raw = dev.apply_config(cfg, raw, verify=True)
                print("Applied & verified changes in mouse EEPROM.")
                if args.debug:
                    print("[DEBUG] EEPROM after: ", new_raw.hex(" "))

            if args.status or not changed:
                mode_map = dict(LED_MODES)
                print(
                    f"Device: {info.product_name} ({info.vid:04X}:{info.pid:04X}) | "
                    f"Profile={PROFILE_NAMES[cfg.active_profile]}"
                )
                print(f"Polling Rate: {cfg.polling_rate_hz} Hz")
                print(f"Active Stage: {cfg.active_dpi_stage + 1}")
                for i, st in enumerate(cfg.dpi_stages, 1):
                    mark = "*" if (i - 1) == cfg.active_dpi_stage else " "
                    en = "ON " if st.enabled else "OFF"
                    print(f" {mark} Stage {i}: {st.dpi:5d} DPI [{en}] {st.hex_color()}")
                lr, lg, lb = cfg.led_color
                led_hx = f"#{lr * 17:02x}{lg * 17:02x}{lb * 17:02x}"
                dir_name = LED_DIRECTION_NAMES.get(cfg.led_direction or 0, "Clockwise")
                print(
                    f"LED: {mode_map.get(cfg.led_mode, cfg.led_mode)} | Color={led_hx} | "
                    f"Brightness={cfg.led_brightness}/6 | Speed={cfg.led_speed}/7 | "
                    f"Symmetry={bool(cfg.led_symmetry)} | Direction={dir_name}"
                )
    except (OSError, RuntimeError) as exc:
        print(f"Error communicating with mouse: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
