"""Set up the public-query campus layers locally. No runtime state is bundled."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen

from setup_demo import ROOT, environment, install, run

DATA = ROOT / "demo/guide_data"
CAMPUS = ROOT / "campus-geometry"
LINK = CAMPUS / "verified_walking_connector_internal.json"
ENGINE = ROOT / "demo/engine"


def verified_download(url, digest, output):
    if output.exists():
        data = output.read_bytes()
    else:
        with urlopen(Request(url, headers={"User-Agent": "Harvard walking classroom demo"}), timeout=40) as resp:
            data = resp.read(8 * 1024 * 1024)
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected content for {output.name}. Keep the reviewed hash unchanged.")
    if not output.exists():
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(data)
    print("Verified", output.name)


def restore(nav):
    receipt = DATA / "manifest.json"
    if not CAMPUS.exists():
        run(nav, "-B", ENGINE / "harvard_restore_geometry.py", receipt, CAMPUS)
    if (CAMPUS / "manifest.json").read_bytes() != receipt.read_bytes():
        raise ValueError("Campus receipt mismatch. Keep existing data and check a fresh clone.")
    for row in json.loads(receipt.read_bytes())["records"]:
        if sha256((CAMPUS / row["file"]).read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Campus data changed: " + row["file"])
    if not LINK.exists():
        run(nav, "-B", ENGINE / "harvard_restore_yard_link.py", CAMPUS, LINK)
    walk, = json.loads((DATA / "walk_sources.json").read_bytes())
    verified_download(walk["url"], walk["sha"], ROOT / "demo/local/harvard-walkways.json")
    try:
        verified_download(
            "https://gsas.harvard.edu/sites/default/files/styles/large_news_1/public/"
            "2023-02/20220511_StuCenterShots_DS_023.jpg?itok=Q1MSKLoL",
            "08039c514059e4966f96af2c8228c03cdfd081aeda471e89fadcdd48a61e55dd",
            ROOT / "demo/web/entrance_photos/lehman-facade.jpg")
    except (OSError, ValueError) as exc:
        print("Optional Lehman photo unavailable. Aerial view is still available.", exc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Also install and test local CPU YOLO inference")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error("Use Python 3.12 or uv run --no-project --python 3.12 python setup_guide.py")
    if args.full:
        run(sys.executable, "-B", ROOT / "setup_demo.py")
    else:
        run(sys.executable, "-B", ROOT / "restore.py")
    nav = environment(".venv")
    if not args.full:
        install(nav, "-r", "requirements.txt")
    try:
        restore(nav)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Campus restore incomplete: {error}. Retry with network access. See README.md.")
    print("Ready. Run start-guide.cmd or", nav, "-B guide.py")
