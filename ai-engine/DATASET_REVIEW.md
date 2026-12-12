# Dataset review — 2026-11-07

The model classifies eight visual/commercial groups, not eight exact biological
species. The lobster, mantis shrimp, Metapenaeus and crayfish classes combine
multiple species. Prediction metadata now describes these groups accordingly.

## Prepared internal dataset

Local output: `datasets_curated_v1/`. Original `datasets/` is unchanged.

| Split | Images |
| --- | ---: |
| Train | 1124 |
| Validation | 241 |
| Test | 241 |
| Quarantine | 23 |

Of 1629 classification images, 17 decoded-pixel duplicates were excluded and
6 images in 3 conflicting-label groups were quarantined. Nineteen groups spanned
the original train/validation split, including near duplicates. All images were
readable. Disease and experimental crawler folders were excluded from this audit.

Conflict files (the contact sheet was visually inspected):

| Group | Conflicting original files |
| --- | --- |
| 00254 | `train/the_chan_trang/tomthe04.webp`, `train/tom_su/Tomsu9.webp` |
| 00278 | `train/the_chan_trang/tomthe27.jpg`, `train/tom_su/Tomsu53.jpg` |
| 00452 | `train/tom_cang_xanh/tomcangxanh07.jpg`, `train/tom_su/Tomsu23.jpg` |

The images in each pair show the same image content. Neither label was assumed
correct. Obtain a verified label before reintroducing either image in a new version.

`manifest.json` records original paths, hashes, group assignments and final split.
`summary.json` records counts and limitations. `review_conflicts/` and `review_all/`
contain contact sheets, labelled with manifest image IDs, for human label review.
Semantic labels remain marked `pending`; image matching does not verify species.

## Reproduction and constraints

```powershell
.\venv\Scripts\python.exe scripts/prepare_dataset.py --output datasets_curated_v2
.\venv\Scripts\python.exe scripts/test_prepare_dataset.py
```

Preparation groups decoded-pixel duplicates, perceptually similar images
(63-bit DCT hash distance <=6 AND difference-hash distance <=8), and identical
recorded source URLs before assigning approximately 70/15/15 by class with seed 42.
Identical pixels are retained once; near duplicates remain together. Output paths
must be new: existing versions cannot be overwritten by the preparation script.

Legacy source/observation IDs were not saved. Different photographs of one animal
or from the same website may still cross splits. Perceptual hashes can also miss
crops or merge similar images. This is not a guarantee of source independence.
New crawler downloads now save URL/hash sidecars and use research-grade
iNaturalist observations; this still does not replace label review.

The current model has already seen the old pool. Do not report its score on this
new test split as an unseen-test result. Retrain from the base classifier first,
using train/validation only, then evaluate test once after choosing the model.
Do not tune on test or append new crawler images to this frozen output.
Collect a separate external test set from actual deployment cameras/farms.

## Next training stage (not run during this review)

After reviewing labels, start a fresh run against the curated dataset:

```powershell
.\venv\Scripts\python.exe scripts/train.py --data datasets_curated_v1 --output models/species_curated_v1 --epochs 30 --batch 16
```

This writes a new checkpoint under `models/species_curated_v1/`; it does not
replace the production `models/shrimp_model_best.pt`. Compare per-class metrics,
especially whiteleg, tiger and Metapenaeus groups, before promoting a checkpoint.
