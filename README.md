# osluv-v2

Source for the two OSLUV websites, and a second version of the reports page:

| Site | Source | What it is |
| --- | --- | --- |
| `www.osluv.org` | [`www/`](www/) | One static page. Plain HTML and CSS, no build step, no JavaScript. |
| `reports.osluv.org` | [`reports/`](reports/) | Lamp assay reports. Pages are generated from a list of reports and a few templates. |
| reports-v2 | [`reports-v2/`](reports-v2/) | One page with the same reports' headline values side by side. See [The reports-v2 page](#the-reports-v2-page). |

`illuminate.osluv.org` is a separate application with its own repository and is not part of this one.

## Build

```bash
python3 build.py
```

This writes `dist/www`, `dist/reports` and `dist/reports-v2`, one directory each. It needs Python 3.8 or newer and nothing else.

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

reports-v2 links into the reports site, so to try it with working links build everything as one site and open http://localhost:8000/reports-v2/:

```bash
python3 build.py --pages http://localhost:8000
```

```bash
python3 -m http.server 8000 --directory dist/pages
```

Tests:

```bash
python3 -m unittest discover -s tests
```

## GitHub Pages

Every push to `main` publishes the result with [`.github/workflows/pages.yml`](.github/workflows/pages.yml). GitHub Pages gives a repository one site, so everything is published together: the main site at the root, the reports under `/reports/` and reports-v2 under `/reports-v2/`.

| | Address |
| --- | --- |
| Main site | https://misterflask.github.io/osluv-v2/ |
| Reports | https://misterflask.github.io/osluv-v2/reports/ |
| reports-v2 | https://misterflask.github.io/osluv-v2/reports-v2/ |

The workflow asks GitHub where the site is served and builds for that address, so if a custom domain is set in the repository's Pages settings the links follow it without any change here. The same build can be made by hand:

```bash
python3 build.py --pages https://misterflask.github.io/osluv-v2
```

That writes `dist/pages`. To confirm the published site serves exactly that, file by file:

```bash
python3 scripts/check_deployment.py dist/pages https://misterflask.github.io/osluv-v2
```

A Pages site can answer for one custom domain only, so this layout cannot by itself serve both `www.osluv.org` and `reports.osluv.org`; the separate `dist/www` and `dist/reports` builds are for hosting them under their own names.

## Publishing a report

1. Put the three files from the report generator in `reports/assays/`. They must be named
   `<name>--<id>--R<nn>.html`, `<name>--<id>--R<nn>.ies` and `<name>--<id>--R<nn>-spectrum.csv`,
   where `<name>` is the lamp's title in lower case.
2. Add the lamp to `reports/assays.json`:

   ```json
   {"id": "27c4ca60-0da7-4669-8cc7-36746a06fb62", "title": "Aerolamp DevKit", "date": "2025-06-11", "revision": 0}
   ```

   `revision` is the number after `R`. Optional keys: `notes` (HTML shown on the lamp's page in place of
   "No report metadata currently available.") and `file_stem` (if the files are not named after the title).
3. Run `python3 scripts/make_thumbnails.py` to make the lamp's picture for reports-v2, and commit the file it writes. This step needs Pillow (`pip install pillow`); if it is skipped the lamp is shown without a picture and the build says so.
4. Run `python3 build.py`.

For a new revision of an existing report, add the new files, raise `revision`, and delete the old revision's files if they should stop being available. Make the picture again (step 3); the old revision's picture in `reports-v2/images/` can be deleted.

The build refuses to finish if a listed report is missing a file, and names the file. The index, the lamp's page, the Atom feed, the sitemap and the reports-v2 page all come from `assays.json` and the report files; nothing else needs editing.

## The reports-v2 page

One page for someone choosing a lamp: a table with a row per luminaire to compare them, then a sheet per luminaire, each linking to its full report, IES file and spectrum on the reports site.

Every value and label on it is read out of the report files in `reports/assays/` during the build, by [`report_data.py`](report_data.py). Nothing is typed in a second time and nothing is calculated, so the page cannot disagree with a report. A new report or revision appears on it by itself.

| Path | Purpose |
| --- | --- |
| `reports-v2/facts.json` | Which facts the page shows, and in what order. |
| `reports-v2/templates/` | The page and its parts. Same `{{ name }}` placeholders as the reports templates. |
| `reports-v2/static/` | Stylesheet, the script that sorts the table, logo and font. Published unchanged. |
| `reports-v2/images/` | A small picture per report, `<id>--R<nn>.jpg`, made by `scripts/make_thumbnails.py` from the report's reference image. |

`facts.json` is a list of groups. A group is one table of a report, named by its heading; a fact is one row of it, named by its label as the report prints it (a subscript is written `_`, so `W_UV-C`):

```json
{
  "group": "Safety",
  "facts": [
    {"fact": "Power above 240nm", "compare": true, "note": "OSLUV considers the High-S(λ) region ..."},
    {"fact": "Equivalent 222nm Eye S(λ) Power"}
  ]
}
```

Every fact listed appears on each luminaire's sheet. `"compare": true` also makes it a column of the table. A `note`, on a fact or on a group, is printed under the table; the ones there now are sentences taken from the reports. To show another row of a report, add its label; to drop one, remove it.

Two groups do not come from a single table as printed. "Exposure Limits" has one fact per standard, whose value is the distance in the highlighted row of that standard's table. "Electrical Characteristics" starts with the "Test power supply" sentence, and if a report gives a sentence there instead of measurements, the sheet shows that sentence.

How the table treats a column follows from its values. A column sorts by number if its values have one: a price anywhere in the value (`Complementary ($1,350)` sorts as 1350), otherwise the number the value starts with. Values with no number sort last. A column gets bars, each value against the largest in the column, only if every value starts with a number.

If a report has no value for a fact the cell is left empty, and the build prints which luminaires have blanks. If a report file cannot be read at all the luminaire is still listed, with its links and no values, and the build says so; it does not stop, so a problem here never holds up the reports site.

The page uses relative addresses for its own files, so it works wherever its folder is put. Its links to the reports site use that site's base URL (`reports/site.json`, or `--base-url`, or `/reports` beside it in the GitHub Pages layout). Nothing links to the page yet; the main site and the reports index are unchanged.

## Layout of `reports/`

| Path | Purpose |
| --- | --- |
| `site.json` | Base URL, site title, Google Analytics id. |
| `assays.json` | The published reports. |
| `assays/` | Report files exactly as the generator produced them. Published under `/static/assay/`. |
| `pages/` | Extra pages. `pages/about/process.html` becomes `/about/process/`. The first line gives the title: `<!-- title: About our Process -->`. |
| `templates/` | Page templates. `{{ name }}` inserts a value, `{{ name \| safe }}` inserts HTML without escaping. |
| `static/` | Files published at the site root unchanged (stylesheet, logo, robots.txt, 404 page). |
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

At the time of the copy, the build served all 44 addresses the old server did: 30 byte for byte, and 14 differing only in that the logo is now served by the site itself rather than loaded from a Squarespace address. The templates reproduce the old pages exactly, oddities included (commented-out tags, `&#x2F;` in links), so that this comparison is possible. Once the old server is retired they can be tidied freely.

If the old server is still running when the domains are switched, capture it again first so nothing published in the meantime is lost:

```bash
python3 scripts/mirror_site.py https://reports.osluv.org snapshot/reports.osluv.org
```

```bash
python3 scripts/check_against_capture.py dist/reports snapshot/reports.osluv.org/manifest.json
```

After the switch, `migration/`, `scripts/mirror_site.py`, `scripts/check_against_capture.py` and `reports/legacy/` are history and can be deleted when convenient.

### Things inherited from the old site

- **`reports/legacy/`** holds an old `rss.xml` and pages for two lamps (Ushio B1 and B1.5). The old server still answers for these, but its index, sitemap and feed do not mention them, and the report files those two pages link to are gone (they return 404 on the old server too). They are published as they are so that no address stops working. Deleting the folder removes them.
- **The report files load code from other sites**: Plotly from `cdn.plot.ly`, MathJax and Pure CSS from `cdn.jsdelivr.net`, normalize.css from `cdnjs.cloudflare.com`, and a script from `polyfill.io`. In 2024 `polyfill.io` changed owners and was reported to be serving malicious code. The reference comes from the report generator, which is not in this repository, and is best removed there.
