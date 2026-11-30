"""Tests for scripts/mirror_site.py against a throwaway local site.

    python3 -m unittest discover -s tests -v

The fixture has the awkward features of the real reports site: UUID
directories, filenames with spaces, a report too large to parse, a
hotlinked external logo, and a file nothing links to.
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

SPEC = importlib.util.spec_from_file_location(
    "mirror_site", Path(__file__).resolve().parent.parent / "scripts" / "mirror_site.py")
mirror_site = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mirror_site)

UUID = "0b5c7a52-7d0e-4c0f-9a51-3f1f6f1f7a10"
BIG_REPORT = (
    b"<html><head><script src=\"https://cdn.example/plotly.min.js\"></script></head><body>"
    b"<a href=\"/must-not-be-followed.html\">x</a>" + b"0123456789" * 30_000 + b"</body></html>"
)

SITE = {
    "index.html": (
        '<html><head><link rel="stylesheet" href="/style.css?h=abc123">'
        '<link rel="icon" href="/favicon.ico"></head><body>'
        '<img src="https://images.example-cdn.test/logo.png">'
        '<a href="/about">About</a> <a href="https://elsewhere.test/page">out</a>'
        f'<a href="/assays/{UUID}/">Assay</a>'
        '<a href="#top">top</a> <a href="mailto:someone@example.test">mail</a>'
        "</body></html>"
    ).encode(),
    "about/index.html": b"<html><body><a href=\"../\">home</a></body></html>",
    f"assays/{UUID}/index.html": (
        # One link percent-encoded, one with raw spaces, one relative.
        '<html><body><a href="Lamp%20One%20R01.html">report</a>'
        f'<a href="/assays/{UUID}/Lamp One R01.html">same report</a>'
        '<a href="Lamp One.ies">ies</a><a href="spectrum.csv">csv</a></body></html>'
    ).encode(),
    f"assays/{UUID}/Lamp One R01.html": BIG_REPORT,
    f"assays/{UUID}/Lamp One.ies": b"IESNA:LM-63-2002\r\nTILT=NONE\r\n",
    f"assays/{UUID}/spectrum.csv": b"wavelength,value\n222,1.0\n",
    "style.css": b"@font-face{src:url('fonts/a.woff2')} body{background:url(\"/img/bg.png\")}",
    "fonts/a.woff2": bytes(range(256)),
    "img/bg.png": b"\x89PNG fake",
    "favicon.ico": b"\x00\x00\x01\x00",
    "sitemap.xml": b"<urlset><url><loc>BASE/only-in-sitemap/</loc></url></urlset>",
    "only-in-sitemap/index.html": b"<html><body>sitemap only</body></html>",
    # No index.html here, so the directory probe gets a listing.
    "data/linked.txt": b"linked",
    "data/orphan.txt": b"nothing links to this",
    "robots.txt": b"User-agent: *\nAllow: /\n",
}


class Handler(SimpleHTTPRequestHandler):
    log: list = []

    def do_GET(self):
        Handler.log.append((self.path, dict(self.headers)))
        super().do_GET()

    def log_message(self, *args):
        pass


class MirrorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.site = Path(cls.tmp.name) / "site"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(cls.site)))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        for rel, body in SITE.items():
            path = cls.site / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.replace(b"BASE", cls.base.encode()))
        index = cls.site / "index.html"
        index.write_bytes(index.read_bytes().replace(b"</body>", b'<a href="/data/linked.txt">d</a></body>'))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

        cls.out = Path(cls.tmp.name) / "out"
        Handler.log = []
        cls.code = cls.run_mirror()
        cls.first_run = list(Handler.log)
        cls.manifest = {e["url"]: e for e in json.loads((cls.out / "manifest.json").read_text())["entries"]}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    @classmethod
    def run_mirror(cls, *extra):
        with contextlib.redirect_stdout(io.StringIO()):  # the tool logs every URL
            return mirror_site.main([cls.base, str(cls.out), "--delay", "0", "--retries", "0",
                                     "--parse-limit", "100000", "--no-fetch-external", *extra])

    def test_every_file_is_mirrored_byte_for_byte(self):
        self.assertEqual(self.code, 0)
        for rel in SITE:
            with self.subTest(rel):
                self.assertEqual((self.out / "files" / rel).read_bytes(), (self.site / rel).read_bytes())

    def test_manifest_hashes_and_paths(self):
        url = f"{self.base}/assays/{UUID}/Lamp%20One.ies"
        entry = self.manifest[url]
        self.assertEqual(entry["status"], 200)
        self.assertEqual(entry["path"], f"files/assays/{UUID}/Lamp One.ies")
        self.assertEqual(entry["sha256"], hashlib.sha256(SITE[f"assays/{UUID}/Lamp One.ies"]).hexdigest())

    def test_encoded_and_raw_space_links_are_one_url(self):
        reports = [u for u in self.manifest if u.endswith("R01.html")]
        self.assertEqual(reports, [f"{self.base}/assays/{UUID}/Lamp%20One%20R01.html"])
        fetched = [p for p, _ in self.first_run if p.endswith("R01.html")]
        self.assertEqual(len(fetched), 1)

    def test_redirect_is_recorded_and_followed(self):
        entry = self.manifest[f"{self.base}/about"]
        self.assertEqual(entry["status"], 301)
        self.assertTrue(entry["location"].endswith("/about/"))
        self.assertEqual(self.manifest[f"{self.base}/about/"]["status"], 200)

    def test_big_report_is_saved_but_not_parsed(self):
        entry = self.manifest[f"{self.base}/assays/{UUID}/Lamp%20One%20R01.html"]
        self.assertTrue(entry["too_big_to_parse"])
        self.assertEqual(entry["external_refs"], ["https://cdn.example/plotly.min.js"])
        self.assertNotIn(f"{self.base}/must-not-be-followed.html", self.manifest)

    def test_sitemap_only_page_is_found(self):
        self.assertEqual(self.manifest[f"{self.base}/only-in-sitemap/"]["status"], 200)

    def test_directory_probe_finds_unlinked_file(self):
        self.assertEqual(self.manifest[f"{self.base}/data/orphan.txt"]["status"], 200)

    def test_cache_busting_query_does_not_change_file_path(self):
        self.assertEqual(self.manifest[f"{self.base}/style.css?h=abc123"]["path"], "files/style.css")

    def test_not_found_probe_is_recorded_with_its_body(self):
        probes = [e for e in self.manifest.values() if e["found_in"] == "not-found probe"]
        self.assertEqual({e["status"] for e in probes}, {404})
        self.assertTrue(all((self.out / e["error_body"]).is_file() for e in probes))

    def test_external_references_are_recorded_not_fetched(self):
        external = {r["url"]: r for r in json.loads((self.out / "external.json").read_text())}
        self.assertEqual(external["https://images.example-cdn.test/logo.png"]["kind"], "img")
        self.assertEqual(external["https://elsewhere.test/page"]["kind"], "a")
        self.assertFalse((self.out / "external").exists())

    def test_rerun_downloads_nothing_it_already_has(self):
        saved = {p for p, _ in self.first_run}
        Handler.log = []
        self.assertEqual(self.run_mirror(), 0)
        again = [p for p, _ in Handler.log]
        ok = {e["url"].replace(self.base, "") for e in self.manifest.values() if e.get("status") == 200}
        self.assertEqual([p for p in again if p in ok], [])
        self.assertLess(len(again), len(saved))

        # --revalidate asks again, but conditionally wherever the server gave
        # a validator (directory listings have none and are simply re-fetched).
        dated = {e["url"].replace(self.base, "") for e in self.manifest.values()
                 if e.get("status") == 200 and e.get("last_modified")}
        self.assertGreaterEqual(len(dated), len(SITE))
        Handler.log = []
        self.assertEqual(self.run_mirror("--revalidate"), 0)
        requested = {p: h for p, h in Handler.log if p in ok}
        self.assertEqual(set(requested), ok)
        self.assertTrue(all("If-Modified-Since" in requested[p] for p in dated))
        manifest = json.loads((self.out / "manifest.json").read_text())["entries"]
        self.assertTrue(all(e.get("revalidated") for e in manifest if e.get("last_modified")))
        for rel in SITE:
            self.assertEqual((self.out / "files" / rel).read_bytes(), (self.site / rel).read_bytes())


class UrlTest(unittest.TestCase):
    origin = mirror_site.urllib.parse.urlsplit("https://reports.example.test/")

    def test_normalize(self):
        norm = lambda ref, base="https://reports.example.test/a/": mirror_site.normalize(ref, base, self.origin)
        self.assertEqual(norm("b c.csv"), ("https://reports.example.test/a/b%20c.csv", True))
        self.assertEqual(norm("b%20c.csv"), norm("b c.csv"))
        self.assertEqual(norm("http://reports.example.test/x#frag"), ("https://reports.example.test/x", True))
        self.assertEqual(norm("//cdn.example.test/p.js"), ("https://cdn.example.test/p.js", False))
        for skipped in ("", "#top", "mailto:a@example.test", "javascript:void(0)", "data:image/png;base64,AAAA"):
            self.assertIsNone(norm(skipped))

    def test_relative_file_path(self):
        path = mirror_site.relative_file_path
        self.assertEqual(path("https://h/"), "index.html")
        self.assertEqual(path("https://h/assays/x/"), "assays/x/index.html")
        self.assertEqual(path("https://h/a/Lamp%20One.ies"), "a/Lamp One.ies")
        self.assertEqual(path("https://h/style.css?h=1"), "style.css")
        self.assertIsNone(path("https://h/a/%2e%2e/%2e%2e/etc/passwd"))


if __name__ == "__main__":
    unittest.main()
