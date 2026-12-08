"""Package Dota 2 Midway Assistant into a standalone Windows .exe with PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "Dota2MidwayAssistant"
ICON_PATH = ROOT / "assets" / "app.ico"
SOURCE_ICON = ROOT / "assets" / "relics" / "dc_relic_eldwurms_heart.png"

EXCLUDES = (
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtPrintSupport",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "pytest",
    "tkinter",
)


def ensure_icon() -> Path:
    if not ICON_PATH.is_file() and SOURCE_ICON.is_file():
        with Image.open(SOURCE_ICON) as src:
            rgba = src.convert("RGBA")
            rgba.save(
                ICON_PATH,
                format="ICO",
                sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128)],
            )
    return ICON_PATH


def main() -> int:
    icon = ensure_icon()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        APP_NAME,
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build"),
        "--specpath",
        str(ROOT / "build"),
        "--add-data",
        f"{ROOT / 'data' / 'midway_data.json'};data",
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--add-data",
        f"{ROOT / 'scripts' / 'round_ocr.ps1'};scripts",
        "--collect-data",
        "rapidocr",
        "--collect-binaries",
        "onnxruntime",
        "--collect-data",
        "onnxruntime",
        "--hidden-import",
        "rapidocr",
        "--hidden-import",
        "onnxruntime",
    ]
    if icon.is_file():
        cmd.extend(["--icon", str(icon)])
    for mod in EXCLUDES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(ROOT / "main.py"))

    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        return result.returncode

    exe_path = ROOT / "dist" / f"{APP_NAME}.exe"
    print(f"Built executable: {exe_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
