"""Tests for the reports-v2 page: reading values out of report files
(report_data.py) and laying them out (build.build_reports_v2).

    python3 -m unittest discover -s tests -v

Most tests use small stand-in reports shaped like the real ones; the last
class reads the real ones.
"""

import base64
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("build", ROOT / "build.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)
import report_data  # noqa: E402

ID_A = "11111111-1111-4111-8111-111111111111"
ID_B = "22222222-2222-4222-8222-222222222222"
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")

EXPOSURE_TABLE = """
<h3>{standard}</h3>
<table class="pure-table">
  <thead style="text-wrap: nowrap;"><tr><th>Distance</th><th>Greatest unweighted<br/>irradiance</th><th>Time to<br/>exceed limit</th></tr></thead>
  <tbody>
    <tr style="text-wrap:nowrap; "><td>0.5m</td><td>37.9µW/cm²</td><td>1.07h (64.1m)</td></tr>
    <tr style="text-wrap:nowrap; font-weight: bold"><td>{distance}</td><td>5.0µW/cm²</td><td>Indefinite (=8h)</td></tr>
    <tr style="text-wrap:nowrap; "><td>2m</td><td>2.3µW/cm²</td><td>Indefinite (>8h)</td></tr>
  </tbody>
</table>"""

ELECTRICAL_TABLE = """
<div class="pure-g">
  <div class="pure-u-1-2">
    OSLUV measured the reported electrical parameters.
    <div style="height: 1em;"></div>
    Test power supply: External 12VDC Supply <tt>GE18I12</tt>.
  </div>
  <div class="pure-u-1-2">
    <table class="pure-table"><tbody>
      <tr><td><b>Power Draw</b> (avg, apparent)</td><td style="text-align: right;">21.4W<sub>RMS</sub></td></tr>
      <tr><td><b>Power Draw</b> (avg, real)</td><td style="text-align: right;">{draw}W<sub>RMS</sub></td></tr>
      <tr><td><b>Electrical Efficiency</b> (W<sub>UV-C</sub>/W<sub>AC</sub>)</td><td style="text-align: right;">0.2%</td></tr>
    </tbody></table>
  </div>
</div>
<script type="text/javascript">Plotly.newPlot("x", [{{"name": "<table><tr><td>not</td><td>a fact</td></tr></table>"}}])</script>"""


def report_html(title="Lamp A", subtitle=None, power="98.2mW", price="$1,095 (not incl. tariffs)", eye="1.368m",
                draw="10.1", electrical=None, image=True, quick_facts=True):
    """A page with the parts of a real report that report_data reads, and the same quirks."""
    cover = f'<h1 class="nomargin" style="margin-bottom: -0.1em;">{title}</h1>\n'
    if subtitle:
        cover += f'\t<h2 class="nomargin">{subtitle}</h2>\n'
    facts = f"""
<div style="text-align: center; width: 100%"><b>Quick Facts</b></div>
<table class="pure-table" style="width:100%;"><tbody>
  <tr><td colspan=2 style="text-align: center; font-weight: bold;">Power &amp; Pattern</th></tr>
  <tr><td colspan=2 style="text-align: center; font-style: italic;">(All reported values after stabilization)</td></tr>
  <tr><td style="font-weight: bold;">Total UVC Optical Power</td><td>{power}</td></tr>
  <tr><td style="font-weight: bold;">1m Peak Irradiance</td><td>9.5μW/cm²</td></tr>
  <!-- <tr><td style="font-weight: bold;">Radiant Intensity Distribution FWHM</td><td>65.0°</td></tr> -->
</tbody></table>
<table class="pure-table" style="width:100%;"><tbody>
  <tr><td colspan=2 style="text-align: center; font-weight: bold;">Safety</th></tr>
  <tr><td style="font-weight: bold;">Power above 240nm</td><td>0.4mW (0.4%)</td></tr>
  <tr><td style="font-weight: bold;">\\(w_s / S(222\\mathrm{{nm}})\\) (ANSI/IES Eye Limit)</td><td>110.0%</td></tr>
</tbody></table>
<table class="pure-table" style="width:100%;">
  <thead><tr><th colspan=2 style="text-align: center;">Considered Article</th></tr></thead>
  <tbody>
    <tr><td class="acq-q">Manufacturer</td><td class="acq-a">Bright &amp; Co</td></tr>
    <tr><td class="acq-q">— Model Name</td><td class="acq-a">A &lt;One&gt;</td></tr>
    <tr><td class="acq-q">Acquisition Price</td><td class="acq-a">{price}</td></tr>
  </tbody>
</table>""" if quick_facts else ""
    picture = ('<img src="data:image/png;base64,%s" style="max-height:20em;">\n<br/>'
               % base64.b64encode(PIXEL).decode()) if image else ""
    if electrical is None:
        electrical = ELECTRICAL_TABLE.format(draw=draw)
    exposure = "".join(EXPOSURE_TABLE.format(standard=s, distance=d)
                       for s, d in (("IES/ANSI Eye", eye), ("IES/ANSI Skin", "0.804m"), ("IEC", "3.419m")))
    return f"""<html><head><title>r</title></head><body>
<img src="data:image/png;base64,{base64.b64encode(PIXEL).decode()}" style="height:80px;">
<h3 class="nomargin textsc">REPORT OF TEST</h3>
{cover}<h4 class="nomargin">Rev R00 — June 11, 2025</h4>
{facts}
<div class="pad-box">{picture}<i>Reference Image</i></div>
<h2><a href="#s-4-spectral-output" id="s-4-spectral-output">§4</a>: Spectral Output</h2>
<h3>Not a standard</h3><table><tr style="font-weight: bold"><td>9m</td></tr></table>
<h2><a href="#s-5-exposure-limits" id="s-5-exposure-limits">§5</a>: Exposure Limits
</h2>
<p>A highlighted row indicates the fail-safe distance.</p>{exposure}
<h2><a href="#s-8-electrical-characteristics" id="s-8-electrical-characteristics">§8</a>: Electrical Characteristics
</h2>{electrical}
<h2><a href="#s-9-considered-article-details" id="s-9-considered-article-details">§9</a>: Considered Article Details</h2>
<table><tbody><tr><td>Serial</td><td>123</td></tr></tbody></table>
</body></html>"""


class ReadsAReport(unittest.TestCase):
    def read(self, **parts):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.html"
            path.write_text(report_html(**parts), encoding="utf-8")
            return report_data.read_report(path), report_data.reference_image(path)

    def test_groups_and_facts_in_the_reports_order_and_words(self):
        report, _ = self.read()
        self.assertEqual([g.name.plain for g in report.groups],
                         ["Power & Pattern", "Safety", "Considered Article", "Exposure Limits", "Electrical Characteristics"])
        self.assertEqual(report.group("Power & Pattern").note.plain, "(All reported values after stabilization)")
        self.assertEqual(report.find("Power & Pattern", "Total UVC Optical Power").value.plain, "98.2mW")
        self.assertEqual(report.find("Considered Article", "— Model Name").value.plain, "A <One>")
        self.assertEqual(report.find("Considered Article", "— Model Name").value.html, "A &lt;One&gt;")
        self.assertEqual(report.find("Considered Article", "Manufacturer").value.html, "Bright &amp; Co")

    def test_cover_lines(self):
        report, _ = self.read(title="Lamp A", subtitle="(Diffused Optics)")
        self.assertEqual((report.title.plain, report.subtitle.plain, report.revision_line.plain),
                         ("Lamp A", "(Diffused Optics)", "Rev R00 — June 11, 2025"))
        self.assertIsNone(self.read()[0].subtitle)

    def test_what_a_report_comments_out_stays_out(self):
        report, _ = self.read()
        self.assertEqual([f.label.plain for f in report.group("Power & Pattern").facts],
                         ["Total UVC Optical Power", "1m Peak Irradiance"])

    def test_formula_and_subscripts_in_labels(self):
        report, _ = self.read()
        fact = report.find("Safety", "w_s / S(222nm) (ANSI/IES Eye Limit)")
        self.assertEqual(fact.label.html, "w<sub>s</sub> / S(222nm) (ANSI/IES Eye Limit)")
        self.assertEqual(fact.value.plain, "110.0%")
        fact = report.find("Electrical Characteristics", "Electrical Efficiency (W_UV-C/W_AC)")
        self.assertEqual(fact.label.html, "Electrical Efficiency (W<sub>UV-C</sub>/W<sub>AC</sub>)")
        self.assertEqual(report_data.Text(r"\(x \frac{1}{2}\)").plain, r"x \frac{1}{2}")  # unknown TeX is left alone

    def test_exposure_limit_is_the_highlighted_row_of_each_standard(self):
        report, _ = self.read(eye="1.368m")
        self.assertEqual([(f.label.plain, f.value.plain) for f in report.group("Exposure Limits").facts],
                         [("IES/ANSI Eye", "1.368m"), ("IES/ANSI Skin", "0.804m"), ("IEC", "3.419m")])

    def test_electrical_table_with_the_supply_first_and_no_chart_data(self):
        report, _ = self.read(draw="10.1")
        group = report.group("Electrical Characteristics")
        self.assertEqual([(f.label.plain, f.value.plain) for f in group.facts], [
            ("Test power supply", "External 12VDC Supply GE18I12"),
            ("Power Draw (avg, apparent)", "21.4W_RMS"),
            ("Power Draw (avg, real)", "10.1W_RMS"),
            ("Electrical Efficiency (W_UV-C/W_AC)", "0.2%")])
        self.assertEqual(group.find("Power Draw (avg, real)").value.html, "10.1W<sub>RMS</sub>")
        self.assertIsNone(group.find("Power Draw"))          # two labels start this way
        self.assertIsNotNone(group.find("Electrical Efficiency"))  # only one starts this way

    def test_a_sentence_in_place_of_electrical_measurements_becomes_the_note(self):
        sentence = "Power not assessed or report not available at this time."
        report, _ = self.read(electrical=f"\n\t\t{sentence}\n</div></div>")
        group = report.group("Electrical Characteristics")
        self.assertEqual((group.facts, group.note.plain), ([], sentence))

    def test_reference_image(self):
        report, image = self.read(image=True)
        self.assertTrue(report.has_image)
        self.assertEqual(image, ("image/png", PIXEL))
        report, image = self.read(image=False)  # only the logo, far above the caption
        self.assertFalse(report.has_image)
        self.assertIsNone(image)

    def test_a_page_that_is_not_a_report(self):
        with self.assertRaises(report_data.ReportError):
            self.read(quick_facts=False)


class SortNumber(unittest.TestCase):
    def test_values_as_the_reports_write_them(self):
        for text, number in (("161.9mW", 161.9), ("0.6mW (0.4%)", 0.6), ("1.368m", 1.368), ("12.9W_RMS", 12.9),
                             ("$1,095 (not incl. tariffs)", 1095), ("$3950", 3950), ("Complementary ($1,350)", 1350),
                             ("Complementary", None), ("N/A", None), ("X", None), ("January 2024", None)):
            self.assertEqual(build.sort_number(text), number, text)


class FixturePage(unittest.TestCase):
    """A reports folder with two stand-in reports, and the real reports-v2 templates."""

    FACTS = [
        {"group": "Considered Article", "facts": [
            {"fact": "Manufacturer"},
            {"fact": "Acquisition Price", "compare": True}]},
        {"group": "Power & Pattern", "note": "(All reported values after stabilization)", "facts": [
            {"fact": "Total UVC Optical Power", "compare": True}]},
        {"group": "Safety", "facts": [
            {"fact": "w_s / S(222nm) (ANSI/IES Eye Limit)", "compare": True, "note": "A lower value is better."}]},
        {"group": "Exposure Limits", "facts": [
            {"fact": "IES/ANSI Eye", "compare": True}]},
        {"group": "Electrical Characteristics", "facts": [
            {"fact": "Test power supply"},
            {"fact": "Power Draw (avg, real)", "compare": True}]},
    ]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.reports, self.src, self.out = tmp / "reports", tmp / "reports-v2", tmp / "out"
        shutil.copytree(ROOT / "reports" / "templates", self.reports / "templates")
        shutil.copytree(ROOT / "reports" / "pages", self.reports / "pages")
        (self.reports / "static").mkdir()
        (self.reports / "static" / "main.css").write_text("body{}")
        (self.reports / "static" / "logo.png").write_bytes(b"png")
        (self.reports / "assays").mkdir()
        (self.reports / "site.json").write_text(json.dumps({
            "base_url": "https://reports.example.test", "title": "Test Reports",
            "analytics_id": "G-TEST", "default_notes": "<p>No notes.</p>"}))
        (self.reports / "assays.json").write_text(json.dumps([
            {"id": ID_A, "title": "Lamp A", "date": "2024-05-24", "revision": 0},
            {"id": ID_B, "title": "Lamp B & Co", "date": "2025-01-02", "revision": 3}]))
        self.stem_a, self.stem_b = f"lamp a--{ID_A}--R00", f"lamp b & co--{ID_B}--R03"
        self.report(self.stem_a, title="Lamp A", power="98.2mW", price="$1,095 (not incl. tariffs)", eye="1.368m", draw="10.1")
        self.report(self.stem_b, title="Lamp B & Co", subtitle="(Diffused Optics)", power="24.55mW", price="Complementary",
                    eye="0.5m", electrical="\n\tPower not assessed.\n</div>", image=False)
        shutil.copytree(ROOT / "reports-v2" / "templates", self.src / "templates")
        shutil.copytree(ROOT / "reports-v2" / "static", self.src / "static")
        (self.src / "images").mkdir()
        (self.src / "images" / f"{ID_A}--R00.jpg").write_bytes(b"jpeg")
        self.facts = json.loads(json.dumps(self.FACTS))
        self.save()

    def report(self, stem, **parts):
        (self.reports / "assays" / f"{stem}.html").write_text(report_html(**parts), encoding="utf-8")
        (self.reports / "assays" / f"{stem}.ies").write_text("IESNA")
        (self.reports / "assays" / f"{stem}-spectrum.csv").write_text("nm,w\n")

    def save(self):
        (self.src / "facts.json").write_text(json.dumps(self.facts), encoding="utf-8")

    def build(self, **options):
        info = build.build_reports_v2(self.src, self.reports, self.out, **options)
        self.page = (self.out / "index.html").read_text(encoding="utf-8")
        return info

    def table_rows(self):
        body = self.page.split("<tbody>")[1].split("</tbody>")[0]
        return [re.findall(r'<t[dh]\b[^>]*data-value="([^"]*)"', row) for row in body.split("<tr>")[1:]]


class BuildsThePage(FixturePage):
    def test_files(self):
        info = self.build()
        self.assertEqual(info["lamps"], 2)
        for rel in ("index.html", "styles.css", "sort.js", "osluv-logo.svg", "favicon.png",
                    "fonts/schibsted-grotesk-english.woff2", f"images/{ID_A}--R00.jpg"):
            self.assertTrue((self.out / rel).is_file(), rel)
        self.assertIn("<title>Test Reports</title>", self.page)
        self.assertIn(b"googletagmanager.com/gtag/js?id=G-TEST", (self.out / "index.html").read_bytes())

    def test_table_has_one_row_per_lamp_newest_first_and_one_column_per_compared_fact(self):
        self.build()
        self.assertEqual(self.table_rows(), [
            ["Lamp B &amp; Co", "", "24.55", "110.0", "0.5", "", "2025-01-02"],
            ["Lamp A", "1095.0", "98.2", "110.0", "1.368", "10.1", "2024-05-24"]])
        headings = re.findall(r'<th scope="col" class="([^"]*)" data-sort="(\w+)" data-col="(\d+)">(.*?)</th>', self.page)
        self.assertEqual(headings, [
            ("text start", "number", "1", "Acquisition Price"),
            ("num start", "number", "2", "Total UVC Optical Power"),
            ("num start", "number", "3", "w<sub>s</sub> / S(222nm) (ANSI/IES Eye Limit)"),
            ("num start", "number", "4", "IES/ANSI Eye"),
            ("num start", "number", "5", "Power Draw (avg, real)")])
        self.assertIn('data-col="6" aria-sort="descending">Publication</th>', self.page)
        self.assertEqual(re.findall(r'colspan="(\d)" class="group start">([^<]*)<', self.page), [
            ("1", "Considered Article"), ("1", "Power &amp; Pattern"), ("1", "Safety"),
            ("1", "Exposure Limits"), ("1", "Electrical Characteristics")])

    def test_cells_show_the_reports_text_with_a_bar_for_plain_measurements(self):
        self.build()
        self.assertIn('<td class="num start bar" data-value="98.2" style="--share:1.000">98.2mW</td>', self.page)
        self.assertIn('<td class="num start bar" data-value="24.55" style="--share:0.250">24.55mW</td>', self.page)
        self.assertIn('<td class="num start bar" data-value="10.1" style="--share:1.000">10.1W<sub>RMS</sub></td>', self.page)
        # a price is sorted by its amount but gets no bar; a missing value is an empty cell
        self.assertIn('<td class="text start" data-value="1095.0" style="--share:0">$1,095 (not incl. tariffs)</td>', self.page)
        self.assertIn('<td class="text start" data-value="" style="--share:0">Complementary</td>', self.page)
        self.assertIn('<td class="num start" data-value="" style="--share:0"></td>', self.page)

    def test_notes_under_the_table_come_from_facts_json(self):
        self.build()
        self.assertIn("<div><dt>Power &amp; Pattern</dt><dd>(All reported values after stabilization)</dd></div>", self.page)
        self.assertIn("<div><dt>w<sub>s</sub> / S(222nm) (ANSI/IES Eye Limit)</dt><dd>A lower value is better.</dd></div>", self.page)

    def test_sheet_lists_every_listed_fact_the_report_has(self):
        self.build()
        sheet_b, sheet_a = self.page.split('<article class="sheet"')[1:]  # newest first
        self.assertIn(f'id="{ID_A}"', sheet_a)
        self.assertIn("<div><dt>Manufacturer</dt><dd>Bright &amp; Co</dd></div>", sheet_a)
        self.assertIn("<div><dt>Test power supply</dt><dd>External 12VDC Supply GE18I12</dd></div>", sheet_a)
        self.assertIn("<div><dt>Power Draw (avg, real)</dt><dd>10.1W<sub>RMS</sub></dd></div>", sheet_a)
        self.assertNotIn("Model Name", sheet_a)  # in the report, not in facts.json
        self.assertIn('<p class="note">(All reported values after stabilization)</p>', sheet_a)
        self.assertIn('<p class="configuration"></p>', sheet_a)
        self.assertIn(f'<figure class="picture"><img src="images/{ID_A}--R00.jpg" alt="Lamp A" loading="lazy"></figure>', sheet_a)
        # the other report gives a sentence instead of measurements, a configuration, and no picture
        self.assertIn('<p class="note">Power not assessed.</p>\n            <dl></dl>', sheet_b)
        self.assertIn('<p class="configuration">(Diffused Optics)</p>', sheet_b)
        self.assertIn('<p class="revision">Rev R00 — June 11, 2025</p>', sheet_b)
        self.assertIn('<figure class="picture"></figure>', sheet_b)

    def test_links_lead_to_the_reports_site(self):
        self.build()
        base = "https://reports.example.test"
        for href in (f"{base}/", f"{base}/about/process/", f"{base}/about/scoring/",
                     f"{base}/static/assay/lamp%20a--{ID_A}--R00.html",
                     f"{base}/static/assay/lamp%20a--{ID_A}--R00.ies",
                     f"{base}/static/assay/lamp%20a--{ID_A}--R00-spectrum.csv",
                     f"{base}/static/assay/lamp%20b%20%26%20co--{ID_B}--R03.html",
                     "https://illuminate.osluv.org/?preview_lamp=Lamp%20B%20%26%20Co", f"#{ID_B}"):
            self.assertIn(f'href="{href}"', self.page)
        self.assertNotIn("&#x2F;", self.page)

    def test_another_address_for_the_reports_site(self):
        self.build(reports_url="http://localhost:8001/")
        self.assertIn(f'href="http://localhost:8001/static/assay/lamp%20a--{ID_A}--R00.html"', self.page)
        self.assertNotIn("reports.example.test", self.page)

    def test_links_are_checked_against_a_reports_site_built_alongside(self):
        built = Path(self.tmp.name) / "built-reports"
        build.build_reports(self.reports, built)
        self.build(reports_out=built)
        (built / "about" / "scoring" / "index.html").unlink()
        with self.assertRaises(build.BuildError) as caught:
            self.build(reports_out=built)
        self.assertIn("about/scoring/", str(caught.exception))

    def test_build_says_what_is_blank_and_what_has_no_picture(self):
        (self.src / "images" / f"{ID_A}--R00.jpg").unlink()
        notes = self.build()["notes"]
        self.assertEqual(notes, [
            "Lamp A (R00) has no picture; run scripts/make_thumbnails.py",
            "left blank where a report does not give a value: Lamp B & Co (2)"])
        self.assertIn('<span class="thumb"></span>', self.page)

    def test_a_fact_no_report_has_gives_an_empty_column_under_its_own_name(self):
        self.facts[1]["facts"].append({"fact": "Beam <Width>", "compare": True})
        self.save()
        info = self.build()
        self.assertIn('data-sort="text" data-col="3">Beam &lt;Width&gt;</th>', self.page)
        self.assertEqual(info["notes"], ["left blank where a report does not give a value: Lamp B & Co (3), Lamp A (1)"])

    def test_a_file_that_is_not_a_report_is_listed_without_values(self):
        (self.reports / "assays" / f"{self.stem_b}.html").write_text("<html><head></head><body>later</body></html>")
        info = self.build()
        self.assertIn("Lamp B & Co: its report has no Quick Facts box, so no values are shown for it", info["notes"])
        self.assertEqual(self.table_rows()[0], ["Lamp B &amp; Co", "", "", "", "", "", "2025-01-02"])
        self.assertIn(f'href="https://reports.example.test/static/assay/lamp%20b%20%26%20co--{ID_B}--R03.html"', self.page)

    def test_report_source_files_are_not_modified(self):
        before = {p.name: p.read_bytes() for p in (self.reports / "assays").iterdir()}
        self.build()
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.reports / "assays").iterdir()})

    def test_refuses_a_broken_layout_file_or_a_stray_index(self):
        for bad in ({"group": "Safety"}, [], [{"facts": []}], [{"group": "Safety", "facts": ["Power above 240nm"]}]):
            (self.src / "facts.json").write_text(json.dumps(bad))
            with self.assertRaises(build.BuildError):
                self.build()
        self.save()
        (self.src / "static" / "index.html").write_text("stray")
        with self.assertRaises(build.BuildError):
            self.build()

    def test_a_missing_page_file_is_reported(self):
        (self.src / "static" / "sort.js").unlink()
        with self.assertRaises(build.BuildError) as caught:
            self.build()
        self.assertIn("sort.js", str(caught.exception))


class CombinedSite(FixturePage):
    def setUp(self):
        super().setUp()
        self.www = Path(self.tmp.name) / "www"
        self.www.mkdir()
        (self.www / "index.html").write_text("<html><head></head><body>home</body></html>")

    def test_page_sits_beside_the_reports_and_links_into_them(self):
        info = build.build_pages(self.www, self.reports, self.out, "https://example.github.io/repo", self.src)
        page = (self.out / "reports-v2" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="https://example.github.io/repo/reports/static/assay/lamp%20a--{ID_A}--R00.html"', page)
        self.assertTrue((self.out / "reports" / "static" / "assay" / f"{self.stem_a}.html").is_file())
        self.assertNotIn(b"googletagmanager", (self.out / "index.html").read_bytes())
        self.assertEqual(info["files"], sum(1 for p in self.out.rglob("*") if p.is_file()))

    def test_without_the_page_the_layout_is_as_before(self):
        build.build_pages(self.www, self.reports, self.out, "https://example.github.io/repo")
        self.assertFalse((self.out / "reports-v2").exists())

    def test_refuses_a_colliding_folder(self):
        (self.www / "reports-v2").mkdir()
        with self.assertRaises(build.BuildError):
            build.build_pages(self.www, self.reports, self.out, "https://example.github.io/repo", self.src)


class RealPage(unittest.TestCase):
    """The published reports and the real facts.json."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.out = Path(cls.tmp.name) / "reports-v2"
        cls.info = build.build_reports_v2(ROOT / "reports-v2", ROOT / "reports", cls.out)
        cls.page = (cls.out / "index.html").read_text(encoding="utf-8")
        cls.listed = build.load_assays(ROOT / "reports", "")
        cls.reports = [report_data.read_report(ROOT / "reports" / "assays" / f"{a.file_stem}.html") for a in cls.listed]

    def test_every_listed_report_is_on_the_page(self):
        self.assertEqual(self.info["lamps"], len(self.listed))
        for assay in self.listed:
            self.assertIn(f'<article class="sheet" id="{assay.id}">', self.page)

    def test_every_report_can_be_read(self):
        self.assertEqual([n for n in self.info["notes"] if "no values are shown" in n], [])
        for assay, report in zip(self.listed, self.reports):
            self.assertEqual(report.title.plain, assay.title)
            for group in ("Power & Pattern", "Safety", "Considered Article", "Exposure Limits", "Electrical Characteristics"):
                self.assertIsNotNone(report.group(group), f"{assay.title}: {group}")

    def test_every_fact_in_facts_json_is_a_label_some_report_uses(self):
        for group in json.loads((ROOT / "reports-v2" / "facts.json").read_text(encoding="utf-8")):
            for fact in group["facts"]:
                self.assertTrue(any(r.find(group["group"], fact["fact"]) for r in self.reports),
                                f'{group["group"]} / {fact["fact"]}')

    def test_every_report_with_a_reference_image_has_its_picture(self):
        self.assertEqual([n for n in self.info["notes"] if "no picture" in n], [])

    def test_page_references_only_files_it_ships(self):
        css = (ROOT / "reports-v2" / "static" / "styles.css").read_text(encoding="utf-8")
        for ref in re.findall(r'url\("([^"]+)"\)', css):
            if not ref.startswith("data:"):
                self.assertTrue((self.out / ref).is_file(), ref)


if __name__ == "__main__":
    unittest.main()
