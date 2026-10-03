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
    # No runtime data files: the theme is generated in code by
    # ui/theme.py (theme().qss() -> app.setStyleSheet), so the old
    # app/themes/dark.qss no longer exists and a datas entry pointing at
    # it made PyInstaller fail the build outright (2026-10-03).
    datas=[],
    hiddenimports=[
        # Belt-and-braces for function-level imports PyInstaller's static
        # scan does catch, but cheap to pin explicitly.
        "paper_trading.automation",
        "app.services.notification_service",
        "app.services.nightly_learning",
        "learning.statistical_validation",
        "learning.memory",
        "strategy.vwap_reversion",
        # Was "strategy.atrsqueeze" — that module no longer exists (the
        # squeeze strategies are strategy.squeeze_breakout and
        # strategy.keltner_squeeze), so PyInstaller logged
        # "Hidden import ... not found" on every build.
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
    name="AEGIS",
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
    name="AEGIS",
)
