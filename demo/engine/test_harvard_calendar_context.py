"""Guard the year source separately from the action that owns a date."""
from unittest import TestCase

from harvard_calendar_context import compile_with_calendar_context, indices
from test_harvard_indexed_evidence import doc, roles


def notice(text, issued="2026-05-01", **fields):
    return {**doc(text, published_on=None), "document_date": issued, **fields}


def infer(item, policy="supported", **fields):
    lines, legacy, broad, supported, proposals = indices(item)
    frame = roles(event_line=1, site_line=1, mode_line=1, bounds_line=1, **fields)
    value, reason = compile_with_calendar_context(item, lines, legacy, broad, supported, frame, policy)
    if reason:
        raise AssertionError(reason)
    return value, proposals


class YearContextTest(TestCase):
    def test_public_issue_date_donates_year_only(self):
        item = notice("Aster Street will close on May 7 at 8 a.m.")
        lines, legacy, broad, supported, proposals = indices(item)
        self.assertEqual(list(legacy), ["T1"])
        self.assertEqual(broad["T1"], legacy["T1"])
        self.assertEqual(supported["T2"]["value"], "2026-05-07")
        self.assertEqual(proposals[0]["donors"][0]["date"], "2026-05-01")
        row, _ = infer(item, start_date="T2", start_clock="T1")
        self.assertEqual(row["start"], "2026-05-07T08:00:00-04:00")
        self.assertIsNone(row["end"])
        self.assertFalse(row["usable_as_live_update"])

    def test_no_concrete_relative_date_from_non_publication_date(self):
        item = notice("Aster Street will close tomorrow morning.")
        self.assertEqual(indices(item)[-1], [])
        self.assertIsNone(infer(item)[0]["start"])

    def test_current_date_never_supplies_unknown_year(self):
        self.assertEqual(indices(notice("Aster Street will close May 7.", issued=None))[-1], [])

    def test_context_from_month_heading_requires_same_month(self):
        item = notice("Aster Street will close May 7 and Pine Street will close July 8.\nMay 2026", issued=None)
        proposals = indices(item)[-1]
        self.assertEqual([(row["day"], row["assessment"]) for row in proposals],
                         [("2026-05-07", "supported_year_source"), ("2026-07-08", "outside_supported_notice_window")])

    def test_cross_year_remains_unknown_under_gating(self):
        item = notice("Aster Street will close on January 4.", issued="2026-12-30")
        value, proposals = infer(item, start_date="T1")
        self.assertIsNone(value["start"])
        self.assertEqual(proposals[0]["assessment"], "outside_supported_notice_window")
        self.assertEqual(infer(item, "broad", start_date="T1")[0]["start"], "2026-01-04")

    def test_explicit_year_survives_conflicting_issue_date(self):
        item = notice("Aster Street will close January 4, 2027.", issued="2026-12-30")
        row, proposals = infer(item, start_date="T1")
        self.assertEqual(proposals, [])
        self.assertEqual(row["start"], "2027-01-04")

    def test_two_disagreeing_year_donors_do_not_override_explicit_result(self):
        item = notice("Aster Street will close May 7.\nMay 2024", issued="2026-05-01")
        row, proposals = infer(item, start_date="T1")
        self.assertIsNone(row["start"])
        self.assertEqual(proposals[0]["assessment"], "conflicting_year_context")

    def test_unparsed_literal_year_is_not_replaced(self):
        item = notice("Aster Street will close May 7 2026.")
        row, proposals = infer(item, start_date="T1")
        self.assertIsNone(row["start"])
        self.assertEqual(proposals[0]["assessment"], "literal_unparsed_year_requires_verification")

    def test_posting_date_anchor_is_not_the_start(self):
        item = notice("Posted May 1; Aster Street will close on May 7.")
        row, proposals = infer(item, start_date="T1")
        self.assertIsNone(row["start"])
        self.assertEqual(proposals[0]["assessment"], "date_is_alternate_or_metadata")
        self.assertEqual(infer(item, start_date="T2")[0]["start"], "2026-05-07")

    def test_activity_date_without_a_sentence_break_is_still_withheld(self):
        item = notice("The festival begins May 4, Aster Street will close on May 7.")
        wrong, _ = infer(item, start_date="T1")
        right, _ = infer(item, start_date="T2")
        self.assertIsNone(wrong["start"])
        self.assertEqual(wrong["calendar_context"]["start_date"]["owner"], "different_activity_or_metadata")
        self.assertEqual(right["start"], "2026-05-07")

    def test_date_owned_by_another_restriction_is_withheld(self):
        item = notice("Pine Street will close on May 4, Aster Street will close for filming on May 7.")
        row, _ = infer(item, event_quote="will close for filming", start_date="T1")
        self.assertIsNone(row["start"])
        self.assertEqual(row["calendar_context"]["start_date"]["owner"], "competing_access_action")

    def test_unsupported_host_is_not_an_official_context(self):
        item = notice("Aster Street will close on May 7.", url="https://harvard.edu.example.test/updates")
        self.assertEqual(indices(item)[-1], [])
