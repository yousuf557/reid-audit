#!/usr/bin/env python3
"""reid-audit: integrity checks for person re-identification datasets.

  fingerprint   hash every image of a dataset and write a fingerprint file (no images inside)
  audit         check one fingerprint file: label collisions, train/test leakage, query/gallery copies
  compare       check two fingerprint files against each other: shared images and shared identities
  selftest      build a small dataset with planted faults and confirm that each one is found

Needs Python 3.8+ and Pillow. Fingerprints: SHA-256 of the file bytes, a hash of the decoded RGB pixels,
and a 64-bit difference hash for near-duplicate candidates.
"""
import argparse, collections, csv, datetime, gzip, hashlib, io, itertools, json, os, re, sys, tempfile, zipfile
from multiprocessing import Pool

VERSION = "1.0.3"
FORMAT = "reid-fingerprint/1"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".bmp")
EVAL = ("query", "gallery")

PRESETS = {
    # Market-1501 naming, also DukeMTMC-reID, CUHK03-NP and MSMT17 in the Market layout
    "market": {"id_regex": r"^(-?\d+)_c", "camera_regex": r"_c(\d+)", "junk_id_regex": r"^(-1|0+)$", "ignore": ["gt_bbox", "gt_query"],
               "split": ["query=query", "gallery=bounding_box_test", "train=bounding_box_train"]},
    # AG-ReID.v1 / v2: identity is person + session + altitude, as in the official loaders
    "agreid": {"id_regex": r"(P\d+T\d+A\d+)C\d+F", "camera_regex": r"A\d+C(\d+)F", "junk_id_regex": r"^P0+T",
               "split": ["query=query", "gallery=gallery", "gallery=bounding_box_test", "train=train"]},
    "plain": {"id_regex": None, "camera_regex": None, "junk_id_regex": None, "split": []},
}


# ---------------------------------------------------------------- fingerprint
def dhash(img):
    g = img.convert("L").resize((9, 8))
    px = list(g.tobytes())
    bits = 0
    for r in range(8):
        for c in range(8):
            bits = (bits << 1) | (px[r * 9 + c] > px[r * 9 + c + 1])
    return "%016x" % bits


def hash_one(item):
    from PIL import Image
    path, data = item
    rec = {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
    try:
        with Image.open(io.BytesIO(data)) as im:
            rgb = im.convert("RGB")
            h = hashlib.blake2b(digest_size=12)
            h.update(("%dx%d|" % rgb.size).encode())
            h.update(rgb.tobytes())
            rec.update(w=rgb.size[0], h=rgb.size[1], px=h.hexdigest(), dh=dhash(rgb))
    except Exception as err:
        rec["error"] = type(err).__name__
    return rec


def walk(src):
    """Yield (relative path, bytes) for every image in a folder or ZIP file."""
    if os.path.isdir(src):
        stack, visited = [src], set()
        while stack:
            cur = stack.pop()
            real = os.path.realpath(cur)
            if real in visited:  # a symbolic link back into the tree, or a second route to the same folder
                continue
            visited.add(real)
            with os.scandir(cur) as it:
                for e in sorted(it, key=lambda e: e.name):
                    if e.is_dir(follow_symlinks=True):
                        stack.append(e.path)
                    elif e.name.lower().endswith(IMAGE_EXT):
                        with open(e.path, "rb") as f:
                            yield os.path.relpath(e.path, src).replace(os.sep, "/"), f.read()
    else:
        with zipfile.ZipFile(src) as zf:
            for info in zf.infolist():
                if not info.is_dir() and info.filename.lower().endswith(IMAGE_EXT):
                    yield info.filename, zf.read(info)


def read_lists(src, specs):
    """split=listfile[@subdir]: lines 'relative/path [identity [camera]]'. Returns {path: (split, id, cam)}."""
    out = {}
    for spec in specs:
        split, rest = spec.split("=", 1)
        listfile, _, sub = rest.partition("@")
        if not os.path.isabs(listfile):
            listfile = os.path.join(src if os.path.isdir(src) else os.path.dirname(src), listfile)
        with open(listfile, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if not parts:
                    continue
                rel = (sub.strip("/") + "/" if sub else "") + parts[0].replace("\\", "/").lstrip("./")
                out[rel] = (split, parts[1] if len(parts) > 1 else None, parts[2] if len(parts) > 2 else None)
    return out


def list_label(spec):
    split, rest = spec.split("=", 1)
    listfile, at, sub = rest.partition("@")
    return "%s=%s%s%s" % (split, os.path.basename(listfile), at, sub)


def make_labeler(rules, listed):
    idr = re.compile(rules["id_regex"]) if rules.get("id_regex") else None
    camr = re.compile(rules["camera_regex"]) if rules.get("camera_regex") else None
    junk = re.compile(rules["junk_id_regex"]) if rules.get("junk_id_regex") else None
    splits = [s.split("=", 1) for s in rules.get("split", [])]

    def label(path):
        name = path.rsplit("/", 1)[-1]
        folder = path.rsplit("/", 1)[0].lower() if "/" in path else ""
        split = pid = cam = None
        if listed:
            if path not in listed:
                return "unlisted", None, None, False
            split, pid, cam = listed[path]
        else:
            for sp, needle in splits:
                if needle.lower() in folder:
                    split = sp
                    break
        if pid is None and idr:
            m = idr.search(name)
            pid = m.group(1) if m else None
        if cam is None and camr:
            m = camr.search(name)
            cam = m.group(1) if m else None
        is_junk = bool(pid is not None and junk and junk.search(str(pid)))
        if pid is not None and rules.get("ids_per_split"):
            pid = "%s:%s" % ("train" if split == "train" else "test", pid)
        return split, pid, cam, is_junk
    return label


def cmd_fingerprint(a):
    rules = dict(PRESETS[a.preset])
    for key, val in (("id_regex", a.id_regex), ("camera_regex", a.camera_regex), ("junk_id_regex", a.junk_id_regex)):
        if val:
            rules[key] = val
    if a.split:
        rules["split"] = a.split
    rules["ids_per_split"] = bool(a.ids_per_split)
    listed = read_lists(a.source, a.lists) if a.lists else None
    label = make_labeler(rules, listed)
    with Pool(a.workers) as pool:
        skip = [t.lower() for t in rules.get("ignore", [])]
        wanted = (item for item in walk(a.source) if not any(t in item[0].rsplit("/", 1)[0].lower() for t in skip))
        rows = list(pool.imap(hash_one, wanted, chunksize=64))
    counts = collections.Counter()
    seen_paths = {r["path"] for r in rows}
    for r in rows:
        r["split"], r["id"], r["cam"], r["junk"] = label(r["path"])
        counts[r["split"] or "none"] += 1
        if a.public:
            r.pop("path")
    if a.public or a.drop_unlisted:
        rows = [r for r in rows if r["split"] != "unlisted"]
        counts.pop("unlisted", None)
    header = {"format": FORMAT, "tool_version": VERSION, "name": a.name or os.path.basename(a.source.rstrip("/")),
              "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "images": len(rows),
              "rules": rules, "lists": [list_label(x) for x in a.lists or []], "public": bool(a.public), "splits": dict(counts)}
    with gzip.open(a.output, "wt", encoding="utf-8") as f:
        f.write(json.dumps(header) + "\n")
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    print("%s: %d images, splits %s, labelled %d, unreadable %d -> %s" % (
        header["name"], len(rows), dict(counts), sum(r["id"] is not None for r in rows), sum("error" in r for r in rows), a.output))
    if listed is not None:
        print("list entries without a file: %d" % len(set(listed) - seen_paths))


def load(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        header = json.loads(f.readline())
        if header.get("format") != FORMAT:
            sys.exit("%s is not a %s file" % (path, FORMAT))
        rows = [json.loads(line) for line in f]
    for i, r in enumerate(rows):
        r.setdefault("path", "#%d" % i)
    return header, rows


# ---------------------------------------------------------------- shared helpers
def real_id(r):
    return r["id"] if r.get("id") is not None and not r.get("junk") else None


def group_by(rows, key):
    d = collections.defaultdict(list)
    for r in rows:
        if r.get(key):
            d[r[key]].append(r)
    return d


def near_pairs(left, right, limit, wanted):
    """Pairs with difference-hash distance <= limit (found with a 4 x 16-bit band index), filtered by `wanted`."""
    bands = [collections.defaultdict(list) for _ in range(4)]
    vals = []
    for j, r in enumerate(right):
        v = int(r["dh"], 16) if r.get("dh") else None
        vals.append(v)
        if v is not None:
            for b in range(4):
                bands[b][(v >> (16 * b)) & 0xFFFF].append(j)
    same = left is right
    out, seen = [], set()
    for i, r in enumerate(left):
        if not r.get("dh"):
            continue
        v = int(r["dh"], 16)
        cand = set()
        for b in range(4):
            cand.update(bands[b].get((v >> (16 * b)) & 0xFFFF, ()))
        for j in cand:
            if same and j <= i:
                continue
            o = right[j]
            if r["sha256"] == o["sha256"] or (r.get("px") and r.get("px") == o.get("px")):
                continue
            d = bin(v ^ vals[j]).count("1")
            if d <= limit and wanted(r, o) and (i, j) not in seen:
                seen.add((i, j))
                out.append((d, r, o))
    return sorted(out, key=lambda t: t[0])


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def status_line(c):
    return "| %s | %s | %s | %s |" % (c["status"], c["check"], c["count"], c["detail"])


# ---------------------------------------------------------------- audit
def cmd_audit(a):
    header, rows = load(a.manifest)
    os.makedirs(a.output, exist_ok=True)
    rows = [r for r in rows if r.get("split") != "unlisted"]
    checks, drop = [], {}
    by_split = collections.Counter(r.get("split") or "none" for r in rows)
    ids = {s: {real_id(r) for r in rows if r.get("split") == s and real_id(r)} for s in ("train", "query", "gallery")}

    def add(status, check, count, detail):
        checks.append({"status": status if count else "PASS", "check": check, "count": count, "detail": detail})

    # 1. identical images under different identities
    groups = []
    for key, kind in (("sha256", "identical file"), ("px", "identical pixels, different file")):
        for h, g in group_by(rows, key).items():
            labels = {real_id(r) for r in g if real_id(r)}
            if len(labels) < 2:
                continue
            if key == "px" and any(len({real_id(r) for r in sg if real_id(r)}) == len(labels) for sg in group_by(g, "sha256").values()):
                continue  # the same collision is already reported as an identical file
            groups.append((kind, h, g, sorted(labels)))
    hit_ids = {i for _, _, _, labels in groups for i in labels}
    all_ids = {real_id(r) for r in rows if real_id(r)}
    write_csv(os.path.join(a.output, "cross_identity_duplicates.csv"), ["kind", "hash", "identities", "splits", "paths"],
              [(k, h, " ".join(l), " ".join(sorted({r.get("split") or "none" for r in g})), " ".join(r["path"] for r in g)) for k, h, g, l in groups])
    add("FAIL", "Identical image under two or more identities", len(groups),
        "%d of %d identities involved" % (len(hit_ids), len(all_ids)))
    for _, _, g, _ in groups:
        for r in g:
            if r.get("split") in EVAL:
                drop[r["path"]] = "test image whose content carries two or more identities"

    # 2. training / test leakage
    sha = group_by(rows, "sha256")
    leak = [(h, g) for h, g in sha.items() if any(r.get("split") == "train" for r in g) and any(r.get("split") in EVAL for r in g)]
    leak_test_ids = {real_id(r) for _, g in leak for r in g if r.get("split") in EVAL and real_id(r)}
    write_csv(os.path.join(a.output, "train_test_shared_images.csv"), ["sha256", "train_paths", "test_paths", "train_ids", "test_ids"],
              [(h, " ".join(r["path"] for r in g if r.get("split") == "train"), " ".join(r["path"] for r in g if r.get("split") in EVAL),
                " ".join(sorted({str(real_id(r)) for r in g if r.get("split") == "train"})),
                " ".join(sorted({str(real_id(r)) for r in g if r.get("split") in EVAL}))) for h, g in leak])
    add("FAIL", "Image present in both training and test", len(leak), "%d test identities have an image in training" % len(leak_test_ids))
    for _, g in leak:
        for r in g:
            if r.get("split") == "train":
                drop[r["path"]] = "training image identical to a test image"
    shared_labels = ids["train"] & (ids["query"] | ids["gallery"])
    add("FAIL", "Identity label present in both training and test", len(shared_labels), " ".join(sorted(map(str, shared_labels))[:12]))

    # 3. query / gallery copies and affected queries
    gal = collections.defaultdict(list)
    for r in rows:
        if r.get("split") == "gallery":
            gal[r["sha256"]].append(r)
    qsame = qother = 0
    affected = []
    gallery_ids = collections.defaultdict(set)
    for r in rows:
        if r.get("split") == "gallery" and real_id(r):
            gallery_ids[real_id(r)].add(r.get("cam"))
    queries = [r for r in rows if r.get("split") == "query"]
    scorable = [q for q in queries if real_id(q) and (gallery_ids.get(real_id(q), set()) - {q.get("cam")} or
                                                   (q.get("cam") is None and real_id(q) in gallery_ids))]
    scorable_set = {id(q) for q in scorable}
    for q in queries:
        twins = gal.get(q["sha256"], [])
        if any(real_id(t) == real_id(q) for t in twins):
            qsame += 1
        if any(real_id(t) and real_id(q) and real_id(t) != real_id(q) for t in twins):
            qother += 1
            affected.append(q)
    add("WARN", "Query image also in the gallery under the same identity", qsame, "ignored only if the protocol removes same-camera matches")
    add("FAIL", "Query image also in the gallery under another identity", qother,
        "Rank-1 cannot exceed %.2f%% if ties are broken against the query" % (100.0 * (1 - len([q for q in affected if id(q) in scorable_set]) / max(1, len(scorable)))) if scorable and affected else "")
    write_csv(os.path.join(a.output, "affected_queries.csv"), ["query_path", "query_id", "gallery_paths", "gallery_ids"],
              [(q["path"], real_id(q), " ".join(t["path"] for t in gal[q["sha256"]]), " ".join(sorted({str(real_id(t)) for t in gal[q["sha256"]]}))) for q in affected])
    noscore = len([q for q in queries if real_id(q)]) - len(scorable)
    add("WARN", "Labelled query without a gallery image of its identity in another camera", noscore, "cannot be scored")
    add("WARN", "Query without a usable identity label", sum(1 for q in queries if not real_id(q)), "junk or unparsed label in the query set")

    # 4. near-duplicate candidates (not verified; need a visual check)
    near = []
    if a.near >= 0:
        def wanted(x, y):
            xi, yi = real_id(x), real_id(y)
            cross_id = xi is not None and yi is not None and xi != yi
            cross_split = {x.get("split"), y.get("split")} & {"train"} and {x.get("split"), y.get("split")} & set(EVAL)
            return cross_id or bool(cross_split)
        near = near_pairs(rows, rows, a.near, wanted)
        write_csv(os.path.join(a.output, "near_duplicate_candidates.csv"), ["distance", "path_a", "id_a", "split_a", "path_b", "id_b", "split_b"],
                  [(d, x["path"], real_id(x), x.get("split"), y["path"], real_id(y), y.get("split")) for d, x, y in near])
    add("REVIEW", "Near-duplicate pairs across identities or across training and test (distance <= %d)" % a.near, len(near),
        "candidates only: look at them before drawing a conclusion")

    # 5. bookkeeping
    add("WARN", "Unreadable image", sum("error" in r for r in rows), "")
    add("WARN", "Image without a split", by_split.get("none", 0), "check the --split rules or list files")
    add("WARN", "Image without an identity label", sum(r.get("id") is None for r in rows), "check --id-regex")
    redundant = sum(len(g) - 1 for g in sha.values() if len(g) > 1 and len({(real_id(r), r.get("split")) for r in g}) == 1)
    add("INFO", "Repeated file within one identity and split", redundant, "harmless, inflates image counts")

    with open(os.path.join(a.output, "drop_list.txt"), "w", encoding="utf-8") as f:
        for p, why in sorted(drop.items()):
            f.write("%s\t%s\n" % (p, why))
    worst = "FAIL" if any(c["status"] == "FAIL" for c in checks) else ("WARN" if any(c["status"] in ("WARN", "REVIEW") for c in checks) else "PASS")
    summary = {"dataset": header["name"], "tool_version": VERSION, "images": len(rows), "splits": dict(by_split),
               "identities": {k: len(v) for k, v in ids.items()}, "result": worst, "checks": checks,
               "queries": len(queries), "scorable_queries": len(scorable), "drop_list_entries": len(drop)}
    with open(os.path.join(a.output, "audit.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    L = ["# Integrity audit: %s" % header["name"], "", "Result: **%s**" % worst, "",
         "%d images. Splits: %s. Identities: train %d, query %d, gallery %d." % (len(rows), dict(by_split), len(ids["train"]), len(ids["query"]), len(ids["gallery"])), "",
         "| Status | Check | Count | Detail |", "|---|---|---|---|"] + [status_line(c) for c in checks] + [
         "", "`drop_list.txt` lists %d images to leave out for a cleaned protocol." % len(drop), ""]
    with open(os.path.join(a.output, "AUDIT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n".join(L))
    if a.fail_on_fail and worst == "FAIL":
        sys.exit(1)


# ---------------------------------------------------------------- compare
def cmd_compare(a):
    ha, A = load(a.first)
    hb, B = load(a.second)
    os.makedirs(a.output, exist_ok=True)
    A = [r for r in A if r.get("split") != "unlisted"]
    B = [r for r in B if r.get("split") != "unlisted"]
    na, nb = ha["name"], hb["name"]
    result = {"first": na, "second": nb, "tool_version": VERSION, "images": {na: len(A), nb: len(B)}}
    for key, label in (("sha256", "identical_files"), ("px", "identical_pixels")):
        ga, gb = group_by(A, key), group_by(B, key)
        common = set(ga) & set(gb)
        result[label] = {"distinct": len(common), na + "_entries": sum(len(ga[h]) for h in common), nb + "_entries": sum(len(gb[h]) for h in common)}
    ga, gb = group_by(A, "sha256"), group_by(B, "sha256")
    common = set(ga) & set(gb)
    cross = collections.Counter()
    ids_touched = collections.defaultdict(set)
    pairs = collections.Counter()
    for h in common:
        for x in ga[h]:
            for sb in {y.get("split") or "none" for y in gb[h]}:
                cross[(x.get("split") or "none", sb)] += 1
                if real_id(x):
                    ids_touched[("a", x.get("split") or "none", sb)].add(real_id(x))
        for y in gb[h]:
            for sa in {x.get("split") or "none" for x in ga[h]}:
                if real_id(y):
                    ids_touched[("b", sa, y.get("split") or "none")].add(real_id(y))
        for x in ga[h]:
            for y in gb[h]:
                if real_id(x) and real_id(y):
                    pairs[(real_id(x), real_id(y))] += 1
    sizes_a = collections.Counter(r.get("split") or "none" for r in A)
    sizes_b = collections.Counter(r.get("split") or "none" for r in B)
    ida = {s: {real_id(r) for r in A if (r.get("split") or "none") == s and real_id(r)} for s in sizes_a}
    idb = {s: {real_id(r) for r in B if (r.get("split") or "none") == s and real_id(r)} for s in sizes_b}
    table = []
    for (sa, sb), n in sorted(cross.items()):
        table.append({"first_split": sa, "second_split": sb, "first_entries_shared": n, "first_split_size": sizes_a[sa],
                      "percent_of_first_split": round(100.0 * n / max(1, sizes_a[sa]), 2),
                      "first_identities_touched": len(ids_touched[("a", sa, sb)]), "first_identities": len(ida.get(sa, ())),
                      "second_identities_touched": len(ids_touched[("b", sa, sb)]), "second_identities": len(idb.get(sb, ()))})
    write_csv(os.path.join(a.output, "shared_images_by_split.csv"), list(table[0]) if table else ["first_split"], [list(t.values()) for t in table])
    leaks = [t for t in table if (t["first_split"] == "train") != (t["second_split"] == "train") and "none" not in (t["first_split"], t["second_split"])]
    # identities to remove from one training set to make the other test set unseen
    lists = {}
    for who, mine, other in (("a", na, nb), ("b", nb, na)):
        train_ids, test_ids = set(), set()
        for (w, sa, sb), s in ids_touched.items():
            my_split, their_split = (sa, sb) if w == "a" else (sb, sa)
            if w == who and my_split == "train" and their_split in EVAL:
                train_ids |= s
            if w == who and my_split in EVAL and their_split == "train":
                test_ids |= s
        lists["%s_training_identities_seen_in_%s_test" % (mine, other)] = sorted(map(str, train_ids))
        lists["%s_test_identities_seen_in_%s_training" % (mine, other)] = sorted(map(str, test_ids))
    for name, vals in lists.items():
        with open(os.path.join(a.output, re.sub(r"[^A-Za-z0-9._-]+", "_", name) + ".txt"), "w") as f:
            f.write("\n".join(vals) + ("\n" if vals else ""))
    write_csv(os.path.join(a.output, "shared_identity_pairs.csv"), [na + "_id", nb + "_id", "shared_images"],
              [(x, y, n) for (x, y), n in pairs.most_common()])
    near = []
    if a.near >= 0:
        near = near_pairs(A, B, a.near, lambda x, y: True)
        write_csv(os.path.join(a.output, "near_duplicate_candidates.csv"), ["distance", na + "_path", na + "_split", nb + "_path", nb + "_split"],
                  [(d, x["path"], x.get("split"), y["path"], y.get("split")) for d, x, y in near])
    worst = "FAIL" if leaks else ("WARN" if common else "PASS")
    result.update(result=worst, by_split=table, train_test_crossings=leaks, lists={k: len(v) for k, v in lists.items()},
                  identity_pairs=len(pairs), near_candidates=len(near))
    with open(os.path.join(a.output, "compare.json"), "w") as f:
        json.dump(result, f, indent=1)
    L = ["# Overlap check: %s and %s" % (na, nb), "", "Result: **%s**" % worst, "",
         "Identical files: %d distinct (%d entries in %s, %d in %s). Identical pixels: %d distinct." % (
             result["identical_files"]["distinct"], result["identical_files"][na + "_entries"], na, result["identical_files"][nb + "_entries"], nb,
             result["identical_pixels"]["distinct"]), "",
         "| %s split | %s split | Shared entries | Share of the %s split | %s identities touched | %s identities touched |" % (na, nb, na, na, nb), "|---|---|---|---|---|---|"]
    for t in table:
        flag = " **(training/test crossing)**" if t in leaks else ""
        L.append("| %s | %s%s | %d of %d | %.2f%% | %d of %d | %d of %d |" % (t["first_split"], t["second_split"], flag, t["first_entries_shared"],
                 t["first_split_size"], t["percent_of_first_split"], t["first_identities_touched"], t["first_identities"],
                 t["second_identities_touched"], t["second_identities"]))
    L += ["", "Identity lists written:"] + ["- %s: %d" % (k, len(v)) for k, v in lists.items()] + [
        "", "FAIL means that training on one dataset and testing on the other would test on images seen in training.",
        "Remove the listed training identities, or report scores separately for seen and unseen test identities.", ""]
    with open(os.path.join(a.output, "COMPARE.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n".join(L))
    if a.fail_on_fail and worst == "FAIL":
        sys.exit(1)


# ---------------------------------------------------------------- selftest
def cmd_selftest(a):
    from PIL import Image
    import random, shutil
    tmp = tempfile.mkdtemp(prefix="reid_audit_selftest_")
    rnd = random.Random(7)

    def img(path, seed, tweak=0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        r = random.Random(seed)
        im = Image.new("RGB", (32, 64))
        im.frombytes(bytes(r.randrange(256) for _ in range(32 * 64 * 3)))
        im = im.resize((64, 128), Image.BICUBIC)
        if tweak:
            im.putpixel((1, 1), (tweak, tweak, tweak))
        im.save(path, quality=95)

    A = os.path.join(tmp, "A")
    s = 0
    for pid in range(1, 7):
        for cam in (1, 2):
            for k in range(3):
                s += 1
                split = "bounding_box_train" if pid <= 3 else ("query" if k == 0 else "bounding_box_test")
                img("%s/%s/%04d_c%ds1_%06d_00.jpg" % (A, split, pid, cam, k), s)
    shutil.copy(A + "/bounding_box_test/0004_c1s1_000001_00.jpg", A + "/bounding_box_test/0005_c1s1_000009_00.jpg")   # label collision
    shutil.copy(A + "/bounding_box_train/0001_c1s1_000000_00.jpg", A + "/bounding_box_test/0006_c2s1_000009_00.jpg")  # leakage
    shutil.copy(A + "/query/0004_c1s1_000000_00.jpg", A + "/bounding_box_test/0005_c2s1_000008_00.jpg")               # affected query
    img(A + "/bounding_box_test/0006_c1s1_000007_00.jpg", 1, tweak=200)                                               # near copy of a training image
    B = os.path.join(tmp, "B")
    for pid in range(1, 4):
        for k in range(2):
            s += 1
            img("%s/bounding_box_train/%04d_c1s1_%06d_00.jpg" % (B, pid + 100, k), s)
    shutil.copy(A + "/bounding_box_test/0006_c1s1_000001_00.jpg", B + "/bounding_box_train/0101_c2s1_000005_00.jpg")  # B trains on A's test
    ns = argparse.Namespace
    for name, src in (("A", A), ("B", B)):
        cmd_fingerprint(ns(source=src, output=os.path.join(tmp, name + ".fp.gz"), name=name, preset="market", id_regex=None, camera_regex=None,
                           junk_id_regex=None, split=None, lists=None, workers=2, public=False, drop_unlisted=False, ids_per_split=False))
    cmd_audit(ns(manifest=os.path.join(tmp, "A.fp.gz"), output=os.path.join(tmp, "audit_A"), near=6, fail_on_fail=False))
    cmd_compare(ns(first=os.path.join(tmp, "A.fp.gz"), second=os.path.join(tmp, "B.fp.gz"), output=os.path.join(tmp, "cmp"), near=-1, fail_on_fail=False))
    au = {c["check"]: c for c in json.load(open(os.path.join(tmp, "audit_A", "audit.json")))["checks"]}
    cm = json.load(open(os.path.join(tmp, "cmp", "compare.json")))
    want = [("label collision", au["Identical image under two or more identities"]["count"] >= 2),
            ("training/test leakage", au["Image present in both training and test"]["count"] == 1),
            ("affected query", au["Query image also in the gallery under another identity"]["count"] == 1),
            ("near-duplicate candidate", any(k.startswith("Near-duplicate") and c["count"] >= 1 for k, c in au.items())),
            ("cross-dataset crossing", cm["result"] == "FAIL" and cm["lists"]["A_test_identities_seen_in_B_training"] == 1
             and cm["lists"]["B_training_identities_seen_in_A_test"] == 1)]
    print("\nSELFTEST")
    for name, ok in want:
        print("  %-28s %s" % (name, "found" if ok else "MISSED"))
    shutil.rmtree(tmp, ignore_errors=True)
    if not all(ok for _, ok in want):
        sys.exit("SELFTEST FAILED")
    print("SELFTEST PASSED")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version="reid-audit " + VERSION)
    sub = p.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fingerprint", help="hash a dataset folder or ZIP")
    f.add_argument("source"); f.add_argument("-o", "--output", required=True); f.add_argument("--name")
    f.add_argument("--preset", choices=sorted(PRESETS), default="market")
    f.add_argument("--id-regex", help="regular expression on the file name; group 1 is the identity")
    f.add_argument("--camera-regex", help="group 1 is the camera")
    f.add_argument("--junk-id-regex", help="identities that are distractors or unlabelled")
    f.add_argument("--split", action="append", help="split=text, e.g. train=bounding_box_train; first rule whose text occurs in the folder path wins")
    f.add_argument("--lists", action="append", help="split=listfile[@subdir]; lines 'path [identity [camera]]'. Replaces the --split rules")
    f.add_argument("--ids-per-split", action="store_true", help="identity numbers restart in the test set (e.g. MSMT17 V1 lists)")
    f.add_argument("--drop-unlisted", action="store_true", help="with --lists: leave out images that no list names")
    f.add_argument("--public", action="store_true", help="leave out file paths (for a fingerprint file released with the dataset)")
    f.add_argument("--workers", type=int, default=max(1, min(16, (os.cpu_count() or 2) - 1)))
    f.set_defaults(func=cmd_fingerprint)
    u = sub.add_parser("audit", help="check one fingerprint file")
    u.add_argument("manifest"); u.add_argument("-o", "--output", required=True)
    u.add_argument("--near", type=int, default=6, help="difference-hash distance for near-duplicate candidates; -1 turns it off")
    u.add_argument("--fail-on-fail", action="store_true", help="exit with status 1 if a check fails")
    u.set_defaults(func=cmd_audit)
    c = sub.add_parser("compare", help="check two fingerprint files against each other")
    c.add_argument("first"); c.add_argument("second"); c.add_argument("-o", "--output", required=True)
    c.add_argument("--near", type=int, default=-1); c.add_argument("--fail-on-fail", action="store_true")
    c.set_defaults(func=cmd_compare)
    t = sub.add_parser("selftest", help="plant faults in a small synthetic dataset and confirm they are found")
    t.set_defaults(func=cmd_selftest)
    a = p.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
