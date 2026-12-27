"""Keep publication evidence distinct from route admission and releases."""
from datetime import date, datetime, timedelta
import unittest
from unittest.mock import patch

from harvard_live import LiveNavigation
from harvard_notices import NY
from harvard_reviewed_footway import ReviewedClosure
from harvard_scoped_footway_masks import ScopedFootwayMask
from harvard_weekly_minutes_source import (WEEKLY_INDEX, checked_weekly_minutes, last_linked_minutes,
                                          protect_open_sidewalk_diversion)


NOVEMBER = "https://www.cambridgema.gov/-/media/Files/publicworksdepartment/Engineering/Resources/ConstructionMeetingMinutes/2026/minutes11232026.pdf"
REVISED_JUNE = "https://www.cambridgema.gov/-/media/Files/publicworksdepartment/Engineering/Resources/ConstructionMeetingMinutes/2026/minutes060820261.pdf"
INDEX = (f'<a href="{NOVEMBER}">Week of November 23</a>'
         '<a href="https://invalid.example/constructionmeetingminutes/2026/minutes12262026.pdf">elsewhere</a>'
         '<a href="/-/media/files/constructionmeetingminutes/2027/minutes01042027.pdf">future</a>').encode()


class WeeklyMinutesSourceTest(unittest.TestCase):
    def test_only_current_or_past_linked_cambridge_minutes_are_eligible(self):
        self.assertEqual(last_linked_minutes(INDEX, date(2026, 12, 26)), (date(2026, 11, 23), NOVEMBER))

    def test_numeric_revision_needs_its_own_matching_link_label(self):
        index = f'<a href="{REVISED_JUNE}"><span>Week of</span> June 8</a>'.encode()
        self.assertEqual(last_linked_minutes(index, date(2026, 6, 8), numeric_revisions=True),
                         (date(2026, 6, 8), REVISED_JUNE))
        with self.assertRaisesRegex(ValueError, "No verifiably dated"):
            last_linked_minutes(index, date(2026, 6, 7), numeric_revisions=True)
        with self.assertRaisesRegex(ValueError, "No verifiably dated"):
            last_linked_minutes(index, date(2026, 6, 8), numeric_revisions=False)
        for label in ("Week of June 1", "Week of June 8, 2025", "Report"):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "No verifiably dated"):
                last_linked_minutes(f'<a href="{REVISED_JUNE}">{label}</a><p>Week of June 8</p>'.encode(),
                                    date(2026, 6, 8), numeric_revisions=True)

    def test_conflicting_labels_or_multiple_newest_revisions_are_not_selected(self):
        first = f'<a href="{REVISED_JUNE}">Week of June 8</a>'
        conflict = first + f'<a href="{REVISED_JUNE}">Week of June 1</a>'
        with self.assertRaisesRegex(ValueError, "No verifiably dated"):
            last_linked_minutes(conflict.encode(), date(2026, 6, 8), numeric_revisions=True)
        second = first.replace("060820261.pdf", "060820262.pdf")
        ordinary = first.replace("060820261.pdf", "06082026.pdf")
        earlier = first.replace("060820261.pdf", "06012026.pdf").replace("June 8", "June 1")
        for competing in (second, ordinary):
            with self.subTest(competing=competing), self.assertRaisesRegex(ValueError, "Multiple official PDF links"):
                last_linked_minutes((earlier + first + competing).encode(), date(2026, 6, 8), numeric_revisions=True)
        with patch("harvard_weekly_minutes_source.scan") as scanner:
            checked = checked_weekly_minutes(datetime(2026, 6, 8, tzinfo=NY),
                                             fetch=lambda _: (first + second).encode(), numeric_revisions=True)
        self.assertEqual(checked["status"], "REVIEW_REQUIRED")
        scanner.assert_not_called()
        self.assertEqual(last_linked_minutes((first + first).encode(), date(2026, 6, 8), numeric_revisions=True),
                         (date(2026, 6, 8), REVISED_JUNE))

    def test_numeric_revision_does_not_bypass_the_printed_date_check(self):
        index = f'<a href="{REVISED_JUNE}">Week of June 8</a>'.encode()

        def fetch(url):
            self.assertIn(url, {WEEKLY_INDEX, REVISED_JUNE})
            return index if url == WEEKLY_INDEX else b"%PDF-fixture"

        with patch("harvard_weekly_minutes_source.scan", return_value={"meeting_date": "2026-06-01"}) as scanner:
            checked = checked_weekly_minutes(datetime(2026, 6, 8, tzinfo=NY), fetch=fetch, numeric_revisions=True)
        scanner.assert_called_once_with(b"%PDF-fixture", modern=True, expected_meeting=date(2026, 6, 8))
        self.assertEqual(checked["status"], "REVIEW_REQUIRED")
        self.assertTrue(checked["review_required"])
        self.assertIsNone(checked["activation"])
        self.assertFalse(checked["clears_previous_restrictions"])

    def test_printed_date_must_match_linked_report(self):
        def fetch(url):
            return INDEX if url == WEEKLY_INDEX else b"%PDF-fixture"

        with patch("harvard_weekly_minutes_source.scan", return_value={"meeting_date": "2026-11-16"}):
            checked = checked_weekly_minutes(datetime(2026, 12, 26, tzinfo=NY), fetch=fetch)
        self.assertEqual(checked["status"], "REVIEW_REQUIRED")
        self.assertIsNone(checked["activation"])
        self.assertFalse(checked["clears_previous_restrictions"])

    def test_checked_today_does_not_make_an_old_report_current(self):
        def fetch(url):
            return INDEX if url == WEEKLY_INDEX else b"%PDF-fixture"

        minutes = {"meeting_date": "2026-11-23", "claims": [], "rows": [], "advisories": [
            {"kind": "no_public_row_work_reported", "text": "No work in the public ROW"}]}
        with patch("harvard_weekly_minutes_source.scan", return_value=minutes) as scanner:
            checked = checked_weekly_minutes(datetime(2026, 12, 26, tzinfo=NY), fetch=fetch)
        scanner.assert_called_once_with(b"%PDF-fixture", modern=True, expected_meeting=date(2026, 11, 23))
        self.assertEqual(checked["age_days"], 33)
        self.assertTrue(checked["archived"])
        self.assertEqual(len(checked["no_public_row_work"]), 1)
        self.assertFalse(checked["clears_previous_restrictions"])

    def test_advisory_refresh_leaves_an_active_reviewed_mask_in_place(self):
        live = LiveNavigation(reviewed_replay=True, weekly_minutes=True)
        now = datetime(2026, 12, 26, 10, tzinfo=NY)
        mask = ScopedFootwayMask("reviewed-test", live.nav.graph.version, now - timedelta(minutes=5),
                                 now + timedelta(minutes=5), frozenset({0}))
        closure = ReviewedClosure(mask, WEEKLY_INDEX, "Reviewed test restriction", "Fixture closure", now, now,
                                  "historical_replay", "example")
        live.reviewed_footway = (closure,)
        _, before = live.snapshot(now)
        row = {"source": WEEKLY_INDEX, "status": "PARSED", "no_public_row_work": [{"page": 4}],
               "review_required": True, "activation": None, "clears_previous_restrictions": False}
        with patch("harvard_live.checked_weekly_minutes", return_value=row):
            live.refresh_weekly_minutes()
        _, after = live.snapshot(now)
        self.assertEqual(after["weekly_minutes"], row)
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["restriction_lines"], before["restriction_lines"])
        self.assertEqual(after["restriction_lines"][0]["native_arc_ids"], [0])
        self.assertEqual(after["events"], before["events"])

    def test_open_sidewalks_do_not_inherit_a_vehicle_diversion(self):
        original = {"action": "DIVERT", "scope": "sidewalk", "road": "James St", "modes": ["foot", "motor_vehicle"],
                    "quote": "Vehicles will be detoured down James St and the sidewalks on both sides will remain open."}
        updated = protect_open_sidewalk_diversion(original)
        self.assertEqual(updated["modes"], ["motor_vehicle"])
        self.assertEqual(updated["detour_destination"], "James St")
        self.assertIsNone(updated["road"])
        self.assertIsNone(updated["activation"])

    def test_alternative_sidewalk_does_not_remove_an_affected_foot_mode(self):
        original = {"action": "DIVERT", "scope": "sidewalk", "road": "James St", "modes": ["foot", "motor_vehicle"],
                    "quote": "Vehicles will be detoured down James St and the opposite sidewalk will remain open."}
        self.assertEqual(protect_open_sidewalk_diversion(original), original)

    def test_open_sidewalks_do_not_override_a_separate_pedestrian_instruction(self):
        original = {"action": "DIVERT", "scope": "sidewalk", "road": "James St", "modes": ["foot", "motor_vehicle"],
                    "quote": "Vehicles will be detoured down James St and the sidewalks on both sides will remain open "
                             "and pedestrians are directed through the yard."}
        self.assertEqual(protect_open_sidewalk_diversion(original), original)
