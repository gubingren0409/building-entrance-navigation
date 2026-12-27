"""Current Yard policy orientation and gate-candidate selection."""
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from shapely.geometry import box

from harvard_live import LiveNavigation, YARD_ENTRY
from harvard_notices import NY
from harvard_yard_policy import DEXTER_GATE_ID, YardPolicy


NOW = datetime(2026, 12, 26, 12, tzinfo=NY)


class YardEntryTests(unittest.TestCase):
    def test_interior_point_is_not_an_admission_request(self):
        walking = LiveNavigation()
        walking.surveyed = SimpleNamespace(yard_area=box(0, 0, 10, 10))
        request = {"building": YARD_ENTRY, "x": 3, "y": 3, "identity": "visitor"}
        for yard_access in (None, {"gate_source_check": {"status": "REVIEW_REQUIRED"}}):
            status = {"yard_access": yard_access, "events": []}
            with patch.object(walking, "plan_yard_gate") as gate:
                inside = walking.plan_yard_entry(request, None, status, NOW)
                self.assertEqual(inside["status"], "ALREADY_INSIDE_YARD")
                self.assertNotIn("route", inside)
                for edge_or_outside_x in (0, -2):
                    refused = walking.plan_yard_entry({**request, "x": edge_or_outside_x}, None, status, NOW)
                    self.assertEqual(refused["status"], "GATE_ACCESS_UNCERTAIN")
                gate.assert_not_called()

    def test_only_exhaustive_active_entry_schedule_supports_dexter_restriction(self):
        policy = YardPolicy.load()
        published = policy.view(NOW)
        restriction, = published["entry_restrictions"]
        self.assertEqual((restriction["oid"], restriction["scope"]), (130, "entry_only"))
        self.assertIn("Solomon", published["entry_gates"])
        self.assertIsNone(policy.view(policy.end))
        partial = replace(policy, data={**policy.data, "entry_list_exhaustive": False})
        self.assertNotIn("entry_restrictions", partial.view(NOW))
        explicit = replace(policy, data={**policy.data, "permitted_entry_gates": ["Class of 1890 Gate"]})
        self.assertNotIn("entry_restrictions", explicit.view(NOW))

    def test_choose_shortest_gate_with_crossing_and_preserve_requested_entry_scope(self):
        walking = LiveNavigation()
        walking.surveyed = SimpleNamespace(yard_area=box(0, 0, 10, 10))
        data = {"building": YARD_ENTRY, "x": -2, "y": 0, "identity": "visitor", "preferred_yard_gate": DEXTER_GATE_ID}
        status = {"yard_access": YardPolicy.load().view(NOW), "events": []}
        with patch.object(walking, "plan_yard_gate", side_effect=(
            {"status": "ROUTE", "distance_m": 50, "gate_arc_ids": [1]},
            {"status": "ROUTE", "distance_m": 12, "gate_arc_ids": []},
        )):
            result = walking.plan_yard_entry(data, None, status, NOW)
        self.assertEqual(result["gate_names"], ["Solomon Gate"])
        self.assertEqual(result["gate_selection"]["policy_restriction"]["scope"], "entry_only")
        self.assertEqual(result["gate_selection"]["alternatives"][1]["status"], "GATE_ACCESS_UNCERTAIN")
        self.assertEqual(walking.plan_yard_entry({**data, "x": 3, "y": 3}, None, status, NOW)["status"],
                         "ALREADY_INSIDE_YARD")
        self.assertEqual(walking.plan_yard_entry(data, None, {**status, "yard_access": None}, NOW)["status"],
                         "GATE_ACCESS_UNCERTAIN")


if __name__ == "__main__":
    unittest.main()
