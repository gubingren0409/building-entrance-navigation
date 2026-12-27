"""Compare existing and row-context restriction extraction on official minutes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from time import perf_counter_ns
from urllib.parse import urlsplit

from harvard_city_minutes import rows_from_pdf
from harvard_notices import MONTHS
from harvard_notice_state import official_url
from harvard_reviewed_footway import read_bounded
from harvard_structured import interpret


CLAUSE = re.compile(r"[^\s;].*?(?:[.!?](?=\s+[A-Z]|$)|(?=;|\s+(?:but|while)\s+|$))")
DRIVERS = re.compile(r"\b(?:motor vehicles?|vehicles?|vehicular|drivers?|construction traffic)\b", re.I)
WALKERS = re.compile(r"\b(?:pedestrians?|foot traffic|people walking)\b", re.I)
CYCLISTS = re.compile(r"\b(?:bicycl\w*|cyclists?)\b", re.I)
FACILITIES = (
    ("crosswalk", r"crosswalks?|pedestrian crossings?"),
    ("sidewalk", r"sidewalks?|walkways?|footpaths?|pedestrian paths?"),
    ("entrance", r"entrances?|doors?|gates?"),
    ("parking", r"parking\s+(?:lots?|areas?|spaces?|spots?)|parking|garages?"),
    ("road", r"lanes?|roadways?|streets?|roads?|traffic"),
)
ROAD = re.compile(r"\b(?:[A-Z][\w’'-]*\s+){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Drive|Dr|Court|Ct|"
                  r"Place|Pl|Lane|Ln|Boulevard|Blvd|Way|Square)\b\.?\s*")
ACCESS_ACTIONS = (
    ("REOPEN", r"\b(?:re[- ]?open(?:s|ed|ing)?|open again)\b"),
    ("DIVERT", r"\b(?:divert(?:ed|ing|s)?|rerout(?:ed|ing|es)|detour(?:ed|ing|s)?|directed)\b"),
    ("CLOSE", r"\b(?:shut\s?down(?:s)?|clos(?:ed|ing|ures?)|blocked|(?:will|must)\s+close)\b"),
)
TIME = re.compile(r"\b(?:from|through|until|starting|beginning|on|by)\s+(?:next\s+|this\s+)?"
                  r"(?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?|"
                  + "|".join(MONTHS) + r"|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b(?:\s+\d{1,2}(?:,\s*\d{4})?)?", re.I)
INTERMITTENT = re.compile(r"\b(?:occasional(?:ly)?|periodic(?:ally)?|intermittent(?:ly)?|as needed)\b", re.I)
NEGATIVE = re.compile(r"\b(?:no|not|never|without)\b[^.;]{0,24}\Z", re.I)


def candidate(phrase):
    scope = next((name for name, nouns in FACILITIES if re.search(rf"\b(?:{nouns})\b", phrase, re.I)), None)
    modes = [kind for kind, pattern in (("foot", WALKERS), ("motor_vehicle", DRIVERS), ("bicycle", CYCLISTS))
             if pattern.search(phrase)]
    if scope in {"sidewalk", "crosswalk", "entrance"} and "foot" not in modes:
        modes.append("foot")
    road = ROAD.search(phrase)
    for action, pattern in ACCESS_ACTIONS:
        match = re.search(pattern, phrase, re.I)
        if not match or NEGATIVE.search(phrase[:match.start()]):
            continue
        if action == "DIVERT" and not modes and scope not in {"sidewalk", "crosswalk"}:
            continue
        if not scope and not (road or modes):
            continue
        if re.search(r"\b(?:may|might|if|unless|request(?:ed)?)\b", phrase, re.I):
            phase = "conditional"
        else:
            phase = "planned" if re.search(r"\b(?:will|scheduled|expected|plans? to)\b", phrase, re.I) else "reported"
        intermittent = INTERMITTENT.search(phrase)
        timing = TIME.search(phrase)
        time_kind = "intermittent" if intermittent else ("stated_date_or_relative" if timing else "unknown")
        return {"action": action, "scope": scope or ("pedestrian_route" if "foot" in modes else "road"),
                "modes": sorted(modes) or ["unknown"], "road": road[0].strip().rstrip(".") if road else None,
                "phase": phase, "time_kind": time_kind, "time_evidence": timing[0] if timing else None,
                "cadence_evidence": intermittent[0] if intermittent else None,
                "review_required": True, "activation": None}
    return None


def row_claims(row, *, grouped):
    lines = row["lines"]
    blocks = [lines] if grouped else [[line] for line in lines]
    for block in blocks:
        text = " ".join(line["text"] for line in block)
        offsets, cursor = [], 0
        for line in block:
            limit = cursor + len(line["text"])
            offsets.append((cursor, limit))
            cursor = limit + 1
        for clause in CLAUSE.finditer(text):
            phrase = clause[0].strip()
            if not phrase or (claim := candidate(phrase)) is None:
                continue
            evidence = [line for line, (start, end) in zip(block, offsets, strict=True)
                        if start < clause.end() and end > clause.start()]
            yield {**claim, "project": row["project"], "quote": phrase, "lines": evidence}


def baseline_claims(rows, url):
    text = "\n".join("\n".join(line["text"] for line in row["lines"]) for row in rows)
    return [{"action": claim.action, "scope": claim.scope, "modes": [claim.mode], "target": claim.target,
             "quote": text[claim.evidence_start:claim.evidence_end],
             "phase": claim.phase, "time_kind": claim.precision, "review_required": True, "activation": None}
            for claim in interpret(text, url)]


def run_document(raw, url):
    start = perf_counter_ns()
    date, rows = rows_from_pdf(raw)
    elapsed = perf_counter_ns() - start
    arms = {}
    for name in ("existing_harvard", "same_rules_line", "same_rules_row"):
        start = perf_counter_ns()
        if name == "existing_harvard":
            claims = baseline_claims(rows, url)
        else:
            claims = [claim for row in rows for claim in row_claims(row, grouped=name == "same_rules_row")]
        json.dumps(claims, ensure_ascii=False, allow_nan=False)
        arms[name] = {"claims": claims, "extract_and_encode_ns": perf_counter_ns() - start}
    return {"meeting_date": date.isoformat(), "rows": rows, "pdf_parse_ns": elapsed, "arms": arms}


def run_manifest(path):
    results = []
    for doc in json.loads(path.read_bytes()):
        url, name = doc["url"], doc["file"]
        file = (path.parent / name).resolve()
        if (not file.is_relative_to(path.parent) or not official_url(url)
                or urlsplit(url).hostname not in {"cambridgema.gov", "www.cambridgema.gov"}):
            raise ValueError("Use Cambridge source PDFs saved inside the manifest directory")
        raw = read_bounded(file)
        digest = sha256(raw).hexdigest()
        if digest != doc["sha256"]:
            raise ValueError(f"Source digest changed: {name}")
        try:
            extracted = run_document(raw, url)
        except ValueError as error:
            extracted = {"error": str(error), "arms": {}}
        results.append({"file": name, "sha256": digest, "url": url, **extracted})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = run_manifest(args.manifest.resolve())
    args.output.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
