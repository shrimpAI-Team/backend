"""Fit a stricter black-gill threshold on tiger-shrimp validation images."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

from evaluate_disease_pilot import metrics
from train_published_disease import ROOT, validate
from train_species_black_gill import DATA, digest
from train_tiger_signs import NAMES, extract, margins, predict


def calibrate(base, output):
    torch.set_num_threads(4)
    base_report_path = base / 'report.json'
    report = json.loads(base_report_path.read_text())
    head_path = base / 'signs_head.npz'
    checkpoint = ROOT / report['feature_checkpoint']
    for path, field in ((head_path, 'head_sha256'), (checkpoint, 'feature_checkpoint_sha256'),
                        (DATA / 'manifest.json', 'source_manifest_sha256')):
        if digest(path) != report[field]:
            raise ValueError(f'Hash mismatch: {path}')
    rotations = report['feature_pooling'] is not None
    rows = [row for row in validate(DATA) if row['species'] == report['species']]
    validation = [row for row in rows if row['split'] == 'val']
    test = [row for row in rows if row['split'] == 'test']
    with np.load(head_path) as artifact:
        head = dict(artifact)
    previous_threshold = float(head['black_gill_margin'])
    output.mkdir(parents=True, exist_ok=False)
    model = YOLO(str(checkpoint))

    def logits(subset, filename):
        embeddings = extract(model, subset, report['feature_layer'], output / filename, rotations)
        normalized = np.clip((embeddings - head['mean']) / head['scale'], -8, 8)
        return normalized @ head['weight'] + head['bias']

    val_logits = logits(validation, 'val_features.npy')
    negatives = np.array([row['label'] != 'black_gill' for row in validation])
    # Predictions require a strict greater-than margin. This is the smallest
    # allowed threshold that blocks every validation negative.
    threshold = max(previous_threshold, float(margins(val_logits)[negatives].max()))
    selection = dict(previous_margin=previous_threshold, selected_margin=threshold,
                     rule='Smallest margin at least as strict as the previous one with zero validation false positives.',
                     previous_validation=metrics(predict(validation, val_logits, previous_threshold), NAMES),
                     calibrated_validation=metrics(predict(validation, val_logits, threshold), NAMES))
    (output / 'selection.json').write_text(json.dumps(selection, indent=2))
    target = output / 'signs_head.npz'
    np.savez(target, **dict(head, black_gill_margin=threshold))

    test_logits = logits(test, 'old_test_features.npy')
    previous = predict(test, test_logits, previous_threshold)
    if previous != report['old_test_regression']['tiger_signs']['predictions']:
        raise ValueError('Recomputed original predictions differ from the base report')
    calibrated = predict(test, test_logits, threshold)
    comparison = dict(previous=dict(metrics=metrics(previous, NAMES), predictions=previous),
                      calibrated=dict(metrics=metrics(calibrated, NAMES), predictions=calibrated))
    result = {key: report[key] for key in ('status', 'species', 'classes', 'counts', 'source_manifest_sha256',
                                            'feature_checkpoint', 'feature_checkpoint_sha256', 'feature_layer',
                                            'preprocessing', 'feature_pooling', 'decision_rule', 'limitation')}
    result.update(base_report_sha256=digest(base_report_path), base_head_sha256=digest(head_path),
                  head_sha256=digest(target), selection=selection, old_test_regression=comparison)
    (output / 'report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps({name: item['metrics'] for name, item in comparison.items()}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    calibrate(args.base, args.output)
