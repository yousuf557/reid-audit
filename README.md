# reid-audit

Integrity checks for person re-identification datasets: identical images under
different identities, images shared by training and test, query images that also
sit in the gallery, and overlap between two datasets or two releases of a dataset.

The tool is one file, `reid_audit.py`, and needs Python 3.8+ and Pillow.

This repository also contains the fingerprint files and cleaned protocols of the paper
*How Clean Are Aerial Person Re-Identification Benchmarks? Label Collisions, Split
Leakage and Cross-Release Overlap* (under review).

## Usage

```bash
python reid_audit.py selftest

python reid_audit.py fingerprint /data/Market-1501 -o market.fp.gz --preset market
python reid_audit.py audit market.fp.gz -o audit_market

python reid_audit.py fingerprint /data/AG-ReID    -o agv1.fp.gz --preset agreid --name AG-ReID.v1
python reid_audit.py fingerprint /data/AG-ReID.v2 -o agv2.fp.gz --preset agreid --name AG-ReID.v2
python reid_audit.py compare agv1.fp.gz agv2.fp.gz -o overlap_v1_v2
```

`fingerprint` reads a folder or a ZIP file. `audit` and `compare` read fingerprint
files only, so they run without the images.

### Fingerprint file

A gzip text file with one header line and one line per image:

| Field | Meaning |
|---|---|
| `sha256` | hash of the file bytes |
| `px` | hash of the decoded RGB pixels and the image size (finds re-saved copies) |
| `dh` | 64-bit difference hash (near-duplicate candidates) |
| `split`, `id`, `cam` | split, identity and camera as the dataset defines them |
| `path` | relative path; left out with `--public` |

The file contains no pixels, and with `--public` no file names. It can be released
next to a dataset whose images are under a licence, and anyone who holds another
dataset can run `compare` against it.

### Dataset layouts

| Layout | Options |
|---|---|
| Market-1501, DukeMTMC-reID, CUHK03-NP, MSMT17 in Market layout | `--preset market` (skips `gt_bbox` and `gt_query`) |
| AG-ReID.v1, AG-ReID.v2 (identity = person + session + altitude) | `--preset agreid` |
| Identity and camera in the file name | `--preset plain --id-regex '...' --camera-regex '...' --split train=... --split query=... --split gallery=...` |
| Split given by list files (`path [identity [camera]]` per line) | `--preset plain --lists train=list_train.txt@train --lists query=list_query.txt@test --lists gallery=list_gallery.txt@test` |

`--split train=bounding_box_train` assigns an image to `train` when that text occurs
in its folder path; the first matching rule wins. `--ids-per-split` is for lists whose
identity numbers restart in the test set (MSMT17 V1). `--junk-id-regex` marks
distractor or unlabelled identities. For protocols that are subsets of the folders
(the AG-ReID.v2 `exp*.txt` files), fingerprint once per protocol with `--lists` and
`--drop-unlisted`.

### audit

| Status | Check |
|---|---|
| FAIL | Identical image under two or more identities |
| FAIL | Image present in both training and test |
| FAIL | Identity label present in both training and test |
| FAIL | Query image also in the gallery under another identity (gives a Rank-1 ceiling) |
| WARN | Query image also in the gallery under the same identity |
| WARN | Labelled query that cannot be scored; query without a usable label |
| REVIEW | Near-duplicate pairs across identities or across training and test |
| INFO | Repeated file within one identity and split |

Output: `AUDIT.md`, `audit.json`, `cross_identity_duplicates.csv`,
`train_test_shared_images.csv`, `affected_queries.csv`,
`near_duplicate_candidates.csv`, `drop_list.txt`.

`drop_list.txt` lists the test images whose content carries two or more identities
and the training images identical to a test image.

Near-duplicate pairs come from the 64-bit hash alone and are not verified. On
Market-1501 the hash proposes 161 pairs and none survives a pixel comparison, so
look at the pairs before drawing a conclusion.

### compare

Reports the shared images for every pair of splits, with the share of each split and
the identities involved. A pair that joins the training set of one dataset with the
test set of the other is a crossing, and the result is FAIL.

Output: `COMPARE.md`, `compare.json`, `shared_images_by_split.csv`,
`shared_identity_pairs.csv` and four identity lists such as
`B_training_identities_seen_in_A_test.txt`. Removing those identities from B's
training set makes A's test set unseen.

### Exit status

```bash
python reid_audit.py audit dataset.fp.gz -o audit --fail-on-fail
python reid_audit.py compare new.fp.gz earlier_release.fp.gz -o overlap --fail-on-fail
```

Both exit with status 1 on any FAIL.

## Data from the paper

`fingerprints/` holds public fingerprint files of Market-1501, MSMT17 V1, PRAI-1581,
AG-ReID.v1 and AG-ReID.v2. Running the tool on them reproduces the counts of the paper:

```bash
python reid_audit.py audit fingerprints/msmt17_v1.fp.gz -o audit_msmt17 --near -1
python reid_audit.py compare fingerprints/agreid_v1.fp.gz fingerprints/agreid_v2.fp.gz -o overlap
```

| Dataset | Images | Identical image under two identities | Training/test groups | Affected queries | Rank-1 ceiling |
|---|---|---|---|---|---|
| Market-1501 | 36,036 | 0 | 0 | 0 | |
| MSMT17 V1 | 126,441 | 516 | 230 | 64 | 99.45% |
| PRAI-1581 | 39,461 | 924 | 451 | 120 | 97.47% |
| AG-ReID.v1 | 23,940 | 0 | 0 | 0 | |
| AG-ReID.v2 | 100,502 | 102 | 53 | 0 | |

In PRAI-1581 the 451 training/test groups are 452 training files; one image is stored
twice in the training set. Between the AG-ReID releases, 6,274 of 10,353 v1 gallery images and 1,187 of 2,033
v1 query images are v2 training images.

`protocols/` holds the lists of images to leave out for the cleaned PRAI-1581 and
MSMT17 protocols and the identity lists for an overlap-free test across the AG-ReID
releases. See `protocols/README.md`.

`CHECKLIST.md` is a release checklist for new datasets.

## Limits

- Exact checks find byte-identical and pixel-identical copies. Crops of the same
  frame that differ by a few pixels are only candidates under `--near`.
- The tool cannot tell whether two different images show the same person. Identity
  leakage without a shared image needs a visual review.
- A wrong `--id-regex` or split rule gives wrong counts. Compare the image, split and
  identity totals at the top of `AUDIT.md` with the dataset's documentation.

## License

MIT. The fingerprint files and lists describe third-party datasets; the datasets
themselves are not part of this repository and remain under their own terms.
