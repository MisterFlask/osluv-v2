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
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("build", ROOT / "build.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

ID_A = "11111111-1111-4111-8111-111111111111"
ID_B = "22222222-2222-4222-8222-222222222222"
ID_C = "33333333-3333-4333-8333-333333333333"
GTAG = b"googletagmanager.com/gtag/js?id=G-TEST"


def report(output="98.2", peak="9.5", above_240="0.4", eye_power="108.0", eye_limit="110.0", tested_as=None):
    """A report cut down to the parts the index reads from, marked up as the real ones are."""
    cover = f'<h2 class="nomargin">{tested_as}</h2>' if tested_as else ""
    return f"""<html><head><title>r</title></head><body>
<h3 class="nomargin textsc">REPORT OF TEST</h3>
<h1 class="nomargin" style="margin-bottom: -0.1em;">Lamp</h1>
{cover}
<h3 class="nomargin textsc">PHOTO/RADIO/SPECTRO/GONIOMETRIC ASSAY</h3>
<div><b>Quick Facts</b></div>
<table><tbody>
<tr>
<td colspan=2 style="text-align: center; font-weight: bold;">Power &amp; Pattern</th>
</tr>
<tr>
<td style="font-weight: bold;">Total UVC Optical Power</td>
<td>{output}mW</td>
</tr>
<tr>
<td style="font-weight: bold;">1m Peak Irradiance</td>
<td>{peak}\u03bcW/cm\u00b2</td>
</tr>
</tbody></table>
<table><tbody>
<tr>
<td colspan=2 style="text-align: center; font-weight: bold;">Safety</th>
</tr>
<tr>
<td style="font-weight: bold;">Power above 240nm</td>
<td>0.4mW ({above_240}%)</td>
</tr>
<tr>
<td style="font-weight: bold;">Equivalent 222nm Eye S(\u03bb) Power</td>
<td>{eye_power}mW</td>
</tr>
<tr>
<td style="font-weight: bold;">\\(w_s / S(222\\mathrm{{nm}})\\) (ANSI/IES Eye Limit)</td>
<td>{eye_limit}%</td>
</tr>
</tbody></table>
<h3>IES/ANSI Eye</h3>
<table><tbody>
<tr style="text-wrap:nowrap; font-weight: bold">
<td>1.368m</td>
<td>5.074\u00b5W/cm\u00b2</td>
<td>0.104\u00b5W/cm\u00b2</td>
<td>100.0%</td>
<td>Indefinite (=8h)</td>
</tr>
</tbody></table>
<table><thead><tr>
<th colspan=2 style="text-align: center;">Considered Article</th>
</tr></thead>
<tbody>
<tr>
<td class="acq-q">Manufacturer</td>
<td class="acq-a">Example Lamps &amp; Co</td>
</tr>
<tr>
<td class="acq-q">— Model Name</td>
<td class="acq-a">Lamp</td>
</tr>
</tbody></table>
</body></html>
"""


class FixtureSite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "reports"
        self.out = Path(self.tmp.name) / "out"
        shutil.copytree(ROOT / "reports" / "templates", self.src / "templates")
        shutil.copytree(ROOT / "reports" / "pages", self.src / "pages")
        # Stand-ins for the files the page template refers to.
        for name in ("main.css", "sort.js", "logo.svg", "logo.png", "favicon.png",
                     "fonts/schibsted-grotesk-english.woff2"):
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
        self.reports = {
            "lamp a--%s--R00" % ID_A: report(output="50.0", peak="2.0", above_240="1.6", eye_power="68.6",
                                             eye_limit="134.0", tested_as="(Bench supply; 12 V)"),
            "lamp b & co--%s--R03" % ID_B: report(output="100.0", peak="19.5", above_240="0.4", eye_power="112.3",
                                                  eye_limit="112.3"),
            "lamp c--%s--R12" % ID_C: report(output="25.0", peak="1", above_240="6.2", eye_power="70.2",
                                             eye_limit="280.6", tested_as="(Diffuser fitted"),
        }
        for stem, text in self.reports.items():
            (self.src / "assays" / f"{stem}.html").write_text(text, encoding="utf-8")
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

    def test_index_lists_newest_first(self):
        self.build()
        index = self.read("index.html")
        order = [index.index(f"&#x2F;assay&#x2F;{i}&#x2F;") for i in (ID_C, ID_B, ID_A)]
        self.assertEqual(order, sorted(order))  # C is newest; B before A on their shared day
        self.assertIn('<time datetime="2025-01-02">Jan 2, 2025</time>', index)
        self.assertIn("Lamp B &amp; Co", index)

    def row(self, title):
        """The index's row for one lamp."""
        rows = re.findall(r'<tr role="row">.*?</tr>', self.read("index.html"), re.S)
        return next(row for row in rows if f'class="name">{title}</a>' in row)

    def test_index_compares_the_figures_each_report_states(self):
        self.build()
        index = self.read("index.html")
        headings = re.findall(r'<th role="columnheader" scope="col" class="num" aria-describedby="[^"]*"><span class="label">(.*?)</span>', index)
        self.assertEqual(headings, [build.escape(heading) for _, heading, *_ in build.COLUMNS])
        self.assertIn(f'style="--figures: {len(build.COLUMNS)}"', index)
        # In the order of the columns, exactly as the report prints them.
        self.assertEqual(re.findall(r'data-value="([^"]*)"', self.row("Lamp A")), ["50.0", "1.368", "1.6"])
        self.assertEqual(re.findall(r'data-value="([^"]*)"', self.row("Lamp C")), ["25.0", "1.368", "6.2"])
        self.assertIn('<span class="value">50.0<span class="unit"></span></span>', self.row("Lamp A"))
        self.assertIn('<span class="value">1.6<span class="unit">%</span></span>', self.row("Lamp A"))
        self.assertNotIn('class="value blank"', index)

    def test_a_figure_marked_optional_is_left_blank_where_a_report_lacks_it(self):
        name = f"lamp b & co--{ID_B}--R03"
        (self.src / "assays" / f"{name}.html").write_text(
            self.reports[name].replace("Power above 240nm", "Power above"), encoding="utf-8")
        with mock.patch.object(build, "OPTIONAL_FACTS", {"above_240"}):
            self.build()
        row = self.row("Lamp B &amp; Co")
        self.assertEqual(re.findall(r'data-value="([^"]*)"', row), ["100.0", "1.368"])
        self.assertEqual(row.count('<span class="value blank">&mdash;</span>'), 1)
        self.assertNotIn('class="value blank"', self.row("Lamp A"))

    def test_index_does_not_name_the_maker_a_report_gives(self):
        # The names in the reports are those of the time of the test.
        self.build()
        self.assertNotIn("Example Lamps", self.read("index.html"))

    def test_index_links_to_where_a_lamp_is_sold_or_says_it_is_not(self):
        self.assays[0]["store"] = "https://shop.example.test/lamp-a?colour=black"
        self.assays[1]["store"] = False
        self.save()
        self.build()
        self.assertIn('<a href="https:&#x2F;&#x2F;shop.example.test&#x2F;lamp-a?colour=black" class="store" '
                      'target="_blank" rel="noopener noreferrer">Store page <svg', self.row("Lamp A"))
        self.assertIn('<span class="store">Not currently sold</span>', self.row("Lamp B &amp; Co"))
        self.assertNotIn('class="store"', self.row("Lamp C"))  # not said either way

    def test_date_has_a_column_of_its_own_and_revision_has_none(self):
        self.build()
        index = self.read("index.html")
        headings = re.findall(r'<th role="columnheader" scope="col" class="(\w+)"', index)
        self.assertEqual(headings[:3], ["lamp", "buy", "date"])
        self.assertNotIn("rev", headings)
        self.assertNotIn("Revision", index)
        self.assertEqual(headings[-1], "links")
        row = self.row("Lamp C")
        self.assertIn('<td role="cell" class="date" data-order="739253"><time datetime="2025-01-02">Jan 2, 2025</time></td>', row)
        self.assertNotIn(">R12<", row)
        self.assertNotIn("<time", re.search(r'<th role="rowheader".*?</th>', row, re.S).group(0))

    def test_index_says_how_each_lamp_was_set_up_for_the_test(self):
        self.build()
        self.assertIn('<span class="tested-as">Bench supply; 12 V</span>', self.row("Lamp A"))
        self.assertIn('<span class="tested-as">Diffuser fitted</span>', self.row("Lamp C"))  # bracket never closed
        self.assertIn('<span class="tested-as"></span>', self.row("Lamp B &amp; Co"))       # nothing on the cover

    def test_each_figure_heading_explains_its_figure(self):
        self.build()
        index = self.read("index.html")
        for key, _, _, _, tip in build.COLUMNS:
            self.assertTrue(tip.strip(), key)
            heading = re.search(r'<th role="columnheader" scope="col" class="num" aria-describedby="tip-%s">.*?</th>' % key,
                                index, re.S)
            self.assertIsNotNone(heading, key)
            self.assertIn(f'<span class="tip" role="tooltip" id="tip-{key}">{build.escape(tip)}</span>', heading.group(0))

    def test_every_row_has_a_cell_under_every_heading(self):
        # sort.js sorts by a cell's place in its row.
        self.build()
        rows = re.findall(r'<tr role="row">.*?</tr>', self.read("index.html"), re.S)
        self.assertEqual(len(rows), 1 + 3)
        # lamp, where to buy, published, the figures, links
        self.assertEqual({len(re.findall(r"<t[hd] ", row)) for row in rows}, {3 + len(build.COLUMNS) + 1})

    def test_index_loads_the_sorting_script_from_this_site(self):
        self.build("https://example.github.io/repo/reports")
        self.assertRegex(self.read("index.html"),
                         r'<script src="https:&#x2F;&#x2F;example\.github\.io&#x2F;repo&#x2F;reports/sort\.js\?v=[0-9a-f]{12}" defer></script>')
        self.assertTrue((self.out / "sort.js").is_file())

    def test_stylesheet_and_script_addresses_change_with_their_contents(self):
        # A browser that cached the old file must not use it with a new page.
        def addresses():
            self.build()
            index = self.read("index.html")
            found = (re.findall(r'href="[^"]*/main\.css\?v=([0-9a-f]{12})"', index),
                     re.findall(r'src="[^"]*/sort\.js\?v=([0-9a-f]{12})"', index))
            self.assertEqual([len(f) for f in found], [1, 1])
            self.assertIn(f"main.css?v={found[0][0]}", self.read("about/process/index.html"))
            return found

        before = addresses()
        self.assertEqual(addresses(), before)
        for name in ("main.css", "sort.js"):
            with open(self.src / "static" / name, "a", encoding="utf-8") as f:
                f.write("\n/* changed */\n")
        after = addresses()
        self.assertNotEqual(after[0], before[0])
        self.assertNotEqual(after[1], before[1])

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
        tagged.write_bytes(tagged.read_bytes().replace(b"<head>", b"<head>" + build.analytics_snippet("G-TEST")))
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
        self.assertRegex(self.read("index.html"), r'href="http:&#x2F;&#x2F;localhost:8001/main\.css\?v=[0-9a-f]{12}"')
        self.assertNotIn("reports.example.test", self.read("index.html") + self.read("atom.xml") + self.read("sitemap.xml"))

    def test_site_in_a_subdirectory(self):
        # e.g. GitHub Pages: https://example.github.io/repo/reports/
        legacy = self.src / "legacy" / "assay" / "old" / "index.html"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('<html><head></head><body><a href="https:&#x2F;&#x2F;reports.example.test/">home</a>'
                          '<img src="https://reports.example.test/logo.png"></body></html>')
        self.build("https://example.github.io/repo/reports")  # the link check must accept this
        index = self.read("index.html")
        self.assertRegex(index, r'href="https:&#x2F;&#x2F;example\.github\.io&#x2F;repo&#x2F;reports/main\.css\?v=[0-9a-f]{12}"')
        self.assertIn('<meta property="og:url" content="https://example.github.io/repo/reports/">', index)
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
        # The default is for the feed; a page without notes just leaves them out.
        self.assertNotIn("No notes.", self.read(f"assay/{ID_B}/index.html"))
        self.assertIn("No notes.", self.read("atom.xml"))

    def test_lamp_page_gives_its_figures(self):
        name = f"lamp a--{ID_A}--R00"
        skin = ("<h3>IES/ANSI Skin</h3><table><tr><td>0.804m</td><td>1</td><td>1</td><td>100.0%</td></tr></table>"
                "<b>Power Draw</b> (avg, real)</td>\n<td>12.9W <i>RMS</i></td></body>")
        (self.src / "assays" / f"{name}.html").write_text(
            self.reports[name].replace("</body>", skin), encoding="utf-8")
        self.build()
        figures = [re.findall(r'class="figure">([^<]*)<', self.read(f"assay/{i}/index.html")) for i in (ID_A, ID_B)]
        self.assertEqual(figures[0], ["50.0\u00a0mW", "1.368\u00a0m (4.5\u00a0ft)", "1.6%",
                                      "0.804\u00a0m (2.7\u00a0ft)", "12.9\u00a0W"])
        self.assertEqual(len(figures[1]), 3)  # what a report lacks is left out

    def test_feet_never_round_to_closer_than_the_report_says(self):
        for meters, feet in (("1", "3.3"), ("1.368", "4.5"), ("2.523", "8.3"), ("0.413", "1.4"), ("3.048", "10.0")):
            self.assertEqual(build.feet(meters), feet)
            self.assertGreaterEqual(float(feet) * 0.3048 + 1e-9, float(meters))

    def test_distance_is_not_taken_from_a_later_table(self):
        name = f"lamp a--{ID_A}--R00"
        text = self.reports[name].replace("<td>100.0%</td>", "<td>90.0%</td>").replace(
            "</body>", "<h3>IES/ANSI Skin</h3><table><tr><td>0.804m</td><td>1</td><td>1</td><td>100.0%</td></tr></table></body>")
        (self.src / "assays" / f"{name}.html").write_text(text, encoding="utf-8")
        self.assertBuildFails(name, "8-hour safe distance")

    def test_caveats_are_on_the_index_and_the_lamps_page(self):
        self.build()
        self.assertNotIn("Differences between the tests", self.read("index.html"))
        self.assays[0]["caveats"] = ["Ran at <12 V.", "No warm-up data."]
        self.save()
        self.build()
        self.assertIn("Lamp A</a>: Ran at &lt;12 V. No warm-up data.</li>", self.read("index.html"))
        self.assertIn("<li>Ran at &lt;12 V.</li>", self.read(f"assay/{ID_A}/index.html"))
        self.assertNotIn("About this test", self.read(f"assay/{ID_B}/index.html"))

    def test_photo_is_shown_when_there_is_one(self):
        (self.src / "static" / "lamps").mkdir()
        (self.src / "static" / "lamps" / f"{ID_A}.jpg").write_bytes(b"jpg")
        self.build()
        self.assertIn(f"/lamps/{ID_A}.jpg", self.read(f"assay/{ID_A}/index.html"))
        self.assertNotIn("<img class=\"photo\"", self.read(f"assay/{ID_B}/index.html"))

    def test_polyfill_script_is_taken_out_of_published_reports_only(self):
        source = self.src / "assays" / f"lamp a--{ID_A}--R00.html"
        source.write_text(source.read_text(encoding="utf-8").replace(
            "</head>", '<script src="https://polyfill.io/v3/polyfill.min.js?features=es6"></script>'
                       '<script src="https://cdn.example.test/keep.js"></script></head>'), encoding="utf-8")
        self.build()
        published = self.read(f"static/assay/{source.name}")
        self.assertNotIn("https://polyfill.io", published)
        self.assertIn("keep.js", published)
        self.assertIn("https://polyfill.io", source.read_text(encoding="utf-8"))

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

    def test_report_without_a_figure_the_index_compares(self):
        name = f"lamp a--{ID_A}--R00.html"
        text = self.reports[name[:-5]]
        (self.src / "assays" / name).write_text(text.replace("Total UVC Optical Power", "Total Optical Power"), encoding="utf-8")
        self.assertBuildFails(name, "Total UVC optical power", "FACTS")
        (self.src / "assays" / name).write_text(text.replace("Power above 240nm", "Power above"), encoding="utf-8")
        self.assertBuildFails(name, "Power above 240\u00a0nm")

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
                                      ("revision", "R03", "whole number"), ("title", " ", "title is empty"),
                                      ("store", "shop.example.test/lamp", "store must be"),
                                      ("store", None, "store must be"),
                                      ("caveats", "one string", "caveats must be")):
            with self.subTest(field):
                saved = dict(self.assays[0])
                self.assays[0][field] = value
                self.save()
                self.assertBuildFails(message)
                self.assays[0] = saved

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
        page = self.src / "pages" / "about" / "process.html"
        page.write_text(page.read_text() + '<p><a href="https://reports.example.test/about/scoring">scoring</a></p>\n')
        self.build()  # fine while the page is there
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
            # Every published report states the figures the index compares,
            # bar the optional ones.
            rows = re.findall(r'<tr role="row">.*?</tr>', (Path(tmp) / "reports" / "index.html").read_text(), re.S)[1:]
            self.assertEqual(len(rows), len(listed))
            required = len(build.COLUMNS) - len(build.OPTIONAL_FACTS)
            for row in rows:
                figures = [float(value) for value in re.findall(r'data-value="([^"]*)"', row)]
                self.assertGreaterEqual(len(figures), required, row)
                self.assertTrue(all(figure > 0 for figure in figures), row)

    def test_main_site_references_only_files_it_ships(self):
        www = ROOT / "www"
        css = (www / "styles.css").read_text(encoding="utf-8")
        local = re.findall(r'url\("([^"]+)"\)', css)
        for ref in local:
            self.assertTrue((www / ref).is_file(), ref)
        self.assertNotIn("http", css.replace("https://openfontlicense.org", ""))
        # 404.html is left out: it is served for addresses in any folder, so
        # it links home by "/" rather than by a path relative to itself.
        pages = [p for p in sorted(www.rglob("*.html")) if p.name != "404.html"]
        self.assertIn(www / "schools" / "index.html", pages)
        for page in pages:
            with self.subTest(page=page.relative_to(www).as_posix()):
                html = page.read_text(encoding="utf-8")
                refs = re.findall(r'(?:href|src)="([^"]+)"', html)
                # Links within the page must land on an element that exists.
                ids = set(re.findall(r'\sid="([^"]+)"', html))
                for anchor in (ref[1:] for ref in refs if ref.startswith("#")):
                    self.assertIn(anchor, ids)
                # Links to other pages of this site: a folder means its index.html.
                local = [ref.split("#")[0] for ref in refs if not re.match(r"[a-z]+:|#", ref)]
                self.assertGreaterEqual(len(local), 4)
                for ref in local:
                    target = (page.parent / ref).resolve()
                    if ref.endswith("/") or ref in ("", ".", ".."):
                        target = target / "index.html"
                    self.assertTrue(target.is_file(), ref)
                    self.assertTrue(target.is_relative_to(www.resolve()), ref)
                # Nothing is loaded from another site: links out are plain <a> elements.
                # (rel="canonical" names the page's own address; it loads nothing.)
                loading = re.sub(r'<link rel="canonical"[^>]*>', "", html)
                external = re.findall(r'<(?:link|script|img|iframe)\b[^>]*(?:href|src)="(https?:[^"]+)"', loading)
                self.assertEqual(external, [])
                self.assertNotIn("<script", html)

    def test_home_page_charts_every_lamp_from_its_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            build.build_www(ROOT / "www", Path(tmp) / "www")
            home = (Path(tmp) / "www" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn(build.LAMPS_HERE, home)
        rows = re.findall(r'<th scope="row">(.*?)</th>\s*<td class="bar"><span style="width: ([\d.]+)%"></span></td>'
                          r"\s*<td>(\d+)\u00a0mW</td>\s*<td>([\d.]+)\u00a0m</td>", home)
        assays = {a.title: a.facts for a in build.load_assays(ROOT / "reports", "")}
        self.assertEqual(sorted(name for name, *_ in rows), sorted(assays))
        widths = [float(width) for _, width, _, _ in rows]
        self.assertEqual(widths[0], 100)
        self.assertEqual(widths, sorted(widths, reverse=True))
        for name, _, power, distance in rows:
            self.assertAlmostEqual(float(power), float(assays[name]["output"]), delta=0.5)
            self.assertGreaterEqual(float(distance), float(assays[name]["distance"]))
            self.assertLess(float(distance), float(assays[name]["distance"]) + 0.1)

    def test_schools_page_links_home(self):
        # The home page does not link to it yet: the page is a draft.
        self.assertIn('href="../"', (ROOT / "www" / "schools" / "index.html").read_text(encoding="utf-8"))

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

    def test_main_site_stylesheet_address_changes_with_the_stylesheet(self):
        # A browser that cached an old styles.css must not use it with a new page.
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            shutil.copytree(ROOT / "www", src)

            def stylesheet_address():
                build.build_www(src, Path(tmp) / "out")
                html = (Path(tmp) / "out" / "index.html").read_text(encoding="utf-8")
                found = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
                self.assertEqual(len(found), 1)
                self.assertRegex(found[0], r"^styles\.css\?v=[0-9a-f]{12}$")
                return found[0]

            before = stylesheet_address()
            self.assertEqual(stylesheet_address(), before)
            with open(src / "styles.css", "a", encoding="utf-8") as f:
                f.write("\n/* changed */\n")
            self.assertNotEqual(stylesheet_address(), before)


    def test_pages_in_folders_get_the_same_stylesheet_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            build.build_www(ROOT / "www", Path(tmp) / "out")
            top = re.findall(r'<link rel="stylesheet" href="([^"]+)"', (Path(tmp) / "out" / "index.html").read_text(encoding="utf-8"))
            sub = re.findall(r'<link rel="stylesheet" href="([^"]+)"', (Path(tmp) / "out" / "schools" / "index.html").read_text(encoding="utf-8"))
            self.assertEqual(len(top), 1)
            self.assertEqual(sub, ["../" + top[0]])


if __name__ == "__main__":
    unittest.main()
