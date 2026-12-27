"""Offer literal partial dates with a verified notice-block year before extraction."""
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from harvard_archive_scope import HEADINGS, PAGE_LIMIT, PageArchive, quote_fragment
from harvard_calendar_context import (
    CONTEXT_LABEL, DATE_FIELDS, ISSUE_HORIZON_DAYS, POSTED_LABEL, YEAR_NUMBER,
    compile_with_calendar_context, enriched_packet, month_number, year_sensitive_spans,
)
from harvard_evidence_verifier import MONTH_TOKEN
from harvard_indexed_evidence import line_evidence
from harvard_temporal_diagnostic import LOCAL_AUTHORITIES
from harvard_temporal_ownership import clauses, enclosing


WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
WEEKDAY_NAMES = "|".join(WEEKDAYS)
ISSUE_TITLE = re.compile(
    rf"(?:(?:last\s+)?(?:update[ds]?|posted|published|issued|revised)\s*(?:on\s+|[-:–]\s*)?)?"
    rf"(?:(?:{WEEKDAY_NAMES}),?\s+)?({MONTH_TOKEN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
    rf"(?:,\s*|\s+)((?:19|20)\d{{2}})\.?", re.I,
)
LOCAL_WEEKDAY = re.compile(rf"\b({WEEKDAY_NAMES})\s*,?\s*$", re.I)


@dataclass(frozen=True)
class NoticeStamp:
    ordinal: int
    html_line: int
    label: str
    published_day: str


class DatedNoticePage(PageArchive):
    """Recognize full issue dates in headings or the first bold block after a boundary."""

    def handle_starttag(self, tag, attrs):
        if (tag in {"strong", "b"} and self.depth and not self.skip and not self.current
                and not "".join(self.chunks[-1][1]).strip()):
            self.current = tag, self.getpos()[0], []
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.depth or self.skip or not self.current or self.current[0] != tag:
            super().handle_endtag(tag)
            return
        _, line, chunks = self.current
        self.current = None
        title = " ".join("".join(chunks).split())
        match = ISSUE_TITLE.fullmatch(title)
        donor = None
        if match:
            try:
                day = date(int(match[3]), month_number(match[1]), int(match[2]))
                donor = NoticeStamp(self.heading_count + 1, line, title, day.isoformat())
            except ValueError:
                pass
        if tag in HEADINGS or donor:
            level = HEADINGS.get(tag, 2)
            self.heading_count += 1
            self.active = [(rank, previous) for rank, previous in self.active if rank < level]
            self.active.append((level, donor))
            self.boundary()
        self.handle_data(title + " ")


def dated_regions(html):
    for tag, element in (("div", "tabs-1"), ("main", None), ("article", None)):
        parser = DatedNoticePage(tag, element)
        parser.feed(html)
        parser.close()
        if parser.panes:
            if parser.panes != 1 or parser.depth:
                return [], "ambiguous_or_incomplete_source_pane"
            return parser.regions(), element or tag
    return [], "source_pane_unavailable"


def source_blocks(item, source, folder):
    if not source or not source.get("raw_path"):
        return [], {"status": "source_html_unavailable"}
    expected = urlsplit(item["url"])._replace(fragment="")
    supplied = urlsplit(source["url"])._replace(fragment="")
    final = urlsplit(source.get("retrieved_url") or source["url"])
    host = expected.hostname or ""
    if (expected != supplied or expected.scheme != "https"
            or not any(host == domain or host.endswith("." + domain) for domain in LOCAL_AUTHORITIES)):
        raise ValueError(f"Source URL differs from the frozen official notice: {item['id']}")
    if (final.scheme, final.netloc, final.path.rstrip("/")) != (
        expected.scheme, expected.netloc, expected.path.rstrip("/")
    ):
        return [], {"status": "source_redirect_changed_document"}
    if source.get("http_status", 200) != 200 or not source.get("content_type", "text/html").startswith("text/html"):
        return [], {"status": "source_not_successful_html"}
    path = (folder / source["raw_path"]).resolve()
    if not path.is_relative_to(folder.resolve()) or path.stat().st_size > PAGE_LIMIT:
        raise ValueError(f"Invalid archived HTML path or size: {item['id']}")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != source["sha256"].casefold():
        raise ValueError(f"Source HTML hash differs: {item['id']}")
    encoding = source.get("encoding") or "utf-8-sig"
    if encoding.casefold().replace("_", "-") not in {"utf-8", "utf-8-sig", "utf8", "windows-1252", "iso-8859-1"}:
        return [], {"status": "source_encoding_not_verified", "sha256": digest}
    regions, pane = dated_regions(raw.decode(encoding, errors="replace"))
    return regions, {"status": "loaded", "sha256": digest, "pane": pane, "block_count": len(regions),
                     "dated_block_count": sum(stamp is not None for stamp, _ in regions)}


def block_date_tokens(item, lines, original, blocks):
    tokens = dict(original)
    evidence = []
    existing = {tuple(row["span"]) for row in original.values() if row["kind"] == "date"}
    regions = clauses(lines)
    for mention in year_sensitive_spans(item, lines):
        location = mention["span"]
        if tuple(location) in existing:
            continue
        phrase = quote_fragment(item["text"], location)
        matches = [stamp for stamp, body in blocks if len(phrase.split()) >= 2 and f" {phrase} " in f" {body} "]
        observation = {"span": location, "text": mention["text"], "line": mention["line"]}
        if len(matches) != 1 or matches[0] is None:
            evidence.append({**observation, "assessment": "no_unique_dated_notice_block"})
            continue
        stamp = matches[0]
        issued = date.fromisoformat(stamp.published_day)
        try:
            target = date.fromisoformat(mention["value"]).replace(year=issued.year)
        except ValueError:
            evidence.append({**observation, "assessment": "invalid_date_in_donor_year"})
            continue
        region = enclosing(regions, mention["line"], location)
        first, _, text = region or (0, 0, "")
        before = text[:location[0] - first]
        after = text[location[1] - first:]
        evidence_row = {**observation, "context_source": asdict(stamp), "inferred": target.isoformat()}
        years = {int(year[0]) for year in YEAR_NUMBER.finditer(text)}
        weekday = LOCAL_WEEKDAY.search(before)
        if years - {issued.year} or re.match(r"\s+\d{4}\b", after):
            reason = "conflicting_or_explicit_local_year"
        elif not region or POSTED_LABEL.search(before) or CONTEXT_LABEL.search(before):
            reason = "date_is_alternate_or_metadata"
        elif abs((target - issued).days) > ISSUE_HORIZON_DAYS:
            reason = "outside_same_year_issue_horizon"
        elif weekday and weekday[1].casefold() != WEEKDAYS[target.weekday()].casefold():
            reason = "literal_weekday_disagrees"
        else:
            reason = "supplied_from_verified_notice_block"
            key = f"T{len(tokens) + 1}"
            tokens[key] = {**mention, "value": target.isoformat(), "basis": "verified_notice_block_year",
                           "year_evidence": {"kind": "verified_notice_block_issue_date", "date": issued.isoformat(),
                                             "block": stamp.ordinal, "html_line": stamp.html_line}}
            evidence_row["token"] = key
        evidence.append({**evidence_row, "assessment": reason})
    return tokens, evidence


def supplied_packet(item, blocks):
    lines, legacy, broad, supported, proposals, payload = enriched_packet(item)
    supplied, evidence = block_date_tokens(item, lines, broad, blocks)
    admitted = {**supported, **{key: row for key, row in supplied.items() if key not in broad}}
    data = json.loads(payload)
    data["tokens"].update({key: {column: row[column] for column in ("line", "kind", "value", "text")}
                           for key, row in supplied.items() if key not in broad})
    return lines, legacy, supplied, admitted, evidence, proposals, json.dumps(data, ensure_ascii=False)


def compile_supplied_frame(item, lines, legacy, choices, admitted, frame, blocks):
    """A date offered for one archived notice cannot be used by another notice."""
    audit = {}
    event = line_evidence(lines, frame["event_line"], frame["event_quote"])
    phrase = quote_fragment(item["text"], event) if event else ""
    archived_stamps = [stamp for stamp, body in blocks if len(phrase.split()) >= 2 and f" {phrase} " in f" {body} "]
    for field in DATE_FIELDS:
        key = frame[field]
        token = admitted.get(key, {})
        if token.get("basis") != "verified_notice_block_year":
            continue
        donor = token["year_evidence"]["block"]
        same = len(archived_stamps) == 1 and archived_stamps[0] is not None and archived_stamps[0].ordinal == donor
        audit[field] = {"token": key, "block": donor, "same_notice_as_action": same}
    denied = {proof["token"] for proof in audit.values() if not proof["same_notice_as_action"]}
    selected = {key: row for key, row in admitted.items() if key not in denied} if denied else admitted
    claim, reason = compile_with_calendar_context(item, lines, legacy, choices, selected, frame, "supported")
    if claim is not None and audit:
        claim["notice_block_dates"] = audit
    return claim, reason
