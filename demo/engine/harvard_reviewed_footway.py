"""Load bounded operator-reviewed closures for the exact graph in use."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import json

from harvard_notice_state import instant, official_url
from harvard_scoped_footway_masks import ScopedFootwayMask
from harvard_sources import MAX_BYTES, PageText


@dataclass(frozen=True)
class ReviewedClosure:
    mask: ScopedFootwayMask
    url: str
    label: str
    reason: str
    observed_at: datetime
    reviewed_at: datetime
    provenance: str
    source_sha256: str
    window_note: str | None = None

    def event(self):
        return {
            "key": self.mask.claim_id, "target": self.label, "scope": "reviewed_footway",
            "mode": "foot", "action": "CLOSE", "phase": "announced",
            "start": self.mask.start.isoformat(), "end": self.mask.end.isoformat(),
            "reason": self.reason, "source": self.url,
            "observed_at": self.observed_at.isoformat(), "reviewed_at": self.reviewed_at.isoformat(),
            "source_sha256": self.source_sha256, "provenance": self.provenance,
            **({"window_note": self.window_note} if self.window_note else {}),
            "native_arc_ids": sorted(self.mask.affected_arcs),
        }


def read_bounded(path):
    with path.open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Reviewed evidence exceeds the local size limit")
    return raw


def load_reviewed_footway(path, graph, *, replay=False, pdf_text=None):
    if path is None:
        return ()
    path = Path(path).resolve()
    ledger = json.loads(read_bounded(path))
    provenance = "historical_replay" if replay else "reviewed_official_schedule"
    if (ledger["schema"] != 1 or ledger["provenance"] != provenance
            or ledger["graph_version"] != graph.version):
        raise ValueError("Reviewed closures require the exact graph and matching live/replay mode")
    if not isinstance(ledger["closures"], list):
        raise ValueError("Reviewed closures must be a list")
    closures = {}
    for record in ledger["closures"]:
        closure = load_closure(record, path.parent, graph, provenance, pdf_text if replay else None)
        key = closure.mask.claim_id
        if key in closures:
            raise ValueError("Duplicate reviewed closure ID")
        closures[key] = closure
    return tuple(closures.values())


def load_closure(row, folder, graph, provenance, pdf_text=None):
    if row["mode"] != "foot" or row["action"] != "CLOSE" or row["certainty"] != "bounded_schedule":
        raise ValueError("Reviewed footway input requires a bounded pedestrian closure")
    if not all(isinstance(row[key], str) and row[key].strip()
               for key in ("id", "label", "reason", "reviewer", "source_excerpt")):
        raise ValueError("The reviewed closure requires explicit review and evidence")
    if not official_url(row["source"]) or row["source"] != row["retrieved_from"]:
        raise ValueError("Reviewed evidence needs a matching official source URL")
    source_copy = (folder / row["source_copy"]).resolve()
    if not source_copy.is_relative_to(folder) or source_copy == folder:
        raise ValueError("Retain the source copy beside the reviewed manifest")
    raw = read_bounded(source_copy)
    digest = sha256(raw).hexdigest()
    if digest != row["source_sha256"]:
        raise ValueError("The reviewed source copy differs from its receipt")
    if raw.startswith(b"%PDF-"):
        page = row.get("source_page")
        if pdf_text is None or type(page) is not int or page < 1:
            raise ValueError("PDF evidence requires an explicit historical replay reader and page")
        evidence = pdf_text(raw, page)
    else:
        parser = PageText()
        parser.feed(raw.decode("utf-8", errors="replace"))
        evidence = parser.text()
    excerpt = " ".join(row["source_excerpt"].split())
    if excerpt not in " ".join(evidence.split()):
        raise ValueError("The reviewed evidence text is absent from the source copy")
    note = row.get("window_note")
    if note is not None and (provenance != "historical_replay" or not isinstance(note, str) or not note.strip()):
        raise ValueError("A replay window note requires explicit historical evidence")
    observed, reviewed = instant(row["observed_at"]), instant(row["reviewed_at"])
    if reviewed < observed:
        raise ValueError("The review predates the recorded retrieval")
    start, end = instant(row["start"]), instant(row["end"])
    if provenance == "reviewed_official_schedule" and end <= reviewed:
        raise ValueError("An expired schedule cannot be installed through live review")
    edges = reviewed_edges(row["arcs"], graph)
    mask = ScopedFootwayMask("reviewed:" + row["id"], graph.version, start, end, edges)
    return ReviewedClosure(mask, row["source"], row["label"], row["reason"], observed, reviewed, provenance, digest, note)


def reviewed_edges(coordinates, graph):
    identities = set()
    for record in coordinates:
        index, way, start, end = (record[field] for field in ("id", "way", "from", "to"))
        if type(index) is not int or not 0 <= index < len(graph.arcs) or index in identities:
            raise ValueError("Each reviewed arc ID must be unique and present in the graph")
        arc = graph.arcs[index]
        if (arc.way, arc.start, arc.end) != (way, start, end):
            raise ValueError("A reviewed arc's map object or endpoints changed")
        identities.add(index)
    for index in identities:
        arc = graph.arcs[index]
        same_way = {edge for edge in graph.physical[tuple(sorted((arc.start, arc.end)))]
                    if graph.arcs[edge].way == arc.way}
        if not same_way <= identities:
            raise ValueError("A reviewed physical facility closure needs every mapped direction")
    return frozenset(identities)
