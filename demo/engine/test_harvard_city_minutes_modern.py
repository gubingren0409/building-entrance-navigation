"""Validate current Cambridge layouts and explicit unaffected actors."""
import unittest

from harvard_city_minutes import PrintedLine
from harvard_city_minutes_modern import modern_rows, qualify_modes, styled_heading


def printed(text, bold=""):
    return PrintedLine(4, (195, 100, 590, 110), text, bold)


def claim(quote, modes):
    return {"project": "P", "action": "CLOSE", "scope": "sidewalk", "quote": quote, "modes": modes,
            "review_required": True, "activation": None}


class CityMinutesModernTest(unittest.TestCase):
    def test_colon_heading_keeps_internal_dash_and_address(self):
        heading = printed("Smith Campus Center- 1350 Mass Ave: A crane will be positioned on Dunster St",
                          "Smith Campus Center- 1350 Mass Ave:")
        self.assertEqual(styled_heading(heading),
                         ("Smith Campus Center- 1350 Mass Ave", "A crane will be positioned on Dunster St"))
        self.assertIsNone(styled_heading(printed("Contact: coordination underway", "Contact:")))

    def test_initial_body_letters_in_bold_do_not_become_part_of_the_heading(self):
        heading = printed("William James Plaza (33 Kirkland)- deliveries", "William James Plaza (33 Kirkland)- d")
        self.assertEqual(styled_heading(heading), ("William James Plaza (33 Kirkland)", "deliveries"))

    def test_unheaded_calendar_leaves_previous_project_evidence_clean(self):
        rows, exclusions, advisories = modern_rows([
            printed("Adams House- Deliveries planned", "Adams House-"),
            printed("Undergrad Move Out – May 15-18"),
            printed("Overflow seating at Quincy Street"),
        ])
        self.assertEqual(rows[0]["lines"][0]["text"], "Deliveries planned")
        self.assertEqual(len(rows[0]["lines"]), 1)
        self.assertEqual(len(exclusions), 2)
        self.assertFalse(advisories)

    def test_institution_only_no_work_never_authorizes_reopening(self):
        rows, _, notes = modern_rows([printed("No work in the public ROW"),
                                      printed("Harvard Square Hotel garage repair work starts today.")])
        self.assertFalse(rows)
        self.assertEqual([note["kind"] for note in notes], ["no_public_row_work_reported", "unassigned_institution_note"])
        self.assertTrue(all(not note["clears_previous_restrictions"] and note["activation"] is None for note in notes))

    def test_project_level_no_work_is_not_a_harvard_wide_advisory(self):
        rows, _, notes = modern_rows([printed("12 Palmer St: Interior work", "12 Palmer St:"),
                                      printed("No work in the public ROW")])
        self.assertFalse(notes)
        self.assertEqual(rows[0]["lines"][-1]["text"], "No work in the public ROW")

    def test_excludes_only_the_explicitly_unaffected_actor(self):
        old = claim("Small section of sidewalk to be closed 1-2 days, no impact to vehicles.", ["foot", "motor_vehicle"])
        claims, decisions = qualify_modes([old])
        self.assertEqual(claims[0]["modes"], ["foot"])
        self.assertEqual(old["modes"], ["foot", "motor_vehicle"])
        self.assertEqual(decisions[0]["quote"], "no impact to vehicles")

    def test_preserves_true_mixed_restriction_and_scoped_exception(self):
        for quote in ("Road will be closed to through vehicles and pedestrian traffic.",
                      "Pedestrian and vehicle traffic are temporarily closed, no impact to vehicles except on Friday."):
            with self.subTest(quote=quote):
                old = claim(quote, ["foot", "motor_vehicle"])
                claims, decisions = qualify_modes([old])
                self.assertEqual(claims, [old])
                self.assertFalse(decisions)

    def test_contradictory_language_stays_with_review(self):
        old = claim("Closed to vehicles and pedestrians, no impact to vehicles.", ["foot", "motor_vehicle"])
        claims, decisions = qualify_modes([old])
        self.assertEqual(claims, [old])
        self.assertEqual(decisions[0]["decision"], "conflicting_scope_requires_review")
