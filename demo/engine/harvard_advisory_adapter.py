"""Structural candidates for read-only review. Never writes graph restrictions."""

import re, datetime as dt
from zoneinfo import ZoneInfo
from calendar import month_name
from harvard_structured import interpret
from harvard_navigation import encode_claim

MONTH = {m[:3].lower(): i for i, m in enumerate(month_name) if i}
D = r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b"
RD = r"(?:Mt\.\s+|St\.\s+)?(?:[A-Z][\w’'-]*\s+){1,4}(?:Street|Road|Avenue|Place|Drive|Boulevard|Way|Ave\.?|St\.?|Rd\.?)"
NEG = re.compile(
    r"\b(?:not|never|would|could|may|might|unless|if|proposed|cancelled|canceled|no longer|avoid|considering)\b(?!\s+\d)",
    re.I,
)


def entity(s):
    s = re.sub(
        r"^(?:(?:all|the|both|our|at|on|in|from|along|of|to)\s+)+",
        "",
        s.strip(),
        flags=re.I,
    )
    s = re.sub(r"\bMt\.\s+", "Mount ", s)
    s = re.sub(r"\bSt\.?$", "Street", s)
    s = re.sub(r"\bRd\.?$", "Road", s)
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def when(t, year):
    m = re.search(
        "("
        + D
        + r")(?:,\s*(\d{4}))?(?:\s+at\s+(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?)?",
        t,
        re.I,
    )
    if not m:
        return None
    try:
        y = int(m[2] or year)
        day = int(m[1].split()[-1])
        x = dt.date(y, MONTH[m[1][:3].lower()], day)
        if not m[3]:
            return x.isoformat()
        if not 1 <= int(m[3]) <= 12:
            return None
        hour = int(m[3]) % 12 + 12 * (m[5].lower() == "p")
        return dt.datetime(
            y, x.month, day, hour, int(m[4] or 0), tzinfo=ZoneInfo("America/New_York")
        ).isoformat()
    except (ValueError, KeyError, TypeError):
        return None


def predict(doc, fac=True, road=True):
    text = doc["text"]
    rows = list(map(encode_claim, interpret(text, doc["url"], observed_at=None)))
    if not fac and not road:
        return rows
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", text))
    year = (
        next(iter(years)) if len(years) == 1 else str(doc.get("published_on") or "")[:4]
    )
    new = []
    blocked = set()

    def add(act, target, scope, mode, quote, start=None, end=None):
        if quote not in text:
            raise ValueError(quote)
        new.append(
            dict(
                action=act,
                target=entity(target),
                scope=scope,
                mode=mode,
                phase="announced",
                start=start,
                end=end,
                precision="minute"
                if start and "T" in start
                else "day"
                if start
                else "unknown",
                evidence=quote,
            )
        )

    for i, l in enumerate(lines):
        prev = lines[i - 1] if i else ""
        # Limit lookup to the governed noun. A subordinate room does not close the host library.
        if fac:
            m = re.search(
                r"\b((?:[A-Z][\w’'-]*\s+){1,6}(?:Room|Gallery|Hall|Library|Museum|Center))\s+(locations|branches|in\s+[^,\n]{1,48}?)\s+(?:will be|are|is)\s+(?:temporarily\s+)?closed\b",
                l,
            )
            if m and not NEG.search(l[max(0, m.start() - 40) : m.end()]):
                group = m[2] in ("locations", "branches")
                room = m[1].endswith(" Room") and "Library" in m[2]
                if group and m[1].endswith("Library") or room:
                    scope = "library_service_room" if room else "library_locations"
                    subject = m[1]
                    rest = l[m.end() :]
                    cut = re.split(
                        r"\b(?:and\s+will\s+re-?open|the\s+room\s+will\s+re-?open)\b",
                        rest,
                        maxsplit=1,
                        flags=re.I,
                    )
                    st = when(cut[0], year)
                    et = when(cut[1], year) if len(cut) == 2 else None
                    if st and et and et <= st:
                        et = None
                    add("CLOSE", subject, scope, ["foot"], l, st, et)
                    if len(cut) == 2:
                        add("REOPEN", subject, scope, ["foot"], l, et)
                    for j, b in enumerate(rows):
                        if (
                            b["scope"] in ("building", "service")
                            and b["action"] in ("CLOSE", "REOPEN")
                            and ("_" + b["target"] + "_") in ("_" + entity(m[0]) + "_")
                            and (b["scope"] == "building" or
                                 m[0] in text[b["evidence_start"]:b["evidence_end"]])
                        ):
                            blocked.add(j)
            side = re.search(
                r"^(?:(North|South|East|West)(?:ern)?\s+)?[Ss]idewalk\s+(?:to be|will be|is|is to be)\s+(?:temporarily )?closed\b",
                l,
            )
            if side and re.fullmatch(RD, prev) and not NEG.search(l[: side.end()]):
                add(
                    "CLOSE",
                    prev + " " + (side[1] or "") + " sidewalk",
                    "sidewalk",
                    ["foot"],
                    l,
                )
        if not road:
            continue
        # A list inherits closure syntax, never the cross-streets named as segment bounds.
        segment = re.match("(" + RD + r")\s+(?:between|from)\s+", l)
        if segment:
            j = i - 1
            while j >= 0 and re.match(RD + r"\s+(?:between|from)\s+", lines[j]):
                j -= 1
            if (
                j >= 0
                and re.search(
                    r"\bclosed to (?:all )?(?:through |thru )?traffic\s*:\s*$",
                    lines[j],
                    re.I,
                )
                and not NEG.search(lines[j])
            ):
                add(
                    "CLOSE",
                    segment[1],
                    "road_segment",
                    [],
                    l,
                    when(lines[j - 1], year) if j > 0 else None,
                )
        for v in re.finditer(
            r"\bwill\s+(?:temporarily\s+)?(re-?open|close)\s+", l, re.I
        ):
            if NEG.search(l[: v.end()]):
                continue
            tail = l[v.end() :]
            while m := re.match("(" + RD + r")(?=$|[ ,.;])", tail):
                add(
                    "CLOSE" if v[1].lower() == "close" else "REOPEN",
                    m[1],
                    "road_segment",
                    [],
                    l,
                    when(l[: v.start()], year) or when(prev, year),
                )
                sep = re.match(r"(?:,\s*(?:and\s+)?|\s+and\s+)", tail[m.end() :])
                if not sep:
                    break
                tail = tail[m.end() + sep.end() :]
        m = re.search(
            "("
            + RD
            + r")\s+(?:will be|is|to be)\s+(?:temporarily\s+)?closed\s+to\s+((?:motor )?vehicles?|vehicular traffic|pedestrians?|foot traffic|all through traffic|through traffic|traffic)\b",
            l,
        )
        if m and not NEG.search(l[: m.end()]):
            mode = (
                ["motor_vehicle"]
                if "vehic" in m[2]
                else ["foot"]
                if re.search("foot|pedestrian", m[2])
                else []
            )
            add("CLOSE", m[1], "road_segment", mode, l)
    results = []
    seen = set()
    for j, b in enumerate(rows):
        if j not in blocked:
            results.append(b)
    for r in new:
        key = tuple(r[k] for k in ["target", "action", "scope", "start"])
        if key not in seen and not any(
            all(p[k] == r[k] for k in ["action", "target", "scope"]) for p in results
        ):
            results.append(r)
            seen.add(key)
    for r in results:
        r.update(usable_as_live_update=False, review_required=True)
    return results
