#!/usr/bin/env python3
"""Write the official PRAI-1581 split as list files.

    python scripts/prai1581_lists.py PRAI-1581.zip lists/

PRAI-1581 stores its split in partitions.pkl. This writes train.txt, query.txt
and gallery.txt (one file name per line) and prints the matching
`reid_audit.py fingerprint` command.
"""
import io
import pickle
import sys
import zipfile
from pathlib import Path


class PlainUnpickler(pickle.Unpickler):
    # partitions.pkl holds lists and dicts only; do not import anything else
    def find_class(self, module, name):
        raise pickle.UnpicklingError("unexpected object in partitions.pkl: %s.%s" % (module, name))


def main(src, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as zf:
        names = zf.namelist()
        member = next(n for n in names if n.endswith("partitions.pkl"))
        part = PlainUnpickler(io.BytesIO(zf.read(member))).load()
        image = next(n for n in names if n.lower().endswith(".jpg") and "/images/" in "/" + n)
    image_dir = image.rsplit("/", 1)[0]

    test = list(zip(part["test_im_names"], part["test_marks"]))
    lists = {
        "train": list(part["trainval_im_names"]),
        "query": [n for n, mark in test if mark == 0],
        "gallery": [n for n, mark in test if mark == 1],
    }
    for split, items in lists.items():
        (out / (split + ".txt")).write_text("\n".join(items) + "\n")
        print("%s: %d images" % (split, len(items)))

    print("\npython reid_audit.py fingerprint %s -o prai1581.fp.gz --name PRAI-1581 --preset plain \\" % src)
    print("    --id-regex '^(\\d+)_' --camera-regex '^\\d+_(\\d+)_' --drop-unlisted \\")
    for split in lists:
        print("    --lists %s=%s@%s%s" % (split, (out / (split + ".txt")).resolve(), image_dir,
                                         "" if split == "gallery" else " \\"))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
