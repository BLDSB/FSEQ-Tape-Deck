"""Build FSEQ Tapedeck into a self-contained one-folder Windows app.

Run:  python build.py

Produces dist/FSEQ Tapedeck/ -- copy that whole folder to any Windows PC and
double-click "FSEQ Tapedeck.exe". No Python install or pip needed on the target.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "FSEQ Tapedeck"
DIST_DIR = ROOT / "dist" / APP_NAME

README = """\
FSEQ Tapedeck -- portable build
===============================

To run: double-click "FSEQ Tapedeck.exe".
A console window opens (that's the server) and your browser opens the app.
Close the console window to quit.

Your data (recorded clips, exports, project.json) is saved in the "data"
folder next to this file. To move everything to another PC, copy this whole
folder. To back up your work, copy the "data" folder.

No Python or other install is required.
"""


def main() -> int:
    print("Building FSEQ Tapedeck with PyInstaller...")
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "fseq_tapedeck.spec", "--noconfirm"],
        cwd=ROOT,
    )
    if result.returncode != 0:
        print("Build failed.")
        return result.returncode

    if DIST_DIR.exists():
        (DIST_DIR / "README.txt").write_text(README, encoding="utf-8")
        print(f"\nDone. Portable app: {DIST_DIR}")
        print("Copy that whole folder to the other PC and run the .exe.")
    else:
        print(f"Build reported success but {DIST_DIR} is missing.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
