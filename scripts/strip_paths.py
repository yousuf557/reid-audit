#!/usr/bin/env python3
"""Remove file paths from a fingerprint file.

    python scripts/strip_paths.py full.fp.gz public.fp.gz [--skip-unsplit]

The result is what `reid_audit.py fingerprint --public` writes. With --skip-unsplit,
images that belong to no split are left out as well.
"""
import argparse
import gzip
import json


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source")
    p.add_argument("output")
    p.add_argument("--skip-unsplit", action="store_true")
    a = p.parse_args()

    with gzip.open(a.source, "rt", encoding="utf-8") as f:
        header = json.loads(f.readline())
        rows = [json.loads(line) for line in f]
    drop = {"unlisted"} | ({None} if a.skip_unsplit else set())
    rows = [r for r in rows if r.get("split") not in drop]
    for r in rows:
        r.pop("path", None)

    splits = {}
    for r in rows:
        key = r.get("split") or "none"
        splits[key] = splits.get(key, 0) + 1
    header.update(images=len(rows), splits=splits, public=True)
    with gzip.open(a.output, "wt", encoding="utf-8") as f:
        f.write(json.dumps(header) + "\n")
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    print("%s: %d images, splits %s" % (a.output, len(rows), splits))


if __name__ == "__main__":
    main()
