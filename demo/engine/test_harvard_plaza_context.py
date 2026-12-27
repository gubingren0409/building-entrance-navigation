from datetime import date, datetime, timedelta
from unittest import TestCase

from harvard_live import KIOSK_PROJECT_URL, LiveNavigation
from harvard_notices import NY
from harvard_project_feed import current_plaza_schedule


NARRATIVE = """December 2026:
Week of December 21 (no work December 24 or December 25): Dewatering, prep for paver base slab
Week of December 28 (no work January 1): Dewatering, prep for paver base slab
Construction Notice: Temporary Sidewalk Closure
Week of December 28: Waterproofing
December 2025:
Week of December 22: Waterproofing"""


class PlazaContextTests(TestCase):
    def test_week_uses_section_year_even_across_new_year(self):
        self.assertEqual(current_plaza_schedule(NARRATIVE, date(2026, 12, 26)),
                         {"week_of": "2026-12-21", "activities": ["Dewatering", "Pavement base work"]})
        self.assertEqual(current_plaza_schedule(NARRATIVE, date(2027, 1, 2))["week_of"], "2026-12-28")
        self.assertIsNone(current_plaza_schedule(NARRATIVE, date(2027, 1, 4)))

    def test_conflicting_or_canceled_work_does_not_label_a_current_week(self):
        at = date(2026, 12, 26)
        self.assertIsNone(current_plaza_schedule("December 2026:\nWeek of December 21: Dewatering postponed", at))
        self.assertIsNone(current_plaza_schedule("December 2026:\nWeek of December 21: No dewatering or waterproofing planned", at))
        self.assertIsNone(current_plaza_schedule(NARRATIVE + "\nDecember 2026:\nWeek of December 21: Waterproofing", at))

    def test_expired_or_unavailable_schedule_keeps_only_the_map_reference(self):
        app = LiveNavigation()
        now = datetime(2026, 12, 26, 14, 0, tzinfo=NY)
        row = {"url": KIOSK_PROJECT_URL, "status": "FETCHED", "checked_at": now,
               "plaza_work_week": current_plaza_schedule(NARRATIVE, now.date())}
        self.assertEqual(app.plaza_construction(row, now, (now - timedelta(minutes=2)).timestamp())["state"], "WORK_LISTED")
        self.assertEqual(app.plaza_construction(row, now, now.timestamp())["state"], "MAP_REFERENCE")
        self.assertEqual(app.plaza_construction({**row, "status": "UNAVAILABLE"}, now, 0)["state"], "MAP_REFERENCE")
        next_week = datetime(2026, 12, 28, 8, tzinfo=NY)
        fresh_old_week = {**row, "checked_at": next_week}
        self.assertEqual(app.plaza_construction(fresh_old_week, next_week, 0)["state"], "MAP_REFERENCE")
