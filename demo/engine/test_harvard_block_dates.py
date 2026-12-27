"""Exercise date supply without involving a model or the blind sources."""
from unittest import TestCase

from harvard_block_dates import compile_supplied_frame, dated_regions, supplied_packet
from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from test_harvard_indexed_evidence import doc, roles


def page(body):
    return f'<main><div id="tabs-1">{body}</div></main>'


def prepare(text, html, **meta):
    item = {**doc("Project archive\n" + text, published_on=None), **meta}
    return item, supplied_packet(item, dated_regions(page(html))[0])


class DateSupplyTest(TestCase):
    def test_from_verified_block_only_appends_source_day(self):
        text = "October 11, 2018\nOctober 3, 2018\nStarting Thursday October 4, Aster Street will close."
        item, packet = prepare(text, '<hr><strong>October 11, 2018</strong><p>Separate works.</p>'
                               '<hr><strong>October 3, 2018</strong>'
                               '<p>Starting Thursday October 4, Aster Street will close.</p>')
        lines, legacy, supplied, supported, proof, _, _ = packet
        baseline = enriched_packet(item)[2]
        self.assertEqual({key: supplied[key] for key in baseline}, baseline)
        self.assertEqual(supplied["T3"]["value"], "2018-10-04")
        self.assertEqual(proof[-1]["context_source"]["published_day"], "2018-10-03")
        frame = roles(event_line=4, site_line=4, mode_line=4, bounds_line=4, start_date="T3")
        claim, _ = compile_with_calendar_context(item, lines, legacy, supplied, supported, frame, "supported")
        self.assertEqual(claim["start"], "2018-10-04")
        self.assertFalse(claim["usable_as_live_update"])

    def test_stop_at_divider_with_no_date_heading_afterward(self):
        _, packet = prepare("October 3, 2018\nStarting October 4, Aster Street will close.",
                            '<h2>October 3, 2018</h2><p>Earlier planned works.</p>'
                            '<hr/><p>Starting October 4, Aster Street will close.</p>')
        self.assertEqual(packet[4][0]["assessment"], "no_unique_dated_notice_block")
        self.assertEqual(len(packet[2]), 1)

    def test_title_correctly_rejects_wrong_year_at_year_boundary(self):
        _, packet = prepare("December 29, 2023\nAster Street will close on January 3.",
                            '<h2>December 29, 2023</h2><p>Aster Street will close on January 3.</p>')
        self.assertEqual(packet[4][0]["assessment"], "outside_same_year_issue_horizon")

    def test_local_weekday_blocks_wrong_donor_year(self):
        _, packet = prepare("October 3, 2019\nOn Thursday October 4, Aster Street will close.",
                            '<h2>October 3, 2019</h2><p>On Thursday October 4, Aster Street will close.</p>')
        self.assertEqual(packet[4][0]["assessment"], "literal_weekday_disagrees")

    def test_inline_work_milestone_is_not_a_heading(self):
        _, packet = prepare("October 4, Aster Street will close.",
                            '<p>Work began in <strong>September 25, 2018</strong>.</p>'
                            '<p>October 4, Aster Street will close.</p>')
        self.assertEqual(packet[4][0]["assessment"], "no_unique_dated_notice_block")

    def test_wrong_action_still_fails_ownership_after_date_supplied(self):
        text = "October 3, 2018\nThe festival begins October 4; Aster Street will close on October 5."
        html = '<h2>October 3, 2018</h2><p>The festival begins October 4; Aster Street will close on October 5.</p>'
        item, packet = prepare(text, html)
        lines, legacy, supplied, supported, _, _, _ = packet
        self.assertEqual(supplied["T2"]["value"], "2018-10-04")
        for atom, expected in (("T2", None), ("T3", "2018-10-05")):
            frame = roles(event_line=3, site_line=3, mode_line=3, bounds_line=3, start_date=atom)
            claim, _ = compile_with_calendar_context(item, lines, legacy, supplied, supported, frame, "supported")
            self.assertEqual(claim["start"], expected)

    def test_duplicate_body_or_incomplete_raw_pane_is_not_authority(self):
        text = "Thursday October 4, Aster Street will close."
        _, packet = prepare(text, '<h2>October 2, 2017</h2><p>' + text + '</p>'
                            '<h2>October 3, 2018</h2><p>' + text + '</p>')
        self.assertEqual(packet[4][0]["assessment"], "no_unique_dated_notice_block")
        self.assertEqual(dated_regions('<div id="tabs-1"><h2>October 3, 2018</h2>')[0], [])

    def test_relative_words_do_not_get_a_new_calendar_year(self):
        _, packet = prepare("Aster Street will close tomorrow.",
                            '<h2>October 3, 2018</h2><p>Aster Street will close tomorrow.</p>')
        self.assertEqual(packet[4], [])
        self.assertEqual(packet[2], {})

    def test_selected_date_is_rejected_when_it_comes_from_a_different_notice(self):
        opening = "October 1, 2018\nOctober 2\nOctober 3, 2018\nStarting Thursday October 4, Aster Street will close."
        html = ('<h2>October 1, 2018</h2><p>October 2</p><hr/><h2>October 3, 2018</h2>'
                '<p>Starting Thursday October 4, Aster Street will close.</p>')
        item, packet = prepare(opening, html)
        lines, legacy, supplied, supported, _, _, _ = packet
        blocks = dated_regions(page(html))[0]
        for selected, expected in (("T3", None), ("T4", "2018-10-04")):
            frame = roles(event_line=5, site_line=5, mode_line=5, bounds_line=5, start_date=selected)
            claim, _ = compile_supplied_frame(item, lines, legacy, supplied, supported, frame, blocks)
            self.assertEqual(claim["start"], expected)
            self.assertEqual(claim["notice_block_dates"]["start_date"]["same_notice_as_action"], expected is not None)
