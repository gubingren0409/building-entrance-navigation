"""Publisher link forms observed on Cambridge's current departmental news pages."""
from html import escape
from urllib.parse import quote
import unittest

from harvard_discovery import article_links


TRANSPORT = "https://www.cambridgema.gov/departments/transportation/news"
DPW = "https://www.cambridgema.gov/departments/publicworks/news"
DETAIL_PATH = "/Departments/transportation/News/detail"
LOT_ARTICLE = "/departments/transportation/news/2026/10/lot2harvardsqclosed"
LOT_ITEM = "/sitecore/content/home" + LOT_ARTICLE
LOT_TITLE = "Lot 2 in Harvard Square to Close for Construction Through January 2027"


def link(href, title=LOT_TITLE):
    return f'<a href="{escape(href, quote=True)}">{escape(title)}</a>'


class CambridgeSitecoreDiscovery(unittest.TestCase):
    def test_actual_cambridge_detail_resolves_and_deduplicates_dated_url(self):
        forms = (DETAIL_PATH + "?path=" + LOT_ITEM,
                 DETAIL_PATH + "?path=" + quote(LOT_ITEM, safe=""), LOT_ARTICLE + "?source=index#map")
        got = article_links(TRANSPORT, "".join(link(form) for form in forms))
        self.assertEqual(got, {"https://www.cambridgema.gov" + LOT_ARTICLE: LOT_TITLE})

    def test_dpw_detail_remains_subject_to_the_campus_title_filter(self):
        # This reopened park is genuinely listed by Cambridge, but it is off this graph.
        href = ("/Departments/publicworks/news/detail?path=/sitecore/content/home/"
                "departments/publicworks/news/2026/12/linearparkscheduledtofullyreopendecember23")
        self.assertFalse(article_links(DPW, link(href, "Linear Park Scheduled to Fully Reopen December 23")))

    def test_ordinary_harvard_dated_links_are_unchanged(self):
        href = "/about/news/2026-01-10/widener-access?source=index#paragraph"
        expected = "https://library.harvard.edu/about/news/2026-01-10/widener-access"
        self.assertEqual(article_links("https://library.harvard.edu/about/news", link(href, "Widener Access")),
                         {expected: "Widener Access"})

    def test_rejects_non_cambridge_or_different_endpoint_origin(self):
        detail = DETAIL_PATH + "?path=" + LOT_ITEM
        for prefix in ("https://example.org", "http://www.cambridgema.gov", "https://www.cambridgema.gov:8443",
                       "https://www.cambridgema.gov:0", "https://reader@www.cambridgema.gov"):
            with self.subTest(prefix=prefix):
                self.assertFalse(article_links(TRANSPORT, link(prefix + detail)))
        self.assertFalse(article_links("https://example.org/departments/transportation/news", link(detail)))

    def test_rejects_department_mismatch(self):
        cases = ((DPW, DETAIL_PATH + "?path=" + LOT_ITEM),
                 (TRANSPORT, DETAIL_PATH + "?path=" + LOT_ITEM.replace("transportation", "publicworks")))
        for base, href in cases:
            with self.subTest(base=base, href=href):
                self.assertFalse(article_links(base, link(href)))

    def test_rejects_extra_or_ambiguous_detail_arguments(self):
        for query in ("?path=" + LOT_ITEM + "&mode=preview", "?path=" + LOT_ITEM + "&path=" + LOT_ITEM,
                      "?path=" + LOT_ITEM + "&other=", "?path=" + LOT_ITEM + "&", "?alternate=" + LOT_ITEM):
            with self.subTest(query=query):
                self.assertFalse(article_links(TRANSPORT, link(DETAIL_PATH + query)))

    def test_rejects_traversal_control_and_nested_encoding(self):
        for leaf in ("../lot2harvardsqclosed", "%2e%2e/lot2harvardsqclosed", "%252e%252e/lot2harvardsqclosed",
                     "lot%2F2", "lot%255c2", "lot%002", "lot\t2", "lot%0a2", "lot%FF2"):
            with self.subTest(leaf=leaf):
                path = LOT_ITEM.replace("lot2harvardsqclosed", leaf)
                self.assertFalse(article_links(TRANSPORT, link(DETAIL_PATH + "?path=" + path)))


if __name__ == "__main__":
    unittest.main()
