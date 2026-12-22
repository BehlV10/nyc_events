import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import not_found  # noqa: E402


class NotFoundPage(unittest.TestCase):
    def test_a_past_event_is_not_sent_to_the_event_list(self):
        page = not_found.render("NYC Fun Events", ["comedy", "e"])
        self.assertLess(page.index("segs[0] === 'e' && segs.length === 2"), page.index("pages.indexOf(segs[i])"))

    def test_lists_page_folders_and_sends_stacked_paths_to_the_last_page(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("comedy", "film", ".git", "empty"):
                os.makedirs(os.path.join(d, name))
            for name in ("comedy", "film"):
                open(os.path.join(d, name, "index.html"), "w").close()
            self.assertEqual(not_found.page_slugs(d), ["comedy", "film"])
            html = open(not_found.write(d, "Test Site", [("/film/", "Film")])).read()
        self.assertIn('var pages = ["comedy", "film"];', html)
        self.assertIn('<meta name="robots" content="noindex">', html)
        self.assertIn('href="/"', html)            # root-absolute, so nothing stacks from here
        self.assertIn('<a href="/film/">Film</a>', html)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_section_paths_stay_in_their_section(self):
        html = not_found.render("Test", ["highlights", "comedy", "sanfrancisco"], [],
                                sections={"sanfrancisco": ["comedy", "edm"]})
        script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)

        def dest(path):
            js = ("var went=null; var location={pathname:%r, hash:'', replace:function(u){went=u;}};"
                  % path) + script + "\nconsole.log(String(went));"
            return subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()

        self.assertEqual(dest("/sanfrancisco/highlights/"), "/sanfrancisco/")      # not NYC's /highlights/
        self.assertEqual(dest("/sanfrancisco/comedy/edm/"), "/sanfrancisco/edm/")  # stacked SF path
        self.assertEqual(dest("/sanfrancisco/"), "null")                           # never loops
        self.assertEqual(dest("/foo/highlights/"), "/highlights/")                 # main site unchanged


if __name__ == "__main__":
    unittest.main()
