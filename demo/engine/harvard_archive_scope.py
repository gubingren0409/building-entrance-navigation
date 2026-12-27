"""Verify that a date and an access action fall under the same archival heading."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import urlsplit

from harvard_calendar_context import DATE_FIELDS, MONTH_HEADING, compile_with_calendar_context, month_number
from harvard_temporal_ownership import CLIPPING


HEADINGS = {f"h{level}": level for level in range(1, 7)}
BREAKS = {"p", "div", "li", "br", "blockquote", "section", "td", "tr"}
SKIP = {"script", "style", "noscript", "svg", "template", "nav"}
PAGE_LIMIT = 16_000_000


@dataclass(frozen=True)
class ArchiveHeading:
    ordinal: int
    label: str
    level: int
    year: int
    month: int
    html_line: int


def normalized(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


class PageArchive(HTMLParser):
    """Collect text under active month headings inside one source pane."""

    def __init__(self, tag, element_id=None):
        super().__init__(convert_charrefs=True)
        self.tag, self.element_id = tag, element_id
        self.depth = 0
        self.panes = 0
        self.skip = 0
        self.current = None
        self.active = []
        self.chunks = [(None, [])]
        self.heading_count = 0

    def boundary(self):
        heading = next((heading for _, heading in reversed(self.active) if heading), None)
        self.chunks.append((heading, []))

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            if tag == self.tag and (self.element_id is None or dict(attrs).get("id") == self.element_id):
                self.depth = 1
                self.panes += 1
                self.active.clear()
                self.boundary()
            return
        self.depth += int(tag == self.tag)
        if tag in SKIP:
            self.skip += 1
        if self.skip:
            return
        if tag in HEADINGS:
            self.current = (tag, self.getpos()[0], [])
        elif tag == "hr":
            self.active.clear()
            self.boundary()
        elif tag in BREAKS:
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif not self.skip and self.current and tag == self.current[0]:
            _, line, parts = self.current
            self.current = None
            text = " ".join("".join(parts).split())
            level = HEADINGS[tag]
            self.active = [(rank, old) for rank, old in self.active if rank < level]
            match = MONTH_HEADING.fullmatch(text)
            self.heading_count += 1
            donor = (ArchiveHeading(self.heading_count, text, level, int(match[2]), month_number(match[1]), line)
                     if match else None)
            self.active.append((level, donor))
            self.boundary()
            self.handle_data(text + " ")
        elif not self.skip and tag in BREAKS:
            self.handle_data(" ")
        self.depth -= int(tag == self.tag)

    def handle_data(self, data):
        if self.depth and not self.skip:
            (self.current[2] if self.current else self.chunks[-1][1]).append(data)

    def regions(self):
        result = []
        for donor, pieces in self.chunks:
            text = normalized("".join(pieces))
            if not text:
                continue
            if result and result[-1][0] == donor and donor is not None:
                result[-1] = (donor, result[-1][1] + " " + text)
            else:
                result.append((donor, text))
        return result


def html_regions(html):
    for tag, element_id in (("div", "tabs-1"), ("main", None), ("article", None)):
        parser = PageArchive(tag, element_id)
        parser.feed(html)
        parser.close()
        if parser.panes:
            if parser.panes != 1 or parser.depth:
                return [], "ambiguous_or_incomplete_source_pane"
            return parser.regions(), element_id or tag
    return [], "source_pane_unavailable"


def quote_fragment(text, span):
    left, right = span
    first = text.rfind("\n", 0, left) + 1
    last = text.find("\n", right)
    last = len(text) if last == -1 else last
    for clip in CLIPPING.finditer(text, first, last):
        if clip.end() <= left:
            first = clip.end()
        elif clip.start() >= right:
            last = clip.start()
            break
    return normalized(text[first:last])


def archive_scope(regions, text, date_span, action_span, donor_date):
    fragments = [quote_fragment(text, period) for period in (date_span, action_span)]
    if any(len(fragment.split()) < 2 for fragment in fragments):
        return None, "insufficient_literal_anchor"
    matched = [heading for heading, block in regions
               if all(f" {fragment} " in f" {block} " for fragment in fragments)]
    if len(matched) != 1 or matched[0] is None:
        return None, "archival_scope_not_uniquely_proven"
    owner = matched[0]
    if (owner.year, owner.month) != (donor_date.year, donor_date.month):
        return None, "different_heading_governs_action"
    return owner, "verified_structural_scope"


def verified_page(item, source, folder):
    filename = (source.get("raw_path") or source.get("raw_filename")) if source else None
    if not filename:
        return [], {"status": "source_html_unavailable"}
    expected, supplied = (urlsplit(url)._replace(fragment="") for url in (item["url"], source["url"]))
    if expected != supplied or expected.scheme != "https":
        raise ValueError(f"Source URL differs from the frozen notice: {item['id']}")
    final = urlsplit(source.get("retrieved_url") or source.get("final_url") or source["url"])
    if (final.scheme, final.netloc, final.path.rstrip("/")) != (
        expected.scheme, expected.netloc, expected.path.rstrip("/")
    ):
        return [], {"status": "source_redirect_changed_document", "final_url": final.geturl()}
    if source.get("http_status", 200) != 200 or not source.get("content_type", "text/html").startswith("text/html"):
        return [], {"status": "source_not_successful_html"}
    path = (folder / filename).resolve()
    if not path.is_relative_to(folder.resolve()) or path.stat().st_size > PAGE_LIMIT:
        raise ValueError(f"Invalid archived HTML path or size: {item['id']}")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != source["sha256"].casefold():
        raise ValueError(f"Source HTML hash differs: {item['id']}")
    encoding = source.get("encoding") or "utf-8-sig"
    if encoding.casefold().replace("_", "-") not in {"utf-8", "utf-8-sig", "utf8", "windows-1252", "iso-8859-1"}:
        return [], {"status": "source_encoding_not_verified", "sha256": digest}
    regions, pane = html_regions(raw.decode(encoding, errors="replace"))
    return regions, {"status": "loaded", "sha256": digest, "source_pane": pane, "region_count": len(regions)}


def compile_structural(item, lines, legacy, broad, supported, proposals, frame, regions):
    original, reason = compile_with_calendar_context(item, lines, legacy, broad, broad, frame, "broad")
    if original is None:
        return original, reason
    modified = dict(supported)
    audit = {}
    for field in DATE_FIELDS:
        key = frame[field]
        token = broad.get(key)
        if not token or token.get("year_evidence", {}).get("kind") != "outer_month_heading":
            continue
        assessment = proposals[key]["assessment"]
        if assessment not in {"outside_supported_notice_window", "supported_year_source"}:
            continue
        donor = date.fromisoformat(token["year_evidence"]["date"])
        target = date.fromisoformat(token["value"])
        owner, outcome = archive_scope(regions, item["text"], token["span"], original["anchors"]["event"], donor)
        if owner and (target.year != donor.year or abs(target.month - donor.month) > 1):
            owner, outcome = None, "outside_same_year_adjacent_months"
        audit[field] = {"token": key, "status": outcome}
        if owner:
            modified[key] = token
            audit[field].update(heading=owner.label, heading_ordinal=owner.ordinal, html_line=owner.html_line)
        else:
            modified.pop(key, None)
    output, rejected = compile_with_calendar_context(item, lines, legacy, broad, modified, frame, "supported")
    if output is not None and audit:
        output["archive_title_scope"] = audit
    return output, rejected
