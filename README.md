# osluv-v2

Source for the two Osluv websites:

| Site | Source | What it is |
| --- | --- | --- |
| `www.osluv.org` | [`www/`](www/) | Two static pages: the home page and `schools/`, a draft list of schools that use far-UVC, each linked to its source. Nothing links to `schools/` yet. Plain HTML and CSS, no JavaScript. The build copies them as they are, apart from filling in the home page's chart of lamps from the reports and adding a fingerprint to the stylesheet's address so browsers never pair a new page with a cached old stylesheet. |
| `reports.osluv.org` | [`reports/`](reports/) | Lamp assay reports. Pages are generated from a list of reports and a few templates. |

`illuminate.osluv.org` is a separate application with its own repository and is not part of this one.

## House style

- The name is written **Osluv**, not OSLUV. Addresses that contain it (`github.com/OSLUV`, `x.com/TheOSLUVProject`) stay as they are.
- **open-source**, with a hyphen.
- **far-UVC** (Far-UVC to start a sentence or heading) and **UVC**, never UV-C.
- American spelling: meter, center, color.
- Text is black and links are blue. No grey, off-black or translucent text.
- Font sizes are in `rem` or `em`, never pixels, so the pages follow the reader's own font size.

`tests/test_house_style.py` checks these. The report files in `reports/assays/` come from the report generator and are published as it wrote them (less one unsafe script, see below), so they keep their own wording and styling.

### Pictures on the home page

- `www/img/hardware.webp` is a render of the published design files: the housing in [OpenLuminaire-Hardware](https://github.com/OSLUV/OpenLuminaire-Hardware) (`v4/mechanical/printable_files/housing.step`) and the board in [OpenExcimer-Hardware](https://github.com/OSLUV/OpenExcimer-Hardware) (`output/OSLUV.step`). The housing file has no emitter, so the violet window was added. A photo of a real lamp would be better.
- `www/img/illuminate.webp` is a screenshot of the example that Illuminate offers when it opens.

## Build

```bash
python3 build.py
```

This writes `dist/www` and `dist/reports`, one directory per site. It needs Python 3.8 or newer and nothing else.

To look at the result locally:

```bash
python3 -m http.server 8000 --directory dist/www
```

The reports pages link to each other with full `https://reports.osluv.org/...` addresses, so for a local preview build them with a local address first:

```bash
python3 build.py --only reports --base-url http://localhost:8001
```

```bash
python3 -m http.server 8001 --directory dist/reports
```

Run `python3 build.py` again without `--base-url` before publishing.

Tests:

```bash
python3 -m unittest discover -s tests
```

## GitHub Pages

Every push to `main` publishes the result with [`.github/workflows/pages.yml`](.github/workflows/pages.yml). GitHub Pages gives a repository one site, so the two are published together: the main site at the root and the reports under `/reports/`.

| | Address |
| --- | --- |
| Main site | https://misterflask.github.io/osluv-v2/ |
| Reports | https://misterflask.github.io/osluv-v2/reports/ |

The workflow asks GitHub where the site is served and builds for that address, so if a custom domain is set in the repository's Pages settings the links follow it without any change here. The same build can be made by hand:

```bash
python3 build.py --pages https://misterflask.github.io/osluv-v2
```

That writes `dist/pages`. To confirm the published site serves exactly that, file by file:

```bash
python3 scripts/check_deployment.py dist/pages https://misterflask.github.io/osluv-v2
```

The two sites link to each other by their own addresses: the main page's "Compare far-UVC lamps" card goes to `reports.osluv.org`, and "Back to main site" on the reports goes to `www.osluv.org`. In the combined build both links are pointed at the copies published together, so a visitor stays on the one site.

A Pages site can answer for one custom domain only, so this layout cannot by itself serve both `www.osluv.org` and `reports.osluv.org`; the separate `dist/www` and `dist/reports` builds are for hosting them under their own names.

## Publishing a report

1. Put the three files from the report generator in `reports/assays/`. They must be named
   `<name>--<id>--R<nn>.html`, `<name>--<id>--R<nn>.ies` and `<name>--<id>--R<nn>-spectrum.csv`,
   where `<name>` is the lamp's title in lower case.
2. Add the lamp to `reports/assays.json`:

   ```json
   {"id": "27c4ca60-0da7-4669-8cc7-36746a06fb62", "title": "Aerolamp DevKit", "date": "2025-06-11", "revision": 0}
   ```

   `revision` is the number after `R`. Optional keys:

   - `store`: the address of the page where the lamp can be bought, shown on the index as "Store page".
     Write `"store": false` for a lamp that is no longer sold, and the index says "Not currently sold".
     Left out, the index says nothing either way, so add one or the other once it is known.
   - `caveats`: a list of plain sentences saying what in the report affects comparing this lamp with others
     (a modified lamp, missing burn-in data). Shown on the lamp's page and under the comparison on the index.
   - `notes`: HTML shown at the top of the lamp's page. Without it the feed says "No report metadata currently available."
   - `file_stem`: if the files are not named after the title.
3. Optionally add a photo of the lamp as `reports/static/lamps/<id>.jpg`, about 880 pixels on its longer side. The present
   ones are the reports' own reference images. A lamp without one (the Beacon) has a page without a photo.
4. Run `python3 build.py`.

For a new revision of an existing report, add the new files, raise `revision`, and delete the old revision's files if they should stop being available.

The build refuses to finish if a listed report is missing a file, and names the file. The index, the lamp's page, the Atom feed and the sitemap all come from `assays.json`; nothing else needs editing. So does the chart of lamps on the home page, which `lamp_rows` in `build.py` writes.

### The comparison on the index

The index shows the reports side by side, one row per lamp. The columns are the lamp, where to buy it, when the report was published, and three figures a buyer can act on. Others, such as peak irradiance and the eye limit ratio, are left to the reports because a buyer can do nothing with them. A visitor can sort by the lamp, the date and each figure.

The figures are not typed in anywhere. The build reads them out of each report's `.html` file, so the index cannot disagree with the report it links to:

| Column | In the report |
| --- | --- |
| Total UVC optical power | Quick Facts: "Total UVC Optical Power" |
| 8-hour safe distance | Exposure Limits, "IES/ANSI Eye" table: the distance in the highlighted row, where 8 hours uses 100% of the limit |
| Power above 240 nm | Quick Facts: the percentage beside "Power above 240nm" |

A lamp's own page shows the same figures, plus the distance for skin and the electricity used where its report has them (`DETAILS` in `build.py`). Distances in feet are rounded up, so they are never closer than the report says.

The line under a lamp's name saying how it was set up for the test is the bracketed line on the report's cover. The index does not name a lamp's maker: the names in the reports are those of the time of the test and several have since changed. The date is the one in `assays.json`, and the store page is the one given there.

If a report does not contain one of these figures the build stops and names the report and the figure, rather than publish a gap nobody chose. The columns are the `COLUMNS` list near the top of `build.py`, and `FACTS` beneath it says where each figure is looked for; adding, removing or reordering a column is a change to those two and nothing else. A figure that some reports will never have goes in `OPTIONAL_FACTS`, and shows as a dash where it is missing.

## Layout of `reports/`

| Path | Purpose |
| --- | --- |
| `site.json` | Base URL, site title, Google Analytics id, and the main site's address for the "Back to main site" link. |
| `assays.json` | The published reports. |
| `assays/` | Report files exactly as the generator produced them. Published under `/static/assay/`. |
| `pages/` | Extra pages. `pages/about/process.html` becomes `/about/process/`. The first line gives the title: `<!-- title: About our Process -->`. |
| `templates/` | Page templates. `{{ name }}` inserts a value, `{{ name \| safe }}` inserts HTML without escaping. |
| `static/` | Files published at the site root unchanged (stylesheet, logo, heading font, robots.txt, 404 page). `logo.png` is only for the pages in `legacy/`; the others use `logo.svg`. `sort.js` sorts the index's comparison; without it the page is the same table in published order. |
| `legacy/` | Files the previous server still answered for although its own index no longer mentioned them. See below. |

The analytics tag is added to every HTML file during the build, including the report files. The previous server did this in nginx while serving; doing it in the build keeps the files in `assays/` untouched and works on any host.

## What a host needs to do

- Serve `index.html` for a directory, and redirect `/about/process` to `/about/process/`.
- Accept large files: the reports are 17 to 33 MB each and `dist/reports` is about 185 MB.
- Serve `404.html` for missing pages. On `www` that page sends the visitor to the home page, which is what the old site showed for any unknown address.
- Serve HTTPS from the first moment. `www.osluv.org` currently sends a Strict-Transport-Security header, so browsers that have visited will refuse plain HTTP.
- `osluv.org` currently redirects to `https://www.osluv.org/`; keep that.

If the existing nginx server is kept, remove its rule that inserts the analytics tag, or every page will carry the tag twice.

## History: how this was brought over

Both sites were live before this repository existed: `www` was published from Figma, and `reports` was a generated site on an nginx server. They were copied here on 2026-11-30.

- `scripts/mirror_site.py` copied `reports.osluv.org` file by file. It is slow on purpose (one request at a time, with a pause) and resumes without downloading again.
- `migration/reports.osluv.org/manifest.json` records every address that server answered for, with a checksum of what it sent.
- `scripts/check_against_capture.py` compares a build with that record.

```bash
python3 scripts/check_against_capture.py dist/reports migration/reports.osluv.org/manifest.json
```

At the time of the copy, the build served all 44 addresses the old server did: 30 byte for byte, and 14 differing only in that the logo is now served by the site itself rather than loaded from a Squarespace address.

The pages have been redesigned since, to look like the main site, and the index now compares the reports' headline figures. The index, the lamp and about pages and the stylesheet (13 addresses) therefore no longer match the old server, and the check only confirms they are still served. The report files, feeds, sitemap and the rest are still compared byte for byte, which is why links in the pages and the feed still read `&#x2F;` for `/`, as the old generator wrote them. The one allowance is the name: the feeds and the two pages in `legacy/` now say "Osluv" where the old server said "OSLUV", and the check knows to expect that.

If the old server is still running when the domains are switched, capture it again first so nothing published in the meantime is lost:

```bash
python3 scripts/mirror_site.py https://reports.osluv.org snapshot/reports.osluv.org
```

```bash
python3 scripts/check_against_capture.py dist/reports snapshot/reports.osluv.org/manifest.json
```

After the switch, `migration/`, `scripts/` and `reports/legacy/` are history and can be deleted when convenient.

### Things inherited from the old site

- **`reports/legacy/`** holds an old `rss.xml` and pages for two lamps (Ushio B1 and B1.5). The old server still answers for these, but its index, sitemap and feed do not mention them, and the report files those two pages link to are gone (they return 404 on the old server too). They are published as they are so that no address stops working. Deleting the folder removes them.
- **The report files load code from other sites**: Plotly from `cdn.plot.ly`, MathJax and Pure CSS from `cdn.jsdelivr.net`, normalize.css from `cdnjs.cloudflare.com`, and a script from `polyfill.io`. In 2024 `polyfill.io` changed owners and was reported to be serving malicious code. The build takes that script out of the published copies and leaves the files in `assays/` as they are; the reference is still best removed from the report generator, which is not in this repository.
