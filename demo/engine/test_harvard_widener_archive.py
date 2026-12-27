from datetime import datetime
import unittest

from harvard_live import LiveNavigation, active_release_ends, locally_applicable_claims, widener_archive_source
from harvard_navigation import WIDENER_MAIN
from harvard_notices import Claim, NY


ARCHIVE = "https://news.harvard.edu/gazette/story/2002/10/in-brief-37/"
REOPEN = "https://news.harvard.edu/gazette/story/2003/04/main-entrance-first-floor-of-widener-library-reopens-april-14/"
CURRENT = "https://library.harvard.edu/libraries/widener/about/accessibility"
NOW = datetime(2026, 12, 26, 12, tzinfo=NY)


class WidenerArchiveTest(unittest.TestCase):
    def test_known_archive_path_is_recognized_with_query_or_without_slash(self):
        self.assertTrue(widener_archive_source(ARCHIVE.rstrip("/") + "?ref=archive"))
        self.assertTrue(widener_archive_source(REOPEN))
        self.assertTrue(widener_archive_source(
            "https://www.thecrimson.com/article/2002/10/24/dazed-and-confused-in-widener-library/"))
        self.assertFalse(widener_archive_source(CURRENT))

    def test_archived_closure_never_masks_widener_arcs(self):
        old = Claim("widener:door:main", "CLOSE", "widener", "door", "foot", "announced",
                    datetime(2002, 10, 19, tzinfo=NY), None, "day", "Entrance renovation", None, (),
                    ARCHIVE, NOW, datetime(2002, 10, 10, tzinfo=NY), 0, 0)
        service = LiveNavigation()
        service.accept_refresh(({"id": "E02", "url": ARCHIVE, "checked_at": NOW,
                                 "status": "FETCHED", "claims": (old,)},))
        state, _ = service.snapshot(NOW)
        self.assertFalse(state.closed_arcs)
        self.assertFalse(state.closed_doors)
        current = locally_applicable_claims(
            "Widener Library's main entrance will close on December 26, 2026 for renovations.", CURRENT, NOW)
        service.accept_refresh(({"id": "current", "url": CURRENT, "checked_at": NOW,
                                 "status": "FETCHED", "claims": tuple(current)},))
        state, _ = service.snapshot(NOW)
        self.assertEqual(state.closed_doors, {WIDENER_MAIN})
        self.assertTrue(state.closed_arcs)

    def test_archived_release_cannot_restore_a_current_route(self):
        self.assertEqual(active_release_ends({(NOW, None): (NOW, REOPEN)}, NOW), [])
        self.assertEqual(active_release_ends({(NOW, None): (NOW, CURRENT)}, NOW), [None])
