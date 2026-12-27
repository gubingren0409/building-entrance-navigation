"""Discover newly listed official notices relevant to the local pedestrian graph."""
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import parse_qsl, quote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import re

from harvard_notices import NY
from harvard_sources import MAX_BYTES


DPW_INDEX = ("DPW_INDEX", "https://www.cambridgema.gov/departments/publicworks/news")
INDEXES = (
    DPW_INDEX,
    ("TRANSPORT_INDEX", "https://www.cambridgema.gov/departments/transportation/news"),
    ("HUPD_INDEX", "https://www.hupd.harvard.edu/news"),
    ("LIBRARY_INDEX", "https://library.harvard.edu/about/news"),
)
LOCATION = re.compile(
    r"Harvard (?:Yard|Square)|Super Crosswalks|Tercentenary Theatre|Lamont|Widener|Houghton|"
    r"Bow Street|Quincy Street|(?:Johnston|Solomon|Dexter|Morgan|Wadsworth) Gate", re.I
)
AFFECTS = re.compile(r"clos|reopen|pedestrian|sidewalk|crosswalk|detour|access|evacuat|construction|timely warning", re.I)
ARTICLE = re.compile(r"/news/\d{4}[-/]\d{2}[-/]", re.I)
CAMBRIDGE_NEWS = re.compile(r"/departments/(publicworks|transportation)/news/?", re.I)
CAMBRIDGE_ITEM = re.compile(
    r"/sitecore/content/home(?P<article>/departments/(?P<department>publicworks|transportation)"
    r"/news/\d{4}/(?:0[1-9]|1[0-2])/[\w’'-]+)", re.I,
)


def discovered_notice_id(url):
    return "notice-" + sha256(url.encode()).hexdigest()[:10]


class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.href = None
        self.anchor_text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.anchor_text = []

    def handle_data(self, text):
        if self.href:
            self.anchor_text.append(text)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append((self.href," ".join(" ".join(self.anchor_text).split())))
            self.href = None


def article_links(base_url, html):
    links = Anchors()
    links.feed(html)
    candidates = {}
    origin = urlsplit(base_url)
    for href, title in links.links:
        address = article_address(base_url, origin, href)
        if address is None:
            continue
        searchable = title + " " + urlsplit(address).path.replace("-", " ")
        if LOCATION.search(searchable) and AFFECTS.search(searchable):
            candidates[address] = title
    return candidates


def article_address(base_url, origin, href):
    """Resolve a dated publisher article or a Cambridge index detail link."""
    if any(ord(char) < 32 or ord(char) == 127 for char in href):
        return None
    try:
        url = urlsplit(urljoin(base_url, href))
        port = 443 if url.port is None else url.port
        origin_port = 443 if origin.port is None else origin.port
        if (url.scheme != "https" or url.hostname != origin.hostname or
                port != origin_port or url.username is not None or url.password is not None):
            return None
    except ValueError:
        return None
    if ARTICLE.search(url.path):
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))

    department = CAMBRIDGE_NEWS.fullmatch(origin.path)
    if origin.hostname != "www.cambridgema.gov" or not department:
        return None
    if url.path.casefold() != origin.path.rstrip("/").casefold() + "/detail":
        return None
    try:
        arguments = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True, encoding="utf-8", errors="strict")
    except ValueError:
        return None
    if len(arguments) != 1 or arguments[0][0] != "path":
        return None
    article = CAMBRIDGE_ITEM.fullmatch(arguments[0][1])
    if not article or article["department"].casefold() != department[1].casefold():
        return None
    return urlunsplit((origin.scheme, origin.netloc, quote(article["article"].lower(), safe="/"), "", ""))


def discover(index):
    label, url = index
    row = {"id":label,"url":url,"checked_at":datetime.now(NY),"claims":[]}
    try:
        req = Request(url,headers={"User-Agent":"UniversityWalkingResearch/1.0"})
        with urlopen(req,timeout=12) as response:
            if index == DPW_INDEX and response.url != url:
                raise ValueError("The Cambridge Public Works news index redirected to another URL")
            raw = response.read(MAX_BYTES+1)
            charset = response.headers.get_content_charset() or "utf8"
            if len(raw)>MAX_BYTES or response.headers.get_content_type()!="text/html":
                raise ValueError("Unexpected notice index response")
        articles = article_links(url,raw.decode(charset,errors="replace"))
        row["status"] = "FETCHED"
        row["hash"] = sha256(raw).hexdigest()
        row["article_count"] = len(articles)
        return row, list(articles.items())[:4]
    except (OSError,ValueError,LookupError) as error:
        row.update(status="UNAVAILABLE",error=str(error))
        return row, []
