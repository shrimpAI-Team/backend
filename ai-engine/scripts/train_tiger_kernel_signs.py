"""Train a nonlinear four-label head on the audited tiger-shrimp embeddings."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from evaluate_disease_pilot import metrics
from improve_black_gill import weights
from train_published_disease import ROOT, validate
from train_species_black_gill import DATA, digest
from train_tiger_signs import LABELS, NAMES, margins, predict
from tiger_signs_v5 import squared_distance


def train(output):
    torch.set_num_threads(4)
    rows = [row for row in validate(DATA) if row['species'] == 'tom_su']
    training, validation, test = ([row for row in rows if row['split'] == split]
                                  for split in ('train', 'val', 'test'))
    augmented = training + [dict(row, variant='flip') for row in training]
    base = ROOT / 'models/tiger_signs_v4'
    base_report = json.loads((base / 'report.json').read_text())
    checkpoint = ROOT / base_report['feature_checkpoint']
    if (digest(DATA / 'manifest.json') != base_report['source_manifest_sha256'] or
            digest(checkpoint) != base_report['feature_checkpoint_sha256'] or
            digest(base / 'signs_head.npz') != base_report['head_sha256']):
        raise ValueError('The dataset, backbone or reference head differs from the cached run')

    feature_hashes = {}

    def load_features(name, subset):
        path = base / name
        feature_hashes[name] = digest(path)
        values = np.load(path)
        if values.ndim != 2 or len(values) != len(subset) or not np.isfinite(values).all():
            raise ValueError(f'Invalid cache: {path}')
        return values

    raw_train = load_features('train_features.npy', augmented)
    raw_val = load_features('val_features.npy', validation)
    with np.load(base / 'signs_head.npz') as original:
        mean = original['mean']
        scale = original['scale']
        old_weight = original['weight']
        old_bias = original['bias']
        old_threshold = float(original['black_gill_margin'])
    if not (np.array_equal(raw_train.mean(0), mean) and
            np.array_equal(np.maximum(raw_train.std(0), .05), scale)):
        raise ValueError('Training cache does not match the original head normalization')

    def normalize(values):
        return torch.from_numpy(np.clip((values - mean) / scale, -8, 8)).double()

    def original_predictions(values, subset):
        return predict(subset, np.clip((values - mean) / scale, -8, 8) @ old_weight + old_bias, old_threshold)

    if metrics(original_predictions(raw_val, validation), NAMES) != base_report['selection']['metrics']:
        raise ValueError('Validation cache does not reproduce the reference metrics')

    x, v = normalize(raw_train), normalize(raw_val)
    target_indices = torch.tensor([LABELS[row['label']] for row in augmented])
    target = torch.nn.functional.one_hot(target_indices, num_classes=len(NAMES)).double()
    train_distance = squared_distance(x, x)
    val_distance = squared_distance(v, x)
    balanced = torch.from_numpy(weights(augmented)).double()
    negative = np.array([row['label'] != 'black_gill' for row in validation])
    false_alert_cap = int(negative.sum() * .01)
    candidates = []
    coefficients = {}
    for gamma in (.125, .5, 2.):
        kernel = torch.exp(-gamma * train_distance)
        val_kernel = torch.exp(-gamma * val_distance)
        for balance in (.5, 1.):
            sample_weight = (balance * balanced + (1 - balance) / len(augmented)) * len(augmented)
            for penalty in (.01, .1, 1.):
                alpha = torch.linalg.solve(kernel + torch.diag(penalty / sample_weight), target)
                coefficients[gamma, balance, penalty] = alpha
                logits = (val_kernel @ alpha).numpy()
                highest_negative = np.sort(margins(logits)[negative])[::-1][:false_alert_cap + 1]
                for threshold in sorted({0., *map(float, highest_negative)}):
                    result = metrics(predict(validation, logits, threshold), NAMES)
                    false_alerts = sum(row[0] for row in result['confusion_matrix'][1:])
                    if false_alerts <= false_alert_cap:
                        candidates.append(dict(gamma=gamma, balance=balance, penalty=penalty,
                                               black_gill_margin=threshold, false_alerts=false_alerts, metrics=result))

    selection = max(candidates, key=lambda item: (item['metrics']['per_class']['black_gill']['recall'],
                                                   -item['false_alerts'], item['metrics']['macro_recall']))
    gamma = selection['gamma']
    alpha = coefficients[gamma, selection['balance'], selection['penalty']]
    threshold = selection['black_gill_margin']
    output.mkdir(parents=True, exist_ok=False)
    (output / 'selection.json').write_text(json.dumps(selection, indent=2))
    head = output / 'kernel_head.npz'
    np.savez(head, mean=mean, scale=scale, support=x.numpy(), alpha=alpha.numpy(),
             gamma=gamma, black_gill_margin=threshold, class_order=list(NAMES.values()))

    raw_test = load_features('old_test_features.npy', test)
    if original_predictions(raw_test, test) != base_report['old_test_regression']['tiger_signs']['predictions']:
        raise ValueError('Test cache does not reproduce the reference predictions')
    logits = (torch.exp(-gamma * squared_distance(normalize(raw_test), x)) @ alpha).numpy()
    predictions = predict(test, logits, threshold)
    comparison = {}
    for version in range(1, 5):
        saved = json.loads((ROOT / f'models/tiger_signs_v{version}/report.json').read_text())
        if saved['source_manifest_sha256'] != base_report['source_manifest_sha256']:
            raise ValueError(f'Different dataset manifest for tiger_signs_v{version}')
        entry = saved['old_test_regression']['calibrated' if version == 3 else 'tiger_signs']
        if [(row['path'], row['actual']) for row in entry['predictions']] != [(r['path'], r['label']) for r in test]:
            raise ValueError(f'Different test rows for tiger_signs_v{version}')
        comparison[f'tiger_signs_v{version}'] = entry
    comparison['kernel_head'] = dict(metrics=metrics(predictions, NAMES), predictions=predictions)

    report = {key: base_report[key] for key in ('status', 'species', 'classes', 'counts', 'source_manifest_sha256',
                                                'feature_checkpoint', 'feature_checkpoint_sha256', 'feature_layer',
                                                'preprocessing', 'feature_pooling', 'limitation')}
    report.update(head_type='weighted_rbf_kernel_ridge', head_sha256=digest(head), feature_cache_sha256=feature_hashes,
                  feature_cache_source=str(base.relative_to(ROOT)), selection=selection, validation_candidates=candidates,
                  validation_false_alert_cap=false_alert_cap, old_test_regression=comparison)
    (output / 'report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({name: entry['metrics']['confusion_matrix'] for name, entry in comparison.items()}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    train(parser.parse_args().output)
