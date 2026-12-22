"""Install the navigation and CPU detector environments without launching the UI."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
UV = shutil.which("uv")


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def environment(folder):
    python = ROOT / folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.create(ROOT / folder, with_pip=not UV)
    return python


def install(python, *packages, cpu=False):
    if UV:
        options = ["--torch-backend", "cpu"] if cpu else []
        run(UV, "pip", "install", "--python", python, *options, *packages)
    else:
        if cpu and sys.platform in ("win32", "linux"):
            run(python, "-m", "pip", "install", "torch", "torchvision",
                "--index-url", "https://download.pytorch.org/whl/cpu")
        run(python, "-m", "pip", "install", *packages)


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Use Python 3.12 (Windows: py -3.12 setup_demo.py)")
    run(sys.executable, "-B", "restore.py")
    nav = environment(".venv")
    install(nav, "-r", "requirements.txt")
    detector = environment("demo/local/yolo-env")
    install(detector, "ultralytics==8.4.251", cpu=True)
    run(nav, "-B", "-m", "cv.colab_results", "--version", "final")
    print("Ready. Start with:", nav, "-B demo/start.py")
