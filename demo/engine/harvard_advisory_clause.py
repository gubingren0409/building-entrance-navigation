from harvard_advisory_adapter import predict as original, RD, entity, NEG
import re


def normalize(n):
    t = entity(n)
    t = re.sub("^mass_(?:ave|avenue)$", "massachusetts_avenue", t)
    return t


def modes(txt):
    m = re.search(r"\b(?:closed?|closures?)\s+to\s+(?:all\s+)?(.{1,70})", txt, re.I)
    if not m:
        return []
    s = re.split(r"[.;,\n]|\b(?:from|between|except|while|but)\b", m[1], 1, flags=re.I)[
        0
    ]
    return [
        x
        for x, p in [
            ("foot", "pedestrian|foot"),
            ("motor_vehicle", "vehicle|vehicular|motor"),
        ]
        if re.search(p, s, re.I)
    ]


def revised(item, roads=True, things=True):
    text = item["text"]
    base = original(item)
    year = str(item.get("published_on") or "")[:4]
    extra = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        line = ln.strip()
        if not line:
            continue
        prev = lines[i - 1].strip() if i else ""

        def add(name, scope, act="CLOSE", mode=None, quote=None, phase=None):
            if not name or not act:
                return
            q = quote or line
            if not q or q not in text:
                raise ValueError(q)
            if act == "CLOSE" and re.search(
                r"\b(?:no\s+(?:\w+\s+){0,2}closures?|not\s+(?:be\s+|remain\s+)?closed?|will\s+not|no\s+longer\s+closed|cancel(?:led|ed)|would|could|might|proposed|if|unless|may\s+(?:be\s+)?close)\b",
                q,
                re.I,
            ):
                return
            if act == "REOPEN" and re.search(
                r"\b(?:not|never|would|may|if|could)\s+(?:be\s+)?re-?open", q, re.I
            ):
                return
            if mode is None:
                mode = (
                    ["foot"]
                    if scope
                    in ("door", "building", "sidewalk", "crosswalk", "path", "service")
                    else modes(q)
                )
            if phase is None:
                phase = (
                    "reported"
                    if re.search(
                        r"\b(?:has|have|was|were|yesterday|now|remains?)\b", q, re.I
                    )
                    else "announced"
                )
            r = dict(
                action=act,
                target=normalize(name),
                scope=scope,
                phase=phase,
                mode=mode,
                start=None,
                end=None,
                precision="unknown",
                evidence=q,
                usable_as_live_update=False,
                review_required=True,
            )
            if any(
                z["action"] == act
                and z["scope"] == scope
                and z["target"] == r["target"]
                for z in base + extra
            ):
                return
            extra.append(r)

        # Explicit subordinate nouns override a simple road or building mention.
        if things:
            for m in re.finditer(
                r"(?P<obj>crosswalk|sidewalk|bike lane)s?\s+(?:on|at|along|of)\s+("
                + RD
                + r")(?P<link>[^\n;]{0,80}?)\b(?:will be|is|are|to be)\s+closed\b",
                line,
                0,
            ):
                add(m[2], m["obj"].replace(" ", "_"), quote=m[0])
            m = re.match(
                r"(?:South|North|East|West)(?:ern)?\s+sidewalk\s+between\s+.+?\b(?:will be|is|to be)\s+closed\b",
                line,
                re.I,
            )
            if m and re.fullmatch(RD, prev):
                add(prev, "sidewalk")
                if re.search(r"\bdetour\b.+?\b(?:to|onto)\b.*\bsidewalk\b", line, re.I):
                    add(prev, "sidewalk", "RECOMMEND_DETOUR")
            m = re.search(
                r"([A-Z]\w+(?: [A-Z]\w+){0,3} (?:House|Hall|Library|Center))\s*(?:\([^)]*\))?\s*[–—-]\s*(?:partial |temporary )?sidewalk closure",
                line,
            )
            if m:
                add(m[1], "sidewalk")
            m = re.search(
                r"\b(?:crosswalks?|bike lanes?)\b.+?\b(?:of|on)\s+("
                + RD
                + r")\s+will remain (?:accessible|open)",
                line,
            )
            if m:
                for term, sc, mo in [
                    ("crosswalk", "crosswalk", "foot"),
                    ("bike lane", "bike_lane", "bicycle"),
                ]:
                    if term in m[0].lower():
                        add(m[1], sc, "NOT_AFFECTED", [mo], m[0])
            m = re.search(
                r"(Parking Lot \w+)(?: on .+?)?[.]\s*(?:The )?parking lot will be closed\b",
                line,
            )
            if m:
                add(m[1], "parking", mode=[])
            m = re.search(
                r"([A-Z][\w-]+ Library)\s+(?:main |side )?(?:door|entrance)\s+(?:has )?reopened\b",
                line,
            )
            if m:
                add(m[1], "door", "REOPEN", phase="reported")
            m = re.search(
                r"((?:[A-Z]\w+ ){1,4}Collection)\s*(?:\[…\]\s*)?remains closed", line
            )
            if m:
                add(m[1], "service")
            m = re.search(
                r"([A-Z][\w-]+ Library)\s*(?:\[…\]\s*)?(?:has )?reopened\b", line
            )
            if m:
                add(m[1], "building", "REOPEN", phase="reported")
            if re.search(r"\bthe path has reopened\b", line, re.I):
                named = re.findall(r"^(?:[A-Z][\w-]+ ){1,4}Path\s*$", text, re.M)
                if len(named) == 1:
                    add(named[0], "path", "REOPEN", phase="reported")
        if not roads:
            continue
        # Keep the first street in a delimited range. Cross streets are boundaries.
        subject = None
        for m in re.finditer(
            r"(?<![\w])(" + RD + r")\.?,?\s+(?:\(\s*)?(?:between|from)\s+", line
        ):
            rest = line[m.end() :]
            head = line[: m.start()]
            if not re.search(r"\b(?:and|to)\b", rest):
                continue
            if re.search(
                r"(?:sidewalk|crosswalk|lane|bridge|parking|detour|intersection)\b[^.;]{0,40}$",
                head,
                re.I,
            ):
                continue
            if re.search(
                r"\b(?:the (?:road|street)|will be|is|to be|are|was|scheduled to be)\s+(?:(?:will be|is|temporarily|fully)\s+)*closed\b",
                rest,
                re.I,
            ):
                subject = m[1]
                break
            if re.search(
                r"\b(?:closed to (?:vehicles|pedestrians|traffic)|road closures? (?:are )?as follows|street closures?)\s*:\s*$",
                prev,
                re.I,
            ) and not NEG.search(prev):
                add(m[1], "road_segment", mode=modes(prev))
                break
        if subject:
            add(subject, "road_segment")
        # A bare definite reference picks the last unambiguous local subject.
        m = re.search(r"\bthe (?:street|road) (?:will be|is|was) closed\b", line, re.I)
        if m and not subject:
            names = list(re.finditer(RD, line[: m.start()]))
            if names:
                h = names[-1]
                if not re.search(
                    r"\b(?:to|and|from|at|between)\s*$", line[: h.start()], re.I
                ):
                    add(h[0], "road_segment")
        m = re.fullmatch("(" + RD + r")\s+[Cc]losure\s*:", line)
        if m:
            add(m[1], "road_segment")
        m = re.search(
            r"\bcloses?\s+(?:\[…\]\s*)?("
            + RD
            + r")\s+to\s+(motor vehicle|vehicle|pedestrian) traffic",
            line,
        )
        if m:
            add(
                m[1],
                "road_segment",
                mode=["foot"] if m[2] == "pedestrian" else ["motor_vehicle"],
            )
        m = re.search("(" + RD + r")\s+(?:\[…\]\s*)?(?:will )?close\s+from\b", line)
        if m:
            add(m[1], "road_segment")
        m = re.search(
            r"\b\d+\s+("
            + RD
            + r")\s+(?:\[…\]\s*)?[Rr]oad (?:occasionally |temporarily )?closed to\b",
            line,
        )
        if m:
            add(m[1], "road_segment")
        m = re.search(
            "("
            + RD
            + r")\s+(?:will be |is |was |to be )?(?:temporarily )?closed(?=\s+(?:from|for|between|at)|[.,]|$)",
            line,
        )
        if m and not re.search(
            r"(?:sidewalk|crosswalk|lane|parking|bridge|intersection|detour)\b[^.;]{0,60}$",
            line[: m.start()],
            re.I,
        ):
            add(m[1], "road_segment")
    return [
        r
        for r in base
        if not (
            r["scope"] == "building"
            and any(
                q["scope"] == "library_locations"
                and q["action"] == r["action"]
                and entity(r["target"].replace("_", " ")) == q["target"]
                for q in base
            )
        )
    ] + extra
