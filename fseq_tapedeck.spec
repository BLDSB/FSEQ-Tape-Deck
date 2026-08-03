# PyInstaller spec for FSEQ Tapedeck.
#
# Builds a self-contained one-folder Windows app: dist/FSEQ Tapedeck/ holds
# "FSEQ Tapedeck.exe" plus its _internal folder. Copy that folder to any
# Windows PC and double-click the .exe -- no Python or pip needed. User data
# (clips/exports/project.json) is written to a data/ folder next to the .exe
# at runtime (see main.py), so it isn't baked into the build.
#
# Build with:  pyinstaller fseq_tapedeck.spec --noconfirm
# (or just run build.py, which also copies a README into dist/).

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
