"""Read Harvard's posted building hours and retain their observation time."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
import json
import re

from harvard_notices import CLOCK, NY, at, clock
from harvard_woodberry import WOODBERRY, WOODBERRY_LABEL, WOODBERRY_LIBCAL_ID


LIBRARIES = {"Houghton Library": ("houghton", "8228"), "Lamont Library": ("lamont", "7266"),
             "Widener Library": ("widener", "8233")}
CALENDAR_RESOURCES = {**LIBRARIES, WOODBERRY_LABEL: (WOODBERRY, WOODBERRY_LIBCAL_ID)}
HOURS_RANGE = re.compile(CLOCK + r"\s*[–—-]\s*" + CLOCK, re.I)
WEEK_ID = re.compile(r"s-lc-w-w(\d+)-106669")
DAY = re.compile(r"([A-Za-z]{3})\s+(\d{1,2})\s+([A-Za-z]+)", re.I)


def heading_matches(text, day):
    value = DAY.fullmatch(text)
    return (value is not None and value[1].casefold() == day.strftime("%b").casefold()
            and int(value[2]) == day.day and value[3].casefold() == day.strftime("%A").casefold())


class TodayRows(HTMLParser):
    """Compatibility reader for the calendar's explicitly marked current day."""

    def __init__(self):
        super().__init__()
        self.headers = []
        self.previous_headers = []
        self.rows = {}
        self.previous_rows = {}
        self.in_row = False
        self.row_classes = frozenset()
        self.cell = None
        self.cells = []

    def handle_starttag(self, tag, attrs):
        classes = set(dict(attrs).get("class", "").split())
        if tag == "tr":
            self.in_row = True
            self.row_classes = frozenset(classes)
            self.cells = []
        if tag in ("th", "td") and self.in_row:
            self.cell = tag, classes, []
        if tag == "br" and self.cell:
            self.cell[2].append(" ")

    def handle_data(self, data):
        if self.cell:
            self.cell[2].append(data)

    def handle_endtag(self, tag):
        if self.cell and tag == self.cell[0]:
            text = " ".join("".join(self.cell[2]).split())
            self.cells.append((self.cell[1], text))
            if "s-lc-h-today-h" in self.cell[1]:
                self.headers.append(text)
                if len(self.cells) > 1:
                    self.previous_headers.append(self.cells[-2][1])
            self.cell = None
        if tag == "tr" and self.in_row:
            building = CALENDAR_RESOURCES.get(self.cells[0][1]) if self.cells else None
            if building and "s-lc-h-subloc" not in self.row_classes:
                name, resource = building
                row_matches = f"s-lc-h-tr_{resource}" in self.row_classes
                is_location = "s-lc-h-loc" in self.row_classes
                verified_row = row_matches if is_location else name != WOODBERRY
                if verified_row:
                    for i, (classes, text) in enumerate(self.cells):
                        if "s-lc-h-today" in classes:
                            self.rows.setdefault(name, []).append(text)
                            if i > 1:
                                self.previous_rows.setdefault(name, []).append(self.cells[i-1][1])
            self.in_row = False


def day_intervals(day, value):
    if re.fullmatch(r"Closed(?:\s+.*)?|Winter Recess", value, re.I):
        return []
    if matches := list(HOURS_RANGE.finditer(value)):
        parsed = []
        for m in matches:
            a = at(day, clock(*m.groups()[:3]))
            b = at(day, clock(*m.groups()[3:]))
            if a != b:
                parsed.append((a, b if b > a else b + timedelta(days=1)))
        return parsed or None
    if value.lower() in {"open 24 hours", "24 hours"}:
        midnight = datetime.min.time()
        return [(at(day, midnight), at(day + timedelta(days=1), midnight))]
    return None


def current_calendar_close(periods, now):
    """Find the exclusive end of the connected posted open interval."""
    close = None
    for start, end in sorted(periods):
        if close is None:
            if start <= now < end:
                close = end
        elif start <= close:
            close = max(close, end)
        else:
            break
    return close


def calendar_today(html, fetched):
    parser = TodayRows()
    parser.feed(html)
    local_day = fetched.astimezone(NY).date()
    if len(parser.headers) != 1 or not heading_matches(parser.headers[0], local_day):
        raise ValueError("Today's calendar header does not match local date")
    yesterday = local_day - timedelta(days=1)
    intervals = {}
    for building, values in parser.rows.items():
        if len(values) != 1:
            continue
        parsed = day_intervals(local_day, values[0])
        if parsed is None:
            continue
        previous = parser.previous_rows.get(building, [])
        if len(previous) == 1 and len(parser.previous_headers) == 1 and heading_matches(parser.previous_headers[0], yesterday):
            overnight = day_intervals(yesterday, previous[0]) or []
            parsed.extend((a, b) for a, b in overnight if b.date() >= local_day)
        intervals[building] = parsed
    return local_day, intervals


class Weeks(HTMLParser):
    """Extract only building rows from the dated main LibCal week tables."""

    def __init__(self):
        super().__init__()
        self.weeks = {}
        self.number = None
        self.div_depth = 0
        self.table = False
        self.row = None
        self.cell = None
        self.invalid = False

    def handle_starttag(self, tag, attrs):
        meta = dict(attrs)
        classes = frozenset(meta.get("class", "").split())
        if tag == "div":
            if self.number is not None:
                self.div_depth += 1
            elif "s-lc-h-sw" in classes and (m := WEEK_ID.fullmatch(meta.get("id", ""))):
                number = int(m[1])
                if number in self.weeks:
                    self.invalid = True
                self.number = number
                self.div_depth = 1
                self.weeks[number] = []
        if self.number is None:
            return
        if tag == "table" and "s-lc-h-w" in classes:
            self.table = True
        if self.table and tag == "tr":
            self.row = classes, []
        if self.row is not None and tag in {"th", "td"}:
            self.cell = tag, classes, []
        if self.cell and tag == "br":
            self.cell[2].append(" ")

    def handle_data(self, data):
        if self.cell:
            self.cell[2].append(data)

    def handle_endtag(self, tag):
        if self.cell and tag == self.cell[0]:
            kind, classes, texts = self.cell
            self.row[1].append((kind, classes, " ".join("".join(texts).split())))
            self.cell = None
        if self.row is not None and tag == "tr":
            self.weeks[self.number].append(self.row)
            self.row = None
        if self.table and tag == "table":
            self.table = False
        if self.number is not None and tag == "div":
            self.div_depth -= 1
            if not self.div_depth:
                self.invalid |= self.table or self.row is not None or self.cell is not None
                self.number = None
                self.table = False
                self.row = None
                self.cell = None


def dated_calendar(html, local_day):
    """Accept consecutive weeks only when a single current-day marker dates them."""
    page = Weeks()
    page.feed(html)
    page.close()
    if page.invalid or page.number is not None:
        return {}
    headers = {}
    marked = []
    for number, rows in page.weeks.items():
        candidates = [cells for _, cells in rows if len(cells) == 8 and all(cell[0] == "th" for cell in cells)]
        if len(candidates) == 1:
            columns = candidates[0][1:]
            headers[number] = [column[2] for column in columns]
            marked.extend((number, i) for i, column in enumerate(columns) if "s-lc-h-today-h" in column[1])
    if len(marked) != 1:
        return {}
    anchor, index = marked[0]
    first = local_day - timedelta(days=index)
    days = {}
    for number in range(anchor, anchor + 6):
        week = [first + timedelta(days=7 * (number - anchor) + i) for i in range(7)]
        if number not in headers or not all(heading_matches(head, day) for head, day in zip(headers[number], week, strict=True)):
            break
        for label, (building, resource) in CALENDAR_RESOURCES.items():
            matches = [cells for classes, cells in page.weeks[number] if "s-lc-h-loc" in classes and
                       f"s-lc-h-tr_{resource}" in classes and len(cells) == 8 and all(cell[0] == "td" for cell in cells)
                       and cells[0][2] == label and (building != WOODBERRY or "s-lc-h-subloc" not in classes)]
            if len(matches) != 1:
                continue
            for day, (_, _, text) in zip(week, matches[0][1:], strict=True):
                if (periods := day_intervals(day, text)) is not None:
                    days.setdefault(day, {})[building] = periods
    return days


def posted_calendar(html, checked):
    """Use the verified week structure before falling back to current-day markup."""
    day = checked.astimezone(NY).date()
    days = dated_calendar(html, day)
    if day in days:
        return (day, days[day]), days
    return calendar_today(html, checked), {}


ONE_DAY = timedelta(days=1)


@lru_cache(maxsize=96)
def hours_signature(days):
    encoded = [(day.isoformat(), [(start.isoformat(), end.isoformat()) for start, end in intervals])
               for day, intervals in days]
    return sha256(json.dumps(encoded, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class PublishedHours:
    observed_at: datetime
    days: dict

    @classmethod
    def from_row(cls, row):
        day, today = row["calendar"]
        return cls(row["checked_at"], {**row.get("calendar_days", {}), day: today})

    def routing_signature(self, building):
        """Keep explicit closure days distinct from days absent from the source."""
        days = tuple((day, tuple(sorted(rows[building]))) for day, rows in sorted(self.days.items()) if building in rows)
        return hours_signature(days)

    def at(self, building, moment):
        day = moment.astimezone(NY).date()
        today = self.days.get(day, {}).get(building)
        periods = list(self.days.get(day - ONE_DAY, {}).get(building, ()))
        if today is not None:
            periods.extend(today)
        close = current_calendar_close(periods, moment)
        # A later published day may carry a continuous 24-hour schedule.
        next_day = day + ONE_DAY
        while close and close.astimezone(NY).date() == next_day:
            known = self.days.get(next_day, {}).get(building)
            if not known:
                break
            periods.extend(known)
            close = current_calendar_close(periods, moment)
            next_day += ONE_DAY
        status = "SCHEDULED_OPEN" if close else "SCHEDULED_CLOSED" if today is not None else "UNKNOWN"
        return status, close

    def next_open(self, building, moment):
        day = moment.astimezone(NY).date()
        while (known := self.days.get(day, {}).get(building)) is not None:
            if opening := min((start for start, _ in known if start > moment), default=None):
                return opening
            day += ONE_DAY
        return None
