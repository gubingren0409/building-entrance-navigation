"""Observe an actual Cambridge minutes fetch in the optional Demo advisory."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright


def probe(root, output, chromium):
    output.mkdir(parents=True, exist_ok=True)
    log = output / "service.log"
    command = [sys.executable, "-B", str(root / "demo/start.py"), "--quiet", "--walk", "--port", "0",
               "--walk-weekly-minutes", "--walk-state", str(output / "notices.sqlite3")]
    with log.open("wb") as stream:
        service = subprocess.Popen(command, cwd=root, stdout=stream, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 25
            base = None
            while service.poll() is None and time.monotonic() < deadline:
                match = re.search(r"http://127\.0\.0\.1:\d+", log.read_text(encoding="utf-8", errors="replace"))
                if match:
                    base = match[0]
                    break
                time.sleep(.25)
            if base is None:
                raise RuntimeError("The local app did not start")
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=str(chromium) if chromium else None)
                page = browser.new_page(viewport={"width": 1440, "height": 960}, locale="en-US")
                page_errors = []
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                nav = page.goto(base + "/walk", wait_until="domcontentloaded")
                item = page.locator("#sources li").filter(has_text="Cambridge construction minutes")
                page.wait_for_function("""() => [...document.querySelectorAll('#sources li')].some(
                    li => li.textContent.includes('Cambridge construction minutes') &&
                    !li.textContent.includes('checking'))""", timeout=65000)
                item.evaluate("li => {li.closest('details').open = true;}")
                response = page.request.get(base + "/walk/status")
                data = response.json()
                advisory = data["weekly_minutes"]
                result = {"observed_at": datetime.now(timezone.utc).isoformat(), "walk_http": nav.status,
                          "status_http": response.status, "advisory": advisory, "dom_text": item.inner_text(),
                          "href": item.locator("a").get_attribute("href"), "page_errors": page_errors,
                          "routing_revision": data["revision"], "routing_events": data["events"],
                          "routing_restrictions": data["restriction_lines"],
                          "other_notice_refresh_pending": data.get("notice_refresh_pending")}
                page.screenshot(path=str(output / "weekly_minutes_in_demo.png"), full_page=True)
                browser.close()
        finally:
            if service.poll() is None:
                service.terminate()
                service.wait(timeout=8)
    (output / "weekly_minutes_browser.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    assert result["walk_http"] == result["status_http"] == 200 and not result["page_errors"], result
    assert advisory["status"] == "PARSED", result
    assert advisory["activation"] is None and not advisory["clears_previous_restrictions"], result
    assert result["href"] == advisory["report_url"], result
    assert not advisory["archived"] or "archived report" in result["dom_text"], result
    assert not advisory["checked_at"] or "Checked" in result["dom_text"], result
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    probe(Path(__file__).resolve().parents[1], args.output.resolve(), args.chromium)
