from unittest import TestCase

from harvard_scoped_path_relations import path_relations


class ScopedPathRelationTest(TestCase):
    def test_explicit_diversion_remains_text_evidence_without_a_model_proposal(self):
        text = "Pedestrians will be directed to use the temporary sidewalk along Elm Street."
        result, = path_relations(text, [])
        self.assertEqual(result["kind"], "announced_pedestrian_diversion")
        self.assertEqual(result["destination"], "the temporary sidewalk along Elm Street")
        self.assertEqual(text[slice(*result["actor_span"])], "Pedestrians")
        self.assertEqual(result["operational_time"], "UNKNOWN")
        self.assertFalse(result["usable_as_live_update"])

    def test_directive_without_diversion_or_explicit_destination_is_not_promoted(self):
        for text in ("Pedestrians should use the sidewalk on Elm Street.",
                     "Pedestrians will be directed to follow posted signs.",
                     "Bicyclists will be directed to use the temporary sidewalk along Elm Street.",
                     "If permitted, pedestrians will be directed to use the temporary sidewalk along Elm Street."):
            with self.subTest(text=text):
                self.assertEqual(path_relations(text, []), [])

    def test_trailing_path_exception_stays_with_its_owner(self):
        text = "Example Park will be closed to visitors, except for the North Perimeter Path."
        result, = path_relations(text, [])
        self.assertEqual(result["closed_area"], "Example Park")
        self.assertEqual(result["exclusion"]["site"], "North Perimeter Path")
        self.assertEqual(result["independent_open_status"], "UNKNOWN")
        self.assertFalse(result["mapped"])

    def test_ambiguity_and_person_permissions_do_not_make_a_path_exception(self):
        for text in ("Example Park will be closed except for staff.",
                     "Example Park will be closed except for North Path and South Trail.",
                     "Example Park is closed and Other Park remains closed except for North Path.",
                     "If approved, Example Park will be closed except for North Path."):
            with self.subTest(text=text):
                self.assertEqual(path_relations(text, []), [])
