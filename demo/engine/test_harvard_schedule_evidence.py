"""Targeted scope and date-join cases with invented road names."""
import unittest

from harvard_evidence_verifier import candidate_bundle
from harvard_schedule_evidence import schedule_proof
from harvard_temporal_diagnostic import proof


BODY = "Hazel Street from Pine Street to River Road from 7 a.m. to 3 p.m."
HEADER = "Monday, December 28, 2026\nRoad closures are as follows:\n"
CLAIM = {
    "action": "CLOSE", "scope": "road_segment", "target": "Hazel Street", "mode": [],
    "start": "2026-12-28T07:00:00", "end": "2026-12-28T15:00:00",
    "event_quote": "Road closures are as follows:", "target_quote": "Hazel Street",
    "phase": "announced", "phase_quote": "Monday, December 28, 2026",
    "start_quote": "from 7 a.m.", "end_quote": "to 3 p.m.",
    "geometry_quote": "Pine Street to River Road", "segment": ["Pine Street", "River Road"],
}


def extract(text, **updates):
    item = {"url": "https://www.cambridgema.gov/notice", "published_on": "2026-12-26", "text": text}
    claim = dict(CLAIM, **updates)
    rows, _ = candidate_bundle(item, [claim])
    if not rows:
        return {}
    return schedule_proof(item, claim, proof(claim, rows[0], item))


class ScopedSchedules(unittest.TestCase):
    def test_dated_heading_governs_the_road_line(self):
        row = extract(HEADER + BODY)
        self.assertEqual(row["start"], "2026-12-28T07:00:00-05:00")
        self.assertEqual(row["end"], "2026-12-28T15:00:00-05:00")
        self.assertEqual(row["phase"], "announced")
        self.assertEqual(row["mode"], [])
        self.assertFalse(row["usable_as_live_update"])

    def test_do_not_borrow_another_road_clock(self):
        self.assertIsNone(extract(HEADER + "Hazel Street\nOak Street from 7 a.m. to 3 p.m.")["start"])

    def test_do_not_borrow_a_dated_heading_across_an_unrelated_section(self):
        source = HEADER.replace("\nRoad", "\n\nRoad") + BODY
        self.assertIsNone(extract(source)["start"])

    def test_do_not_collapse_an_overnight_or_multiday_schedule(self):
        self.assertIsNone(extract(HEADER + BODY, end="2026-12-29T15:00:00")["start"])

    def test_do_not_treat_a_rain_backup_as_confirmed(self):
        self.assertIsNone(extract(HEADER + BODY + " if it rains")["start"])

    def test_only_give_announced_when_publication_precedes_the_slot(self):
        row = extract(HEADER.replace("December 28", "December 26") + BODY,
                      start="2026-12-26T07:00:00", end="2026-12-26T15:00:00")
        self.assertEqual(row["start"], "2026-12-26T07:00:00-05:00")
        self.assertIsNone(row["phase"])


if __name__ == "__main__":
    unittest.main()
