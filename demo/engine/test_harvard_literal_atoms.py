"""Small controls for spelling, exceptions, and shared road suffixes."""
import unittest

from harvard_calendar_context import enriched_packet
from harvard_literal_atoms import compile_atoms


class LiteralAtoms(unittest.TestCase):
    def run_frame(self, text, **settings):
        item = {"text": text, "url": "https://www.cambridgema.gov/", "published_on": None}
        line, legacy, broad, supported, *_ = enriched_packet(item)
        frame = {"event_line": 1, "site_line": 1, "event_quote": "will be closed", "site": "Sample Road", "action": "CLOSE",
                 "scope": "road_segment", "mode": [], "mode_line": 1, "mode_quote": "", "side": "", "direction": "",
                 "bounds": [], "bounds_line": 1, "phase": "announced", "venue_scope_detail": False,
                 "permission": "", "permission_quote": "", "approximate": False, "relative_precision": "",
                 "start_date": "", "end_date": "", "start_clock": "", "end_clock": "", "end_relation": "explicit"}
        frame.update(settings)
        result, error = compile_atoms(item, line, legacy, broad, supported, frame)
        self.assertIsNone(error)
        self.assertFalse(result["usable_as_live_update"])
        return result

    def test_vehicular_and_a_separate_foot_continuation(self):
        result = self.run_frame("Sample Road will be closed to vehicular traffic, but foot access remains available.",
                                mode=["motor_vehicle"], mode_quote="vehicular traffic")
        self.assertEqual(result["mode"], ["motor_vehicle"])

    def test_vehicular_traffic_as_a_separate_contrast(self):
        result = self.run_frame("Sample Road will be closed to foot access, but vehicular traffic may continue.",
                                mode=["motor_vehicle"], mode_quote="vehicular traffic")
        self.assertEqual(result["mode"], [])

    def test_positive_abutter_exception(self):
        result = self.run_frame("Sample Road will be closed, but open to abutters.",
                                permission="abutters", permission_quote="open to abutters")
        self.assertEqual(result["permission"], "abutters")

    def test_nearby_abutter_reference_is_not_permission(self):
        result = self.run_frame("Sample Road will be closed, with advance notice to abutters.",
                                permission="abutters", permission_quote="notice to abutters")
        self.assertIsNone(result["permission"])

    def test_two_ends_share_only_the_printed_suffix(self):
        result = self.run_frame("Sample Road between Abel and Baird streets will be closed.",
                                bounds=["Abel Street", "Baird Street"])
        self.assertEqual(result["segment"], ["Abel", "Baird streets"])

    def test_three_name_list_stays_unbound(self):
        result = self.run_frame("Sample Road between Abel and Baird streets and Cain Avenue will be closed.",
                                bounds=["Abel Street", "Baird Street"])
        self.assertFalse(result["segment"])

    def test_alternate_road_does_not_supply_original_bounds(self):
        result = self.run_frame("Sample Road will be closed, use Alternate Road between Abel and Baird streets.",
                                bounds=["Abel Street", "Baird Street"])
        self.assertFalse(result["segment"])
