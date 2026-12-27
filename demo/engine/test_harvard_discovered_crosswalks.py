"""New Cambridge article URLs require precise and independent map evidence."""
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from harvard_crosswalk_network import DISCOVERED_BRATTLE, brattle_scope, dpw_news_article
from harvard_discovery import DPW_INDEX, article_links, discover, discovered_notice_id
from harvard_live import check_source, locally_applicable_claims
from harvard_notice_state import decode_payload, make_payload
from harvard_notices import NY
from harvard_project_feed import discovered_crosswalk_article
from harvard_warm_notice_trial import ArchivedResponse


DPW = DPW_INDEX[1]
URL = DPW + "/2026/10/controlled-crossing-reconstruction"
CHECKED = datetime(2026, 10, 1, 10, tzinfo=NY)
BODY = ("Both Super Crosswalks between the Harvard Square Kiosk and the Harvard Coop are closed on "
        "October 1, 2026, from 7am to 3pm for crosswalk reconstruction.")
HEADING = "<h1>Temporary Super Crosswalks closure</h1>"


class DiscoveredCrosswalks(TestCase):
    def test_publisher_detail_link_is_discoverable_without_the_square_name(self):
        path = "/sitecore/content/home/departments/publicworks/news/2026/10/controlled-crossing-reconstruction"
        html = f'<a href="/departments/publicworks/news/detail?path={path}">Super Crosswalks closed</a>'
        self.assertEqual(article_links(DPW, html), {URL: "Super Crosswalks closed"})

    def test_only_the_publisher_body_can_authorize_the_documented_crossings(self):
        notices = discovered_crosswalk_article(HEADING + f'<div class="newsContent"><p>{BODY}</p></div>', URL, CHECKED)
        [notice] = notices
        self.assertTrue(notice.active(CHECKED))
        self.assertEqual((notice.start.hour, notice.end.hour), (7, 15))
        self.assertEqual(notice.target, DISCOVERED_BRATTLE)
        self.assertTrue(brattle_scope(notice.source, notice.target, notice.scope, notice.mode, notice.action))
        for generic in locally_applicable_claims(BODY, URL, CHECKED):
            self.assertFalse(brattle_scope(generic.source, generic.target, generic.scope, generic.mode, generic.action))

    def test_near_matches_do_not_get_a_binding(self):
        revisions = (BODY.replace("Harvard Coop", "T station"), BODY.replace("Both", "One of the"),
                     BODY.replace("are closed", "are not closed"), BODY.replace("3pm", "3pm to vehicles only"),
                     BODY.replace("for crosswalk reconstruction", "if work proceeds"),
                     BODY.replace("from 7am to 3pm", "from 7am to noon"), BODY.replace("7am", "18am"),
                     BODY.replace("3pm", "6am"), BODY + " The work was postponed.",
                     BODY + "</p><p>Both Super Crosswalks remain open today.")
        for text in revisions:
            with self.subTest(text=text):
                html = HEADING + f'<div class="newsContent"><p>{text}</p></div>'
                self.assertFalse(discovered_crosswalk_article(html, URL, CHECKED))
        self.assertFalse(discovered_crosswalk_article(HEADING + f'<aside>{BODY}</aside><div class="newsContent">Other news</div>', URL, CHECKED))
        self.assertFalse(discovered_crosswalk_article(HEADING + f'<div class="newsContent">{BODY}</div>' * 2, URL, CHECKED))
        cancelled = f'<h1>Cancelled: Super Crosswalks closure</h1><div class="newsContent">{BODY}</div>'
        self.assertFalse(discovered_crosswalk_article(cancelled, URL, CHECKED))

    def test_route_authority_cannot_come_from_a_different_article_location(self):
        aliases = (URL.replace("www.cambridgema.gov", "www.cambridgema.gov:443"), URL + "?preview=1", URL + "#article",
                   URL.replace("/publicworks/", "/transportation/"), URL.replace("https:", "http:"),
                   URL.replace("www.cambridgema.gov", "reader@www.cambridgema.gov"))
        for source in aliases:
            with self.subTest(source=source):
                self.assertFalse(dpw_news_article(source))
                self.assertFalse(brattle_scope(source, DISCOVERED_BRATTLE, "crosswalk", "foot", "CLOSE"))

    def test_discovered_fetch_must_keep_the_same_canonical_url(self):
        source = {"id": discovered_notice_id(URL), "url": URL, "discovered": True, "discovered_by_dpw": True}
        body = (HEADING + f'<div class="newsContent">{BODY}</div>').encode()
        with patch("harvard_live.urlopen", return_value=ArchivedResponse(body, URL + "-redirect")):
            self.assertEqual(check_source(source)["status"], "UNAVAILABLE")
        with patch("harvard_live.urlopen", return_value=ArchivedResponse(body, URL)):
            row = check_source(source)
        self.assertEqual(row["status"], "FETCHED")
        self.assertEqual([notice.target for notice in row["claims"] if notice.key == "crosswalks:crosswalk"], [DISCOVERED_BRATTLE])
        with patch("harvard_live.urlopen", return_value=ArchivedResponse(body, URL)):
            from_another_index = check_source({**source, "discovered_by_dpw": False})
        self.assertTrue(all(c.target != DISCOVERED_BRATTLE for c in from_another_index["claims"]))

    def test_redirected_index_cannot_admit_routes(self):
        with patch("harvard_discovery.urlopen", return_value=ArchivedResponse(HEADING.encode(), DPW + "?other=1")):
            row, articles = discover(DPW_INDEX)
        self.assertEqual(row["status"], "UNAVAILABLE")
        self.assertEqual(articles, [])

    def test_recovered_route_binding_requires_provenance(self):
        html = HEADING + f'<div class="newsContent"><p>{BODY}</p></div>'
        claims = discovered_crosswalk_article(html, URL, CHECKED)
        source = {"id": discovered_notice_id(URL), "url": URL, "status": "FETCHED", "checked_at": CHECKED,
                  "discovered": True, "discovered_by_dpw": True, "claims": claims}
        restored, _ = decode_payload(make_payload({source["id"]: source}, {}))
        self.assertEqual(restored[source["id"]]["claims"], claims)
        for modified in ({**source, "discovered_by_dpw": False}, {**source, "id": "wrong-id"}):
            with self.subTest(source=modified["id"]):
                with self.assertRaises(ValueError):
                    decode_payload(make_payload({modified["id"]: modified}, {}))
