"""Repeated literal names in rule fixtures with distinct access roles."""
from unittest import TestCase

from harvard_action_location import recover_frame
from harvard_indexed_evidence import compile_frame, numbered_lines, temporal_tokens
from test_harvard_indexed_evidence import doc, roles


def trial(text, *, policy="predicate", **changes):
    item = doc(text)
    lines = numbered_lines(text)
    tokens = temporal_tokens(item, lines)
    frame = roles(site_line=1, event_line=1, mode_line=1, bounds_line=1, **changes)
    original, _ = compile_frame(item, lines, tokens, frame)
    if original:
        raise AssertionError("Fixture must be rejected by the original compiler")
    return recover_frame(item, lines, tokens, frame, policy=policy)


class ActionLocationTests(TestCase):
    def test_repeated_street_heading_selects_subject_span(self):
        text = "Project near Aster Street […] Aster Street will close to vehicles."
        claim, reason = trial(text, mode=["motor_vehicle"], mode_quote="vehicles")
        self.assertIsNone(reason)
        self.assertEqual(claim["anchors"]["site"][0], text.rindex("Aster Street"))
        self.assertEqual(claim["mode"], ["motor_vehicle"])
        self.assertFalse(claim["usable_as_live_update"])

    def test_retained_access_uses_its_own_site(self):
        text = "Construction near Aster Street. Pedestrian access will be maintained through Aster Street."
        claim, reason = trial(text, action="NOT_AFFECTED", event_quote="will be maintained",
                              mode=["foot"], mode_quote="Pedestrian access")
        self.assertIsNone(reason)
        self.assertEqual(claim["anchors"]["site"][0], text.rindex("Aster Street"))
        self.assertEqual(claim["anchors"]["action_location"]["role"], "access_location")
        self.assertEqual(claim["action"], "NOT_AFFECTED")

    def test_announced_detour_audience_is_preserved_as_audience(self):
        text = "Aster Street Project […] Aster Street residents will be detoured via Ivy Road."
        claim, reason = trial(text, action="RECOMMEND_DETOUR", event_quote="will be detoured",
                              permission="residents", permission_quote="Aster Street residents")
        self.assertIsNone(reason)
        self.assertEqual(claim["audience"], "residents")
        self.assertIsNone(claim["permission"])
        self.assertEqual(claim["target"], "Aster Street")

    def test_prior_sentence_dates_and_other_travel_mode_cannot_be_borrowed(self):
        text = "Aster Street pedestrian tour May 20. Aster Street will close to vehicles May 7."
        # T1 belongs to the tour. The model's deliberately wrong choices are withheld.
        claim, reason = trial(text, mode=["foot", "motor_vehicle"], mode_quote="pedestrian tour",
                              start_date="T1")
        self.assertIsNone(reason)
        self.assertIsNone(claim["start"])
        self.assertEqual(claim["mode"], [])
        self.assertIn("invalid_start_date", claim["uncertainty"])

    def test_date_inside_selected_window_is_preserved(self):
        text = "Aster Street Project […] On May 7, Aster Street will close."
        claim, reason = trial(text, start_date="T1")
        self.assertIsNone(reason)
        self.assertEqual(claim["start"], "2026-05-07")

    def test_constructed_location_distractors_are_rejected(self):
        for text in (
            "Aster Street Project […] The museum near Aster Street will close.",
            "Aster Street Project […] The stage on Aster Street will close.",
            "Aster Street Project […] The library will close. Use the detour via Aster Street.",
            "Aster Street Project […] Near Aster Street: the Pine Road bridge will close.",
            "Aster Street Project […] Aster Street / Pine Road / Elm Road will close.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(trial(text)[0])

    def test_proximity_can_misread_a_nearby_location_as_affected(self):
        text = "Aster Street Project […] The museum near Aster Street will close."
        control, _ = trial(text, policy="proximity")
        self.assertEqual(control["target"], "Aster Street")
        self.assertIsNone(trial(text)[0])

    def test_repeated_action_quote_leaves_ownership_unknown(self):
        claim, _ = trial("Aster Street will close on May 7. Aster Street will close on May 8.")
        self.assertIsNone(claim)

    def test_named_sidewalk_within_street_context_uses_the_facility_type(self):
        text = "Aster Street resurfacing […] The sidewalk on Aster Street will close."
        lifted, reason = trial(text, scope="sidewalk", event_quote="sidewalk on Aster Street will close")
        # The event span encloses the location and event quote gives literal facility evidence.
        self.assertIsNone(lifted)
        narrowed, reason = trial(text, scope="sidewalk")
        self.assertIsNone(reason)
        self.assertEqual(narrowed["scope"], "sidewalk")
        self.assertEqual(narrowed["anchors"]["action_location"]["role"], "affected_facility")
