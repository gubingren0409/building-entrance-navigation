"""Controlled regressions for recurring vs one-off reopening language."""
import unittest

from harvard_schedule_recurrence import split_advisories


class RecurrenceTests(unittest.TestCase):
    def test_opening_at_daily_work_boundary_is_a_recurrence(self):
        events, policies = split_advisories("The east sidewalk is closed weekdays, then reopened at the end of the day.")
        self.assertEqual(len(events), 0)
        self.assertEqual(len(policies), 1)
        self.assertFalse(policies[0]["usable_as_live_update"])

    def test_recurring_permission_stays_separate_from_one_off_reopening(self):
        events, policies = split_advisories("The sidewalk has reopened to pedestrians. "
                                            "Work may resume during business hours next week.")
        self.assertEqual(policies, [])
        self.assertEqual([(row["kind"], row["phase"]) for row in events], [("REOPEN", "reported")])

    def test_a_named_single_day_is_not_a_recurrence(self):
        events, policies = split_advisories("The east sidewalk will reopen at the end of the day on Friday.")
        self.assertEqual(policies, [])
        self.assertEqual([(row["kind"], row["phase"]) for row in events], [("REOPEN", "planned")])

    def test_opening_rule_attached_to_a_recurring_time_phrase(self):
        events, policies = split_advisories("The footbridge reopens to pedestrians each evening.")
        self.assertEqual(len(events), 0)
        self.assertEqual(len(policies), 1)

    def test_every_friday_differs_from_a_reported_friday(self):
        events, policies = split_advisories("The sidewalk reopens every Friday.")
        self.assertEqual((len(events), len(policies)), (0, 1))
        events, policies = split_advisories("The sidewalk reopened on Friday; the city does inspections every Friday.")
        self.assertEqual((len(events), len(policies)), (1, 0))


if __name__ == "__main__":
    unittest.main()
