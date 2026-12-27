"""Compare notice scope on the existing Cambridge study; leave Harvard routing unchanged."""

import argparse
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from statistics import median
from time import perf_counter_ns

from harvard_graph import PROJECT
from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_notices import DATE, NY, first_date
from harvard_project_feed import ProjectUpdates, WEEKDAY
from harvard_sources import PageText
from harvard_terminal_refinement_trial import LAMONT_START


SOURCE = "https://www.cambridgema.gov/departments/publicworks/cityprojects/2025/linearparkreconstructionproject"
CORRIDOR = "linear_path:russell_fieldhouse_to_cambridge_somerville_line"
PARK = "linear_park:park"
SEGMENT = r"Linear Path between the Russell Fieldhouse and the Cambridge[-–]Somerville City line"
DATED_CLOSURE = re.compile(rf"{DATE.pattern}:\s+{SEGMENT} will be closed\.", re.I)
REOPEN_TITLE = re.compile(rf"Linear Park Scheduled to Fully Reopen {DATE.pattern}", re.I)
REOPEN_LEAD = re.compile(
    rf"The City of Cambridge is pleased to announce the reopening of Linear Park on {WEEKDAY}{DATE.pattern}\b", re.I,
)
PROJECT_SCOPE = re.compile(
    r"Linear Park between the Russell Field(?:\s+Fieldhouse|house) and the Cambridge[-–]Somerville city line",
    re.I,
)


class SchedulePanel(HTMLParser):
    """Capture the project schedule panel without guessing a heading boundary."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.count = 0
        self.text = PageText()

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            if tag == "div" and dict(attrs).get("id") == "tabs-2":
                self.depth = 1
                self.count += 1
            return
        self.depth += tag == "div"
        self.text.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= tag == "div"
            self.text.handle_endtag(tag)

    def handle_data(self, data):
        if self.depth:
            self.text.handle_data(data)


def archived_claims(latest, schedule, site_text, source):
    """Bind scheduled changes to the explicitly described construction corridor."""
    if source != SOURCE or not PROJECT_SCOPE.search(site_text):
        return []
    closures = [(index, match) for index, line in enumerate(schedule) if (match := DATED_CLOSURE.fullmatch(line))]
    output = []
    start = None
    if len(closures) == 1:
        closure_index, closure_match = closures[0]
        start = first_date(closure_match[0])
        output.append({"action": "CLOSE", "scope": CORRIDOR, "effective_date": start.isoformat(), "precision": "day",
                       "mode": "foot_and_bicycle", "evidence_panel": "Schedule", "evidence_line": closure_index + 1,
                       "assertion": "publisher_schedule", "opens_live_route": False})
    openings = [(i, first_date(line)) for i, line in enumerate(latest) if REOPEN_TITLE.fullmatch(line)]
    if len(openings) == 1:
        index, day = openings[0]
        lead = REOPEN_LEAD.match(latest[index + 1]) if index + 1 < len(latest) else None
        if lead and (start is None or day > start) and day == first_date(lead[0]):
            output.append({"action": "REOPEN", "scope": PARK, "effective_date": day.isoformat(),
                           "precision": "day", "mode": "foot_and_bicycle", "evidence_panel": "The Latest",
                           "evidence_line": index + 2,
                           "assertion": "publisher_schedule", "opens_live_route": False})
    return output


def load_capture(capture, body):
    receipt = json.loads(capture.read_bytes())
    assert receipt["url"] == SOURCE
    content = body.read_bytes()
    assert sha256(content).hexdigest() == receipt["sha256"]
    html = content.decode(receipt["charset"])
    page, updates, schedule = PageText(), ProjectUpdates(), SchedulePanel()
    for parser in (page, updates, schedule):
        parser.feed(html)
        parser.close()
    site_text = page.text()
    assert updates.panels == 1 and not updates.depth
    assert schedule.count == 1 and not schedule.depth
    latest = [line for section in updates.sections for line in section.text().splitlines()]
    return receipt, site_text, latest, schedule.text.text().splitlines()


def check_scopes(site_text, latest, schedule):
    title = next(line for line in latest if REOPEN_TITLE.fullmatch(line))
    lead = latest[latest.index(title) + 1]
    closure = next(line for line in schedule if DATED_CLOSURE.fullmatch(line))

    def substitute(lines, old, new):
        return [new if line == old else line for line in lines]

    tests = {
        "publisher_page": (latest, schedule, site_text, SOURCE, ["CLOSE", "REOPEN"]),
        "unverified_source": (latest, schedule, site_text, "https://example.test/project", []),
        "missing_project_corridor": (latest, schedule, "", SOURCE, []),
        "missing_named_closure": (latest, substitute(schedule, closure, "The path will be closed."),
                                  site_text, SOURCE, ["REOPEN"]),
        "missing_reopening": (substitute(latest, title, "Current works"), schedule, site_text, SOURCE, ["CLOSE"]),
        "partial_reopening": (substitute(latest, title, title.replace("Fully", "Partly")),
                              schedule, site_text, SOURCE, ["CLOSE"]),
        "mismatched_reopening_date": (substitute(latest, lead, lead.replace("December 23", "December 28")),
                                     schedule, site_text, SOURCE, ["CLOSE"]),
        "photo_without_reopening": (substitute(latest, lead, "Progress photos from December 23, 2026"),
                                    schedule, site_text, SOURCE, ["CLOSE"]),
        "conflicting_closure": (latest, [*schedule, closure.replace("October 27", "October 28")],
                                site_text, SOURCE, ["REOPEN"]),
        "conflicting_reopening": ([*latest, title.replace("December 23", "December 28")],
                                  schedule, site_text, SOURCE, ["CLOSE"]),
    }
    outcomes = {}
    for name, (case_latest, case_schedule, text, source, expected) in tests.items():
        rows = archived_claims(case_latest, case_schedule, text, source)
        assert [row["action"] for row in rows] == expected, (name, rows)
        outcomes[name] = {"type": "captured_page" if name == "publisher_page" else "controlled_edit",
                          "expected": expected, "output": rows}
    return outcomes


def compare_views(latest, schedule):
    """Hold the deployed rules fixed and compare three views of the same text."""
    views = {"combined": ["\n".join(latest + schedule)],
             "line": latest + schedule,
             "panel": ["\n".join(latest), "\n".join(schedule)]}
    outputs = {}
    for name, chunks in views.items():
        samples = []
        for _ in range(5):
            start = perf_counter_ns()
            raw = [claim for chunk in chunks for claim in locally_applicable_claims(chunk, SOURCE, None)]
            unique = {(claim.key, claim.action, claim.start.date().isoformat() if claim.start else None,
                       claim.mode): claim for claim in raw}
            samples.append((perf_counter_ns() - start) / 1e6)
        outputs[name] = {
            "inputs": len(chunks), "raw_claims": len(raw), "unique_claims": len(unique),
            "median_parser_ms": median(samples), "parser_ms": samples,
            "linear_park_claims": [{"key": key, "action": action, "effective_date": day, "mode": mode}
                                   for key, action, day, mode in sorted(unique, key=repr)
                                   if key == PARK],
        }
    return outputs


def check_harvard_isolation(campus, claims):
    # Model the paired experiment with a known campus start and controlled calendar.
    walk = LiveNavigation(campus_sources=campus)
    now = datetime(2026, 12, 24, 10, tzinfo=NY)
    calendar = {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "checked_at": now,
                "status": "FETCHED", "claims": (), "calendar": (now.date(), {"lamont": [
                    (now.replace(hour=9), now.replace(hour=17))]})}
    x, y = LAMONT_START
    campus_query = {"x": x, "y": y, "building": "lamont", "identity": "harvard_id", "step_free": False}
    walk.accept_refresh((calendar,))
    before = walk.plan(campus_query, now=now)
    assert before["status"] == "ROUTE"
    observed = tuple(replace(claim, observed_at=now) for claim in claims)
    walk.accept_refresh((calendar, {"id": "EXTERNAL_STUDY", "url": SOURCE, "checked_at": now,
                                    "status": "FETCHED", "claims": observed}))
    after = walk.plan(campus_query, now=now)
    for key in ("status", "route", "distance_m", "door", "arrival_scope"):
        assert before[key] == after[key], (key, before.get(key), after.get(key))
    state, _ = walk.snapshot(now)
    assert not state.closed_arcs and not state.closed_doors
    # Approximate neighborhood location used solely to test out-of-range protection.
    external = PROJECT.transform(-71.132, 42.396)
    refused = walk.plan({**campus_query, "x": external[0], "y": external[1]}, now=now)
    assert refused["status"] == "UNKNOWN_START" and "route" not in refused, refused
    return {"app_map_version": walk.nav.graph.version,
            "unchanged_harvard_route": {key: after[key] for key in ("distance_m", "route", "arrival_scope")},
            "external_start_status": refused["status"], "controlled_library_hours": True,
            "closed_arcs_from_external_claims": 0}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("capture", "html", "campus", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    receipt, site_text, latest, schedule = load_capture(args.capture, args.html)
    baseline = [claim for claim in locally_applicable_claims(site_text, SOURCE, None)
                if claim.key == PARK]
    cases = check_scopes(site_text, latest, schedule)
    expected_days = {"CLOSE": "2025-10-27", "REOPEN": "2026-12-23"}
    assert {claim.action: claim.start.date().isoformat() for claim in baseline} == expected_days
    assert {row["action"]: row["effective_date"] for row in cases["publisher_page"]["output"]} == expected_days
    result = {"capture": receipt, "confirmation_status": "known development source",
              "baseline": {"method": "deployed general notice parser on the captured page",
                           "output": [{"action": claim.action, "effective_date": claim.start.date().isoformat(),
                                       "precision": claim.precision, "scope": claim.scope, "key": claim.key,
                                       "mode": claim.mode} for claim in baseline]},
              "candidate": {"method": "local project and dated segment clauses", "cases": cases},
              "matched_parser_views": compare_views(latest, schedule),
              "harvard_isolation": check_harvard_isolation(args.campus, baseline)}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print("Dates matched by both methods:", expected_days)
    print("Scope cases:", len(cases), "passed. No external route admitted.")


if __name__ == "__main__":
    main()
