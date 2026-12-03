"""Tests for build.py.

    python3 -m unittest discover -s tests -v

Most tests build a tiny throwaway reports site that reuses the real
templates; one builds the real thing.
"""

import importlib.util
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("build", ROOT / "build.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

ID_A = "11111111-1111-4111-8111-111111111111"
ID_B = "22222222-2222-4222-8222-222222222222"
ID_C = "33333333-3333-4333-8333-333333333333"
GTAG = b"googletagmanager.com/gtag/js?id=G-TEST"


class FixtureSite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "reports"
        self.out = Path(self.tmp.name) / "out"
        shutil.copytree(ROOT / "reports" / "templates", self.src / "templates")
        shutil.copytree(ROOT / "reports" / "pages", self.src / "pages")
        # Stand-ins for the files the page template refers to.
        for name in ("main.css", "logo.svg", "logo.png", "favicon.png", "fonts/schibsted-grotesk-english.woff2"):
            (self.src / "static" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.src / "static" / name).write_bytes(b"stand-in")
        (self.src / "assays").mkdir()
        (self.src / "site.json").write_text(json.dumps({
            "base_url": "https://reports.example.test", "main_url": "https://www.example.test", "title": "Test Reports",
            "analytics_id": "G-TEST", "default_notes": "<p>No notes.</p>"}))
        self.assays = [
            {"id": ID_A, "title": "Lamp A", "date": "2024-05-24", "revision": 0},
            {"id": ID_B, "title": "Lamp B & Co", "date": "2024-05-24", "revision": 3},
            {"id": ID_C, "title": "Lamp C", "date": "2025-01-02", "revision": 12},
        ]
        self.save()
        for stem in ("lamp a--%s--R00" % ID_A, "lamp b & co--%s--R03" % ID_B, "lamp c--%s--R12" % ID_C):
            (self.src / "assays" / f"{stem}.html").write_text("<html><head><title>r</title></head><body>report</body></html>")
            (self.src / "assays" / f"{stem}.ies").write_text("IESNA")
            (self.src / "assays" / f"{stem}-spectrum.csv").write_text("nm,w\n")

    def save(self):
        (self.src / "assays.json").write_text(json.dumps(self.assays))

    def build(self, base_url=None):
        return build.build_reports(self.src, self.out, base_url)

    def read(self, rel):
        return (self.out / rel).read_text(encoding="utf-8")

    def assertBuildFails(self, *fragments):
        with self.assertRaises(build.BuildError) as caught:
            self.build()
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))


class BuildsTheSite(FixtureSite):
    def test_pages_files_and_feeds_are_written(self):
        info = self.build()
        self.assertEqual((info["assays"], info["pages"]), (3, 2))
        for rel in ("index.html", "assay/index.html", f"assay/{ID_A}/index.html", "about/process/index.html",
                    "about/scoring/index.html", "atom.xml", "sitemap.xml", "main.css", "logo.png",
                    f"static/assay/lamp a--{ID_A}--R00.html", f"static/assay/lamp a--{ID_A}--R00.ies",
                    f"static/assay/lamp c--{ID_C}--R12-spectrum.csv"):
            self.assertTrue((self.out / rel).is_file(), rel)
        self.assertEqual(self.read("index.html"), self.read("assay/index.html"))

    def test_index_lists_newest_first_and_shows_revision(self):
        self.build()
        index = self.read("index.html")
        order = [index.index(f"&#x2F;assay&#x2F;{i}&#x2F;") for i in (ID_C, ID_B, ID_A)]
        self.assertEqual(order, sorted(order))  # C is newest; B before A on their shared day
        self.assertIn('<time datetime="2025-01-02">Jan 2, 2025</time>', index)
        self.assertIn(">R12<", index)
        self.assertIn("Lamp B &amp; Co", index)

    def test_feed_and_sitemap(self):
        self.build()
        feed = self.read("atom.xml")
        self.assertEqual(feed.count("<entry"), 3)
        self.assertIn("<updated>2025-01-02T00:00:00+00:00</updated>", feed)
        self.assertIn("<title>Lamp B &amp; Co</title>", feed)
        self.assertLess(feed.index(ID_A), feed.index(ID_B))  # same day: id order in the feed
        sitemap = self.read("sitemap.xml")
        locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
        self.assertEqual(locs, sorted(locs))
        self.assertEqual(len(locs), 2 + 2 + 3)
        self.assertIn(f"<loc>https://reports.example.test/assay/{ID_C}/</loc>\n        <lastmod>2025-01-02</lastmod>", sitemap)

    def test_analytics_tag_is_added_once_to_every_page_and_report(self):
        self.build()
        pages = list(self.out.rglob("*.html"))
        self.assertGreaterEqual(len(pages), 10)
        for page in pages:
            data = page.read_bytes()
            self.assertEqual(data.count(GTAG), 1, page)
            self.assertLess(data.index(GTAG), data.index(b"</head>"), page)

    def test_report_source_files_are_not_modified(self):
        before = {p.name: p.read_bytes() for p in (self.src / "assays").iterdir()}
        self.build()
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.src / "assays").iterdir()})

    def test_a_file_that_already_has_the_tag_is_left_alone(self):
        tagged = self.src / "assays" / f"lamp a--{ID_A}--R00.html"
        tagged.write_bytes(b"<html><head>" + build.analytics_snippet("G-TEST") + b"</head></html>")
        self.build()
        self.assertEqual((self.out / "static" / "assay" / tagged.name).read_bytes(), tagged.read_bytes())

    def test_no_analytics_id_means_no_tag(self):
        site = json.loads((self.src / "site.json").read_text())
        site["analytics_id"] = ""
        (self.src / "site.json").write_text(json.dumps(site))
        self.build()
        self.assertNotIn(b"googletagmanager", (self.out / "index.html").read_bytes())

    def test_base_url_override_for_local_preview(self):
        self.build("http://localhost:8001/")
        self.assertIn('href="http:&#x2F;&#x2F;localhost:8001/main.css"', self.read("index.html"))
        self.assertNotIn("reports.example.test", self.read("index.html") + self.read("atom.xml") + self.read("sitemap.xml"))

    def test_site_in_a_subdirectory(self):
        # e.g. GitHub Pages: https://example.github.io/repo/reports/
        legacy = self.src / "legacy" / "assay" / "old" / "index.html"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('<html><head></head><body><a href="https:&#x2F;&#x2F;reports.example.test/">home</a>'
                          '<img src="https://reports.example.test/logo.png"></body></html>')
        self.build("https://example.github.io/repo/reports")  # the link check must accept this
        index = self.read("index.html")
        self.assertIn('href="https:&#x2F;&#x2F;example.github.io&#x2F;repo&#x2F;reports/main.css"', index)
        self.assertIn('<meta property="og:url" content="https://example.github.io/repo/reports/">', index)
        self.assertIn('<a href="/repo/reports/about/process">', index)
        old = self.read("assay/old/index.html")
        self.assertIn('href="https:&#x2F;&#x2F;example.github.io&#x2F;repo&#x2F;reports/"', old)
        self.assertIn('src="https://example.github.io/repo/reports/logo.png"', old)
        for rel in ("index.html", "atom.xml", "sitemap.xml", "assay/old/index.html", f"assay/{ID_A}/index.html"):
            self.assertNotIn("reports.example.test", self.read(rel), rel)

    def test_every_page_links_back_to_the_main_site(self):
        self.build()
        for rel in ("index.html", f"assay/{ID_A}/index.html", "about/process/index.html"):
            self.assertIn('<a href="https:&#x2F;&#x2F;www.example.test" class="link">', self.read(rel), rel)

    def test_pages_below_the_index_link_up_to_it(self):
        self.build()
        for rel in (f"assay/{ID_A}/index.html", "about/process/index.html"):
            self.assertIn('<a href="https:&#x2F;&#x2F;reports.example.test/" class="crumb">Test Reports</a>', self.read(rel), rel)

    def test_notes_replace_the_default_text(self):
        self.assays[0]["notes"] = "<p>Measured twice.</p>"
        self.save()
        self.build()
        self.assertIn("<p>Measured twice.</p>", self.read(f"assay/{ID_A}/index.html"))
        self.assertIn("<p>No notes.</p>", self.read(f"assay/{ID_B}/index.html"))

    def test_unlisted_report_files_are_published_and_reported(self):
        (self.src / "assays" / f"lamp a--{ID_A}--R99.html").write_text("<html><head></head></html>")
        info = self.build()
        self.assertEqual(info["unlisted"], [f"lamp a--{ID_A}--R99.html"])
        self.assertTrue((self.out / "static" / "assay" / f"lamp a--{ID_A}--R99.html").is_file())

    def test_legacy_files_are_published_untouched_apart_from_the_tag(self):
        legacy = self.src / "legacy" / "assay" / "old" / "index.html"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('<html><head></head><body><a href="/gone.html">dead link is tolerated here</a></body></html>')
        (self.src / "legacy" / "rss.xml").write_text("<rss/>")
        self.build()
        self.assertEqual(self.read("rss.xml"), "<rss/>")
        self.assertIn("dead link is tolerated here", self.read("assay/old/index.html"))


class RefusesBrokenInput(FixtureSite):
    def test_missing_report_file(self):
        (self.src / "assays" / f"lamp a--{ID_A}--R00.ies").unlink()
        self.assertBuildFails("Lamp A", f"lamp a--{ID_A}--R00.ies")

    def test_revision_bumped_without_new_files(self):
        self.assays[0]["revision"] = 1
        self.save()
        self.assertBuildFails(f"lamp a--{ID_A}--R01.html")

    def test_duplicate_id(self):
        self.assays[1]["id"] = ID_A
        self.save()
        self.assertBuildFails("share the id")

    def test_bad_values(self):
        for field, value, message in (("date", "05/24/2024", "YYYY-MM-DD"), ("id", "not-a-uuid", "UUID"),
                                      ("revision", "R03", "whole number"), ("title", " ", "title is empty")):
            with self.subTest(field):
                saved = self.assays[0][field]
                self.assays[0][field] = value
                self.save()
                self.assertBuildFails(message)
                self.assays[0][field] = saved

    def test_missing_field_and_invalid_json(self):
        del self.assays[0]["date"]
        self.save()
        self.assertBuildFails("missing date")
        (self.src / "assays.json").write_text("[{]")
        self.assertBuildFails("not valid JSON")

    def test_page_without_a_title_line(self):
        (self.src / "pages" / "about" / "process.html").write_text("<p>no title</p>\n")
        self.assertBuildFails("first line must be")

    def test_link_to_a_page_that_does_not_exist(self):
        (self.src / "pages" / "about" / "scoring.html").unlink()
        self.assertBuildFails("/about/scoring")

    def test_root_relative_link_that_escapes_a_subdirectory_site(self):
        page = self.src / "pages" / "about" / "process.html"
        page.write_text(page.read_text() + '<p><a href="/about/scoring">works only at a host root</a></p>\n')
        self.build()  # fine when the site is the whole host
        with self.assertRaises(build.BuildError) as caught:
            self.build("https://example.github.io/repo/reports")
        self.assertIn("/about/scoring", str(caught.exception))
        self.assertIn("outside this site", str(caught.exception))

    def test_static_file_colliding_with_a_generated_page(self):
        (self.src / "static" / "index.html").write_text("stray")
        self.assertBuildFails("index.html")


class CombinedSite(FixtureSite):
    """--pages: the main site at the root, the reports under /reports/."""

    def setUp(self):
        super().setUp()
        self.www = Path(self.tmp.name) / "www"
        self.www.mkdir()
        (self.www / "index.html").write_text("<html><head></head><body>home</body></html>")
        (self.www / "404.html").write_text(
            '<html><head><meta http-equiv="refresh" content="0; url=/"></head><body><a href="/">home</a></body></html>')

    def pages(self, base_url):
        return build.build_pages(self.www, self.src, self.out, base_url)

    def test_layout_and_addresses(self):
        self.pages("https://example.github.io/repo/")
        self.assertEqual(self.read("index.html"), "<html><head></head><body>home</body></html>")
        for rel in ("reports/index.html", "reports/atom.xml", f"reports/assay/{ID_A}/index.html",
                    f"reports/static/assay/lamp a--{ID_A}--R00.ies"):
            self.assertTrue((self.out / rel).is_file(), rel)
        self.assertIn("https:&#x2F;&#x2F;example.github.io&#x2F;repo&#x2F;reports/main.css", self.read("reports/index.html"))
        self.assertIn("<loc>https://example.github.io/repo/reports/</loc>", self.read("reports/sitemap.xml"))

    def test_not_found_page_leads_home_in_a_subdirectory(self):
        self.pages("https://example.github.io/repo")
        page = self.read("404.html")
        self.assertIn('content="0; url=/repo/"', page)
        self.assertIn('href="/repo/"', page)

    def test_not_found_page_is_untouched_at_a_domain_root(self):
        self.pages("https://www.example.test")
        self.assertEqual(self.read("404.html"), (self.www / "404.html").read_text())

    def test_the_two_sites_link_to_each_other_where_they_are_published(self):
        (self.www / "index.html").write_text(
            '<html><head></head><body><a href="https://reports.example.test/">reports</a>'
            '<a href="https://reports.example.test/about/process/">process</a>'
            '<a href="https://reports.example.test.elsewhere.test/">not ours</a></body></html>')
        self.pages("https://example.github.io/repo")
        home = self.read("index.html")
        self.assertIn('<a href="/repo/reports/">reports</a>', home)
        self.assertIn('<a href="/repo/reports/about/process/">process</a>', home)
        self.assertIn('<a href="https://reports.example.test.elsewhere.test/">not ours</a>', home)
        for rel in ("reports/index.html", f"reports/assay/{ID_A}/index.html"):
            self.assertIn('<a href="https:&#x2F;&#x2F;example.github.io&#x2F;repo&#x2F;" class="link">', self.read(rel), rel)

    def test_link_to_the_reports_at_a_domain_root(self):
        (self.www / "index.html").write_text(
            '<html><head></head><body><a href="https://reports.example.test">reports</a></body></html>')
        self.pages("https://www.example.test")
        self.assertIn('<a href="/reports/">reports</a>', self.read("index.html"))

    def test_main_site_is_not_given_the_reports_analytics_tag(self):
        self.pages("https://example.github.io/repo")
        self.assertNotIn(b"googletagmanager", (self.out / "index.html").read_bytes())
        self.assertIn(GTAG, (self.out / "reports" / "index.html").read_bytes())

    def test_refuses_a_relative_address_or_a_colliding_folder(self):
        with self.assertRaises(build.BuildError):
            self.pages("example.github.io/repo")
        (self.www / "reports").mkdir()
        with self.assertRaises(build.BuildError):
            self.pages("https://example.github.io/repo")

    def test_changed_not_found_page_is_reported_rather_than_left_wrong(self):
        (self.www / "404.html").write_text("<html><head></head><body>gone</body></html>")
        with self.assertRaises(build.BuildError):
            self.pages("https://example.github.io/repo")


class RealSite(unittest.TestCase):
    def test_combined_site_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pages"
            build.build_pages(ROOT / "www", ROOT / "reports", out, "https://example.github.io/repo")
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / "reports" / "index.html").is_file())
            self.assertIn('url=/repo/"', (out / "404.html").read_text())

    def test_reports_site_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = build.build_reports(ROOT / "reports", Path(tmp) / "reports")
            listed = json.loads((ROOT / "reports" / "assays.json").read_text())
            self.assertEqual(info["assays"], len(listed))
            self.assertEqual(info["unlisted"], [])

    def test_main_site_references_only_files_it_ships(self):
        www = ROOT / "www"
        html = (www / "index.html").read_text(encoding="utf-8")
        css = (www / "styles.css").read_text(encoding="utf-8")
        local = [ref for ref in re.findall(r'(?:href|src)="([^"]+)"', html) if not re.match(r"[a-z]+:", ref)]
        local += re.findall(r'url\("([^"]+)"\)', css)
        self.assertGreaterEqual(len(local), 9)
        for ref in local:
            self.assertTrue((www / ref).is_file(), ref)
        # Nothing is loaded from another site: links out are plain <a> elements.
        # (rel="canonical" names the page's own address; it loads nothing.)
        loading = re.sub(r'<link rel="canonical"[^>]*>', "", html)
        external = re.findall(r'<(?:link|script|img|iframe)\b[^>]*(?:href|src)="(https?:[^"]+)"', loading)
        self.assertEqual(external, [])
        self.assertNotIn("http", css.replace("https://openfontlicense.org", ""))

    def test_main_site_links_to_the_reports_site(self):
        # By the address in reports/site.json, which is what --pages looks for
        # when it points the link at the copy published alongside.
        reports = json.loads((ROOT / "reports" / "site.json").read_text())["base_url"]
        self.assertIn(f'href="{reports}/"', (ROOT / "www" / "index.html").read_text(encoding="utf-8"))

    def test_reports_stylesheet_refers_only_to_files_it_ships(self):
        static = ROOT / "reports" / "static"
        css = (static / "main.css").read_text(encoding="utf-8")
        refs = re.findall(r'url\("([^"]+)"\)', css)
        self.assertGreaterEqual(len(refs), 1)
        for ref in refs:
            self.assertTrue((static / ref).is_file(), ref)
        self.assertNotIn("http", css)

    def test_main_site_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            count = build.build_www(ROOT / "www", Path(tmp) / "www")
            self.assertEqual(count, sum(1 for p in (ROOT / "www").rglob("*") if p.is_file()))


if __name__ == "__main__":
    unittest.main()
