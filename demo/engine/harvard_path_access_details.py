"""Offline evidence for road detours and carve-outs in facility closures."""
import argparse
import json
from pathlib import Path
import re

from harvard_indexed_evidence import line_evidence, numbered_lines
from harvard_temporal_ownership import clauses, enclosing


FOOT_ACTOR = re.compile(r"\bpedestrians?(?: (?:travel|traffic|access))?\b", re.I)
WALKING_FACILITY = re.compile(r"\b(?:walk(?:way)?|sidewalk|footpath|path|trail)\b", re.I)
DIVERSION = re.compile(r"will be (?:temporarily )?diverted (?:onto|via|to) (?P<where>[\w '-]{1,80})", re.I)
DESTINATION = re.compile(r"(?:[\w'-]+\s+){0,9}(?:walk(?:way)?|sidewalk|footpath|path|trail)", re.I)
REMAINS_THEN_DIVERTS = re.compile(r"\s+(?:will remain on (?:the|this) (?:walkway|path|sidewalk),\s+but\s+)?", re.I)
LEADING_EXCEPTION = re.compile(r"\s*(?:with the exception of|except for)\s+(?:the\s+)?", re.I)
EXCLUDED_PATH_QUALIFIER = re.compile(r"\s*(?:(?:along|beside|near)\s+[\w '-]{1,60})?,\s*(?:the\s+)?", re.I)
AREA_PREDICATE_LINK = re.compile(r"\s*(?:(?:will|be|is|remain|temporarily|currently)\s+)*", re.I)
OTHER_BRANCH = re.compile(r"\b(?:and|or|but|except|while)\b", re.I)
CONDITIONAL_DETAIL = re.compile(r"\b(?:if|unless|pending|provided|subject to|when|may|might|could)\b", re.I)


def foot_diversion(text, lines, regions, frame):
    line = frame["event_line"]
    if frame["action"] != "RECOMMEND_DETOUR" or frame["mode"] != ["foot"] or frame["mode_line"] != line:
        return None
    event = line_evidence(lines, line, frame["event_quote"])
    actor = line_evidence(lines, line, frame["mode_quote"])
    site = line_evidence(lines, frame["site_line"], frame["site"])
    if not event or not actor or not site or frame["site_line"] != line:
        return None
    match = DIVERSION.fullmatch(frame["event_quote"])
    region = enclosing(regions, line, event)
    actor_gap = text[actor[1]:event[0]]
    if (not match or not DESTINATION.fullmatch(match["where"]) or not WALKING_FACILITY.search(frame["site"])
            or not region or actor[0] < region[0] or event[1] > region[1] or actor[1] > event[0]
            or not FOOT_ACTOR.fullmatch(frame["mode_quote"]) or not REMAINS_THEN_DIVERTS.fullmatch(actor_gap)):
        return None
    if (CONDITIONAL_DETAIL.search(region[2]) or re.search(r"\bexcept\b", region[2], re.I)
            or not re.fullmatch(r"\s*[.!?]?\s*", text[event[1]:region[1]])):
        return None
    begins_at, _ = lines[line]
    if region[0] <= site[0] < site[1] <= actor[0]:
        site_binding = "same_clause"
    elif begins_at == site[0] and text[site[1]:site[1]+1] == "." and actor_gap.strip():
        site_binding = "notice_heading_hint"
    else:
        return None
    return {"kind": "announced_pedestrian_diversion", "site": frame["site"], "mode": "foot",
            "actor_span": actor, "diversion_span": event, "site_span": site, "site_binding": site_binding,
            "walking_access_retained_in_notice": bool(actor_gap.strip()),
            "destination_span": [event[0] + match.start("where"), event[0] + match.end("where")],
            "mapped": False, "usable_as_live_update": False}


def path_exception(text, lines, regions, frames, frame, claim):
    line = frame["event_line"]
    if claim["action"] != "CLOSE" or claim["scope"] not in {"area", "park"} or frame["site_line"] != line:
        return None
    event, site = claim["anchors"]["event"], claim["anchors"]["site"]
    region = enclosing(regions, line, event)
    if (not region or site[0] < region[0] or not AREA_PREDICATE_LINK.fullmatch(text[site[1]:event[0]])
            or CONDITIONAL_DETAIL.search(region[2])):
        return None
    candidates = []
    for sibling in frames:
        if (sibling["action"] != "NOT_AFFECTED" or sibling["site_line"] != line or sibling["event_line"] != line
                or not WALKING_FACILITY.search(sibling["site"])):
            continue
        excluded_path = line_evidence(lines, line, sibling["site"])
        marker = line_evidence(lines, line, sibling["event_quote"])
        if (not excluded_path or not marker or not region[0] <= marker[0] < excluded_path[0] < site[0]
                or not LEADING_EXCEPTION.fullmatch(text[region[0]:excluded_path[0]])):
            continue
        suffix = text[excluded_path[1]:site[0]]
        if not EXCLUDED_PATH_QUALIFIER.fullmatch(suffix) or OTHER_BRANCH.search(suffix):
            continue
        candidates.append({"site": sibling["site"], "site_span": excluded_path,
                           "qualification_span": [region[0], site[0]]})
    if len(candidates) != 1:
        return None
    return {"kind": "path_excluded_from_this_closure", "closed_area": claim["target"],
            "closure_event_span": event, "exclusion": candidates[0],
            "independent_open_status": "UNKNOWN", "mapped": False, "usable_as_live_update": False}


def collect_details(sources, predictions, raw_dir):
    outcomes = {row["id"]: row for row in predictions if row["method"] == "Stage-13 literal baseline"}
    details = []
    for source in sources["documents"]:
        key = source["id"]
        run = outcomes[key]
        if run.get("error") or run.get("exit_code") != 0:
            continue
        text = source["text"]
        lines = numbered_lines(text)
        regions = clauses(lines)
        frames = json.loads((raw_dir / f"{key}_raw.json").read_bytes())["claims"]
        for i, frame in enumerate(frames):
            if detail := foot_diversion(text, lines, regions, frame):
                details.append({"document": key, "frame": i, **detail})
        for i, claim in zip(run["frame_indices"], run["output"], strict=True):
            if detail := path_exception(text, lines, regions, frames, frames[i], claim):
                details.append({"document": key, "frame": i, **detail})
    return details


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("sources", "predictions", "raw_model", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    sources, predictions = [json.loads(path.read_bytes()) for path in (args.sources, args.predictions)]
    details = collect_details(sources, predictions, args.raw_model)
    result = {"conditions": "Post-reveal development only; frozen comparison results are unchanged", "details": details}
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print([(row["document"], row["kind"], row["usable_as_live_update"]) for row in details])
