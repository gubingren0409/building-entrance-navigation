from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from harvard_scoped_footway_masks import ScopedFootwayMask, compose_footway_masks


class ScopedFootwayMaskTest(TestCase):
    def setUp(self):
        self.time = datetime(2026, 11, 20, tzinfo=timezone.utc)
        self.end = self.time + timedelta(hours=2)
        self.graph = SimpleNamespace(version="test-graph", arcs=[None] * 4)
        self.area = ScopedFootwayMask("area", self.graph.version, self.time, self.end,
                                      frozenset({0, 1}), frozenset({1}))

    def test_exception_does_not_release_other_closure_or_profile_exclusions(self):
        other = ScopedFootwayMask("second", self.graph.version, self.time, self.end, frozenset({1, 2}))
        self.assertEqual(compose_footway_masks(self.graph, [self.area], self.time), {0})
        for order in ([self.area, other], [other, self.area]):
            self.assertEqual(compose_footway_masks(self.graph, order, self.time, other_closed={3}), {0, 1, 2, 3})
        self.assertEqual(compose_footway_masks(self.graph, [self.area], self.time, other_closed={1}), {0, 1})

    def test_completed_claim_ends_without_removing_another_active_mask(self):
        other = ScopedFootwayMask("second", self.graph.version, self.end, self.end + timedelta(hours=1), frozenset({0}))
        self.assertEqual(compose_footway_masks(self.graph, [self.area], self.end), set())
        self.assertEqual(compose_footway_masks(self.graph, [self.area, other], self.end), {0})

    def test_unreviewed_edges_and_wrong_graph_raise(self):
        with self.assertRaises(ValueError):
            replace(self.area, exceptions=frozenset({3}))
        with self.assertRaises(ValueError):
            compose_footway_masks(self.graph, [replace(self.area, graph_version="different")], self.time)
        with self.assertRaises(ValueError):
            compose_footway_masks(self.graph, [replace(self.area, affected_arcs=frozenset({1, 4}))], self.time)
