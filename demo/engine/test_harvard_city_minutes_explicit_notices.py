"""Physical closure and unheaded road claims require grounded subject and scope."""
from datetime import date
import unittest

from harvard_city_minutes_explicit_notices import contiguous_notes, offline_claim, unheaded_claim


class ExplicitMinutesTests(unittest.TestCase):
    def test_sidewalk_offline_keeps_parking_and_date_separate(self):
        claim = offline_claim("Starting June 16, the sidewalk and parking spots in front of 1341 Mass Ave will be offline.",
                              [], "1341 Mass Ave", date(2025, 6, 9))
        self.assertEqual(claim["modes"], ["foot"])
        self.assertEqual(claim["road"], "Mass Ave")
        self.assertEqual(claim["coaffected_facilities"], ["parking spots"])
        self.assertEqual(claim["schedule"], {"kind": "start_day", "start_day": "2025-06-16", "end_day": None, "hours": None})
        self.assertTrue(claim["review_required"])
        self.assertIsNone(claim["activation"])

    def test_open_sidewalk_and_offline_nonwalking_objects_do_not_combine(self):
        for quote in ("The parking garage will be offline.", "The sidewalk map will be offline.",
                      "The sidewalk on Mass Ave will remain open and parking spaces will be offline.",
                      "The sidewalk on Mass Ave will not be offline.",
                      "The sidewalk on Mass Ave will be offline, but it will remain open to foot traffic."):
            with self.subTest(quote=quote):
                self.assertIsNone(offline_claim(quote, [], "Site", date(2025, 6, 9)))

    def test_unheaded_road_closure_keeps_segment_and_explicit_days(self):
        claim = unheaded_claim("A crane will be positioned on Ash Street which will require a road closure "
                              "from Ash St Place to Brattle St on Wednesday August 19 and Thursday August 20.",
                              [], date(2026, 8, 17))
        self.assertIsNone(claim["project"])
        self.assertEqual(claim["road"], "Ash Street")
        self.assertEqual(claim["modes"], ["unknown"])
        self.assertEqual(claim["location_qualifier"], "from Ash St Place to Brattle St")
        self.assertEqual(claim["schedule"]["dates"], ["2026-08-19", "2026-08-20"])
        self.assertFalse(claim["clears_previous_restrictions"])

    def test_unheaded_note_without_actual_closure_requirement_stays_advisory(self):
        for quote in ("No public ROW work scheduled.", "A road closure on Oxford Street is not required.",
                      "Parking will be restricted on Oxford Street.", "A crane will be positioned on Ash Street.",
                      "A permit request for a crane will require a road closure on Ash Street."):
            with self.subTest(quote=quote):
                self.assertIsNone(unheaded_claim(quote, [], date(2026, 8, 17)))

    def test_lines_do_not_merge_across_page_breaks_or_separate_notes(self):
        lines = [{"kind": "unassigned_institution_note", "page": page, "bounds": [100, height, 200, height+13],
                  "text": text} for page, height, text in ((1, 150, "A road closure"), (1, 166, "on Ash Street"),
                                                         (1, 182, "General work is continuing."), (2, 198, "in the fall."))]
        self.assertEqual([len(group) for group in contiguous_notes(lines)], [2, 1, 1])
