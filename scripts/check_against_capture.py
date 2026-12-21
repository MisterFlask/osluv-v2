#!/usr/bin/env python3
"""Check that a built site serves the same bytes the old server did.

    python3 build.py
    python3 scripts/check_against_capture.py dist/reports migration/reports.osluv.org/manifest.json

The manifest comes from scripts/mirror_site.py and records the sha256 of
every URL the old server answered. For each of those, this finds the file
the new site would serve at the same path and compares.

The index, the lamp and about pages and the stylesheet were redesigned
after the copy, so they can no longer match. For those this checks only
that the address is still served; the report files, feeds and everything
else are still compared byte for byte.

This is a migration tool. Before switching DNS, capture the old site again
(mirror_site.py --revalidate is cheap for the server) and run this, so
nothing published in the meantime is lost. Once the old server is retired
the manifest is history and this check has no further use.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from pathlib import Path

# Deliberate differences from the old site. Each is undone before comparing
# (every "new" text put back to the "old" one), so anything else that
# differs is reported.
INTENDED = [
    {
        "why": "the script the reports loaded from polyfill.io is taken out",
        "undo": [
            (b"<!-- polyfill.io script removed -->",
             b'<script src="https://polyfill.io/v3/polyfill.min.js?features=es6"></script>'),
        ],
    },
    {
        "why": "the logo is now served by the site itself instead of hotlinked from a Squarespace CDN",
        "undo": [
            (b'<img src="https:&#x2F;&#x2F;reports.osluv.org/logo.png" class="logo"/>',
             b'<img src="https://images.squarespace-cdn.com/content/v1/648375dfaae7d615a6c34dbd/'
             b'fdff095d-cce4-4c73-9c79-85f71b7d2f59/Primary+Logo+Dark+Purple+Full+Color.png?format=1500w" class="logo"/>'),
        ],
    },
    {
        "why": 'the name is now written "Osluv", and "UVC" has no hyphen (feed and page titles)',
        "undo": [
            (b"Osluv Reports", b"OSLUV Reports"),
            (b"Osluv UVC Lamp Reports", b"OSLUV UV-C Lamp Reports"),
            (b"<title>Osluv Assay</title>", b"<title>OSLUV Assay</title>"),
        ],
    },
    {
        "why": "the makers are named as they are now (report files' Manufacturer line; the old feed's Visium title)",
        "undo": [
            (b'<td class="acq-a">Aerolamp</td>', b'<td class="acq-a">Apollo Airtech</td>'),
            (b'<td class="acq-a">Visium</td>', b'<td class="acq-a">Lit Thinking</td>'),
            (b'<td class="acq-a">Nukit</td>', b'<td class="acq-a">Naomi Wu\'s Cyber Night-Market</td>'),
            (b'<td class="acq-q">Manufacturer</td>\n\t\t\t\t\t\t\t\t\t\t<td class="acq-a">Beacon</td>',
             b'<td class="acq-q">Manufacturer</td>\n\t\t\t\t\t\t\t\t\t\t<td class="acq-a">X</td>'),
            (b"<title>Visium 1</title>\n                <pubDate>",
             b"<title>Lit Thinking Visium 1</title>\n                <pubDate>"),
        ],
    },
]
# Redesigned after the copy: the pages built from reports/templates/, and the
# stylesheet. Only their presence is checked. The frozen pages in
# reports/legacy/ share the /assay/<id>/ shape but still match the capture,
# so they never get this far.
REDESIGNED = re.compile(r"/(|main\.css|assay/|assay/[0-9a-f-]{36}/|about/[^/]+/)")
# Files the new site adds on purpose.
ADDED = {
    "logo.png": "local copy of the logo, for the frozen pages in reports/legacy/",
    "logo.svg": "the logo the redesigned pages use",
    "favicon.png": "browser tab icon",
    "sort.js": "lets a visitor sort the index's comparison of reports by any column",
    "fonts/schibsted-grotesk-english.woff2": "heading typeface of the redesigned pages",
    "fonts/NOTICE.txt": "the typeface's licence notice",
}


def file_for(site: Path, url: str) -> Path:
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    if path.endswith("/"):
        path += "index.html"
    return site / path.lstrip("/")


def first_difference(a: bytes, b: bytes) -> str:
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    lo = max(0, n - 60)
    return (f"first difference at byte {n} (built {len(a)} bytes, captured {len(b)} bytes)\n"
            f"      built:    {a[lo:n + 60]!r}\n      captured: {b[lo:n + 60]!r}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("site", type=Path, help="built site directory, e.g. dist/reports")
    ap.add_argument("manifest", type=Path, help="manifest.json written by mirror_site.py")
    ap.add_argument("--capture", type=Path,
                    help="the capture's files/ directory, to show where a page differs")
    args = ap.parse_args(argv)

    entries = json.loads(args.manifest.read_text(encoding="utf-8"))["entries"]
    live = [e for e in entries if e.get("status") == 200]
    identical, adjusted, redesigned, problems, served = 0, 0, 0, [], set()

    for entry in live:
        built = file_for(args.site, entry["url"])
        served.add(built.resolve())
        if not built.is_file():
            problems.append(f"MISSING  {entry['url']}\n      the old site serves this; the build has no {built}")
            continue
        data = built.read_bytes()
        if hashlib.sha256(data).hexdigest() == entry["sha256"]:
            identical += 1
            continue
        restored = data
        for change in INTENDED:
            for new, old in change["undo"]:
                restored = restored.replace(new, old)
        if hashlib.sha256(restored).hexdigest() == entry["sha256"]:
            adjusted += 1
            continue
        if REDESIGNED.fullmatch(urllib.parse.urlsplit(entry["url"]).path):
            redesigned += 1
            continue
        detail = f"built {len(data)} bytes, captured {entry['bytes']} bytes"
        if args.capture:
            original = args.capture / entry["path"].split("/", 1)[1]
            if original.is_file():
                detail = first_difference(restored, original.read_bytes())
        problems.append(f"DIFFERS  {entry['url']}\n      {detail}")

    extra = []
    for path in sorted(args.site.rglob("*")):
        if path.is_file() and path.resolve() not in served:
            rel = path.relative_to(args.site).as_posix()
            if rel in ADDED:
                print(f"added on purpose: /{rel} ({ADDED[rel]})")
            elif rel.startswith("lamps/"):
                print(f"added on purpose: /{rel} (photo for the lamp's page)")
            else:
                extra.append(rel)

    dead = [e for e in entries if e.get("status") == 404 and not e.get("probe")]
    print(f"{len(live)} URLs the old site serves")
    print(f"  {identical} identical byte for byte")
    print(f"  {adjusted} identical apart from an intended change:")
    for change in INTENDED:
        print(f"      - {change['why']}")
    print(f"  {redesigned} redesigned since the copy, checked for presence only")
    for rel in extra:
        print(f"note: /{rel} is in the build but was not on the old site")
    if dead:
        print(f"note: the old site itself has {len(dead)} dead links (404 there too):")
        for e in dead:
            print(f"      {urllib.parse.unquote(e['url'])}")
    if problems:
        print(f"\n{len(problems)} problems:")
        for line in problems:
            print("  " + line)
        return 1
    print("\nThe build serves everything the old site does.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
