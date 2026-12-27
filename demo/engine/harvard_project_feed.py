"""Separate dated updates on Cambridge's rolling project page."""
from datetime import date, timedelta
from dataclasses import replace
from html.parser import HTMLParser
import re

from harvard_crosswalk_network import DISCOVERED_BRATTLE
from harvard_notices import CLOCK, DATE, MONTHS, Claim, at, clock, first_date
from harvard_sources import PageText
from harvard_structured import interpret


CROSSWALK_CLOSURE = re.compile(r"\bSuper Crosswalks\s+(?:will be|are)\s+closed\b", re.I)
WINDOW = re.compile(DATE.pattern + r",?\s+from\s+" + CLOCK + r"\s+to\s+" + CLOCK, re.I)
ARTICLE_LOCATION = re.compile(r"\bbetween the Harvard Square Kiosk and the Harvard Coop\b", re.I)
DISCOVERED_LINKED_CLOSURE = re.compile(
    r"(?:For safety reasons, )?both Super Crosswalks will be closed(?: at the same time)? while this work is underway\.(?: Detours will be in place with clear signage\.)?", re.I
)
DISCOVERED_LINKED_LOCATION = re.compile(r"\btwo Super Crosswalks in Harvard Square, located " + ARTICLE_LOCATION.pattern + r"\.", re.I)
WEEKDAY = r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?"
DISCOVERED_LINKED_SCHEDULE = re.compile(
    r"Work is scheduled for " + WEEKDAY + WINDOW.pattern + r"(?: and is expected to take one day to complete)?\."
    r"(?: The rain date for this work is " + WEEKDAY + DATE.pattern + r"\.)?", re.I
)
DISCOVERED_DIRECT_CLOSURE = re.compile(
    r"(?:both|the two) Super Crosswalks(?: in Harvard Square)? between the Harvard Square Kiosk and the Harvard Coop"
    r" (?:will be|are) closed on " + WINDOW.pattern + r"(?:\s+(?:for|due to)\s+(?P<cause>resurfacing|crosswalk reconstruction))?\.?", re.I
)
SCHEDULE_REVISION = re.compile(
    r"\b(?:cancel(?:ed|led|lation)|postpon(?:ed|ement)|reschedul(?:ed|ing)|reopen(?:ed|s|ing)|"
    r"remain(?:s|ed)? open|stay(?:s|ed)? open|(?:will|does|do) not (?:close|take place|go ahead)|"
    r"no longer (?:scheduled|clos(?:e|ed|ing))|closure (?:was |has been |is )?lifted)\b",
    re.I,
)
OTHER_TIMETABLE = re.compile(
    r"^(?:(?:update|note):\s*)?(?:(?:a|an|the)\s+)?"
    r"(?:(?:(?:on-street|metered|temporary|accessible|overnight)\s+)*parking\b|"
    r"(?:[A-Za-z]+\s+\d{1,2}(?:,\s+\d{4})?\s+)?(?:rain|backup)\s+date\b)", re.I
)
SUPER_CROSSWALKS = re.compile(r"\bSuper Crosswalks?\b", re.I)
MONTH_HEADING = re.compile(r"([a-z]+)\s+(\d{4}):", re.I)
WORK_WEEK = re.compile(r"Week of ([a-z]+)\s+(\d{1,2})(?:\s*\([^)]*\))?\s*:\s*(.+)", re.I)
PLAZA_ACTIVITIES = {
    "dewatering": "Dewatering",
    "waterproofing": "Waterproofing",
    "pave base slab": "Pavement base work",
    "paver base slab": "Pavement base work",
}


class CrosswalkScheduleReview(ValueError):
    """A readable crossing notice cannot confirm the old window."""

    def __init__(self, original=()):
        super().__init__("The revised crosswalk schedule does not confirm current crossing access.")
        self.original = tuple(original)


def crosswalk_schedule_revision(text):
    statements = re.split(r"[\n;]|(?<=[.!?])\s+(?=[A-Z])|\s+but\s+|\s+and\s+(?=(?:the two|both) Super Crosswalks)",
                          text, flags=re.I)
    for statement in statements:
        statement = statement.strip()
        if SCHEDULE_REVISION.search(statement) and not OTHER_TIMETABLE.match(statement):
            return True
    return False


def current_plaza_schedule(narrative, today):
    """Read the published work for this week without emitting a closure claim."""
    heading = None
    current = []
    for line in narrative.splitlines():
        line = line.strip()
        if month := MONTH_HEADING.fullmatch(line):
            heading = MONTHS.get(month[1].casefold()), int(month[2])
            continue
        if not line:
            continue
        week = WORK_WEEK.fullmatch(line)
        if heading is None or not week or MONTHS.get(week[1].casefold()) != heading[0] or heading[0] is None:
            heading = None
            continue
        try:
            start = date(heading[1], heading[0], int(week[2]))
        except ValueError:
            continue
        if start.weekday() != 0 or not start <= today < start + timedelta(days=7):
            continue
        work = week[3].casefold()
        activities = list(dict.fromkeys(label for term, label in PLAZA_ACTIVITIES.items() if term in work))
        if activities and not re.search(r"\b(?:no|not|without|cancelled|canceled|postponed|suspended)\b", work):
            current.append({"week_of": start.isoformat(), "activities": activities})
    return current[0] if len(current) == 1 else None


def crosswalk_window(lines, index):
    """Use the restriction clause, or its adjacent resurfacing schedule."""
    line = lines[index]
    closure = CROSSWALK_CLOSURE.search(line)
    if not closure:
        return None
    timing = line[closure.end():]
    direct = re.match(r"\s+on\s+", timing, re.I)
    match = WINDOW.match(timing, direct.end()) if direct else re.fullmatch(
        r"On\s+" + WINDOW.pattern + r",\s+(?:the\s+)?", line[:closure.start()], re.I
    )
    reason = "Crosswalk resurfacing" if re.search(r"\b(?:for|due to)\s+resurfacing\b", timing, re.I) else None
    if (not match and not DATE.search(timing) and "while this work is underway" in timing.casefold()
            and index >= 3 and lines[index - 1].casefold() == "temporary crosswalk closures"
            and lines[index - 2].casefold().startswith("work is scheduled for")
            and "super crosswalks" in lines[index - 3].casefold()
            and "asphalt" in lines[index - 3].casefold()):
        timing = lines[index - 2]
        schedules = list(WINDOW.finditer(timing))
        match = schedules[0] if len(schedules) == 1 else None
        reason = "Crosswalk resurfacing"
    if not match or not (period := timed_window(match)):
        return None
    start, end = period
    backup = re.search(r"\brain date\b(.+)$", timing, re.I)
    return start, end, first_date(backup[1]) if backup else None, reason


def timed_window(match):
    if any(not 1 <= int(match[offset]) <= 12 for offset in (4, 7)):
        return None
    try:
        day = first_date(match[0])
        start, end = (at(day, clock(*match.groups()[offset:offset + 3])) for offset in (3, 6))
    except ValueError:
        return None
    return (start, end) if start and end and start < end else None


def crosswalk_article(text, source, checked):
    """Bind the dedicated article's closure to its own reviewed location and schedule."""
    lines = text.splitlines(keepends=True)
    sentences = [line.rstrip("\r\n") for line in lines]
    hits = [i for i, line in enumerate(sentences) if CROSSWALK_CLOSURE.search(line)]
    if len(hits) != 1:
        raise ValueError("The crosswalk notice needs a unique closure statement.")
    index = hits[0]
    if (index < 3 or not ARTICLE_LOCATION.search(sentences[index - 3])
            or not re.search(r"\bboth Super Crosswalks\b", sentences[index], re.I)
            or not (window := crosswalk_window(sentences, index))):
        raise ValueError("The crosswalk scope or dated closure window needs review.")
    start, end, backup, reason = window
    offset = sum(map(len, lines[:index]))
    return [Claim("crosswalks:crosswalk", "CLOSE", "crosswalks", "crosswalk", "foot", "announced", start, end,
                  "minute", reason, None, (), source, checked, None, offset, offset+len(sentences[index]), backup)]


class NewsContent(HTMLParser):
    """Capture the publisher article body, excluding navigation and linked items."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.count = 0
        self.body = PageText()
        self.in_heading = False
        self.headings = 0
        self.heading = []

    def handle_starttag(self, tag, attrs):
        if tag == "h1":
            self.headings += 1
            self.in_heading = True
        if tag == "div" and "newsContent" in (dict(attrs).get("class") or "").split():
            self.count += 1
            if not self.depth:
                self.depth = 1
                return
        if self.depth:
            self.depth += tag == "div"
            self.body.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "h1":
            self.in_heading = False
        if self.depth:
            self.depth -= tag == "div"
            self.body.handle_endtag(tag)

    def handle_data(self, data):
        if self.in_heading:
            self.heading.append(data)
        if self.depth:
            self.body.handle_data(data)


def crosswalk_news_content(html):
    parser = NewsContent()
    parser.feed(html)
    parser.close()
    if parser.count != 1 or parser.depth or parser.headings != 1 or parser.in_heading:
        return None
    return " ".join(parser.heading), parser.body.text()


def reviewed_crosswalk_article(html, source, checked):
    content = crosswalk_news_content(html)
    if not content:
        raise ValueError("The reviewed crosswalk article body could not be recognized.")
    heading, text = content
    if SUPER_CROSSWALKS.search(f"{heading}\n{text}") and crosswalk_schedule_revision(f"{heading}\n{text}"):
        try:
            original = crosswalk_article(text, source, checked)
        except ValueError:
            original = ()
        raise CrosswalkScheduleReview(original)
    return crosswalk_article(text, source, checked)


def discovered_crosswalk_article(html, source, checked):
    """Admit a new URL only when its own body binds both crossings and their window."""
    content = crosswalk_news_content(html)
    if not content:
        return []
    heading, text = content
    if crosswalk_schedule_revision(f"{heading}\n{text}"):
        return []
    lines = text.splitlines()
    mentions = [i for i, line in enumerate(lines) if "super crosswalks" in line.casefold()
                and re.search(r"\b(?:clos\w*|reopen\w*|remain\w*|cancel\w*|delay\w*|postpon\w*)\b", line, re.I)]
    if len(mentions) != 1:
        return []
    index = mentions[0]
    line = lines[index]
    if (direct := DISCOVERED_DIRECT_CLOSURE.fullmatch(line)) and (period := timed_window(direct)):
        start, end = period
        backup, reason = None, direct["cause"]
    elif (index >= 3 and DISCOVERED_LINKED_CLOSURE.fullmatch(line)
          and DISCOVERED_LINKED_LOCATION.search(lines[index - 3])
          and DISCOVERED_LINKED_SCHEDULE.fullmatch(lines[index - 2])
          and (window := crosswalk_window(lines, index))):
        start, end, backup, reason = window
    else:
        return []
    offset = sum(len(line) + 1 for line in lines[:index])
    return [Claim("crosswalks:crosswalk", "CLOSE", DISCOVERED_BRATTLE, "crosswalk", "foot", "announced",
                  start, end, "minute", reason, None, (), source, checked, None, offset, offset + len(line), backup)]


class ProjectUpdates(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.panels = 0
        self.sections = []
        self.section = None

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            if tag == "div" and dict(attrs).get("id") == "tabs-1":
                self.depth = 1
                self.panels += 1
            return
        if tag == "div":
            self.depth += 1
        if tag == "h2":
            self.section = PageText()
            self.sections.append(self.section)
        if self.section is not None:
            self.section.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "div":
            self.depth -= 1
        if self.section is not None:
            self.section.handle_endtag(tag)
        if not self.depth:
            self.section = None

    def handle_data(self, data):
        if self.section is not None:
            self.section.handle_data(data)


def project_notices(html, source, checked):
    """Parse each dated notice separately. Weekly work lists are source context."""
    page = ProjectUpdates()
    page.feed(html)
    page.close()
    sections = [section.text() for section in page.sections]
    if page.panels != 1 or page.depth or not any(sections):
        raise ValueError("The project updates panel could not be recognized.")
    narratives = []
    claims = []
    review_required = False
    disputed = []
    offset = 0
    for section in filter(None, sections):
        title, _, body = section.partition("\n")
        # Date borrowing across headings is unsafe. A recognized notice has
        # its own full date and event text; month-only headings are context.
        dated = bool(body and first_date(title))
        revised = dated and SUPER_CROSSWALKS.search(section) and crosswalk_schedule_revision(section)
        if dated:
            review_required = review_required or bool(revised)
            candidates = interpret(section, source, observed_at=checked)
            lines = section.splitlines()
            for item in candidates:
                if item.target != "crosswalks" or item.action != "CLOSE":
                    continue
                index = section[:item.evidence_start].count("\n")
                if window := crosswalk_window(lines, index):
                    start, end, rain, reason = window
                    target = disputed if revised else claims
                    target.append(replace(item, start=start, end=end, rain_date=rain, reason=reason, precision="minute",
                                          evidence_start=offset + item.evidence_start,
                                          evidence_end=offset + item.evidence_end))
        narratives.append(section)
        offset += len(section) + 1
    return "\n".join(narratives), claims, len(narratives), CrosswalkScheduleReview(disputed) if review_required else None
