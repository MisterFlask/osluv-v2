#!/usr/bin/env python3
"""Build the Osluv websites into dist/.

    python3 build.py                                    # dist/www and dist/reports
    python3 build.py --base-url http://localhost:8001   # reports links point at a local preview
    python3 build.py --pages https://example.github.io/repo   # dist/pages: both sites as one

www/ is published as it is, except that its pages load styles.css under an
address that changes with the stylesheet's contents (see build_www), and that
the home page's chart of lamps is filled in from the reports (see lamp_rows).
The reports site is generated from:

    reports/site.json      base URL, site title, analytics id, main site's address
    reports/assays.json    the published reports: id, title, date, revision,
                           and where each lamp is sold
    reports/assays/        the report files, published under /static/assay/
    reports/pages/         extra pages (about/...), one HTML fragment each
    reports/templates/     page templates
    reports/static/        files published at the site root as they are
    reports/legacy/        frozen files the old server answered for

The index compares the reports' headline values. Those are read from the
report files themselves (see COLUMNS), never typed in.

The build stops with an explanation if a listed report has no files, if a
headline value cannot be found in a report, or if a generated page links to
something that is not in the output.

Standard library only; Python 3.8 or newer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import sys
import urllib.parse
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*(\|\s*safe\s*)?\}\}")
PAGE_TITLE = re.compile(r"\A<!--\s*title:\s*(.+?)\s*-->\n")
LINK = re.compile(r"""\b(?:href|src)\s*=\s*"([^"]*)\"""")
REPORT_SUFFIXES = (".html", ".ies", "-spectrum.csv")

# The comparison on the index: only figures a buyer can act on. Two are from
# the "Quick Facts" box on a report's first page, under the name the report
# gives them; the distance is the highlighted row of the report's ANSI/IES eye
# table. The reports have other figures too (peak irradiance, the eye limit
# ratio), left out here because a buyer can do nothing with them.
# To add, drop or reorder a column, change this list; FACTS below says where
# in a report each value is found.
#   key, heading, the heading's second line (HTML), unit printed after the value,
#   and what the figure means, shown when a visitor points at the heading.
# The explanations follow the reports' own definitions. Note that "Total UVC
# optical power" is the report's Total UV row (200-400 nm), not its UVC row,
# and "Power above 240 nm" has no upper bound.
COLUMNS = [
    ("output",    "Total UVC optical power",               "mW",                   "",
     "All the ultraviolet light the lamp gives off, from 200 to 400\u00a0nm, "
     "as the reports give it for a warmed-up lamp."),
    ("distance",  "8-hour safe distance",                  "ANSI/IES eye limit",   "\u00a0m",
     "The closest you can stay for 8 hours in the brightest part of the beam "
     "without going over the ANSI/IES exposure limit for eyes. It is for one "
     "lamp on its own."),
    ("above_240", "Power above 240\u00a0nm",                "share of total",       "%",
     "The share of the lamp\u2019s output at wavelengths above 240\u00a0nm. Most "
     "of it is 240\u2013300\u00a0nm light, which counts far more toward the ANSI/IES "
     "exposure limits than far-UVC light does, so lower is better."),
]

# Where each value sits in a report file: the text that opens the part of the
# report to look in, how far to look, and the pattern whose group is the
# number as the report prints it.
_NUMBER = rb"(\d+(?:\.\d+)?)"
_QUICK_FACTS = (b"<b>Quick Facts</b>", 4000)
# The row of an exposure table where 8 hours uses exactly 100% of the limit.
# It must be in the table that follows the opening text, not a later one.
_LIMIT_ROW = (rb"(?s)\A(?:(?!</table>).)*?<td>" + _NUMBER +
              rb"m</td>\s*<td>[^<]*</td>\s*<td>[^<]*</td>\s*<td>100\.0%</td>")
FACTS = {
    "output":    (*_QUICK_FACTS, rb"Total UVC Optical Power</td>\s*<td>" + _NUMBER + rb"mW<"),
    "distance":  (b"<h3>IES/ANSI Eye</h3>", 8000, _LIMIT_ROW),
    "above_240": (*_QUICK_FACTS, rb"Power above 240nm</td>\s*<td>[^<(]*\(" + _NUMBER + rb"%\)"),
}
# Figures a report may go without, which then show as a dash. None at
# present: every report has all of its Quick Facts.
OPTIONAL_FACTS: set = set()
# Figures shown only on a lamp's own page, and only where its report has them:
# key, heading, unit, what it means, and where the report has it.
DETAILS = [
    ("skin_distance", "8-hour distance for skin", "\u00a0m",
     "The same distance for the ANSI/IES skin limit. The eye distance is the one to plan around.",
     (b"<h3>IES/ANSI Skin</h3>", 8000, _LIMIT_ROW)),
    ("electricity", "Electricity used", "\u00a0W",
     "The power the lamp drew from the outlet during the test, including its power supply.",
     (b"Power Draw", 1500, rb"(?s)\(avg, real\).{0,200}?>\s*" + _NUMBER + rb"\s*W")),
]
# A script the report generator adds from polyfill.io, a domain that changed
# hands in 2024 and was reported to serve malicious code. The reports do not
# need it in any current browser, so it is taken out as they are published.
POLYFILL = re.compile(rb"""<script[^>]*\bsrc=["'][^"']*polyfill\.io/[^"']*["'][^>]*>\s*</script>""")
POLYFILL_REMOVED = b"<!-- polyfill.io script removed -->"
# The line under the lamp's name on a report's cover: how the lamp was set up
# for the test, when the report says.
TESTED_AS = (b"REPORT OF TEST</h3>", 800, rb"</h1>\s*<h2[^>]*>([^<]*)</h2>")
# Where the home page's chart of lamps goes in www/index.html.
LAMPS_HERE = "<!-- lamps: build.py writes one row per report here -->"


class BuildError(Exception):
    """Something in the source is wrong; the message says what to fix."""


def escape(text: str) -> str:
    """HTML-escape exactly as the site's previous generator did.

    It also escaped "/", which is why links in the output read
    "https:&#x2F;&#x2F;...". Browsers treat that the same as a plain slash;
    it is kept so the output can be compared byte for byte with the old site.
    """
    for char, entity in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"),
                         ('"', "&quot;"), ("'", "&#x27;"), ("/", "&#x2F;")):
        text = text.replace(char, entity)
    return text


def xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Templates:
    """`{{ name }}` inserts an escaped value, `{{ name | safe }}` a raw one."""

    def __init__(self, directory: Path):
        self.directory = directory

    def render(self, name: str, **values: str) -> str:
        path = self.directory / name
        text = path.read_text(encoding="utf-8")

        def fill(match):
            key = match.group(1)
            if key not in values:
                raise BuildError(f"{path}: no value for {{{{ {key} }}}}")
            return values[key] if match.group(2) else escape(values[key])

        return PLACEHOLDER.sub(fill, text)


class Assay:
    def __init__(self, raw: dict, default_notes: str, where: str):
        missing = [k for k in ("id", "title", "date", "revision") if k not in raw]
        if missing:
            raise BuildError(f"{where}: missing {', '.join(missing)}")
        self.id = raw["id"]
        self.title = raw["title"]
        if not isinstance(self.id, str) or not UUID.match(self.id):
            raise BuildError(f"{where}: id must be a lowercase UUID, got {self.id!r}")
        if not isinstance(self.title, str) or not self.title.strip():
            raise BuildError(f"{where}: title is empty")
        try:
            self.date = dt.date.fromisoformat(raw["date"])
        except (TypeError, ValueError):
            raise BuildError(f"{where}: date must be YYYY-MM-DD, got {raw['date']!r}") from None
        if not isinstance(raw["revision"], int) or isinstance(raw["revision"], bool) or raw["revision"] < 0:
            raise BuildError(f"{where}: revision must be a whole number (0 for R00), got {raw['revision']!r}")
        self.revision = f"R{raw['revision']:02d}"
        # Optional: the page where the lamp can be bought, or false if it is no
        # longer sold; left out, the index says nothing either way.
        self.store = raw.get("store", ...)  # ... means not given
        if self.store is not ... and self.store is not False and not (
                isinstance(self.store, str) and re.fullmatch(r"https?://[^\s\"<>]+", self.store)):
            raise BuildError(f"{where}: store must be the address of the page where the lamp is sold "
                             f"(https://...), or false if it is no longer sold; got {self.store!r}")
        self.file_stem = raw.get("file_stem") or f"{self.title.lower()}--{self.id}--{self.revision}"
        # Optional: what the report says about its test that matters when
        # comparing lamps, each a sentence of plain text.
        self.caveats = raw.get("caveats", [])
        if not isinstance(self.caveats, list) or not all(isinstance(c, str) and c.strip() for c in self.caveats):
            raise BuildError(f"{where}: caveats must be a list of sentences, got {self.caveats!r}")
        self.own_notes = bool(raw.get("notes"))  # the default is only for the feed
        self.notes = (raw.get("notes") or default_notes).strip() + "\n"

    @property
    def files(self):
        return [self.file_stem + suffix for suffix in REPORT_SUFFIXES]


def find_in_report(data: bytes, where: tuple):
    """The pattern's group, as text, or None if the report does not have it."""
    opening, reach, pattern = where
    at = data.find(opening)
    if at == -1:
        return None
    match = re.search(pattern, data[at:at + reach])
    return match.group(1).decode("utf-8") if match else None


def read_report(path: Path):
    """The headline values of a report file, and how the lamp was tested.

    Values stay as the text the report prints ("98.2", "1.368"), so the
    index shows the same digits as the report. A value the report does not
    have is None; only those in OPTIONAL_FACTS may be.
    """
    data = path.read_bytes()
    facts = {key: find_in_report(data, FACTS[key]) for key, *_ in COLUMNS}
    absent = [heading for key, heading, *_ in COLUMNS if facts[key] is None and key not in OPTIONAL_FACTS]
    if absent:
        raise BuildError(
            f"{path}: could not find {', '.join(absent)} in this report. The index compares these values "
            f"across reports; FACTS in build.py says where each is looked for.")
    tested_as = html.unescape(find_in_report(data, TESTED_AS) or "").strip()
    if tested_as.startswith("("):  # the cover prints it in brackets
        tested_as = tested_as[1:-1] if tested_as.endswith(")") else tested_as[1:]
    details = {key: find_in_report(data, where) for key, _, _, _, where in DETAILS}
    return facts, tested_as.strip(), details


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BuildError(f"{path} is missing") from None
    except json.JSONDecodeError as err:
        raise BuildError(f"{path} is not valid JSON: {err}") from None


def load_assays(src: Path, default_notes: str) -> list[Assay]:
    raw = read_json(src / "assays.json")
    if not isinstance(raw, list):
        raise BuildError(f"{src / 'assays.json'}: expected a list of reports")
    assays = [Assay(item, default_notes, f"{src / 'assays.json'}, entry {n}")
              for n, item in enumerate(raw, 1)]
    seen: dict[str, str] = {}
    for assay in assays:
        if assay.id in seen:
            raise BuildError(f"{src / 'assays.json'}: {assay.title!r} and {seen[assay.id]!r} share the id {assay.id}")
        seen[assay.id] = assay.title
        absent = [name for name in assay.files if not (src / "assays" / name).is_file()]
        if absent:
            raise BuildError(
                f"{assay.title} ({assay.revision}) is listed in assays.json but these files are not in "
                f"{src / 'assays'}:\n  " + "\n  ".join(absent))
        assay.facts, assay.tested_as, assay.details = read_report(src / "assays" / assay.files[0])
    return assays


def write(out: Path, rel: str, text: str, generated: set):
    dest = out / rel
    if dest.exists():
        raise BuildError(f"{rel} is generated by the build but also exists in reports/static or reports/legacy")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(text.encode("utf-8"))
    generated.add(rel)


def copy_tree(src: Path, dest: Path):
    if not src.is_dir():
        return
    for path in sorted(src.rglob("*")):
        if path.is_file():
            target = dest / path.relative_to(src)
            if target.exists():
                raise BuildError(f"{path.relative_to(src)} is provided twice (static, legacy or assays)")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def rebase_legacy(legacy: Path, out: Path, canonical: str, base_url: str):
    """Point the frozen legacy pages at a different base URL.

    They were saved from the old server with its address written into every
    link. When the site is built for another address (a preview, or a
    subdirectory of another site) their links and logo have to follow.
    """
    swaps = [(canonical.encode(), base_url.encode()),
             (escape(canonical).encode(), escape(base_url).encode())]
    for path in sorted(legacy.rglob("*")):
        if path.is_file() and path.suffix in (".html", ".xml"):
            target = out / path.relative_to(legacy)
            data = target.read_bytes()
            for old, new in swaps:
                data = data.replace(old, new)
            target.write_bytes(data)


def atom_feed(site: dict, base_url: str, assays: list[Assay]) -> str:
    # Newest first; reports published on the same day are ordered by id.
    entries = sorted(assays, key=lambda a: a.id)
    entries.sort(key=lambda a: a.date, reverse=True)
    stamp = "{}T00:00:00+00:00".format
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en">',
        f"    <title>{xml_escape(site['title'])}</title>",
        f'    <link rel="self" type="application/atom+xml" href="{base_url}/atom.xml"/>',
        f'    <link rel="alternate" type="text/html" href="{base_url}"/>',
        '    <generator uri="https://www.getzola.org/">Zola</generator>',
        f"    <updated>{stamp(entries[0].date)}</updated>",
        f"    <id>{base_url}/atom.xml</id>",
    ]
    for assay in entries:
        url = f"{base_url}/assay/{assay.id}/"
        lines += [
            '    <entry xml:lang="en">',
            f"        <title>{xml_escape(assay.title)}</title>",
            f"        <published>{stamp(assay.date)}</published>",
            f"        <updated>{stamp(assay.date)}</updated>",
            "        ",
            "        <author>",
            "          <name>",
            "            ",
            "              Unknown",
            "            ",
            "          </name>",
            "        </author>",
            "        ",
            f'        <link rel="alternate" type="text/html" href="{url}"/>',
            f"        <id>{url}</id>",
            "        ",
            f'        <content type="html" xml:base="{url}">{escape(assay.notes)}</content>',
            "        ",
            "    </entry>",
        ]
    lines.append("</feed>")
    return "\n".join(lines) + "\n"


def sitemap(base_url: str, pages: list[str], assays: list[Assay]) -> str:
    urls = {f"{base_url}/": None, f"{base_url}/assay/": None}
    urls.update({f"{base_url}/{page}/": None for page in pages})
    urls.update({f"{base_url}/assay/{a.id}/": a.date.isoformat() for a in assays})
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in sorted(urls):
        lines += ["    <url>", f"        <loc>{url}</loc>"]
        if urls[url]:
            lines.append(f"        <lastmod>{urls[url]}</lastmod>")
        lines.append("    </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def feet(meters: str) -> str:
    """A distance in feet to one decimal, rounded up: never closer than the report says."""
    return str((Decimal(meters) / Decimal("0.3048")).quantize(Decimal("0.1"), rounding=ROUND_CEILING))


def remove_polyfill(directory: Path) -> int:
    """Take the polyfill.io script out of the published copies of the reports."""
    count = 0
    for path in sorted(directory.glob("*.html")):
        data = path.read_bytes()
        cleaned = POLYFILL.sub(POLYFILL_REMOVED, data)
        if cleaned != data:
            path.write_bytes(cleaned)
            count += 1
    return count


def analytics_snippet(analytics_id: str) -> bytes:
    return (
        '<!-- Google tag (gtag.js) -->'
        f'<script async src="https://www.googletagmanager.com/gtag/js?id={analytics_id}"></script>'
        "<script>  window.dataLayer = window.dataLayer || [];"
        "  function gtag(){dataLayer.push(arguments);}"
        "  gtag('js', new Date());"
        f"  gtag('config', '{analytics_id}');</script>"
    ).encode("utf-8")


def add_analytics(out: Path, analytics_id: str) -> int:
    """Put the analytics tag before </head> in every HTML file that lacks it.

    The old server did this in nginx as pages were served. Doing it here
    means the report files in reports/assays/ stay exactly as generated, and
    a new report gets the tag without anyone editing it.
    """
    snippet = analytics_snippet(analytics_id)
    marker = f"googletagmanager.com/gtag/js?id={analytics_id}".encode("utf-8")
    count = 0
    for path in sorted(out.rglob("*.html")):
        data = path.read_bytes()
        at = data.find(b"</head>")
        if at == -1 or marker in data:
            continue
        path.write_bytes(data[:at] + snippet + data[at:])
        count += 1
    return count


def check_links(out: Path, base_url: str, generated: set, main_url: str):
    """Every same-site link in a generated page must lead to a built file.

    `main_url` is the one address that may share this site's host without
    being part of it: the main site, when both are published together.
    """
    broken = []
    base = urllib.parse.urlsplit(base_url)
    base_path = base.path.rstrip("/")  # non-empty when the site lives in a subdirectory
    for rel in sorted(generated):
        if not rel.endswith(".html"):
            continue
        page_url = f"{base_url}/{rel[:-len('index.html')] if rel.endswith('index.html') else rel}"
        for raw in LINK.findall((out / rel).read_text(encoding="utf-8")):
            href = raw.replace("&#x2F;", "/").replace("&amp;", "&").replace("&#x27;", "'").replace("&quot;", '"')
            if href == main_url:
                continue
            target = urllib.parse.urlsplit(urllib.parse.urljoin(page_url, href))
            if (target.scheme, target.netloc) != (base.scheme, base.netloc):
                continue  # another site
            if not (target.path == base_path or target.path.startswith(base_path + "/")):
                broken.append(f"  {rel}: {href} (same host, but outside this site at {base_path}/)")
                continue
            path = urllib.parse.unquote(target.path[len(base_path):]).lstrip("/")
            candidates = [path + "index.html"] if path.endswith("/") or not path else [path, path + "/index.html"]
            if not any((out / c).is_file() for c in candidates):
                broken.append(f"  {rel}: {href}")
    if broken:
        shown = broken[:20] + ([f"  ... and {len(broken) - 20} more"] if len(broken) > 20 else [])
        raise BuildError("links to pages or files that are not in the built site:\n" + "\n".join(shown))


def build_reports(src: Path, out: Path, base_url: str | None = None, main_url: str | None = None) -> dict:
    site = read_json(src / "site.json")
    base_url = (base_url or site["base_url"]).rstrip("/")
    main_url = main_url or site["main_url"]  # where "Back to main site" leads
    templates = Templates(src / "templates")
    assays = load_assays(src, site["default_notes"])
    if not assays:
        raise BuildError(f"{src / 'assays.json'} lists no reports")

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    copy_tree(src / "legacy", out)
    if base_url != site["base_url"].rstrip("/"):
        rebase_legacy(src / "legacy", out, site["base_url"].rstrip("/"), base_url)
    copy_tree(src / "static", out)
    copy_tree(src / "assays", out / "static" / "assay")
    remove_polyfill(out / "static" / "assay")

    generated: set = set()

    css_version = fingerprint(src / "static" / "main.css")
    js_version = fingerprint(src / "static" / "sort.js")

    def page(rel: str, title: str | None, content: str):
        write(out, rel, templates.render(
            "base.html", base_url=base_url, main_url=main_url, content=content, css_version=css_version,
            figures=str(len(COLUMNS)),  # the stylesheet sizes the page and the comparison's columns from it
            page_title=f"{title} - {site['title']}" if title else site["title"]), generated)

    # Index: newest first; same-day reports in reverse id order, as before.
    listed = sorted(assays, key=lambda a: a.id, reverse=True)
    listed.sort(key=lambda a: a.date, reverse=True)
    def cell(a: Assay, key: str, unit: str) -> str:
        value = a.facts[key]
        if value is None:
            return templates.render("index_cell_blank.html")
        return templates.render("index_cell.html", value=value, unit=unit)

    def store(a: Assay) -> str:
        if a.store is ...:
            return ""
        if a.store is False:
            return templates.render("index_store_none.html")
        return templates.render("index_store.html", url=a.store)

    rows = "".join(
        templates.render("index_row.html", base_url=base_url, title=a.title, file_stem=a.file_stem,
                         store=store(a),
                         date_iso=a.date.isoformat(), date_number=str(a.date.toordinal()),
                         date=f"{a.date:%b} {a.date.day}, {a.date.year}",  # Jun 11, 2025
                         tested_as=a.tested_as, permalink=f"{base_url}/assay/{a.id}/",
                         cells="".join(cell(a, key, unit) for key, _, _, unit, _ in COLUMNS))
        for a in listed)
    headings = "".join(templates.render("index_heading.html", key=key, heading=heading, detail=detail, tip=tip)
                       for key, heading, detail, _, tip in COLUMNS)
    meanings = "".join(templates.render("index_meaning.html", heading=heading, tip=tip)
                       for _, heading, _, _, tip in COLUMNS)
    items = "".join(templates.render("index_difference.html", permalink=f"{base_url}/assay/{a.id}/",
                                     title=a.title, caveats=" ".join(a.caveats)) for a in listed if a.caveats)
    differences = templates.render("index_differences.html", items=items) if items else ""
    index = templates.render("index.html", rows=rows, headings=headings, meanings=meanings, differences=differences,
                             base_url=base_url, js_version=js_version)
    page("index.html", None, index)
    page("assay/index.html", None, index)  # the old site served the index here too

    def facts(a: Assay) -> str:
        known = [(key, heading, unit, tip, a.facts[key]) for key, heading, _, unit, tip in COLUMNS]
        known += [(key, heading, unit, tip, a.details[key]) for key, heading, unit, tip, _ in DETAILS]
        shown = []
        for key, heading, unit, tip, value in known:
            if value is None:
                continue
            text = value + (unit or "\u00a0mW")
            if key.endswith("distance"):
                text += f" ({feet(value)}\u00a0ft)"
            shown.append(templates.render("assay_fact.html", heading=heading, value=text, tip=tip))
        return "".join(shown)

    for a in assays:
        caveats = "".join(f"\t\t\t<li>{escape(c)}</li>\n" for c in a.caveats)
        page(f"assay/{a.id}/index.html", a.title,
             templates.render("assay.html", base_url=base_url, site_title=site["title"], title=a.title,
                              file_stem=a.file_stem, notes=a.notes if a.own_notes else "", facts=facts(a),
                              caveats=templates.render("assay_caveats.html", items=caveats) if caveats else "",
                              tested_as=f"Tested as: {a.tested_as}. " if a.tested_as else "",
                              date_iso=a.date.isoformat(), date=f"{a.date:%B} {a.date.day}, {a.date.year}",
                              store=f"\t\t<p>{store(a).strip()}</p>\n" if store(a) else "",
                              photo=templates.render("assay_photo.html", base_url=base_url, id=a.id, title=a.title)
                              if (src / "static" / "lamps" / f"{a.id}.jpg").is_file() else "",
                              report_size=f"{max(1, round((src / 'assays' / a.files[0]).stat().st_size / 1e6))} MB"))

    pages = []
    for path in sorted((src / "pages").rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        match = PAGE_TITLE.match(text)
        if not match:
            raise BuildError(f"{path}: the first line must be <!-- title: Page Title -->")
        rel = path.relative_to(src / "pages").with_suffix("").as_posix()
        pages.append(rel)
        page(f"{rel}/index.html", match.group(1),
             templates.render("page.html", base_url=base_url, site_title=site["title"],
                              title=match.group(1), body=text[match.end():]))

    write(out, "atom.xml", atom_feed(site, base_url, assays), generated)
    write(out, "sitemap.xml", sitemap(base_url, pages, assays), generated)

    tagged = add_analytics(out, site["analytics_id"]) if site.get("analytics_id") else 0
    check_links(out, base_url, generated, main_url)

    listed_files = {name for a in assays for name in a.files}
    unlisted = sorted(p.name for p in (src / "assays").iterdir() if p.is_file() and p.name not in listed_files)
    return {"assays": len(assays), "pages": len(pages), "tagged": tagged, "unlisted": unlisted,
            "files": sum(1 for p in out.rglob("*") if p.is_file())}


def fingerprint(path: Path) -> str:
    """A short hash of a file's contents, added to the address pages load it
    from (main.css?v=...). Hosts let browsers keep these files for a while
    (GitHub Pages: ten minutes), so without it a browser can pair a new page
    with an old stylesheet or script; the address changes with the contents,
    so it never does."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def lamp_rows(assays: list[Assay], indent: str) -> str:
    """The home page's chart: a table row per report, the most powerful lamp first.

    Power is rounded to a whole mW and the distance up to 0.1 m, so it is
    never closer than the report says. The bars are to scale with the first.
    """
    ranked = sorted(assays, key=lambda a: Decimal(a.facts["output"]), reverse=True)
    rows = []
    for assay in ranked:
        power, distance = Decimal(assay.facts["output"]), Decimal(assay.facts["distance"])
        width = (100 * power / Decimal(ranked[0].facts["output"])).quantize(Decimal("0.1"))
        rows += [
            "<tr>",
            f'  <th scope="row">{html.escape(assay.title)}</th>',
            f'  <td class="bar"><span style="width: {width}%"></span></td>',
            f"  <td>{power.quantize(Decimal('1'), rounding=ROUND_HALF_UP)}\u00a0mW</td>",
            f"  <td>{distance.quantize(Decimal('0.1'), rounding=ROUND_CEILING)}\u00a0m</td>",
            "</tr>",
        ]
    return ("\n" + indent).join(rows)


def build_www(src: Path, out: Path, reports: Path = ROOT / "reports") -> int:
    """Copy the main site, filling in its chart of lamps from the reports and
    adding a fingerprint to its stylesheet's address.

    The rows of the chart replace the comment LAMPS_HERE in index.html, so
    the home page cannot disagree with the reports.

    Hosts let browsers cache the stylesheet for a while (GitHub Pages: ten
    minutes), so a browser can show a new page with the old styles. The
    address the pages use, styles.css?v=<hash of its contents>, changes
    whenever the stylesheet does, so a browser always fetches the one that
    goes with the page.
    """
    if not (src / "index.html").is_file():
        raise BuildError(f"{src / 'index.html'} is missing")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    home = out / "index.html"
    text = home.read_text(encoding="utf-8")
    marker = re.search(r"( *)" + re.escape(LAMPS_HERE), text)
    if marker:
        rows = lamp_rows(load_assays(reports, ""), marker.group(1))
        home.write_bytes(text.replace(LAMPS_HERE, rows).encode("utf-8"))
    css = src / "styles.css"
    if css.is_file():
        version = fingerprint(css)
        # Pages in subfolders (schools/index.html) reach it as ../styles.css.
        link = re.compile(r'href="((?:\.\./)*styles\.css)"')
        for path in sorted(out.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            if link.search(text):
                text = link.sub(lambda m: f'href="{m.group(1)}?v={version}"', text)
                path.write_bytes(text.encode("utf-8"))
    return sum(1 for p in out.rglob("*") if p.is_file())


def build_pages(www: Path, reports: Path, out: Path, base_url: str) -> dict:
    """Both sites as one, for a host that gives a repository a single site.

    The main site sits at the root and the reports under /reports/.
    `base_url` is where the root will be served, for example
    https://example.github.io/repo or https://www.osluv.org.

    The two sites link to each other by their own addresses
    (www.osluv.org, reports.osluv.org). Here those links are pointed at the
    copies published together, so a visitor stays on the one site.
    """
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise BuildError(f"--pages needs a full URL such as https://example.github.io/repo, got {base_url!r}")
    base_url = base_url.rstrip("/")
    if (www / "reports").exists():
        raise BuildError(f"{www / 'reports'} would collide with the reports site in the combined layout")
    home = parts.path.rstrip("/") + "/"  # "/" on a domain of its own, "/repo/" on example.github.io/repo
    files = build_www(www, out, reports)

    # Links from the main site to the reports site's own address lead to the
    # copy under /reports/ instead.
    canonical = read_json(reports / "site.json")["base_url"].rstrip("/")
    to_reports = re.compile(r'href="%s(?:/|(?="))' % re.escape(canonical))
    for path in sorted(out.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        if to_reports.search(text):
            path.write_bytes(to_reports.sub(f'href="{home}reports/', text).encode("utf-8"))
    info = build_reports(reports, out / "reports", f"{base_url}/reports", main_url=f"{base_url}/")

    # The main site's 404 page sends visitors to "/". When the site lives in
    # a subdirectory (example.github.io/repo/), home is that subdirectory.
    page = out / "404.html"
    if home != "/" and page.is_file():
        text = page.read_text(encoding="utf-8")
        for needle in ('content="0; url=/"', 'href="/"'):
            if text.count(needle) != 1:
                raise BuildError(f"{www / '404.html'}: expected exactly one {needle} to point at the home page")
            text = text.replace(needle, needle[:-2] + home + '"')
        page.write_bytes(text.encode("utf-8"))

    info["files"] += files
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the Osluv websites into dist/.")
    ap.add_argument("--out", type=Path, default=ROOT / "dist", help="output directory (default: dist)")
    ap.add_argument("--base-url", help="override the reports site's base URL, e.g. for a local preview")
    ap.add_argument("--only", choices=("www", "reports"), help="build just one of the two sites")
    ap.add_argument("--pages", metavar="URL",
                    help="build one combined site into <out>/pages: the main site at URL, reports at URL/reports")
    args = ap.parse_args(argv)
    if args.pages and (args.only or args.base_url):
        ap.error("--pages cannot be combined with --only or --base-url")
    try:
        if args.pages:
            info = build_pages(ROOT / "www", ROOT / "reports", args.out / "pages", args.pages)
            print(f"pages:   {info['files']} files -> {args.out / 'pages'} "
                  f"(main site at {args.pages.rstrip('/')}/, {info['assays']} reports at {args.pages.rstrip('/')}/reports/)")
            return 0
        if args.only != "reports":
            count = build_www(ROOT / "www", args.out / "www")
            print(f"www:     {count} files -> {args.out / 'www'}")
        if args.only != "www":
            info = build_reports(ROOT / "reports", args.out / "reports", args.base_url)
            print(f"reports: {info['files']} files -> {args.out / 'reports'} "
                  f"({info['assays']} reports, {info['pages']} pages, analytics tag added to {info['tagged']} pages)")
            for name in info["unlisted"]:
                print(f"  note: {name} is in reports/assays/ but not in assays.json; published, not linked")
    except BuildError as err:
        print(f"build failed: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
