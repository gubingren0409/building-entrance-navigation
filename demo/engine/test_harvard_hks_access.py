from datetime import date, datetime, time
import unittest

from harvard_hks_access import HKSAccess, HKS_CONTACT_URL, HKS_POLICY_URL, BELFER, TAUBMAN, WEXNER, parse_hks_policy
from harvard_notices import NY
from harvard_structured import interpret


class HKSAccessTest(unittest.TestCase):
    def setUp(self):
        self.policy = HKSAccess(date(2026, 12, 19), date(2027, 1, 25), time(7), time(23), True, True)

    def test_published_date_range_keeps_two_entrances_separate(self):
        within = self.policy.view(datetime(2027, 1, 24, 23, 59, tzinfo=NY), "harvard_id")
        self.assertEqual([row["target"] for row in within["restrictions"]], [BELFER, TAUBMAN])
        self.assertEqual(within["assessment"], "PUBLISHED_RESTRICTION")
        self.assertEqual(within["alternative"]["status"], "HUID_WINDOW_CLOSED")
        for moment in (datetime(2026, 12, 18, 23, 59, tzinfo=NY), datetime(2027, 1, 25, tzinfo=NY)):
            outside = self.policy.view(moment, "harvard_id")
            self.assertEqual(outside["assessment"], "OUTSIDE_PUBLISHED_WINDOW")
            self.assertNotIn("alternative", outside)

    def test_huid_after_7_before_23_is_distinct_from_actual_field_access(self):
        at_opening = self.policy.view(datetime(2026, 12, 26, 7, tzinfo=NY), "harvard_id")
        at_close = self.policy.view(datetime(2026, 12, 26, 23, tzinfo=NY), "harvard_id")
        self.assertEqual(at_opening["alternative"]["target"], WEXNER)
        self.assertEqual(at_opening["alternative"]["status"], "PUBLISHED_HUID_WINDOW")
        self.assertEqual(at_close["alternative"]["status"], "HUID_WINDOW_CLOSED")
        self.assertFalse(at_opening["field_passage_verified"])
        self.assertFalse(at_opening["alternative"]["interior_access_granted"])

    def test_visitor_requires_check_in_and_does_not_inherit_huid_hours(self):
        view = self.policy.view(datetime(2026, 12, 26, 12, tzinfo=NY), "visitor")["alternative"]
        self.assertEqual(view["status"], "CHECK_IN_REQUIRED")
        self.assertTrue(view["photo_id_required"])
        self.assertTrue(view["event_guest_registration_required"])
        self.assertFalse(view["visitor_hours_verified"])
        self.assertNotIn("published_hours", view)

    def test_yearless_contact_page_cannot_supply_the_winter_policy(self):
        with self.assertRaisesRegex(ValueError, "official policy URL"):
            parse_hks_policy(b"<p>Monday, June 1 to Friday, August 21</p>", HKS_CONTACT_URL)
        ambiguous = b"""<h2>Central Quad Buildings</h2>
            <p>Belfer and Taubman Entrances: Closed from December 19 through January 24.</p>
            <h2>124 Mount Auburn</h2>"""
        with self.assertRaisesRegex(ValueError, "unresolved"):
            parse_hks_policy(ambiguous, HKS_POLICY_URL)

    def test_contact_door_group_supplies_only_untimed_claims(self):
        text = "From Monday, June 1 to Friday, August 21, use Wexner. The Belfer and Taubman entrances will be closed."
        result = interpret(text, HKS_CONTACT_URL)
        self.assertEqual([(c.target, c.scope, c.action, c.mode) for c in result],
                         [(key, "door", "CLOSE", "foot") for key in (BELFER, TAUBMAN)])
        self.assertTrue(all(c.start is None and c.end is None and c.permission is None for c in result))
        repeated = interpret("The Taubman entrance and the Belfer door will be closed.", HKS_CONTACT_URL)
        self.assertEqual([c.target for c in repeated], [TAUBMAN, BELFER])
        for altered in ("The Belfer and Taubman entrances will not be closed.",
                        "The Belfer and Taubman entrances will be closed to delivery vehicles.",
                        "The Belfer and Taubman entrance will be closed."):
            self.assertFalse(any(c.target in {BELFER, TAUBMAN} for c in interpret(altered, HKS_CONTACT_URL)))
        self.assertFalse(any(c.target in {BELFER, TAUBMAN} for c in interpret(text, HKS_POLICY_URL)))

    def test_policy_refuses_conflicting_alternate_hours_even_if_first_line_matches(self):
        closure = "Belfer and Taubman Entrances: Closed from December 19, 2026, through Sunday, January 24, 2027."
        hours = "Wexner Courtyard Entrance: Open to HU ID holders daily, 7:00 AM–11:00 PM."
        other = hours.replace("11:00 PM", "5:00 PM")

        def policy(*lines):
            section = "".join(f"<p>{line}</p>" for line in lines)
            return ("<h2>Central Quad Buildings</h2>" + section + "<h2>124 Mount Auburn</h2>").encode()

        self.assertEqual(parse_hks_policy(policy(closure, hours, hours), HKS_POLICY_URL).huid_closes, time(23))
        for rows in ((closure, hours, other), (closure, other, hours),
                     (closure, hours, "Taubman will be open today.")):
            with self.assertRaisesRegex(ValueError, "conflicting"):
                parse_hks_policy(policy(*rows), HKS_POLICY_URL)


if __name__ == "__main__":
    unittest.main()
