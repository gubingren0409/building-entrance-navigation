"""Pair normal two-source walking refreshes with and without evidence retention."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.error import HTTPError

from harvard_notice_archive import export_archive
from harvard_warm_notice_trial import ACTIVE, ENDED, ArchivedResponse, RecordedNotice


class PublisherBytes(RecordedNotice):
    def __init__(self, args, state):
        super().__init__(args, state)
        receipt = json.loads((args.kiosk / "kiosk_receipt.json").read_bytes())
        body = (args.kiosk / receipt["html"]).read_bytes()
        assert sha256(body).hexdigest() == receipt["sha256"]
        kiosk = {"id": "KIOSK_PROJECT", "url": receipt["url"], "project_updates": True}
        self.walk.sources = [self.calendar, self.spec, kiosk]
        self.originals = {self.spec["url"]: self.body, kiosk["url"]: body}
        self.available = True
        self.drift = False

    def get_response(self, request, **_):
        url = request.full_url
        if not self.available:
            raise HTTPError(url, 503, "Controlled archive retrieval failure", None, None)
        body = self.originals[url]
        if self.drift:
            body += b"\n<!-- Controlled markup drift with no change to the published schedule. -->"
        return ArchivedResponse(body, url)


def replay(args, retain, durable_export):
    with TemporaryDirectory(prefix="harvard-publisher-") as temporary:
        database = Path(temporary) / "state.sqlite3"
        feed = PublisherBytes(args, database)
        feed.walk.notice_state.capture_brattle = retain
        observations = {}
        try:
            with feed.transport():
                for key, when in (("before_window", ACTIVE.replace(hour=6)), ("within_window", ACTIVE),
                                  ("unchanged_markup_drift", ACTIVE.replace(minute=1)), ("after_end_503", ENDED),
                                  ("after_window_read", ENDED.replace(minute=2))):
                    feed.clock, feed.available, feed.drift = when, key != "after_end_503", key == "unchanged_markup_drift"
                    started = perf_counter()
                    feed.walk.refresh()
                    elapsed = perf_counter() - started
                    route = feed.route()
                    assert route["status"] == "ROUTE", route
                    observations[key] = {
                        "refresh_seconds": elapsed, "route": route["route"], "native_arc_ids": route["native_arc_ids"],
                        "entrance": route["door"]["node"], "distance_m": route["distance_m"],
                        "revision": route["source_status"]["revision"], "revalidate_at": route["revalidate_at"],
                        "masked_ids": sorted({arc for line in route["source_status"]["restriction_lines"] for arc in line["native_arc_ids"]}),
                    }
            feed.walk.notice_state.close()
            output = durable_export if durable_export else Path(temporary) / "export"
            manifest = export_archive(database, output)
            keys = [(row["source_url"], row["phase"], row["digest"]) for row in manifest["receipts"]]
            if retain:
                assert manifest["documents"] == 2 and len(keys) == 6
                assert all(sha256(feed.originals[url]).hexdigest() == digest for url, _, digest in keys)
            else:
                assert manifest["documents"] == 0 and keys == []
            return {"steps": observations, "archive_documents": manifest["documents"],
                    "archive_receipts": len(keys), "sqlite_bytes": database.stat().st_size}
        finally:
            feed.walk.notice_state.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("crosswalks", "campus", "jfk", "yard", "detour", "kiosk", "output"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--pairs", type=int, default=6)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    comparisons = []
    for trial in range(args.pairs):
        arms = {}
        for retain in ((False, True) if trial % 2 == 0 else (True, False)):
            label = "with_archive" if retain else "without_archive"
            arms[label] = replay(args, retain, args.output / "publisher_export" if retain and not trial else None)
        for step, before in arms["without_archive"]["steps"].items():
            after = arms["with_archive"]["steps"][step]
            assert {k: v for k, v in before.items() if k != "refresh_seconds"} == {
                k: v for k, v in after.items() if k != "refresh_seconds"}
        comparisons.append(arms)
    summary = {
        name: {step: median(pair[name]["steps"][step]["refresh_seconds"] for pair in comparisons)
               for step in comparisons[0][name]["steps"]}
        for name in ("without_archive", "with_archive")
    }
    result = {"transport_calendar_and_clock_controlled": True, "field_state_observed": False,
              "paired_refresh_p50_seconds": summary, "pairs": comparisons}
    (args.output / "paired_archive_trial.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
