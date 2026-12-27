"""Load the dated Cambridge JFK sidewalk record for an isolated historical experiment."""
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from tempfile import TemporaryDirectory
from pathlib import Path

from harvard_notices import at
from harvard_reviewed_footway import load_reviewed_footway, read_bounded


SIDEWALK = 843886549
CROSSING = 816847848
ORIGIN = 7629147475
WEST_LANDING = 7628615194
CORNER = 7628877404
DAY = date(2025, 6, 17)
START = at(DAY, time())
END = at(DAY + timedelta(days=3), time())
EXCERPT = "Sidewalk shutdown on JFK Street adjacent to Eliot House through Friday to install fencing"


def pdf_text(raw, page):
    import pymupdf

    with pymupdf.open(stream=raw, filetype="pdf") as document:
        if page > len(document):
            raise ValueError("Reviewed evidence page is outside the PDF")
        return document[page - 1].get_text()


def load_archive(folder, graph, *, use_detected_draft=False):
    receipts = json.loads((folder / "city_pdf_receipts.json").read_bytes())
    first, following, separate = receipts
    for expected, record in zip(("06162025", "06232025", "06302025"), receipts, strict=True):
        if record["status"] != "FETCHED" or record["file"] != f"minutes{expected}.pdf":
            raise ValueError("Unexpected Cambridge minutes in the evidence set")
        raw = read_bounded(folder / record["file"])
        if sha256(raw).hexdigest() != record["sha256"] or len(raw) != record["bytes"]:
            raise ValueError("The archived Cambridge minutes differ from the retrieval receipt")

    arcs = [{"id": arc.id, "way": arc.way, "from": arc.start, "to": arc.end}
            for arc in graph.arcs if arc.way == SIDEWALK]
    if len(arcs) != 24:
        raise ValueError("The reviewed JFK sidewalk chain changed")
    draft = detected_jfk_draft(folder, first) if use_detected_draft else None
    row = {"id": "cambridge-2025-06-16-jfk-eliot-sidewalk", "label": "JFK Street sidewalk at Eliot House",
           "reason": "Fence installation", "mode": "foot", "action": "CLOSE", "certainty": "bounded_schedule",
           "source": first["url"], "retrieved_from": first["url"], "source_copy": first["file"],
           "source_sha256": first["sha256"], "source_page": 4, "source_excerpt": draft["quote"] if draft else EXCERPT,
           "observed_at": first["observed_at"], "reviewed_at": datetime.now(timezone.utc).isoformat(),
           "reviewer": "Cambridge minutes and independently checked JFK sidewalk mapping",
           "start": START.isoformat(), "end": END.isoformat(), "arcs": arcs,
           "window_note": "Replay days June 17–19, 2025. City minutes say through Friday and give no hours."}
    ledger = {"schema": 1, "graph_version": graph.version, "provenance": "historical_replay", "closures": [row]}
    path = folder / "reviewed_jfk_city_closure.json"
    path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    reviewed = load_reviewed_footway(path, graph, replay=True, pdf_text=pdf_text)
    controls = []
    with TemporaryDirectory(dir=folder) as temporary:
        control = Path(temporary) / "control.json"
        for control_name, updates, record in (
            ("wrong_page", {"source_page": 1}, first),
            ("separate_memorial_drive_crosswalk", {}, separate),
            ("following_week_occasional_closures_not_original_interval", {"source_page": 3}, following),
        ):
            sample = deepcopy(ledger)
            control_raw = read_bounded(folder / record["file"])
            (control.parent / record["file"]).write_bytes(control_raw)
            sample["closures"][0].update(source=record["url"], retrieved_from=record["url"],
                                        source_copy=record["file"], source_sha256=record["sha256"], **updates)
            control.write_text(json.dumps(sample), encoding="utf-8")
            expect_rejection(control, graph, controls, control_name, replay=True, pdf_text=pdf_text)
    expect_rejection(path, graph, controls, "normal_live_mode", replay=False, pdf_text=pdf_text)
    expect_rejection(path, graph, controls, "missing_explicit_pdf_reader", replay=True)
    return (reviewed, controls, draft) if use_detected_draft else (reviewed, controls)


def detected_jfk_draft(folder, source):
    from harvard_city_minutes_trial import run_document

    raw = read_bounded(folder / source["file"])
    if sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError("The minutes changed before draft extraction")
    draft_source = run_document(raw, source["url"])
    claims = draft_source["arms"]["same_rules_row"]["claims"]
    if draft_source["meeting_date"] != "2025-06-16":
        raise ValueError("This replay's reviewed relationship requires the June 16 minutes")
    matches = [claim for claim in claims
               if claim["project"] == "10 Dunster (Eliot House)" and claim["road"] == "JFK Street"
               and claim["scope"] == "sidewalk" and claim["action"] == "CLOSE" and claim["modes"] == ["foot"]
               and claim["time_evidence"] == "through Friday" and claim["phase"] == "reported"
               and {line["page"] for line in claim["lines"]} == {4}]
    if len(matches) != 1:
        raise ValueError("No unique PDF draft matches the reviewed JFK relationship")
    return matches[0]


def expect_rejection(path, graph, controls, name, **options):
    try:
        load_reviewed_footway(path, graph, **options)
    except ValueError as error:
        controls.append({"case": name, "rejected": str(error)})
    else:
        raise AssertionError(f"Unqualified replay accepted: {name}")


def controlled_yard_policy(template):
    first, last = DAY - timedelta(days=1), DAY + timedelta(days=4)
    return replace(template, start=at(first, time()), end=at(last + timedelta(days=1), time()),
                   public_from=first, public_through=last, observed=first,
                   data={**template.data, "status_basis": "Controlled public access for the archived JFK notice replay."})
