"""Development tests for mode-list attachment after the second confirmation."""
import unittest

from harvard_reopening_mode_list import explicit_modes
from harvard_schedule_revision import candidate


class ReopeningModesTests(unittest.TestCase):
    def test_enumeration_remains_attached_to_one_reopening(self):
        text = "The bridge reopened to motorists, bicyclists, and walkers."
        row, = candidate(text)
        final = explicit_modes(text, row)
        self.assertEqual(final["mode"], "mixed")
        self.assertEqual({key: text[slice(*span)] for key, span in final["explicit_mode_spans"].items()},
                         {"motor_vehicle": "motorists", "bicycle": "bicyclists", "foot": "walkers"})
        self.assertFalse(final["usable_as_live_update"])

    def test_another_clause_does_not_supply_walking_mode(self):
        text = "The bridge reopened to motorists and bicyclists, but walkers must detour."
        row, = candidate(text)
        final = explicit_modes(text, row)
        self.assertEqual(final["mode"], "motor_vehicle_and_bicycle")
        self.assertNotIn("foot", final["explicit_mode_spans"])
