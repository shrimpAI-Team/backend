# Segmentation pilot_v1 — evaluation after training

The checkpoint was created successfully, but it is not ready for application use.
Production species classification was not changed. The frozen test split was not
evaluated or used for selecting settings during this investigation.

Checkpoint SHA256:
`126d85425fbdffc637af1fefa34247aa8a216651a379832af6641f6b10cd565c`.

## Validation: five images, five labelled instances

| Metric | Result |
| --- | ---: |
| Box mAP50 | 51.37% |
| Box mAP50-95 | 24.56% |
| Mask mAP50 | 52.87% |
| Mask mAP50-95 | 19.45% |
| Exact count accuracy at confidence 0.5 | 0/5 |
| Mean absolute count error | 1.0 shrimp/image |
| Mean signed count error | -1.0 shrimp/image |

At the fixed counting threshold of 0.5, all validation images had zero predicted
instances. AP measures ranking/localization over confidence thresholds; a nonzero
AP does not mean the model produces usable detections at the operating threshold.
These are internal metrics against assistant-reviewed approximate polygons, not
expert-verified physical measurement or deployment accuracy.

Raw reports and validation images are in
`models/segmentation_pilot_v1/validation_evaluation/`.

## Diagnostic probes

One training sample, one validation sample and one multi-shrimp image outside the
pilot were predicted at confidence 0.001 with at most five detections, solely to
inspect the scores/masks. Maximum confidence was only 1.31%, 1.32% and 1.35%
respectively. Several masks included background, antennae or duplicate parts.
These low-threshold probes are not a new recommended operating threshold and
are not an independent accuracy evaluation. Outputs are under
`models/segmentation_pilot_v1/diagnostics/`.

The saved training CSV's highest mask mAP50/mAP50-95 occurred at epoch 1; subsequent
training did not improve those recorded maxima. This and low scores even on the
inspected training sample warrant checking training convergence/head adaptation
and dataset quality. The evidence does not establish a single root cause.

## Decision and next work

- Do not deploy this checkpoint, lower the production threshold to 0.001, or turn
  on size/weight/health/uniformity outputs.
- Keep the species classifier serving normally.
- Review annotation quality and training adaptation on the training/validation
  splits. Do not repeatedly inspect the frozen test to improve this model.
- Prepare a broader next dataset with real-camera examples, multiple separated
  instances per image and confirmed negatives; preserve capture-group splits.
- After a revised training run, require visually plausible masks and acceptable
  count errors on validation before performing the final held-out evaluation.

The current 23-image training split contains single-instance positives only. It
was a pipeline pilot, not sufficient evidence for multi-shrimp counting readiness.
