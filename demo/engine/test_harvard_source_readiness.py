"""Check the public-window authority, durable review, and cold-start ordering."""
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from harvard_live import HOURS_URL, LiveNavigation
from harvard_notices import NY
from harvard_public_yard import VISITOR_SOURCE_ID, VISITOR_URL, parse_visit_period


NOW = datetime(2026, 12, 26, 12, tzinfo=NY)
CORE = {"id": "E06", "url": "https://www.cambridgema.gov/news/2026/09/fixture", "claims": [], "calendar": None}
INDEX = {"id": "DPW_INDEX", "url": "https://www.cambridgema.gov/departments/publicworks/news",
         "status": "FETCHED", "claims": [], "calendar": None, "checked_at": NOW}
WINDOW = ("The Harvard University Visitor Center is closed for winter recess from December 24 through January 3. "
          "During this time Harvard Yard remains open to the public.")


def core(observed=NOW, available=True):
    return {**CORE, "status": "FETCHED" if available else "UNAVAILABLE", "checked_at": observed}


def visit(text=WINDOW, observed=NOW, available=True):
    base = {"id": VISITOR_SOURCE_ID, "url": VISITOR_URL, "checked_at": observed,
            "status": "FETCHED" if available else "UNAVAILABLE"}
    if available:
        return {**base, "claims": [], "calendar": None, "hash": sha256(text.encode()).hexdigest(),
                "visit_public_window": parse_visit_period(text)}
    return base


class SourceReadinessTests(unittest.TestCase):
    def test_current_calendar_can_refuse_closed_library_without_releasing_startup(self):
        with TemporaryDirectory() as temp:
            service = LiveNavigation(notice_state_path=Path(temp) / "state.sqlite")
            revision = service.snapshot(NOW)[1]["revision"]
            published = Event()
            settle = Event()
            service.sources = [CORE, {"id": "D01", "url": HOURS_URL}]
            original = service.fixed_rows

            def fetch(source):
                if source["id"] == "D01":
                    hours = {"houghton": [], "lamont": [(NOW, NOW + timedelta(hours=5))]}
                    return {**source, "status": "FETCHED", "checked_at": NOW, "claims": [],
                            "calendar": (NOW.date(), hours)}
                if not settle.wait(5):
                    raise TimeoutError("The other source did not settle")
                return core()

            def fixed_rows(tasks, kiosk):
                published.set()
                return original(tasks, kiosk)

            query = {"x": 325720, "y": 4693440, "identity": "harvard_id"}
            try:
                with patch("harvard_live.INDEXES", ()), patch("harvard_live.check_source", fetch), \
                     patch.object(service, "fixed_rows", fixed_rows):
                    thread = Thread(target=lambda: service.refresh(workers=2))
                    thread.start()
                    try:
                        self.assertTrue(published.wait(3))
                        closed = service.plan({**query, "building": "houghton"}, now=NOW)
                        self.assertEqual(closed["status"], "BUILDING_CLOSED")
                        self.assertNotIn("route", closed)
                        self.assertEqual(closed["source_status"]["revision"], revision)
                        self.assertTrue(closed["source_status"]["notice_refresh_pending"])
                        for other in ("lamont", "widener", "yard_entry"):
                            self.assertEqual(service.plan({**query, "building": other}, now=NOW)["status"],
                                             "NOTICE_REFRESH_PENDING")
                    finally:
                        settle.set()
                        thread.join(6)
                self.assertFalse(service.snapshot(NOW)[1]["notice_refresh_pending"])
            finally:
                service.notice_state.close()

    def test_scoped_dates_and_irrelevant_closure_text(self):
        self.assertEqual(parse_visit_period("Information desk opens at 9 AM\n" + WINDOW), "12-24/01-03")
        self.assertIsNone(parse_visit_period(WINDOW.replace("open to the public", "closed to the public")))
        self.assertIsNone(parse_visit_period(WINDOW.replace("December 24", "December 34")))
        self.assertIsNone(parse_visit_period(WINDOW + "\n" + WINDOW.replace("January 3", "January 2")))

    def test_public_match_alone_does_not_unlock_cold_start(self):
        with TemporaryDirectory() as temp:
            service = LiveNavigation(notice_state_path=Path(temp) / "state.sqlite")
            try:
                service.accept_refresh((core(available=False), INDEX, visit()))
                status = service.snapshot(NOW)[1]
                self.assertTrue(status["notice_refresh_pending"])
                self.assertEqual(status["yard_access"]["public_source_check"]["status"], "PUBLISHED_DATES_MATCH")
                service.accept_refresh((core(), INDEX, visit()))
                self.assertFalse(service.snapshot(NOW)[1]["notice_refresh_pending"])
            finally:
                service.notice_state.close()

    def test_saved_contradiction_holds_and_matching_dates_do_not_churn_route_revision(self):
        with TemporaryDirectory() as temp:
            db = Path(temp) / "state.sqlite"
            service = LiveNavigation(notice_state_path=db)
            recovered = None
            try:
                service.accept_refresh((core(),))
                before = service.snapshot(NOW)[1]
                service.accept_refresh((core(), visit()))
                confirmed = service.snapshot(NOW)[1]
                self.assertEqual(before["revision"], confirmed["revision"])
                later = NOW + timedelta(seconds=1)
                service.accept_refresh((core(later), visit(WINDOW.replace("January 3", "January 2"), later)))
                conflict = service.snapshot(later)[1]
                self.assertNotEqual(conflict["revision"], confirmed["revision"])
                self.assertFalse(conflict["yard_access"]["public_access_posted"])
                self.assertEqual(conflict["yard_access"]["entry_gates"], confirmed["yard_access"]["entry_gates"])
                service.notice_state.close()

                recovered = LiveNavigation(notice_state_path=db)
                latest = later + timedelta(seconds=1)
                recovered.accept_refresh((core(latest), visit(observed=latest, available=False)))
                held = recovered.snapshot(latest)[1]
                self.assertEqual(conflict["revision"], held["revision"])
                self.assertEqual(held["yard_access"]["public_source_check"]["status"], "REVIEW_REQUIRED")
                self.assertFalse(held["yard_access"]["public_access_posted"])

                after = latest + timedelta(seconds=1)
                recovered.accept_refresh((core(after), visit(observed=after)))
                self.assertEqual(confirmed["revision"], recovered.snapshot(after)[1]["revision"])
            finally:
                service.notice_state.close()
                if recovered:
                    recovered.notice_state.close()

    def test_retry_publishes_complete_fixed_batch_while_index_is_in_flight(self):
        with TemporaryDirectory() as temp:
            service = LiveNavigation(notice_state_path=Path(temp) / "state.sqlite")
            service.sources = [{"id": "E06", "url": CORE["url"]}, {"id": VISITOR_SOURCE_ID, "url": VISITOR_URL}]
            service.accept_refresh((core(available=False), INDEX, visit()))
            self.assertTrue(service.snapshot(NOW)[1]["notice_refresh_pending"])
            fixed = Event()
            index = Event()
            allow_fixed = Event()
            allow_index = Event()
            first_commit = Event()
            writes = []
            errors = []
            original = service.accept_refresh

            def fetch(spec):
                if spec["id"] == VISITOR_SOURCE_ID:
                    fixed.set()
                    if not allow_fixed.wait(5):
                        raise TimeoutError("fixed fixture did not settle")
                    return visit(observed=NOW + timedelta(seconds=1))
                return core(NOW + timedelta(seconds=1))

            def discover(_):
                index.set()
                if not allow_index.wait(5):
                    raise TimeoutError("directory fixture did not settle")
                return INDEX, []

            def accept(rows):
                original(rows)
                writes.append([row["id"] for row in rows])
                first_commit.set()

            def refresh():
                try:
                    service.refresh(workers=3)
                except Exception as error:
                    errors.append(error)

            try:
                with patch("harvard_live.INDEXES", ((INDEX["id"], INDEX["url"]),)), \
                        patch("harvard_live.check_source", fetch), patch("harvard_live.discover", discover), \
                        patch.object(service, "accept_refresh", accept):
                    thread = Thread(target=refresh)
                    thread.start()
                    try:
                        self.assertTrue(fixed.wait(3))
                        self.assertTrue(index.wait(3))
                        self.assertFalse(first_commit.is_set())
                        allow_fixed.set()
                        self.assertTrue(first_commit.wait(3))
                        self.assertEqual(writes, [["E06", VISITOR_SOURCE_ID]])
                        self.assertFalse(service.snapshot(NOW + timedelta(seconds=1))[1]["notice_refresh_pending"])
                    finally:
                        allow_fixed.set()
                        allow_index.set()
                        thread.join(6)
                self.assertFalse(errors)
                self.assertEqual(writes[-1], ["E06", VISITOR_SOURCE_ID, INDEX["id"]])
            finally:
                service.notice_state.close()


if __name__ == "__main__":
    unittest.main()
