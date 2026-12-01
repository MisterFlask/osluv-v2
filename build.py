#!/usr/bin/env python3
"""Build the OSLUV websites into dist/.

    python3 build.py                                    # dist/www, dist/reports and dist/reports-v2
    python3 build.py --base-url http://localhost:8001   # reports links point at a local preview
    python3 build.py --pages https://example.github.io/repo   # dist/pages: all of it as one site

www/ is published as it is. The reports site is generated from:

    reports/site.json      base URL, site title, analytics id
    reports/assays.json    the published reports: id, title, date, revision
    reports/assays/        the report files, published under /static/assay/
    reports/pages/         extra pages (about/...), one HTML fragment each
    reports/templates/     page templates
    reports/static/        files published at the site root as they are
    reports/legacy/        frozen files the old server answered for

reports-v2 is one page: the same reports' headline values side by side, read
out of the report files themselves (report_data.py) and laid out as
reports-v2/facts.json says. It links to the reports site for everything else.

The build stops with an explanation if a listed report has no files, or if
a generated page links to something that is not in the output.

Standard library only; Python 3.8 or newer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import shutil
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # report_data.py sits beside this file

import report_data  # noqa: E402

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*(\|\s*safe\s*)?\}\}")
PAGE_TITLE = re.compile(r"\A<!--\s*title:\s*(.+?)\s*-->\n")
LINK = re.compile(r"""\b(?:href|src)\s*=\s*"([^"]*)\"""")
REPORT_SUFFIXES = (".html", ".ies", "-spectrum.csv")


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

    def __init__(self, directory: Path, escape=escape):
        self.directory = directory
        self.escape = escape

    def render(self, name: str, **values: str) -> str:
        path = self.directory / name
        text = path.read_text(encoding="utf-8")

        def fill(match):
            key = match.group(1)
            if key not in values:
                raise BuildError(f"{path}: no value for {{{{ {key} }}}}")
            return values[key] if match.group(2) else self.escape(values[key])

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
        self.file_stem = raw.get("file_stem") or f"{self.title.lower()}--{self.id}--{self.revision}"
        self.notes = (raw.get("notes") or default_notes).strip() + "\n"

    @property
    def files(self):
        return [self.file_stem + suffix for suffix in REPORT_SUFFIXES]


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


def check_links(out: Path, base_url: str, generated: set):
    """Every same-site link in a generated page must lead to a built file."""
    broken = []
    base = urllib.parse.urlsplit(base_url)
    base_path = base.path.rstrip("/")  # non-empty when the site lives in a subdirectory
    for rel in sorted(generated):
        if not rel.endswith(".html"):
            continue
        page_url = f"{base_url}/{rel[:-len('index.html')] if rel.endswith('index.html') else rel}"
        for raw in LINK.findall((out / rel).read_text(encoding="utf-8")):
            href = raw.replace("&#x2F;", "/").replace("&amp;", "&").replace("&#x27;", "'").replace("&quot;", '"')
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


def build_reports(src: Path, out: Path, base_url: str | None = None) -> dict:
    site = read_json(src / "site.json")
    base_url = (base_url or site["base_url"]).rstrip("/")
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

    generated: set = set()

    def page(rel: str, title: str | None, content: str):
        write(out, rel, templates.render(
            "base.html", base_url=base_url, content=content,
            page_title=f"{title} - {site['title']}" if title else site["title"]), generated)

    # Index: newest first; same-day reports in reverse id order, as before.
    listed = sorted(assays, key=lambda a: a.id, reverse=True)
    listed.sort(key=lambda a: a.date, reverse=True)
    rows = "".join(
        templates.render("index_row.html", base_url=base_url, title=a.title, file_stem=a.file_stem,
                         revision=a.revision, date_short=a.date.strftime("%m/%d/%y"),
                         permalink=f"{base_url}/assay/{a.id}/")
        for a in listed)
    # "" at a host's root, "/repo/reports" when the site lives in a subdirectory.
    base_path = urllib.parse.urlsplit(base_url).path.rstrip("/")
    index = templates.render("index.html", rows=rows, base_path=base_path)
    page("index.html", None, index)
    page("assay/index.html", None, index)  # the old site served the index here too

    for a in assays:
        page(f"assay/{a.id}/index.html", a.title,
             templates.render("assay.html", base_url=base_url, title=a.title,
                              file_stem=a.file_stem, notes=a.notes))

    pages = []
    for path in sorted((src / "pages").rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        match = PAGE_TITLE.match(text)
        if not match:
            raise BuildError(f"{path}: the first line must be <!-- title: Page Title -->")
        rel = path.relative_to(src / "pages").with_suffix("").as_posix()
        pages.append(rel)
        page(f"{rel}/index.html", match.group(1),
             templates.render("page.html", title=match.group(1), body=text[match.end():]))

    write(out, "atom.xml", atom_feed(site, base_url, assays), generated)
    write(out, "sitemap.xml", sitemap(base_url, pages, assays), generated)

    tagged = add_analytics(out, site["analytics_id"]) if site.get("analytics_id") else 0
    check_links(out, base_url, generated)

    listed_files = {name for a in assays for name in a.files}
    unlisted = sorted(p.name for p in (src / "assays").iterdir() if p.is_file() and p.name not in listed_files)
    return {"assays": len(assays), "pages": len(pages), "tagged": tagged, "unlisted": unlisted,
            "files": sum(1 for p in out.rglob("*") if p.is_file())}


def build_www(src: Path, out: Path) -> int:
    if not (src / "index.html").is_file():
        raise BuildError(f"{src / 'index.html'} is missing")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    return sum(1 for p in out.rglob("*") if p.is_file())


AMOUNT = re.compile(r"\$\s*(\d[\d,]*\.?\d*)")
LEADING_NUMBER = re.compile(r"\s*(\d[\d,]*\.?\d*)")


def sort_number(text: str):
    """The number a value sorts by, or None if it has none.

    A price anywhere in the value, else the number the value starts with:
    "$1,095 (not incl. tariffs)" is 1095, "Complementary ($1,350)" is 1350,
    "0.6mW (0.4%)" is 0.6, "N/A" has none.
    """
    match = AMOUNT.search(text) or LEADING_NUMBER.match(text)
    return float(match.group(1).replace(",", "")) if match else None


def load_layout(path: Path) -> list[dict]:
    """reports-v2/facts.json: which of a report's facts the page shows, in order."""
    raw = read_json(path)
    if not isinstance(raw, list) or not raw:
        raise BuildError(f"{path}: expected a list of groups")
    for n, group in enumerate(raw, 1):
        where = f"{path}, group {n}"
        if not isinstance(group, dict) or not isinstance(group.get("group"), str):
            raise BuildError(f'{where}: needs "group", the heading of a table in the reports')
        facts = group.get("facts")
        if not isinstance(facts, list) or not all(isinstance(f, dict) and isinstance(f.get("fact"), str) for f in facts):
            raise BuildError(f'{where}: "facts" must be a list of {{"fact": "the label as the reports print it"}}')
    return raw


def check_page_links(page: Path, out: Path, reports_url: str, reports_out: Path | None):
    """Every file the page uses must be beside it, and every link into the
    reports site must lead somewhere, when that site was built alongside."""
    broken = []
    for raw in LINK.findall(page.read_text(encoding="utf-8")):
        href = html.unescape(raw)
        if href.startswith(reports_url + "/"):
            if reports_out is None:
                continue
            root, path = reports_out, href[len(reports_url) + 1:]
        elif re.match(r"[a-z][a-z0-9+.-]*:|//|#", href):
            continue  # another site, or a place on this page
        else:
            root, path = out, href
        path = urllib.parse.unquote(re.split(r"[?#]", path)[0])
        candidates = [path + "index.html"] if path.endswith("/") or not path else [path, path + "/index.html"]
        if not any((root / c).is_file() for c in candidates):
            broken.append(f"  {href}")
    if broken:
        raise BuildError(f"{page.name} links to pages or files that are not in the built site:\n" + "\n".join(broken))


def build_reports_v2(src: Path, reports: Path, out: Path, reports_url: str | None = None,
                     reports_out: Path | None = None) -> dict:
    """One page: every listed report's headline values, side by side.

    The values are read out of the report files as they stand; facts.json
    only chooses which to show and which become columns of the table.
    Links lead to the reports site at `reports_url`. If that site has just
    been built into `reports_out`, the links are checked against it.
    """
    site = read_json(reports / "site.json")
    reports_url = (reports_url or site["base_url"]).rstrip("/")
    layout = load_layout(src / "facts.json")
    templates = Templates(src / "templates", escape=html.escape)
    assays = load_assays(reports, site["default_notes"])
    assays.sort(key=lambda a: a.id, reverse=True)
    assays.sort(key=lambda a: a.date, reverse=True)  # newest first, as on the reports index

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    copy_tree(src / "static", out)
    if (out / "index.html").exists():
        raise BuildError(f"{src / 'static' / 'index.html'} would be replaced by the generated page")

    notes = []  # worth a line in the build's output
    lamps = []  # (assay, the values in its report, its picture)
    for assay in assays:
        try:
            report = report_data.read_report(reports / "assays" / f"{assay.file_stem}.html")
        except report_data.ReportError as err:
            report = report_data.Report()
            notes.append(f"{assay.title}: {err}, so no values are shown for it")
        picture = f"images/{assay.id}--{assay.revision}.jpg"
        if (src / picture).is_file():
            (out / "images").mkdir(exist_ok=True)
            shutil.copyfile(src / picture, out / picture)
        else:
            if report.has_image:
                notes.append(f"{assay.title} ({assay.revision}) has no picture; run scripts/make_thumbnails.py")
            picture = None
        lamps.append((assay, report, picture))

    # The table: one column for each fact marked "compare".
    columns = [(group, fact) for group in layout for fact in group["facts"] if fact.get("compare")]
    column_headers, labels = [], {}
    cells = [[] for _ in lamps]
    for col, (group, fact) in enumerate(columns, 1):
        facts = [report.find(group["group"], fact["fact"]) for _, report, _ in lamps]
        numbers = [sort_number(f.value.plain) if f else None for f in facts]
        numeric = any(n is not None for n in numbers)
        largest = max((n for n in numbers if n is not None), default=0)
        # A bar needs every value to be a plain measurement: "161.9mW", not "$1,095" or "N/A".
        bars = largest > 0 and all(f.value.plain[:1].isdigit() for f in facts if f)
        kind = ("num" if bars else "text") + ("" if col > 1 and columns[col - 2][0] is group else " start")
        labels[id(fact)] = next((f.label.html for f in facts if f), html.escape(fact["fact"]))
        column_headers.append(templates.render(
            "column_header.html", kind=kind, sort="number" if numeric else "text", col=str(col),
            label=labels[id(fact)]))
        for row, f, n in zip(cells, facts, numbers):
            row.append(templates.render(
                "cell.html", kind=kind + (" bar" if bars and f else ""),
                sort=("" if f is None else f.value.plain if not numeric else "" if n is None else repr(n)),
                share=f"{n / largest:.3f}" if bars and f else "0",
                value=f.value.html if f else ""))

    group_headers, key = [], []
    for group in layout:
        compared = [fact for g, fact in columns if g is group]
        if not compared:
            continue
        group_headers.append(templates.render("group_header.html", span=str(len(compared)), heading=group["group"]))
        if group.get("note"):
            key.append(templates.render("note.html", label=html.escape(group["group"]), note=group["note"]))
        key.extend(templates.render("note.html", label=labels[id(fact)], note=fact["note"])
                   for fact in compared if fact.get("note"))

    def link(assay, suffix):
        return f"{reports_url}/static/assay/{urllib.parse.quote(assay.file_stem)}{suffix}"

    rows, sheets, blanks = [], [], []
    for (assay, report, picture), row in zip(lamps, cells):
        rows.append(templates.render(
            "row.html", id=assay.id, title=assay.title, cells="".join(row).rstrip("\n"),
            thumb=templates.render("image.html", src=picture, alt="").strip() if picture else "",
            date=assay.date.isoformat(), date_text=f"{assay.date:%B} {assay.date.day}, {assay.date.year}",
            report_url=link(assay, ".html")))

        # The sheet: every fact in facts.json that this report has, under the report's own headings.
        groups, blank = [], 0
        for group in layout:
            in_report = report.group(group["group"])
            facts = [in_report.find(fact["fact"]) if in_report else None for fact in group["facts"]]
            blank += facts.count(None)
            shown = "".join(templates.render("fact.html", label=f.label.html, value=f.value.html) for f in facts if f)
            note = in_report.note.html if in_report and in_report.note else ""
            if shown or note:
                groups.append(templates.render("group.html", heading=group["group"], note=note, facts=shown))
        if blank:
            blanks.append(f"{assay.title} ({blank})")
        sheets.append(templates.render(
            "lamp.html", id=assay.id, title=assay.title,
            subtitle=report.subtitle.html if report.subtitle else "",
            revision_line=report.revision_line.html if report.revision_line else "",
            image=templates.render("image.html", src=picture, alt=assay.title).strip() if picture else "",
            groups="".join(groups).rstrip("\n"), simulate=urllib.parse.quote(assay.title),
            report_url=link(assay, ".html"), ies_url=link(assay, ".ies"), spectrum_url=link(assay, "-spectrum.csv")))
    if blanks:
        notes.append("left blank where a report does not give a value: " + ", ".join(blanks))

    page = out / "index.html"
    page.write_bytes(templates.render(
        "page.html", title=site["title"], reports_url=reports_url, publication_col=str(len(columns) + 1),
        group_headers="".join(group_headers).rstrip("\n"), column_headers="".join(column_headers).rstrip("\n"),
        rows="".join(rows).rstrip("\n"), notes="".join(key).rstrip("\n"),
        lamps="".join(sheets).rstrip("\n")).encode("utf-8"))
    tagged = add_analytics(out, site["analytics_id"]) if site.get("analytics_id") else 0
    check_page_links(page, out, reports_url, reports_out)
    return {"lamps": len(lamps), "tagged": tagged, "notes": notes, "reports_url": reports_url,
            "files": sum(1 for p in out.rglob("*") if p.is_file())}


def build_pages(www: Path, reports: Path, out: Path, base_url: str, reports_v2: Path | None = None) -> dict:
    """Everything as one site, for a host that gives a repository a single site.

    The main site sits at the root, the reports under /reports/ and, if
    `reports_v2` is given, that page under /reports-v2/. `base_url` is where
    the root will be served, for example https://example.github.io/repo or
    https://www.osluv.org.
    """
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise BuildError(f"--pages needs a full URL such as https://example.github.io/repo, got {base_url!r}")
    base_url = base_url.rstrip("/")
    for name in ("reports", "reports-v2"):
        if (www / name).exists():
            raise BuildError(f"{www / name} would collide with /{name}/ in the combined layout")
    files = build_www(www, out)
    info = build_reports(reports, out / "reports", f"{base_url}/reports")
    if reports_v2 is not None:
        info["v2"] = build_reports_v2(reports_v2, reports, out / "reports-v2", f"{base_url}/reports", out / "reports")
        files += info["v2"]["files"]

    # The main site's 404 page sends visitors to "/". When the site lives in
    # a subdirectory (example.github.io/repo/), home is that subdirectory.
    home = parts.path.rstrip("/") + "/"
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
    ap = argparse.ArgumentParser(description="Build the OSLUV websites into dist/.")
    ap.add_argument("--out", type=Path, default=ROOT / "dist", help="output directory (default: dist)")
    ap.add_argument("--base-url", help="override the reports site's base URL, e.g. for a local preview")
    ap.add_argument("--only", choices=("www", "reports", "reports-v2"), help="build just one of the sites")
    ap.add_argument("--pages", metavar="URL",
                    help="build one combined site into <out>/pages: the main site at URL, reports at URL/reports, "
                         "reports-v2 at URL/reports-v2")
    args = ap.parse_args(argv)
    if args.pages and (args.only or args.base_url):
        ap.error("--pages cannot be combined with --only or --base-url")
    try:
        if args.pages:
            info = build_pages(ROOT / "www", ROOT / "reports", args.out / "pages", args.pages, ROOT / "reports-v2")
            print(f"pages:   {info['files']} files -> {args.out / 'pages'} "
                  f"(main site at {args.pages.rstrip('/')}/, {info['assays']} reports at {args.pages.rstrip('/')}/reports/, "
                  f"reports-v2 at {args.pages.rstrip('/')}/reports-v2/)")
            for note in info["v2"]["notes"]:
                print(f"  note: reports-v2: {note}")
            return 0
        if args.only in (None, "www"):
            count = build_www(ROOT / "www", args.out / "www")
            print(f"www:     {count} files -> {args.out / 'www'}")
        if args.only in (None, "reports"):
            info = build_reports(ROOT / "reports", args.out / "reports", args.base_url)
            print(f"reports: {info['files']} files -> {args.out / 'reports'} "
                  f"({info['assays']} reports, {info['pages']} pages, analytics tag added to {info['tagged']} pages)")
            for name in info["unlisted"]:
                print(f"  note: {name} is in reports/assays/ but not in assays.json; published, not linked")
        if args.only in (None, "reports-v2"):
            info = build_reports_v2(ROOT / "reports-v2", ROOT / "reports", args.out / "reports-v2", args.base_url,
                                    args.out / "reports" if args.only is None else None)
            print(f"reports-v2: {info['files']} files -> {args.out / 'reports-v2'} "
                  f"({info['lamps']} luminaires, linking to {info['reports_url']}/)")
            for note in info["notes"]:
                print(f"  note: {note}")
    except BuildError as err:
        print(f"build failed: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
