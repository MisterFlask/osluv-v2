"""The house style in README.md, checked against the pages we write.

The report files in reports/assays/ are the generator's and are not ours
to restyle, so they are left out.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STYLESHEETS = [ROOT / "www" / "styles.css", ROOT / "reports" / "static" / "main.css"]
PAGES = sorted(
    p for p in [
        *(ROOT / "www").rglob("*.html"),
        *(ROOT / "www").rglob("*.svg"),
        *(ROOT / "reports" / "templates").glob("*.html"),
        *(ROOT / "reports" / "pages").rglob("*.html"),
        *(ROOT / "reports" / "legacy").rglob("*.*ml"),
        ROOT / "reports" / "static" / "logo.svg",
        ROOT / "reports" / "site.json",
        ROOT / "build.py",
    ])

# Addresses keep whatever spelling they have, and so does text in another
# language (the original titles on the schools page).
ADDRESS = re.compile(r"""\b(?:href|src|content)="(?:https?:|mailto:)[^"]*"|https?://[^\s"'<)]+""")
OTHER_LANGUAGE = re.compile(r"""<span class="original" lang="[^"]*">.*?</span>""", re.S)


def prose(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return ADDRESS.sub("", OTHER_LANGUAGE.sub("", text))


def css(path: Path) -> str:
    return re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)


class Wording(unittest.TestCase):
    def assertNowhere(self, pattern: str, say: str):
        found = [f"{p.relative_to(ROOT)}: {m.group(0)!r}"
                 for p in PAGES for m in re.finditer(pattern, prose(p))]
        self.assertEqual(found, [], say)

    def test_there_are_pages_to_check(self):
        self.assertGreater(len(PAGES), 10)

    def test_the_name_is_written_osluv(self):
        self.assertNowhere(r"OSLUV", 'write "Osluv"')

    def test_open_source_has_a_hyphen(self):
        self.assertNowhere(r"(?i)\bopen source\b", 'write "open-source"')

    def test_uvc_has_no_hyphen(self):
        self.assertNowhere(r"(?i)\buv-c\b|\bfar uvc\b", 'write "UVC" and "far-UVC"')

    def test_spelling_is_american(self):
        self.assertNowhere(r"(?i)\b(?:centres?|metres?|colours?|programmes?)\b", "use American spelling")


class Stylesheets(unittest.TestCase):
    def test_no_font_size_is_in_pixels(self):
        for path in STYLESHEETS:
            sized = re.findall(r"(?:font-size|font|line-height)\s*:[^;}]*", css(path))
            self.assertTrue(sized, path)
            fixed = [d for d in sized if re.search(r"\d(?:px|pt)\b", d)]
            self.assertEqual(fixed, [], f"{path.name}: give font sizes in rem or em")

    def test_text_is_black_blue_or_white_on_a_solid_colour(self):
        allowed = {"var(--ink)", "var(--link)", "var(--link-hover)", "var(--brand)", "inherit", "#fff"}
        for path in STYLESHEETS:
            text = css(path)
            self.assertRegex(text, r"--ink:\s*#000;", f"{path.name}: --ink is black")
            colours = set(re.findall(r"(?<![-\w])color\s*:\s*([^;}]+)", text))
            self.assertTrue(colours, path)
            self.assertEqual(colours - allowed, set(),
                             f"{path.name}: text is black (--ink), or a link colour; not grey or translucent")


if __name__ == "__main__":
    unittest.main()
