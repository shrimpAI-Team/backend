"""Train a separate binary visual-sign classifier for each annotated species."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

from evaluate_disease_pilot import metrics
from improve_black_gill import features, weights
from train_published_disease import ROOT, validate


POSITIVE = {'black_gill', 'black_gill_white_spot_like'}
NAMES = {0: 'other_source_label', 1: 'black_gill'}
DATA = ROOT / 'disease_data/curated_v1'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binary(label):
    return NAMES[int(label in POSITIVE)]


def prediction(row, label):
    return dict(path=row['path'], actual=row['label'], predicted=label)


def score_rows(rows, logits, threshold):
    return [prediction(row, NAMES[int(logit >= threshold)])
            for row, logit in zip(rows, logits, strict=True)]


def baseline(version, test, map_label=binary, names=NAMES):
    folder = ROOT / f'models/disease_published_v{version}'
    artifact = json.loads((folder / 'report.json').read_text())
    detail_path = folder / 'heldout_detail.json'
    if artifact['manifest_sha256'] != digest(DATA / 'manifest.json'):
        raise ValueError(f'v{version} refers to a different split manifest')
    if artifact['checkpoint_sha256'] != digest(folder / 'visual_signs_best.pt'):
        raise ValueError(f'v{version} checkpoint hash mismatch')
    saved = json.loads(detail_path.read_text())['predictions']
    by_path = {row['path']: row for row in saved}
    predictions = []
    for row in test:
        original = by_path[row['path']]
        if map_label(original['actual']) != row['label'] or original['source'] != row['source']:
            raise ValueError(f'v{version} test label mismatch for {row["path"]}')
        predictions.append(prediction(row, map_label(original['predicted'])))
    return dict(metrics=metrics(predictions, names), predictions=predictions,
                checkpoint_sha256=artifact['checkpoint_sha256'], predictions_sha256=digest(detail_path))


def fit(x, target, sample_weight, penalty):
    weight = torch.zeros(x.shape[1], requires_grad=True)
    bias = torch.zeros((), requires_grad=True)
    optimizer = torch.optim.LBFGS([weight, bias], max_iter=120, line_search_fn='strong_wolfe')

    def closure():
        optimizer.zero_grad()
        errors = torch.nn.functional.binary_cross_entropy_with_logits(x @ weight + bias, target, reduction='none')
        loss = (errors * sample_weight).sum() + penalty * weight.square().sum() / 2
        loss.backward()
        return loss

    optimizer.step(closure)
    return weight.detach().numpy(), bias.detach().numpy()


def train(species, output):
    torch.set_num_threads(4)
    rows = [dict(row, label=binary(row['label'])) for row in validate(DATA)
            if row.get('species') == species]
    splits = {split: [row for row in rows if row['split'] == split]
              for split in ('train', 'val', 'test')}
    for split, subset in splits.items():
        if {row['label'] for row in subset} != set(NAMES.values()):
            raise ValueError(f'{species}: both binary labels are required in {split}')
    training, validation, test = (splits[split] for split in ('train', 'val', 'test'))
    output.mkdir(parents=True, exist_ok=False)
    checkpoint = ROOT / 'yolov8n-cls.pt'
    model = YOLO(str(checkpoint))
    layer = len(model.model.model) - 2
    augmented = training + [dict(row, variant='flip') for row in training]
    train_features = features(model, augmented, DATA, layer, output / 'train_features.npy')
    val_features = features(model, validation, DATA, layer, output / 'val_features.npy')
    mean = train_features.mean(0)
    scale = np.maximum(train_features.std(0), .05)

    def normalize(embeddings):
        return np.clip((embeddings - mean) / scale, -8, 8)

    x = torch.from_numpy(normalize(train_features))
    v = normalize(val_features)
    target = torch.tensor([float(row['label'] == 'black_gill') for row in augmented])
    sample_weight = torch.from_numpy(weights(augmented))
    candidates = []
    parameters = {}
    for penalty in (.01, .1, 1.):
        weight, bias = fit(x, target, sample_weight, penalty)
        parameters[penalty] = weight, bias
        for threshold in (0., -.5, .5, -1., 1.):
            validation_metrics = metrics(score_rows(validation, v @ weight + bias, threshold), NAMES)
            candidates.append(dict(l2=penalty, logit_threshold=threshold, metrics=validation_metrics))

    selection = max(candidates, key=lambda item: (
        item['metrics']['macro_recall'], item['metrics']['per_class']['black_gill']['recall'],
        -abs(item['logit_threshold']),
    ))
    weight, bias = parameters[selection['l2']]
    threshold = selection['logit_threshold']
    head_path = output / 'binary_head.npz'
    np.savez(head_path, mean=mean, scale=scale, weight=weight, bias=bias, logit_threshold=threshold)
    (output / 'selection.json').write_text(json.dumps(selection, indent=2))

    t = normalize(features(model, test, DATA, layer, output / 'old_test_features.npy'))
    predictions = score_rows(test, t @ weight + bias, threshold)
    comparison = {'v2': baseline(2, test), 'v3': baseline(3, test),
                  'species_model': dict(metrics=metrics(predictions, NAMES), predictions=predictions)}
    counts = {split: {name: sum(row['label'] == name for row in subset) for name in NAMES.values()}
              for split, subset in splits.items()}
    report = dict(status='research_only_not_deployed', species=species, counts=counts, classes=NAMES,
                  positive_source_labels=sorted(POSITIVE), source_manifest_sha256=digest(DATA / 'manifest.json'),
                  feature_checkpoint=checkpoint.name, feature_checkpoint_sha256=digest(checkpoint),
                  feature_layer=layer, head_sha256=digest(head_path),
                  preprocessing='exif_rgb_letterbox_224_gray114_then_embed', train_augmentation='horizontal_flip',
                  selection=selection, validation_candidates=candidates, old_test_regression=comparison,
                  limitation='Previously used test with source labels and unverified individual independence.')
    (output / 'report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({name: result['metrics'] for name, result in comparison.items()}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--species', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.species in {'not_annotated', 'not_verified', ''}:
        parser.error('--species must name an annotated species')
    train(args.species, args.output)
