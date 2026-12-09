"""EvoFox Blaze Gaming Mouse Control: fast, lightweight configurator for Windows and Linux.

Features included:
  * Official EvoFox Blaze branding and window icon
  * Four onboard hardware profiles (Office, Game I, Game II, Media)
  * Full 8 button remapping (Mouse, DPI/LED, Media, Shortcuts, Custom Keys/Combos, Macros)
  * Polling rate (125..1000 Hz), 6 DPI stages (200..12800), DPI colors, Fire speed, Windows pointer
  * Contextual RGB lighting controls tailored dynamically to each LED mode (0..13)
  * Live macro recorder and step editor compiled directly into mouse EEPROM
"""

from __future__ import annotations

import copy
from pathlib import Path
import sys
import time
from tkinter import colorchooser, filedialog
import tkinter as tk
from typing import Dict, List, Optional, Set, Tuple

import customtkinter as ctk
from PIL import Image, ImageTk

from hid_backend import (
    EvoFoxMouseDevice,
    HidDeviceInfo,
    apply_os_pointer_settings,
    find_feature_interface,
    get_os_pointer_settings,
    os_pointer_supported,
)
from protocol import (
    BASIC_ACTIONS,
    BUTTON_SLOTS,
    DEFAULT_LED_USER_COLORS,
    DPI_VALUES,
    HID_CODE_TO_NAME,
    HID_KEY_CHOICES,
    LED_DIRECTION_NAMES,
    LED_MODE_FEATURES,
    LED_MODES,
    LED_REACT_TYPES,
    MEDIA_ACTIONS,
    PROFILE_NAMES,
    SHORTCUT_ACTIONS,
    TK_KEYSYM_TO_HID,
    ButtonBinding,
    DpiStage,
    MacroDef,
    MacroStep,
    MouseConfig,
    default_full_eeprom_image,
    default_profile_slots,
    load_preset_json,
    save_preset_json,
    snap_dpi,
)

def _resource_base() -> Path:
    """Resolve the bundled resource root when running from PyInstaller or AppImage, or source."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def _default_preset_dir() -> Path:
    """Choose a writable user folder for saving and loading JSON presets."""
    docs = Path.home() / "Documents"
    return docs if docs.is_dir() else Path.home()


ASSETS_DIR = _resource_base() / "assets"
ICON_PATH = ASSETS_DIR / "app_icon.ico"
LOGO_PATH = ASSETS_DIR / "app_logo.png"
PRESET_FILENAME = "evofox_blaze_preset.json"
UI_FONT = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"

ACCENT_RED = "#D32F2F"
ACCENT_RED_HOVER = "#B71C1C"
CARD_BG = "#1E1F24"
SURFACE_BG = "#26282E"


class BlazeControlApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("EvoFox Blaze Software")
        self.geometry("940x760")
        self.minsize(880, 700)

        if sys.platform.startswith("win") and ICON_PATH.exists():
            try:
                self.iconbitmap(str(ICON_PATH))
            except Exception:
                pass
        if LOGO_PATH.exists():
            try:
                self._wm_icon_photo = ImageTk.PhotoImage(Image.open(LOGO_PATH))
                self.wm_iconphoto(True, self._wm_icon_photo)
            except Exception:
                pass

        self.device_info: Optional[HidDeviceInfo] = None
        self.base_eeprom: bytes = bytes(default_full_eeprom_image())
        self.config_state: MouseConfig = MouseConfig()
        self.config_state.ensure_extended()
        try:
            sens, scroll = get_os_pointer_settings()
            self.config_state.os_sensitivity = sens
            self.config_state.os_scroll_lines = scroll
        except Exception:
            pass

        self._dirty_extended: bool = False
        self._loading_ui: bool = False

        # Dynamic state tracking
        self._dpi_stage_rows: List[dict] = []
        self._button_rows: List[dict] = []
        self._selected_btn_idx: int = 0
        self._selected_macro_idx: int = -1
        self._selected_step_idx: int = -1
        self._capturing_key: bool = False
        self._recording_macro: bool = False
        self._last_rec_ts: float = 0.0
        self.active_rgb_controls: Set[str] = set()
        self._rgb_sub_widgets: Dict[str, object] = {}

        self._logo_image: Optional[ctk.CTkImage] = None
        if LOGO_PATH.exists():
            try:
                pil_logo = Image.open(LOGO_PATH)
                self._logo_image = ctk.CTkImage(light_image=pil_logo, dark_image=pil_logo, size=(34, 34))
            except Exception:
                self._logo_image = None

        self._build_ui()
        self._load_config_into_ui(self.config_state)
        self.refresh_device(read_from_hw=True)

    # Main window layout, header bar, tab container, and footer actions
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Header
        hdr = ctk.CTkFrame(self, corner_radius=10, fg_color=CARD_BG)
        hdr.grid(row=0, column=0, padx=14, pady=(12, 8), sticky="ew")
        hdr.grid_columnconfigure(2, weight=1)

        brand = ctk.CTkFrame(hdr, fg_color="transparent")
        brand.grid(row=0, column=0, padx=(12, 10), pady=8, sticky="w")
        if self._logo_image is not None:
            ctk.CTkLabel(brand, text="", image=self._logo_image).pack(side="left", padx=(0, 8))
        title_col = ctk.CTkFrame(brand, fg_color="transparent")
        title_col.pack(side="left")
        ctk.CTkLabel(title_col, text="EvoFox Blaze", font=(UI_FONT, 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(
            title_col, text="Gaming Mouse Control", font=(UI_FONT, 11), text_color="#9AA0AA"
        ).pack(anchor="w")

        # Profile switcher
        prof_box = ctk.CTkFrame(hdr, fg_color="transparent")
        prof_box.grid(row=0, column=1, padx=8, pady=8, sticky="w")
        ctk.CTkLabel(prof_box, text="Profile:", font=(UI_FONT, 11), text_color="#A8B0BC").pack(
            side="left", padx=(0, 6)
        )
        self.profile_var = ctk.StringVar(value=PROFILE_NAMES[0])
        self.profile_seg = ctk.CTkSegmentedButton(
            prof_box,
            values=PROFILE_NAMES,
            variable=self.profile_var,
            selected_color=ACCENT_RED,
            selected_hover_color=ACCENT_RED_HOVER,
            command=self._on_profile_changed,
        )
        self.profile_seg.pack(side="left")

        self.status_pill = ctk.CTkLabel(
            hdr,
            text="Checking device...",
            font=(UI_FONT, 11),
            corner_radius=8,
            padx=10,
            pady=4,
            fg_color="#33363E",
        )
        self.status_pill.grid(row=0, column=2, padx=8, pady=10, sticky="w")

        btn_box = ctk.CTkFrame(hdr, fg_color="transparent")
        btn_box.grid(row=0, column=3, padx=10, pady=8, sticky="e")
        ctk.CTkButton(
            btn_box, text="Detect", width=66, fg_color="#373A44", command=lambda: self.refresh_device(True)
        ).pack(side="left", padx=3)
        ctk.CTkButton(
            btn_box, text="Read", width=66, fg_color="#373A44", command=self.read_from_mouse
        ).pack(side="left", padx=3)
        self.apply_btn = ctk.CTkButton(
            btn_box,
            text="Apply",
            width=84,
            font=(UI_FONT, 13, "bold"),
            fg_color=ACCENT_RED,
            hover_color=ACCENT_RED_HOVER,
            command=self.apply_to_mouse,
        )
        self.apply_btn.pack(side="left", padx=(4, 0))

        # Main Tabs
        self.tabs = ctk.CTkTabview(
            self,
            corner_radius=10,
            segmented_button_selected_color=ACCENT_RED,
            segmented_button_selected_hover_color=ACCENT_RED_HOVER,
        )
        self.tabs.grid(row=1, column=0, padx=14, pady=4, sticky="nsew")

        self.tab_perf = self.tabs.add("Performance & DPI")
        self.tab_rgb = self.tabs.add("Backlight RGB")
        self.tab_btns = self.tabs.add("Buttons")
        self.tab_macros = self.tabs.add("Macros")

        self._build_performance_tab()
        self._build_rgb_tab()
        self._build_buttons_tab()
        self._build_macros_tab()

        # Footer
        ftr = ctk.CTkFrame(self, fg_color="transparent")
        ftr.grid(row=2, column=0, padx=14, pady=(4, 10), sticky="ew")
        ftr.grid_columnconfigure(3, weight=1)

        ctk.CTkButton(
            ftr, text="Save Preset", width=102, fg_color="#343842", command=self.save_preset_dialog
        ).grid(row=0, column=0, padx=(0, 6))
        ctk.CTkButton(
            ftr, text="Load Preset", width=102, fg_color="#343842", command=self.load_preset_dialog
        ).grid(row=0, column=1, padx=6)
        ctk.CTkButton(
            ftr, text="Reset Defaults", width=108, fg_color="#343842", command=self.reset_defaults
        ).grid(row=0, column=2, padx=6)

        self.footer_msg = ctk.CTkLabel(ftr, text="Ready", font=(UI_FONT, 12), text_color="#A8B0BC")
        self.footer_msg.grid(row=0, column=3, sticky="e")

        # Build the performance tab for polling rate, DPI stages, fire interval, and pointer speed
    def _build_performance_tab(self) -> None:
        tab = self.tab_perf
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        # Polling rate bar
        poll_card = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        poll_card.grid(row=0, column=0, padx=6, pady=(6, 8), sticky="ew")
        poll_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(poll_card, text="USB Polling Rate", font=(UI_FONT, 13, "bold")).grid(
            row=0, column=0, padx=14, pady=10, sticky="w"
        )
        self.polling_var = ctk.StringVar(value="500 Hz")
        ctk.CTkSegmentedButton(
            poll_card,
            values=["125 Hz", "250 Hz", "500 Hz", "1000 Hz"],
            variable=self.polling_var,
            selected_color=ACCENT_RED,
            selected_hover_color=ACCENT_RED_HOVER,
        ).grid(row=0, column=1, padx=14, pady=8, sticky="e")

        # DPI Stages
        dpi_card = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        dpi_card.grid(row=1, column=0, padx=6, pady=6, sticky="nsew")
        dpi_card.grid_columnconfigure(3, weight=1)

        ctk.CTkLabel(dpi_card, text="DPI Stages (6 Hardware Slots)", font=(UI_FONT, 13, "bold")).grid(
            row=0, column=0, columnspan=3, padx=14, pady=(10, 6), sticky="w"
        )
        ctk.CTkLabel(
            dpi_card,
            text="200 – 12800 DPI (23 hardware steps)",
            font=(UI_FONT, 11),
            text_color="#9AA0AA",
        ).grid(row=0, column=3, columnspan=2, padx=14, pady=(10, 6), sticky="e")

        self.active_stage_var = tk.IntVar(value=1)
        self._dpi_stage_rows.clear()
        for idx in range(6):
            row_i = idx + 1
            radio = ctk.CTkRadioButton(
                dpi_card,
                text="",
                width=22,
                variable=self.active_stage_var,
                value=idx,
                fg_color=ACCENT_RED,
                hover_color=ACCENT_RED_HOVER,
            )
            radio.grid(row=row_i, column=0, padx=(14, 2), pady=7)

            en_var = tk.BooleanVar(value=True)
            chk = ctk.CTkCheckBox(
                dpi_card,
                text=f"Stage {idx + 1}",
                width=82,
                variable=en_var,
                fg_color=ACCENT_RED,
                hover_color=ACCENT_RED_HOVER,
            )
            chk.grid(row=row_i, column=1, padx=4, pady=7, sticky="w")

            val_lbl = ctk.CTkLabel(dpi_card, text="800 DPI", width=84, font=(UI_FONT, 12, "bold"))
            val_lbl.grid(row=row_i, column=2, padx=4, pady=7)

            slider = ctk.CTkSlider(
                dpi_card,
                from_=0,
                to=len(DPI_VALUES) - 1,
                number_of_steps=len(DPI_VALUES) - 1,
                button_color=ACCENT_RED,
                button_hover_color=ACCENT_RED_HOVER,
                progress_color="#9C2A2A",
                command=lambda v, i=idx: self._on_dpi_slider(i, int(round(v))),
            )
            slider.grid(row=row_i, column=3, padx=10, pady=7, sticky="ew")

            color_btn = ctk.CTkButton(
                dpi_card,
                text="",
                width=36,
                height=24,
                corner_radius=6,
                fg_color="#0000FF",
                hover_color="#3333FF",
                command=lambda i=idx: self._pick_dpi_color(i),
            )
            color_btn.grid(row=row_i, column=4, padx=(4, 14), pady=7)

            self._dpi_stage_rows.append(
                {
                    "enabled": en_var,
                    "label": val_lbl,
                    "slider": slider,
                    "color_btn": color_btn,
                    "rgb4": (0, 0, 15),
                }
            )

        # Bottom row: Fire Speed + Windows Pointer Settings
        bot = ctk.CTkFrame(tab, fg_color="transparent")
        bot.grid(row=2, column=0, padx=6, pady=(6, 4), sticky="ew")
        bot.grid_columnconfigure((0, 1), weight=1)

        fire_card = ctk.CTkFrame(bot, corner_radius=10, fg_color=CARD_BG)
        fire_card.grid(row=0, column=0, padx=(0, 6), sticky="nsew")
        fire_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(fire_card, text="Fire / Double-Click Speed", font=(UI_FONT, 13, "bold")).grid(
            row=0, column=0, columnspan=2, padx=14, pady=(10, 6), sticky="w"
        )
        ctk.CTkLabel(fire_card, text="Interval (ms)").grid(row=1, column=0, padx=(14, 8), pady=(6, 12), sticky="w")
        self.fire_time_var = tk.IntVar(value=50)
        self.fire_slider = ctk.CTkSlider(
            fire_card,
            from_=10,
            to=250,
            number_of_steps=48,
            button_color=ACCENT_RED,
            button_hover_color=ACCENT_RED_HOVER,
            command=self._on_fire_slider,
        )
        self.fire_slider.grid(row=1, column=1, padx=8, pady=(6, 12), sticky="ew")
        self.fire_lbl = ctk.CTkLabel(fire_card, text="50 ms", width=56)
        self.fire_lbl.grid(row=1, column=2, padx=(4, 14), pady=(6, 12))

        os_card = ctk.CTkFrame(bot, corner_radius=10, fg_color=CARD_BG)
        os_card.grid(row=0, column=1, padx=(6, 0), sticky="nsew")
        os_card.grid_columnconfigure(1, weight=1)
        os_title = (
            "Apply Windows Pointer Settings"
            if os_pointer_supported()
            else "OS Pointer Settings (Windows only — Mouse EEPROM still applies)"
        )
        self.apply_os_var = tk.BooleanVar(value=False)
        os_chk = ctk.CTkCheckBox(
            os_card,
            text=os_title,
            variable=self.apply_os_var,
            font=(UI_FONT, 13, "bold"),
            fg_color=ACCENT_RED,
            hover_color=ACCENT_RED_HOVER,
            state="normal" if os_pointer_supported() else "disabled",
        )
        os_chk.grid(row=0, column=0, columnspan=3, padx=14, pady=(10, 4), sticky="w")

        ctk.CTkLabel(os_card, text="Sensitivity").grid(row=1, column=0, padx=(14, 8), pady=4, sticky="w")
        self.sens_slider = ctk.CTkSlider(
            os_card, from_=1, to=11, number_of_steps=10, command=self._on_os_slider
        )
        self.sens_slider.grid(row=1, column=1, padx=6, pady=4, sticky="ew")
        self.sens_lbl = ctk.CTkLabel(os_card, text="6/11", width=44)
        self.sens_lbl.grid(row=1, column=2, padx=(4, 14), pady=4)

        ctk.CTkLabel(os_card, text="Scroll Lines").grid(row=2, column=0, padx=(14, 8), pady=(4, 10), sticky="w")
        self.scroll_slider = ctk.CTkSlider(
            os_card, from_=1, to=11, number_of_steps=10, command=self._on_os_slider
        )
        self.scroll_slider.grid(row=2, column=1, padx=6, pady=(4, 10), sticky="ew")
        self.scroll_lbl = ctk.CTkLabel(os_card, text="3/11", width=44)
        self.scroll_lbl.grid(row=2, column=2, padx=(4, 14), pady=(4, 10))

    # Build the contextual RGB lighting tab that adapts to whichever effect mode is active
    def _build_rgb_tab(self) -> None:
        tab = self.tab_rgb
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        mode_card = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        mode_card.grid(row=0, column=0, padx=6, pady=(6, 8), sticky="ew")
        mode_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(mode_card, text="Lighting Effect Mode", font=(UI_FONT, 13, "bold")).grid(
            row=0, column=0, padx=14, pady=12, sticky="w"
        )
        self.led_mode_names = [f"{mid}: {mname}" for mid, mname in LED_MODES]
        self.led_mode_var = ctk.StringVar(value=self.led_mode_names[7])
        self.led_mode_menu = ctk.CTkOptionMenu(
            mode_card,
            values=self.led_mode_names,
            variable=self.led_mode_var,
            fg_color=SURFACE_BG,
            button_color=ACCENT_RED,
            button_hover_color=ACCENT_RED_HOVER,
            command=lambda _: self._on_led_mode_changed(),
        )
        self.led_mode_menu.grid(row=0, column=1, padx=14, pady=10, sticky="ew")

        # Container populated dynamically with subsettings for the selected LED mode
        self.rgb_sub_frame = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        self.rgb_sub_frame.grid(row=1, column=0, padx=6, pady=6, sticky="nsew")
        self.rgb_sub_frame.grid_columnconfigure(0, weight=1)

        # Persistent RGB state variables shared across mode rebuilds
        self.led_bright_var = tk.IntVar(value=0)
        self.led_speed_var = tk.IntVar(value=3)
        self.led_sym_var = tk.BooleanVar(value=False)
        self.led_dir_var = tk.IntVar(value=0)
        self.led_user_colors: List[Tuple[int, int, int]] = list(DEFAULT_LED_USER_COLORS)
        self.led_cyc_vars: List[tk.BooleanVar] = [tk.BooleanVar(value=True) for _ in range(7)]
        self.react_en_vars: List[tk.BooleanVar] = [tk.BooleanVar(value=True) for _ in range(8)]
        self.react_type_vars: List[tk.StringVar] = [tk.StringVar(value=LED_REACT_TYPES[0][1]) for _ in range(8)]

    def _current_led_mode_id(self) -> int:
        try:
            return int(self.led_mode_var.get().split(":", 1)[0])
        except ValueError:
            return 7

    def _on_led_mode_changed(self) -> None:
        self._rebuild_rgb_subsettings()

    def _rebuild_rgb_subsettings(self) -> None:
        for child in self.rgb_sub_frame.winfo_children():
            child.destroy()
        self.active_rgb_controls.clear()
        self._rgb_sub_widgets.clear()

        mode_id = self._current_led_mode_id()
        feats = LED_MODE_FEATURES.get(mode_id, LED_MODE_FEATURES[0])

        has_any = (
            feats["brightness"]
            or feats["speed"]
            or feats["colors"]
            or feats["symmetry"]
            or bool(feats["directions"])
            or feats["reactive"]
        )
        if not has_any:
            mode_label = dict(LED_MODES).get(mode_id, str(mode_id))
            ctk.CTkLabel(
                self.rgb_sub_frame,
                text=f"{mode_label} has no configurable lighting sub-settings.",
                font=(UI_FONT, 13),
                text_color="#9AA0AA",
            ).grid(row=0, column=0, padx=20, pady=48)
            return

        row_idx = 0

        # Brightness and speed sliders shown when the active mode uses them
        if feats["brightness"] or feats["speed"]:
            sliders = ctk.CTkFrame(self.rgb_sub_frame, fg_color=SURFACE_BG, corner_radius=8)
            sliders.grid(row=row_idx, column=0, padx=14, pady=(12, 6), sticky="ew")
            sliders.grid_columnconfigure(1, weight=1)
            s_row = 0

            if feats["brightness"]:
                self.active_rgb_controls.add("brightness")
                ctk.CTkLabel(sliders, text="Brightness", font=(UI_FONT, 12, "bold")).grid(
                    row=s_row, column=0, padx=(14, 10), pady=10, sticky="w"
                )
                b_val = min(6, max(0, int(self.led_bright_var.get())))
                b_lbl = ctk.CTkLabel(sliders, text=f"{b_val}/6 (0 = Brightest)", width=140, anchor="e")
                b_slider = ctk.CTkSlider(
                    sliders,
                    from_=0,
                    to=6,
                    number_of_steps=6,
                    button_color=ACCENT_RED,
                    button_hover_color=ACCENT_RED_HOVER,
                    command=lambda v, l=b_lbl: self._on_bright_slider(int(round(v)), l),
                )
                b_slider.set(b_val)
                b_slider.grid(row=s_row, column=1, padx=8, pady=10, sticky="ew")
                b_lbl.grid(row=s_row, column=2, padx=(4, 14), pady=10)
                self._rgb_sub_widgets["brightness_slider"] = b_slider
                s_row += 1

            if feats["speed"]:
                self.active_rgb_controls.add("speed")
                ctk.CTkLabel(sliders, text="Effect Speed", font=(UI_FONT, 12, "bold")).grid(
                    row=s_row, column=0, padx=(14, 10), pady=10, sticky="w"
                )
                sp_val = min(7, max(0, int(self.led_speed_var.get())))
                sp_lbl = ctk.CTkLabel(sliders, text=f"{sp_val}/7", width=140, anchor="e")
                sp_slider = ctk.CTkSlider(
                    sliders,
                    from_=0,
                    to=7,
                    number_of_steps=7,
                    button_color=ACCENT_RED,
                    button_hover_color=ACCENT_RED_HOVER,
                    command=lambda v, l=sp_lbl: self._on_speed_slider(int(round(v)), l),
                )
                sp_slider.set(sp_val)
                sp_slider.grid(row=s_row, column=1, padx=8, pady=10, sticky="ew")
                sp_lbl.grid(row=s_row, column=2, padx=(4, 14), pady=10)
                self._rgb_sub_widgets["speed_slider"] = sp_slider

            row_idx += 1

        # Symmetry toggle and animation direction controls for sweeping effects
        if feats["symmetry"] or feats["directions"]:
            motion = ctk.CTkFrame(self.rgb_sub_frame, fg_color=SURFACE_BG, corner_radius=8)
            motion.grid(row=row_idx, column=0, padx=14, pady=6, sticky="ew")
            motion.grid_columnconfigure(1, weight=1)
            m_row = 0

            if feats["symmetry"]:
                self.active_rgb_controls.add("symmetry")
                ctk.CTkLabel(motion, text="Symmetry", font=(UI_FONT, 12, "bold")).grid(
                    row=m_row, column=0, padx=(14, 10), pady=10, sticky="w"
                )
                sym_sw = ctk.CTkSwitch(
                    motion,
                    text="Mirror left & right LED zones",
                    variable=self.led_sym_var,
                    progress_color=ACCENT_RED,
                    button_hover_color=ACCENT_RED_HOVER,
                )
                sym_sw.grid(row=m_row, column=1, padx=10, pady=10, sticky="w")
                self._rgb_sub_widgets["symmetry_switch"] = sym_sw
                m_row += 1

            if feats["directions"]:
                self.active_rgb_controls.add("direction")
                allowed_dirs = list(feats["directions"])
                if self.led_dir_var.get() not in allowed_dirs:
                    self.led_dir_var.set(allowed_dirs[0])
                ctk.CTkLabel(motion, text="Direction", font=(UI_FONT, 12, "bold")).grid(
                    row=m_row, column=0, padx=(14, 10), pady=10, sticky="w"
                )
                dir_box = ctk.CTkFrame(motion, fg_color="transparent")
                dir_box.grid(row=m_row, column=1, padx=8, pady=8, sticky="w")
                for d_id in allowed_dirs:
                    d_name = LED_DIRECTION_NAMES[d_id]
                    ctk.CTkRadioButton(
                        dir_box,
                        text=d_name,
                        variable=self.led_dir_var,
                        value=d_id,
                        fg_color=ACCENT_RED,
                        hover_color=ACCENT_RED_HOVER,
                    ).pack(side="left", padx=(0, 14))
                self._rgb_sub_widgets["direction_box"] = dir_box

            row_idx += 1

        # Seven color cycle palette where users toggle colors on or pick custom swatches
        if feats["colors"]:
            self.active_rgb_controls.add("colors")
            pal = ctk.CTkFrame(self.rgb_sub_frame, fg_color=SURFACE_BG, corner_radius=8)
            pal.grid(row=row_idx, column=0, padx=14, pady=6, sticky="ew")
            ctk.CTkLabel(
                pal,
                text="7-Color Cycle Palette (check colors to include, click swatch to customize)",
                font=(UI_FONT, 12, "bold"),
            ).grid(row=0, column=0, columnspan=7, padx=14, pady=(10, 8), sticky="w")

            swatch_btns: List[ctk.CTkButton] = []
            for c_idx in range(7):
                pal.grid_columnconfigure(c_idx, weight=1)
                col_box = ctk.CTkFrame(pal, fg_color="transparent")
                col_box.grid(row=1, column=c_idx, padx=6, pady=(2, 12))
                r, g, b = self.led_user_colors[c_idx]
                hx = f"#{r * 17:02x}{g * 17:02x}{b * 17:02x}"
                sw_btn = ctk.CTkButton(
                    col_box,
                    text="",
                    width=54,
                    height=30,
                    corner_radius=6,
                    fg_color=hx,
                    hover_color=hx,
                    command=lambda i=c_idx: self._pick_user_color(i),
                )
                sw_btn.pack(pady=(0, 6))
                chk = ctk.CTkCheckBox(
                    col_box,
                    text=f"C{c_idx + 1}",
                    width=48,
                    variable=self.led_cyc_vars[c_idx],
                    fg_color=ACCENT_RED,
                    hover_color=ACCENT_RED_HOVER,
                    command=lambda i=c_idx: self._on_cyc_check_changed(i),
                )
                chk.pack()
                swatch_btns.append(sw_btn)
            self._rgb_sub_widgets["color_swatches"] = swatch_btns
            row_idx += 1

        # Button Response (Mode 12) Reactive Keys block
        if feats["reactive"]:
            self.active_rgb_controls.add("reactive")
            react = ctk.CTkFrame(self.rgb_sub_frame, corner_radius=8, fg_color=SURFACE_BG)
            react.grid(row=row_idx, column=0, padx=14, pady=6, sticky="nsew")
            react.grid_columnconfigure((0, 1), weight=1)
            ctk.CTkLabel(
                react, text="Button Response Trigger Keys (K1–K8)", font=(UI_FONT, 12, "bold")
            ).grid(row=0, column=0, columnspan=2, padx=14, pady=(10, 6), sticky="w")

            type_names = [tname for _, tname in LED_REACT_TYPES]
            for idx, (kid, label, _slot, _def) in enumerate(BUTTON_SLOTS):
                col = idx // 4
                r_off = (idx % 4) + 1
                row_f = ctk.CTkFrame(react, fg_color="transparent")
                row_f.grid(row=r_off, column=col, padx=12, pady=5, sticky="ew")
                ctk.CTkCheckBox(
                    row_f,
                    text=f"{kid}: {label}",
                    width=165,
                    variable=self.react_en_vars[idx],
                    fg_color=ACCENT_RED,
                    hover_color=ACCENT_RED_HOVER,
                ).pack(side="left")
                ctk.CTkOptionMenu(
                    row_f,
                    values=type_names,
                    width=120,
                    variable=self.react_type_vars[idx],
                    fg_color="#1D1E22",
                    button_color=ACCENT_RED,
                    button_hover_color=ACCENT_RED_HOVER,
                ).pack(side="right", padx=4)
            self._rgb_sub_widgets["reactive_panel"] = react

    def _on_bright_slider(self, val: int, lbl: ctk.CTkLabel) -> None:
        self.led_bright_var.set(val)
        lbl.configure(text=f"{val}/6 (0 = Brightest)")

    def _on_speed_slider(self, val: int, lbl: ctk.CTkLabel) -> None:
        self.led_speed_var.set(val)
        lbl.configure(text=f"{val}/7")

    def _on_cyc_check_changed(self, changed_idx: int) -> None:
        if not any(v.get() for v in self.led_cyc_vars):
            self.led_cyc_vars[changed_idx].set(True)

    def _pick_user_color(self, idx: int) -> None:
        r, g, b = self.led_user_colors[idx]
        cur_hex = f"#{r * 17:02x}{g * 17:02x}{b * 17:02x}"
        chosen = colorchooser.askcolor(color=cur_hex, title=f"Select Palette Color C{idx + 1}")
        if chosen and chosen[1]:
            rgb4 = DpiStage.rgb4_from_hex(chosen[1])
            self.led_user_colors[idx] = rgb4
            hx = f"#{rgb4[0] * 17:02x}{rgb4[1] * 17:02x}{rgb4[2] * 17:02x}"
            swatches = self._rgb_sub_widgets.get("color_swatches")
            if isinstance(swatches, list) and idx < len(swatches):
                swatches[idx].configure(fg_color=hx, hover_color=hx)

    # Build the button remapping tab with the physical button list and action editor
    def _build_buttons_tab(self) -> None:
        tab = self.tab_btns
        tab.grid_columnconfigure(0, weight=5)
        tab.grid_columnconfigure(1, weight=6)
        tab.grid_rowconfigure(0, weight=1)

        # Left list of 8 physical buttons
        left = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        left.grid(row=0, column=0, padx=(6, 6), pady=6, sticky="nsew")
        left.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(left, fg_color="transparent")
        hdr.grid(row=0, column=0, padx=12, pady=(10, 6), sticky="ew")
        hdr.grid_columnconfigure(0, weight=1)
        self.btn_prof_lbl = ctk.CTkLabel(
            hdr, text="Profile: Office — Mouse Buttons", font=(UI_FONT, 13, "bold")
        )
        self.btn_prof_lbl.grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            hdr, text="Reset Profile", width=96, fg_color="#373A44", command=self._reset_current_profile_buttons
        ).grid(row=0, column=1, sticky="e")

        self._button_rows.clear()
        for idx, (kid, name, _hw_slot, _def_act) in enumerate(BUTTON_SLOTS):
            row_btn = ctk.CTkButton(
                left,
                text=f"{kid} ({name})   →   ...",
                anchor="w",
                height=38,
                corner_radius=8,
                fg_color=SURFACE_BG,
                hover_color="#353842",
                command=lambda i=idx: self._select_button_slot(i),
            )
            row_btn.grid(row=idx + 1, column=0, padx=12, pady=4, sticky="ew")
            self._button_rows.append({"btn": row_btn})

        # Right side inspector and action editor for the selected button
        right = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        right.grid(row=0, column=1, padx=(6, 6), pady=6, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)

        self.btn_edit_title = ctk.CTkLabel(
            right, text="Configure K1 — Left Click", font=(UI_FONT, 14, "bold")
        )
        self.btn_edit_title.grid(row=0, column=0, padx=14, pady=(12, 8), sticky="w")

        self.btn_cat_var = ctk.StringVar(value="Mouse")
        self.btn_cat_menu = ctk.CTkSegmentedButton(
            right,
            values=["Mouse", "DPI & LED", "Media", "Shortcut", "Custom Key", "Macro"],
            variable=self.btn_cat_var,
            selected_color=ACCENT_RED,
            selected_hover_color=ACCENT_RED_HOVER,
            command=lambda _: self._rebuild_button_action_editor(),
        )
        self.btn_cat_menu.grid(row=1, column=0, padx=14, pady=(0, 10), sticky="ew")

        self.btn_editor_body = ctk.CTkFrame(right, fg_color=SURFACE_BG, corner_radius=8)
        self.btn_editor_body.grid(row=2, column=0, padx=14, pady=(0, 14), sticky="nsew")
        self.btn_editor_body.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

    def _current_profile_slots(self) -> List[ButtonBinding]:
        self.config_state.ensure_extended()
        assert self.config_state.profiles is not None
        p_idx = max(0, min(3, self.config_state.active_profile))
        return self.config_state.profiles[p_idx]

    def _on_profile_changed(self, value: str) -> None:
        if self._loading_ui:
            return
        if value in PROFILE_NAMES:
            self.config_state.active_profile = PROFILE_NAMES.index(value)
            self._dirty_extended = True
            self._refresh_buttons_list()
            self._select_button_slot(self._selected_btn_idx)

    def _refresh_buttons_list(self) -> None:
        p_idx = max(0, min(3, self.config_state.active_profile))
        self.btn_prof_lbl.configure(text=f"Profile: {PROFILE_NAMES[p_idx]} — Mouse Buttons")
        slots = self._current_profile_slots()
        for idx, (kid, name, hw_slot, _def_act) in enumerate(BUTTON_SLOTS):
            desc = slots[hw_slot].describe(self.config_state.macros)
            is_sel = idx == self._selected_btn_idx
            self._button_rows[idx]["btn"].configure(
                text=f"{kid}  {name:<14} →  {desc}",
                fg_color="#3E2326" if is_sel else SURFACE_BG,
                border_width=1 if is_sel else 0,
                border_color=ACCENT_RED if is_sel else SURFACE_BG,
            )

    def _select_button_slot(self, idx: int) -> None:
        self._selected_btn_idx = max(0, min(len(BUTTON_SLOTS) - 1, idx))
        kid, name, hw_slot, _def_act = BUTTON_SLOTS[self._selected_btn_idx]
        self.btn_edit_title.configure(text=f"Configure {kid} — {name}")
        binding = self._current_profile_slots()[hw_slot]

        # Infer category from binding
        if binding.k_act == 0x0F:
            self.btn_cat_var.set("Media")
        elif binding.k_act == 0x07:
            self.btn_cat_var.set("Shortcut")
        elif binding.k_act == 0x10:
            # Check if matches predefined shortcut
            is_sc = any(
                binding.hid_mods == mods and binding.hid_key == key
                for _lbl, mods, key, act in SHORTCUT_ACTIONS
                if act == 0x10
            )
            self.btn_cat_var.set("Shortcut" if is_sc else "Custom Key")
        elif binding.k_act in (0x0D, 0x0E, 0x1E, 0x1F):
            self.btn_cat_var.set("Macro")
        elif binding.k_act in (0x01, 0x02, 0x03, 0x04, 0x05, 0x08, 0x09):
            self.btn_cat_var.set("Mouse")
        else:
            self.btn_cat_var.set("DPI & LED")

        self._refresh_buttons_list()
        self._rebuild_button_action_editor()

    def _rebuild_button_action_editor(self) -> None:
        for ch in self.btn_editor_body.winfo_children():
            ch.destroy()
        self._capturing_key = False

        cat = self.btn_cat_var.get()
        _kid, _name, hw_slot, _def = BUTTON_SLOTS[self._selected_btn_idx]
        binding = self._current_profile_slots()[hw_slot]

        if cat == "Mouse":
            items = [(nm, act) for c, nm, act in BASIC_ACTIONS if c == "Mouse"]
            self._populate_simple_action_list(items, binding.k_act)
        elif cat == "DPI & LED":
            items = [(nm, act) for c, nm, act in BASIC_ACTIONS if c in ("DPI & LED", "Profile Switch")]
            self._populate_simple_action_list(items, binding.k_act)
        elif cat == "Media":
            scroll = ctk.CTkScrollableFrame(self.btn_editor_body, fg_color="transparent")
            scroll.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
            self.btn_editor_body.grid_rowconfigure(0, weight=1)
            for idx, (m_name, usage) in enumerate(MEDIA_ACTIONS):
                active = binding.k_act == 0x0F and binding.media_usage == usage
                ctk.CTkButton(
                    scroll,
                    text=m_name,
                    anchor="w",
                    fg_color=ACCENT_RED if active else "#32353E",
                    hover_color=ACCENT_RED_HOVER,
                    command=lambda u=usage: self._apply_binding_change(k_act=0x0F, media_usage=u),
                ).grid(row=idx // 2, column=idx % 2, padx=4, pady=4, sticky="ew")
            scroll.grid_columnconfigure((0, 1), weight=1)
        elif cat == "Shortcut":
            scroll = ctk.CTkScrollableFrame(self.btn_editor_body, fg_color="transparent")
            scroll.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
            self.btn_editor_body.grid_rowconfigure(0, weight=1)
            for idx, (s_name, mods, key, act) in enumerate(SHORTCUT_ACTIONS):
                active = (
                    (act == 0x07 and binding.k_act == 0x07)
                    or (act == 0x10 and binding.k_act == 0x10 and binding.hid_mods == mods and binding.hid_key == key)
                )
                ctk.CTkButton(
                    scroll,
                    text=s_name,
                    anchor="w",
                    fg_color=ACCENT_RED if active else "#32353E",
                    hover_color=ACCENT_RED_HOVER,
                    command=lambda m=mods, k=key, a=act: self._apply_binding_change(
                        k_act=a, hid_mods=m, hid_key=k
                    ),
                ).grid(row=idx // 2, column=idx % 2, padx=4, pady=4, sticky="ew")
            scroll.grid_columnconfigure((0, 1), weight=1)
        elif cat == "Custom Key":
            box = self.btn_editor_body
            ctk.CTkLabel(box, text="Modifier Keys", font=(UI_FONT, 12, "bold")).grid(
                row=0, column=0, padx=14, pady=(14, 6), sticky="w"
            )
            mod_row = ctk.CTkFrame(box, fg_color="transparent")
            mod_row.grid(row=1, column=0, padx=14, pady=4, sticky="w")
            self._ck_ctrl = tk.BooleanVar(value=bool(binding.hid_mods & 0x01))
            self._ck_shift = tk.BooleanVar(value=bool(binding.hid_mods & 0x02))
            self._ck_alt = tk.BooleanVar(value=bool(binding.hid_mods & 0x04))
            self._ck_win = tk.BooleanVar(value=bool(binding.hid_mods & 0x08))
            for label, var in (("Ctrl", self._ck_ctrl), ("Shift", self._ck_shift), ("Alt", self._ck_alt), ("Win", self._ck_win)):
                ctk.CTkCheckBox(
                    mod_row, text=label, width=74, variable=var, fg_color=ACCENT_RED, hover_color=ACCENT_RED_HOVER
                ).pack(side="left", padx=4)

            ctk.CTkLabel(box, text="Target Key", font=(UI_FONT, 12, "bold")).grid(
                row=2, column=0, padx=14, pady=(12, 6), sticky="w"
            )
            key_row = ctk.CTkFrame(box, fg_color="transparent")
            key_row.grid(row=3, column=0, padx=14, pady=4, sticky="ew")
            key_names = [nm for nm, _ in HID_KEY_CHOICES]
            cur_key_name = HID_CODE_TO_NAME.get(binding.hid_key, "(None)")
            self._ck_key_var = tk.StringVar(value=cur_key_name if cur_key_name in key_names else "(None)")
            ctk.CTkOptionMenu(
                key_row, values=key_names, width=180, variable=self._ck_key_var, fg_color="#1D1E22"
            ).pack(side="left", padx=(0, 8))
            self._ck_cap_btn = ctk.CTkButton(
                key_row, text="Capture Key...", width=120, fg_color="#373A44", command=self._toggle_key_capture
            )
            self._ck_cap_btn.pack(side="left")

            ctk.CTkButton(
                box,
                text="Set Custom Key Binding",
                fg_color=ACCENT_RED,
                hover_color=ACCENT_RED_HOVER,
                command=self._save_custom_key_binding,
            ).grid(row=4, column=0, padx=14, pady=18, sticky="w")
        elif cat == "Macro":
            box = self.btn_editor_body
            if not self.config_state.macros:
                ctk.CTkLabel(
                    box,
                    text="No macros created yet.\nOpen the Macros tab to record or create one.",
                    text_color="#9AA0AA",
                ).grid(row=0, column=0, padx=20, pady=40)
                return
            ctk.CTkLabel(box, text="Select Macro", font=(UI_FONT, 12, "bold")).grid(
                row=0, column=0, padx=14, pady=(14, 6), sticky="w"
            )
            m_names = [f"{i + 1}: {m.name}" for i, m in enumerate(self.config_state.macros)]
            init_idx = binding.macro_index if 0 <= binding.macro_index < len(m_names) else 0
            self._bm_macro_var = tk.StringVar(value=m_names[init_idx])
            ctk.CTkOptionMenu(
                box, values=m_names, variable=self._bm_macro_var, fg_color="#1D1E22"
            ).grid(row=1, column=0, padx=14, pady=4, sticky="ew")

            ctk.CTkLabel(box, text="Playback Mode", font=(UI_FONT, 12, "bold")).grid(
                row=2, column=0, padx=14, pady=(12, 6), sticky="w"
            )
            self._bm_rep_var = tk.IntVar(value=binding.macro_repeat_mode)
            rep_box = ctk.CTkFrame(box, fg_color="transparent")
            rep_box.grid(row=3, column=0, padx=14, pady=4, sticky="w")
            for val, txt in ((0, "Loop While Held"), (1, "Toggle On/Off"), (2, "Repeat Count")):
                ctk.CTkRadioButton(
                    rep_box, text=txt, variable=self._bm_rep_var, value=val, fg_color=ACCENT_RED
                ).pack(anchor="w", pady=2)

            cnt_row = ctk.CTkFrame(box, fg_color="transparent")
            cnt_row.grid(row=4, column=0, padx=14, pady=6, sticky="w")
            ctk.CTkLabel(cnt_row, text="Count:").pack(side="left", padx=(0, 8))
            self._bm_cnt_entry = ctk.CTkEntry(cnt_row, width=70)
            self._bm_cnt_entry.insert(0, str(max(1, binding.macro_repeat_count)))
            self._bm_cnt_entry.pack(side="left")

            ctk.CTkButton(
                box,
                text="Assign Macro to Button",
                fg_color=ACCENT_RED,
                hover_color=ACCENT_RED_HOVER,
                command=self._save_macro_binding,
            ).grid(row=5, column=0, padx=14, pady=14, sticky="w")

    def _populate_simple_action_list(self, items: List[Tuple[str, int]], current_act: int) -> None:
        scroll = ctk.CTkScrollableFrame(self.btn_editor_body, fg_color="transparent")
        scroll.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
        self.btn_editor_body.grid_rowconfigure(0, weight=1)
        scroll.grid_columnconfigure((0, 1), weight=1)
        for idx, (label, act) in enumerate(items):
            active = current_act == act
            ctk.CTkButton(
                scroll,
                text=label,
                anchor="w",
                fg_color=ACCENT_RED if active else "#32353E",
                hover_color=ACCENT_RED_HOVER,
                command=lambda a=act: self._apply_binding_change(k_act=a),
            ).grid(row=idx // 2, column=idx % 2, padx=4, pady=4, sticky="ew")

    def _apply_binding_change(
        self,
        k_act: int,
        hid_mods: int = 0,
        hid_key: int = 0,
        media_usage: int = 0,
        macro_index: int = -1,
        macro_repeat_mode: int = 0,
        macro_repeat_count: int = 1,
    ) -> None:
        _kid, _nm, hw_slot, _def = BUTTON_SLOTS[self._selected_btn_idx]
        slots = self._current_profile_slots()
        slots[hw_slot] = ButtonBinding(
            k_act=k_act,
            hid_mods=hid_mods,
            hid_key=hid_key,
            media_usage=media_usage,
            macro_index=macro_index,
            macro_repeat_mode=macro_repeat_mode,
            macro_repeat_count=macro_repeat_count,
        )
        self._dirty_extended = True
        self._refresh_buttons_list()
        self._rebuild_button_action_editor()

    def _toggle_key_capture(self) -> None:
        if self._recording_macro:
            self._toggle_macro_record()
        self._capturing_key = not self._capturing_key
        self._ck_cap_btn.configure(
            text="Press Any Key..." if self._capturing_key else "Capture Key...",
            fg_color=ACCENT_RED if self._capturing_key else "#373A44",
        )
        if self._capturing_key:
            self.bind("<KeyPress>", self._on_capture_keypress)
            self.focus_set()
        else:
            self.unbind("<KeyPress>")

    def _on_capture_keypress(self, event: tk.Event) -> None:
        if not self._capturing_key:
            return
        ks = (event.keysym or "").lower()
        usage = TK_KEYSYM_TO_HID.get(ks, 0)
        if usage in (0xE0, 0xE1, 0xE2, 0xE3):
            if usage == 0xE0:
                self._ck_ctrl.set(True)
            elif usage == 0xE1:
                self._ck_shift.set(True)
            elif usage == 0xE2:
                self._ck_alt.set(True)
            elif usage == 0xE3:
                self._ck_win.set(True)
            return
        if usage:
            nm = HID_CODE_TO_NAME.get(usage, "(None)")
            self._ck_key_var.set(nm)
            self._capturing_key = False
            self.unbind("<KeyPress>")
            self._ck_cap_btn.configure(text="Capture Key...", fg_color="#373A44")

    def _save_custom_key_binding(self) -> None:
        mods = (
            (0x01 if self._ck_ctrl.get() else 0)
            | (0x02 if self._ck_shift.get() else 0)
            | (0x04 if self._ck_alt.get() else 0)
            | (0x08 if self._ck_win.get() else 0)
        )
        name_to_code = {nm: cd for nm, cd in HID_KEY_CHOICES}
        key_code = name_to_code.get(self._ck_key_var.get(), 0)
        self._apply_binding_change(k_act=0x10, hid_mods=mods, hid_key=key_code)

    def _save_macro_binding(self) -> None:
        sel = self._bm_macro_var.get()
        m_idx = int(sel.split(":", 1)[0]) - 1
        rep_mode = self._bm_rep_var.get()
        try:
            rep_cnt = max(1, min(255, int(self._bm_cnt_entry.get().strip() or "1")))
        except ValueError:
            rep_cnt = 1
        k_act = {0: 0x0D, 1: 0x0E, 2: 0x1E}.get(rep_mode, 0x0D)
        self._apply_binding_change(
            k_act=k_act,
            macro_index=m_idx,
            macro_repeat_mode=rep_mode,
            macro_repeat_count=rep_cnt,
        )

    def _reset_current_profile_buttons(self) -> None:
        self.config_state.ensure_extended()
        assert self.config_state.profiles is not None
        p_idx = max(0, min(3, self.config_state.active_profile))
        self.config_state.profiles[p_idx] = default_profile_slots()
        self._dirty_extended = True
        self._refresh_buttons_list()
        self._select_button_slot(self._selected_btn_idx)

    # Build the macro library, live recorder, and step editor tab
    def _build_macros_tab(self) -> None:
        tab = self.tab_macros
        tab.grid_columnconfigure(0, weight=4)
        tab.grid_columnconfigure(1, weight=7)
        tab.grid_rowconfigure(0, weight=1)

        # Left macro list
        left = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        left.grid(row=0, column=0, padx=(6, 6), pady=6, sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        lhdr = ctk.CTkFrame(left, fg_color="transparent")
        lhdr.grid(row=0, column=0, padx=12, pady=(10, 6), sticky="ew")
        lhdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(lhdr, text="Macro Library", font=(UI_FONT, 13, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkButton(
            lhdr, text="+ New", width=66, fg_color=ACCENT_RED, hover_color=ACCENT_RED_HOVER, command=self._add_macro
        ).grid(row=0, column=1, padx=(0, 4))
        ctk.CTkButton(lhdr, text="Delete", width=64, fg_color="#373A44", command=self._delete_macro).grid(
            row=0, column=2
        )

        self.macro_list_frame = ctk.CTkScrollableFrame(left, fg_color=SURFACE_BG, corner_radius=8)
        self.macro_list_frame.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.macro_list_frame.grid_columnconfigure(0, weight=1)

        # Right macro editor & recorder
        right = ctk.CTkFrame(tab, corner_radius=10, fg_color=CARD_BG)
        right.grid(row=0, column=1, padx=(6, 6), pady=6, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(3, weight=1)

        top_bar = ctk.CTkFrame(right, fg_color="transparent")
        top_bar.grid(row=0, column=0, padx=12, pady=(10, 6), sticky="ew")
        top_bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top_bar, text="Name:").grid(row=0, column=0, padx=(0, 6))
        self.macro_name_entry = ctk.CTkEntry(top_bar, placeholder_text="Macro Name")
        self.macro_name_entry.grid(row=0, column=1, padx=(0, 6), sticky="ew")
        ctk.CTkButton(top_bar, text="Rename", width=72, fg_color="#373A44", command=self._rename_macro).grid(
            row=0, column=2
        )

        # Recorder toolbar
        rec_bar = ctk.CTkFrame(right, fg_color=SURFACE_BG, corner_radius=8)
        rec_bar.grid(row=1, column=0, padx=12, pady=4, sticky="ew")
        self.rec_btn = ctk.CTkButton(
            rec_bar,
            text="Start Record",
            width=120,
            fg_color=ACCENT_RED,
            hover_color=ACCENT_RED_HOVER,
            command=self._toggle_macro_record,
        )
        self.rec_btn.pack(side="left", padx=10, pady=8)
        self.rec_delay_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            rec_bar, text="Record Delays", variable=self.rec_delay_var, fg_color=ACCENT_RED
        ).pack(side="left", padx=8)
        self.rec_pad_lbl = ctk.CTkLabel(
            rec_bar, text="Click here to capture mouse/keyboard during record", font=(UI_FONT, 11), text_color="#9AA0AA"
        )
        self.rec_pad_lbl.pack(side="left", padx=8)

        # Quick add step bar
        add_bar = ctk.CTkFrame(right, fg_color=SURFACE_BG, corner_radius=8)
        add_bar.grid(row=2, column=0, padx=12, pady=4, sticky="ew")
        key_names = [nm for nm, cd in HID_KEY_CHOICES if cd != 0]
        self.step_key_var = tk.StringVar(value="A")
        ctk.CTkOptionMenu(add_bar, values=key_names, width=105, variable=self.step_key_var, fg_color="#1D1E22").pack(
            side="left", padx=(8, 4), pady=7
        )
        ctk.CTkButton(add_bar, text="+ Key Tap", width=80, fg_color="#373A44", command=self._add_macro_key_tap).pack(
            side="left", padx=3
        )
        self.step_delay_entry = ctk.CTkEntry(add_bar, width=54)
        self.step_delay_entry.insert(0, "30")
        self.step_delay_entry.pack(side="left", padx=(8, 3))
        ctk.CTkButton(add_bar, text="+ Delay ms", width=82, fg_color="#373A44", command=self._add_macro_delay).pack(
            side="left", padx=3
        )
        ctk.CTkButton(
            add_bar, text="+ L-Click", width=76, fg_color="#373A44", command=lambda: self._add_macro_mouse_tap(1)
        ).pack(side="left", padx=3)

        # Steps scroll list
        self.macro_steps_frame = ctk.CTkScrollableFrame(right, fg_color=SURFACE_BG, corner_radius=8)
        self.macro_steps_frame.grid(row=3, column=0, padx=12, pady=4, sticky="nsew")
        self.macro_steps_frame.grid_columnconfigure(0, weight=1)

        # Step management footer
        step_ftr = ctk.CTkFrame(right, fg_color="transparent")
        step_ftr.grid(row=4, column=0, padx=12, pady=(4, 10), sticky="ew")
        ctk.CTkButton(step_ftr, text="Move Up", width=78, fg_color="#373A44", command=lambda: self._move_step(-1)).pack(
            side="left", padx=(0, 4)
        )
        ctk.CTkButton(step_ftr, text="Move Down", width=84, fg_color="#373A44", command=lambda: self._move_step(1)).pack(
            side="left", padx=4
        )
        ctk.CTkButton(step_ftr, text="Del Step", width=78, fg_color="#373A44", command=self._delete_step).pack(
            side="left", padx=4
        )
        ctk.CTkButton(step_ftr, text="Clear All", width=78, fg_color="#373A44", command=self._clear_steps).pack(
            side="left", padx=4
        )

    def _refresh_macro_list(self) -> None:
        for ch in self.macro_list_frame.winfo_children():
            ch.destroy()
        macros = self.config_state.macros
        if not macros:
            self._selected_macro_idx = -1
            ctk.CTkLabel(
                self.macro_list_frame, text="No macros yet. Click '+ New'.", text_color="#9AA0AA"
            ).grid(row=0, column=0, padx=12, pady=24)
            self._refresh_macro_steps()
            return
        if self._selected_macro_idx < 0 or self._selected_macro_idx >= len(macros):
            self._selected_macro_idx = 0
        for idx, m in enumerate(macros):
            sel = idx == self._selected_macro_idx
            ctk.CTkButton(
                self.macro_list_frame,
                text=f"{idx + 1}. {m.name}  ({len(m.steps)} steps)",
                anchor="w",
                fg_color="#3E2326" if sel else "#2D3038",
                border_width=1 if sel else 0,
                border_color=ACCENT_RED if sel else "#2D3038",
                hover_color="#3A3D47",
                command=lambda i=idx: self._select_macro(i),
            ).grid(row=idx, column=0, padx=6, pady=3, sticky="ew")
        self._select_macro(self._selected_macro_idx)

    def _select_macro(self, idx: int) -> None:
        self._selected_macro_idx = idx
        self._selected_step_idx = -1
        m = self.config_state.macros[idx]
        self.macro_name_entry.delete(0, "end")
        self.macro_name_entry.insert(0, m.name)
        for b_idx, ch in enumerate(self.macro_list_frame.winfo_children()):
            if isinstance(ch, ctk.CTkButton):
                sel = b_idx == idx
                ch.configure(
                    fg_color="#3E2326" if sel else "#2D3038",
                    border_width=1 if sel else 0,
                    border_color=ACCENT_RED if sel else "#2D3038",
                )
        self._refresh_macro_steps()

    def _refresh_macro_steps(self) -> None:
        for ch in self.macro_steps_frame.winfo_children():
            ch.destroy()
        if not (0 <= self._selected_macro_idx < len(self.config_state.macros)):
            return
        steps = self.config_state.macros[self._selected_macro_idx].steps
        if not steps:
            ctk.CTkLabel(
                self.macro_steps_frame, text="Macro empty. Use Start Record or + Key Tap.", text_color="#9AA0AA"
            ).grid(row=0, column=0, padx=12, pady=24)
            return
        for idx, st in enumerate(steps):
            sel = idx == self._selected_step_idx
            ctk.CTkButton(
                self.macro_steps_frame,
                text=f"{idx + 1:02d}.  {st.display_text()}",
                anchor="w",
                height=30,
                fg_color="#3E2326" if sel else "#2F323B",
                hover_color="#3B3E48",
                command=lambda i=idx: self._select_macro_step(i),
            ).grid(row=idx, column=0, padx=6, pady=2, sticky="ew")

    def _select_macro_step(self, idx: int) -> None:
        self._selected_step_idx = idx
        self._refresh_macro_steps()

    def _add_macro(self) -> None:
        idx = len(self.config_state.macros) + 1
        self.config_state.macros.append(MacroDef(name=f"Macro {idx}"))
        self._selected_macro_idx = len(self.config_state.macros) - 1
        self._dirty_extended = True
        self._refresh_macro_list()

    def _delete_macro(self) -> None:
        if 0 <= self._selected_macro_idx < len(self.config_state.macros):
            del_idx = self._selected_macro_idx
            self.config_state.macros.pop(del_idx)
            # Keep any profile button bindings pointing to valid macro slots after removal
            if self.config_state.profiles:
                slot_defaults = {hw_slot: def_act for _kid, _nm, hw_slot, def_act in BUTTON_SLOTS}
                for prof in self.config_state.profiles:
                    for hw_slot, binding in enumerate(prof):
                        if binding.k_act in (0x0D, 0x0E, 0x1E, 0x1F):
                            if binding.macro_index == del_idx:
                                prof[hw_slot] = ButtonBinding(k_act=slot_defaults.get(hw_slot, 0x01))
                            elif binding.macro_index > del_idx:
                                binding.macro_index -= 1
            self._selected_macro_idx = min(del_idx, len(self.config_state.macros) - 1)
            self._dirty_extended = True
            self._refresh_macro_list()
            self._refresh_buttons_list()
            self._select_button_slot(self._selected_btn_idx)

    def _rename_macro(self) -> None:
        if 0 <= self._selected_macro_idx < len(self.config_state.macros):
            nm = self.macro_name_entry.get().strip()
            if nm:
                self.config_state.macros[self._selected_macro_idx].name = nm
                self._dirty_extended = True
                self._refresh_macro_list()
                self._refresh_buttons_list()

    def _current_macro(self) -> Optional[MacroDef]:
        if 0 <= self._selected_macro_idx < len(self.config_state.macros):
            return self.config_state.macros[self._selected_macro_idx]
        self._add_macro()
        return self.config_state.macros[self._selected_macro_idx]

    def _add_macro_key_tap(self) -> None:
        m = self._current_macro()
        if not m:
            return
        name_to_code = {nm: cd for nm, cd in HID_KEY_CHOICES}
        code = name_to_code.get(self.step_key_var.get(), 0x04)
        m.steps.append(MacroStep(kind="key_down", code=code, delay_ms=20))
        m.steps.append(MacroStep(kind="key_up", code=code, delay_ms=20))
        self._dirty_extended = True
        self._refresh_macro_list()

    def _add_macro_delay(self) -> None:
        m = self._current_macro()
        if not m:
            return
        try:
            ms = max(1, min(5000, int(self.step_delay_entry.get().strip() or "30")))
        except ValueError:
            ms = 30
        m.steps.append(MacroStep(kind="delay", delay_ms=ms))
        self._dirty_extended = True
        self._refresh_macro_list()

    def _add_macro_mouse_tap(self, btn_id: int) -> None:
        m = self._current_macro()
        if not m:
            return
        m.steps.append(MacroStep(kind="mouse_down", code=btn_id, delay_ms=20))
        m.steps.append(MacroStep(kind="mouse_up", code=btn_id, delay_ms=20))
        self._dirty_extended = True
        self._refresh_macro_list()

    def _move_step(self, delta: int) -> None:
        if not (0 <= self._selected_macro_idx < len(self.config_state.macros)):
            return
        steps = self.config_state.macros[self._selected_macro_idx].steps
        i = self._selected_step_idx
        j = i + delta
        if 0 <= i < len(steps) and 0 <= j < len(steps):
            steps[i], steps[j] = steps[j], steps[i]
            self._selected_step_idx = j
            self._dirty_extended = True
            self._refresh_macro_steps()

    def _delete_step(self) -> None:
        if not (0 <= self._selected_macro_idx < len(self.config_state.macros)):
            return
        steps = self.config_state.macros[self._selected_macro_idx].steps
        if 0 <= self._selected_step_idx < len(steps):
            steps.pop(self._selected_step_idx)
            self._selected_step_idx = min(self._selected_step_idx, len(steps) - 1)
            self._dirty_extended = True
            self._refresh_macro_list()

    def _clear_steps(self) -> None:
        if 0 <= self._selected_macro_idx < len(self.config_state.macros):
            self.config_state.macros[self._selected_macro_idx].steps.clear()
            self._selected_step_idx = -1
            self._dirty_extended = True
            self._refresh_macro_list()

    def _toggle_macro_record(self) -> None:
        if self._capturing_key:
            self._toggle_key_capture()
        self._recording_macro = not self._recording_macro
        if self._recording_macro:
            self._current_macro()
            self._last_rec_ts = time.perf_counter()
            self.rec_btn.configure(text="Stop Record", fg_color="#B71C1C")
            self.bind("<KeyPress>", self._on_rec_key_press)
            self.bind("<KeyRelease>", self._on_rec_key_release)
            self.rec_pad_lbl.bind("<ButtonPress-1>", lambda _e: self._record_mouse_event("mouse_down", 1))
            self.rec_pad_lbl.bind("<ButtonRelease-1>", lambda _e: self._record_mouse_event("mouse_up", 1))
            self.rec_pad_lbl.bind("<ButtonPress-3>", lambda _e: self._record_mouse_event("mouse_down", 2))
            self.rec_pad_lbl.bind("<ButtonRelease-3>", lambda _e: self._record_mouse_event("mouse_up", 2))
            self.focus_set()
        else:
            self.rec_btn.configure(text="Start Record", fg_color=ACCENT_RED)
            self.unbind("<KeyPress>")
            self.unbind("<KeyRelease>")
            self.rec_pad_lbl.unbind("<ButtonPress-1>")
            self.rec_pad_lbl.unbind("<ButtonRelease-1>")
            self.rec_pad_lbl.unbind("<ButtonPress-3>")
            self.rec_pad_lbl.unbind("<ButtonRelease-3>")
            self._refresh_macro_list()

    def _append_recorded_delay(self, m: MacroDef) -> None:
        now = time.perf_counter()
        if self.rec_delay_var.get() and m.steps:
            dt_ms = max(5, min(2000, int((now - self._last_rec_ts) * 1000)))
            m.steps.append(MacroStep(kind="delay", delay_ms=dt_ms))
        self._last_rec_ts = now

    def _on_rec_key_press(self, event: tk.Event) -> None:
        if not self._recording_macro:
            return
        usage = TK_KEYSYM_TO_HID.get((event.keysym or "").lower(), 0)
        if not usage:
            return
        m = self._current_macro()
        if m:
            self._append_recorded_delay(m)
            m.steps.append(MacroStep(kind="key_down", code=usage, delay_ms=0))
            self._dirty_extended = True
            self._refresh_macro_steps()

    def _on_rec_key_release(self, event: tk.Event) -> None:
        if not self._recording_macro:
            return
        usage = TK_KEYSYM_TO_HID.get((event.keysym or "").lower(), 0)
        if not usage:
            return
        m = self._current_macro()
        if m:
            self._append_recorded_delay(m)
            m.steps.append(MacroStep(kind="key_up", code=usage, delay_ms=0))
            self._dirty_extended = True
            self._refresh_macro_steps()

    def _record_mouse_event(self, kind: str, btn_id: int) -> None:
        if not self._recording_macro:
            return
        m = self._current_macro()
        if m:
            self._append_recorded_delay(m)
            m.steps.append(MacroStep(kind=kind, code=btn_id, delay_ms=0))
            self._dirty_extended = True
            self._refresh_macro_steps()

    # Handlers for DPI stage sliders, color swatches, fire delay, and OS pointer controls
    def _on_dpi_slider(self, idx: int, step_idx: int) -> None:
        step_idx = max(0, min(len(DPI_VALUES) - 1, step_idx))
        dpi = DPI_VALUES[step_idx]
        self._dpi_stage_rows[idx]["label"].configure(text=f"{dpi} DPI")

    def _pick_dpi_color(self, idx: int) -> None:
        r, g, b = self._dpi_stage_rows[idx]["rgb4"]
        cur_hex = f"#{r * 17:02x}{g * 17:02x}{b * 17:02x}"
        chosen = colorchooser.askcolor(color=cur_hex, title=f"Select Stage {idx + 1} DPI Color")
        if chosen and chosen[1]:
            rgb4 = DpiStage.rgb4_from_hex(chosen[1])
            self._dpi_stage_rows[idx]["rgb4"] = rgb4
            hx = f"#{rgb4[0] * 17:02x}{rgb4[1] * 17:02x}{rgb4[2] * 17:02x}"
            self._dpi_stage_rows[idx]["color_btn"].configure(fg_color=hx, hover_color=hx)

    def _on_fire_slider(self, v: float) -> None:
        val = int(round(v))
        self.fire_time_var.set(val)
        self.fire_lbl.configure(text=f"{val} ms")

    def _on_os_slider(self, _v: float = 0.0) -> None:
        self.sens_lbl.configure(text=f"{int(round(self.sens_slider.get()))}/11")
        self.scroll_lbl.configure(text=f"{int(round(self.scroll_slider.get()))}/11")

    # Synchronize state between MouseConfig dataclass and UI controls
    def _load_config_into_ui(self, cfg: MouseConfig) -> None:
        self._loading_ui = True
        try:
            cfg.ensure_extended()
            self.config_state = copy.deepcopy(cfg)

            p_idx = max(0, min(3, cfg.active_profile))
            self.profile_var.set(PROFILE_NAMES[p_idx])

            hz = cfg.polling_rate_hz if cfg.polling_rate_hz in (125, 250, 500, 1000) else 500
            self.polling_var.set(f"{hz} Hz")
            self.active_stage_var.set(max(0, min(5, cfg.active_dpi_stage)))

            for idx in range(6):
                st = cfg.dpi_stages[idx]
                row = self._dpi_stage_rows[idx]
                row["enabled"].set(st.enabled)
                snapped = snap_dpi(st.dpi)
                step_idx = DPI_VALUES.index(snapped)
                row["slider"].set(step_idx)
                row["label"].configure(text=f"{snapped} DPI")
                row["rgb4"] = (st.r, st.g, st.b)
                hx = st.hex_color()
                row["color_btn"].configure(fg_color=hx, hover_color=hx)

            ft = max(10, min(250, int(cfg.fire_time or 50)))
            self.fire_time_var.set(ft)
            self.fire_slider.set(ft)
            self.fire_lbl.configure(text=f"{ft} ms")

            self.sens_slider.set(max(1, min(11, cfg.os_sensitivity)))
            self.scroll_slider.set(max(1, min(11, cfg.os_scroll_lines)))
            self._on_os_slider()

            # RGB state
            self.led_mode_var.set(self.led_mode_names[max(0, min(13, cfg.led_mode))])
            self.led_bright_var.set(min(6, max(0, cfg.led_brightness)))
            self.led_speed_var.set(min(7, max(0, cfg.led_speed)))
            self.led_sym_var.set(bool(cfg.led_symmetry))
            self.led_dir_var.set(int(cfg.led_direction or 0))
            if cfg.led_user_colors and len(cfg.led_user_colors) >= 7:
                self.led_user_colors = list(cfg.led_user_colors[:7])
            else:
                self.led_user_colors = list(DEFAULT_LED_USER_COLORS)
                self.led_user_colors[0] = cfg.led_color
            mask = cfg.led_color_mask or 0x7F
            for i in range(7):
                self.led_cyc_vars[i].set(bool(mask & (1 << i)))

            if cfg.react_enabled and cfg.react_types:
                type_map = dict(LED_REACT_TYPES)
                for i in range(8):
                    self.react_en_vars[i].set(bool(cfg.react_enabled[i]))
                    self.react_type_vars[i].set(type_map.get(cfg.react_types[i], LED_REACT_TYPES[0][1]))

            self._rebuild_rgb_subsettings()
            self._refresh_buttons_list()
            self._select_button_slot(self._selected_btn_idx)
            self._refresh_macro_list()
        finally:
            self._loading_ui = False

    def _collect_config_from_ui(self) -> MouseConfig:
        hz = int(self.polling_var.get().split()[0])
        stages: List[DpiStage] = []
        for idx in range(6):
            row = self._dpi_stage_rows[idx]
            step_idx = max(0, min(len(DPI_VALUES) - 1, int(round(row["slider"].get()))))
            r, g, b = row["rgb4"]
            stages.append(DpiStage(enabled=bool(row["enabled"].get()), dpi=DPI_VALUES[step_idx], r=r, g=g, b=b))

        mode_id = self._current_led_mode_id()
        bright = 7 if mode_id == 13 else min(6, max(0, int(self.led_bright_var.get())))
        cyc_mask = 0
        for i in range(7):
            if self.led_cyc_vars[i].get():
                cyc_mask |= 1 << i
        if cyc_mask == 0:
            cyc_mask = 0x7F

        react_name_to_id = {nm: rid for rid, nm in LED_REACT_TYPES}
        react_en = [bool(v.get()) for v in self.react_en_vars]
        react_types = [react_name_to_id.get(v.get(), 0) for v in self.react_type_vars]

        self.config_state.active_profile = PROFILE_NAMES.index(self.profile_var.get())
        self.config_state.polling_rate_hz = hz
        self.config_state.active_dpi_stage = int(self.active_stage_var.get())
        self.config_state.dpi_stages = stages
        self.config_state.led_mode = mode_id
        self.config_state.led_brightness = bright
        self.config_state.led_speed = min(7, max(0, int(self.led_speed_var.get())))
        self.config_state.led_color = self.led_user_colors[0]
        self.config_state.led_user_colors = list(self.led_user_colors)
        self.config_state.led_color_mask = cyc_mask
        self.config_state.led_symmetry = bool(self.led_sym_var.get())
        self.config_state.led_direction = int(self.led_dir_var.get()) & 0x03
        self.config_state.led_single_color = False
        self.config_state.react_enabled = react_en
        self.config_state.react_types = react_types
        self.config_state.fire_time = int(self.fire_time_var.get())
        self.config_state.os_sensitivity = int(round(self.sens_slider.get()))
        self.config_state.os_scroll_lines = int(round(self.scroll_slider.get()))
        return self.config_state

    # Device discovery, EEPROM reading, and flashing changes back to hardware
    def _update_device_status_pill(self) -> None:
        if self.device_info:
            self.status_pill.configure(
                text=f"Connected: {self.device_info.product_name} ({self.device_info.vid:04X}:{self.device_info.pid:04X})",
                fg_color="#1F5E34",
            )
        else:
            self.status_pill.configure(text="Mouse Not Connected (Offline / Demo)", fg_color="#7A3E1E")

    def refresh_device(self, read_from_hw: bool = False) -> None:
        self.device_info = find_feature_interface()
        self._update_device_status_pill()
        if self.device_info:
            if read_from_hw:
                self.read_from_mouse()
        else:
            self.footer_msg.configure(text="Connect EvoFox Blaze mouse or edit offline / save presets.")

    def read_from_mouse(self) -> None:
        self.device_info = find_feature_interface()
        self._update_device_status_pill()
        if not self.device_info:
            self.footer_msg.configure(text="Cannot read: EvoFox Blaze mouse not found.")
            return
        try:
            with EvoFoxMouseDevice(self.device_info) as dev:
                cfg, raw = dev.read_config(extended=True)
            self.base_eeprom = raw
            self._dirty_extended = False
            self._load_config_into_ui(cfg)
            self.footer_msg.configure(text="Loaded profile, buttons, DPI & RGB settings from mouse EEPROM.")
        except Exception as exc:
            self.footer_msg.configure(text=f"Read error: {exc}")

    def apply_to_mouse(self) -> None:
        cfg = self._collect_config_from_ui()
        if self.apply_os_var.get():
            try:
                apply_os_pointer_settings(cfg.os_sensitivity, cfg.os_scroll_lines)
            except Exception as exc:
                self.footer_msg.configure(text=f"OS pointer error: {exc}")
                return

        self.device_info = find_feature_interface()
        self._update_device_status_pill()
        if not self.device_info:
            self.footer_msg.configure(text="Mouse not connected (connect hardware to flash EEPROM).")
            return

        try:
            with EvoFoxMouseDevice(self.device_info) as dev:
                if self._dirty_extended or cfg.led_mode == 12:
                    readback = dev.apply_full_config(
                        cfg, self.base_eeprom, include_macros=bool(cfg.macros), verify=True
                    )
                else:
                    readback = dev.apply_config(cfg, self.base_eeprom, verify=True)
            if len(readback) >= len(self.base_eeprom):
                self.base_eeprom = readback
            else:
                updated = bytearray(self.base_eeprom)
                updated[: len(readback)] = readback
                self.base_eeprom = bytes(updated)
            self._dirty_extended = False
            self.footer_msg.configure(text="Applied & verified settings in mouse EEPROM.")
        except Exception as exc:
            self.footer_msg.configure(text=f"Write error: {exc}")

    # Save, load, and reset JSON presets in the user Documents folder
    def save_preset_dialog(self) -> None:
        cfg = self._collect_config_from_ui()
        path = filedialog.asksaveasfilename(
            title="Save EvoFox Blaze Preset",
            initialdir=str(_default_preset_dir()),
            initialfile=PRESET_FILENAME,
            defaultextension=".json",
            filetypes=[("JSON Presets", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return
        save_preset_json(path, cfg)
        self.footer_msg.configure(text=f"Saved preset to {Path(path).name}")

    def load_preset_dialog(self) -> None:
        path = filedialog.askopenfilename(
            title="Load EvoFox Blaze Preset",
            initialdir=str(_default_preset_dir()),
            filetypes=[("JSON Presets", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return
        try:
            cfg = load_preset_json(path)
            self._dirty_extended = True
            self._load_config_into_ui(cfg)
            self.footer_msg.configure(text=f"Loaded {Path(path).name} — click Apply to flash mouse.")
        except Exception as exc:
            self.footer_msg.configure(text=f"Preset load error: {exc}")

    def reset_defaults(self) -> None:
        cfg = MouseConfig()
        cfg.ensure_extended()
        self._dirty_extended = True
        self._load_config_into_ui(cfg)
        self.footer_msg.configure(text="Reset UI to factory defaults (click Apply to write).")


if __name__ == "__main__":
    app = BlazeControlApp()
    app.mainloop()
