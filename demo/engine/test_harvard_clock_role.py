"""Small evidence controls for the offline compiler, with no model calls."""
import unittest

from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_clock_role import compile_clock_frame


class ClockOwnership(unittest.TestCase):
    def compile(self, text, line=1, event="sidewalk will be closed", next_morning=False):
        item = {"id": "test", "text": text, "url": "https://www.cambridgema.gov/", "published_on": "2026-04-10"}
        lines, legacy, broad, admitted, _, _ = enriched_packet(item)
        dates = [key for key, row in broad.items() if row["kind"] == "date"]
        clocks = [key for key, row in broad.items() if row["kind"] == "clock"]
        frame = {"event_line": line, "site_line": line, "event_quote": event, "site": "sidewalk", "action": "CLOSE",
                 "scope": "sidewalk", "mode": [], "mode_line": 0, "mode_quote": "", "side": "", "direction": "",
                 "bounds": [], "bounds_line": 0, "phase": "announced", "venue_scope_detail": False,
                 "permission": "", "permission_quote": "", "approximate": False, "relative_precision": "",
                 "start_date": dates[0], "end_date": "", "start_clock": clocks[0], "end_clock": clocks[1],
                 "end_relation": "following_morning" if next_morning else "explicit"}
        args = item, lines, legacy, broad, admitted, frame
        baseline, error = compile_with_calendar_context(*args, "supported")
        self.assertIsNone(error)
        checked, error = compile_clock_frame(*args)
        self.assertIsNone(error)
        self.assertFalse(checked["usable_as_live_update"])
        self.assertEqual(baseline["target"], checked["target"])
        self.assertEqual(baseline["mode"], checked["mode"])
        self.assertEqual(baseline["phase"], checked["phase"])
        return baseline, checked

    def test_work_predicate(self):
        baseline, result = self.compile("On April 16, 2026, the sidewalk will be closed and work will occur 7 AM to 4 PM.")
        self.assertEqual(baseline["start"], "2026-04-16T07:00:00-04:00")
        self.assertEqual(result["start"], "2026-04-16")
        self.assertIsNone(result["end"])
        self.assertEqual(result["precision"], "day")
        self.assertEqual(result["clock_role"]["start_clock"]["reason"], "clock_belongs_to_work")
        self.assertFalse({"start_clock", "end_clock"} & result["anchors"].keys())

    def test_cut_between_clock_and_closure(self):
        _, result = self.compile("On April 16, 2026 the sidewalk will be closed […] 7 AM to 4 PM.")
        self.assertEqual(result["start"], "2026-04-16")
        self.assertIsNone(result["end"])

    def test_legitimate_direct_interval(self):
        baseline, result = self.compile("On April 16, 2026 the sidewalk will be closed from 7 AM to 4 PM for construction.")
        self.assertEqual(result, baseline)
        self.assertEqual(result["end"], "2026-04-16T16:00:00-04:00")

    def test_entire_shift_has_explicit_clock_link(self):
        baseline, result = self.compile("On April 16, 2026 the sidewalk will be closed throughout construction hours 7 AM to 4 PM.")
        self.assertEqual(result, baseline)
        self.assertEqual(result["precision"], "minute")

    def test_intermittent_during_shift_has_no_minute_endpoints(self):
        _, result = self.compile("On April 16, 2026 the sidewalk will be closed intermittently during construction hours 7 AM to 4 PM.")
        self.assertEqual(result["start"], "2026-04-16")
        self.assertIsNone(result["end"])

    def test_work_heading_does_not_own_a_separate_restriction(self):
        _, result = self.compile("On April 16, 2026, sidewalk will be closed\nDaily work hours:\n7 AM to 4 PM")
        self.assertEqual(result["start"], "2026-04-16")
        self.assertIsNone(result["end"])

    def test_work_only_date_is_also_withheld(self):
        _, result = self.compile("The sidewalk will be closed and work will occur on April 16, 2026 from 7 AM to 4 PM.")
        self.assertIsNone(result["start"])
        self.assertIsNone(result["end"])
        self.assertEqual(result["precision"], "unknown")

    def test_legitimate_overnight(self):
        baseline, result = self.compile("On April 16, 2026 the sidewalk will be closed overnight from 10 PM to 5 AM.", next_morning=True)
        self.assertEqual(result, baseline)
        self.assertEqual(result["end"], "2026-04-17T05:00:00-04:00")


if __name__ == "__main__":
    unittest.main()
