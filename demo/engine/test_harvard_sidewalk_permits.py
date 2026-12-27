from datetime import datetime, timedelta
import json
import unittest

from harvard_notices import NY
from harvard_sidewalk_permits import JFK_WORK_DESCRIPTION, RECORD_LIMIT, permit_rows, permit_view


NOW = datetime(2026, 12, 26, 12, tzinfo=NY)
BASE = {"id": "1219790", "start_date": "2026-12-19T00:00:00", "end_date": "2026-12-26T00:00:00",
        "issue_date": "2026-12-18T00:00:00", "full_address": "48 JFK St, Cambridge, MA 02138",
        "latitude": "42.372207", "longitude": "-71.120308", "status": "Active",
        "permit_type": "Sidewalk Obstruction", "obstruction_type": "Daily Closure"}


class SidewalkPermitsTest(unittest.TestCase):
    def parse(self, rows):
        return permit_rows(json.dumps(rows).encode(), NOW.date())

    def test_only_in_date_closure_records_are_advisories(self):
        permits, incomplete = self.parse([BASE, {**BASE, "id": "20", "obstruction_type": "Walk-through Staging"},
                                          {**BASE, "id": "21", "status": "Cancelled"},
                                          {**BASE, "id": "22", "end_date": "2026-12-25T00:00:00"},
                                          {**BASE, "id": "23", "start_date": "2026-12-27T00:00:00"},
                                          {**BASE, "id": "24", "longitude": "-92.12"}])
        self.assertEqual([row["id"] for row in permits], [BASE["id"]])
        self.assertEqual(incomplete, 3)
        self.assertEqual(permits[0]["address"], "48 JFK St")
        self.assertIsNone(permits[0]["lane_recorded"])

    def test_date_only_expiry_and_outage_remove_advisories(self):
        permits, _ = self.parse([BASE])
        record = {"checked_at": NOW, "status": "FETCHED", "permits": permits}
        self.assertEqual(permit_view(record, NOW)["permits"], permits)
        self.assertEqual(permit_view(record, NOW + timedelta(minutes=31))["status"], "STALE")
        midnight = NOW.replace(hour=23, minute=58)
        self.assertEqual(permit_view({**record, "checked_at": midnight}, midnight + timedelta(minutes=3))["permits"], ())
        self.assertEqual(permit_view({**record, "status": "UNAVAILABLE"}, NOW)["permits"], ())

    def test_empty_is_valid_duplicate_and_truncated_pages_are_not(self):
        self.assertEqual(self.parse([]), ((), 0))
        for rows in ({"unexpected": []}, [BASE, BASE], [BASE] * RECORD_LIMIT, [{**BASE, "obstruction_type": []}]):
            with self.subTest(size=len(rows)), self.assertRaises(ValueError):
                self.parse(rows)

    def test_standard_hours_are_local_and_exclude_weekends(self):
        permits, _ = self.parse([{**BASE, "work_standard_hours": "Yes"}])
        for day, hour, expected in ((25, 6, False), (25, 7, True), (25, 18, False), (26, 12, False)):
            clock = NOW.replace(day=day, hour=hour)
            record = {"checked_at": clock, "status": "FETCHED", "permits": permits}
            self.assertEqual(permit_view(record, clock)["permits"][0]["within_standard_hours"], expected)

    def test_only_verified_eliot_house_location_can_set_the_jfk_scope(self):
        source = {**BASE, "id": "1169463", "full_address": "101 Dunster St, Cambridge, MA 02138",
                  "obstruction_type": "Closure", "obstruction_length_ft": "400",
                  "location_description": "JFK St side in between Memorial Drive and Eliot St"}
        actual, _ = self.parse([source])
        self.assertEqual(actual[0]["walkway_scope"], "jfk-eliot-house")
        self.assertFalse(actual[0]["standard_daily_hours"])
        for change in ({"obstruction_length_ft": "40"}, {"location_description": "Memorial Drive, river side"},
                       {"location_description": 12}, {"id": "1169464"}, {"full_address": "12 Palmer St"}):
            with self.subTest(change=change):
                permit, _ = self.parse([{**source, **change}])
                self.assertNotIn("walkway_scope", permit[0])

    def test_jfk_frontage_scope_requires_reviewed_work_details(self):
        source = {**BASE, "obstruction_length_ft": "25", "location_description": JFK_WORK_DESCRIPTION.upper()}
        permits, _ = self.parse([source])
        self.assertEqual(permits[0]["walkway_scope"], "48-jfk")
        self.assertEqual(permits[0]["work_reason"], "Window work by Winthrop Street")
        for change in ({"obstruction_length_ft": "30"}, {"obstruction_type": "Closure"},
                       {"location_description": "Window work on Winthrop Street"}, {"location_description": None},
                       {"sidewalk_travel_lane_maintained": "Yes"}, {"sidewalk_travel_lane_maintained": "Unknown"},
                       {"id": "1219799"}, {"full_address": "50 JFK St"}):
            with self.subTest(change=change):
                permits, _ = self.parse([{**source, **change}])
                self.assertNotIn("walkway_scope", permits[0])
                self.assertNotIn("work_reason", permits[0])
