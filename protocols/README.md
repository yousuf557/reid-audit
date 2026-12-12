# Protocols

Lists of images or identities to leave out. One entry per line.

## PRAI-1581

File names as in `images/` of the release. The official split is the one in
`partitions.pkl` (19,523 training images, 4,680 queries, 15,258 gallery images).

| File | Entries | Content |
|---|---|---|
| `prai1581/drop_query.txt` | 246 | queries whose bytes also occur under another identity |
| `prai1581/drop_gallery.txt` | 783 | gallery images whose bytes also occur under another identity |
| `prai1581/affected_queries.txt` | 120 | queries with a byte-identical gallery image of another identity (subset of `drop_query.txt`) |
| `prai1581/drop_train.txt` | 452 | training images byte-identical to a test image |

Cleaned test set: 4,434 queries and 14,475 gallery images. Training set without the
leaked images: 19,071 images.

## MSMT17 V1

Paths relative to the dataset root. The training set is `list_train.txt` plus
`list_val.txt` (32,621 images); the test set has 11,659 queries and 82,161 gallery
images.

| File | Entries | Content |
|---|---|---|
| `msmt17/drop_query.txt` | 102 | queries whose bytes also occur under another identity |
| `msmt17/drop_gallery.txt` | 677 | gallery images whose bytes also occur under another identity |
| `msmt17/affected_queries.txt` | 64 | queries with a byte-identical gallery image of another identity (subset of `drop_query.txt`) |
| `msmt17/drop_train.txt` | 230 | training images byte-identical to a test image |

Cleaned test set: 11,557 queries and 81,484 gallery images.

## AG-ReID.v1 and AG-ReID.v2

Identities are written as in the file names, person + session + altitude
(`P0002T04041A0`), which is the key of the official loaders.

| File | Entries | Content |
|---|---|---|
| `agreid/v2_train_ids_in_v1_test.txt` | 127 | v2 training identities with an image in the v1 test folders |
| `agreid/v1_test_ids_in_v2_train.txt` | 127 | v1 test identities with an image in the v2 training folder |
| `agreid/v1_train_ids_in_v2_test.txt` | 65 | v1 training identities with an image in the v2 test folders |
| `agreid/v2_test_ids_in_v1_train.txt` | 65 | v2 test identities with an image in the v1 training folder |
| `agreid/experiment_removed_disjoint.txt` | 128 | identities removed from v2 training for the disjoint setting of the paper: the 127 above and the unlabelled `P0000T02140A0` |
| `agreid/experiment_removed_control.txt` | 128 | identities removed from v2 training for the size-matched control |

To test a v2-trained model on v1 without overlap, remove
`v2_train_ids_in_v1_test.txt` from the v2 training set, or report the v1 test
identities in `v1_test_ids_in_v2_train.txt` separately from the others.

## Applying a drop list

```python
drop = set(open("protocols/prai1581/drop_query.txt").read().split())
query = [name for name in query if name not in drop]
```
