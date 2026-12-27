"""Independent clock tokens and anchor-ownership regression cases."""
from unittest import TestCase, main

from harvard_indexed_evidence import compile_frame, numbered_lines, temporal_tokens
from harvard_indexed_comparison import alias_context, alias_entity


def doc(text, published_on="2026-05-01"):
    return {"text":text,"published_on":published_on,"url":"https://www.cambridgema.gov/notices/fictional-fixture"}


def roles(**changes):
    return {
        "event_line":2,"site_line":2,"bounds_line":2,"mode_line":2,
        "action":"CLOSE","scope":"road_segment","site":"Aster Street","event_quote":"will close",
        "mode_quote":"","mode":[],"bounds":[],"side":"","direction":"","phase":"announced",
        "permission":"","permission_quote":"","start_date":"","start_clock":"","end_date":"","end_clock":"",
        "approximate":False,"venue_scope_detail":False,"end_relation":"explicit","relative_precision":"",
        **changes,
    }


def run(item, frame, **by_value):
    lines = numbered_lines(item["text"])
    tokens = temporal_tokens(item,lines)
    for field,value in by_value.items():
        candidates = [key for key,row in tokens.items() if row["value"]==value]
        assert len(candidates)==1,(field,candidates,tokens)
        frame[field] = candidates[0]
    return compile_frame(item,lines,tokens,frame)


class EvidenceRoles(TestCase):
    def test_shared_date_title_and_clock_include_complete_street_bounds(self):
        item = doc("May 7–8, 2026\nAster Street will close between Quartz Street and Flint Road from 6–11 p.m.")
        for day in (7,8):
            row,error = run(item,roles(bounds=["Quartz Street","Flint Road"]),
                            start_date=f"2026-05-0{day}",start_clock="18:00:00",end_clock="23:00:00")
            self.assertIsNone(error)
            self.assertEqual(row["start"],f"2026-05-0{day}T18:00:00-04:00")
            self.assertEqual(row["end"],f"2026-05-0{day}T23:00:00-04:00")
            self.assertEqual(row["segment"],["Quartz Street","Flint Road"])
            self.assertFalse(row["usable_as_live_update"])

    def test_party_clock_on_different_sentence_does_not_close_road(self):
        item = doc("May 7, 2026\nAster Street will close. Festival hours are from 2–4 p.m.")
        row,error = run(item,roles(),start_date="2026-05-07",start_clock="14:00:00",end_clock="16:00:00")
        self.assertIsNone(error)
        self.assertEqual(row["start"],"2026-05-07")
        self.assertIsNone(row["end"])
        self.assertIn("invalid_start_clock",row["uncertainty"])

    def test_explicit_overnight_window(self):
        item = doc("May 7, 2026\nAster Street will close overnight from 10 p.m. to 6 a.m.")
        row,_ = run(item,roles(end_relation="following_morning"),
                    start_date="2026-05-07",start_clock="22:00:00",end_clock="06:00:00")
        self.assertEqual(row["end"],"2026-05-08T06:00:00-04:00")

    def test_clock_without_date_does_not_emit_timestamp(self):
        item = doc("Notice\nAster Street will close overnight from 10 p.m. to 6 a.m.")
        row,_ = run(item,roles(end_relation="following_morning"),start_clock="22:00:00",end_clock="06:00:00")
        self.assertIsNone(row["start"])
        self.assertIsNone(row["end"])

    def test_vehicle_and_pedestrian_clauses_remain_distinct(self):
        item = doc("May 7, 2026\nAster Street will close to motor vehicles; pedestrians may still cross.")
        row,_ = run(item,roles(mode=["motor_vehicle","foot"],mode_quote="motor vehicles"),start_date="2026-05-07")
        self.assertEqual(row["mode"],["motor_vehicle"])
        conflicting,_ = run(item,roles(mode=["foot"],mode_quote="pedestrians"),start_date="2026-05-07")
        self.assertEqual(conflicting["mode"],[])

    def test_venue_layer_and_uncertain_duration(self):
        item = doc("Notice\nThe Larimar East Crosswalk will close for approximately four weeks.")
        row,_ = run(item,roles(site="Larimar East Crosswalk",scope="crosswalk",approximate=True,
                               relative_precision="approximate_duration"))
        self.assertEqual(row["precision"],"approximate_duration")
        self.assertEqual(row["mode_basis"],"facility_derived")
        self.assertIsNone(row["start"])

    def test_no_current_access_from_repeated_or_unanchored_name(self):
        row,reason = run(doc("Notice\nAster Street will close."),roles(site="Harbor Street"))
        self.assertIsNone(row)
        self.assertEqual(reason,"unbound_object_or_action")

    def test_source_alias_distinguishes_unique_and_ambiguous_suffixes(self):
        source = alias_context("Flint Road and Aster Street will close. Aster Avenue is open. Gerry's Landing Road is open.")
        self.assertEqual(alias_entity("Flint",source,True),"flint road")
        self.assertEqual(alias_entity("Aster",source,True),"aster")
        self.assertEqual(alias_entity("gerry s landing rd",source,True),"gerrys landing road")


if __name__ == "__main__":
    main()
