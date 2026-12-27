"""Supply a year for literal dates using independently attributed notice context."""
from datetime import date
import json
import re
from urllib.parse import urlsplit

from harvard_evidence_verifier import MONTH_TOKEN
from harvard_indexed_evidence import compile_frame, month_number, numbered_lines, temporal_tokens
from harvard_temporal_diagnostic import LOCAL_AUTHORITIES
from harvard_temporal_ownership import ACCESS_PREDICATE, OTHER_TIMELINE, SUPPORTED, clauses, enclosing, role


MONTH_HEADING = re.compile(rf"({MONTH_TOKEN})\.?\s+((?:19|20)\d{{2}})", re.I)
METADATA_DATE = re.compile(r"(?:19|20)\d{2}-\d{2}-\d{2}")
YEAR_NUMBER = re.compile(r"\b(?:19|20)\d{2}\b")
POSTED_LABEL = re.compile(r"\b(?:issued|posted|updated|published|dated|revised|release date)\s*(?:on\s+|:\s*)?$", re.I)
CONTEXT_LABEL = re.compile(r"\b(?:rain date|backup date|alternate date|originally|previously|last year|next year)\b", re.I)
ISSUE_HORIZON_DAYS = 62
DATE_FIELDS = ("start_date", "end_date")


def notice_contexts(item, lines):
    parsed = urlsplit(item["url"])
    host = parsed.hostname or ""
    if parsed.scheme != "https" or not any(host == domain or host.endswith("." + domain) for domain in LOCAL_AUTHORITIES):
        return []
    evidence = []
    for field in ("document_date", "published_on"):
        value = item.get(field)
        if not isinstance(value, str) or not METADATA_DATE.fullmatch(value):
            continue
        try:
            evidence.append((field, date.fromisoformat(value), None))
        except ValueError:
            continue
    for number in dict.fromkeys((min(lines, default=0), max(lines, default=0))):
        if number and (heading := MONTH_HEADING.fullmatch(lines[number][1].strip())):
            evidence.append(("outer_month_heading", date(int(heading[2]), month_number(heading[1]), 1), number))
    return evidence


def year_sensitive_spans(item, lines):
    """Reuse the indexed lexer and identify date atoms whose year comes from context."""
    probes = []
    for year in (2000, 2004):
        tokens = temporal_tokens({**item, "published_on": f"{year}-01-01"}, lines)
        probes.append({tuple(row["span"]): row for row in tokens.values()
                       if row["kind"] == "date" and row["basis"] != "relative_to_publication"})
    return [row for span, row in probes[0].items()
            if span in probes[1] and row["value"] != probes[1][span]["value"]]


def indices(item):
    lines = numbered_lines(item["text"])
    legacy = temporal_tokens(item, lines)
    broad, supported = dict(legacy), dict(legacy)
    proposals = []
    evidence = notice_contexts(item, lines)
    if not evidence:
        return lines, legacy, broad, supported, proposals
    existing = {tuple(row["span"]) for row in legacy.values() if row["kind"] == "date"}
    kind, donor, line_number = evidence[0]
    regions = clauses(lines)
    for mention in year_sensitive_spans(item, lines):
        if tuple(mention["span"]) in existing:
            continue
        try:
            target = date.fromisoformat(mention["value"]).replace(year=donor.year)
        except ValueError:
            continue
        key = f"T{len(broad) + 1}"
        proof = {"donors": [{"kind": k, "date": str(value), "line": n} for k, value, n in evidence],
                 "token": key, "day": str(target), "span": mention["span"], "text": mention["text"]}
        token = {**mention, "value": str(target), "basis": "notice_year_" + kind,
                 "year_evidence": {"kind": kind, "date": str(donor), "line": line_number}}
        broad[key] = token
        region = enclosing(regions, mention["line"], mention["span"])
        region_start, _, text = region or (0, 0, "")
        left, right = (offset - region_start for offset in mention["span"])
        nearby_years = {int(match[0]) for match in YEAR_NUMBER.finditer(text)}
        within_horizon = any((value.year, value.month) == (target.year, target.month) if k == "outer_month_heading"
                             else abs((value - target).days) <= ISSUE_HORIZON_DAYS for k, value, _ in evidence)
        if len({value.year for _, value, _ in evidence}) != 1 or nearby_years - {donor.year}:
            reason = "conflicting_year_context"
        elif not region or POSTED_LABEL.search(text[:left]) or CONTEXT_LABEL.search(text[:left]):
            reason = "date_is_alternate_or_metadata"
        elif re.match(r"\s+\d{4}\b", text[right:]):
            reason = "literal_unparsed_year_requires_verification"
        elif not within_horizon:
            reason = "outside_supported_notice_window"
        else:
            reason = "supported_year_source"
            supported[key] = token
        proposals.append({**proof, "assessment": reason})
    return lines, legacy, broad, supported, proposals


def enriched_packet(item):
    lines, legacy, broad, supported, proposals = indices(item)
    data = {
        "url": item["url"], "published_on": item.get("published_on"),
        "lines": [[number, line] for number, (_, line) in lines.items()],
        "tokens": {key: {k: row[k] for k in ("line", "kind", "value", "text")} for key, row in broad.items()},
    }
    return lines, legacy, broad, supported, proposals, json.dumps(data, ensure_ascii=False)


def date_owner(row, frame, result, lines, tokens, regions, text):
    relationship = role(row, frame, result, lines, tokens, regions)
    if relationship != "event_clause":
        return relationship
    start, end = result["anchors"]["event"]
    left, right = row["span"]
    boundary, _, _ = enclosing(regions, row["line"], row["span"])
    if (right <= start and OTHER_TIMELINE.search(text[boundary:left])) or (
        end <= left and OTHER_TIMELINE.search(text[end:left])
    ):
        return "different_activity_or_metadata"
    if right <= start and ACCESS_PREDICATE.search(text[boundary:left]):
        return "competing_access_action"
    between = text[right:start] if right <= start else text[end:left] if end <= left else ""
    return "competing_access_action" if ACCESS_PREDICATE.search(between) else relationship


def compile_with_calendar_context(item, lines, legacy, broad, supported, frame, policy):
    tokens = {"legacy": legacy, "broad": broad, "supported": supported}[policy]
    result, rejected = compile_frame(item, lines, tokens, frame)
    if result is None or policy != "supported":
        return result, rejected
    selections = {}
    regions = clauses(lines)
    for field in DATE_FIELDS:
        key = frame[field]
        if key in tokens and key not in legacy:
            relationship = date_owner(tokens[key], frame, result, lines, tokens, regions, item["text"])
            selections[field] = {"token": key, "owner": relationship, "year_evidence": tokens[key]["year_evidence"]}
    blocked = {selection["token"] for selection in selections.values() if selection["owner"] not in SUPPORTED}
    if blocked:
        filtered = {key: row for key, row in tokens.items() if key not in blocked}
        result, rejected = compile_frame(item, lines, filtered, frame)
    if result is not None and selections:
        result["calendar_context"] = selections
    return result, rejected
