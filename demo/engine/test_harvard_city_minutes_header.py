from datetime import date
import unittest

from harvard_city_minutes_header import verified_published_date


class ConstructionHeadingTests(unittest.TestCase):
    day = date(2026, 5, 11)

    def test_standalone_date_needs_the_indexed_date(self):
        header = "DATE: May 11, 2026\nCITY PROJECTS\nNext scheduled work: May 18, 2026"
        self.assertIsNone(verified_published_date(header))
        self.assertEqual(verified_published_date(header, expected=self.day), self.day)
        self.assertIsNone(verified_published_date(header, expected=date(2026, 5, 12)))

    def test_inline_heading_is_a_separate_optional_format(self):
        header = "CONSTRUCTION MEETING DATE: May 11, 2026\nCITY PROJECTS"
        self.assertIsNone(verified_published_date(header, expected=self.day))
        self.assertEqual(verified_published_date(header, inline=True), self.day)
        self.assertIsNone(verified_published_date(header, inline=True, expected=date(2026, 5, 12)))

    def test_different_body_and_conflicting_dates_cannot_authorize_admission(self):
        for header in ("CITY PROJECTS\nDATE: May 11, 2026",
                       "NEXT CONSTRUCTION MEETING DATE: May 11, 2026",
                       "DATE: May 11, 2026\nDATE: May 12, 2026\nCITY PROJECTS",
                       "DATE: April 31, 2026\nCITY PROJECTS"):
            with self.subTest(header=header):
                self.assertIsNone(verified_published_date(header, inline=True, expected=self.day))

    def test_existing_minutes_title_is_preserved(self):
        header = "CONSTRUCTION MEETING MINUTES (WINTER UPDATE)\nDATE: May 11, 2026\nCITY PROJECTS"
        self.assertEqual(verified_published_date(header), self.day)
