"""Test whether a dated schedule heading governs the proposed closure row."""
import argparse
import json
import re
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from harvard_evidence_verifier import MONTH_TOKEN, candidate_bundle, times_in
from harvard_temporal_diagnostic import date_context, local_time, proof, quote_for, same_day


DATE_HEADER = re.compile(
    rf"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+)?"
    rf"(?:{MONTH_TOKEN})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?"
    rf"(?:\s*(?:[-–—]|and|through|to)\s*\d{{1,2}}(?:st|nd|rd|th)?)?"
    rf"(?:,?\s+20\d{{2}})?\s*:?\s*$", re.I
)
CLOSURE_HEADER = re.compile(r"^(?:the following )?road closures?(?: are as follows)?\s*:$", re.I)
UNSAFE_CONTEXT = re.compile(r"\b(?:rain date|rain backup|if|unless|tentative|subject to change|"
                            r"reschedul\w*|cancel\w*|no longer|not closed|was closed|"
                            r"actually|reopened|between now and)\b", re.I)


def line_span(text, start, end):
    boundary = text.find("\n", end)
    return text.rfind("\n", 0, start) + 1, len(text) if boundary < 0 else boundary


def governing_date(source, target, event):
    """Return a single nearby heading, stopping at any section boundary."""
    cursor = min(target[0], event[0])
    start, _ = line_span(source, cursor, cursor)
    previous_lines = source[max(0, start - 400):start].splitlines()
    for head in reversed(previous_lines[-4:]):
        if not head.strip():
            break
        if DATE_HEADER.fullmatch(head.strip()):
            return head.strip()
        if not CLOSURE_HEADER.fullmatch(head.strip()):
            break
    return None


def oriented_clock(evidence, moment, *, is_start, complete):
    clock = (moment.hour, moment.minute)
    clocks = sorted(times_in(evidence))
    if complete:
        return len(clocks) == 2 and clock == clocks[0 if is_start else 1]
    if clocks != [clock]:
        return False
    cues = r"\b(?:from|starting at|beginning at)\b" if is_start else r"\b(?:to|until|ending at)\b"
    return bool(re.search(cues, evidence, re.I))


def schedule_proof(item, candidate, row):
    """Compose source evidence only with unambiguous scope and daily clocks."""
    if row["action"] != "CLOSE" or row["scope"] not in {"road_segment", "sidewalk", "crosswalk"}:
        return row
    starts, ends = (local_time(candidate.get(key), item) for key in ("start", "end"))
    if not (isinstance(starts, datetime) and isinstance(ends, datetime)
            and starts < ends and starts.date() == ends.date()
            and not (starts.second or ends.second or starts.microsecond or ends.microsecond)):
        return row
    evidence = row["anchors"]
    start, end, event, target = (evidence.get(key + "_quote") for key in ("start", "end", "event", "target"))
    if not all((start, end, event, target)):
        return row
    text = item["text"]
    left, right = min(span[0] for span in (start, end, event, target)), max(
        span[1] for span in (start, end, event, target))
    _, context_end = line_span(text, left, right)
    if right - left > 400 or "\n\n" in text[left:right] or UNSAFE_CONTEXT.search(text[left:context_end]):
        return row
    left_quote, right_quote = (quote_for(item, row, key) for key in ("start_quote", "end_quote"))
    context, basis = date_context(item)
    proposed_day = starts.date()
    shared = start == end
    heading = governing_date(text, target, event)
    self_dated = all(same_day(proposed_day, quote, context) for quote in (left_quote, right_quote))
    line_left, line_right = line_span(text, *target)
    on_target_line = all(line_left <= span[0] and span[1] <= line_right for span in (start, end))
    if not self_dated:
        # Both clock anchors must live on the exact target line. A following
        # list entry or adjoining paragraph cannot inherit its neighbour's hours.
        if not (heading and same_day(proposed_day, heading, context) and on_target_line):
            return row
    elif not on_target_line:
        # Shared hours are accepted when the scope explicitly lists the named
        # road as its immediately following entry.
        event_left, _ = line_span(text, *event)
        after = text[event[1]:line_left]
        if not (shared and start[0] <= event_left <= start[1] <= event[1]
                and text[event[0]:event[1]].endswith(":") and after.strip() == "" and after.count("\n") == 1):
            return row
    if not (oriented_clock(left_quote, starts, is_start=True, complete=shared)
            and oriented_clock(right_quote, ends, is_start=False, complete=shared)):
        return row
    row.update(start=starts.isoformat(), end=ends.isoformat(), precision="minute")
    notes = set(row["uncertainty"]) - {"start_not_supported", "end_not_supported"}
    if basis == "published_date" and context < proposed_day and not row["phase"]:
        row["phase"] = "announced"
        notes.discard("phase_not_supported")
    if row["scope"] == "road_segment" and not row["mode"] and not row["mode_detail"]:
        if CLOSURE_HEADER.fullmatch(quote_for(item, row, "event_quote").strip()):
            row["mode_detail"] = "road_closure_unenumerated"
    row["uncertainty"] = sorted(notes)
    row["schedule_evidence"] = {
        "date_source": "clock_quote" if self_dated else "governing_heading",
        "heading": heading if not self_dated else None,
        "anchor_range": [left, right],
        "reported_field_status": False,
    }
    return row


def run(sources, trial):
    bundle = []
    for item in sources["documents"]:
        claim_file = trial / "evidence" / f"{item['id']}.json"
        candidates = json.loads(claim_file.read_bytes())["claims"]
        output, rejected = [], []
        before = perf_counter_ns()
        for candidate in candidates:
            accepted, issues = candidate_bundle(item, [candidate], gate=True)
            output.extend(schedule_proof(item, candidate, proof(candidate, row, item)) for row in accepted)
            rejected.extend(issues)
        bundle.append({"id": item["id"], "method": "Scoped schedule evidence", "exit_code": 0,
                       "input_sha256": sha256(item["text"].encode("utf-8")).hexdigest(),
                       "verification_ns": perf_counter_ns() - before, "output": output, "rejected": rejected})
    return bundle


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    records = run(json.loads(args.sources.read_bytes()), args.trial)
    args.output.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
