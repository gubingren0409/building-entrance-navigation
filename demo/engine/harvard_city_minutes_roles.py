"""Bind affected ways separately from destinations in Cambridge review candidates."""
import re

from harvard_city_minutes_linkage import contexts_from
from harvard_city_minutes_modern import MODE_WORDS
from harvard_city_minutes_trial import ROAD


ACTOR = "(?:motor\\s+vehicle\\s+traffic|" + "|".join(MODE_WORDS.values()) + ")"
DIVERT_PREDICATE = re.compile(
    rf"^(?:(?:and|but|while)\s+)?(?:the\s+)?(?P<actors>{ACTOR}(?:\s+(?:and|or)\s+{ACTOR})*)\s+"
    r"(?:(?:will\s+be|are|is|were|was|must\s+be)\s+)?(?:being\s+)?"
    r"(?:detoured|diverted|rerouted|directed)\s+(?P<roles>\S.*)$", re.I,
)
DESTINATION = re.compile(r"\b(?:by\s+way\s+of|via|onto|down|along|to\s+use|to)\s+", re.I)
OPEN_FACILITIES = re.compile(
    r"\s*(?:,\s*)?(?:and|while|but)\s+(?:"
    r"(?:both\s+sidewalks|(?:the\s+)?sidewalks\s+on\s+both\s+sides)\s+"
    r"(?:(?:will\s+|shall\s+)?(?:remain|stay)\s+open|(?:are|will\s+be)\s+kept\s+open)"
    r"|(?:the\s+)?sidewalks\s+(?:will\s+)?(?:remain|stay)\s+open\s+on\s+both\s+sides"
    r"|pedestrian\s+access\s+(?:is|will\s+be)\s+maintained\s+on\s+both\s+sidewalks)\s*[.!?]?\s*$", re.I,
)
CONFLICT = re.compile(
    r"\b(?:except|unless|until|if|only|one\s+side|at\s+least|temporar\w*|closed|blocked|restricted)\b", re.I,
)
ROAD_REFERENCE = re.compile(
    r"^(?:(?:the|this)\s+)?(?:road|roadway|street)\s+(?:(?:will\s+be|is|was|has\s+been)\s+)?"
    r"(?:(?:occasionally|intermittently|temporarily)\s+)?(?:closed|blocked)\b", re.I,
)
DELIVERY_ACCESS = re.compile(
    r"\b(?:deliveries|construction\s+vehicles)\s+(?:(?:can|will(?:\s+be\s+able\s+to)?)\s+)?access\s+", re.I,
)
SUFFIXES = {"street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "court": "ct",
            "place": "pl", "lane": "ln", "boulevard": "blvd"}


def street_key(name):
    words = name.casefold().rstrip(".").split()
    return (*words[:-1], SUFFIXES.get(words[-1], words[-1]))


def named_way(phrase):
    text = phrase.strip().rstrip(".")
    return text if ROAD.fullmatch(text) else None


def bind_diversion(claim):
    match = DIVERT_PREDICATE.fullmatch(claim["quote"].strip())
    if not match:
        return claim
    roles = match["roles"]
    remains_open = OPEN_FACILITIES.search(roles)
    route_text = roles[:remains_open.start()] if remains_open else roles
    separator = DESTINATION.search(route_text)
    if not separator:
        return claim
    destination = named_way(route_text[separator.end():])
    if not destination:
        return claim

    origin_text = route_text[:separator.start()].strip()
    explicitly_affected = named_way(origin_text[5:]) if origin_text.lower().startswith("from ") else None
    if origin_text and not explicitly_affected:
        return claim
    if explicitly_affected and street_key(explicitly_affected) == street_key(destination):
        return claim
    if explicitly_affected and claim.get("facility_link") and claim.get("road"):
        if street_key(explicitly_affected) != street_key(claim["road"]):
            return claim

    changed = {**claim, "detour_destination": destination}
    if explicitly_affected:
        changed["road"] = explicitly_affected
    elif claim.get("road") and not claim.get("facility_link") and street_key(claim["road"]) == street_key(destination):
        changed["road"] = None

    actors = [mode for mode, words in MODE_WORDS.items() if re.search(rf"\b{words}\b", match["actors"], re.I)]
    if (remains_open and actors == ["motor_vehicle"] and "foot" in claim["modes"]
            and not CONFLICT.search(claim["quote"])):
        changed.update(modes=actors, scope="road", protected_sidewalk_quote=remains_open[0].strip(" ,"))
    if changed == claim:
        return claim
    return {**changed, "road_role_evidence": {"detour": route_text.strip(), "affected_road": explicitly_affected}}


def bind_referenced_road(claim, previous):
    if claim.get("road") or not previous or not ROAD_REFERENCE.match(claim["quote"]):
        return claim
    title_ways = list(ROAD.finditer(claim["project"]))
    access = DELIVERY_ACCESS.search(previous)
    if len(title_ways) != 1 or not access:
        return claim
    rest = previous[access.end():]
    approach = re.search(r"\s+(?:by\s+way\s+of|via|from|through)\s+", rest, re.I)
    if not approach:
        return claim
    affected = named_way(rest[:approach.start()])
    if not affected or street_key(title_ways[0][0].strip()) != street_key(affected):
        return claim
    return {**claim, "road": affected, "road_role_evidence": {"access": previous, "project": claim["project"]}}


def bind_travel_roles(claims, rows):
    prior = contexts_from(rows)
    result = []
    for claim in claims:
        if claim["action"] == "DIVERT":
            claim = bind_diversion(claim)
        elif claim["action"] == "CLOSE" and claim["scope"] == "road":
            claim = bind_referenced_road(claim, prior.get((claim["project"], claim["quote"])))
        result.append(claim)
    return result
