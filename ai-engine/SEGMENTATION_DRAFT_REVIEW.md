# Assistant polygon draft review — 2026-11-07

All 90 images in `segmentation/annotation_batch_001` were visually screened.
Twenty-four single-instance images received assistant-drawn polygon drafts.
Draft overlays were inspected and three polygons were refined after inspection.
The other 66 images remain unlabelled: they include crowded, occluded, cropped,
small, blurred and otherwise more complex examples; not all are unusable.

Artifacts inside the batch's `assistant_drafts/` directory:

- `draft_report.json`: exact list of the 24 annotated images and their draft status.
- `overlay_sheet_1.jpg`, `overlay_sheet_2.jpg`: all 24 overlays for inspection.
- `preview_examples.jpg`: four examples, explicitly marked draft.
- `draft_annotations_24.zip`: images, YOLO polygon labels, overlays and draft notice.
- `annotation_manifest.before_assistant.csv`: original CSV before draft notes.

Labels are written to `labels/` in the original batch; image bytes were not edited.
`reviewed` remains blank, `confirmed_empty=no`, and notes explicitly identify the
assistant origin and pending human confirmation. None are certified ground truth.
Unlabelled images are not silently treated as negatives or automatically excluded.

The current batch intentionally cannot build a training dataset until reviewers
confirm labels and explicitly decide which remaining images to annotate or exclude.
Check anatomical boundaries (especially translucent margins, rostra, tail fans),
foreground/background inclusion and truncation at image edges. These polygons are
visual approximations; automated polygon validity is not segmentation accuracy.

`scripts/draw_annotation_drafts.py` reproduces only these image-specific drafts
against this exact batch ordering. It refuses to overwrite existing labels and
does not auto-label unseen images. See `SEGMENTATION_GUIDE.md` for the full process.
