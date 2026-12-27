"""Check the advisory interpretation and its isolation from campus route state."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from harvard_eliot_advisory import MAP_FEATURES, advisory_view, parse_advisory
from harvard_live import LiveNavigation
from harvard_notices import NY


CHECKED = datetime(2026, 12, 26, 0, 8, tzinfo=NY)
PAGE = """
<h2>Look-ahead: December 19, 2026 - Spring 2027</h2>
<p>Construction is paused until spring.</p>
<h3>Travel impacts</h3>
<p>The north sidewalk and Cambridge-side pedestrian tunnel will remain closed until May 2027
in support of the Department of Conservation and Recreation’s (DCR) Memorial Drive Greenway Improvements.</p>
<h3>Operations</h3><p>Only boats can use the Boston arch.</p>
""".encode()


class EliotAdvisoryTests(unittest.TestCase):
    def test_cambridge_tunnel_candidate_follows_the_west_landing(self):
        north, south, tunnel = MAP_FEATURES
        self.assertEqual(tunnel["way"], 843894519)
        self.assertEqual(len(tunnel["lonlat"]), 3)
        for line in (north, south):
            west, east = sorted(point[0] for point in line["lonlat"])
            self.assertTrue(all(abs(lon - west) < abs(lon - east) for lon, _ in tunnel["lonlat"]))

    def test_month_level_estimate_never_turns_into_reopening(self):
        row = {"status": "PARSED", "checked_at": CHECKED, **parse_advisory(PAGE)}
        view = advisory_view(row, row, CHECKED, 630)
        self.assertEqual(view["status"], "PUBLISHED_CLOSURE")
        self.assertEqual(view["end_month"], "2027-05")
        self.assertNotIn("end_at", view)
        later = datetime(2027, 5, 1, 6, 0, tzinfo=NY)
        fresh = {**row, "checked_at": later}
        self.assertEqual(advisory_view(fresh, fresh, later, 630)["status"], "TIMING_UNCERTAIN")
        self.assertEqual(advisory_view(row, row, later, 630)["status"], "STALE")
        failed = {"status": "UNAVAILABLE", "checked_at": later}
        offline = advisory_view(failed, row, later, 630)
        self.assertEqual(offline["status"], "UNAVAILABLE")
        self.assertEqual(offline["last_verified_at"], CHECKED.isoformat())

    def test_unknown_version_or_wrong_facilities_require_review(self):
        conflicting = PAGE.replace(b"<h3>Operations", b"<p>Correction: both facilities reopened today.</p><h3>Operations")
        for page in (PAGE + PAGE, PAGE.replace(b"north sidewalk", b"south sidewalk"),
                     PAGE.replace(b"will remain closed", b"may be open"), conflicting):
            with self.assertRaises(ValueError):
                parse_advisory(page)

    def test_regional_update_does_not_change_campus_masks_or_route_revision(self):
        navigation = LiveNavigation()
        before_state, before = navigation.snapshot(CHECKED)
        row = {"status": "PARSED", "checked_at": CHECKED, **parse_advisory(PAGE)}
        with patch("harvard_live.fetch_advisory", return_value=row):
            navigation.refresh_regional_advisory()
        after_state, after = navigation.snapshot(CHECKED)
        self.assertEqual(before_state.closed_arcs, after_state.closed_arcs)
        for key in ("revision", "events", "restriction_lines", "pending_gates"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(after["regional_advisory"]["status"], "PUBLISHED_CLOSURE")


if __name__ == "__main__":
    unittest.main()
