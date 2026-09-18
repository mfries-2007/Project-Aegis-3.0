# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the AEGIS desktop app.

Build (from the project root):

    python -m PyInstaller AEGIS.spec --noconfirm

Output: dist/AEGIS/AEGIS.exe (one-dir build); tools/build_exe.py then
DEPLOYS AEGIS.exe + _internal\ into the project ROOT, where frozen
core/paths.py resolves BASE_DIR = the exe's folder = the project root,
so the exe shares the root's data\ and .env with dev runs natively.

Notes:
- windowed build: no console window; notifications go to the tray and
  data/logs instead of stdout.
- .env is intentionally NOT bundled (secrets). Copy yours next to the
  exe: dist/AEGIS/.env
"""

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        # The Qt stylesheet is read at runtime from app/themes/.
        ("app/themes/dark.qss", "app/themes"),
    ],
    hiddenimports=[
        # Belt-and-braces for function-level imports PyInstaller's static
        # scan does catch, but cheap to pin explicitly.
        "paper_trading.automation",
        "app.services.notification_service",
        "app.services.nightly_learning",
        "learning.statistical_validation",
        "learning.memory",
        "strategy.vwap_reversion",
        "strategy.atrsqueeze",
        "indicators.bollinger",
        "backtesting.evidence_comparison",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "tests",
        "tools",
        "tkinter",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Project AEGIS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="icon1.ico"
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Project Aegis",
)
