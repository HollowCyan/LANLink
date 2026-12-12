"""Build the standalone LANLink executable with PyInstaller.

Usage:
    python build_tools/build_exe.py

Output:
    dist/LANLink.exe
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
VERSION = ROOT / "build_tools" / "version_info.txt"


def main() -> int:
    if not (ASSETS / "icon.ico").exists():
        subprocess.run([sys.executable, str(ROOT / "build_tools" / "make_icon.py")], check=True)

    for path in (DIST, BUILD):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--uac-admin",
        "--name",
        "LANLink",
        "--icon",
        str(ASSETS / "icon.ico"),
        "--version-file",
        str(VERSION),
        "--add-data",
        f"{ASSETS}{os.pathsep}assets",
        "--collect-submodules",
        "qrcode",
        "--hidden-import",
        "pythoncom",
        "--hidden-import",
        "pywintypes",
        "--hidden-import",
        "win32com.client",
        "--distpath",
        str(DIST),
        "--workpath",
        str(BUILD),
        "--specpath",
        str(BUILD),
        str(ROOT / "app.py"),
    ]
    print("running:", " ".join(args))
    return subprocess.call(args, cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
