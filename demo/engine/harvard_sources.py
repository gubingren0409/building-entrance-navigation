"""Download versioned official statements and extract their text.

The acquisition log records failed requests and never substitutes historical
versions for a failed live request. Files are retained locally for reproducibility.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
from email.message import Message
from pathlib import Path
from urllib.request import Request, urlopen
import argparse
import json
import re


MANIFEST = Path(__file__).resolve().parents[1] / "harvard_sources.json"
MAX_BYTES = 8_000_000
BLOCK_TAGS = {"article", "br", "div", "li", "main", "p", "section", "h1", "h2", "h3", "h4", "td", "th", "tr"}


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip += 1
        if tag in BLOCK_TAGS and not self.skip:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip = max(0, self.skip - 1)
        if tag in BLOCK_TAGS and not self.skip:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

    def text(self):
        return "\n".join(
            clean for line in "".join(self.parts).splitlines()
            if (clean := re.sub(r"\s+", " ", line).strip())
        )


def read_playwright_html(url, *, timeout=5000):
    """Read a public HTML publisher URL without following redirects."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        raise OSError("The public web client is unavailable") from error
    try:
        with sync_playwright() as client:
            context = client.request.new_context()
            response = context.get(url, timeout=timeout, max_redirects=0)
            if response.status != 200 or response.url != url or response.headers.get("cf-mitigated") == "challenge":
                raise ValueError(f"Unexpected public source response ({response.status})")
            header = Message()
            header["Content-Type"] = response.headers.get("content-type", "application/octet-stream")
            length = response.headers.get("content-length")
            if header.get_content_type() != "text/html" or (length is not None and int(length) > MAX_BYTES):
                raise ValueError("Unexpected public source format")
            body = response.body()
    except Error as error:
        raise OSError("The public web client could not read this source") from error
    if len(body) > MAX_BYTES:
        raise ValueError("Public source response too large")
    return body, header.get_content_charset() or "utf8"


def collect(source, folder):
    checked = datetime.now(timezone.utc).isoformat()
    row = {**source, "checked_at": checked}
    try:
        request = Request(source["url"], headers={"User-Agent": "UniversityWalkingResearch/1.0"})
        with urlopen(request, timeout=15) as response:
            html = response.read(MAX_BYTES + 1)
            if len(html) > MAX_BYTES:
                raise ValueError("Response too large")
            charset = response.headers.get_content_charset() or "utf-8"
            row.update(final_url=response.url, content_type=response.headers.get_content_type())
        if row["content_type"] != "text/html":
            raise ValueError("Unexpected source content type")
        parser = PageText()
        parser.feed(html.decode(charset, errors="replace"))
        text = parser.text()
        if len(text) < 200:
            raise ValueError("No usable page text")
        digest = sha256(html).hexdigest()
        stem = f"{source['id']}-{digest}"
        (folder / (stem + ".html")).write_bytes(html)
        (folder / (stem + ".txt")).write_text(text, encoding="utf8")
        row.update(status="FETCHED", sha256=digest, text=stem + ".txt")
    except (OSError, ValueError, LookupError) as error:
        row.update(status="FAILED", error=str(error))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--only", choices=[r["id"] for r in json.loads(MANIFEST.read_bytes())], nargs="+")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    sources = json.loads(MANIFEST.read_bytes())
    if args.only:
        sources = [r for r in sources if r["id"] in args.only]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda item: collect(item, args.output), sources))
    (args.output / "receipt.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    for row in rows:
        print(row["id"], row["status"], row.get("error", ""))


if __name__ == "__main__":
    main()
