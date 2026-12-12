"""Adapt the frozen species classifier to verified-source tiger-shrimp photos."""

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

from predict import get_confidence_threshold, get_model_path, load_model
from prepare_dataset import related
from presence_gate import decision, load_gate, score_feature
from species_adaptation import adapted_probabilities, guarded_probabilities
from train_published_disease import ROOT, validate
from train_species_black_gill import DATA, digest


def images(rows):
    for row in rows:
        with Image.open(ROOT / row['image']) as image:
            yield ImageOps.exif_transpose(image).convert('RGB')


def extract(model, rows, gate, metadata):
    features, probabilities, accepted = [], [], []
    for start in range(0, len(rows), 16):
        batch = list(images(rows[start:start + 16]))
        embedded = model.predict(batch, imgsz=224, embed=[metadata['feature_layer']], verbose=False)
        classified = model.predict(batch, imgsz=224, embed=None, verbose=False)
        for feature, result in zip(embedded, classified, strict=True):
            value = feature.detach().cpu().numpy().reshape(-1)
            features.append(value)
            probabilities.append(result.probs.data.cpu().numpy())
            score = score_feature(value, gate)
            accepted.append(decision(score, metadata['lower_threshold'], metadata['upper_threshold']) == 'shrimp')
    return np.stack(features), np.stack(probabilities), np.array(accepted)


def fit(features, offsets, target, sample_weight, penalty):
    weight = torch.zeros((features.shape[1], offsets.shape[1]), requires_grad=True)
    bias = torch.zeros(offsets.shape[1], requires_grad=True)
    optimizer = torch.optim.LBFGS([weight, bias], max_iter=90, line_search_fn='strong_wolfe')

    def closure():
        optimizer.zero_grad()
        errors = torch.nn.functional.cross_entropy(offsets + features @ weight + bias, target, reduction='none')
        loss = (errors * sample_weight).sum() + penalty * weight.square().sum() / 2
        loss.backward()
        return loss

    optimizer.step(closure)
    return weight.detach().numpy(), bias.detach().numpy()


def decode(probabilities, accepted, names, threshold):
    return [dict(candidate=names[int(i)], confidence=float(score),
                 result=names[int(i)] if allowed and score >= threshold else
                 'species_uncertain' if allowed else 'presence_filtered')
            for i, score, allowed in zip(probabilities.argmax(1), probabilities.max(1), accepted, strict=True)]


def summarize(rows, predictions):
    actual = Counter(row['label'] for row in rows)
    correct = Counter(row['label'] for row, pred in zip(rows, predictions, strict=True) if pred['result'] == row['label'])
    return dict(samples=len(rows), correct=sum(correct.values()),
                macro_recall=sum(correct[label] / count for label, count in actual.items()) / len(actual),
                per_class={label: dict(samples=count, correct=correct[label]) for label, count in actual.items()},
                false_tiger=sum(pred['result'] == 'tom_su' and row['label'] != 'tom_su'
                                for row, pred in zip(rows, predictions, strict=True)),
                results=dict(Counter(pred['result'] for pred in predictions)))


def train(output, guard_promotions=False):
    torch.set_num_threads(4)
    species_dir = ROOT / 'datasets_curated_v1'
    species_manifest = species_dir / 'manifest.json'
    species = [dict(row, image=str((species_dir / row['output_path']).relative_to(ROOT)))
               for row in json.loads(species_manifest.read_text()) if row['split'] in {'train', 'val', 'test'}]
    tiger = [dict(row, label='tom_su', sign=row['label'], image=str((DATA / row['path']).relative_to(ROOT)))
             for row in validate(DATA) if row['species'] == 'tom_su']
    model, version = load_model()
    gate, metadata = load_gate(version)
    names = model.names
    ids = {label: index for index, label in names.items()}
    threshold = get_confidence_threshold() / 100
    held_out = [row for row in species + tiger if row['split'] != 'train']
    training, excluded = [], []
    for row in (row for row in species + tiger if row['split'] == 'train'):
        match = next((held for held in held_out if related(row, held)), None)
        if match is None:
            training.append(row)
        else:
            excluded.append(dict(train=row['image'], evaluation=match['image']))
    for row in species:
        if digest(ROOT / row['image']) != row['file_sha256']:
            raise ValueError(f'Species manifest hash mismatch: {row["image"]}')
    val_species = [row for row in species if row['split'] == 'val']
    val_tiger = [row for row in tiger if row['split'] == 'val']
    output.mkdir(parents=True, exist_ok=False)
    print(f'Training images: {len(training)}. Excluded near held-out images: {len(excluded)}.', flush=True)
    x, p, _ = extract(model, training, gate, metadata)
    v, vp, va = extract(model, val_species + val_tiger, gate, metadata)
    mean, scale = x.mean(0), np.maximum(x.std(0), .05)

    def normalize(features):
        return np.clip((features - mean) / scale, -8, 8)

    def logits(probabilities):
        return np.log(np.maximum(probabilities, 1e-8))

    def probabilities(features, original, weight, bias):
        return adapted_probabilities(features, original, mean, scale, weight, bias)

    baseline = decode(vp, va, names, threshold)
    split_at = len(val_species)
    base_species = summarize(val_species, baseline[:split_at])
    base_tiger = summarize(val_tiger, baseline[split_at:])
    # Keep at least 98% of baseline per-group mean recall on the eight-group validation set.
    recall_floor = .98 * base_species['macro_recall']
    target = torch.tensor([ids[row['label']] for row in training])
    domain_count = Counter('disease_photos' if 'sign' in row else row['label'] for row in training)
    candidates = []
    learned = {}
    non_tiger = np.array([row['label'] != 'tom_su' for row in val_species]) & va[:split_at]
    for disease_weight in (.5, 1., 2.):
        weight = np.array([disease_weight / domain_count['disease_photos'] if 'sign' in row else
                           1 / domain_count[row['label']] for row in training], dtype=np.float32)
        for penalty in (.001, .01, .1):
            w, b = fit(torch.from_numpy(normalize(x)), torch.from_numpy(logits(p)), target,
                       torch.from_numpy(weight / weight.sum()), penalty)
            learned[disease_weight, penalty] = w, b
            adapted = probabilities(v, vp, w, b)
            promotions = [None]
            if guard_promotions:
                tiger_index = ids['tom_su']
                original = vp[:split_at]
                proposed = adapted[:split_at]
                for cap in (.90, .98, 1.):
                    risk = (non_tiger & (proposed.argmax(1) == tiger_index) &
                            ((original.argmax(1) != tiger_index) | (original[:, tiger_index] < threshold)) &
                            (original.max(1) <= cap) & (proposed[:, tiger_index] >= threshold))
                    minimum = float(np.nextafter(proposed[risk, tiger_index].max(), np.float32(np.inf))) if risk.any() else threshold
                    promotions.append(dict(minimum_tiger_score=minimum, maximum_original_score=cap))
                promotions = promotions[1:]
            for promotion in promotions:
                adjusted = guarded_probabilities(vp, adapted, ids['tom_su'], threshold, promotion) if promotion else adapted
                predictions = decode(adjusted, va, names, threshold)
                species_result = summarize(val_species, predictions[:split_at])
                tiger_result = summarize(val_tiger, predictions[split_at:])
                candidates.append(dict(disease_weight=disease_weight, penalty=penalty, promotion=promotion,
                                       species=species_result, tiger=tiger_result))
    eligible = [item for item in candidates if item['species']['macro_recall'] >= recall_floor and
                item['species']['false_tiger'] <= base_species['false_tiger']]
    selection = max(eligible or candidates, key=lambda item: (item['tiger']['correct'], item['species']['macro_recall'])
                    if eligible else (item['species']['macro_recall'], -item['species']['false_tiger']))
    w, b = learned[selection['disease_weight'], selection['penalty']]
    (output / 'selection.json').write_text(json.dumps(selection, indent=2))
    np.savez(output / 'adaptation_head.npz', mean=mean, scale=scale, weight=w, bias=b,
             labels=[names[i] for i in range(len(names))])
    print(f'Validation selected. Passed guardrails: {bool(eligible)}.', flush=True)

    test_species = [row for row in species if row['split'] == 'test']
    test_tiger = [row for row in tiger if row['split'] == 'test']
    test = test_species + test_tiger
    t, tp, ta = extract(model, test, gate, metadata)
    old = decode(tp, ta, names, threshold)
    adapted_test = probabilities(t, tp, w, b)
    if selection['promotion']:
        adapted_test = guarded_probabilities(tp, adapted_test, ids['tom_su'], threshold, selection['promotion'])
    new = decode(adapted_test, ta, names, threshold)
    start = len(test_species)
    v5 = json.loads((ROOT / 'models/tiger_signs_v5/report.json').read_text())
    if v5['source_manifest_sha256'] != digest(DATA / 'manifest.json'):
        raise ValueError('V5 regression used another disease split')
    signs = {row['path']: row for row in v5['old_test_regression']['kernel_head']['predictions']}
    regression = [dict(path=row['path'], label=row['sign'], disease_v5=signs[row['path']]['predicted'],
                       before=before, after=after) for row, before, after in zip(test_tiger, old[start:], new[start:], strict=True)]

    def pipeline(config):
        groups = {}
        for label in sorted({row['label'] for row in regression}):
            photos = [row for row in regression if row['label'] == label]
            passed = [row for row in photos if row[config]['result'] == 'tom_su']
            groups[label] = dict(images=len(photos), reaches_v5=len(passed), correct_sign=sum(row['disease_v5'] == label for row in passed))
        return dict(reaches_v5=sum(item['reaches_v5'] for item in groups.values()),
                    correct_sign=sum(item['correct_sign'] for item in groups.values()), by_sign=groups)

    summary = dict(validation=dict(before_species=base_species, before_tiger=base_tiger, after=selection,
                                   guardrails_passed=bool(eligible)),
                   test=dict(before_species=summarize(test_species, old[:start]),
                             after_species=summarize(test_species, new[:start]),
                             before_pipeline=pipeline('before'), after_pipeline=pipeline('after')),
                   requested_photo=next(row for row in regression if 'd0966036b39fa9c141f5.jpg' in row['path']))
    report = dict(summary, species_manifest_sha256=digest(species_manifest), disease_manifest_sha256=digest(DATA / 'manifest.json'),
                  backbone_sha256=digest(get_model_path()), feature_layer=metadata['feature_layer'],
                  head_sha256=digest(output / 'adaptation_head.npz'), acceptance_threshold=threshold,
                  training_counts=dict(domain_count), excluded_training=excluded, candidates=candidates,
                  test_tiger_predictions=regression, deployed=False)
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--guard-promotions', action='store_true', help='Block new false tiger assignments on validation')
    args = parser.parse_args()
    train(args.output, guard_promotions=args.guard_promotions)
