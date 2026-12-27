"""Targeted checks for unsupported inference and field-aware scoring."""
import unittest

from harvard_evidence_verifier import candidate_bundle
from harvard_field_scoring import canonical, compare_fields, paired, same_object


class EvidenceGate(unittest.TestCase):
    def test_through_traffic_does_not_claim_motor_vehicle_mode(self):
        event="Birch Street closed to all through traffic on July 18."
        item={"text":event,"published_on":"2026-07-12"}
        claims,rejected=candidate_bundle(item,[{
            "action":"CLOSE","target":"Birch Street","scope":"road_segment",
            "event_quote":event,"target_quote":"Birch Street","mode":["motor_vehicle"],
            "mode_quote":"all through traffic","start":"2026-07-18","start_quote":"July 18",
        }])
        self.assertFalse(rejected)
        self.assertEqual(claims[0]["direction"],"through")
        self.assertEqual(claims[0]["mode"],[])
        self.assertEqual(claims[0]["start"],"2026-07-18")
        self.assertFalse(claims[0]["usable_as_live_update"])

    def test_intervals_and_adjacent_dates(self):
        event="The Oak Library will be closed December 24 through December 26."
        item={"text":event,"published_on":"2026-12-01"}
        claims,_=candidate_bundle(item,[{
            "action":"CLOSE","target":"Oak Library","scope":"building","event_quote":event,
            "target_quote":"Oak Library","start":"2026-12-24","start_quote":"December 24",
            "end":"2026-12-27","end_quote":"December 24 through December 26",
            "end_kind":"after_inclusive_day",
        }])
        self.assertEqual((claims[0]["start"],claims[0]["end"]),("2026-12-24","2026-12-27"))

    def test_unknown_year_is_not_filled_from_observation(self):
        event="The Oak Library reopens on April 1."
        claims,_=candidate_bundle({"text":event},[{
            "action":"REOPEN","target":"Oak Library","scope":"building","event_quote":event,
            "target_quote":"Oak Library","start":"2027-04-01","start_quote":"April 1",
        }])
        self.assertIsNone(claims[0]["start"])

    def test_unrelated_target_does_not_gain_venue_claim(self):
        event="The visiting scholars office will close on April 1."
        item={"text":"Oak Library is open today. "+event}
        result,_=candidate_bundle(item,[{
            "action":"CLOSE","target":"Oak Library","scope":"building","event_quote":event,
            "target_quote":"The visiting scholars office",
        }])
        self.assertFalse(result)

    def test_duplicate_evidence_cannot_validate_an_action(self):
        snippet="Brick Street will close."
        claims,rejected=candidate_bundle({"text":snippet+" "+snippet},[{
            "action":"CLOSE","target":"Brick Street","scope":"road_segment",
            "event_quote":snippet,"target_quote":"Brick Street",
        }])
        self.assertFalse(claims)
        self.assertTrue(rejected)

    def test_same_object_preserves_exact_side_and_bounds(self):
        reference=canonical({
            "action":"CLOSE","target":"Massachusetts Avenue","scope":"sidewalk","side":"north",
            "segment":["Oak Street","Brick Street"],"mode":["foot"],"strict_eligible":True,
        },reference=True)
        estimate=canonical({
            "action":"close","target":"Mass Ave North Sidewalk between Brick Street and Oak Street",
            "scope":"sidewalk","mode":"foot",
        })
        self.assertTrue(same_object(reference,estimate))
        self.assertFalse(compare_fields(reference,estimate))
        bad={**estimate,"side":"south"}
        self.assertFalse(same_object(reference,bad))
        self.assertEqual(paired([reference,reference],[estimate]),((0,[]),None))


if __name__=="__main__":
    unittest.main()
