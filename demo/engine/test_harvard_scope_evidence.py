import unittest

from harvard_indexed_evidence import line_evidence, numbered_lines
from harvard_scope_evidence import refine_scope


def fixture(text, site, event, *, line=1, scope="road_segment", action="CLOSE", segment=None):
    lines = numbered_lines(text)
    frame = dict(site=site, site_line=line, event_line=line, scope=scope, action=action)
    baseline = dict(target=site, scope=scope, action=action, side=None, segment=segment or [], mode=["foot"],
                    start="2026-10-05", end=None, usable_as_live_update=False, anchors={
                        "event": line_evidence(lines, line, event), "site": line_evidence(lines, line, site),
                    })
    return lines, frame, baseline


class SpatialWitnessTests(unittest.TestCase):
    def test_intersection_binds_only_to_directly_affected_subject(self):
        inputs = fixture("The intersection of Oak Street and Birch Road will be closed.", "Oak Street", "will be closed")
        result = refine_scope(*inputs, method="governed")
        self.assertEqual((result["target"], result["scope"]), ("Oak Street and Birch Road", "intersection"))
        self.assertEqual({k:v for k,v in result.items() if k not in {"target", "scope", "anchors"}},
                         {k:v for k,v in inputs[-1].items() if k not in {"target", "scope", "anchors"}})

    def test_explicit_junction_reference_preserves_pedestrian_access(self):
        text = "Oak Street and Birch Road […] Pedestrian access will be maintained through the intersection."
        inputs = fixture(text, "Oak Street and Birch Road", "will be maintained", scope="area", action="NOT_AFFECTED")
        self.assertEqual(refine_scope(*inputs, method="governed"), inputs[-1])
        result = refine_scope(*inputs, method="limited_reference")
        self.assertEqual((result["scope"], result["action"], result["mode"]), ("intersection", "NOT_AFFECTED", ["foot"]))
        a, b = result["anchors"]["spatial_attachment"]["span"]
        self.assertEqual(text[a:b], "the intersection")

    def test_reference_requires_a_unique_pair(self):
        text = "Oak Street and Birch Road; Ash Street and Pine Road. Pedestrian access will be maintained through the intersection."
        inputs = fixture(text, "Oak Street and Birch Road", "will be maintained", scope="area", action="NOT_AFFECTED")
        self.assertEqual(refine_scope(*inputs, method="limited_reference"), inputs[-1])

    def test_bridge_does_not_borrow_mode_or_time_from_parallel_reference(self):
        text = "2:00 PM Meadow Bridge […] closed to vehicles\n4:00 PM Meadow […] closed to pedestrians"
        inputs = fixture(text, "Meadow", "closed to pedestrians", line=2)
        result = refine_scope(*inputs, method="limited_reference")
        self.assertEqual((result["target"], result["scope"], result["mode"], result["start"]),
                         ("Meadow Bridge", "bridge", ["foot"], "2026-10-05"))
        a, b = result["anchors"]["spatial_attachment"]["support_span"]
        self.assertEqual(text[a:b], "Meadow Bridge")

    def test_named_side_preserves_parent_scope_and_does_not_guess_compass(self):
        text = "Pedestrian access along the Elm Street side of Market Plaza will be closed."
        inputs = fixture(text, "Market Plaza", "will be closed", scope="area")
        result = refine_scope(*inputs, method="governed")
        self.assertEqual((result["target"], result["scope"], result["side"]), ("Market Plaza", "area", "elm_street"))

    def test_rejects_nearby_bridge_and_intersection(self):
        for text, site in [("Work near Meadow Bridge will be closed to traffic.", "Meadow Bridge"),
                           ("Near the intersection of Oak Street and Birch Road, Main Street will be closed.", "Oak Street"),
                           ("The approach to Meadow Bridge will be closed.", "Meadow Bridge")]:
            with self.subTest(text=text):
                inputs = fixture(text, site, "will be closed")
                self.assertNotEqual(refine_scope(*inputs, method="lexical"), inputs[-1])
                self.assertEqual(refine_scope(*inputs, method="limited_reference"), inputs[-1])

    def test_bridge_street_is_not_bridge_and_bounds_are_not_discarded(self):
        for inputs in (fixture("Old Bridge Street will be closed.", "Old Bridge", "will be closed"),
                       fixture("Oak Street at the intersection of Oak Street and Birch Road will be closed.",
                               "Oak Street and Birch Road", "will be closed", segment=["Birch Road", "Fir Street"])):
            self.assertEqual(refine_scope(*inputs, method="limited_reference"), inputs[-1])
