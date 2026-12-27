"""Independent historical event clocks for the single-map navigation page."""
from dataclasses import replace
from datetime import datetime, time, timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock
from time import perf_counter

from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_navigation import WIDENER_MAIN
from harvard_halls import HALLS
from harvard_notices import at, NY, extract
from harvard_sources import PageText
from harvard_yard_publisher import YARD_SCHEDULE_URL

HOURS = "https://libcal.library.harvard.edu/hours/"
START = datetime(2026, 12, 24, 10, tzinfo=NY)
TIMES = {"gate": (0, 3, 5, 6, 9, 120), "lamont": (0, 3, 6), "houghton": (0, 120), "hall": (0,3,5)}
DEMO_MESSAGES = {
    "gate": [
        (YARD_SCHEDULE_URL, "Johnston Gate will be closed to pedestrians on December 24, 2026 from 10:03 AM to 10:05 AM for maintenance."),
        ("https://library.harvard.edu/libraries/widener/about/accessibility",
         "Widener Library's main entrance will be closed on December 24, 2026 from 10:06 AM to 10:08 AM for maintenance.")
    ],
    "lamont": [
        ("https://library.harvard.edu/libraries/lamont/accessibility",
         "Lamont Library's Quincy Street automatic door will be closed on December 24, 2026 from 10:03 AM to 10:05 AM for maintenance. Use the Quincy Street standard door instead.")
    ]
}


DEMO_MESSAGES["hall"] = DEMO_MESSAGES["gate"][:1]

def read_crosswalk(folder):
    source = json.loads((folder / "e06_receipt.json").read_bytes())
    html = folder / Path(source["text"]).with_suffix(".html")
    if not html.exists():
        from harvard_brattle_replay import load_notice
        return load_notice(folder, source), None
    raw = html.read_bytes()
    if sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError("Crosswalk source changed")
    parser = PageText()
    parser.feed(raw.decode("utf-8", errors="replace"))
    text = parser.text()
    [claim] = [c for c in extract(text, source["url"]) if c.target == "crosswalks"
               and c.action == "CLOSE" and c.start and c.end]
    return claim, text[claim.evidence_start:claim.evidence_end]


def make_record(key, url, when, claims):
    return {"id": key, "url": url, "status": "FETCHED", "checked_at": when, "claims": claims}


class GuideReplay:
    def __init__(self, campus, options):
        self.campus = campus
        self.options = {k: v for k, v in options.items() if k in (
            "crosswalk_network", "jfk_network", "yard_connector", "jfk_detour", "jfk_eliot_crossing")}
        self.lock = Lock()
        self.frame = lru_cache(maxsize=5)(self._prepare)

    def _prepare(self, case, frame):
        if not self.campus or "crosswalk_network" not in self.options:
            raise ValueError("Missing reviewed geometry")
        app = LiveNavigation(campus_sources=self.campus, **self.options)
        policy = app.yard_policy
        records, notices = [], []
        if case == "brattle":
            claim, excerpt = read_crosswalk(self.options["crosswalk_network"].parent)
            when = (claim.start - timedelta(minutes=10), claim.start + timedelta(minutes=2),
                    claim.end + timedelta(minutes=1))[frame]
            day = when.date()
            policy = replace(policy, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                             public_from=day, public_through=day, observed=day,
                             data={**policy.data, "status_basis": "Controlled replay access"})
            records.append(make_record("E06", claim.source, when, [claim]))
            notices.append({"text": excerpt, "url": claim.source, "kind": "archived"})
        else:
            when = START + timedelta(minutes=TIMES[case][frame])
            day = when.date()
            policy = replace(policy, observed=day)
            for i, (url, text) in enumerate(DEMO_MESSAGES.get(case, [])):
                if frame == 0 or (case == "gate" and i == 1 and frame < 3):
                    continue
                claims = tuple(locally_applicable_claims(text, url, when))
                if not claims:
                    raise ValueError("No supported restriction in replay")
                records.append(make_record(f"guide-trial-{i}", url, when, claims))
                notices.append({"text": text, "kind": "controlled"})
        # The clock, ID assumptions and calendar below are local to this frame.
        app.yard_review.load = lambda: policy
        close = 23 if case == "brattle" else 12
        hours = {name: [(at(day, time(6)), at(day, time(close)))] for name in ("widener","lamont","houghton")}
        records.append(dict(make_record("D01", HOURS, when, []), calendar=(day, hours)))
        app.accept_refresh(tuple(records))
        return app, when, notices

    def solve(self, body):
        case, frame = body["case"], body["frame"]
        if case not in (*TIMES, "brattle") or type(frame) is not int or frame < 0:
            raise ValueError("Invalid replay")
        query = body["query"]
        allowed = HALLS if case=="hall" else (("widener" if case in ("gate", "brattle") else case),)
        if query["building"] not in allowed:
            raise ValueError("Destination mismatch")
        with self.lock:
            app, when, notices = self.frame(case, frame)
            start = perf_counter()
            result = app.plan(query, now=when)
            result["planning_ms"] = round((perf_counter() - start) * 1000, 2)
            result["replay"] = {"at": when.isoformat(), "case": case, "notices": notices,
                                "controlled_access": True}
            return result


def inspect_entrance(data, calculate, library, massgis, graph):
    building, method = data["building"], data["method"]
    if method not in ("saved", "live", "explore", "sample", "manual"):
        raise ValueError("Unknown detection method")
    if building in HALLS:
        from harvard_hall_vision import inspect_hall
        return inspect_hall(graph, building, method, data.get("box"))
    if building == "lamont":
        source = {"saved": "replay", "live": "live25", "explore": "live10"}[method]
        result = library.plan({"start": "W", "source": source, "dest": "junction", "user": "permit_stairs"})
        info = library.binding
        comparison = {"front": result["front"]["xy"], "back": [], "direct": []}
        if result.get("target"):
            for name in ("back", "direct"):
                leg = result[name]
                if leg["status"] == "BOUND" and leg["arcs"]:
                    comparison[name] = [leg["arcs"][0]["xy"][0], *[e["xy"][1] for e in leg["arcs"]]]
            comparison.update(total=result["back"].get("total"), direct_m=result["direct"].get("length"))
    else:
        scene = {"widener":"U5", "houghton":"U4"}[building]
        info = massgis[scene]
        source = {"saved":"yolo_final", "live":"live_final", "sample":"manual_example", "manual":"manual"}[method]
        payload = json.dumps({"image_id": info["image_id"], "image_sha256": info["png_sha256"],
                              "box": data.get("box")}).encode()
        result = calculate(dict(scene=scene, source=source, view="C1", start="north", user="permit_stairs"), payload)
        comparison = {k:result[k] for k in ("front","back","direct","direct_m")}
        comparison["total"] = result["metrics"].get("graph_total_m")
    target = result.get("target")
    # Accept only the exact, independently registered entrance and building.
    matched = next((n for n in (WIDENER_MAIN, 8723387678, 11038367331)
                    if target and n in graph.vertices and tuple(target) == tuple(graph.positions[n])), None)
    boxes = [{"box":r["raw"]["values"], "confidence":r["raw"]["confidence"]} for r in result["rows"]]
    return {"boxes":boxes, "method":method, "target":target, "matched":matched,
            "preferred": matched if building == "widener" and matched == WIDENER_MAIN else None,
            "comparison":comparison, "binding":info["image_id"]}
