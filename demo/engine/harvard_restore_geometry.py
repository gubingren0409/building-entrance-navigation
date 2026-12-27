"""Restore the exact reviewed campus GIS replies from their public query URLs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


FILENAMES = {"entrances.json", "functionally_accessible_pathways.json", "quincy_yard_gates.json"}
WIDENER_FILENAMES = {"widener_entrance.json", "widener_pathways.json", "widener_gate.json"}
HKS_FILENAMES = {"independent_hks_pathways.geojson", "independent_poi.geojson"}
GIS_HOST = "mapprod.cadm.harvard.edu"


def official_query(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc == GIS_HOST
            and parts.path.startswith("/server/rest/services/Hosted/")
            and parts.path.endswith("/query"))


def fetch_reviewed(receipt_path, output):
    receipt = receipt_path.read_bytes()
    records = json.loads(receipt)["records"]
    names = {row["file"] for row in records}
    if len(records) != len(names) or names not in (FILENAMES, FILENAMES | WIDENER_FILENAMES, HKS_FILENAMES):
        raise ValueError("Unexpected campus receipt contents")
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    responses = {}
    for record in records:
        url = record["request_url"]
        if not official_query(url):
            raise ValueError(f"Unexpected source for {record['file']}")
        size = record["bytes"]
        with urlopen(Request(url, headers={"User-Agent": "UniversityWalkingResearch/1.0"}), timeout=25) as reply:
            if not official_query(reply.geturl()):
                raise ValueError(f"Unexpected redirect for {record['file']}")
            raw = reply.read(size + 1)
        if len(raw) != size or sha256(raw).hexdigest() != record["sha256"]:
            raise ValueError(f"The official response has changed since review: {record['file']}")
        responses[record["file"]] = raw
    output.mkdir(parents=True)
    for filename, contents in responses.items():
        (output / filename).write_bytes(contents)
    (output / "manifest.json").write_bytes(receipt)
    return len(responses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        count = fetch_reviewed(args.receipt, args.output)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified {count} official replies under {args.output.resolve()}")
