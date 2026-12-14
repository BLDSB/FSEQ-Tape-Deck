"""Build the FSEQ Tapedeck Windows installer.

Run:  python build.py

Builds the app with PyInstaller into build/app/, then compiles installer.iss
with Inno Setup 6 into dist/installer/. No Python is needed on the target PC.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "FSEQ Tapedeck"
# PyInstaller empties its output folder on every build, so it gets a scratch
# location: running the app from there (or from dist/) creates a data/ folder
# that a rebuild must not take with it.
APP_ROOT = ROOT / "build" / "app"
APP_DIR = APP_ROOT / APP_NAME
INSTALLER_DIR = ROOT / "dist" / "installer"


def _find_iscc() -> str | None:
    """Locate Inno Setup's command-line compiler."""
    found = shutil.which("iscc")
    if found:
        return found
    for var, sub in (
        ("ProgramFiles(x86)", ""),
        ("ProgramFiles", ""),
        ("LOCALAPPDATA", "Programs"),
    ):
        base = os.environ.get(var)
        if base:
            candidate = Path(base) / sub / "Inno Setup 6" / "ISCC.exe"
            if candidate.exists():
                return str(candidate)
    return None


def main() -> int:
    if (APP_DIR / "data").exists():
        print(f"{APP_DIR / 'data'} holds files that a rebuild would delete.")
        print("Move them somewhere safe, then build again.")
        return 1

    print("Building FSEQ Tapedeck with PyInstaller...")
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "fseq_tapedeck.spec",
         "--noconfirm", "--distpath", str(APP_ROOT)],
        cwd=ROOT,
    )
    if result.returncode != 0:
        print("Build failed.")
        return result.returncode

    iscc = _find_iscc()
    if iscc is None:
        print(f"\nApp built: {APP_DIR}")
        print("No installer made: Inno Setup 6 is not installed.")
        print("Get it with:  winget install JRSoftware.InnoSetup")
        return 1

    result = subprocess.run([iscc, "installer.iss"], cwd=ROOT)
    if result.returncode != 0:
        print("Installer build failed.")
        return result.returncode
    print(f"\nDone. Installer is in {INSTALLER_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
