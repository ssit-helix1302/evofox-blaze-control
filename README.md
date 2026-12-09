# EvoFox Blaze Control (Windows & Linux)

A fast, lightweight, open-source configuration suite for the **EvoFox Blaze Programmable RGB Gaming Mouse** (`VID 0x30FA`, `PID 0x1440` / `0x1E01`).

Unlike the stock Windows-only utility, **EvoFox Blaze Control** starts instantly, runs natively on both **Windows** and **Linux**, provides both a modern GUI and a zero-dependency CLI, and writes all settings directly to the mouse's onboard EEPROM memory—so **no background service or tray daemon needs to stay running**.

---

## Screenshots

| Performance & DPI | Backlight RGB (Contextual) |
| :---: | :---: |
| ![Performance & DPI](docs/screenshots/performance-dpi.jpg) | ![Backlight RGB Comet Streak](docs/screenshots/rgb-comet-streak.jpg) |

| Button Remapping (8 Slots) | Macro Recorder & Step Editor |
| :---: | :---: |
| ![Button Remapping](docs/screenshots/buttons.jpg) | ![Macro Recorder and Step Editor](docs/screenshots/macros.jpg) |

<details>
<summary>More: Contextual RGB when LED Off is selected</summary>

![Backlight RGB LED Off](docs/screenshots/rgb-led-off.jpg)

</details>

---

## Features

- **Cross-Platform Native HID**: Uses pure Win32 HID (`ctypes`) on Windows and pure `hidraw` ioctls (`fcntl`) on Linux—no `libusb` or `hidapi` C extensions required.
- **4 Onboard Hardware Profiles**: Switch and customize `Office`, `Game I`, `Game II`, and `Media`.
- **Full 8-Button Remapping (`K1`–`K8`)**:
  - Standard mouse clicks, Double Click, and Rapid Fire (with adjustable interval `10–250 ms`)
  - DPI Loop / `+` / `-`, LED Loop / Mode Loop, Profile Switch, Fn, or Disable
  - 11 HID Media keys (Play/Pause, Volume, Track Skip, Mute, Calculator, etc.)
  - Predefined OS Shortcuts & Custom Keyboard Key/Modifier Combos (with live Key Capture)
  - Onboard Hardware Macros (`Loop While Held`, `Toggle On/Off`, `Repeat N Times`)
- **Performance & DPI Tuning**:
  - USB Polling Rate: `125`, `250`, `500`, `1000 Hz`
  - 6 toggleable DPI stages across all **23 hardware steps** (`200` to `12800 DPI`), each with a custom indicator LED color
  - Optional Windows OS pointer speed (`1–11`) and wheel scroll lines (`1–11`) adjustment
- **Contextual RGB Backlight Control**:
  - Supports all **14 lighting modes** (`0: DPI Breathing` through `13: LED Off`)
  - Dynamically shows only the controls active for the chosen mode (Brightness, Speed, 7-Color Cycle Palette, Symmetry, Direction, and per-button Reactive Triggers for `Button Response`)
- **Macro Recorder & Step Editor**: Record keyboard/mouse events with delays or build/reorder steps manually, compiled straight into mouse EEPROM (`0x400–0xF9F`).
- **Offline Editing & JSON Presets**: Edit, save, and load JSON presets even when the mouse is disconnected.
- **Zero-Dependency CLI (`cli.py`)**: Scriptable command-line tool using only Python's standard library.

---

## Supported Hardware Specifications

Verified against the official EvoFox Blaze Quick Start Guide and hardware EEPROM layout:

| Specification | Value |
| :--- | :--- |
| **USB VID / PID** | `0x30FA` : `0x1440` / `0x1E01` (Vendor HID `UsagePage=0xFF01`, `Usage=0x0001`) |
| **Buttons** | 8 Programmable Buttons (Left, Right, Middle, Forward, Backward, DPI `+`, DPI `-`, Fire) |
| **DPI Range** | `200` to `12800 DPI` (23 steps; factory stages: `600`, `1200`, `2400`, `4800`, `7200`, `12800`) |
| **Polling Rate** | `125`, `250`, `500` (default), `1000 Hz` |
| **Sensor Tracking** | `20g` Acceleration, `60 IPS`, `7000 FPS` |
| **Lighting** | 16M RGB (`4-bit` per channel hardware palette), 14 lighting modes |
| **Memory** | Onboard EEPROM (4 profiles + macro bytecode storage) |

---

## Using on Windows

### Option 1: Installable `.exe` or Portable `.exe` (Recommended)
1. Download `EvoFox-Blaze-Control-Setup.exe` (Windows Installer) or `EvoFox-Blaze-Control.exe` (Portable) from the **Releases** page.
2. Run the installer (or launch the portable `.exe` directly)—no Python installation required.
3. Plug in your EvoFox Blaze mouse. The header status pill will turn green (`Connected`), and clicking **Read** or **Apply** syncs directly with the mouse's onboard memory.

> **Note:** On Windows, **Apply** also supports updating Windows OS pointer speed and scroll wheel lines when **"Apply Windows Pointer Settings"** is checked.

### Option 2: Run from Source on Windows
Requires **Python 3.10+** (standard `tkinter` is included with the official Python installer).

```powershell
git clone https://github.com/<ssit-helix1302/evofox-blaze-control.git
cd evofox-blaze-control

pip install -r requirements.txt

# Launch the GUI
python app.py

# Or use the CLI (no external pip packages needed)
python cli.py --status
```

---

## Using on Linux

### Step 1: Grant Non-Root `hidraw` Permissions (One-Time Setup)
By default, Linux restricts `/dev/hidraw*` devices to `root`. Install the bundled `udev` rule once so the GUI and CLI work under your regular user account:

```bash
sudo cp 99-evofox-blaze.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Unplug and replug the mouse (or reboot) for the rule to take effect.

### Step 2A: Run via `.AppImage` (Recommended)
1. Download `EvoFox-Blaze-Control-x86_64.AppImage` from the **Releases** page.
2. Make it executable and launch it:

```bash
chmod +x EvoFox-Blaze-Control-*.AppImage
./EvoFox-Blaze-Control-*.AppImage
```

*(Everything—Python, Tkinter, CustomTkinter, and Pillow—is bundled inside the AppImage.)*

### Step 2B: Run from Source on Linux
1. Install Python 3 and Tkinter from your distro's package manager:
   - **Debian / Ubuntu / Mint**:
     ```bash
     sudo apt update && sudo apt install python3 python3-pip python3-tk python3-pil.imagetk
     ```
   - **Arch Linux**:
     ```bash
     sudo pacman -S python python-pip tk
     ```
   - **Fedora**:
     ```bash
     sudo dnf install python3 python3-pip python3-tkinter
     ```
2. Install Python packages and launch:
   ```bash
   git clone https://github.com/<your-username>/evofox-blaze-control.git
   cd evofox-blaze-control

   pip install -r requirements.txt
   python3 app.py
   ```

> **Note on Linux OS Pointer Settings:** The Windows-specific *Sensitivity* and *Scroll Lines* checkboxes are disabled on Linux because pointer acceleration/speed is managed by your desktop environment (X11/Wayland/libinput). All hardware mouse settings (DPI, polling rate, profiles, button bindings, RGB, and macros) flash to onboard EEPROM identically on Linux and Windows.

---

## CLI Usage (`cli.py`)

`cli.py` uses **only Python's standard library**—ideal for headless setups, shell scripts, or quick profile switches.

```bash
# Inspect current mouse configuration
python cli.py --status

# Set 1000 Hz polling rate, active profile 2 (Game I), and Comet Streak RGB
python cli.py --hz 1000 --profile 2 --led-mode 5 --symmetry 1 --direction 2

# Set DPI stages 1..4 and select stage 2
python cli.py --set-dpi 800 1200 2400 3200 --stage 2

# Set Static RGB color and brightness (0 = brightest .. 6 = dimmest)
python cli.py --led-mode 2 --led-color "#FF2200" --brightness 0

# Turn LED off
python cli.py --led-off

# Print HID interface path and raw EEPROM hex dump before/after
python cli.py --status --debug
```

---

## Building Installers & Packages from Source

All build scripts and CI workflows are included under `packaging/` and `.github/workflows/`.

### Windows (`.exe` & Setup Installer)
Requirements: Python 3.10+, `pip install pyinstaller`, and [Inno Setup 6](https://jrsoftware.org/isinfo.php) (optional, for the setup wizard).

```powershell
# Builds dist\EvoFox-Blaze-Control.exe and (if Inno Setup is installed) dist\EvoFox-Blaze-Control-Setup.exe
.\packaging\windows\build_windows.ps1
```

### Linux (`.AppImage`)
Requirements: Python 3.10+, `python3-tk`, `pip install pyinstaller`, `appimagetool` (auto-downloaded if missing, or installed on `PATH`), and `desktop-file-utils`.

```bash
chmod +x packaging/linux/build_appimage.sh
./packaging/linux/build_appimage.sh
```

The resulting `dist/EvoFox-Blaze-Control-x86_64.AppImage` works across modern Linux distributions.

### GitHub Actions Automated Releases
Pushing a version tag (for example `git tag v1.0.0 && git push origin v1.0.0`) automatically runs unit tests and builds both the Windows `.exe` / Setup Installer and the Linux `.AppImage`, publishing them to GitHub Releases.

---

## Running Tests

```bash
python -m unittest discover -v
```

Tests verify the DPI table encoding, EEPROM segment round-trips, 8-byte HID feature report packet chunking, macro bytecode compilation, JSON preset serialization, and Linux `sysfs` / `hidraw` report descriptor parsing.

---

## Project Structure

```text
evofox-blaze-control/
├── app.py                     # CustomTkinter desktop GUI
├── cli.py                     # Zero-dependency CLI configurator
├── protocol.py                # EEPROM memory map, encoders/decoders, macro compiler
├── hid_backend.py             # OS transport selector (Win32 HID vs. Linux hidraw)
├── hid_common.py              # Shared chunked EEPROM read/write/commit/verify layer
├── hid_win.py                 # Pure-ctypes Win32 HID & SPI pointer helpers
├── hid_linux.py               # Pure-stdlib sysfs & /dev/hidraw ioctl transport
├── test_protocol.py           # Unit tests
├── 99-evofox-blaze.rules      # Linux udev permissions rule
├── requirements.txt           # GUI dependencies (customtkinter, pillow)
├── assets/                    # App icon (.ico) and logo (.png)
├── docs/screenshots/          # UI screenshots used in README
├── packaging/                 # Windows (.spec, Inno Setup .iss) & Linux AppImage builders
└── .github/workflows/         # CI tests & multi-OS release workflow
```

---

## Credits & Acknowledgments

- **Amkette / EvoFox** ([amkette.com](https://www.amkette.com)) — Manufacturer of the EvoFox Blaze Programmable RGB Gaming Mouse, official Quick Start Guide specifications, and brand iconography.
- **Instant Microelectronics (Instant, Inc.)** — Creators of the mouse controller firmware and the original Windows driver software (`Gaming Mouse 3.0.exe`, Copyright © 2022 Instant, Inc.), from which the USB HID Feature Report `0x07` / `0x18` EEPROM protocol was analyzed for interoperability.
- **Open-Source Ecosystem**:
  - [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) for the modern dark-mode UI toolkit
  - [Pillow](https://python-pillow.org/) for image/icon handling
  - [PyInstaller](https://pyinstaller.org/), [Inno Setup](https://jrsoftware.org/isinfo.php), and [AppImageKit](https://github.com/AppImage/AppImageKit) for native Windows and Linux distribution packaging

---

## License

Released under the [MIT License](LICENSE). Hardware trademarks and original brand assets remain the property of their respective owners.
