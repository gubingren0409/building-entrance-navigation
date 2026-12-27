from datetime import date
import unittest
from unittest.mock import patch

from harvard_city_minutes_date_choices import alternatives_claim, scan_alternatives


class DateChoiceTests(unittest.TestCase):
    meeting = date(2026, 4, 27)
    first = "12 Palmer St -concrete pour on either Thursday 4/30 or Friday 5/1."
    closure = "A temporary road closure from 7am – 10am is needed and a pump truck will be on site near Brattle St."

    def test_disjunction_keeps_two_clock_windows_and_distinct_places(self):
        claim = alternatives_claim((self.first, []), (self.closure, []), self.meeting)
        self.assertEqual(claim["site_reference"], "12 Palmer St")
        self.assertEqual(claim["equipment_position"], "Brattle St")
        self.assertIsNone(claim["road"])
        self.assertEqual(claim["modes"], ["unknown"])
        self.assertEqual(claim["schedule"], {"kind": "mutually_exclusive", "selection": None, "windows": [
            {"start": "2026-04-30T07:00:00-04:00", "end": "2026-04-30T10:00:00-04:00"},
            {"start": "2026-05-01T07:00:00-04:00", "end": "2026-05-01T10:00:00-04:00"},
        ]})
        self.assertIsNone(claim["activation"])
        self.assertFalse(claim["clears_previous_restrictions"])

    def test_range_wrong_weekday_and_nonclosures_do_not_create_choices(self):
        for first, second in (
            (self.first.replace("either Thursday 4/30 or", "Thursday 4/30 through"), self.closure),
            (self.first.replace("Thursday", "Wednesday"), self.closure),
            (self.first, self.closure.replace("road closure", "parking restriction")),
            (self.first, self.closure.replace("10am", "6am")),
            (self.first, self.closure.replace("7am", "13am")),
        ):
            with self.subTest(first=first, second=second):
                self.assertIsNone(alternatives_claim((first, []), (second, []), self.meeting))

    def test_explicit_closure_road_supersedes_only_the_road_field(self):
        closure = self.closure.replace("closure from", "closure on Harvard St from")
        claim = alternatives_claim((self.first, []), (closure, []), self.meeting)
        self.assertEqual(claim["road"], "Harvard St")
        self.assertEqual(claim["site_reference"], "12 Palmer St")
        self.assertEqual(claim["equipment_position"], "Brattle St")

    def test_year_is_resolved_across_new_year_and_only_forward(self):
        first = "12 Palmer St -concrete pour on either Thursday 12/31 or Friday 1/1."
        claim = alternatives_claim((first, []), (self.closure, []), date(2026, 12, 28))
        self.assertEqual(claim["schedule"]["windows"][1]["start"], "2027-01-01T07:00:00-05:00")
        self.assertIsNone(alternatives_claim((first, []), (self.closure, []), date(2027, 1, 2)))

    def test_adjacent_sentences_do_not_cross_a_layout_break(self):
        def note(text, page, x, y):
            return {"kind": "unassigned_institution_note", "text": text, "page": page,
                    "bounds": [x, y, x + 300, y + 16]}

        for start, finish in ((note(self.first, 5, 100, 100), note(self.closure, 6, 100, 116)),
                              (note(self.first, 5, 100, 100), note(self.closure, 5, 160, 116))):
            case = {"meeting_date": self.meeting.isoformat(), "advisories": [start, finish], "claims": []}
            with patch("harvard_city_minutes_date_choices.with_explicit_notices", return_value=case):
                self.assertEqual(scan_alternatives(b"fixture")["claims"], [])
