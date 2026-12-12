# Fingerprint files

Public fingerprint files (no file names, no pixels), made in December 2026 with
reid-audit 1.0.1 (PRAI-1581: 1.0.3). The identity, camera and split of every image are as the dataset
defines them.

| File | Dataset | Images | Rules | SHA-256 of the file |
|---|---|---|---|---|
| `market1501.fp.gz` | Market-1501 | 36,036 | `--preset market`; `gt_bbox` left out | `e58cfdf9c2e78a225e8a6029d2e5ec11b94703eb3e02bee0c7387d4048f1c942` |
| `msmt17_v1.fp.gz` | MSMT17 V1 | 126,441 | list files, `--ids-per-split`; training = `list_train.txt` + `list_val.txt` | `b1dcccc6d55632a92c65c90c98fff3b7a188fe1d1e2d14573cdeeabcf370f65a` |
| `prai1581.fp.gz` | PRAI-1581 | 39,461 | split of `partitions.pkl` as list files | `77f87eea383df4d8f2d791a7cd73c13adcdc43370d4ae7827a703999b87b06c7` |
| `agreid_v1.fp.gz` | AG-ReID.v1 | 23,940 | `--preset agreid` | `d3ff993437da6df357547f937bf57efaa50ca38ce18438bc14be9285390e8f21` |
| `agreid_v2.fp.gz` | AG-ReID.v2 | 100,502 | `--preset agreid` | `c3e893b83d334fb775b4a53c44bf7356b1b6dcb05257f08274f44ae9bc290616` |

The Market-1501, MSMT17 and AG-ReID.v1 files were written with file paths and
converted with `scripts/strip_paths.py`; the AG-ReID.v2 file was written with
`--public`.

PRAI-1581 keeps its split in `partitions.pkl`. Its file was made by writing the split
as list files first:

```bash
python scripts/prai1581_lists.py PRAI-1581.zip lists/
```

The script prints the `fingerprint` command to run next.
