"""Focused regressions for risk-bearing navigation and source refresh behavior."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta

from harvard_live import LiveNavigation, calendar_today, locally_applicable_claims
from harvard_discovery import article_links
from harvard_navigation import State
from harvard_notices import Claim, NY
from harvard_replanning import Overlay, Query, Replanner
from harvard_structured import interpret


class HarvardRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = LiveNavigation()
        cls.graph = cls.live.nav.graph

    def test_disconnected_source_does_not_release_theatre(self):
        live = self.live
        clock = datetime(2026, 10, 30, 18, 34, tzinfo=NY)
        prior = clock - timedelta(minutes=8)
        event = Claim("theatre:area", "CLOSE", "theatre", "area", "foot", "announced",
                      prior - timedelta(minutes=26), prior + timedelta(minutes=4), "minute",
                      "Drone flight", None, (), "https://example.org", prior, None, 0, 25)
        live.last_good = {"E08": {"checked_at": prior, "claims": [event]}}
        live.rows = ({"id": "E08", "checked_at": clock, "status": "UNAVAILABLE"},)
        state, _ = live.snapshot(clock)
        self.assertTrue(state.active_candidate_area)
        self.assertFalse(state.theatre_boundary_applied)
        self.assertIn("An applicable notice could not be refreshed.", state.uncertain)
        outcome = live.nav.plan(*self.graph.positions[688404542], "lamont", "harvard_id", state,
                                preferred=11038367331, experimental_doors=(11038367331,))
        self.assertEqual(outcome["status"], "UNVERIFIED_CLOSURE_BOUNDARY")

    def test_reopening_invalidates_legal_but_longer_route(self):
        nav = self.live.nav
        start = self.graph.bind(*self.graph.positions[688404542])
        query = Query(start, frozenset({11038367331}), profile="test")
        opt = Replanner(self.graph, astar=True, joint=True, reuse=True)
        blocked, hit = opt.route(query, Overlay(nav.theatre_arcs))
        self.assertFalse(hit)
        result, hit = opt.route(query, Overlay())
        self.assertFalse(hit)
        self.assertLess(result.meters, blocked.meters)
        other = next(a.id for a in self.graph.arcs if a.id not in result.edges)
        kept, hit = opt.route(query, Overlay(frozenset({other})))
        self.assertTrue(hit)
        self.assertEqual(kept, result)

    def test_unrelated_reopening_does_not_lift_known_door_closure(self):
        now = datetime(2026, 10, 30, 18, 34, tzinfo=NY)
        closing = Claim("widener:door:main", "CLOSE", "widener", "door", "foot", "announced",
                        now-timedelta(hours=2), None, "minute", "Entrance renovation",
                        None, (), "https://news.harvard.edu/a", now, None, 0, 14)
        later = replace(closing, action="REOPEN", start=now-timedelta(minutes=15))
        self.assertIn(8723387673, self.live.nav.state([closing, replace(later, reason="Different event")], now).closed_doors)
        self.assertIn(8723387673, self.live.nav.state([closing, replace(later, source="https://another.harvard.edu")], now).closed_doors)
        self.assertNotIn(8723387673, self.live.nav.state([closing, later], now).closed_doors)

    def test_false_building_scope_is_not_preserved(self):
        text = ("March 3, 2026\nThe visiting scholar registration office in Widener Library "
                "will close on March 8, 2026. Other library services continue.")
        claims = interpret(text, "http://example.org")
        self.assertFalse(any(c.scope == "building" for c in claims))
        self.assertTrue(any(c.scope == "service" and c.target == "widener" for c in claims))

    def test_bounded_multiday_yard_rule_applies_after_first_day(self):
        now = datetime(2026, 12, 25, 10, tzinfo=NY)
        event = Claim("yard:yard_entry", "LIMIT_ENTRY", "yard", "yard_entry", "foot", "announced",
                      now-timedelta(days=7), now+timedelta(days=10), "minute", "Winter recess", None,
                      (), "https://accessibility.harvard.edu/campus-access", now, None, 0, 25)
        self.assertIn(event,self.live.nav.state([event],now).events)

    def test_http_success_without_parsed_claims_keeps_known_restriction(self):
        live = self.live
        live.last_good = {}
        now = datetime(2026, 10, 30, 18, 10, tzinfo=NY)
        dose = Claim("theatre:area", "CLOSE", "theatre", "area", "foot", "announced",
                     now-timedelta(minutes=10), now+timedelta(minutes=20), "minute",
                     "Drone flight", None, (), "https://example.org", now, None, 0, 25)
        live.accept_refresh(({"id":"E08","status":"FETCHED","checked_at":now,"claims":[dose]},))
        live.accept_refresh(({"id":"E08","status":"FETCHED","checked_at":now,"claims":[]},))
        state, source = live.snapshot(now)
        self.assertEqual(source["sources"][0]["status"],"UNRESOLVED_UPDATE")
        self.assertTrue(state.active_candidate_area)

    def test_timeless_replacement_does_not_release_a_timed_restriction(self):
        live = LiveNavigation()
        now = datetime(2026,10,30,18,10,tzinfo=NY)
        prior = Claim("theatre:area","CLOSE","theatre","area","foot","announced",
                      now-timedelta(minutes=10),now+timedelta(minutes=20),"minute",
                      "Drone flight",None,(),"https://example.org",now,None,0,25)
        live.accept_refresh(({"id":"E08","status":"FETCHED","checked_at":now,"claims":[prior]},))
        ambiguous = replace(prior,start=None,end=None)
        live.accept_refresh(({"id":"E08","status":"FETCHED","checked_at":now,"claims":[ambiguous]},))
        self.assertTrue(live.snapshot(now)[0].active_candidate_area)

    def test_failed_refresh_does_not_release_multiday_yard_at_nominal_end(self):
        live = LiveNavigation()
        now = datetime(2027,1,4,6,1,tzinfo=NY)
        old = Claim("yard:yard_entry","LIMIT_ENTRY","yard","yard_entry","foot","announced",
                    now-timedelta(days=10),now-timedelta(minutes=1),"minute","Winter recess",
                    None,(),"https://example.org",now-timedelta(minutes=10),None,0,25)
        live.last_good = {"E05":{"checked_at":old.observed_at,"claims":[old]}}
        live.rows = ({"id":"E05","checked_at":now,"status":"UNAVAILABLE"},)
        state, _ = live.snapshot(now)
        self.assertEqual(state.events[0].phase,"stale_pending_release")

    def test_wrong_calendar_day_is_unknown(self):
        html = '<table><tr><th class="s-lc-h-today-h">Dec 24 Thursday</th></tr></table>'
        with self.assertRaises(ValueError):
            calendar_today(html, datetime(2026, 12, 25, 9, tzinfo=NY))

    def test_previous_day_overnight_interval_is_retained(self):
        html = ('<table><tr><th></th><th>Dec 24 Thursday</th>'
                '<th class="s-lc-h-today-h">Dec 25 Friday</th></tr>'
                '<tr><td>Lamont Library</td><td>9am – 2am</td>'
                '<td class="s-lc-h-today">Closed</td></tr></table>')
        now = datetime(2026, 12, 25, 1, tzinfo=NY)
        _, periods = calendar_today(html, now)
        self.assertTrue(any(a <= now < b for a,b in periods["lamont"]))
        self.assertFalse(any(a <= now + timedelta(hours=1) < b for a,b in periods["lamont"]))

    def test_route_can_overlap_closure_that_starts_after_departure(self):
        now = datetime(2026,10,30,17,58,tzinfo=NY)
        model = self.live.nav.plan(*self.graph.positions[688404542],"lamont","harvard_id",State(),
                                  preferred=11038367331,experimental_doors=(11038367331,))
        later = {"target":"theatre","mode":"foot","action":"CLOSE",
                 "start":(now+timedelta(minutes=2)).isoformat(),
                 "end":(now+timedelta(minutes=32)).isoformat()}
        self.assertEqual(self.live.upcoming_conflict(model["route"],[later],now),later)
        nearby = self.live.nav.plan(*self.graph.positions[389962296],"lamont","harvard_id",State(),
                                   preferred=8723387678,experimental_doors=(8723387678,))
        self.assertIsNone(self.live.upcoming_conflict(nearby["route"],[later],now))

    def test_discovery_excludes_external_and_off_scope_articles(self):
        base = "https://library.harvard.edu/about/news"
        html = ('<a href="/about/news/2026-01-10/widener-access">Widener access</a>'
                '<a href="https://example.org/news/2026-01-10/widener-access">Widener access</a>'
                '<a href="/about/news/2026-01-10/non-local">Some other building will close</a>')
        self.assertEqual(list(article_links(base,html)),
                         ["https://library.harvard.edu/about/news/2026-01-10/widener-access"])

    def test_room_closure_does_not_create_building_guard(self):
        text = "The Poetry Room in Lamont Library will be closed from May 29 to Sept. 10."
        out = locally_applicable_claims(text,"https://library.harvard.edu",datetime(2026,5,1,tzinfo=NY))
        self.assertFalse(any(c.scope == "building" for c in out))


if __name__ == "__main__":
    unittest.main()
