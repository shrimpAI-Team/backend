"""Train four tiger-shrimp visual labels with a validation-only black-gill gate."""

import argparse
import itertools
import json
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

from evaluate_disease_pilot import metrics
from improve_black_gill import features, weights
from train_published_disease import ROOT, validate
from train_species_black_gill import DATA, baseline, digest, prediction


NAMES = {0: 'black_gill', 1: 'white_spot_like', 2: 'yellow_head_like', 3: 'no_visible_target_sign'}
LABELS = {label: index for index, label in NAMES.items()}
BLACK_GILL_FALSE_POSITIVE_CAP = .01


def map_baseline(label):
    return 'black_gill' if label == 'black_gill_white_spot_like' else label


def fit(x, target, sample_weight, penalty):
    weight = torch.zeros((x.shape[1], len(NAMES)), requires_grad=True)
    bias = torch.zeros(len(NAMES), requires_grad=True)
    optimizer = torch.optim.LBFGS([weight, bias], max_iter=120, line_search_fn='strong_wolfe')

    def closure():
        optimizer.zero_grad()
        errors = torch.nn.functional.cross_entropy(x @ weight + bias, target, reduction='none')
        loss = (errors * sample_weight).sum() + penalty * weight.square().sum() / 2
        loss.backward()
        return loss

    optimizer.step(closure)
    return weight.detach().numpy(), bias.detach().numpy()


def margins(logits):
    return logits[:, 0] - logits[:, 1:].max(axis=1)


def predict(rows, logits, threshold):
    other_class = logits[:, 1:].argmax(axis=1) + 1
    indices = np.where(margins(logits) > threshold, 0, other_class)
    return [prediction(row, NAMES[index]) for row, index in zip(rows, indices, strict=True)]


def extract(model, rows, layer, path, rotations):
    if not rotations:
        return features(model, rows, DATA, layer, path)
    views = [dict(row, rotation=angle) for row in rows for angle in (0, 90, 180, 270)]
    embeddings = features(model, views, DATA, layer, path)
    embeddings = embeddings.reshape(len(rows), 4, -1)
    pooled = np.concatenate((embeddings.mean(axis=1), embeddings.max(axis=1)), axis=1)
    np.save(path, pooled)
    return pooled


def train(output, rotations=False, false_positive_rate_cap=BLACK_GILL_FALSE_POSITIVE_CAP,
          confusable_negative_weights=(1.,)):
    torch.set_num_threads(4)
    rows = [row for row in validate(DATA) if row['species'] == 'tom_su']
    splits = {split: [row for row in rows if row['split'] == split]
              for split in ('train', 'val', 'test')}
    for split, subset in splits.items():
        if {row['label'] for row in subset} != set(LABELS):
            raise ValueError(f'Expected all four tiger-shrimp labels in {split}')
    training, validation, test = (splits[split] for split in ('train', 'val', 'test'))

    output.mkdir(parents=True, exist_ok=False)
    checkpoint = ROOT / 'yolov8n-cls.pt'
    model = YOLO(str(checkpoint))
    layer = len(model.model.model) - 2
    augmented = training + [dict(row, variant='flip') for row in training]
    train_features = extract(model, augmented, layer, output / 'train_features.npy', rotations)
    val_features = extract(model, validation, layer, output / 'val_features.npy', rotations)
    mean = train_features.mean(0)
    scale = np.maximum(train_features.std(0), .05)

    def normalize(embeddings):
        return np.clip((embeddings - mean) / scale, -8, 8)

    x = torch.from_numpy(normalize(train_features))
    v = normalize(val_features)
    target = torch.tensor([LABELS[row['label']] for row in augmented])
    balanced = weights(augmented)
    confusable = np.array([row['label'] in {'white_spot_like', 'yellow_head_like'} for row in augmented])
    negatives = np.array([row['label'] != 'black_gill' for row in validation])
    max_false_positives = min(int(negatives.sum() * false_positive_rate_cap), int(negatives.sum()) - 1)
    parameters = {}
    candidates = []
    for balance, confusable_weight in itertools.product((.5, 1.), confusable_negative_weights):
        sample_weight = balance * balanced + (1 - balance) / len(augmented)
        sample_weight[confusable] *= confusable_weight
        sample_weight = torch.from_numpy(sample_weight / sample_weight.sum())
        for penalty in (.01, .1, 1.):
            weight, bias = fit(x, target, sample_weight, penalty)
            parameters[balance, confusable_weight, penalty] = weight, bias
            logits = v @ weight + bias
            negative_margins = np.sort(margins(logits)[negatives])[::-1]
            thresholds = sorted({0., *(max(0., float(margin)) for margin in
                                       negative_margins[:max_false_positives + 1])})
            for threshold in thresholds:
                result = metrics(predict(validation, logits, threshold), NAMES)
                false_positives = sum(row[0] for row in result['confusion_matrix'][1:])
                candidates.append(dict(balance=balance, confusable_negative_weight=confusable_weight,
                                       l2=penalty, black_gill_margin=threshold,
                                       false_positives=false_positives, metrics=result))

    selection = max((item for item in candidates if item['false_positives'] <= max_false_positives),
                    key=lambda item: (item['metrics']['per_class']['black_gill']['recall'],
                                      -item['false_positives'], item['metrics']['macro_recall']))
    weight, bias = parameters[selection['balance'], selection['confusable_negative_weight'], selection['l2']]
    threshold = selection['black_gill_margin']
    head_path = output / 'signs_head.npz'
    np.savez(head_path, mean=mean, scale=scale, weight=weight, bias=bias, black_gill_margin=threshold,
             class_order=list(NAMES.values()))
    (output / 'selection.json').write_text(json.dumps(selection, indent=2))

    test_features = extract(model, test, layer, output / 'old_test_features.npy', rotations)
    predictions = predict(test, normalize(test_features) @ weight + bias, threshold)
    comparison = {f'v{version}': baseline(version, test, map_baseline, NAMES) for version in (2, 3)}
    comparison['tiger_signs'] = dict(metrics=metrics(predictions, NAMES), predictions=predictions)
    report = dict(status='research_only_not_deployed', species='tom_su', classes=NAMES,
                  counts={split: {label: sum(row['label'] == label for row in subset) for label in LABELS}
                          for split, subset in splits.items()},
                  source_manifest_sha256=digest(DATA / 'manifest.json'),
                  feature_checkpoint=checkpoint.name, feature_checkpoint_sha256=digest(checkpoint),
                  feature_layer=layer, head_sha256=digest(head_path),
                  preprocessing='exif_rgb_letterbox_224_gray114_then_embed', train_augmentation='horizontal_flip',
                  feature_pooling={'rotations': [0, 90, 180, 270], 'operation': 'concat_mean_max'} if rotations else None,
                  decision_rule='Black-gill logit must exceed the highest other logit by more than black_gill_margin.',
                  validation_false_positive_rate_cap=false_positive_rate_cap,
                  validation_max_false_positives=max_false_positives, selection=selection,
                  validation_candidates=candidates, old_test_regression=comparison,
                  baseline_mapping={'black_gill_white_spot_like': 'black_gill'},
                  limitation='Previously used test with source labels and unverified individual independence.')
    (output / 'report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({name: result['metrics'] for name, result in comparison.items()}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rotations', action='store_true', help='Pool features across four right-angle rotations')
    parser.add_argument('--validation-fpr-cap', type=float, default=BLACK_GILL_FALSE_POSITIVE_CAP,
                        help='Maximum validation false-positive rate for black gill, in [0, 1)')
    parser.add_argument('--confusable-negative-weights', type=float, nargs='+', default=[1.],
                        help='Candidate weights for white-spot and yellow-head training rows')
    args = parser.parse_args()
    if not 0 <= args.validation_fpr_cap < 1:
        parser.error('--validation-fpr-cap must be in [0, 1)')
    if any(not np.isfinite(weight) or weight < 1 for weight in args.confusable_negative_weights):
        parser.error('--confusable-negative-weights must be finite and at least 1')
    train(args.output, rotations=args.rotations, false_positive_rate_cap=args.validation_fpr_cap,
          confusable_negative_weights=args.confusable_negative_weights)
