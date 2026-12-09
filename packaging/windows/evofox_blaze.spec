# PyInstaller spec for EvoFox Blaze Control (supports portable single file or fast directory bundle)

import os
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None
PROJECT_ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
ONEFILE = os.environ.get("EVOFOX_ONEFILE", "0") == "1"

datas = [
    (os.path.join(PROJECT_ROOT, "assets"), "assets"),
    *collect_data_files("customtkinter"),
]

hiddenimports = [
    "hid_backend",
    "hid_common",
    "hid_win",
    "hid_linux",
    "protocol",
    "PIL._tkinter_finder",
]

a = Analysis(
    [os.path.join(PROJECT_ROOT, "app.py")],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "numpy", "scipy", "torch", "torchvision"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

icon_file = os.path.join(PROJECT_ROOT, "assets", "app_icon.ico")

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name="EvoFox-Blaze-Control",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        icon=icon_file if os.name == "nt" else None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="EvoFox-Blaze-Control",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        icon=icon_file if os.name == "nt" else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name="EvoFox-Blaze-Control",
    )
