"""Attach a single locally governed clock range. Keep advisory output only."""

from harvard_advisory_clause import revised
import datetime as dt, re
from harvard_advisory_adapter import ZoneInfo, MONTH

DATE = re.compile(
    r"\b("
    + "|".join(MONTH)
    + r")[a-z]*\.?\s+([0-3]?\d)(?:\s*(?:to|[-–—])\s*([0-3]?\d))?\b(?:,\s*(20\d\d))?",
    re.I,
)
CLOCK = re.compile(
    r"(?<![\d:/])(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?m?\.?\s*(?:-|–|—|to|and)\s*(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?",
    re.I,
)


def dates(doc):
    t = doc["text"]
    pub = str(doc.get("published_on") or doc.get("document_date") or "")
    t = re.split(r"\brain date\b", t, 1, flags=re.I)[0]
    m = list(DATE.finditer(t))
    if len(m) != 1 or re.search(
        r"\b(?:approximate|tentative|weekly|each (?:day of the week|sunday|saturday)|until further notice)\b",
        t,
        re.I,
    ):
        return []
    m = m[0]
    try:
        year = int(m[4] or pub[:4])
        month = MONTH[m[1].lower()]
        a = int(m[2])
        b = int(m[3] or a)
        if b - a not in (0, 1):
            return []
        return [dt.date(year, month, z) for z in range(a, b + 1)]
    except (ValueError, KeyError):
        return []


def clocks(text):
    allc = list(CLOCK.finditer(text))
    unique = []
    for m in allc:
        lead = text[: m.start()].split("\n")[-1]
        if re.search(
            r"\b(?:closed|close|closure|closures)\b", lead, re.I
        ) and not re.search(
            r"\b(?:party|event|concert|festival|parking)\b",
            re.split(r"\b(?:closed|close|closure|closures)\b", lead, flags=re.I)[-1],
            re.I,
        ):
            unique.append(m)
    if len(unique) == 1:
        return unique[0]
    if len(allc) == 1 and not re.search(
        r"\b(?:event|party|meeting|festival|concert|rain date|parking)\b", text, re.I
    ):
        return allc[0]
    return None


def instant(day, hour, minute, ap):
    if int(hour) not in range(1, 13) or int(minute or 0) > 59:
        return None
    return dt.datetime(
        day.year,
        day.month,
        day.day,
        int(hour) % 12 + 12 * (ap.lower() == "p"),
        int(minute or 0),
        tzinfo=ZoneInfo("America/New_York"),
    )


def scheduled(item):
    rr = revised(item)
    out = []
    for r in rr:
        if r["scope"] == "road_segment" and any(
            o["scope"] == "street"
            and r["action"] == o["action"]
            and r["target"] == o["target"] + "_street"
            for o in rr
        ):
            continue
        if (
            r.get("start")
            or r["action"] != "CLOSE"
            or r["scope"] != "road_segment"
            or len(
                [
                    o
                    for o in rr
                    if o["scope"] == "road_segment" and o["target"] != r["target"]
                ]
            )
            > 0
        ):
            out.append(r)
            continue
        days = dates(item)
        t = item["text"]
        cl = clocks(t)
        if not cl or not days:
            out.append(r)
            continue
        ranges = []
        for d in days:
            a = instant(d, cl[1], cl[2], cl[3] or cl[6])
            b = instant(d, cl[4], cl[5], cl[6])
            if not a or not b or b <= a:
                break
            ranges.append(
                dict(
                    r,
                    start=a.isoformat(),
                    end=b.isoformat(),
                    precision="minute",
                    clock_evidence=cl[0],
                    date_evidence=DATE.search(t)[0],
                    year_source="explicit_or_document_year",
                )
            )
        out.extend(ranges if len(ranges) == len(days) else [r])
    return out
