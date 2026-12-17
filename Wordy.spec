import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

with open(Path(SPECPATH) / "pyproject.toml", "rb") as f:
    version = tomllib.load(f)["project"]["version"]

icon = {"win32": "assets/icon.ico", "darwin": "assets/icon.icns"}.get(sys.platform)

datas = [
    ("models", "models"),
    ("src/wordy/app/assets", "wordy/app/assets"),
] + (
    collect_data_files("customtkinter")
    + collect_data_files("pyannote.audio")
)

binaries = collect_dynamic_libs("torchcodec") + collect_dynamic_libs("pywhispercpp")
hiddenimports = collect_submodules("pyannote.audio") + ["_pywhispercpp"]

a = Analysis(
    ["src/wordy/main.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Wordy",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Wordy",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Wordy.app",
        icon=icon,
        bundle_identifier="com.mattrhermanson.wordy",
        info_plist={
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
        },
    )
