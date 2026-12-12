"""Static checks for Slice C demo (web/index.html + web/elevator.js).

No browser needed: files exist, zero external resources, the honest
in-browser-simulation label, policy/pattern selectors, live counters,
loading state, keyboard and reduced-motion support are all present.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = ROOT / "web" / "index.html"
JS = ROOT / "web" / "elevator.js"


class DemoFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = HTML.read_text(encoding="utf-8") if HTML.exists() else ""
        cls.js = JS.read_text(encoding="utf-8") if JS.exists() else ""

    def test_files_exist(self):
        self.assertTrue(HTML.is_file(), "web/index.html missing")
        self.assertTrue(JS.is_file(), "web/elevator.js missing")

    def test_root_redirects_to_web(self):
        root = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("web/", root)

    def test_zero_external_resources(self):
        for name, text in (("index.html", self.html), ("elevator.js", self.js)):
            self.assertNotRegex(text, r"https?://", f"{name} references an external URL")
            self.assertNotRegex(text, r"""(?:src|href)\s*=\s*["']//""",
                                f"{name} references a protocol-relative URL")
            self.assertNotIn("@import", text, f"{name} imports external CSS")
            self.assertNotRegex(text, r"url\(\s*['\"]?https?:", f"{name} loads external CSS asset")
        # The only script is the local mirror.
        scripts = re.findall(r"""<script[^>]+src=["']([^"']+)["']""", self.html)
        self.assertEqual(scripts, ["elevator.js"])

    def test_honest_in_browser_label(self):
        self.assertIn("in-browser simulation", self.html.lower())
        self.assertIn("mirror", self.html.lower())
        self.assertIn("authoritative", self.html.lower())

    def test_policy_selector(self):
        for policy in ("fifo", "nearest", "scan", "destination", "zoned"):
            self.assertIn(f'value="{policy}"', self.html)
            self.assertIn(f'"{policy}"', self.js)

    def test_pattern_selector(self):
        for pattern in ("up_peak", "down_peak", "interfloor",
                        "lunch", "sparse", "burst"):
            self.assertIn(f'value="{pattern}"', self.html)
            self.assertIn(f'"{pattern}"', self.js)

    def test_live_counters_in_words(self):
        for label in ("Mean wait", "Max wait", "Completed"):
            self.assertIn(label, self.html)
        for element_id in ("mean-wait", "max-wait", "completed", "status"):
            self.assertIn(f'id="{element_id}"', self.html)
        # Status in words, not colour alone.
        self.assertIn("never by colour alone", self.html)
        self.assertIn("moving up", self.js)
        self.assertIn("doors open", self.js)

    def test_shafts_cars_and_waiting_passengers(self):
        self.assertIn("shaft", self.html.lower())
        self.assertIn("waiting passengers", self.html.lower())
        for car in ("Car 1", "Car 2", "Car 3"):
            self.assertIn(car, self.html)

    def test_loading_state(self):
        self.assertIn('id="loading"', self.html)
        self.assertIn("Loading simulation", self.html)
        self.assertIn("loading.hidden", self.js)

    def test_keyboard_and_reduced_motion(self):
        self.assertIn("prefers-reduced-motion", self.html)
        self.assertIn("prefers-reduced-motion", self.js)
        self.assertIn("keydown", self.js)
        for key in ('"p"', '"s"', '"r"'):
            self.assertIn(key, self.js)
        # Native, focusable controls with labels.
        self.assertIn('<label for="policy">', self.html)
        self.assertIn('<label for="pattern">', self.html)
        self.assertIn("aria-live", self.html)


if __name__ == "__main__":
    unittest.main()
