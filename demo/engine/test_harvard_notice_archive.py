"""Source receipts track verified windows without turning history into live evidence."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from harvard_live import reconcile_rows
from harvard_notice_archive import RESPONSE_BYTES, export_archive
from harvard_notice_state import CROSSWALK_REVIEW_REQUIRED, NoticeState, decode_payload, make_payload
from harvard_notices import Claim, NY


URL = "https://www.cambridgema.gov/departments/publicworks/news/2026/09/harvardsquaresupercrosswalkimprovements"
START = datetime(2026, 10, 1, 7, tzinfo=NY)
END = START.replace(hour=15)


def response(when, body=b"<p>Fixture</p>", state="FETCHED"):
    claim = Claim("crosswalks:crosswalk", "CLOSE", "crosswalks", "crosswalk", "foot", "announced", START, END,
                  "minute", "Fixture", None, (), URL, when, None, 0, 5)
    return {"id": "E06", "url": URL, "checked_at": when, "status": state, "claims": [claim],
            "hash": sha256(body).hexdigest(), RESPONSE_BYTES: (body, "utf-8", when + timedelta(milliseconds=20))}


def review(when):
    row = response(when, body=b"<p>Controlled revised schedule</p>", state=CROSSWALK_REVIEW_REQUIRED)
    row["crosswalk_disputed_windows"] = tuple(row.pop("claims"))
    row.pop(RESPONSE_BYTES)
    return row


class NoticeArchive(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(prefix="harvard-archive-test-")
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "state.sqlite3"
        self.state = NoticeState(self.path, capture_brattle=True)
        self.state.initialize()
        self.addCleanup(self.state.close)

    def store(self, *rows):
        return self.state.merge(lambda previous, releases: reconcile_rows(rows, previous, releases))

    def exported(self, name="export"):
        return export_archive(self.path, self.path.parent / name)

    def test_same_window_has_one_exact_receipt_per_phase(self):
        self.store(response(START - timedelta(minutes=5)))
        self.store(response(START))
        self.store(response(START + timedelta(minutes=1), b"<!-- same claim, different markup -->"))
        self.store(response(END, state="UNAVAILABLE"))
        self.store(response(END + timedelta(minutes=1)))
        manifest = self.exported()
        self.assertEqual(manifest["documents"], 1)
        self.assertEqual([row["phase"] for row in manifest["receipts"]],
                         ["before_window", "within_window", "after_window_read"])
        for row in manifest["receipts"]:
            self.assertEqual((self.path.parent / "export" / row["file"]).read_bytes(), b"<p>Fixture</p>")
            self.assertGreater(datetime.fromisoformat(row["read_completed_at"]), datetime.fromisoformat(row["observed_at"]))

    def test_only_an_accepted_prior_window_can_get_a_post_end_receipt(self):
        self.store(response(END + timedelta(minutes=1)))
        checked, _, _ = self.store(response(START))
        self.assertEqual(checked[0]["status"], "OUTDATED_ATTEMPT")
        self.assertEqual(self.exported()["receipts"], [])

    def test_archive_integrity_failure_keeps_routing_state_and_reports_capture_gap(self):
        self.store(response(START - timedelta(minutes=1)))
        damaged = {**response(START), "hash": "0" * 64}
        self.store(damaged)
        self.assertTrue(self.state.archive_warning)
        self.assertEqual(self.state.read_latest()[0]["E06"]["checked_at"], START)
        self.assertEqual([row["phase"] for row in self.exported()["receipts"]], ["before_window"])

    def test_post_end_receipt_can_record_a_changed_rain_date(self):
        self.store(response(START))
        checked = END + timedelta(minutes=1)
        row = response(checked, b"<p>Revised backup date</p>")
        row["claims"] = [replace(row["claims"][0], rain_date=(START + timedelta(days=2)).date())]
        self.store(row)
        manifest = self.exported()
        self.assertEqual([row["phase"] for row in manifest["receipts"]], ["within_window", "after_window_read"])
        self.assertEqual(manifest["documents"], 2)

    def test_review_only_survives_restart_without_closure_or_release_evidence(self):
        received = review(START)
        self.store(received)
        self.store({"id": "E06", "url": URL, "status": "UNAVAILABLE", "checked_at": START + timedelta(minutes=1)})
        restarted = NoticeState(self.path)
        rows, releases = restarted.initialize()
        stored = rows["E06"]
        self.assertEqual(stored["status"], CROSSWALK_REVIEW_REQUIRED)
        self.assertEqual(stored["crosswalk_disputed_windows"], received["crosswalk_disputed_windows"])
        self.assertEqual(stored["hash"], received["hash"])
        self.assertEqual(stored["claims"], [])
        self.assertEqual(releases, {})
        self.assertEqual(self.exported()["receipts"], [])

    def test_review_preserves_accepted_observation_even_when_fetch_fails(self):
        accepted = response(START)
        self.store(accepted)
        when = START + timedelta(minutes=1)
        self.store(review(when))
        self.store({"id": "E06", "url": URL, "status": "UNAVAILABLE", "checked_at": when + timedelta(minutes=1)})
        rows, releases = NoticeState(self.path).initialize()
        row = rows["E06"]
        self.assertEqual((row["status"], row["checked_at"], row["claims"]), ("FETCHED", START, accepted["claims"]))
        self.assertEqual(row["crosswalk_disputed_windows"], review(when)["crosswalk_disputed_windows"])
        self.assertFalse(releases)

    def test_finished_review_window_is_pruned_on_the_next_fetch_for_that_source(self):
        self.store(review(START))
        self.store({"id": "E06", "url": URL, "status": "UNAVAILABLE", "checked_at": END})
        self.assertEqual(NoticeState(self.path).initialize(), ({}, {}))

    def test_review_only_payload_cannot_supply_an_enforceable_claim_or_unreviewed_window(self):
        _, rows, releases = self.store(review(START))
        original = json.loads(make_payload(rows, releases))
        for field, value in (("mode", "motor_vehicle"), ("action", "REOPEN"), ("observed_at", None)):
            with self.subTest(field=field):
                payload = json.loads(json.dumps(original))
                payload["observations"][0]["crosswalk_disputed_windows"][0][field] = value
                with self.assertRaises(ValueError):
                    decode_payload(json.dumps(payload))
        row = original["observations"][0]
        row["claims"].append(row["crosswalk_disputed_windows"][0])
        with self.assertRaises(ValueError):
            decode_payload(json.dumps(original))

    def test_export_refuses_body_modified_under_valid_recorded_digest(self):
        self.store(response(START))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE brattle_documents SET body=?", (b"<p>Damaged</p>",))
        with self.assertRaises(ValueError):
            self.exported()
        self.assertFalse((self.path.parent / "export" / "publisher_receipts.json").exists())
