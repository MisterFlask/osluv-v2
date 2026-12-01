"""Read the headline values out of a published report file.

The reports in reports/assays/ are self-contained pages made by the report
generator, which is not in this repository. This module finds the few
tables a reader looks at first and returns their rows, wording untouched:

    Considered Article           manufacturer, model, price, how it was acquired
    Power & Pattern              total output, peak irradiance
    Safety                       power above 240nm, eye-weighted values
    Exposure Limits              the distance in the highlighted row of each standard's table
    Electrical Characteristics   supply, draw, efficiency

Nothing is computed and nothing is rephrased. A label or value is the
report's own text, cleaned only of the markup around it. What is commented
out in a report stays out.

    report = read_report(path)
    report.find("Safety", "Power above 240nm").value.plain    # "0.6mW (0.4%)"

Standard library only; Python 3.8 or newer.
"""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path

QUICK_FACTS = "<b>Quick Facts</b>"
REFERENCE_IMAGE = "<i>Reference Image</i>"
EXPOSURE_LIMITS = "Exposure Limits"
ELECTRICAL = "Electrical Characteristics"

SECTION = re.compile(r'id="s-\d+-([a-z0-9-]+)"')
SCRIPT = re.compile(r"<script\b.*?</script>", re.S)
COMMENT = re.compile(r"<!--.*?-->", re.S)
TABLE = re.compile(r"<table\b.*?</table>", re.S)
ROW = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.S)
CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.S)
HEADING_THEN_TABLE = re.compile(r"<h3>(.*?)</h3>\s*(<table\b.*?</table>)", re.S)
TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*>")
MATH = re.compile(r"\\\((.*?)\\\)")
IMAGE = re.compile(r'<img\s+src="data:(image/[a-z+]+);base64,([A-Za-z0-9+/=]+)"[^>]*>\s*(?:<br\s*/?>\s*)?$')
COVER = re.compile(r'<h1 class="nomargin"[^>]*>(.*?)</h1>\s*(?:<h2 class="nomargin">(.*?)</h2>)?', re.S)
REVISION_LINE = re.compile(r'<h4 class="nomargin">(Rev [^<]*)</h4>')
POWER_SUPPLY = re.compile(r"(Test power supply):\s*(.*?)\.?\s*</div>", re.S)
KEPT_TAGS = ("sub", "sup")


class ReportError(Exception):
    """The file does not look like a report; the message says what was not found."""


class Text:
    """A label or value from a report.

    `html` is ready to put in a page: escaped, with subscripts and
    superscripts kept. `plain` is the same without markup, a subscript
    written as `_x` and a superscript as `^x`, for looking a fact up by name.
    """

    def __init__(self, fragment: str):
        fragment = MATH.sub(lambda m: _math(m.group(1)), fragment)
        shown, plain, at = [], [], 0
        for tag in TAG.finditer(fragment):
            text = html.unescape(fragment[at:tag.start()])
            shown.append(html.escape(text, quote=False))
            plain.append(text)
            at = tag.end()
            closing, name = tag.group(1), tag.group(2).lower()
            if name in KEPT_TAGS:
                shown.append(f"<{closing}{name}>")
                if not closing:
                    plain.append("_" if name == "sub" else "^")
            elif name == "br":
                shown.append(" ")
                plain.append(" ")
        text = html.unescape(fragment[at:])
        shown.append(html.escape(text, quote=False))
        plain.append(text)
        self.html = " ".join("".join(shown).split())
        self.plain = " ".join("".join(plain).split())

    def __bool__(self):
        return bool(self.plain)

    def __repr__(self):
        return f"Text({self.plain!r})"


def _math(tex: str) -> str:
    r"""The little TeX the reports use in labels: \(w_s / S(222\mathrm{nm})\)."""
    out = re.sub(r"\\mathrm\{([^{}]*)\}", r"\1", tex)
    out = re.sub(r"_\{([^{}]*)\}|_(\w)", lambda m: f"<sub>{m.group(1) or m.group(2)}</sub>", out)
    out = re.sub(r"\^\{([^{}]*)\}|\^(\w)", lambda m: f"<sup>{m.group(1) or m.group(2)}</sup>", out)
    return tex if "\\" in out else out  # anything else is left as written


class Fact:
    def __init__(self, label: Text, value: Text):
        self.label = label
        self.value = value

    def __repr__(self):
        return f"Fact({self.label.plain!r}, {self.value.plain!r})"


class Group:
    """One table of a report: its heading, an optional note under it, its rows."""

    def __init__(self, name: Text, note: Text | None = None):
        self.name = name
        self.note = note
        self.facts: list[Fact] = []

    def find(self, label: str) -> Fact | None:
        """The fact with this label, or the only one whose label starts with it."""
        for fact in self.facts:
            if fact.label.plain == label:
                return fact
        starting = [f for f in self.facts if f.label.plain.startswith(label)]
        return starting[0] if len(starting) == 1 else None


class Report:
    def __init__(self):
        self.title: Text | None = None
        self.subtitle: Text | None = None       # the test configuration, when the cover gives one
        self.revision_line: Text | None = None  # "Rev R03 — May 24, 2024"
        self.groups: list[Group] = []
        self.has_image = False

    def group(self, name: str) -> Group | None:
        for group in self.groups:
            if group.name.plain == name:
                return group
        return None

    def find(self, group: str, label: str) -> Fact | None:
        found = self.group(group)
        return found.find(label) if found else None


def _visible(fragment: str) -> str:
    return COMMENT.sub("", SCRIPT.sub("", fragment))


def _rows(table: str):
    for attrs, inner in ROW.findall(table):
        yield attrs, [Text(cell) for cell in CELL.findall(inner)]


def _sections(source: str) -> dict:
    """Each numbered section's visible markup, by the name in its link: "exposure-limits"."""
    marks = [(m.start(), m.group(1)) for m in SECTION.finditer(source)]
    ends = [at for at, _ in marks[1:]] + [len(source)]
    return {name: _visible(source[at:end]) for (at, name), end in zip(marks, ends)}


def _quick_facts(source: str, report: Report):
    start = source.find(QUICK_FACTS)
    if start == -1:
        raise ReportError("its report has no Quick Facts box")
    end = source.find(REFERENCE_IMAGE, start)
    region = source[start:end if end != -1 else start + 20000].rstrip()
    # The reference image, if the report has one, sits just before its caption.
    image = IMAGE.search(region) if end != -1 else None
    report.has_image = image is not None
    if image:
        region = region[:image.start()]
    for table in TABLE.findall(_visible(region)):
        group = None
        for _, cells in _rows(table):
            if len(cells) == 1 and group is None:
                group = Group(cells[0])
                report.groups.append(group)
            elif len(cells) == 1 and not group.facts and group.note is None:
                group.note = cells[0]
            elif len(cells) == 2 and group is not None:
                group.facts.append(Fact(cells[0], cells[1]))


def _exposure_limits(section: str, report: Report):
    """One fact per standard: the distance in the highlighted row of its table."""
    group = Group(Text(EXPOSURE_LIMITS))
    for standard, table in HEADING_THEN_TABLE.findall(section):
        for attrs, cells in _rows(table):
            if "font-weight: bold" in attrs and cells:
                group.facts.append(Fact(Text(standard), cells[0]))
                break
    if group.facts:
        report.groups.append(group)


def _electrical(section: str, report: Report):
    """The measurements table, led by the supply the lamp was tested on.

    A report without measurements says why in a sentence instead ("Power
    not assessed or report not available at this time."); that sentence
    becomes the group's note.
    """
    group = Group(Text(ELECTRICAL))
    body = section.partition("</h2>")[2]
    supply = POWER_SUPPLY.search(body)
    if supply:
        group.facts.append(Fact(Text(supply.group(1)), Text(supply.group(2))))
    for table in TABLE.findall(body)[:1]:
        for _, cells in _rows(table):
            if len(cells) == 2:
                group.facts.append(Fact(cells[0], cells[1]))
    if not group.facts:
        group.note = Text(body.partition("<")[0]) or None
    if group.facts or group.note:
        report.groups.append(group)


def read_report(path: Path) -> Report:
    source = Path(path).read_text(encoding="utf-8", errors="replace")
    report = Report()
    cover = COVER.search(source)
    if cover:
        report.title = Text(cover.group(1))
        report.subtitle = Text(cover.group(2)) if cover.group(2) else None
    revision = REVISION_LINE.search(source)
    if revision:
        report.revision_line = Text(revision.group(1))
    _quick_facts(source, report)
    sections = _sections(source)
    if "exposure-limits" in sections:
        _exposure_limits(sections["exposure-limits"], report)
    if "electrical-characteristics" in sections:
        _electrical(sections["electrical-characteristics"], report)
    return report


def reference_image(path: Path):
    """The report's reference image as (mime type, bytes), or None if it has none."""
    source = Path(path).read_text(encoding="utf-8", errors="replace")
    start = source.find(QUICK_FACTS)
    end = source.find(REFERENCE_IMAGE, start)
    if start == -1 or end == -1:
        return None
    found = IMAGE.search(source[start:end].rstrip())
    if not found:
        return None
    return found.group(1), base64.b64decode(found.group(2))
