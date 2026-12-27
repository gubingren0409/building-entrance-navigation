"""Controlled grammar and transport-scope regressions for schedule advisories."""
import unittest

from harvard_schedule_revision import candidate


class ScheduleRevisionTests(unittest.TestCase):
    def test_change_binds_to_restriction_not_construction_work(self):
        self.assertEqual(candidate("Sidewalk reconstruction was postponed until further notice."), [])
        text = "The sidewalk closure for pier repairs was postponed until further notice."
        event, = candidate(text)
        self.assertEqual((event["kind"], event["mode"]), ("DEFER", "foot"))
        self.assertIsNone(event["time_span"])
        self.assertFalse(event["usable_as_live_update"])
        self.assertEqual(text[slice(*event["site_span"])], "The sidewalk closure")

    def test_replacement_preserves_old_and_new_date_evidence(self):
        text = "The pedestrian crossing closure was rescheduled from June 6 to June 9."
        event, = candidate(text)
        self.assertEqual(event["kind"], "REPLACE")
        self.assertEqual(text[slice(*event["prior_time_span"])], "from June 6")
        self.assertEqual(text[slice(*event["time_span"])], "to June 9")
        text = "The sidewalk closure was postponed and rescheduled for June 9."
        event, = candidate(text)
        self.assertEqual(event["kind"], "REPLACE")
        self.assertEqual(text[slice(*event["predicate_span"])], "was postponed and rescheduled")

    def test_nominal_cancellation_is_one_advisory(self):
        event, = candidate("Cancellation of the west sidewalk closure")
        self.assertEqual((event["kind"], event["mode"]), ("CANCEL", "foot"))

    def test_road_name_is_part_of_the_access_subject(self):
        event, = candidate("The sidewalk closure on Beacon Street was rescheduled for June 9.")
        self.assertEqual(event["target"], "The sidewalk closure on Beacon Street")
        self.assertEqual((event["kind"], event["mode"]), ("REPLACE", "foot"))

    def test_explicit_report_and_scheduled_opening_are_distinct(self):
        reported, = candidate("The City reopened the east sidewalk on June 8.")
        planned, = candidate("The east sidewalk will reopen on June 8.")
        self.assertEqual((reported["phase"], planned["phase"]), ("reported", "planned"))
        self.assertEqual(candidate("The east sidewalk will reopen if testing succeeds."), [])

    def test_bridge_reopening_uses_the_stated_pedestrian_mode(self):
        event, = candidate("The bridge will be reopening to pedestrians and cyclists on July 5.")
        self.assertEqual((event["kind"], event["phase"], event["mode"]), ("REOPEN", "planned", "mixed"))
        self.assertEqual(candidate("The sidewalk reopening has not been confirmed."), [])

    def test_competing_predicate_does_not_borrow_pedestrian_scope(self):
        event, = candidate("The sidewalk remains closed but the bike lane has reopened.")
        self.assertEqual((event["target"], event["mode"]), ("the bike lane", "bicycle"))
        self.assertEqual(candidate("The sidewalk remains closed while paving was postponed."), [])
        event, = candidate("The street will reopen to vehicular traffic on June 8; pedestrian access remains open.")
        self.assertEqual(event["mode"], "motor_vehicle")


if __name__ == "__main__":
    unittest.main()
