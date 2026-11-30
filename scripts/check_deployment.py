#!/usr/bin/env python3
"""Check that a deployed site serves exactly what the build produced.

    python3 build.py --pages https://misterflask.github.io/osluv-v2
    python3 scripts/check_deployment.py dist/pages https://misterflask.github.io/osluv-v2

Every file in the build directory is fetched from the site and compared
byte for byte. It also looks at the things hosts differ on: whether a
directory address serves its index.html, whether an address without the
trailing slash is redirected, and what a missing page returns.

Useful after any deployment, and before pointing a domain at a new host.
Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

USER_AGENT = "site-deployment-check/1.0"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def fetch(url: str, timeout: float = 120):
    """Return (status, headers, sha256, size, body-if-small). Never follows redirects."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    try:
        response = OPENER.open(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        response = err
    except (urllib.error.URLError, OSError) as err:
        return None, {}, str(getattr(err, "reason", err)), 0, b""
    digest, size, keep = hashlib.sha256(), 0, b""
    while True:
        chunk = response.read(1 << 20)
        if not chunk:
            break
        digest.update(chunk)
        size += len(chunk)
        if size <= 65536:
            keep += chunk
    headers = {k.lower(): v for k, v in response.headers.items()}
    return response.status, headers, digest.hexdigest(), size, keep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("site", type=Path, help="built site directory, e.g. dist/pages")
    ap.add_argument("url", help="where it is deployed, e.g. https://misterflask.github.io/osluv-v2")
    ap.add_argument("--delay", type=float, default=0.2, help="seconds between requests (default 0.2)")
    args = ap.parse_args(argv)
    base = args.url.rstrip("/")
    files = sorted(p for p in args.site.rglob("*") if p.is_file())
    if not files:
        print(f"no files in {args.site}", file=sys.stderr)
        return 2

    problems, same, types = [], 0, Counter()
    for path in files:
        rel = path.relative_to(args.site).as_posix()
        local = hashlib.sha256(path.read_bytes()).hexdigest()
        addresses = [f"{base}/{urllib.parse.quote(rel)}"]
        if path.name == "index.html":  # the address people actually use
            addresses.append(f"{base}/{urllib.parse.quote(rel[:-len('index.html')])}")
        for url in addresses:
            status, headers, digest, size, _ = fetch(url)
            time.sleep(args.delay)
            if status != 200:
                problems.append(f"{status or 'no response'}  {url}" + ("" if status else f"  ({digest})"))
            elif digest != local:
                problems.append(f"different content ({size} bytes served, {path.stat().st_size} built)  {url}")
            else:
                same += 1
                if url == addresses[0]:
                    types[(path.suffix or path.name, headers.get("content-type", "?").split(";")[0])] += 1

    print(f"{len(files)} files in {args.site}; {same} addresses serve identical content")
    for (suffix, ctype), count in sorted(types.items()):
        print(f"  {count:>3} x {suffix:<7} served as {ctype}")

    # How the host behaves at the edges.
    folder = next((p.parent.relative_to(args.site).as_posix() for p in files
                   if p.name == "index.html" and p.parent != args.site), None)
    if folder:
        status, headers, *_ = fetch(f"{base}/{urllib.parse.quote(folder)}")
        where = headers.get("location", "")
        print(f"address without trailing slash: {status}" + (f" -> {where}" if where else ""))
        if status not in (200, 301, 302, 307, 308):
            problems.append(f"{status}  {base}/{folder} (a folder address without its trailing slash)")
    status, _, digest, _, body = fetch(f"{base}/no-such-page-{secrets.token_hex(4)}")
    not_found = args.site / "404.html"
    shows = "the site's 404.html" if not_found.is_file() and body == not_found.read_bytes() else "the host's own page"
    print(f"missing page: {status}, showing {shows}")
    if status != 404:
        problems.append(f"a missing page returned {status}, not 404")

    if problems:
        print(f"\n{len(problems)} problems:")
        for line in problems:
            print("  " + line)
        return 1
    print("\nThe deployed site matches the build.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
