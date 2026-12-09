"""EvoFox Blaze (Instant 0x30FA:0x1440 / 0x1E01) USB HID EEPROM protocol layer.

Built by studying the wire protocol of the official EvoFox Blaze Windows utility.
Every hardware read and write goes through HID Feature Report 0x07 on the vendor
interface (UsagePage=0xFF01, Usage=0x0001) using command 0x18 for EEPROM access.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional, Tuple

VID = 0x30FA
PIDS = (0x1440, 0x1E01)
FEATURE_USAGE_PAGE = 0xFF01
FEATURE_USAGE = 0x0001
REPORT_ID = 0x07
CMD_EEPROM = 0x18
DEFAULT_REPORT_LEN = 8
MAX_EEPROM_CHUNK = 8
MACRO_BASE_ADDR = 0x0400
MACRO_END_ADDR = 0x0FA0  # 0x400..0xF9F

# Default 7 color LED palette matching the factory preset (LED_USER0 through LED_USER6)
DEFAULT_LED_USER_COLORS: List[Tuple[int, int, int]] = [
    (15, 0, 0),    # Red
    (15, 15, 0),   # Yellow
    (0, 15, 0),    # Green
    (0, 15, 15),   # Cyan
    (0, 0, 15),    # Blue
    (15, 0, 15),   # Purple
    (15, 8, 0),    # Orange
]

# Exact 23 step DPI lookup table supported by the sensor firmware.
# Hardware code 0x0B is intentionally skipped by the firmware table.
DPI_TABLE: List[Tuple[int, int]] = [
    (200, 0x01),
    (400, 0x02),
    (600, 0x03),
    (800, 0x04),
    (1000, 0x05),
    (1200, 0x06),
    (1400, 0x07),
    (1600, 0x08),
    (1800, 0x09),
    (2000, 0x0A),
    (2400, 0x0C),
    (3200, 0x0D),
    (4000, 0x0E),
    (4800, 0x0F),
    (5600, 0x10),
    (6400, 0x11),
    (7200, 0x12),
    (8000, 0x13),
    (8800, 0x14),
    (9600, 0x15),
    (10400, 0x16),
    (11200, 0x17),
    (12800, 0x18),
]

DPI_VALUES: List[int] = [dpi for dpi, _ in DPI_TABLE]
DPI_TO_CODE = {dpi: code for dpi, code in DPI_TABLE}
CODE_TO_DPI = {code: dpi for dpi, code in DPI_TABLE}

# Polling rate mapping (1000 / (reg + 1) Hz) from 0x42bcaf..0x42bcee
POLLING_HZ_TO_REG = {
    125: 0x07,
    250: 0x03,
    500: 0x01,
    1000: 0x00,
}
REG_TO_POLLING_HZ = {v: k for k, v in POLLING_HZ_TO_REG.items()}

# LED modes from LanguageText.ini & 0x41bd1e..0x41bf55
LED_MODES = [
    (0, "DPI Breathing"),
    (1, "Cycle Breathing"),
    (2, "Light On (Static)"),
    (3, "Flowing Water"),
    (4, "Mono Water"),
    (5, "Comet Streak"),
    (6, "Neon"),
    (7, "Ambilight"),
    (8, "Flicker"),
    (9, "Star Trek"),
    (10, "Ripple"),
    (11, "Enraptured"),
    (12, "Button Response"),
    (13, "LED Off"),
]

# Verified contextual RGB subsettings supported by each LED mode (0 through 13)
LED_MODE_FEATURES: Dict[int, Dict[str, Any]] = {
    0: {"brightness": True, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    1: {"brightness": True, "speed": False, "colors": True, "symmetry": False, "directions": (), "reactive": False},
    2: {"brightness": False, "speed": True, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    3: {"brightness": True, "speed": True, "colors": True, "symmetry": True, "directions": (0, 1, 2, 3), "reactive": False},
    4: {"brightness": True, "speed": True, "colors": True, "symmetry": True, "directions": (0, 1, 2), "reactive": False},
    5: {"brightness": True, "speed": True, "colors": True, "symmetry": True, "directions": (0, 1, 2), "reactive": False},
    6: {"brightness": True, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    7: {"brightness": True, "speed": False, "colors": False, "symmetry": True, "directions": (0, 1), "reactive": False},
    8: {"brightness": True, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    9: {"brightness": False, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    10: {"brightness": True, "speed": False, "colors": False, "symmetry": False, "directions": (0, 1), "reactive": False},
    11: {"brightness": True, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
    12: {"brightness": False, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": True},
    13: {"brightness": False, "speed": False, "colors": False, "symmetry": False, "directions": (), "reactive": False},
}

LED_DIRECTION_NAMES: Dict[int, str] = {
    0: "Clockwise",
    1: "Anti Clockwise",
    2: "Two way",
    3: "Overwrite",
}

LED_REACT_TYPES: List[Tuple[int, str]] = [
    (0, "Ripple"),
    (1, "Wave"),
    (2, "Flash"),
    (3, "Single Key"),
]

PROFILE_NAMES: List[str] = ["Office", "Game I", "Game II", "Media"]

# Physical mouse buttons (K1 through K8) mapped to their hardware slot index (0..11) and default action
BUTTON_SLOTS: List[Tuple[str, str, int, int]] = [
    ("K1", "Left Click", 0, 0x01),
    ("K2", "Right Click", 1, 0x03),
    ("K3", "Middle Click", 2, 0x02),
    ("K4", "Forward", 3, 0x05),
    ("K5", "Backward", 4, 0x04),
    ("K7", "DPI - / Loop", 5, 0x06),
    ("K6", "DPI +", 7, 0x0B),
    ("K8", "Fire / Sniper", 8, 0x09),
]

# Built in single byte action codes (K_ACT 0x00..0x1A)
BASIC_ACTIONS: List[Tuple[str, str, int]] = [
    ("Mouse", "Left Click", 0x01),
    ("Mouse", "Right Click", 0x03),
    ("Mouse", "Middle Click", 0x02),
    ("Mouse", "Backward", 0x04),
    ("Mouse", "Forward", 0x05),
    ("Mouse", "Double Click", 0x08),
    ("Mouse", "Rapid Fire", 0x09),
    ("DPI & LED", "DPI Loop", 0x06),
    ("DPI & LED", "DPI +", 0x0B),
    ("DPI & LED", "DPI -", 0x0C),
    ("DPI & LED", "LED Loop", 0x15),
    ("DPI & LED", "Mode Loop", 0x0A),
    ("DPI & LED", "Fn", 0x14),
    ("DPI & LED", "Disable", 0x00),
    ("Profile Switch", "Profile 1 (Office)", 0x17),
    ("Profile Switch", "Profile 2 (Game I)", 0x18),
    ("Profile Switch", "Profile 3 (Game II)", 0x19),
    ("Profile Switch", "Profile 4 (Media)", 0x1A),
]

K_ACT_NAMES: Dict[int, str] = {k_act: name for _, name, k_act in BASIC_ACTIONS}
K_ACT_NAMES[0x07] = "Show Desktop"
K_ACT_NAMES[0x0D] = "Macro (While Held)"
K_ACT_NAMES[0x0E] = "Macro (Toggle)"
K_ACT_NAMES[0x0F] = "Media"
K_ACT_NAMES[0x10] = "Keyboard Shortcut"
K_ACT_NAMES[0x1E] = "Macro (Repeat N)"
K_ACT_NAMES[0x1F] = "Macro (Auto)"

# 16 bit HID Consumer Usage codes for media keys (K_ACT = 0x0F)
MEDIA_ACTIONS: List[Tuple[str, int]] = [
    ("Browser Home", 0x0223),
    ("Media Player", 0x0183),
    ("Mail", 0x018A),
    ("Volume +", 0x00E9),
    ("Volume -", 0x00EA),
    ("Previous Track", 0x00B6),
    ("Next Track", 0x00B5),
    ("Mute", 0x00E2),
    ("Play / Pause", 0x00CD),
    ("Calculator", 0x0192),
    ("Stop", 0x00B7),
]
MEDIA_USAGE_TO_NAME: Dict[int, str] = {code: name for name, code in MEDIA_ACTIONS}

# Predefined OS and productivity shortcuts: (label, mod_mask, hid_key, k_act)
# Modifiers bitmask: LCtrl=0x01, LShift=0x02, LAlt=0x04, LWin=0x08
SHORTCUT_ACTIONS: List[Tuple[str, int, int, int]] = [
    ("Show Desktop (Win+D)", 0x08, 0x07, 0x07),
    ("Copy (Ctrl+C)", 0x01, 0x06, 0x10),
    ("Paste (Ctrl+V)", 0x01, 0x19, 0x10),
    ("Cut (Ctrl+X)", 0x01, 0x1B, 0x10),
    ("Undo (Ctrl+Z)", 0x01, 0x1D, 0x10),
    ("Select All (Ctrl+A)", 0x01, 0x04, 0x10),
    ("Search (Ctrl+F)", 0x01, 0x09, 0x10),
    ("My Computer (Win+E)", 0x08, 0x08, 0x10),
    ("Lock PC (Win+L)", 0x08, 0x0F, 0x10),
    ("Close Window (Alt+F4)", 0x04, 0x3D, 0x10),
]

# USB HID Keyboard Usage IDs (0x04..0xE7) matching 0x414420
HID_KEY_CHOICES: List[Tuple[str, int]] = (
    [("(None)", 0x00)]
    + [(chr(ord("A") + i), 0x04 + i) for i in range(26)]
    + [("1", 0x1E), ("2", 0x1F), ("3", 0x20), ("4", 0x21), ("5", 0x22), ("6", 0x23), ("7", 0x24), ("8", 0x25), ("9", 0x26), ("0", 0x27)]
    + [("Enter", 0x28), ("Esc", 0x29), ("Backspace", 0x2A), ("Tab", 0x2B), ("Space", 0x2C)]
    + [("-", 0x2D), ("=", 0x2E), ("[", 0x2F), ("]", 0x30), ("\\", 0x31), (";", 0x33), ("'", 0x34), ("`", 0x35), (",", 0x36), (".", 0x37), ("/", 0x38)]
    + [(f"F{i}", 0x3A + (i - 1)) for i in range(1, 13)]
    + [("PrintScreen", 0x46), ("Insert", 0x49), ("Home", 0x4A), ("PageUp", 0x4B), ("Delete", 0x4C), ("End", 0x4D), ("PageDown", 0x4E)]
    + [("Right", 0x4F), ("Left", 0x50), ("Down", 0x51), ("Up", 0x52)]
    + [("Left Ctrl", 0xE0), ("Left Shift", 0xE1), ("Left Alt", 0xE2), ("Left Win", 0xE3)]
)
HID_CODE_TO_NAME: Dict[int, str] = {code: name for name, code in HID_KEY_CHOICES}

# Tkinter keysym (lowercase) to USB HID Keyboard Usage ID mapping
TK_KEYSYM_TO_HID: Dict[str, int] = {
    **{chr(ord("a") + i): 0x04 + i for i in range(26)},
    **{str(i): (0x27 if i == 0 else 0x1D + i) for i in range(10)},
    "return": 0x28, "kp_enter": 0x28, "escape": 0x29, "backspace": 0x2A,
    "tab": 0x2B, "space": 0x2C, "minus": 0x2D, "equal": 0x2E,
    "bracketleft": 0x2F, "bracketright": 0x30, "backslash": 0x31,
    "semicolon": 0x33, "apostrophe": 0x34, "grave": 0x35,
    "comma": 0x36, "period": 0x37, "slash": 0x38,
    **{f"f{i}": 0x3A + (i - 1) for i in range(1, 13)},
    "print": 0x46, "insert": 0x49, "home": 0x4A, "prior": 0x4B,
    "delete": 0x4C, "end": 0x4D, "next": 0x4E,
    "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52,
    "control_l": 0xE0, "control_r": 0xE0, "shift_l": 0xE1, "shift_r": 0xE1,
    "alt_l": 0xE2, "alt_r": 0xE2, "win_l": 0xE3, "super_l": 0xE3,
}

# Maps the 1..11 sensitivity slider to Windows SPI_SETMOUSESPEED (1..20)
SENSITIVITY_TO_SPI = {
    0: 0,
    1: 1,
    2: 2,
    3: 4,
    4: 6,
    5: 8,
    6: 10,
    7: 12,
    8: 14,
    9: 16,
    10: 18,
    11: 20,
}


@dataclass
class DpiStage:
    enabled: bool = True
    dpi: int = 800
    # 4 bit RGB channels (0..15) as stored directly in EEPROM nibbles
    r: int = 0
    g: int = 0
    b: int = 15

    def hex_color(self) -> str:
        return f"#{self.r * 17:02x}{self.g * 17:02x}{self.b * 17:02x}"

    @staticmethod
    def rgb4_from_hex(hex_str: str) -> Tuple[int, int, int]:
        h = hex_str.lstrip("#")
        if len(h) != 6:
            return (0, 0, 15)
        r8, g8, b8 = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (round(r8 / 17), round(g8 / 17), round(b8 / 17))


@dataclass
class ButtonBinding:
    k_act: int = 0x01
    k_type: int = 0
    mac_cor: int = 0
    hid_mods: int = 0       # bits: 1=Ctrl, 2=Shift, 4=Alt, 8=Win
    hid_key: int = 0        # USB HID keyboard usage ID
    media_usage: int = 0    # 16 bit consumer usage ID when k_act == 0x0F
    macro_index: int = -1   # Zero based index into MouseConfig.macros
    macro_repeat_mode: int = 0   # 0=While Held (0x0D), 1=Toggle (0x0E), 2=Repeat N (0x1E)
    macro_repeat_count: int = 1

    def to_slot_byte(self) -> int:
        return ((self.mac_cor & 0x03) << 6) | ((self.k_type & 0x07) << 5) | (self.k_act & 0x1F)

    @staticmethod
    def from_slot_byte(val: int) -> "ButtonBinding":
        return ButtonBinding(
            k_act=val & 0x1F,
            k_type=(val >> 5) & 0x01,
            mac_cor=(val >> 6) & 0x03,
        )

    def format_mods_and_key(self) -> str:
        parts = []
        if self.hid_mods & 0x01:
            parts.append("Ctrl")
        if self.hid_mods & 0x02:
            parts.append("Shift")
        if self.hid_mods & 0x04:
            parts.append("Alt")
        if self.hid_mods & 0x08:
            parts.append("Win")
        key_name = HID_CODE_TO_NAME.get(self.hid_key, f"0x{self.hid_key:02X}") if self.hid_key else ""
        if key_name:
            parts.append(key_name)
        return "+".join(parts) if parts else "Key (Unset)"

    def describe(self, macros: Optional[List["MacroDef"]] = None) -> str:
        if self.k_act == 0x0F:
            return f"Media: {MEDIA_USAGE_TO_NAME.get(self.media_usage, f'0x{self.media_usage:04X}')}"
        if self.k_act == 0x10:
            return f"Key: {self.format_mods_and_key()}"
        if self.k_act in (0x0D, 0x0E, 0x1E, 0x1F):
            m_name = f"Macro #{self.macro_index + 1}"
            if macros and 0 <= self.macro_index < len(macros):
                m_name = macros[self.macro_index].name
            mode_txt = {0: "Hold", 1: "Toggle", 2: f"x{self.macro_repeat_count}"}.get(
                self.macro_repeat_mode, "Hold"
            )
            return f"Macro: {m_name} ({mode_txt})"
        return K_ACT_NAMES.get(self.k_act, f"Action 0x{self.k_act:02X}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "k_act": self.k_act,
            "k_type": self.k_type,
            "mac_cor": self.mac_cor,
            "hid_mods": self.hid_mods,
            "hid_key": self.hid_key,
            "media_usage": self.media_usage,
            "macro_index": self.macro_index,
            "macro_repeat_mode": self.macro_repeat_mode,
            "macro_repeat_count": self.macro_repeat_count,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ButtonBinding":
        return ButtonBinding(
            k_act=int(d.get("k_act", 0x01)),
            k_type=int(d.get("k_type", 0)),
            mac_cor=int(d.get("mac_cor", 0)),
            hid_mods=int(d.get("hid_mods", 0)),
            hid_key=int(d.get("hid_key", 0)),
            media_usage=int(d.get("media_usage", 0)),
            macro_index=int(d.get("macro_index", -1)),
            macro_repeat_mode=int(d.get("macro_repeat_mode", 0)),
            macro_repeat_count=int(d.get("macro_repeat_count", 1)),
        )


@dataclass
class MacroStep:
    kind: str  # "key_down", "key_up", "mouse_down", "mouse_up", "delay"
    code: int = 0       # HID key usage for key_*, 1=Left/2=Right/3=Middle for mouse_*
    delay_ms: int = 20  # ms delay
    label: str = ""

    def display_text(self) -> str:
        if self.kind == "delay":
            return f"Delay {self.delay_ms} ms"
        if self.kind in ("key_down", "key_up"):
            nm = self.label or HID_CODE_TO_NAME.get(self.code, f"0x{self.code:02X}")
            arrow = "DOWN" if self.kind == "key_down" else "UP"
            return f"Key {nm} [{arrow}]"
        if self.kind in ("mouse_down", "mouse_up"):
            m_map = {1: "Mouse Left", 2: "Mouse Right", 3: "Mouse Middle"}
            nm = m_map.get(self.code, f"Mouse #{self.code}")
            arrow = "DOWN" if self.kind == "mouse_down" else "UP"
            return f"{nm} [{arrow}]"
        return f"{self.kind} ({self.code})"

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "code": self.code, "delay_ms": self.delay_ms, "label": self.label}

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "MacroStep":
        return MacroStep(
            kind=str(d.get("kind", "delay")),
            code=int(d.get("code", 0)),
            delay_ms=int(d.get("delay_ms", 20)),
            label=str(d.get("label", "")),
        )


@dataclass
class MacroDef:
    name: str = "Macro 1"
    repeat_mode: int = 0      # 0=While Held, 1=Toggle, 2=Repeat N
    repeat_count: int = 1
    steps: List[MacroStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "repeat_mode": self.repeat_mode,
            "repeat_count": self.repeat_count,
            "steps": [s.to_dict() for s in self.steps],
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "MacroDef":
        return MacroDef(
            name=str(d.get("name", "Macro")),
            repeat_mode=int(d.get("repeat_mode", 0)),
            repeat_count=max(1, int(d.get("repeat_count", 1))),
            steps=[MacroStep.from_dict(s) for s in d.get("steps", [])],
        )


def default_profile_slots() -> List[ButtonBinding]:
    """Return 12 hardware button slots initialized to factory defaults."""
    base_bytes = [0x01, 0x03, 0x02, 0x05, 0x04, 0x06, 0x0F, 0x0B, 0x09, 0x00, 0x00, 0x00]
    slots = [ButtonBinding.from_slot_byte(b) for b in base_bytes]
    # Rapid fire uses fire_time by default; slot 6 (0x0F) media defaults to Mute if unassigned
    slots[6].media_usage = 0x00E2
    return slots


def default_profiles() -> List[List[ButtonBinding]]:
    """Return 4 profiles x 12 hardware button slots."""
    return [default_profile_slots() for _ in range(4)]


@dataclass
class MouseConfig:
    active_profile: int = 0  # 0..3
    polling_rate_hz: int = 500  # 125, 250, 500, 1000
    active_dpi_stage: int = 1  # 0..5 (zero indexed)
    dpi_stages: List[DpiStage] = field(
        default_factory=lambda: [
            DpiStage(True, 600, 0, 0, 15),
            DpiStage(True, 1200, 15, 15, 0),
            DpiStage(True, 2400, 0, 15, 0),
            DpiStage(True, 4800, 15, 0, 15),
            DpiStage(True, 7200, 0, 15, 15),
            DpiStage(True, 12800, 15, 0, 0),
        ]
    )
    led_mode: int = 7  # 0..13 (default Ambilight)
    led_brightness: int = 0  # 0..6 active (0=brightest in config.ini), 7=off
    led_speed: int = 3  # 0..7 (LED_CYCTIME)
    led_color: Tuple[int, int, int] = (15, 0, 0)  # Primary/USER0 4 bit RGB (0..15)
    led_color_mask: int = 0x7F  # CYC_7COL_EN (bits 0..6)
    # Optional Windows OS settings
    os_sensitivity: int = 6  # 1..11 (6 = 1:1 / SPI 10)
    os_scroll_lines: int = 3  # 1..11
    # Extended RGB & button/macro settings (Optional when unset preserves base EEPROM bytes)
    led_user_colors: Optional[List[Tuple[int, int, int]]] = None  # 7 RGB tuples USER0..6
    led_symmetry: Optional[bool] = None
    led_direction: Optional[int] = None      # 0=Clockwise, 1=Anti Clockwise, 2=Two way, 3=Overwrite
    led_single_color: Optional[bool] = None
    react_enabled: Optional[List[bool]] = None  # 8 toggles for K1..K8
    react_types: Optional[List[int]] = None     # 8 react modes (0..3) for K1..K8
    fire_time: Optional[int] = None             # Rapid fire and double click interval in ms (0..255)
    profiles: Optional[List[List[ButtonBinding]]] = None  # 4 x 12 button slots
    macros: List[MacroDef] = field(default_factory=list)

    def ensure_extended(self) -> None:
        """Populate any unset extended fields with factory defaults."""
        if self.led_user_colors is None or len(self.led_user_colors) < 7:
            colors = list(DEFAULT_LED_USER_COLORS)
            colors[0] = self.led_color
            self.led_user_colors = colors
        if self.led_symmetry is None:
            self.led_symmetry = False
        if self.led_direction is None:
            self.led_direction = 0
        if self.led_single_color is None:
            self.led_single_color = False
        if self.react_enabled is None or len(self.react_enabled) < 8:
            self.react_enabled = [True] * 8
        if self.react_types is None or len(self.react_types) < 8:
            self.react_types = [0] * 8
        if self.fire_time is None:
            self.fire_time = 50
        if self.profiles is None or len(self.profiles) < 4:
            self.profiles = default_profiles()


def default_eeprom_image() -> bytearray:
    """Return a clean 64 byte (0x00..0x3F) baseline EEPROM image matching factory defaults."""
    mem = bytearray(0x40)
    # 0x00..0x07 Header
    mem[0x00] = 0x5A
    mem[0x01] = 0x03
    mem[0x02] = 0xA5
    mem[0x03] = 0x40
    mem[0x04] = 0x14
    mem[0x05] = 0xFA
    mem[0x06] = 0x30
    mem[0x07] = 0x10
    # 0x08..0x10 Default buttons (Office/Config0)
    default_buttons = [0x01, 0x03, 0x02, 0x05, 0x04, 0x06, 0x0F, 0x0E, 0x0E]
    mem[0x08:0x11] = bytes(default_buttons)
    mem[0x14] = 0x08
    mem[0x1A] = 0x32  # FIRE_TIME = 50
    mem[0x1B] = 0x00
    mem[0x1C] = 0xF0  # LED_TYPE=7, LED_BRIGHT=0
    mem[0x1D] = 0xFF  # LED_USER_COLOR=1 + all 7 cycle colors
    # 0x20..0x31 high nibbles: USER0..5 RGB from config.ini
    for idx in range(6):
        ur, ug, ub = DEFAULT_LED_USER_COLORS[idx]
        base_off = 0x20 + idx * 3
        mem[base_off + 0] = (ur & 0x0F) << 4
        mem[base_off + 1] = (ug & 0x0F) << 4
        mem[base_off + 2] = (ub & 0x0F) << 4
    mem[0x3A] = 0x07  # Ambilight
    ur6, ug6, ub6 = DEFAULT_LED_USER_COLORS[6]
    mem[0x3E] = ((ur6 & 0x0F) << 4) | (ug6 & 0x0F)
    mem[0x3F] = 0x30 | (ub6 & 0x0F)  # LED_CYCTIME=3, User6 B=0
    return encode_eeprom_config(bytes(mem), MouseConfig())


def default_full_eeprom_image() -> bytearray:
    """Return a factory 4096 byte (0x1000) EEPROM baseline image."""
    mem = bytearray(0x1000)
    mem[0x00:0x40] = default_eeprom_image()
    prof = [b.to_slot_byte() for b in default_profile_slots()]
    mem[0x43] = 0x6E
    mem[0x44:0x50] = bytes(prof)
    mem[0x50:0x5C] = bytes(prof)
    mem[0x60:0x6C] = bytes(prof)
    mem[0x6E] = MACRO_BASE_ADDR & 0xFF
    mem[0x6F] = (MACRO_BASE_ADDR >> 8) & 0xFF
    return mem


def snap_dpi(dpi: int) -> int:
    """Snap any DPI integer to the closest supported hardware DPI step."""
    return min(DPI_VALUES, key=lambda v: abs(v - dpi))


def _encode_delay_chunks(ms: int) -> List[int]:
    """Split a millisecond delay into hardware <=0x7F tick chunks."""
    ticks = max(1, int(ms))
    out: List[int] = []
    while ticks > 0x7F:
        out.extend([0x7F, 0x00])
        ticks -= 0x7F
    out.append(ticks & 0x7F)
    return out


def compile_macro_bytecode(macro: MacroDef) -> bytes:
    """Compile a MacroDef into firmware EEPROM bytecode (0x400..0xF9F)."""
    buf = bytearray()
    for step in macro.steps:
        if step.kind == "delay":
            buf.extend(_encode_delay_chunks(step.delay_ms))
        elif step.kind in ("key_down", "key_up"):
            flag = 0x81 if step.kind == "key_down" else 0x01
            usage = step.code & 0xFF
            buf.extend([0xF6, flag, usage])
            if step.delay_ms > 0:
                buf.extend(_encode_delay_chunks(step.delay_ms))
        elif step.kind in ("mouse_down", "mouse_up"):
            btn_mask = 1 << max(0, min(2, int(step.code) - 1))
            flag = (0x80 | btn_mask) if step.kind == "mouse_down" else btn_mask
            buf.extend([0xF6, flag, 0x00])
            if step.delay_ms > 0:
                buf.extend(_encode_delay_chunks(step.delay_ms))
    buf.append(0x00)
    return bytes(buf)


def encode_eeprom_config(base_mem: bytes, cfg: MouseConfig) -> bytearray:
    """Patch MouseConfig fields into a 64 byte EEPROM image while preserving unrelated bytes."""
    mem = bytearray(base_mem[:0x40].ljust(0x40, b"\x00"))

    # 0x01: Active profile (bits 6:5) | low bits (0x03)
    mem[0x01] = ((cfg.active_profile & 0x03) << 5) | (mem[0x01] & 0x1F or 0x03)

    # 0x08..0x10: Active profile buttons slots 0..8 when profiles explicitly supplied
    if cfg.profiles is not None and 0 <= cfg.active_profile < len(cfg.profiles):
        prof_slots = cfg.profiles[cfg.active_profile]
        for s_idx in range(min(9, len(prof_slots))):
            mem[0x08 + s_idx] = prof_slots[s_idx].to_slot_byte()

    # DPI codes (6 stages)
    codes = [DPI_TO_CODE[snap_dpi(s.dpi)] for s in cfg.dpi_stages[:6]]
    while len(codes) < 6:
        codes.append(0x04)

    # 0x13: bit 4 of each DPI code (stages 0..5)
    high_bits = 0
    for idx, code in enumerate(codes):
        if code & 0x10:
            high_bits |= 1 << idx
    mem[0x13] = high_bits

    # 0x15..0x17: low 4 bits of DPI codes packed in pairs
    mem[0x15] = ((codes[0] & 0x0F) << 4) | (codes[1] & 0x0F)
    mem[0x16] = ((codes[2] & 0x0F) << 4) | (codes[3] & 0x0F)
    mem[0x17] = ((codes[4] & 0x0F) << 4) | (codes[5] & 0x0F)

    # 0x18: active DPI stage (0..5) | 0x18
    mem[0x18] = (cfg.active_dpi_stage & 0x07) | 0x18

    # 0x19: 6 bit DPI stage enable mask (keep at least one stage active)
    en_mask = 0
    for idx, st in enumerate(cfg.dpi_stages[:6]):
        if st.enabled:
            en_mask |= 1 << idx
    if en_mask == 0:
        en_mask = 1 << (cfg.active_dpi_stage & 0x07)
    mem[0x19] = en_mask

    # 0x1A: fire_time (Rapid Fire / Double Click interval)
    if cfg.fire_time is not None:
        mem[0x1A] = max(1, min(255, int(cfg.fire_time))) & 0xFF

    # 0x1C & 0x33 bit 7: LED mode, Button Response flag, and brightness level
    if cfg.led_mode == 13:
        # LED Off keeps previous base mode <= 11 and forces brightness = 7
        prev_mode = ((mem[0x1C] >> 4) & 0x07) | (0x08 if (mem[0x33] & 0x80) else 0)
        hw_mode = prev_mode if prev_mode <= 11 else 7
        btn_react_flag = 0
        bright = 7
    elif cfg.led_mode == 12:
        # Button Response sets hw_mode=1 with bit 3 enabled
        hw_mode = 1
        btn_react_flag = 1
        bright = max(0, min(6, int(cfg.led_brightness)))
    else:
        hw_mode = max(0, min(11, int(cfg.led_mode)))
        btn_react_flag = 0
        bright = max(0, min(6, int(cfg.led_brightness)))

    mem[0x1C] = 0x80 | ((hw_mode & 0x07) << 4) | (btn_react_flag << 3) | (bright & 0x07)
    if hw_mode & 0x08:
        mem[0x33] |= 0x80
    else:
        mem[0x33] &= 0x7F

    # 0x1D: LED_USER_COLOR=1 (bit 7) + CYC_7COL_EN (bits 0..6) (0x423957..0x423e23)
    cyc_mask = cfg.led_color_mask & 0x7F
    if cyc_mask == 0:
        cyc_mask = 0x7F
    mem[0x1D] = 0x80 | cyc_mask

    # 0x1E: Polling rate register
    mem[0x1E] = POLLING_HZ_TO_REG.get(cfg.polling_rate_hz, 0x01)

    # 0x20..0x31: DPI stage colors in low nibble; preserve high nibble user colors 1..5
    for idx in range(6):
        st = cfg.dpi_stages[idx] if idx < len(cfg.dpi_stages) else DpiStage()
        base_off = 0x20 + idx * 3
        mem[base_off + 0] = (mem[base_off + 0] & 0xF0) | (st.r & 0x0F)
        mem[base_off + 1] = (mem[base_off + 1] & 0xF0) | (st.g & 0x0F)
        mem[base_off + 2] = (mem[base_off + 2] & 0xF0) | (st.b & 0x0F)

    # 0x20..0x31 & 0x3E..0x3F: USER0..6 RGB colors
    if cfg.led_user_colors is not None and len(cfg.led_user_colors) >= 7:
        for uidx in range(6):
            ur, ug, ub = cfg.led_user_colors[uidx]
            base_off = 0x20 + uidx * 3
            mem[base_off + 0] = ((ur & 0x0F) << 4) | (mem[base_off + 0] & 0x0F)
            mem[base_off + 1] = ((ug & 0x0F) << 4) | (mem[base_off + 1] & 0x0F)
            mem[base_off + 2] = ((ub & 0x0F) << 4) | (mem[base_off + 2] & 0x0F)
        ur6, ug6, ub6 = cfg.led_user_colors[6]
        mem[0x3E] = ((ur6 & 0x0F) << 4) | (ug6 & 0x0F)
        mem[0x3F] = ((cfg.led_speed & 0x07) << 4) | (ub6 & 0x0F)
    else:
        # Preserve USER1..6, update USER0 (primary/static) from cfg.led_color
        lr, lg, lb = cfg.led_color
        mem[0x20] = ((lr & 0x0F) << 4) | (mem[0x20] & 0x0F)
        mem[0x21] = ((lg & 0x0F) << 4) | (mem[0x21] & 0x0F)
        mem[0x22] = ((lb & 0x0F) << 4) | (mem[0x22] & 0x0F)
        spd = cfg.led_speed & 0x07
        mem[0x3F] = (spd << 4) | (mem[0x3F] & 0x0F)

    # 0x3A: ((single_color & 1) << 7) | ((symmetry & 1) << 6) | ((direction & 3) << 4) | (mode & 0x0F)
    if (
        cfg.led_symmetry is not None
        or cfg.led_direction is not None
        or cfg.led_single_color is not None
    ):
        single = 1 if cfg.led_single_color else 0
        sym = 1 if cfg.led_symmetry else 0
        direction = (cfg.led_direction or 0) & 0x03
        mode_3a = hw_mode if cfg.led_mode == 13 else (cfg.led_mode & 0x0F)
        mem[0x3A] = (single << 7) | (sym << 6) | (direction << 4) | mode_3a

    return mem


def encode_full_eeprom(
    base_mem: bytes, cfg: MouseConfig, include_macros: bool = True
) -> Tuple[bytearray, List[Tuple[int, bytes]]]:
    """Encode full EEPROM (0x00..0x9F, 0xA0..0x2CF, 0x400..0xF9F) and return dirty 8 byte aligned segments."""
    total_len = max(0x1000, len(base_mem))
    mem = bytearray(base_mem.ljust(total_len, b"\x00"))
    mem[0x00:0x40] = encode_eeprom_config(mem[0x00:0x40], cfg)

    # Reactive LED key bytes 0x98..0x9F (2 keys per byte, 3 bit code per slot 1..11)
    if cfg.react_enabled is not None and cfg.react_types is not None:
        slot_vals = [0] * 12
        for idx, (_kid, _lbl, hw_slot, _def) in enumerate(BUTTON_SLOTS):
            en = cfg.react_enabled[idx] if idx < len(cfg.react_enabled) else True
            rtype = cfg.react_types[idx] if idx < len(cfg.react_types) else 0
            slot_vals[hw_slot] = ((rtype & 0x03) + 1) if en else 0
        for pair_idx in range(5):
            a = slot_vals[pair_idx * 2] & 0x07
            b = slot_vals[pair_idx * 2 + 1] & 0x07
            mem[0x98 + pair_idx] = (b << 3) | a
        mem[0x9D] = slot_vals[10] & 0x07
        mem[0x9E] = 0x00
        mem[0x9F] = 0x00

    # Profiles & extended key records (0x40..0x6F, 0xA0..0x2CF, 0x400..0xF9F)
    dirty_extended = False
    macro_end_used = MACRO_BASE_ADDR
    if cfg.profiles is not None:
        dirty_extended = True
        bank_bases = {0: 0x44, 1: 0x50, 2: 0x60}
        mem[0x40] = 0x00
        mem[0x41] = 0x00
        mem[0x42] = 0x00
        mem[0x43] = 0x6E
        for p_idx, b_addr in bank_bases.items():
            slots = cfg.profiles[p_idx] if p_idx < len(cfg.profiles) else default_profile_slots()
            for s_idx in range(12):
                mem[b_addr + s_idx] = slots[s_idx].to_slot_byte() if s_idx < len(slots) else 0

        # Macro bytecode pool 0x400..0xF9F + pointer table 0x6E..0x7B
        macro_offsets: Dict[int, int] = {}
        cursor = MACRO_BASE_ADDR
        if include_macros and cfg.macros:
            for m_idx, mdef in enumerate(cfg.macros):
                bytecode = compile_macro_bytecode(mdef)
                if cursor + len(bytecode) <= MACRO_END_ADDR:
                    macro_offsets[m_idx] = cursor
                    mem[cursor : cursor + len(bytecode)] = bytecode
                    cursor += len(bytecode)
        macro_end_used = cursor

        mem[0x6E] = MACRO_BASE_ADDR & 0xFF
        mem[0x6F] = (MACRO_BASE_ADDR >> 8) & 0xFF
        ptr_idx = 1

        # 0xA0..0x2CF: 4 profiles x 14 keys x 10 bytes
        for p_idx in range(4):
            slots = cfg.profiles[p_idx] if p_idx < len(cfg.profiles) else default_profile_slots()
            for k_idx in range(14):
                rec_off = 0xA0 + (p_idx * 14 + k_idx) * 10
                mem[rec_off : rec_off + 10] = b"\x00" * 10
                if k_idx < len(slots):
                    b = slots[k_idx]
                    mem[rec_off + 0] = b.to_slot_byte()
                    mem[rec_off + 1] = (cfg.fire_time or 50) & 0xFF
                    if b.k_act == 0x10:  # Keyboard key/combo
                        mem[rec_off + 2] = b.hid_mods & 0x0F
                        mem[rec_off + 3] = b.hid_key & 0xFF
                    elif b.k_act == 0x0F:  # Media 16 bit usage
                        mem[rec_off + 2] = b.media_usage & 0xFF
                        mem[rec_off + 3] = (b.media_usage >> 8) & 0xFF
                    elif b.k_act in (0x0D, 0x0E, 0x1E, 0x1F) and b.macro_index in macro_offsets:
                        m_off = macro_offsets[b.macro_index]
                        mem[rec_off + 2] = b.macro_repeat_mode & 0x03
                        mem[rec_off + 3] = max(1, min(255, b.macro_repeat_count))
                        mem[rec_off + 4] = m_off & 0xFF
                        mem[rec_off + 5] = (m_off >> 8) & 0xFF
                        if 0x6E + ptr_idx * 2 + 1 < 0x80:
                            mem[0x6E + ptr_idx * 2] = m_off & 0xFF
                            mem[0x6E + ptr_idx * 2 + 1] = (m_off >> 8) & 0xFF
                            ptr_idx += 1

    # Assemble flash write segments in <= 8 byte aligned ranges
    segments: List[Tuple[int, bytes]] = [(0x01, bytes([mem[0x01]]))]
    if dirty_extended:
        segments.append((0x08, bytes(mem[0x08:0x78])))
        segments.append((0x98, bytes(mem[0x98:0xA0])))
        segments.append((0xA0, bytes(mem[0xA0:0x2D0])))
        if include_macros and macro_end_used > MACRO_BASE_ADDR:
            aligned_len = ((macro_end_used - MACRO_BASE_ADDR) + 7) & ~7
            segments.append((MACRO_BASE_ADDR, bytes(mem[MACRO_BASE_ADDR : MACRO_BASE_ADDR + aligned_len])))
    else:
        segments.append((0x08, bytes(mem[0x08:0x40])))
        if cfg.led_mode == 12 and cfg.react_enabled is not None:
            segments.append((0x98, bytes(mem[0x98:0xA0])))

    return mem, segments


def decode_eeprom_config(mem: bytes) -> MouseConfig:
    """Decode a 64 byte or full EEPROM image into MouseConfig."""
    if len(mem) < 0x40:
        mem = mem.ljust(0x40, b"\x00")

    active_profile = (mem[0x01] >> 5) & 0x03
    high_bits = mem[0x13]
    low_pairs = [
        (mem[0x15] >> 4) & 0x0F,
        mem[0x15] & 0x0F,
        (mem[0x16] >> 4) & 0x0F,
        mem[0x16] & 0x0F,
        (mem[0x17] >> 4) & 0x0F,
        mem[0x17] & 0x0F,
    ]
    en_mask = mem[0x19]
    active_dpi_stage = mem[0x18] & 0x07
    if active_dpi_stage > 5:
        active_dpi_stage = 0

    stages: List[DpiStage] = []
    for idx in range(6):
        code = low_pairs[idx] | (0x10 if (high_bits & (1 << idx)) else 0)
        dpi = CODE_TO_DPI.get(code, 800)
        base_off = 0x20 + idx * 3
        r = mem[base_off + 0] & 0x0F
        g = mem[base_off + 1] & 0x0F
        b = mem[base_off + 2] & 0x0F
        stages.append(DpiStage(enabled=bool(en_mask & (1 << idx)), dpi=dpi, r=r, g=g, b=b))

    polling_hz = REG_TO_POLLING_HZ.get(mem[0x1E], 500)
    fire_time = mem[0x1A] if mem[0x1A] > 0 else 50
    bright_raw = mem[0x1C] & 0x07
    if bright_raw == 7:
        led_mode = 13
        led_brightness = 7
    elif (mem[0x1C] & 0x08) and (((mem[0x1C] >> 4) & 0x07) == 1) and not (mem[0x33] & 0x80):
        led_mode = 12
        led_brightness = bright_raw
    else:
        led_mode = ((mem[0x1C] >> 4) & 0x07) | (0x08 if (mem[0x33] & 0x80) else 0)
        if led_mode > 11:
            led_mode = 7
        led_brightness = bright_raw

    led_speed = (mem[0x3F] >> 4) & 0x07
    user_colors: List[Tuple[int, int, int]] = []
    for uidx in range(6):
        base_off = 0x20 + uidx * 3
        user_colors.append(
            ((mem[base_off + 0] >> 4) & 0x0F, (mem[base_off + 1] >> 4) & 0x0F, (mem[base_off + 2] >> 4) & 0x0F)
        )
    user_colors.append(((mem[0x3E] >> 4) & 0x0F, mem[0x3E] & 0x0F, mem[0x3F] & 0x0F))
    led_color = user_colors[0]

    led_color_mask = mem[0x1D] & 0x7F
    if led_color_mask == 0:
        led_color_mask = 0x7F

    led_single_color = bool(mem[0x3A] & 0x80)
    led_symmetry = bool(mem[0x3A] & 0x40)
    led_direction = (mem[0x3A] >> 4) & 0x03

    profiles: Optional[List[List[ButtonBinding]]] = None
    react_enabled: Optional[List[bool]] = None
    react_types: Optional[List[int]] = None

    if len(mem) >= 0xA0:
        profiles = default_profiles()
        bank_bases = {0: 0x44, 1: 0x50, 2: 0x60}
        for p_idx, b_addr in bank_bases.items():
            for s_idx in range(12):
                profiles[p_idx][s_idx] = ButtonBinding.from_slot_byte(mem[b_addr + s_idx])
        # Active slots 0..8 from 0x08..0x10 take priority for active_profile if populated
        if any(mem[0x08:0x11]):
            for s_idx in range(9):
                profiles[active_profile][s_idx] = ButtonBinding.from_slot_byte(mem[0x08 + s_idx])

        # Decode 0xA0..0x2CF extended key records if present
        if len(mem) >= 0x2D0:
            for p_idx in range(4):
                for s_idx in range(12):
                    rec_off = 0xA0 + (p_idx * 14 + s_idx) * 10
                    slot_b = mem[rec_off]
                    if slot_b != 0 or profiles[p_idx][s_idx].k_act == 0:
                        b = profiles[p_idx][s_idx]
                        if b.k_act == 0x10:
                            b.hid_mods = mem[rec_off + 2] & 0x0F
                            b.hid_key = mem[rec_off + 3] & 0xFF
                        elif b.k_act == 0x0F:
                            b.media_usage = mem[rec_off + 2] | (mem[rec_off + 3] << 8)
                        elif b.k_act in (0x0D, 0x0E, 0x1E, 0x1F):
                            b.macro_repeat_mode = mem[rec_off + 2] & 0x03
                            b.macro_repeat_count = max(1, mem[rec_off + 3])

        # Decode reactive 0x98..0x9F
        slot_vals = [0] * 12
        for pair_idx in range(5):
            byte_val = mem[0x98 + pair_idx]
            slot_vals[pair_idx * 2] = byte_val & 0x07
            slot_vals[pair_idx * 2 + 1] = (byte_val >> 3) & 0x07
        slot_vals[10] = mem[0x9D] & 0x07
        react_enabled = []
        react_types = []
        for _kid, _lbl, hw_slot, _def in BUTTON_SLOTS:
            v = slot_vals[hw_slot]
            react_enabled.append(v > 0)
            react_types.append(max(0, min(3, v - 1)) if v > 0 else 0)

    return MouseConfig(
        active_profile=active_profile,
        polling_rate_hz=polling_hz,
        active_dpi_stage=active_dpi_stage,
        dpi_stages=stages,
        led_mode=led_mode,
        led_brightness=led_brightness,
        led_speed=led_speed,
        led_color=led_color,
        led_color_mask=led_color_mask,
        led_user_colors=user_colors,
        led_symmetry=led_symmetry,
        led_direction=led_direction,
        led_single_color=led_single_color,
        fire_time=fire_time,
        profiles=profiles,
        react_enabled=react_enabled,
        react_types=react_types,
    )


def save_preset_json(path: str, cfg: MouseConfig) -> None:
    """Serialize full MouseConfig (profiles, DPI, RGB, macros, OS settings) to JSON."""
    cfg_copy = MouseConfig(
        active_profile=cfg.active_profile,
        polling_rate_hz=cfg.polling_rate_hz,
        active_dpi_stage=cfg.active_dpi_stage,
        dpi_stages=cfg.dpi_stages,
        led_mode=cfg.led_mode,
        led_brightness=cfg.led_brightness,
        led_speed=cfg.led_speed,
        led_color=cfg.led_color,
        led_color_mask=cfg.led_color_mask,
        os_sensitivity=cfg.os_sensitivity,
        os_scroll_lines=cfg.os_scroll_lines,
        led_user_colors=cfg.led_user_colors,
        led_symmetry=cfg.led_symmetry,
        led_direction=cfg.led_direction,
        led_single_color=cfg.led_single_color,
        react_enabled=cfg.react_enabled,
        react_types=cfg.react_types,
        fire_time=cfg.fire_time,
        profiles=cfg.profiles,
        macros=cfg.macros,
    )
    cfg_copy.ensure_extended()
    payload = {
        "version": 2,
        "active_profile": cfg_copy.active_profile,
        "polling_rate_hz": cfg_copy.polling_rate_hz,
        "active_dpi_stage": cfg_copy.active_dpi_stage,
        "dpi_stages": [
            {"enabled": s.enabled, "dpi": s.dpi, "r": s.r, "g": s.g, "b": s.b}
            for s in cfg_copy.dpi_stages
        ],
        "led_mode": cfg_copy.led_mode,
        "led_brightness": cfg_copy.led_brightness,
        "led_speed": cfg_copy.led_speed,
        "led_color": list(cfg_copy.led_color),
        "led_color_mask": cfg_copy.led_color_mask,
        "led_user_colors": [list(c) for c in (cfg_copy.led_user_colors or DEFAULT_LED_USER_COLORS)],
        "led_symmetry": bool(cfg_copy.led_symmetry),
        "led_direction": int(cfg_copy.led_direction or 0),
        "led_single_color": bool(cfg_copy.led_single_color),
        "react_enabled": list(cfg_copy.react_enabled or [True] * 8),
        "react_types": list(cfg_copy.react_types or [0] * 8),
        "fire_time": int(cfg_copy.fire_time or 50),
        "os_sensitivity": cfg_copy.os_sensitivity,
        "os_scroll_lines": cfg_copy.os_scroll_lines,
        "profiles": [[b.to_dict() for b in p] for p in (cfg_copy.profiles or default_profiles())],
        "macros": [m.to_dict() for m in cfg_copy.macros],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def load_preset_json(path: str) -> MouseConfig:
    """Load MouseConfig from v1 or v2 JSON preset."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    stages = [
        DpiStage(
            enabled=bool(s.get("enabled", True)),
            dpi=snap_dpi(int(s.get("dpi", 800))),
            r=int(s.get("r", 0)) & 0x0F,
            g=int(s.get("g", 0)) & 0x0F,
            b=int(s.get("b", 15)) & 0x0F,
        )
        for s in data.get("dpi_stages", [])[:6]
    ]
    if len(stages) < 6:
        stages.extend(MouseConfig().dpi_stages[len(stages):])

    profiles = None
    if "profiles" in data:
        profiles = [
            [ButtonBinding.from_dict(b) for b in p[:12]]
            for p in data["profiles"][:4]
        ]
        while len(profiles) < 4:
            profiles.append(default_profile_slots())

    user_colors = None
    if "led_user_colors" in data:
        user_colors = [
            (int(c[0]) & 0x0F, int(c[1]) & 0x0F, int(c[2]) & 0x0F)
            for c in data["led_user_colors"][:7]
        ]

    raw_col = list(data.get("led_color", [15, 0, 0]))
    while len(raw_col) < 3:
        raw_col.append(0)
    led_color_tuple: Tuple[int, int, int] = (
        int(raw_col[0]) & 0x0F,
        int(raw_col[1]) & 0x0F,
        int(raw_col[2]) & 0x0F,
    )

    cfg = MouseConfig(
        active_profile=int(data.get("active_profile", 0)) & 0x03,
        polling_rate_hz=int(data.get("polling_rate_hz", 500)),
        active_dpi_stage=max(0, min(5, int(data.get("active_dpi_stage", 1)))),
        dpi_stages=stages,
        led_mode=max(0, min(13, int(data.get("led_mode", 7)))),
        led_brightness=max(0, min(7, int(data.get("led_brightness", 0)))),
        led_speed=max(0, min(7, int(data.get("led_speed", 3)))),
        led_color=led_color_tuple,
        led_color_mask=int(data.get("led_color_mask", 0x7F)) & 0x7F,
        os_sensitivity=int(data.get("os_sensitivity", 6)),
        os_scroll_lines=int(data.get("os_scroll_lines", 3)),
        led_user_colors=user_colors,
        led_symmetry=bool(data["led_symmetry"]) if "led_symmetry" in data else None,
        led_direction=int(data["led_direction"]) & 0x03 if "led_direction" in data else None,
        led_single_color=bool(data["led_single_color"]) if "led_single_color" in data else None,
        react_enabled=[bool(x) for x in data["react_enabled"][:8]] if "react_enabled" in data else None,
        react_types=[int(x) & 0x03 for x in data["react_types"][:8]] if "react_types" in data else None,
        fire_time=int(data["fire_time"]) if "fire_time" in data else None,
        profiles=profiles,
        macros=[MacroDef.from_dict(m) for m in data.get("macros", [])],
    )
    cfg.ensure_extended()
    return cfg


def _pad_report(pkt: List[int], report_len: int) -> bytes:
    buf = bytes(pkt[:report_len])
    if len(buf) < report_len:
        buf += b"\x00" * (report_len - len(buf))
    return buf


def build_eeprom_write_packets(
    addr: int, data: bytes, report_len: int = DEFAULT_REPORT_LEN
) -> List[Tuple[bytes, float]]:
    """Build sequence of (feature_report_bytes, delay_sec_after) packets for an EEPROM write.

    The hardware expects writes in chunks of at most 8 bytes, so larger buffers are
    automatically split into consecutive 8 byte transactions.
    """
    if not data:
        raise ValueError("EEPROM write data must be non-empty")
    pkts: List[Tuple[bytes, float]] = []
    offset = 0
    while offset < len(data):
        chunk = data[offset : offset + MAX_EEPROM_CHUNK]
        cur_addr = addr + offset
        n_minus_1 = len(chunk) - 1
        addr_lo = cur_addr & 0xFF
        addr_hi = (cur_addr >> 8) & 0xFF
        for i, byte_val in enumerate(chunk):
            delay = 0.004 if i == n_minus_1 else 0.0
            pkts.append(
                (
                    _pad_report([REPORT_ID, CMD_EEPROM, 0x03, i, addr_lo, addr_hi, byte_val, n_minus_1], report_len),
                    delay,
                )
            )
        pkts.append((_pad_report([REPORT_ID, CMD_EEPROM, 0x09, 0, addr_lo, addr_hi, 0, n_minus_1], report_len), 0.002))
        pkts.append((_pad_report([REPORT_ID, CMD_EEPROM, 0x00, 0, addr_lo, addr_hi, 0, 0], report_len), 0.0))
        offset += len(chunk)
    return pkts


def build_eeprom_read_setup_packets(
    addr: int, length: int, report_len: int = DEFAULT_REPORT_LEN
) -> List[Tuple[bytes, float]]:
    """Build the setup packet sequence sent before reading bytes back from EEPROM."""
    if not (1 <= length <= 255):
        raise ValueError("EEPROM read length must be 1..255 bytes")
    n_minus_1 = length - 1
    addr_lo = addr & 0xFF
    addr_hi = (addr >> 8) & 0xFF
    pkts: List[Tuple[bytes, float]] = []
    for i in range(length):
        pkts.append(
            (_pad_report([REPORT_ID, CMD_EEPROM, 0x03, i, addr_lo, addr_hi, 0, n_minus_1], report_len), 0.002)
        )
    pkts.append((_pad_report([REPORT_ID, CMD_EEPROM, 0x00, 0, addr_lo, addr_hi, 0, 0], report_len), 0.002))
    return pkts


def build_eeprom_read_byte_packet(
    addr: int, index: int, length: int, report_len: int = DEFAULT_REPORT_LEN
) -> bytes:
    """Build a single byte read request packet prior to calling HidD_GetFeature."""
    return _pad_report(
        [REPORT_ID, CMD_EEPROM, 0x05, index, addr & 0xFF, (addr >> 8) & 0xFF, 0, length - 1],
        report_len,
    )


def build_commit_packets(report_len: int = DEFAULT_REPORT_LEN) -> List[Tuple[bytes, float]]:
    """Build EEPROM reload/commit sequence (0x413d60)."""
    return [
        (_pad_report([REPORT_ID, CMD_EEPROM, 0x10, 0, 0, 0, 0, 0], report_len), 0.005),
        (_pad_report([REPORT_ID, CMD_EEPROM, 0x00, 0, 0, 0, 0, 0], report_len), 0.0),
    ]
