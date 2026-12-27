"""Compose independently reviewed walking restrictions on a fixed graph."""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ScopedFootwayMask:
    claim_id: str
    graph_version: str
    start: datetime
    end: datetime
    affected_arcs: frozenset[int]
    exceptions: frozenset[int] = frozenset()

    def __post_init__(self):
        if (not self.claim_id or not self.graph_version or self.start.utcoffset() is None or self.end.utcoffset() is None
                or self.end <= self.start or not self.affected_arcs or not self.exceptions <= self.affected_arcs):
            raise ValueError("A scoped mask needs a claim, graph, finite reviewed interval and bounded exceptions")


def compose_footway_masks(graph, masks, now, *, other_closed=frozenset()):
    """Return the union of active masks after each claim's own exceptions."""
    if now.utcoffset() is None:
        raise ValueError("Use a timezone-aware routing time")
    blocks = set(other_closed)
    known = set()
    for mask in masks:
        if mask.claim_id in known or mask.graph_version != graph.version:
            raise ValueError("Masks need unique claim IDs and must match the routing graph")
        known.add(mask.claim_id)
        if any(edge < 0 or edge >= len(graph.arcs) for edge in mask.affected_arcs):
            raise ValueError("A mask references an unknown graph edge")
        if mask.start <= now < mask.end:
            blocks.update(mask.affected_arcs - mask.exceptions)
    return frozenset(blocks)
