#!/usr/bin/env python3
"""Make the small lamp pictures for the reports-v2 page.

    python3 scripts/make_thumbnails.py            # the ones that are missing
    python3 scripts/make_thumbnails.py --force    # all of them again

Every report carries a reference image of the lamp, often several megabytes.
This saves a small copy of it for each report listed in reports/assays.json,
as reports-v2/images/<id>--<revision>.jpg. Run it after publishing a report
or a new revision and commit the result. A report without a reference image
gets no picture, and the page simply shows none.

Needs Pillow (`pip install pillow`). The build itself does not.
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402
import report_data  # noqa: E402

LONGEST_SIDE = 640  # shown at up to 260px wide; this is sharp on a high-density screen
QUALITY = 82


def thumbnail(data: bytes) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(data))
    image.load()
    if image.mode in ("RGBA", "LA", "P"):
        # Cut-outs with a transparent background go on white, the page's colour.
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image)
    image = image.convert("RGB")
    image.thumbnail((LONGEST_SIDE, LONGEST_SIDE), Image.LANCZOS)  # never enlarges
    out = io.BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Make the lamp pictures for the reports-v2 page.")
    ap.add_argument("--force", action="store_true", help="make every picture again, not only the missing ones")
    args = ap.parse_args(argv)
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("this script needs Pillow: pip install pillow", file=sys.stderr)
        return 1

    reports = ROOT / "reports"
    images = ROOT / "reports-v2" / "images"
    images.mkdir(parents=True, exist_ok=True)
    try:
        assays = build.load_assays(reports, build.read_json(reports / "site.json")["default_notes"])
    except build.BuildError as err:
        print(f"failed: {err}", file=sys.stderr)
        return 1

    wanted = set()
    for assay in assays:
        target = images / f"{assay.id}--{assay.revision}.jpg"
        wanted.add(target.name)
        if target.exists() and not args.force:
            continue
        found = report_data.reference_image(reports / "assays" / f"{assay.file_stem}.html")
        if found is None:
            print(f"none:  {assay.title} ({assay.revision}) has no reference image")
            continue
        data = thumbnail(found[1])
        target.write_bytes(data)
        print(f"wrote: {target.relative_to(ROOT)} ({len(data) // 1000} kB, from {len(found[1]) // 1000} kB)")

    for path in sorted(images.glob("*.jpg")):
        if path.name not in wanted:
            print(f"note:  {path.relative_to(ROOT)} belongs to no listed report and can be deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
