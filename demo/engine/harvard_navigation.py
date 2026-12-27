"""Apply source claims and plan to a registered exterior entrance."""
from dataclasses import asdict, dataclass, replace
from threading import Lock
from urllib.parse import urlsplit

from shapely.geometry import Point

from harvard_graph import CambridgeGraph, PROJECT
from harvard_crosswalk_network import brattle_scope
from harvard_library_hours import PublishedHours
from harvard_notices import LAMONT_SHARED_APPROACH, LAMONT_STANDARD_DIRECTIVE, visible_claims
from harvard_replanning import Overlay, Query, Replanner


@dataclass(frozen=True)
class Entrance:
    node: int
    label: str
    building: str
    access: str
    photo_source: str | None = None
    photo_url: str | None = None
    photo_credit: str | None = None
    photo_license: str | None = None
    photo_license_label: str | None = None
    photo_caption: str | None = None
    photo_scope: str | None = None


ENTRANCES = (
    Entrance(11038367331, "Lamont east entrance candidate", "lamont", "unverified"),
    Entrance(8723387678, "Lamont west entrance candidate", "lamont", "unverified"),
    Entrance(8723387673, "Widener main entrance", "widener", "harvard_id",
             "https://commons.wikimedia.org/wiki/File:Widener_Library_front.jpg",
             "/walk/entrance-photo/widener-north-main.jpg",
             "Phoebe Barghouty · Wikimedia Commons", "https://creativecommons.org/licenses/by-sa/3.0/",
             "CC BY-SA 3.0", "Widener’s north entrance and main steps, photographed in 2011.", "entrance"),
    Entrance(389964664, "Widener Mass. Ave. entrance candidate", "widener", "private"),
)
BUILDINGS = {"lamont": 29634503, "widener": 29725638, "houghton": 29633581}
THEATRE = 1006817435
WIDENER_MAIN = 8723387673
WIDENER_DOORS = {"widener:door:main": WIDENER_MAIN, "widener:door:mass_ave": 1727}
LAMONT_AUTOMATIC, LAMONT_STANDARD = 1735, 1146
DOOR_TARGETS = {**WIDENER_DOORS, "lamont:door:automatic": LAMONT_AUTOMATIC, "lamont:door:standard": LAMONT_STANDARD}
OFFICIAL_ENTRANCE_LOCATIONS = {
    "lamont": {
        "label": "Lamont Quincy Street automatic entrance",
        "point": PROJECT.transform(-71.1153413745, 42.3729285648),
        "source": "https://library.harvard.edu/libraries/lamont/accessibility",
        "map_object": LAMONT_AUTOMATIC,
        "connection": "surveyed pathway present; graph alignment pending",
        "photo_source": "https://commons.wikimedia.org/wiki/File:Lamont_Library_-_Harvard_University_(54940853636).jpg",
        "photo_url": "/walk/entrance-photo/lamont-quincy-facade.jpg",
        "photo_credit": "Ajay Suresh · Wikimedia Commons",
        "photo_license": "https://creativecommons.org/licenses/by/4.0/",
        "photo_license_label": "CC BY 4.0",
        "photo_caption": "Quincy Street entrance, photographed in November 2025. The library directs visitors to the ramp for the automatic door.",
        "photo_scope": "facade_reference",
        "photo_detail": {
            "label": "2012 close-up of the Quincy Street entrance",
            "photo_url": "/walk/entrance-photo/lamont-quincy-2012.jpg",
            "photo_source": "https://commons.wikimedia.org/wiki/File:Lamont_Library,_Cambridge_MA.jpg",
            "photo_credit": "John Phelan · Wikimedia Commons",
            "photo_license": "https://creativecommons.org/licenses/by-sa/3.0/",
            "photo_license_label": "CC BY-SA 3.0",
            "photo_caption": "Look for the gold LAMONT lettering above the glass doors. This February 2012 photo shows the entrance group. Check the door signs when you arrive.",
        },
    },
    "houghton": {
        "label": "Houghton main entrance",
        "point": PROJECT.transform(-71.1157903453, 42.3731666196),
        "source": "https://library.harvard.edu/libraries/houghton-library/about/houghton-library-building-accessibility",
        "map_object": 1736,
        "connection": "surveyed pathway present; graph alignment pending",
        "photo_url": "/walk/entrance-photo/houghton-east-main.jpg",
        "photo_source": "https://commons.wikimedia.org/wiki/File:Houghton_Library_-_Harvard_University_(54941110594).jpg",
        "photo_credit": "Ajay Suresh · Wikimedia Commons",
        "photo_license": "https://creativecommons.org/licenses/by/4.0/",
        "photo_license_label": "CC BY 4.0",
        "photo_caption": "Houghton’s east main doorway, photographed in 2025. The front steps are visible; the ramp is mapped separately.",
        "photo_scope": "entrance",
    },
    "widener": {
        "label": "Widener Massachusetts Avenue automatic entrance",
        "point": PROJECT.transform(-71.11660259030182,42.3731108949145),
        "source": "https://library.harvard.edu/libraries/widener/about/accessibility",
        "map_object": 1727,
        "connection": "surveyed exterior approach; confirm the last metres at the door",
        "photo_url": "/walk/entrance-photo/widener-massachusetts-avenue.jpg",
        "photo_source": "https://commons.wikimedia.org/wiki/File:Cambridge_-_USA_-_Harvard_University_-_Harry_Elkins_Widener_Memorial_Library_-_panoramio.jpg",
        "photo_credit": "giggel · Wikimedia Commons",
        "photo_license": "https://creativecommons.org/licenses/by/3.0/",
        "photo_license_label": "CC BY 3.0",
        "photo_caption": "Widener’s Massachusetts Avenue entrance, photographed in 2015.",
        "photo_scope": "entrance",
    },
}
LAMONT_STANDARD_ENTRANCE = {
    **OFFICIAL_ENTRANCE_LOCATIONS["lamont"],
    "label": "Lamont Quincy Street standard door",
    "point": PROJECT.transform(-71.11530753946236, 42.37292276912621),
    "source": "https://map.harvard.edu/",
    "map_object": LAMONT_STANDARD,
    "step_free_unverified": True,
    "connection": "surveyed exterior approach; confirm the last metres at the door",
}


@dataclass(frozen=True)
class State:
    closed_arcs: frozenset = frozenset()
    closed_doors: frozenset = frozenset()
    closed_buildings: frozenset = frozenset()
    uncertain: tuple = ()
    events: tuple = ()
    active_candidate_area: bool = False
    theatre_boundary_applied: bool = False
    library_hours: PublishedHours | None = None
    lamont_standard_directives: tuple = ()
    calendar_only: frozenset = frozenset()

    def for_exterior(self, building):
        """Keep all notice, door, street and gate limits, including any simultaneous building notice."""
        if building not in self.calendar_only:
            return self
        return replace(self, closed_buildings=self.closed_buildings - {building})

    def unresolved_entrance(self, building):
        return any(event.target == building and event.scope == "door" and event.key not in DOOR_TARGETS
                   for event in self.events)


def release_matches(closing, restoration, now):
    return (restoration.key == closing.key and restoration.action == "REOPEN"
            and (restoration.target, restoration.scope, restoration.mode)
            == (closing.target, closing.scope, closing.mode)
            and restoration.permission == closing.permission
            and frozenset(restoration.gates) == frozenset(closing.gates)
            and restoration.active(now) and closing.start is not None
            and restoration.start > closing.start and closing.reason is not None
            and restoration.reason == closing.reason
            and urlsplit(restoration.source).hostname == urlsplit(closing.source).hostname)


class Navigation:
    def __init__(self, graph=None):
        self.graph = graph or CambridgeGraph()
        self.theatre = self.graph.polygon(THEATRE)
        self.theatre_arcs = self.graph.intersecting_arcs(self.theatre)
        self.brattle_arcs = getattr(self.graph, "reviewed_crosswalk_arcs", frozenset())
        self.entrances = {door.node: door for door in ENTRANCES}
        self.optimized = Replanner(self.graph, astar=True, joint=True, reuse=True)
        self.lock = Lock()

    def door_closure_arcs(self, door):
        return self.graph.by_way[942010941] if door == WIDENER_MAIN else frozenset()

    def state(self, claims, now, *, historical_boundary=False, replay=False):
        if now.tzinfo is None:
            raise ValueError("Use a timezone-aware query time")
        arcs, doors, buildings = set(), set(), set()
        notes, active = [], []
        candidate_area = False
        claims = list(visible_claims(claims, now, replay))
        if replay:
            # Early archived detector receipts predate door identities. The
            # historical Widener door case was explicitly the north main door.
            claims = [replace(claim,key="widener:door:main") if claim.key == "widener:door"
                      and claim.reason == "Entrance renovation" else claim for claim in claims]
        for event in claims:
            if event.mode == "motor_vehicle" or event.action not in {"CLOSE", "LIMIT_ENTRY", "EVACUATE"}:
                continue
            lamont_pending = event.start is None and event.target == "lamont" and (
                event.scope == "door" or event.key == LAMONT_SHARED_APPROACH
            )
            if not lamont_pending and not event.active(now):
                continue
            restored = not lamont_pending and any(release_matches(event, c, now) for c in claims)
            if restored:
                continue
            # Event notices with no stated finish cannot imply a perpetual restriction.
            if (event.target == "yard" and event.end is None and event.phase != "stale_pending_release"
                    and event.start.date() != now.astimezone(event.start.tzinfo).date()):
                continue
            active.append(event)
            if event.target == "theatre" and event.mode == "foot":
                candidate_area = True
                if historical_boundary:
                    arcs.update(self.theatre_arcs)
                else:
                    notes.append("Theatre closure perimeter requires confirmation.")
            elif event.key in DOOR_TARGETS:
                door = DOOR_TARGETS[event.key]
                doors.add(door)
                arcs.update(self.door_closure_arcs(door))
            elif event.target in BUILDINGS and event.scope == "building":
                buildings.add(event.target)
            elif self.brattle_arcs and brattle_scope(event.source, event.target, event.scope, event.mode, event.action):
                arcs.update(self.brattle_arcs)
            else:
                notes.append(f"{event.target} access or map scope requires confirmation.")
        lamont_directions = tuple(claim for claim in claims
                                  if claim.action == LAMONT_STANDARD_DIRECTIVE and claim.key == "lamont:door:standard"
                                  and claim.start is not None and claim.end is not None and claim.end > now
                                  and urlsplit(claim.source).scheme == "https"
                                  and urlsplit(claim.source).hostname in {"library.harvard.edu", "www.hupd.harvard.edu"}
                                  and any(close.key == "lamont:door:automatic" and close.action == "CLOSE"
                                          and close.mode != "motor_vehicle" and close.source == claim.source
                                          and close.start == claim.start and close.end == claim.end
                                          and close.observed_at == claim.observed_at for close in claims))
        return State(frozenset(arcs), frozenset(doors), frozenset(buildings), tuple(notes),
                     tuple(active), candidate_area, candidate_area and historical_boundary,
                     lamont_standard_directives=lamont_directions)

    def plan(self, x, y, building, identity, state, *, step_free=False,
             preferred=None, experimental_doors=(), astar=False, optimize=False, bind_start=None):
        if building not in BUILDINGS or identity not in {"visitor", "harvard_id", "unknown"}:
            raise ValueError("Unknown building or identity")
        result = {
            "building": building,
            "graph_version": self.graph.version,
            "events": [encode_claim(event) for event in state.events],
            "uncertain": list(state.uncertain),
            "assumed_entrances": bool(experimental_doors),
        }

        def stop(status, reason):
            return {**result, "status": status, "reason": reason}

        if building in state.closed_buildings:
            return stop("BUILDING_CLOSED", "The notice applies to the whole building.")
        if state.unresolved_entrance(building):
            return stop("ENTRANCE_SCOPE_UNCERTAIN", "The notice does not identify which entrance is affected.")
        if any(event.scope == "yard_entry" for event in state.events):
            return stop("GATE_ACCESS_UNCERTAIN", "Check the active Yard entry restrictions and allowed gates.")
        start = self.graph.bind(x, y) if bind_start is None else bind_start()
        if start is None:
            return stop("UNKNOWN_START", "Select a mapped walking segment near your location.")
        p = Point(start.point)
        if state.active_candidate_area and self.theatre.covers(p):
            return stop("START_IN_RESTRICTED_AREA", "Follow on-site instructions and update your position.")
        result["start"] = start.point
        result["click_gap_m"] = start.gap_m
        all_doors = [e for e in self.entrances.values() if e.building == building]
        if not all_doors:
            if building in OFFICIAL_ENTRANCE_LOCATIONS:
                result["entrance_reference"] = OFFICIAL_ENTRANCE_LOCATIONS[building]
                return stop("UNKNOWN_CONNECTION", "The campus map locates the door. Its walking connection is still being verified.")
            return stop("UNKNOWN_ENTRANCE", "No verified exterior entrance is connected to this graph.")
        allowed = set()
        for door in all_doors:
            if door.node in state.closed_doors or door.node not in self.graph.vertices:
                continue
            if door.access == "harvard_id" and identity == "harvard_id":
                allowed.add(door.node)
            if door.access != "private" and door.node in experimental_doors:
                allowed.add(door.node)
        if not allowed:
            if building in OFFICIAL_ENTRANCE_LOCATIONS:
                result["entrance_reference"] = OFFICIAL_ENTRANCE_LOCATIONS[building]
            return stop("ENTRANCE_UNAVAILABLE", "Entrance connection or access is unverified for this profile.")
        goals = {preferred} if preferred in allowed else set()
        if optimize:
            query = Query(start, frozenset(allowed), preferred, step_free, identity)
            with self.lock:
                path, reused = self.optimized.route(query, Overlay(state.closed_arcs))
                result.update(route_reused=reused, search_expanded=self.optimized.expanded)
        else:
            path = self.graph.search(start, goals, state.closed_arcs, step_free, astar) if goals else None
            if path is None:
                path = self.graph.search(start, allowed - goals, state.closed_arcs, step_free, astar)
        if path is None:
            return stop("NO_LEGAL_ROUTE", "No connected route meets the selected access constraints.")
        if state.active_candidate_area and not state.theatre_boundary_applied and set(path.edges) & self.theatre_arcs:
            return stop("UNVERIFIED_CLOSURE_BOUNDARY", "This route approaches a restriction whose boundary is uncertain.")
        door = self.entrances[path.door]
        return {**result, "status": "ROUTE", "door": asdict(door), "distance_m": path.meters,
                "route": self.graph.geometry(start, path), "arc_ids": path.edges,
                "search_expanded": result.get("search_expanded", path.expanded), "step_free": step_free,
                "arrival_scope": "exterior", "permission_verified_at_site": False,
                "stairs_on_route": sum(self.graph.arcs[i].stairs for i in path.edges)}


def encode_claim(claim):
    row = asdict(claim)
    for key in ("start", "end", "observed_at", "published_at", "rain_date"):
        if row[key] is not None:
            row[key] = row[key].isoformat()
    return row
