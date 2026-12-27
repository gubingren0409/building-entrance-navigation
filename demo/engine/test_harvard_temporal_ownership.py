"""Controlled source-role contrasts for an unchanged indexed model frame."""
import unittest

from harvard_indexed_trial import packet
from harvard_temporal_ownership import compile_owned_frame
from test_harvard_indexed_evidence import doc, roles


def evaluate(text, frame, **times):
    item = doc(text)
    lines, tokens, _ = packet(item)
    selected = dict(frame)
    for field, value in times.items():
        selected[field], = [key for key, row in tokens.items() if row["value"] == value]
    return tuple(compile_owned_frame(item, lines, tokens, selected, explicit_only=strict)[0]
                 for strict in (False, True))


class TimeOwnership(unittest.TestCase):
    def test_shortened_activity_hours_cannot_turn_into_an_all_day_road_closure(self):
        text = "May 7, 2026 […] Aster Street will close from 5–11 p.m. […] concert […] 7–10 p.m."
        frame = roles(event_line=1, site_line=1, bounds_line=1, mode_line=1)
        for row in evaluate(text, frame, start_date="2026-05-07", start_clock="19:00:00", end_clock="22:00:00"):
            self.assertEqual(row["target"], "Aster Street")
            self.assertIsNone(row["start"])
            self.assertIsNone(row["end"])
            self.assertFalse(row["usable_as_live_update"])
        for row in evaluate(text, frame, start_date="2026-05-07", start_clock="17:00:00", end_clock="23:00:00"):
            self.assertEqual(row["start"], "2026-05-07T17:00:00-04:00")
            self.assertEqual(row["end"], "2026-05-07T23:00:00-04:00")

    def test_leading_clock_with_an_editorial_gap_can_belong_to_its_mode_row(self):
        text = ("May 7, 2026\n4:00 PM Aster Bridge […] closed to motorists"
                "\n8:00 PM Aster Bridge […] closed to pedestrians")
        frame = roles(site="Aster Bridge", event_quote="closed to motorists",
                      mode_quote="motorists", mode=["motor_vehicle"])
        for row in evaluate(text, frame, start_date="2026-05-07", start_clock="16:00:00"):
            self.assertEqual(row["start"], "2026-05-07T16:00:00-04:00")
        for row in evaluate(text, frame, start_date="2026-05-07", start_clock="20:00:00"):
            self.assertIsNone(row["start"])
            self.assertEqual(row["mode"], ["motor_vehicle"])

    def test_non_access_departure_date_is_not_a_reopening_date(self):
        text = "Director to step down on July 1 […] Aster Hall reopened on November 16, 2024."
        frame = roles(event_line=1, site_line=1, action="REOPEN", scope="building",
                      site="Aster Hall", event_quote="reopened")
        for row in evaluate(text, frame, start_date="2026-07-01"):
            self.assertIsNone(row["start"])
        for row in evaluate(text, frame, start_date="2024-11-16"):
            self.assertEqual(row["start"], "2024-11-16")

    def test_labeled_notice_schedule_is_explicit_across_lines(self):
        frame = roles(event_line=1, site_line=4, event_quote="Closure")
        text = "Road Closure:\nMay 7, 2026\n7 a.m. to 5 p.m.\nAster Street"
        for row in evaluate(text, frame, start_date="2026-05-07", start_clock="07:00:00", end_clock="17:00:00"):
            self.assertEqual(row["start"], "2026-05-07T07:00:00-04:00")
            self.assertEqual(row["end"], "2026-05-07T17:00:00-04:00")

    def test_unheaded_continuation_measures_the_explicit_methods_recall_cost(self):
        text = ("May 7, 2026\nAster Street will close while work is underway.\n"
                "Work is scheduled from 7 a.m. to 5 p.m.")
        conflicts, explicit = evaluate(text, roles(), start_date="2026-05-07",
                                       start_clock="07:00:00", end_clock="17:00:00")
        self.assertEqual(conflicts["start"], "2026-05-07T07:00:00-04:00")
        self.assertIsNone(explicit["start"])

    def test_explicit_clock_pair_cannot_skip_a_second_predicate(self):
        text = "May 7, 2026\nAster Street will close from 7 a.m., with cleaning expected until 5 p.m."
        loose, explicit = evaluate(text, roles(), start_date="2026-05-07",
                                   start_clock="07:00:00", end_clock="17:00:00")
        self.assertEqual(loose["end"], "2026-05-07T17:00:00-04:00")
        self.assertIsNone(explicit["end"])
        self.assertIsNone(explicit["start"])


if __name__ == "__main__":
    unittest.main()
