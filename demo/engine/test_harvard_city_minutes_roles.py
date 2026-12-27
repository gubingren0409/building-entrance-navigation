"""Travel roles keep destinations and nonaffected facilities out of affected-road fields."""
import unittest

from harvard_city_minutes_roles import bind_diversion, bind_referenced_road


class CityMinutesRoleTests(unittest.TestCase):
    def test_explicit_diversion_origin_and_destination_are_both_kept(self):
        claim = {"quote": "Pedestrians and vehicles will be detoured from Oxford Street to Kirkland Street.",
                 "scope": "road", "road": "Oxford Street", "modes": ["foot", "motor_vehicle"],
                 "review_required": True, "activation": None}
        result = bind_diversion(claim)
        self.assertEqual(result["road"], "Oxford Street")
        self.assertEqual(result["detour_destination"], "Kirkland Street")
        self.assertEqual(result["modes"], claim["modes"])
        self.assertTrue(result["review_required"])
        self.assertIsNone(result["activation"])

    def test_open_sidewalks_do_not_become_vehicle_diversion_scope(self):
        quote = "Vehicles will be diverted via James St, and both sidewalks will stay open."
        claim = {"quote": quote, "scope": "sidewalk", "road": "James St", "modes": ["foot", "motor_vehicle"]}
        result = bind_diversion(claim)
        self.assertEqual(result["scope"], "road")
        self.assertEqual(result["modes"], ["motor_vehicle"])
        self.assertIsNone(result["road"])
        self.assertEqual(result["detour_destination"], "James St")
        for text in ("one sidewalk will stay open", "both sidewalks will stay open unless paving starts"):
            self.assertEqual(bind_diversion({**claim, "quote": f"Vehicles will be diverted via James St and {text}."})["modes"],
                             claim["modes"])

    def test_corroborated_road_reference_does_not_use_access_destination(self):
        claim = {"project": "12 Palmer Street", "road": None,
                 "quote": "Road is occasionally closed to thru vehicles and pedestrian traffic."}
        matched = bind_referenced_road(claim, "Deliveries access Palmer St by way of Church St.")
        self.assertEqual(matched["road"], "Palmer St")
        self.assertEqual(bind_referenced_road(claim, "Deliveries access Church St by way of Palmer St."), claim)
        self.assertEqual(bind_referenced_road(claim, "Deliveries cannot access Palmer St by way of Church St."), claim)
        self.assertEqual(bind_referenced_road(claim, "Work starts on Palmer Street at 9 am."), claim)
