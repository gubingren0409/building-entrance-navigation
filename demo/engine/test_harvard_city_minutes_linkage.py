"""Regression checks for evidence ownership in the PDF shadow extractor."""
from datetime import date
import unittest

from harvard_city_minutes_linkage import attached_schedule, enrich, link_facility


class CityMinutesLinkageTest(unittest.TestCase):
    def test_affected_location_precedes_the_diversion_destination(self):
        claim = link_facility("Pedestrians are directed to the north side of Barry Street.",
                              "Sidewalk on the east side of King Street falls within the site fence.")
        self.assertEqual((claim["scope"], claim["road"], claim["side"]), ("sidewalk", "King Street", "east side"))
        self.assertEqual(claim["detour_destination"], "the north side of Barry Street")

    def test_diversion_cannot_borrow_a_road_from_an_address_or_ambiguous_context(self):
        quote = "Pedestrians are directed to the opposite side of the road."
        claim = link_facility(quote, "Sidewalk falls within the construction fence.")
        self.assertEqual((claim["scope"], claim["road"]), ("sidewalk", None))
        for context in (None, "Construction trucks on Oxford Street enter the site.",
                        "The sidewalk and crosswalk are closed.",
                        "The sidewalk is open to pedestrians despite the site fence."):
            with self.subTest(context=context):
                self.assertIsNone(link_facility(quote, context))

    def test_date_list_preserves_disjoint_days_and_unspecified_hours(self):
        claim = attached_schedule("Sidewalk closed Tuesday Sept 9 and Thursday Sept 11.", date(2025, 9, 8))
        self.assertEqual(claim["dates"], ["2025-09-09", "2025-09-11"])
        self.assertIsNone(claim["hours"])

    def test_rejects_inconsistent_weekday_and_unbound_work_timeline(self):
        for quote in ("Sidewalk closed Monday Sept 9.", "Sidewalk closed; trucks arrive Tuesday Sept 9.",
                      "The sidewalk is closed. Excavation starts Tuesday Sept 9.",
                      "Sidewalk closed Sept 9 through Sept 11.", "Sidewalk closed through Monday."):
            with self.subTest(quote=quote):
                self.assertIsNone(attached_schedule(quote, date(2025, 9, 8)))

    def test_duration_preserves_qualifier_without_synthesized_times(self):
        claim = attached_schedule("The walkway will be closed for at least a month during regular work hours and some Saturdays.",
                                  date(2025, 9, 8))
        self.assertEqual(claim["kind"], "qualified_duration")
        self.assertTrue(claim["minimum_duration"])
        self.assertEqual((claim["period"], claim["also"]), ("regular work hours", "some Saturdays"))
        self.assertIsNone(claim["hours"])

    def test_linkage_keeps_existing_review_and_activation(self):
        before = {"project": "P", "action": "DIVERT", "modes": ["foot"], "scope": "road", "road": None,
                  "review_required": True, "activation": None,
                  "quote": "Pedestrians are directed to the opposite side of the street."}
        rows = [{"project": "P", "lines": [{"text": "Sidewalk falls within the site fence."}, {"text": before["quote"]}]}]
        after, = enrich([before], rows, date(2025, 9, 8), location=True, timing=True)
        self.assertEqual((after["scope"], after["review_required"], after["activation"]), ("sidewalk", True, None))
        self.assertEqual(before["scope"], "road")

    def test_destination_only_discards_unverified_affected_geometry(self):
        quote = "Pedestrians are directed to the opposite sidewalk on Barry Street."
        before = {"project": "P", "action": "DIVERT", "modes": ["foot"], "scope": "sidewalk", "road": "Barry Street",
                  "review_required": True, "activation": None, "quote": quote}
        rows = [{"project": "P", "lines": [{"text": "Delivery trucks will arrive Tuesday."}, {"text": quote}]}]
        after, = enrich([before], rows, date(2025, 9, 8), location=True, timing=True)
        self.assertEqual((after["scope"], after["road"], after["detour_destination"]),
                         ("pedestrian_route", None, "the opposite sidewalk on Barry Street"))
