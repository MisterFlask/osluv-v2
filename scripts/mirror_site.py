#!/usr/bin/env python3
"""Mirror a small static site byte for byte, gently, and write a manifest.

Written to bring reports.osluv.org under version control. The server it was
written for is reported to be fragile, so this is deliberately slow and
serial: one connection, a pause between requests, and no re-download of a
file it already has.

    python3 scripts/mirror_site.py https://reports.osluv.org snapshot/reports.osluv.org

Output, under the directory given:

    files/...        the mirror. On-disk path == percent-decoded URL path;
                     a URL ending in "/" is saved as ".../index.html".
                     Bytes are exactly what the server sent.
    manifest.json    one entry per URL requested: status, type, size, sha256,
                     validators, redirect target, and where it was found.
    external.json    every off-origin URL the pages reference, and whether
                     it could be fetched.
    external/...     off-origin subresources (images, CSS, fonts, scripts).
    errors/...       bodies of error responses (the 404 page and so on).

Running it again resumes: URLs already saved are not requested again unless
--revalidate is given, which sends conditional requests (cheap for the
server) and re-downloads only what changed.

Standard library only; needs Python 3.9+.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import Counter, deque
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

USER_AGENT = "site-mirror/1.0 (static site migration; serial and rate-limited)"

# Requested even if nothing links to them. The last two are Zola defaults.
WELL_KNOWN = [
    "/",
    "/robots.txt",
    "/sitemap.xml",
    "/atom.xml",
    "/rss.xml",
    "/favicon.ico",
    "/404.html",
    "/search_index.en.js",
    "/elasticlunr.min.js",
]

CHUNK = 1 << 20
URL_SAFE = "/~!$&'()*+,;=:@-._"
SKIP_SCHEMES = ("#", "data:", "mailto:", "tel:", "javascript:", "blob:", "about:")
SUBRESOURCE_KINDS = {"css", "script", "img", "media", "font", "asset", "css-url"}

CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s]*))\s*\)""", re.I)
CSS_IMPORT = re.compile(r"""@import\s+(?:"([^"]+)"|'([^']+)')""", re.I)
XML_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
XML_LINK = re.compile(r"<link>\s*([^<\s]+)\s*</link>", re.I)
XML_ATTR = re.compile(r"""<[^>]*?\b(?:href|src)\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.I)
BIG_HTML_REF = re.compile(
    rb"""<(?:script|link|img|iframe)\b[^>]{0,2000}?\b(?:src|href)\s*=\s*["']((?:https?:)?//[^"']{1,2000})["']""",
    re.I,
)


# --------------------------------------------------------------------- URLs


def normalize(ref: str, base_url: str, origin: urllib.parse.SplitResult):
    """Resolve `ref` against `base_url`.

    Returns (canonical_url, same_origin), or None for things that are not
    fetchable links. Percent-encoding is canonicalised so that "a b.csv" and
    "a%20b.csv" are the same URL, and same-origin http:// links are treated
    as the https:// origin.
    """
    ref = ref.strip()
    if not ref or ref.lower().startswith(SKIP_SCHEMES):
        return None
    try:
        parts = urllib.parse.urlsplit(urllib.parse.urljoin(base_url, ref))
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    path = urllib.parse.quote(urllib.parse.unquote(parts.path or "/"), safe=URL_SAFE)
    same = parts.netloc.lower() == origin.netloc.lower()
    scheme, netloc = (origin.scheme, origin.netloc) if same else (parts.scheme, parts.netloc)
    return urllib.parse.urlunsplit((scheme, netloc, path, parts.query, "")), same


def relative_file_path(url: str) -> str | None:
    """URL -> POSIX path relative to the mirror root, or None if unsafe.

    The query string is ignored: static servers serve the same file whatever
    the query (cache-busting suffixes such as "?h=abc123").
    """
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    if path.endswith("/") or not path:
        path += "index.html"
    segments = [s for s in path.split("/") if s]
    if any(s in ("..", ".") or "\\" in s or "\0" in s for s in segments):
        return None
    return "/".join(segments)


# ------------------------------------------------------------- link finding


def css_refs(text: str):
    for m in CSS_URL.finditer(text):
        ref = m.group(1) or m.group(2) or m.group(3)
        if ref:
            yield "css-url", ref
    for m in CSS_IMPORT.finditer(text):
        yield "css", m.group(1) or m.group(2)


class LinkParser(HTMLParser):
    """Collects (kind, reference) pairs from an HTML document."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs: list[tuple[str, str]] = []
        self.base: str | None = None
        self._in_style = False

    def _add(self, kind, value):
        if value:
            self.refs.append((kind, value))

    def _srcset(self, kind, value):
        for candidate in (value or "").split(","):
            token = candidate.strip().split()
            if token:
                self._add(kind, token[0])

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "base" and a.get("href"):
            self.base = a["href"]
        elif tag in ("a", "area"):
            self._add("a", a.get("href"))
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "stylesheet" in rel:
                kind = "css"
            elif "preload" in rel and a.get("as") == "font":
                kind = "font"
            elif set(rel) & {"icon", "apple-touch-icon", "mask-icon", "manifest",
                             "preload", "modulepreload", "prefetch"}:
                kind = "asset"
            else:
                kind = "link"
            self._add(kind, a.get("href"))
            self._srcset("img", a.get("imagesrcset"))
        elif tag == "script":
            self._add("script", a.get("src"))
        elif tag in ("img", "source", "input"):
            self._add("img", a.get("src"))
            self._srcset("img", a.get("srcset"))
        elif tag in ("video", "audio", "track"):
            self._add("media", a.get("src"))
            self._add("img", a.get("poster"))
        elif tag in ("iframe", "embed"):
            self._add("embed", a.get("src"))
        elif tag == "object":
            self._add("embed", a.get("data"))
        elif tag == "meta":
            name = (a.get("property") or a.get("name") or "").lower()
            if name in ("og:image", "og:image:url", "og:image:secure_url",
                        "twitter:image", "twitter:image:src", "msapplication-tileimage"):
                self._add("img", a.get("content"))
        elif tag == "style":
            self._in_style = True
        if a.get("style"):
            self.refs.extend(css_refs(a["style"]))

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.refs.extend(css_refs(data))


def find_refs(body: bytes, content_type: str, url: str):
    """Return (base_url, [(kind, ref), ...]) for a parseable document."""
    text = body.decode("utf-8", errors="replace")
    ctype = content_type.split(";")[0].strip().lower()
    path = urllib.parse.urlsplit(url).path.lower()
    if ctype == "text/html" or path.endswith((".html", ".htm")):
        parser = LinkParser()
        parser.feed(text)
        parser.close()
        base = urllib.parse.urljoin(url, parser.base) if parser.base else url
        return base, parser.refs
    if ctype == "text/css" or path.endswith(".css"):
        return url, list(css_refs(text))
    if "xml" in ctype or path.endswith((".xml", ".rss", ".atom")):
        refs = [("link", html.unescape(m.group(1))) for m in XML_LOC.finditer(text)]
        refs += [("link", html.unescape(m.group(1))) for m in XML_LINK.finditer(text)]
        refs += [("link", html.unescape(m.group(1) or m.group(2))) for m in XML_ATTR.finditer(text)]
        return url, refs
    return url, []


def scan_big_html(path: Path) -> list[str]:
    """External script/style/image URLs in an HTML file too big to parse.

    Answers "is this report really self-contained?" without loading tens of
    megabytes into a parser.
    """
    found, tail = set(), b""
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            window = tail + chunk
            for m in BIG_HTML_REF.finditer(window):
                found.add(m.group(1).decode("utf-8", errors="replace"))
            tail = window[-8192:]
    return sorted(found)


# ----------------------------------------------------------------- fetching


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects are recorded, not followed silently."""

    def redirect_request(self, *args, **kwargs):
        return None


class Fetcher:
    def __init__(self, delay: float, timeout: float, retries: int):
        self.delay, self.timeout, self.retries = delay, timeout, retries
        self.opener = urllib.request.build_opener(NoRedirect)
        self.requests = 0
        self._last = 0.0

    def _wait(self):
        pause = self._last + self.delay - time.monotonic()
        if pause > 0:
            time.sleep(pause)

    def get(self, url: str, dest: Path, conditional: dict | None = None) -> dict:
        """GET `url`, streaming the body to `dest`. Returns response facts.

        A result with "blocked" or "error" set means no usable response.
        """
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
        headers.update(conditional or {})
        last_error = "unknown"
        for attempt in range(self.retries + 1):
            self._wait()
            self.requests += 1
            try:
                try:
                    resp = self.opener.open(urllib.request.Request(url, headers=headers),
                                            timeout=self.timeout)
                except urllib.error.HTTPError as err:
                    resp = err  # 3xx/4xx/5xx still carry headers and a body
                result = self._read(resp, dest)
                self._last = time.monotonic()
            except (urllib.error.URLError, OSError, zlib.error) as err:
                self._last = time.monotonic()
                last_error = str(getattr(err, "reason", err))
                if "403" in last_error and "unnel" in last_error:
                    return {"blocked": True, "error": last_error}  # proxy policy; never retry
                time.sleep(min(60, 5 * 3 ** attempt) if attempt < self.retries else 0)
                continue
            if result["status"] in (429, 500, 502, 503, 504) and attempt < self.retries:
                retry_after = result["headers"].get("retry-after", "")
                time.sleep(min(120, int(retry_after)) if retry_after.isdigit()
                           else min(60, 5 * 3 ** attempt))
                continue
            return result
        return {"error": last_error}

    @staticmethod
    def _read(resp, dest: Path) -> dict:
        headers = {k.lower(): v for k, v in resp.headers.items()}
        gunzip = None
        if headers.get("content-encoding", "").lower() in ("gzip", "x-gzip"):
            gunzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
        digest, size = hashlib.sha256(), 0
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as out:
            while chunk := resp.read(CHUNK):
                if gunzip:
                    chunk = gunzip.decompress(chunk)
                digest.update(chunk)
                size += len(chunk)
                out.write(chunk)
            if gunzip and (rest := gunzip.flush()):
                digest.update(rest)
                size += len(rest)
                out.write(rest)
        return {"status": resp.status if hasattr(resp, "status") else resp.code,
                "headers": headers, "bytes": size, "sha256": digest.hexdigest()}


# -------------------------------------------------------------------- crawl


class Mirror:
    def __init__(self, base: str, out: Path, args):
        self.origin = urllib.parse.urlsplit(base)
        self.root = urllib.parse.urlunsplit((self.origin.scheme, self.origin.netloc, "/", "", ""))
        self.out = out
        self.files = out / "files"
        self.args = args
        self.fetcher = Fetcher(args.delay, args.timeout, args.retries)
        self.entries: dict[str, dict] = {}
        self.external: dict[str, dict] = {}
        self.queue: deque[str] = deque()
        self.queued: dict[str, dict] = {}
        self.previous: dict[str, dict] = {}
        manifest = out / "manifest.json"
        if manifest.exists():
            self.previous = {e["url"]: e for e in json.loads(manifest.read_text())["entries"]}

    # -- queueing ---------------------------------------------------------

    def enqueue(self, url: str, source: str, probe: bool = False):
        if url in self.queued:
            if not probe and self.queued[url]["probe"]:
                # A guess that turned out to be linked from a real page.
                self.queued[url].update(probe=False, found_in=source)
                if url in self.entries:
                    self.entries[url].pop("probe", None)
                    self.entries[url]["found_in"] = source
            return
        self.queued[url] = {"found_in": source, "probe": probe}
        self.queue.append(url)

    def note_refs(self, url: str, base: str, refs):
        for kind, ref in refs:
            resolved = normalize(ref, base, self.origin)
            if not resolved:
                continue
            target, same = resolved
            if same:
                self.enqueue(target, url)
            else:
                record = self.external.setdefault(
                    target, {"url": target, "kind": kind, "referenced_from": [],
                             "saved_as": None, "blocked": False})
                if url not in record["referenced_from"]:
                    record["referenced_from"].append(url)
                if kind in SUBRESOURCE_KINDS:
                    record["kind"] = kind

    # -- one URL ----------------------------------------------------------

    def process(self, url: str):
        meta = self.queued[url]
        entry = {"url": url, "found_in": meta["found_in"]}
        if meta["probe"]:
            entry["probe"] = True
        rel = relative_file_path(url)
        if rel is None:
            entry["error"] = "unsafe path, not fetched"
            self.entries[url] = entry
            return
        dest = self.files / rel
        prior = self.previous.get(url)
        have = (prior and prior.get("status") == 200 and dest.is_file()
                and dest.stat().st_size == prior.get("bytes"))

        conditional = None
        if have and not self.args.revalidate:
            entry.update({k: v for k, v in prior.items() if k not in ("found_in", "probe")})
            entry["found_in"] = meta["found_in"]
            self._parse(entry, dest)
            self.entries[url] = entry
            return
        if have:
            conditional = {}
            if prior.get("etag"):
                conditional["If-None-Match"] = prior["etag"]
            if prior.get("last_modified"):
                conditional["If-Modified-Since"] = prior["last_modified"]

        tmp = self.out / ".download.tmp"
        result = self.fetcher.get(url, tmp, conditional)
        if "status" not in result:
            entry["error"] = result.get("error", "no response")
            tmp.unlink(missing_ok=True)
            self.entries[url] = entry
            self._log(entry)
            return

        status, headers = result["status"], result["headers"]
        if status == 304 and have:
            tmp.unlink(missing_ok=True)
            entry.update({k: v for k, v in prior.items() if k not in ("found_in", "probe")})
            entry["found_in"] = meta["found_in"]
            entry["revalidated"] = True
            self._parse(entry, dest)
            self.entries[url] = entry
            self._log(entry)
            return

        entry.update({
            "status": status,
            "content_type": headers.get("content-type", ""),
            "bytes": result["bytes"],
            "sha256": result["sha256"],
        })
        for field, header in (("last_modified", "last-modified"), ("etag", "etag"),
                              ("cache_control", "cache-control"),
                              ("content_encoding", "content-encoding")):
            if headers.get(header):
                entry[field] = headers[header]

        if status == 200:
            clash = next((e for e in self.entries.values()
                          if e.get("path") == f"files/{rel}" and e.get("sha256") != entry["sha256"]),
                         None)
            if clash:
                entry["error"] = f"same file path as {clash['url']} but different bytes; not saved"
                tmp.unlink(missing_ok=True)
            else:
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp.replace(dest)
                    entry["path"] = f"files/{rel}"
                    self._parse(entry, dest)
                except OSError as err:  # e.g. /x is both a file and a directory
                    entry["error"] = f"could not save: {err}"
                    tmp.unlink(missing_ok=True)
        else:
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                entry["location"] = headers["location"]
                resolved = normalize(headers["location"], url, self.origin)
                if resolved and resolved[1]:
                    self.enqueue(resolved[0], url)
            if result["bytes"] and status >= 400:
                name = f"errors/{status}-{result['sha256'][:12]}.body"
                (self.out / name).parent.mkdir(parents=True, exist_ok=True)
                tmp.replace(self.out / name)
                entry["error_body"] = name
            tmp.unlink(missing_ok=True)
        self.entries[url] = entry
        self._log(entry)

    def _parse(self, entry: dict, dest: Path):
        """Follow links in small text documents; only scan big HTML files."""
        ctype = entry.get("content_type", "").split(";")[0].strip().lower()
        name = dest.name.lower()
        is_html = ctype == "text/html" or name.endswith((".html", ".htm"))
        parseable = (is_html or ctype == "text/css" or "xml" in ctype
                     or name.endswith((".css", ".xml")))
        if not parseable:
            return
        if entry.get("bytes", 0) > self.args.parse_limit:
            if is_html:
                entry["too_big_to_parse"] = True
                entry["external_refs"] = scan_big_html(dest)
            return
        base, refs = find_refs(dest.read_bytes(), ctype, entry["url"])
        self.note_refs(entry["url"], base, refs)

    def _log(self, entry: dict):
        status = entry.get("status", entry.get("error", "?"))
        size = f"{entry.get('bytes', 0):>11,}"
        tag = " (probe)" if entry.get("probe") else ""
        print(f"  {status!s:>5} {size}  {entry['url']}{tag}", flush=True)

    # -- phases -----------------------------------------------------------

    def run(self):
        for path in WELL_KNOWN + self.args.seed:
            resolved = normalize(path, self.root, self.origin)
            if resolved and resolved[1]:
                self.enqueue(resolved[0], "seed", probe=(path != "/" and path not in self.args.seed))
        self._drain()

        # Every directory a crawled file lives in. Reveals hidden indexes,
        # directory listings, and what the server answers when there is none.
        if not self.args.no_directory_probes:
            for url in list(self.entries):
                path = urllib.parse.urlsplit(url).path
                while path.count("/") > 1:
                    path = path.rsplit("/", 2 if path.endswith("/") else 1)[0] + "/"
                    self.enqueue(urllib.parse.urljoin(self.root, path), "directory probe", probe=True)
            self._drain()

        # What a missing page and a missing directory look like.
        token = "mirror-probe-" + secrets.token_hex(6)
        for path in (f"/{token}", f"/{token}/"):
            self.enqueue(urllib.parse.urljoin(self.root, path), "not-found probe", probe=True)
        self._drain()

        if not self.args.no_fetch_external:
            self._fetch_external()
        self._write()
        return self._summary()

    def _drain(self):
        while self.queue:
            self.process(self.queue.popleft())

    def _fetch_external(self):
        """Off-origin subresources: the files a page needs but does not host."""
        done: set[str] = set()
        while True:
            todo = [r for r in self.external.values()
                    if r["kind"] in SUBRESOURCE_KINDS and r["url"] not in done]
            if not todo:
                break
            for record in todo:
                done.add(record["url"])
                parts = urllib.parse.urlsplit(record["url"])
                rel = relative_file_path(record["url"])
                if rel is None:
                    continue
                dest = self.out / "external" / parts.netloc / rel
                if dest.is_file() and not self.args.revalidate:
                    record["saved_as"] = dest.relative_to(self.out).as_posix()
                    continue
                tmp = self.out / ".download.tmp"
                result = self.fetcher.get(record["url"], tmp)
                if result.get("status") == 200:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp.replace(dest)
                    record.update(saved_as=dest.relative_to(self.out).as_posix(),
                                  bytes=result["bytes"], sha256=result["sha256"],
                                  content_type=result["headers"].get("content-type", ""))
                    if record["bytes"] <= self.args.parse_limit:
                        ctype = record["content_type"].split(";")[0].strip().lower()
                        if ctype == "text/css" or rel.endswith(".css"):
                            # Fonts and images an external stylesheet pulls in.
                            for kind, ref in css_refs(dest.read_text(errors="replace")):
                                resolved = normalize(ref, record["url"], self.origin)
                                if resolved and not resolved[1]:
                                    self.external.setdefault(resolved[0], {
                                        "url": resolved[0], "kind": kind,
                                        "referenced_from": [record["url"]],
                                        "saved_as": None, "blocked": False})
                else:
                    tmp.unlink(missing_ok=True)
                    record["blocked"] = bool(result.get("blocked"))
                    record["error"] = result.get("error") or f"HTTP {result.get('status')}"
                print(f"  ext {record.get('error', 'ok'):>12}  {record['url']}", flush=True)

    def _write(self):
        self.out.mkdir(parents=True, exist_ok=True)
        entries = sorted(self.entries.values(), key=lambda e: e["url"])
        manifest = {
            "base": self.root,
            "captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "entries": entries,
        }
        (self.out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
        external = sorted(self.external.values(), key=lambda r: r["url"])
        (self.out / "external.json").write_text(json.dumps(external, indent=1) + "\n")

    def _summary(self) -> int:
        entries = self.entries.values()
        saved = [e for e in entries if e.get("path")]
        linked_failures = [e for e in entries
                           if not e.get("probe") and not e.get("path")
                           and e.get("status") not in (301, 302, 303, 307, 308)]
        print(f"\n{len(self.entries)} URLs requested ({self.fetcher.requests} HTTP requests this run)")
        print(f"{len(saved)} files saved, {sum(e['bytes'] for e in saved):,} bytes")
        for status, count in sorted(Counter(str(e.get("status", "error")) for e in entries).items()):
            print(f"  {status}: {count}")
        by_type = Counter(e.get("content_type", "").split(";")[0] or "?" for e in saved)
        for ctype, count in by_type.most_common():
            print(f"  {count:>4} x {ctype}")
        blocked = [r["url"] for r in self.external.values() if r["blocked"]]
        if blocked:
            print(f"\n{len(blocked)} external subresources blocked by network policy:")
            for url in blocked:
                print(f"  {url}")
        if linked_failures:
            print(f"\n{len(linked_failures)} linked URLs did not return a file:")
            for e in linked_failures:
                print(f"  {e.get('status', e.get('error'))}  {e['url']}  (linked from {e['found_in']})")
            return 1
        return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("base", help="site root, e.g. https://reports.osluv.org")
    ap.add_argument("out", type=Path, help="output directory")
    ap.add_argument("--delay", type=float, default=0.75,
                    help="seconds between requests (default 0.75)")
    ap.add_argument("--timeout", type=float, default=120, help="per-request timeout in seconds")
    ap.add_argument("--retries", type=int, default=3, help="retries on network errors and 5xx")
    ap.add_argument("--seed", action="append", default=[], metavar="PATH",
                    help="extra path to start from; repeatable")
    ap.add_argument("--parse-limit", type=int, default=2 * 1024 * 1024, metavar="BYTES",
                    help="files larger than this are saved but not parsed for links")
    ap.add_argument("--revalidate", action="store_true",
                    help="re-check files already saved with conditional requests")
    ap.add_argument("--no-fetch-external", action="store_true",
                    help="record off-origin subresources but do not download them")
    ap.add_argument("--no-directory-probes", action="store_true",
                    help="do not request the parent directories of crawled files")
    args = ap.parse_args(argv)
    if urllib.parse.urlsplit(args.base).scheme not in ("http", "https"):
        ap.error("base must be an http(s) URL")
    return Mirror(args.base, args.out, args).run()


if __name__ == "__main__":
    sys.exit(main())
