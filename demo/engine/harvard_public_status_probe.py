"""Verify current public-source ingestion separately from the historical speed trial."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

from harvard_live import LiveNavigation


def check_status(options):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from start import Handler, ThreadingHTTPServer

    class ProbeHandler(Handler):
        def walking(self):
            return live

        def log_message(self, *_):
            pass

    with TemporaryDirectory(prefix="harvard_public_source_probe_") as temporary:
        live = LiveNavigation(**options, notice_state_path=Path(temporary) / "official.sqlite3")
        # Let the source check finish before closing its own SQLite state and listener.
        live.refresh()
        with ThreadingHTTPServer(("127.0.0.1", 0), ProbeHandler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/walk/status", timeout=5) as response:
                    sources = json.load(response)
                x, y = live.nav.graph.positions[4503189159]
                request = {"x": x, "y": y, "building": "morgan_gate", "identity": "visitor", "step_free": False}
                body = Request(base + "/walk/plan", data=json.dumps(request).encode(),
                               headers={"Content-Type": "application/json"})
                with urlopen(body, timeout=5) as response:
                    plan = json.load(response)
            finally:
                server.shutdown()
                worker.join()
                live.notice_state.close()
    return {"classification": "Real service clock and publisher access; example visitor request; field status unobserved",
            "historical_replay": False, "route_suffix_reuse": False, "request_local_binding": True,
            "source_status": sources, "request": request, "plan": plan}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk_graph", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("yard_connector", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    options = {"crosswalk_network": args.crosswalk_graph.resolve(), "campus_sources": args.campus.resolve(),
               "jfk_network": args.jfk.resolve(), "yard_connector": args.yard_connector.resolve()}
    output = args.output.resolve()
    result = check_status(options)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(result["source_status"]["evaluated_at"], len(result["source_status"]["sources"]), result["plan"]["status"])
