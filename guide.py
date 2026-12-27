"""Start the unified map from a clone, independent of external research folders."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "demo/guide_data"
CAMPUS = ROOT / "campus-geometry"
LINK = CAMPUS / "verified_walking_connector_internal.json"

if __name__ == "__main__":
    if not LINK.is_file() or not (ROOT / "demo/local/harvard-walkways.json").is_file():
        raise SystemExit("Run Python 3.12 setup_guide.py with network access first. See README.md.")
    options = sys.argv[1:]
    page = [] if "--walk-page" in options else ["--guide"]
    if not page:
        options.remove("--walk-page")
    args = [sys.executable, "-B", str(ROOT / "demo/start.py"), "--walk", *page,
            "--port", "8926", "--walk-campus", str(CAMPUS), "--walk-yard-link", str(LINK),
            "--walk-crosswalks", str(DATA / "brattle_reviewed_osm.json"),
            "--walk-jfk", str(DATA / "reviewed_jfk_final.json"),
            "--walk-jfk-detour", str(DATA / "reviewed_detour_links.json"),
            "--walk-eliot-house-crossing", str(DATA / "reviewed_jfk_memorial_crossing.json")]
    raise SystemExit(subprocess.call(args + options, cwd=ROOT))
