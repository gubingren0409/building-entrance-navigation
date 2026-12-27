"""Equivalent active masks can share a routing revision, with full evidence kept."""
from datetime import datetime, timedelta
from unittest import TestCase

from harvard_crosswalk_network import DISCOVERED_BRATTLE
from harvard_live import event_revision_rows
from harvard_notices import NY


E06 = "https://www.cambridgema.gov/departments/publicworks/news/2026/09/harvardsquaresupercrosswalkimprovements"
KIOSK = "https://www.cambridgema.gov/departments/publicworks/cityprojects/2021/harvardsquarekioskandplaza"
ACTIVE = datetime(2026, 10, 1, 10, tzinfo=NY)
BASE = {"source": E06, "target": "crosswalks", "scope": "crosswalk", "mode": "foot", "action": "CLOSE",
        "key": "crosswalks:crosswalk", "phase": "announced", "precision": "minute", "permission": None,
        "start": ACTIVE.isoformat(), "end": (ACTIVE + timedelta(hours=5)).isoformat(),
        "reason": "Crosswalk resurfacing", "gates": []}
MIRROR = {**BASE, "source": KIOSK, "observed_at": ACTIVE.isoformat(), "evidence_start": 106}


class DuplicateBrattle(TestCase):
    def test_active_two_source_evidence_has_one_routing_signature(self):
        source_signatures = event_revision_rows([BASE, MIRROR])
        folded = event_revision_rows([MIRROR, BASE], fold_brattle=True)
        self.assertEqual(len(source_signatures), 2)
        self.assertEqual(folded, event_revision_rows([BASE], fold_brattle=True))
        self.assertEqual(folded, event_revision_rows([MIRROR], fold_brattle=True))
        self.assertEqual(MIRROR["source"], KIOSK)

    def test_discovered_article_uses_the_same_reviewed_binding(self):
        new = {**BASE, "source": E06 + "-follow-up", "target": DISCOVERED_BRATTLE}
        self.assertEqual(event_revision_rows([new, BASE], fold_brattle=True),
                         event_revision_rows([BASE], fold_brattle=True))

    def test_no_equivalence_for_unreviewed_or_changed_route_inputs(self):
        for change in ({"end": (ACTIVE + timedelta(hours=6)).isoformat()}, {"phase": "stale_pending_release", "end": None},
                       {"reason": "Emergency work"}, {"action": "REOPEN"}, {"mode": "motor_vehicle"},
                       {"source": E06 + "-unverified-copy"}, {"scope": "sidewalk"}):
            with self.subTest(change=change):
                self.assertEqual(len(event_revision_rows([BASE, {**MIRROR, **change}], fold_brattle=True)), 2)
