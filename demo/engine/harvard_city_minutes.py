"""Read the Harvard entity's rows from Cambridge construction meeting minutes."""
from dataclasses import dataclass
import re

from harvard_notices import first_date


@dataclass(frozen=True)
class PrintedLine:
    page: int
    bounds: tuple
    text: str
    bold_prefix: str


def printed_lines(page):
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", ()):
            spans = line["spans"]
            text = " ".join("".join(item["text"] for item in spans).split())
            if not text:
                continue
            prefix = []
            for item in spans:
                if item["text"].strip() and not item["flags"] & 16:
                    break
                prefix.append(item["text"])
            yield PrintedLine(page.number + 1, tuple(line["bbox"]), text, " ".join("".join(prefix).split()))


def rows_from_pdf(raw):
    import pymupdf

    saw_universities = active = finished = False
    rows = []
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        header = document[0].get_text()
        match = re.search(r"\bDATE\s*:\s*([^\n]+)", header, re.I)
        meeting = first_date(match[1]) if match else None
        if not meeting or "CONSTRUCTION MEETING MINUTES" not in " ".join(header.upper().split()):
            raise ValueError("The document does not have a dated Cambridge minutes header")
        for page in document:
            lines = list(printed_lines(page))
            left = [item for item in lines if item.bounds[0] < .19 * page.rect.width]
            left.sort(key=lambda item: item.bounds[1])
            start, stop = (0 if active else page.rect.height), page.rect.height
            for item in left:
                label = item.text.upper()
                if not item.bold_prefix:
                    continue
                if label == "UNIVERSITY PROJECTS":
                    saw_universities = True
                if not active and saw_universities and label in {"HARVARD", "HARVARD UNIVERSITY"}:
                    active, start = True, item.bounds[1] - 4
                    continue
                if active and re.match(r"^(?:MIT\b|UTILITY COMPANIES\b|CITY DEPARTMENTS\b)", label):
                    finished, stop = True, item.bounds[1] - 4
                    break
            if active:
                right = (item for item in lines if item.bounds[0] >= .19 * page.rect.width
                         and start <= item.bounds[1] < stop)
                append_lines(rows, sorted(right, key=lambda item: item.bounds[1]))
            if finished:
                break
    if not rows or not finished:
        raise ValueError("The complete Harvard entity boundaries could not be recovered")
    return meeting, rows


def append_lines(rows, lines):
    for line in lines:
        length = len(line.bold_prefix)
        after_prefix = line.text[length:].strip()
        if length and (line.bold_prefix.endswith(("-", "–", "—")) or after_prefix.startswith(("-", "–", "—"))):
            label = line.bold_prefix.rstrip("-–— ")
            rows.append({"project": label, "lines": []})
            text = after_prefix.lstrip("-–— ")
        elif rows:
            text = line.text
        else:
            raise ValueError("Harvard minutes begin with an unidentified project row")
        if text:
            rows[-1]["lines"].append({"page": line.page, "bounds": line.bounds, "text": text})
