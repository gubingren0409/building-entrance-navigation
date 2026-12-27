import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from harvard_advisories import preview_notice, supplementary, published_items
from harvard_live import check_source, LiveNavigation
from harvard_notices import NY
from harvard_approach_evidence import candidates


class GuideEvidenceTests(unittest.TestCase):
    url = "https://www.cambridgema.gov/example"
    when = datetime(2026, 12, 24, 9, tzinfo=NY)

    def test_scoped_room(self):
        items = preview_notice({"text": "The Lincoln Reading Room in North Library will be closed "
                                "from June 2 to June 9. The room will reopen June 10.",
                                "published": "2026-04-01"})
        self.assertEqual([(r["scope"], r["action"]) for r in items],
                         [("library_service_room", "CLOSE"), ("library_service_room", "REOPEN")])
        self.assertFalse(any(r["usable_as_live_update"] for r in items))

    def test_parallel_segments(self):
        raw = "Road closures are as follows:\nCentral Street between Park Road and Beacon Street"
        rows = preview_notice({"text":raw})
        self.assertEqual([r["target"] for r in rows], ["central_street"])

    def test_motor_only_in_feed(self):
        html = b"<p>Maple Street will be closed to vehicles. Pedestrian traffic will be maintained.</p>"
        with patch("harvard_live.fetch_source_html", return_value=(html, "utf-8", "fixture")):
            row = check_source(dict(id="fixture", discovered=True, url=self.url))
        self.assertEqual(row["supplementary"][0]["mode"], ["motor_vehicle"])
        app = LiveNavigation()
        app.accept_refresh((row,))
        _, view = app.snapshot(row["checked_at"] + timedelta(seconds=1))
        self.assertEqual(view["supplementary"][0]["target"], "maple_street")
        self.assertFalse(view["events"])
        self.assertFalse(app.snapshot(row["checked_at"] + timedelta(days=2))[1]["supplementary"])

    def test_reading_does_not_close_and_expired_is_hidden(self):
        text = "All City Public Library branches will be closed on December 3 and will reopen on December 4."
        items = supplementary(text, self.url, "2026-01-01")
        self.assertEqual(len(items), 2)
        source = {"url": self.url, "status": "FETCHED", "supplementary": items}
        self.assertEqual(published_items([source], self.when), [])

    def test_invalid(self):
        for v in ["", None, "x"*12001]:
            with self.assertRaises(ValueError):
                preview_notice({"text":v})
        self.assertEqual(preview_notice({"text":"West Street will not be closed to vehicles."}), [])

    @patch("harvard_approach_evidence.building_tips", return_value=[])
    def test_vision_fallback(self, _tips):
        regions=[(None,{"detector":"approach","center":[x,0]}) for x in (0,1,5,10,15)]
        options=candidates(None,1,regions,[dict(node=8,point=(0,0)),dict(node=7,point=(0,1))])
        self.assertEqual([x["point"][0] for x in options],[0,5,10])
        self.assertIsNone(options[0]["nearby_node"])
