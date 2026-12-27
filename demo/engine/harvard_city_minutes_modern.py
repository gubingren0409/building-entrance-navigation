"""Read newer Cambridge project layouts and qualify stated travel modes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from time import perf_counter_ns
from urllib.parse import urlsplit

from harvard_city_minutes import rows_from_pdf
from harvard_city_minutes_boundaries import (NON_PROJECT, RESUME_PROJECTS, continuation_claims,
                                             project_heading, university_lines)
from harvard_city_minutes_linkage import enrich
from harvard_city_minutes_trial import row_claims
from harvard_notice_state import official_url
from harvard_reviewed_footway import read_bounded


ARMS = {"baseline": (False, False), "modern_layout": (True, False),
        "mode_scope": (False, True), "combined": (True, True)}
COLON_HEADING = re.compile(r"^([^:]{5,120}):\s*(?:[a-z]{1,2})?$")
SPILLED_HEADING = re.compile(r"^(.{4,112}?)[–—-]\s+[a-z]{1,2}$")
PROJECT_CUE = re.compile(r"\b(?:\d+|project|hall|center|centre|house|library|campus|plaza|lab|"
                         r"street|road|avenue|bridge|parking|garage|building|dormitory)\b", re.I)
CALENDAR_ENTRY = re.compile(r"^(?:harvard\s+(?:college\s+|alumni\s+)?|hbs\s+|undergrad(?:uate)?\s+|senior\s+|graduate\s+)?"
                            r"(?:commencement|class day|reunions?|alumni day|move[- ]in|move[- ]out)"
                            r"(?:\s+events?)?\s*[-–—:]\s*\S", re.I)
NO_PUBLIC_WORK = re.compile(r"^no\s+(?:(?:current|planned)\s+)?work\s+(?:is\s+)?"
                            r"(?:(?:planned|scheduled)\s+)?(?:in|within)\s+(?:the\s+)?"
                            r"public\s+(?:ROW|right[- ]of[- ]way)\s*\.?$", re.I)
MODE_WORDS = {"motor_vehicle": r"(?:motor\s+vehicles?|(?:vehicular|vehicle|motor)\s+(?:traffic|access)|"
                               r"vehicles?|drivers?|cars?|motorists?)",
              "foot": r"(?:pedestrians?(?:\s+(?:traffic|access))?|foot\s+traffic|people\s+walking)",
              "bicycle": r"(?:bicycl(?:e|es|ists?)(?:\s+(?:traffic|access))?|cyclists?|bike\s+traffic)"}
POSITIVE_MODE = re.compile(r"\b(?:closed|restricted|blocked|prohibited)\s+(?:only\s+)?(?:to|for)\s+[^.;]+", re.I)
EXCEPTION = re.compile(r"^\s*,?\s*(?:except|unless|during|if|outside)\b", re.I)


def styled_heading(line):
    bold = line.bold_prefix
    if match := COLON_HEADING.fullmatch(bold):
        label = match[1].strip()
        if PROJECT_CUE.search(label) and not re.search(r"^(?:contact|notes?|schedule|update)\b", label, re.I):
            return label, line.text[match.end(1) + 1:].strip()
    if match := SPILLED_HEADING.fullmatch(bold):
        label = match[1].strip()
        if PROJECT_CUE.search(label) and line.text[len(bold):len(bold) + 1].islower():
            return label, line.text[match.end(1) + 1:].strip()
    return project_heading(line)


def evidence(line):
    return {"page": line.page, "bounds": line.bounds, "text": line.text}


def modern_rows(printed):
    rows, exclusions, advisories = [], [], []
    calendar = active = None
    for line in printed:
        text = line.text
        heading = text.upper() if line.bold_prefix == text else ""
        mark = evidence(line)
        if NON_PROJECT.fullmatch(heading) or CALENDAR_ENTRY.match(text):
            calendar, active = "campus events", None
        if RESUME_PROJECTS.fullmatch(heading):
            calendar, active = None, None
            continue
        if calendar:
            exclusions.append({**mark, "subsection": calendar})
            continue
        if active is None and NO_PUBLIC_WORK.fullmatch(text):
            advisories.append({**mark, "kind": "no_public_row_work_reported", "review_required": True,
                               "activation": None, "clears_previous_restrictions": False})
            continue
        if project := styled_heading(line):
            label, text = project
            active = {"project": label, "lines": []}
            rows.append(active)
        if active is None:
            advisories.append({**mark, "kind": "unassigned_institution_note", "review_required": True,
                               "activation": None, "clears_previous_restrictions": False})
        elif text:
            active["lines"].append({**mark, "text": text})
    return rows, exclusions, advisories


def explicitly_unaffected(quote, actor):
    pattern = (rf"\bno\s+(?:(?:anticipated|expected)\s+)?(?:impact(?:s)?|restriction(?:s)?|disruption(?:s)?)\s+"
               rf"(?:to|on|for)\s+(?:the\s+)?{actor}\b"
               rf"|\b{actor}\s+(?:(?:are|is|will\s+be)\s+)?(?:unaffected|not\s+(?:impacted|affected|restricted|closed))\b"
               rf"|\b(?:remains?|remain)\s+open\s+to\s+{actor}\b")
    for match in re.finditer(pattern, quote, re.I):
        if not EXCEPTION.match(quote[match.end():]):
            return match
    return None


def qualify_modes(claims):
    result, decisions = [], []
    for claim in claims:
        quote = claim["quote"]
        modes = list(claim["modes"])
        for mode in claim["modes"]:
            actor = MODE_WORDS.get(mode)
            match = explicitly_unaffected(quote, actor) if actor else None
            if not match:
                continue
            positive = [text[0] for text in POSITIVE_MODE.finditer(quote[:match.start()])
                        if re.search(rf"\b{actor}\b", text[0], re.I)]
            if not positive:
                modes.remove(mode)
            decisions.append({"project": claim["project"], "mode": mode, "quote": match[0],
                              "decision": "explicitly_unaffected" if not positive else "conflicting_scope_requires_review",
                              "before": claim["modes"], "after": list(modes), "review_required": True,
                              "activation": None})
        if modes:
            result.append({**claim, "modes": modes})
    return result, decisions


def scanned_case(raw, modern, *, inline_heading=False, expected_meeting=None):
    started = perf_counter_ns()
    exclusions, advisories = [], []
    if modern:
        meeting, printed = university_lines(raw, inline_heading=inline_heading, expected_meeting=expected_meeting)
        rows, exclusions, advisories = modern_rows(printed)
        if not rows and not any(note["kind"] == "no_public_row_work_reported" for note in advisories):
            raise ValueError("No verified Harvard project headings or explicit no-work advisory")
    else:
        meeting, rows = rows_from_pdf(raw)
    parse_ns = perf_counter_ns() - started
    started = perf_counter_ns()
    claims = enrich([claim for row in rows for claim in row_claims(row, grouped=True)], rows, meeting,
                    location=True, timing=False)
    claims += [claim for row in rows for claim in continuation_claims(row)]
    return {"meeting_date": meeting.isoformat(), "rows": rows, "exclusions": exclusions, "advisories": advisories,
            "claims": claims, "parse_ns": parse_ns, "extract_ns": perf_counter_ns() - started}


def scan(raw, modern, *, inline_heading=False, expected_meeting=None):
    try:
        return scanned_case(raw, modern, inline_heading=inline_heading, expected_meeting=expected_meeting)
    except ValueError as error:
        return {"rows": [], "claims": [], "exclusions": [], "advisories": [], "error": str(error)}


def run_document(raw):
    cases = {layout: scan(raw, layout) for layout in (False, True)}
    arms = {}
    for name, (layout, modes) in ARMS.items():
        case = cases[layout]
        started = perf_counter_ns()
        claims, decisions = qualify_modes(case["claims"]) if modes else (case["claims"], [])
        json.dumps(claims, ensure_ascii=False, allow_nan=False)
        arms[name] = {**case, "claims": claims, "mode_decisions": decisions,
                      "mode_and_encode_ns": perf_counter_ns() - started}
    meeting = next((case["meeting_date"] for case in cases.values() if "meeting_date" in case), None)
    return {"meeting_date": meeting, "arms": arms}


def run(path):
    results = []
    for doc in json.loads(path.read_bytes()):
        name, url = doc["file"], doc["url"]
        target = (path.parent / name).resolve()
        if (not target.is_relative_to(path.parent) or not official_url(url)
                or urlsplit(url).hostname not in {"cambridgema.gov", "www.cambridgema.gov"}):
            raise ValueError("Use Cambridge source PDFs stored inside the manifest directory")
        raw = read_bounded(target)
        digest = sha256(raw).hexdigest()
        if digest != doc["sha256"]:
            raise ValueError(f"Source digest changed: {name}")
        results.append({"file": name, "url": url, "sha256": digest, **run_document(raw)})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = run(args.manifest.resolve())
    args.output.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
