import unittest

import seo
import visitor_guide


class VisitorGuideTests(unittest.TestCase):
    def setUp(self):
        self.html = seo.render_visitor_guide_page("https://example.com/")

    def test_contents_link_every_section(self):
        self.assertIn('class="vg-toc"', self.html)
        for s in visitor_guide.GUIDE:
            self.assertIn(f'href="#{s["id"]}"', self.html)
            self.assertIn(f'id="{s["id"]}"', self.html)
        self.assertIn('id="this-week"', self.html)

    def test_deals_and_nav(self):
        for needle in ("tdf.org/tkts", "luckyseat.com", "culturepass.nyc", "Katz"):
            self.assertIn(needle, self.html)
        self.assertIn('href="../things-to-do-nyc/" class="active"', self.html)

    def test_in_sitemap_and_footer(self):
        self.assertIn("things-to-do-nyc/</loc>", seo.build_sitemap("https://example.com/"))
        self.assertIn("things-to-do-nyc/", seo.site_footer_links("../"))


if __name__ == "__main__":
    unittest.main()
