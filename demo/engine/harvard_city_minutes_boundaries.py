"""Evaluate PDF project boundaries and guarded closure continuation in shadow mode."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from time import perf_counter_ns
from urllib.parse import urlsplit

from harvard_city_minutes import printed_lines, rows_from_pdf
from harvard_city_minutes_header import verified_published_date
from harvard_city_minutes_linkage import CAUTION, SIDE, WALK, enrich
from harvard_city_minutes_trial import CLAUSE, CYCLISTS, DRIVERS, ROAD, candidate, row_claims
from harvard_notice_state import official_url
from harvard_reviewed_footway import read_bounded


ARMS = {"baseline": (False, False), "project_boundaries": (True, False),
        "closure_continuation": (False, True), "combined": (True, True)}
END_ENTITY = re.compile(r"^(?:MIT\b|UTILITY COMPANIES\b|CITY DEPARTMENTS\b)")
NON_PROJECT = re.compile(r"^(?:(?:HARVARD|CAMPUS|UNIVERSITY)\s+)?(?:EVENTS|COMMENCEMENT|MOVE[- ]IN)\s*:?$")
RESUME_PROJECTS = re.compile(r"^(?:CONSTRUCTION|PROJECTS|PROJECT UPDATES|CONSTRUCTION UPDATES)\s*:?$")
SPLIT_PAREN = re.compile(r"^(?P<suffix>\))\s*[-–—]\s*")
CONTINUATION = re.compile(r"^(?:(?:a|the|this)\s+(?:(?:small|short|affected|adjacent|limited)\s+)?"
                          r"(?:section|portion|segment|part)|it)\s+"
                          r"(?:to\s+close|will\s+(?:be\s+)?clos(?:e|ed)|will\s+remain\s+closed|is\s+closed)\b", re.I)
OTHER_WORK = re.compile(r"\b(?:truck|curb cut|delivery|generator|utility shutdown|parking spaces?|"
                        r"would|except|weather permitting|under consideration|proposed|no closure)\b", re.I)


def university_lines(raw, *, inline_heading=False, expected_meeting=None):
    import pymupdf

    saw_universities = in_harvard = finished = False
    right = []
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        header = doc[0].get_text()
        meeting = verified_published_date(header, inline=inline_heading, expected=expected_meeting)
        if not meeting:
            raise ValueError("The document does not have a dated Cambridge minutes header")
        for page in doc:
            lines = list(printed_lines(page))
            column = .19 * page.rect.width
            labels = sorted((line for line in lines if line.bounds[0] < column and line.bold_prefix),
                            key=lambda line: line.bounds[1])
            top, bottom = (0 if in_harvard else page.rect.height), page.rect.height
            for line in labels:
                label = line.text.upper()
                if label == "UNIVERSITY PROJECTS":
                    saw_universities = True
                if not in_harvard and saw_universities and label in {"HARVARD", "HARVARD UNIVERSITY"}:
                    in_harvard, top = True, line.bounds[1] - 4
                    continue
                if in_harvard and END_ENTITY.match(label):
                    finished, bottom = True, line.bounds[1] - 4
                    break
            if in_harvard:
                right.extend(sorted((line for line in lines if line.bounds[0] >= column
                                     and top <= line.bounds[1] < bottom), key=lambda line: line.bounds[1]))
            if finished:
                break
    if not right or not finished:
        raise ValueError("The complete Harvard entity boundaries could not be recovered")
    return meeting, right


def project_heading(line):
    bold = line.bold_prefix
    if not bold:
        return None
    rest = line.text[len(bold):].strip()
    if bold.endswith(("-", "–", "—")) or rest.startswith(("-", "–", "—")):
        return bold.rstrip("-–— "), rest.lstrip("-–— ")
    # Some PDF exports change font weight before the closing parenthesis.
    if bold.count("(") - bold.count(")") == 1 and (split := SPLIT_PAREN.match(rest)):
        return bold + split["suffix"], rest[split.end():]
    return None


def project_rows(lines):
    rows, excluded = [], []
    subsection, active = None, None
    for line in lines:
        text = line.text
        heading = " ".join(text.upper().split()) if line.bold_prefix == text else ""
        evidence = {"page": line.page, "bounds": line.bounds, "text": text}
        if NON_PROJECT.fullmatch(heading):
            subsection, active = heading, None
        if subsection:
            if RESUME_PROJECTS.fullmatch(heading):
                subsection = None
            else:
                excluded.append({**evidence, "subsection": subsection})
            continue
        if RESUME_PROJECTS.fullmatch(heading):
            active = None
            continue
        if project := project_heading(line):
            label, text = project
            active = {"project": label, "lines": []}
            rows.append(active)
        elif active is None:
            excluded.append({**evidence, "subsection": "unattached before an identifiable project"})
            continue
        if text:
            active["lines"].append({**evidence, "text": text})
    return rows, excluded


def continuation_claim(anchor, action):
    if not anchor.endswith(".") or not CONTINUATION.match(action):
        return None
    if CAUTION.search(anchor + " " + action) or OTHER_WORK.search(anchor + " " + action):
        return None
    if DRIVERS.search(action) or CYCLISTS.search(action):
        return None
    facilities = list(WALK.finditer(anchor))
    if len(facilities) != 1 or not re.fullmatch(r"\s*(?:the\s+)?", anchor[:facilities[0].start()], re.I):
        return None
    roads = list(ROAD.finditer(anchor))
    if len(roads) > 1:
        return None
    facility = facilities[0][0].casefold()
    scope = "crosswalk" if facility.startswith(("crosswalk", "pedestrian crossing")) else "sidewalk"
    road = roads[0][0].strip().rstrip(".") if roads else None
    side = SIDE.search(anchor)
    if not side and road:
        side = re.search(rf"{re.escape(road)}\s+side\b", anchor, re.I)
    return {"action": "CLOSE", "scope": scope, "road": road, "side": side[0] if side else None,
            "modes": ["foot"], "phase": "announced" if re.search(r"\b(?:to close|will)\b", action, re.I) else "reported",
            "time_kind": "unknown", "time_evidence": None, "cadence_evidence": None,
            "review_required": True, "activation": None,
            "continuation": {"affected_quote": anchor, "action_quote": action}}


def continuation_claims(row):
    text = " ".join(line["text"] for line in row["lines"])
    spans, start = [], 0
    for line in row["lines"]:
        end = start + len(line["text"])
        spans.append((start, end, line))
        start = end + 1
    previous = None
    for clause in CLAUSE.finditer(text):
        quote = clause[0].strip()
        if previous and candidate(quote) is None and (claim := continuation_claim(previous[0].strip(), quote)):
            if candidate(previous[0].strip()) is None:
                evidence = [line for start, end, line in spans if end > previous.start() and start < clause.end()]
                yield {**claim, "project": row["project"], "quote": quote, "lines": evidence}
        previous = clause


def run_document(raw):
    cases, arms = {}, {}
    for layout in (False, True):
        start = perf_counter_ns()
        try:
            if layout:
                meeting, printed = university_lines(raw)
                rows, exclusions = project_rows(printed)
                if not rows:
                    raise ValueError("No verified Harvard project headings")
            else:
                meeting, rows = rows_from_pdf(raw)
                exclusions = []
        except ValueError as error:
            cases[layout] = {"rows": [], "error": str(error)}
            continue
        parse_ns = perf_counter_ns() - start
        start = perf_counter_ns()
        ordinary = enrich([c for row in rows for c in row_claims(row, grouped=True)], rows, meeting,
                          location=True, timing=False)
        extract_ns = perf_counter_ns() - start
        cases[layout] = {"meeting_date": meeting.isoformat(), "rows": rows, "exclusions": exclusions,
                         "claims": ordinary, "parse_ns": parse_ns, "extract_ns": extract_ns}
    for name, (layout, continuation) in ARMS.items():
        choice = cases[layout]
        if "error" in choice:
            arms[name] = {"rows": [], "claims": [], "error": choice["error"]}
            continue
        start = perf_counter_ns()
        additions = [claim for row in choice["rows"] for claim in continuation_claims(row)] if continuation else []
        claims = choice["claims"] + additions
        json.dumps(claims, ensure_ascii=False, allow_nan=False)
        arms[name] = {"rows": choice["rows"], "exclusions": choice["exclusions"], "claims": claims,
                      "parse_ns": choice["parse_ns"], "extract_ns": choice["extract_ns"],
                      "continuation_and_encode_ns": perf_counter_ns() - start}
    meeting = next((case["meeting_date"] for case in cases.values() if "meeting_date" in case), None)
    return {"meeting_date": meeting, "arms": arms}


def run(path):
    results = []
    for doc in json.loads(path.read_bytes()):
        url, name = doc["url"], doc["file"]
        file = (path.parent / name).resolve()
        if (not file.is_relative_to(path.parent) or not official_url(url)
                or urlsplit(url).hostname not in {"cambridgema.gov", "www.cambridgema.gov"}):
            raise ValueError("Use Cambridge source PDFs stored inside the manifest directory")
        raw = read_bounded(file)
        digest = sha256(raw).hexdigest()
        if digest != doc["sha256"]:
            raise ValueError(f"Source digest changed: {name}")
        results.append({"file": name, "sha256": digest, "url": url, **run_document(raw)})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = run(args.manifest.resolve())
    args.output.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
