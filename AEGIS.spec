# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the AEGIS desktop app.

Build (from the project root):

    python -m PyInstaller AEGIS.spec --noconfirm

Output: dist/AEGIS/AEGIS.exe (one-dir build — keep the whole dist/AEGIS
folder; data, logs, and .env live NEXT TO AEGIS.exe, see core/paths.py).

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
        "learning.statistical_validation",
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
    name="AEGIS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AEGIS",
)
