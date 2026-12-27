"""Risk cases for project sections and an official notice leaving its index."""
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harvard_live import LiveNavigation, active_brattle_source, additive_brattle_sources, restriction_version
from harvard_notices import Claim, NY
from harvard_project_feed import crosswalk_article, project_notices


NOW = datetime(2026, 12, 25, 13, tzinfo=NY)
INDEX = "https://www.cambridgema.gov/departments/publicworks/news"
ARTICLE = INDEX + "/2026/12/local-walk-update"
CLOSURE = Claim(
    "morgan_gate:gate", "CLOSE", "morgan_gate", "gate", "foot", "announced",
    NOW - timedelta(hours=1), NOW + timedelta(hours=2), "minute", "Maintenance",
    None, (), ARTICLE, NOW, None, 0, 1,
)
BRATTLE_URL = INDEX + "/2026/09/harvardsquaresupercrosswalkimprovements"
BRATTLE = replace(CLOSURE, key="crosswalks:crosswalk", target="crosswalks", scope="crosswalk",
                  source=BRATTLE_URL, end=NOW+timedelta(minutes=1))


def brattle_row(checked, claim=BRATTLE):
    return {"id": "E06", "url": BRATTLE_URL, "status": "FETCHED", "checked_at": checked, "claims": [claim]}


class SourceUpdates(unittest.TestCase):
    def setUp(self):
        self.live = LiveNavigation()
        self.live.sources = []
        self.checked = NOW
        self.linked = [(ARTICLE, "Walking update")]
        self.claims = [CLOSURE]
        self.source_id = "notice-" + sha256(ARTICLE.encode()).hexdigest()[:10]
        self.requests = []

    def test_current_brattle_claim_needs_its_exact_source_and_bounded_walking_scope(self):
        self.assertTrue(active_brattle_source(brattle_row(NOW), NOW))
        for claim in (replace(BRATTLE, source=ARTICLE), replace(BRATTLE, end=None),
                      replace(BRATTLE, mode="motor_vehicle"), replace(BRATTLE, precision="day"),
                      replace(BRATTLE, action="REOPEN")):
            self.assertFalse(active_brattle_source(brattle_row(NOW, claim), NOW))
        self.assertFalse(active_brattle_source(brattle_row(NOW), BRATTLE.end))

    def test_early_crosswalk_does_not_mix_in_a_reopening_or_override_prior_evidence(self):
        record = brattle_row(NOW)
        self.assertEqual(additive_brattle_sources([record], {}, {}, NOW), (record,))
        prior = brattle_row(NOW-timedelta(minutes=1), replace(BRATTLE, end=NOW+timedelta(minutes=5)))
        self.assertFalse(additive_brattle_sources([record], {"E06": prior}, {}, NOW))
        self.assertFalse(additive_brattle_sources([record], {"E06": record}, {}, NOW))
        releases = {restriction_version(BRATTLE): {(BRATTLE.start, None): (NOW, BRATTLE_URL)}}
        self.assertFalse(additive_brattle_sources([record], {}, releases, NOW))

    def test_fresh_before_end_brattle_receipt_does_not_confirm_release(self):
        self.live.accept_refresh((brattle_row(NOW),))
        after_end = BRATTLE.end + timedelta(seconds=1)
        state = self.live.snapshot(after_end)[1]
        self.assertEqual(state["events"][0]["phase"], "stale_pending_release")
        self.live.accept_refresh((brattle_row(after_end),))
        self.assertFalse(self.live.snapshot(after_end)[1]["events"])

    def test_crosswalk_article_uses_its_own_interval_not_unrelated_parking_hours(self):
        location = ("Asphalt work at the two Super Crosswalks between the Harvard Square Kiosk "
                    "and the Harvard Coop.")
        statement = "Both Super Crosswalks will be closed while this work is underway."
        text = "\n".join(("Parking restrictions October 1, 2026, from 7am to 3pm.", location,
                          "Work is scheduled for Friday, October 2, 2026, from 8am to noon.",
                          "Temporary Crosswalk Closures", statement))
        with self.assertRaises(ValueError):
            crosswalk_article(text, BRATTLE_URL, NOW)
        typed = crosswalk_article(text.replace("to noon", "to 1pm"), BRATTLE_URL, NOW)[0]
        self.assertEqual(typed.start, datetime(2026,10,2,8,tzinfo=NY))
        with self.assertRaises(ValueError):
            crosswalk_article(text.replace("to noon", "to 1pm").replace("the Harvard Coop", "another site"), BRATTLE_URL, NOW)

    def refresh(self):
        def discover(index):
            return {"id": index[0], "url": index[1], "status": "FETCHED",
                    "checked_at": self.checked, "claims": []}, self.linked

        def check(source):
            self.requests.append(source["url"])
            return {**source, "status": "FETCHED", "checked_at": self.checked, "claims": self.claims}

        with (
            patch("harvard_live.INDEXES", (("index", INDEX),)),
            patch("harvard_live.discover", discover),
            patch("harvard_live.check_source", check),
        ):
            self.live.refresh()
        return self.live.snapshot(self.checked)[1]

    def test_dropped_article_is_rechecked_through_explicit_restoration(self):
        closing = self.refresh()
        self.assertEqual(closing["events"][0]["target"], "morgan_gate")
        self.linked = []
        self.checked += timedelta(minutes=5)
        self.claims = [replace(CLOSURE, action="REOPEN", start=self.checked, end=None, observed_at=self.checked)]
        reopened = self.refresh()
        self.assertEqual(self.requests, [ARTICLE, ARTICLE])
        self.assertFalse(reopened["events"])
        self.assertNotEqual(closing["revision"], reopened["revision"])
        self.refresh()
        self.assertEqual(self.requests, [ARTICLE, ARTICLE])

    def test_dropped_pending_article_remains_visible_in_lookahead(self):
        self.claims = [replace(CLOSURE, start=NOW + timedelta(minutes=45), end=NOW + timedelta(hours=1))]
        self.assertEqual(len(self.refresh()["upcoming"]), 1)
        self.checked += timedelta(minutes=5)
        self.linked = []
        self.claims = []
        unresolved = self.refresh()
        self.assertEqual(unresolved["sources"][-1]["status"], "UNRESOLVED_UPDATE")
        self.assertEqual(len(unresolved["upcoming"]), 1)

    def test_empty_or_motor_only_update_does_not_release_a_walking_closure(self):
        self.refresh()
        self.linked = []
        self.checked = CLOSURE.end + timedelta(minutes=5)
        self.claims = []
        self.assertEqual(self.refresh()["events"][0]["phase"], "stale_pending_release")
        self.claims = [replace(CLOSURE, action="REOPEN", mode="motor_vehicle",
                               start=self.checked, end=None, observed_at=self.checked)]
        self.assertEqual(self.refresh()["events"][0]["phase"], "stale_pending_release")
        self.claims = [CLOSURE]
        self.assertFalse(self.refresh()["events"])
        self.assertEqual(self.live.last_good[self.source_id]["checked_at"], self.checked)
        self.refresh()
        self.assertEqual(self.requests, [ARTICLE] * 4)

    def test_project_keeps_work_list_and_adjacent_dated_notice_separate(self):
        html = (
            '<div id="tabs-1"><h2>December 2026:</h2><p>Week of December 21: plaza work.</p>'
            '<h2>Notice for October 1, 2026</h2>'
            '<p>On October 1, 2026, from 7am to 3pm, the Super Crosswalks will be closed.</p>'
            '<h2>Notice for September 9, 2026</h2><p>Motor traffic only.</p></div>'
            '<div id="tabs-2"><h2>Adjacent tab</h2></div>'
        )
        text, claims, count, needs_review = project_notices(html, ARTICLE, NOW)
        self.assertFalse(needs_review)
        self.assertEqual(count, 3)
        self.assertNotIn("Adjacent tab", text)
        self.assertEqual(len(claims), 1)
        claim = claims[0]
        self.assertEqual(claim.start, datetime(2026, 10, 1, 7, tzinfo=NY))
        self.assertIn("Super Crosswalks", text[claim.evidence_start:claim.evidence_end])
        self.assertFalse(claim.active(NOW))

    def test_missing_project_panel_is_not_a_successful_empty_update(self):
        with self.assertRaises(ValueError):
            project_notices("<h2>Unrelated response</h2>", ARTICLE, NOW)

    def test_same_section_parking_window_cannot_time_a_crosswalk_closure(self):
        opening = ('<div id="tabs-1"><h2>Notice issued September 30, 2026</h2>'
                   '<p>Parking restricted on October 1, 2026, from 7am to 3pm.</p>')
        _, untimed, _, _ = project_notices(opening + "<p>Super Crosswalks will be closed.</p></div>", ARTICLE, NOW)
        self.assertFalse(untimed)
        _, timed, _, _ = project_notices(
            opening + "<p>Super Crosswalks will be closed on October 3, 2026, from 11am to 1pm.</p></div>",
            ARTICLE, NOW,
        )
        self.assertEqual([claim.start for claim in timed], [datetime(2026, 10, 3, 11, tzinfo=NY)])

    def test_new_retrieval_receipt_alone_does_not_invalidate_the_route_revision(self):
        first = self.refresh()
        self.checked += timedelta(minutes=5)
        self.claims = [replace(CLOSURE, observed_at=self.checked, evidence_start=11, evidence_end=25)]
        second = self.refresh()
        self.assertEqual(first["revision"], second["revision"])
        self.assertNotEqual(first["events"], second["events"])
        self.checked += timedelta(minutes=5)
        self.claims = [replace(CLOSURE, end=CLOSURE.end + timedelta(hours=1), observed_at=self.checked)]
        self.assertNotEqual(second["revision"], self.refresh()["revision"])

    def test_page_rotation_accepts_new_restriction_without_refreshing_the_retained_one(self):
        newer = replace(CLOSURE, key="solomon_gate:gate", target="solomon_gate", end=NOW+timedelta(hours=4))
        self.refresh()
        self.checked += timedelta(minutes=5)
        self.claims = [newer]
        status = self.refresh()
        self.assertEqual(status["sources"][-1]["status"], "PARTIAL_UPDATE")
        self.assertEqual({event["target"] for event in status["events"]}, {"morgan_gate", "solomon_gate"})
        self.assertEqual(self.live.last_good[self.source_id]["retained_claims"], [(NOW, CLOSURE)])
        self.checked = CLOSURE.end + timedelta(minutes=1)
        status = self.refresh()
        self.assertEqual({event["target"]: event["phase"] for event in status["events"]},
                         {"morgan_gate": "stale_pending_release", "solomon_gate": "announced"})

    def test_an_earlier_start_covering_the_same_window_is_applied(self):
        self.claims = [replace(CLOSURE, start=NOW+timedelta(minutes=30))]
        self.assertFalse(self.refresh()["events"])
        self.checked += timedelta(minutes=1)
        self.claims = [replace(CLOSURE, start=self.checked, observed_at=self.checked)]
        accepted = self.refresh()
        self.assertEqual(accepted["sources"][-1]["status"], "FETCHED")
        self.assertEqual([event["start"] for event in accepted["events"]], [self.checked.isoformat()])
        self.assertFalse(accepted["upcoming"])

    def test_observation_order_uses_instant_during_repeated_local_hour(self):
        first_time = datetime(2026, 11, 1, 1, 50, tzinfo=NY, fold=0)
        second_time = datetime(2026, 11, 1, 1, 10, tzinfo=NY, fold=1)
        first = {"id": self.source_id, "url": ARTICLE, "status": "FETCHED", "checked_at": first_time,
                 "claims": [CLOSURE]}
        later = {**first, "checked_at": second_time, "claims": [replace(CLOSURE, observed_at=second_time)]}
        self.live.accept_refresh((first,))
        self.live.accept_refresh((later,))
        self.assertEqual(self.live.rows[0]["status"], "FETCHED")
        self.assertEqual(self.live.last_good[self.source_id]["checked_at"].timestamp(), second_time.timestamp())
        self.live.accept_refresh((first,))
        self.assertEqual(self.live.rows[0]["status"], "OUTDATED_ATTEMPT")

    def test_persistent_partial_update_cannot_make_an_unrelated_reopening(self):
        with TemporaryDirectory() as directory:
            state_file = Path(directory) / "notice.sqlite3"
            first = {"id": self.source_id, "url": ARTICLE, "status": "FETCHED", "checked_at": NOW, "claims": [CLOSURE]}
            newer = replace(CLOSURE, key="solomon_gate:gate", target="solomon_gate", observed_at=NOW+timedelta(minutes=1))
            later = {**first, "checked_at": NOW+timedelta(minutes=1), "claims": [newer]}
            nav = LiveNavigation(notice_state_path=state_file)
            nav.accept_refresh((first,))
            nav.accept_refresh((later,))
            nav.notice_state.close()
            restarted = LiveNavigation(notice_state_path=state_file)
            status = restarted.snapshot(later["checked_at"])[1]
            self.assertEqual({e["target"] for e in status["events"]}, {"morgan_gate", "solomon_gate"})
            self.assertEqual(restarted.last_good[self.source_id]["retained_claims"], [(NOW, CLOSURE)])
            remote_release = {**first, "id": "restored", "url": ARTICLE+"-recovery",
                              "checked_at": NOW+timedelta(minutes=2),
                              "claims": [replace(CLOSURE, action="REOPEN", start=NOW+timedelta(minutes=2), end=None,
                                                 source=ARTICLE+"-recovery")]}
            restarted.accept_refresh((remote_release,))
            status = restarted.snapshot(remote_release["checked_at"])[1]
            self.assertEqual([e["target"] for e in status["events"]], ["solomon_gate"])
            restarted.accept_refresh((first,))
            status = restarted.snapshot(remote_release["checked_at"])[1]
            self.assertEqual([e["target"] for e in status["events"]], ["solomon_gate"])
            restarted.notice_state.close()

    def test_stable_indexes_do_not_starve_later_sources(self):
        self.linked = [(f"{ARTICLE}/{n}", str(n)) for n in range(9)]
        self.claims = []
        self.refresh()
        self.assertEqual(len(self.requests), 6)
        self.checked += timedelta(minutes=5)
        self.refresh()
        self.assertEqual(len(self.requests), 12)
        self.assertEqual(set(self.requests), {url for url, _ in self.linked})

    def test_verified_restoration_survives_the_loss_of_its_separate_url(self):
        closing_url = {"id": "closed", "status": "FETCHED", "checked_at": NOW, "claims": [CLOSURE]}
        reopened = replace(CLOSURE, action="REOPEN", start=NOW, end=None, source=ARTICLE + "-reopened")
        restoration_url = {"id": "reopen", "status": "FETCHED", "checked_at": NOW, "claims": [reopened]}
        self.live.accept_refresh((closing_url, restoration_url))
        self.assertFalse(self.live.snapshot(NOW)[1]["events"])
        later = NOW + timedelta(minutes=1)
        self.live.accept_refresh(({**closing_url, "checked_at": later},))
        self.assertFalse(self.live.snapshot(later)[1]["events"])
        later = NOW + timedelta(minutes=2)
        fresh_closure = replace(CLOSURE, start=later, observed_at=later)
        self.live.accept_refresh(({**closing_url, "checked_at": later, "claims": [CLOSURE, fresh_closure]},))
        self.assertEqual([event["start"] for event in self.live.snapshot(later)[1]["events"]],
                         [later.isoformat()])

    def test_temporary_restoration_expires_with_both_publisher_layouts(self):
        end = NOW + timedelta(seconds=30)
        for same_url in (False, True):
            with self.subTest(same_url=same_url):
                live = LiveNavigation()
                closing = {"id": "closed", "status": "FETCHED", "checked_at": NOW, "claims": [CLOSURE]}
                live.accept_refresh((closing,))
                reopen = replace(CLOSURE, action="REOPEN", start=NOW, end=end,
                                 source=ARTICLE if same_url else ARTICLE + "-restoration")
                update = {**closing, "id": "closed" if same_url else "reopen", "claims": [reopen]}
                live.accept_refresh((update,) if same_url else (closing, update))
                self.assertFalse(live.snapshot(NOW + timedelta(seconds=29))[1]["events"])
                if not same_url:
                    live.accept_refresh(({**closing, "checked_at": end},))
                self.assertEqual(len(live.snapshot(end)[1]["events"]), 1)


if __name__ == "__main__":
    unittest.main()
