"""Check the heading evidence independently of model behavior."""
from datetime import date
from unittest import TestCase

from harvard_archive_scope import archive_scope, compile_structural, html_regions
from harvard_calendar_context import indices
from test_harvard_indexed_evidence import doc, roles


def page(body):
    return f'<main><div id="tabs-1">{body}</div><div id="tabs-2">May 2027</div></main>'


def span(text, value):
    lower = text.index(value)
    return lower, lower + len(value)


def replay(html, month="April 2018", when="Wednesday, May 16th.", **metadata):
    text = f"{month}\n{when}\nDuring this work, Aster Street will close."
    item = {**doc(text, published_on=None), **metadata}
    lines, legacy, broad, supported, proposals = indices(item)
    proposal_map = {record["token"]: record for record in proposals}
    regions, _ = html_regions(html)
    frame = roles(event_line=3, site_line=3, mode_line=3, bounds_line=3, start_date="T1")
    return compile_structural(item, lines, legacy, broad, supported, proposal_map, frame, regions)[0]


class ArchiveAuthorityTest(TestCase):
    def test_nested_heading_can_inherit_the_prior_month(self):
        value = replay(page("<h2>April 2018</h2><p>Wednesday, May 16<sup>th</sup>.</p>"
                            "<h3>During this work, Aster Street will close.</h3>"))
        self.assertEqual(value["start"], "2018-05-16")
        proof = value["archive_title_scope"]["start_date"]
        self.assertEqual(proof["heading"], "April 2018")
        self.assertEqual(proof["status"], "verified_structural_scope")
        self.assertFalse(value["usable_as_live_update"])

    def test_horizontal_break_stops_title_scope_even_in_the_same_month(self):
        value = replay(page("<h2>May 2018</h2><p>Unrelated update.</p><hr/>"
                            "<p>Wednesday, May 16th.</p><p>During this work, Aster Street will close.</p>"),
                       month="May 2018")
        self.assertIsNone(value["start"])
        self.assertEqual(value["archive_title_scope"]["start_date"]["status"], "archival_scope_not_uniquely_proven")

    def test_following_neighbor_title_cannot_govern_previous_notice(self):
        value = replay(page("<h2>Earlier work notice</h2><p>Wednesday, May 16th.</p>"
                            "<p>During this work, Aster Street will close.</p><hr/><h2>April 2018</h2>"))
        self.assertIsNone(value["start"])

    def test_same_text_under_competing_month_headings_is_ambiguous(self):
        phrase = "<p>Wednesday, May 16th.</p><p>During this work, Aster Street will close.</p>"
        value = replay(page("<h2>April 2018</h2>" + phrase + "<h2>May 2019</h2>" + phrase))
        self.assertIsNone(value["start"])

    def test_unrelated_action_is_not_bound_by_project_title(self):
        regions, _ = html_regions(page("<h2>April 2018</h2><p>Festival begins May 16.</p>"
                                       "<h2>May 2018</h2><h3>Aster Street will close.</h3>"))
        text = "Festival begins May 16. […] Aster Street will close."
        self.assertEqual(archive_scope(regions, text, span(text, "May 16"), span(text, "will close"),
                                       date(2018, 4, 1))[1], "archival_scope_not_uniquely_proven")

    def test_signed_document_date_does_not_need_chapter_title(self):
        value = replay(page("<p>Wednesday, May 16th.</p><p>During this work, Aster Street will close.</p>"),
                       document_date="2018-05-15")
        self.assertEqual(value["start"], "2018-05-16")
        self.assertNotIn("archive_title_scope", value)

    def test_month_title_does_not_supply_the_previous_january(self):
        value = replay(page("<h2>December 2018</h2><p>Tuesday, January 1.</p>"
                            "<p>During this work, Aster Street will close.</p>"),
                       month="December 2018", when="Tuesday, January 1.")
        self.assertIsNone(value["start"])
        self.assertEqual(value["archive_title_scope"]["start_date"]["status"], "outside_same_year_adjacent_months")

    def test_duplicate_source_panes_fail_closed(self):
        regions, outcome = html_regions(page("<h2>April 2018</h2>") + page("<h2>May 2018</h2>"))
        self.assertEqual(regions, [])
        self.assertEqual(outcome, "ambiguous_or_incomplete_source_pane")
