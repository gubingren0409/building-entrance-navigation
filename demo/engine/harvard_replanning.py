"""Exact within a fixed geometry and nonnegative walking-cost overlay."""
from dataclasses import dataclass
from collections import defaultdict
from heapq import heappop, heappush
import math

from harvard_graph import PathResult


@dataclass(frozen=True)
class Query:
    start: object
    goals: frozenset
    preferred: int | None = None
    step_free: bool = False
    profile: str = "unknown"


@dataclass(frozen=True)
class Overlay:
    closed: frozenset = frozenset()
    penalties: tuple = ()

    def __post_init__(self):
        if any(type(edge) is not int or not math.isfinite(value) or value < 0
               for edge, value in self.penalties):
            raise ValueError("Penalties must be finite and nonnegative")
        if len({edge for edge, _ in self.penalties}) != len(self.penalties):
            raise ValueError("Duplicate penalty")


class Replanner:
    def __init__(self, graph, *, astar=False, joint=False, reuse=False, reverse_potential=False,
                 moving_suffix=False):
        self.graph = graph
        self.astar = astar
        self.joint = joint
        self.reuse = reuse
        self.moving_suffix = moving_suffix
        self.reuse_kind = None
        self.last = None
        self.expanded = 0
        self.reverse_potential = reverse_potential
        self.potential_key = None
        self.potential = None
        self.incoming = defaultdict(list)
        if reverse_potential:
            for arc in graph.arcs:
                self.incoming[arc.end].append(arc)

    def lower_bounds(self, goals):
        """Exact distances on the static lower-bound graph, computed once per goal set."""
        goals = frozenset(goals) & self.graph.vertices
        if self.potential_key == goals:
            return self.potential
        distances = {node: 0.0 for node in goals}
        queue = [(0.0, node) for node in sorted(goals)]
        while queue:
            cost, node = heappop(queue)
            if distances[node] != cost:
                continue
            for arc in self.incoming[node]:
                new = cost + arc.meters
                if new < distances.get(arc.start, math.inf):
                    distances[arc.start] = new
                    heappush(queue, (new, arc.start))
        self.potential_key, self.potential = goals, distances
        return distances

    def _search(self, query, overlay, goals, penalties):
        stats = [0]
        potential = self.lower_bounds(goals) if self.reverse_potential else None
        path = self.graph.search(query.start, goals, overlay.closed, query.step_free, self.astar,
                                 penalties, stats=stats, potential=potential)
        self.expanded += stats[0]
        return path

    def _solve(self, query, overlay, penalties):
        goals = query.goals
        if query.preferred in goals:
            path = self._search(query, overlay, {query.preferred}, penalties)
            if path is not None:
                return path
            goals -= {query.preferred}
        if self.joint:
            return self._search(query, overlay, goals, penalties)
        best = None
        for goal in sorted(goals):
            path = self._search(query, overlay, {goal}, penalties)
            if path is not None and (best is None or path.meters < best.meters):
                best = path
        return best

    def route(self, query, overlay):
        self.expanded = 0
        self.reuse_kind = None
        penalties = dict(overlay.penalties)
        if self.reuse and self.last is not None:
            previous_query, previous_overlay, previous_path = self.last
            if query == previous_query and self._can_reuse(previous_overlay, overlay, previous_path, penalties):
                self.last = query, overlay, previous_path
                self.reuse_kind = "same_origin"
                return previous_path, True
            if self.moving_suffix:
                suffix = self._moving_suffix(previous_query, previous_overlay, previous_path, query, overlay)
                if suffix is not None:
                    self.last = query, overlay, suffix
                    self.reuse_kind = "certified_suffix"
                    return suffix, True
        path = self._solve(query, overlay, penalties)
        self.last = query, overlay, path
        return path, False

    def _moving_suffix(self, previous, old_overlay, path, query, overlay):
        # One fixed goal and the same traveler constraints preserve the optimization objective.
        if (path is None or len(query.goals) != 1 or query.goals != previous.goals
                or query.preferred != previous.preferred or query.step_free != previous.step_free
                or query.profile != previous.profile or old_overlay.penalties or overlay.penalties
                or not old_overlay.closed <= overlay.closed):
            return None
        candidate = self._suffix_at(previous.start, path.edges, query, overlay.closed)
        if candidate is None:
            return None
        partial_m, edges = candidate
        # A new ban on the discarded prefix cannot invalidate a suffix from a newly bound origin.
        if overlay.closed.intersection(edges):
            return None
        full_edges = edges if partial_m is None else edges[1:]
        meters = math.fsum([partial_m or 0.0, *(self.graph.arcs[edge].meters for edge in full_edges)])
        return PathResult(path.door, meters, edges, 0)

    def _suffix_at(self, old_start, edges, query, closed):
        new_start = query.start
        if new_start.node is not None:
            if old_start.node == new_start.node:
                return None, edges
            for index, edge in enumerate(edges):
                if self.graph.arcs[edge].end == new_start.node:
                    return None, edges[index + 1:]
            return None

        legal_seeds = [(edge, meters) for _, meters, edge in new_start.seeds
                       if self.graph.can_use(edge, closed, query.step_free)]
        if len(legal_seeds) != 1:
            return None
        forward, remaining = legal_seeds[0]
        for index, edge in enumerate(edges):
            if edge != forward:
                continue
            if index == 0 and old_start.node is None:
                # The old first arc began mid-segment. Retain only the part it actually traversed.
                old_distance = next(meters for _, meters, seed in old_start.seeds if seed == edge)
                if remaining > old_distance:
                    return None
            return remaining, edges[index:]
        return None

    @staticmethod
    def _can_reuse(previous, current, path, penalties):
        if previous == current:
            return True
        if not previous.closed <= current.closed:
            return False
        old = dict(previous.penalties)
        if any(penalties.get(edge, 0.0) < cost for edge, cost in old.items()):
            return False
        if path is None:
            return True
        return all(edge not in current.closed and penalties.get(edge, 0.0) == old.get(edge, 0.0)
                   for edge in path.edges)
