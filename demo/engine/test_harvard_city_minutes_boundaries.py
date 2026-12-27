"""Check project separation and the retained evidence on inferred foot candidates."""
import unittest

from harvard_city_minutes import PrintedLine
from harvard_city_minutes_boundaries import continuation_claim, continuation_claims, project_heading, project_rows


def printed(text, bold="", page=4):
    return PrintedLine(page, (190, 100, 590, 110), text, bold)


class CityMinutesBoundaryTest(unittest.TestCase):
    def test_parenthesis_in_normal_weight_is_part_of_the_heading(self):
        heading = printed("Pritzker Hall Project (1805 Cambridge Street)- Curb cut for trucks",
                          "Pritzker Hall Project (1805 Cambridge Street")
        self.assertEqual(project_heading(heading), ("Pritzker Hall Project (1805 Cambridge Street)", "Curb cut for trucks"))

    def test_parenthetical_continuation_without_separator_stays_in_body(self):
        body = printed("Details (phase 1) will be announced next week", "Details (phase 1")
        self.assertIsNone(project_heading(body))

    def test_standalone_events_heading_cannot_contaminate_previous_project(self):
        rows, exclusions = project_rows([
            printed("Wadsworth House- Sidewalk closed for repairs", "Wadsworth House-"),
            printed("Events are described separately"),
            printed("EVENTS", "EVENTS"),
            printed("Reunions- Parking authorized on Quincy Street", "Reunions-"),
            printed("PROJECT UPDATES", "PROJECT UPDATES", 5),
            printed("Other Site- No work", "Other Site-", 5),
        ])
        self.assertEqual([row["project"] for row in rows], ["Wadsworth House", "Other Site"])
        self.assertEqual([line["text"] for line in rows[0]["lines"]],
                         ["Sidewalk closed for repairs", "Events are described separately"])
        self.assertEqual(len(exclusions), 2)

    def test_anchor_recovers_scope_and_road_and_keeps_times_unknown(self):
        result = continuation_claim("Sidewalk work on Cambridge Street side.", "A small section to close.")
        self.assertEqual((result["scope"], result["road"], result["side"]), ("sidewalk", "Cambridge Street", "Cambridge Street side"))
        self.assertEqual(result["time_kind"], "unknown")
        self.assertIsNone(result["activation"])
        self.assertTrue(result["review_required"])

    def test_refuses_unanchored_negated_and_other_mode_references(self):
        for anchor, action in (
            ("Trucks work near the sidewalk.", "A small section to close."),
            ("Sidewalk remains open to pedestrians.", "A small section to close."),
            ("Sidewalk and crosswalk work.", "A small section to close."),
            ("Sidewalk work is on Cambridge Street.", "A small section to close for vehicle deliveries."),
            ("Sidewalk work is on Cambridge Street", "A small section to close."),
            ("Sidewalk work is on Cambridge Street.", "A small section might close."),
        ):
            with self.subTest(anchor=anchor, action=action):
                self.assertIsNone(continuation_claim(anchor, action))

    def test_retains_both_printed_lines_and_does_not_duplicate_direct_claim(self):
        row = {"project": "Worksite", "lines": [
            {"page": 4, "bounds": (195, 40, 700, 55), "text": "Sidewalk work on Cambridge Street side."},
            {"page": 5, "bounds": (195, 32, 700, 47), "text": "A small section to close."},
        ]}
        added, = continuation_claims(row)
        self.assertEqual([line["page"] for line in added["lines"]], [4, 5])
        self.assertEqual(added["continuation"]["affected_quote"], row["lines"][0]["text"])
        row["lines"][1]["text"] = "The sidewalk will be closed."
        self.assertEqual(list(continuation_claims(row)), [])
