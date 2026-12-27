"""Scope details stay advisory and require explicit local evidence."""
from unittest import TestCase

from harvard_indexed_evidence import line_evidence, numbered_lines
from harvard_path_access_details import foot_diversion, path_exception
from harvard_temporal_ownership import clauses


class PathAccessDetailsTest(TestCase):
    def diversion(self, text, quote, actor="Pedestrian travel", mode=None):
        lines = numbered_lines(text)
        frame = {"action": "RECOMMEND_DETOUR", "event_line": 1, "site_line": 1, "mode_line": 1,
                 "event_quote": quote, "mode_quote": actor, "site": "Sample Walkway",
                 "mode": ["foot"] if mode is None else mode}
        return foot_diversion(text, lines, clauses(lines), frame)

    def test_maintained_access_with_explicit_future_diversion(self):
        text = "Sample Walkway. Bicycle travel is closed […] Pedestrian travel will remain on the walkway, but will be diverted onto a connector walk."
        result = self.diversion(text, "will be diverted onto a connector walk")
        self.assertEqual(result["site_binding"], "notice_heading_hint")
        self.assertTrue(result["walking_access_retained_in_notice"])
        self.assertFalse(result["usable_as_live_update"])
        self.assertEqual(text[slice(*result["destination_span"])], "a connector walk")

    def test_negated_diversion_does_not_create_a_candidate(self):
        text = "Sample Walkway. Pedestrian travel will remain on the walkway, but will not be diverted onto a connector walk."
        self.assertIsNone(self.diversion(text, "will not be diverted onto a connector walk"))

    def test_bicycle_actor_and_mismatched_heading_do_not_bind_to_foot(self):
        quote = "will be diverted onto a connector walk"
        self.assertIsNone(self.diversion("Sample Walkway. Bicycle travel " + quote, quote, "Bicycle travel"))
        text = "Work near Sample Walkway. Pedestrian travel will remain on the walkway, but " + quote
        self.assertIsNone(self.diversion(text, quote))

    def test_conditional_qualification_cannot_be_omitted_by_the_short_model_quote(self):
        quote = "will be diverted onto a connector walk"
        ending = "Pedestrian travel will remain on the walkway, but " + quote
        for text in ("Sample Walkway. " + ending + " if approved.",
                     "Sample Walkway. If approved, " + ending + "."):
            with self.subTest(text=text):
                self.assertIsNone(self.diversion(text, quote))

    def exclusion(self, text):
        lines = numbered_lines(text)
        parent = {"action": "CLOSE", "event_line": 1, "site_line": 1}
        frame = {"action": "NOT_AFFECTED", "event_line": 1, "site_line": 1,
                 "event_quote": "With the exception of", "site": "Lower Path"}
        claim = {"action": "CLOSE", "scope": "park", "target": "Example Park",
                 "anchors": {"event": line_evidence(lines, 1, "will be closed"),
                             "site": line_evidence(lines, 1, "Example Park")}}
        return path_exception(text, lines, clauses(lines), [parent, frame], parent, claim)

    def test_scope_exclusion_is_not_independent_open_status(self):
        result = self.exclusion("With the exception of the Lower Path along the shore, Example Park will be closed.")
        self.assertEqual(result["kind"], "path_excluded_from_this_closure")
        self.assertEqual(result["independent_open_status"], "UNKNOWN")
        self.assertFalse(result["usable_as_live_update"])

    def test_competing_path_does_not_create_a_single_scope_exclusion(self):
        self.assertIsNone(self.exclusion("With the exception of the Lower Path and East Path, Example Park will be closed."))

    def test_conditional_park_closure_does_not_create_unqualified_exclusion(self):
        self.assertIsNone(self.exclusion("With the exception of the Lower Path, Example Park will be closed if approved."))
