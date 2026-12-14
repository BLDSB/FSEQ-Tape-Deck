# PyInstaller spec for FSEQ Tapedeck.
#
# Builds a self-contained one-folder Windows app, which installer.iss packages:
# "FSEQ Tapedeck.exe" plus its _internal folder, needing no Python or pip on
# the target PC. User data
# (clips/exports/project.json) is written to a data/ folder next to the .exe
# at runtime (see main.py), so it isn't baked into the build.
#
# Build with:  pyinstaller fseq_tapedeck.spec --noconfirm
# (or run build.py, which also compiles the installer).

from PyInstaller.utils.hooks import collect_submodules

APP_NAME = "FSEQ Tapedeck"
PKG_DIR = "fseq_tapedeck"

# uvicorn selects its event loop and HTTP/websocket protocol implementations by
# importing them by name at runtime, so a static import scan misses them.
hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("pyartnet")
    + collect_submodules("sacn")
)

a = Analysis(
    [f"{PKG_DIR}/main.py"],
    pathex=[PKG_DIR],  # so `from api import ...` and sibling modules resolve
    binaries=[],
    datas=[(f"{PKG_DIR}/static", "static")],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # keep the log window so startup errors are visible
    disable_windowed_traceback=False,
    icon="icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)
