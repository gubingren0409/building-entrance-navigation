"""Exercise the calendar boundaries that are exposed to active routes."""
from datetime import datetime, timedelta
from unittest import TestCase

from harvard_live import LiveNavigation, current_calendar_close
from harvard_notices import NY
from harvard_navigation import State


START = datetime(2026, 12, 25, 12, tzinfo=NY)


def hour(offset):
    return START + timedelta(hours=offset)


class CalendarCloseTest(TestCase):
    def test_only_calendar_restrictions_are_relaxed_for_outdoor_destination(self):
        state = State(closed_buildings=frozenset({"houghton", "widener"}),
                      calendar_only=frozenset({"houghton"}), closed_doors=frozenset({1736}),
                      closed_arcs=frozenset({15}))
        self.assertIs(state.for_exterior("widener"), state)
        exterior = state.for_exterior("houghton")
        self.assertEqual(exterior.closed_buildings, {"widener"})
        self.assertEqual(exterior.closed_doors, {1736})
        self.assertEqual(exterior.closed_arcs, {15})
        self.assertIn("houghton", state.closed_buildings)

    def test_touching_and_overlapping_intervals_extend_the_open_window(self):
        hours = [(hour(2), hour(5)), (hour(0), hour(1)), (hour(1), hour(3))]
        self.assertEqual(current_calendar_close(hours, hour(.5)), hour(5))
        self.assertEqual(current_calendar_close(hours, hour(1)), hour(5))

    def test_later_reopening_does_not_extend_the_previous_window(self):
        hours = [(hour(0), hour(1)), (hour(2), hour(4))]
        self.assertEqual(current_calendar_close(hours, hour(.9)), hour(1))
        self.assertIsNone(current_calendar_close(hours, hour(1)))
        self.assertEqual(current_calendar_close(hours, hour(2)), hour(4))

    def test_no_calendar_interval_has_no_closing_deadline(self):
        self.assertIsNone(current_calendar_close([], START))
        self.assertIsNone(current_calendar_close([(hour(0), hour(1))], hour(1)))

    def test_snapshot_supports_explicit_overnight_but_keeps_other_next_day_unknown(self):
        live = LiveNavigation()
        before_midnight = hour(11.96)
        after_midnight = hour(12.01)
        live.rows = ({"id": "D01", "status": "FETCHED", "checked_at": before_midnight, "claims": [],
                      "calendar": (START.date(), {"widener": [(hour(11), hour(13))],
                                                   "houghton": [(hour(11), hour(12))]})},)
        _, status = live.snapshot(after_midnight)
        self.assertEqual(status["schedule"]["widener"], "SCHEDULED_OPEN")
        self.assertEqual(status["calendar_closing_at"]["widener"], hour(13).isoformat())
        self.assertEqual(status["schedule"]["houghton"], "UNKNOWN")
        self.assertNotIn("houghton", status["calendar_closing_at"])
