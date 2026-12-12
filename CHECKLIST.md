# Release checklist for a re-identification dataset

Before release

- [ ] Fingerprint the release and run `audit`. No FAIL.
- [ ] Every REVIEW pair has been looked at.
- [ ] Image, identity and split totals in `AUDIT.md` match the paper and the README.
- [ ] The identity key is stated in the README (which parts of the file name make an identity) and matches the loader.
- [ ] Unlabelled and distractor images have a documented label and are not in the query set.
- [ ] Any step that builds the split is seeded and gives the same file lists on every run. Publish the lists.
- [ ] Run `compare` against every earlier release from the same recordings and against the datasets the images were taken from. No training/test crossing, or the crossing is documented with the identity lists.

With the release

- [ ] Publish the fingerprint file (`--public`), its SHA-256, and the tool version.
- [ ] Publish the split lists as text files.

When combining or crossing datasets (multi-dataset training, pre-training, cross-dataset tests)

- [ ] Run `compare` for every training/test pair.
- [ ] Remove the listed training identities, or report scores separately for seen and unseen test identities.

When reporting on a benchmark with known faults

- [ ] State whether the official or a cleaned protocol was used, and give the drop list.
