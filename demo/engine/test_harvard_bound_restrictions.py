"""Regression checks for local ownership before adding spatial or permission fields."""
from unittest import TestCase

from harvard_bound_restrictions import compile_bound_restriction
from harvard_calendar_context import enriched_packet


def frame(**overrides):
    return {"event_line": 1, "site_line": 1, "event_quote": "will be closed", "site": "Sample Road", "action": "CLOSE",
            "scope": "road_segment", "mode": [], "mode_line": 1, "mode_quote": "", "side": "", "direction": "",
            "bounds": [], "bounds_line": 1, "phase": "announced", "venue_scope_detail": False,
            "permission": "", "permission_quote": "", "approximate": False, "relative_precision": "",
            "start_date": "", "end_date": "", "start_clock": "", "end_clock": "",
            "end_relation": "explicit", **overrides}


class BoundRestrictionTest(TestCase):
    def apply(self, text, row, *other_rows):
        item = {"text": text, "url": "https://www.cambridgema.gov/", "published_on": None}
        lines, legacy, broad, supported, *_ = enriched_packet(item)
        output, error = compile_bound_restriction(item, lines, legacy, broad, supported, row, [row, *other_rows],
                                                 ranges=True, exceptions=True)
        self.assertIsNone(error)
        self.assertFalse(output["usable_as_live_update"])
        self.assertIsNone(output["start"])
        self.assertIsNone(output["end"])
        return output

    def test_post_predicate_shared_street_suffix(self):
        output = self.apply("Sample Road will be closed to traffic between Abel and Baird Streets.",
                            frame(bounds=["Abel Street", "Baird Street"]))
        self.assertEqual(output["segment"], ["Abel", "Baird Streets"])
        self.assertEqual(output["mode"], [])

    def test_detour_or_third_street_does_not_supply_bounds(self):
        row = frame(bounds=["Abel Street", "Baird Street"])
        for detail in (". Use Detour Road between Abel and Baird Streets.",
                       " between Abel and Baird Streets and Cain Street.",
                       " … use temporary detour between Abel and Baird Streets."):
            with self.subTest(detail=detail):
                output = self.apply("Sample Road will be closed" + detail, row)
                self.assertEqual(output["segment"], [])

    def test_abutter_exception_does_not_turn_all_into_a_mode(self):
        output = self.apply("Sample Road will be closed to all except abutters between Abel Street and Baird Road.",
                            frame(bounds=["Abel Street", "Baird Road"]))
        self.assertEqual(output["permission"], "abutters")
        self.assertEqual(output["mode"], [])
        self.assertEqual(output["bound_evidence"]["permission"]["kind"], "except")

    def test_clipping_or_notification_is_not_enough(self):
        for detail in (" to traffic, […] however access will be maintained for abutters.",
                       " to traffic, but notices will be mailed to abutters.",
                       " to all except abutters from the northern district.",
                       " to all except abutters or contractors."):
            with self.subTest(detail=detail):
                output = self.apply("Sample Road will be closed" + detail, frame())
                self.assertIsNone(output["permission"])

    def test_explicit_maintenance_without_clipping(self):
        output = self.apply("Sample Road will be closed to traffic, however access will be maintained for abutters.", frame())
        self.assertEqual(output["bound_evidence"]["permission"]["kind"], "access_preserved")

    def test_adjacent_road_anaphor_requires_a_matching_road_frame(self):
        statement = "Sample Road will be closed to traffic.\nThe street and parking lots on Sample will be open to abutters only."
        sibling = frame(action="LIMIT_ENTRY", event_line=2, event_quote="open to abutters only")
        output = self.apply(statement, frame(), sibling)
        self.assertEqual(output["bound_evidence"]["permission"]["kind"], "only")
        output = self.apply(statement, frame(), {**sibling, "scope": "parking"})
        self.assertIsNone(output["permission"])

    def test_second_time_window_is_not_backward_attached(self):
        statement = "Sample Road will be closed to traffic.\nThe street will be open to abutters only after 5 p.m."
        sibling = frame(action="LIMIT_ENTRY", event_line=2, event_quote="open to abutters only")
        output = self.apply(statement, frame(), sibling)
        self.assertIsNone(output["permission"])
