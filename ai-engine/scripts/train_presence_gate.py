"""Fit a lightweight shrimp-presence classifier on frozen species-model features.

Uses classification train/val only for model selection. COCO128 negatives are
visually screened; its food images are excluded. Relatedness/source independence
of legacy web images remains approximate. This is an initial internal gate.
"""
import os
os.environ.setdefault('YOLO_AUTOINSTALL', 'false')
import hashlib
import json
import random
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

from prepare_dataset import fingerprint, related

ROOT = Path(__file__).resolve().parent.parent
EXCLUDED_COCO = {0, 21, 27, 36, 37, 53, 57, 71, 78, 79, 82, 110, 116, 118}


def embed_images(model, paths, layer):
    features = []
    for start in range(0, len(paths), 16):
        images = []
        for path in paths[start:start + 16]:
            with Image.open(path) as image:
                images.append(ImageOps.exif_transpose(image).convert('RGB'))
        embeddings = model.predict(images, imgsz=224, embed=[layer], verbose=False)
        features.extend(t.detach().cpu().numpy().reshape(-1) for t in embeddings)
        if start % 160 == 0:
            print(f'Features {min(start + 16, len(paths))}/{len(paths)}', flush=True)
    return np.asarray(features, dtype=np.float32)


def presence_stats(scores, labels, lower=.05, upper=.95):
    labels = np.asarray(labels)
    positive, negative = scores[labels == 1], scores[labels == 0]
    return dict(positive_images=len(positive), negative_images=len(negative),
                shrimp_rejected=int(np.sum(positive <= lower)),
                shrimp_accepted=int(np.sum(positive >= upper)),
                non_shrimp_rejected=int(np.sum(negative <= lower)),
                non_shrimp_accepted=int(np.sum(negative >= upper)),
                uncertain=int(np.sum((scores > lower) & (scores < upper))),
                binary_balanced_accuracy=float(((positive >= .5).mean() + (negative < .5).mean()) / 2))


def main():
    from ultralytics import YOLO
    output = ROOT / 'models/presence_gate_v1'
    if output.exists():
        raise FileExistsError('Presence training output already exists; preserve the run')
    source = ROOT / 'datasets_curated_v1'
    manifest = json.loads((source / 'manifest.json').read_text())
    rng = random.Random(93)
    records = []
    for label in sorted({r['label'] for r in manifest}):
        rows = [r for r in manifest if r['split'] == 'train' and r['label'] == label]
        rng.shuffle(rows)
        seen = set()
        for row in rows:
            if row['group'] in seen:
                continue
            seen.add(row['group'])
            records.append(dict(path=str(source / row['output_path']), label=1, split='train', group='shrimp:' + row['group']))
            if len(seen) == 40:
                break
    # All positive validation images are preserved; do not inspect the frozen test.
    records += [dict(path=str(source / r['output_path']), label=1, split='val', group='shrimp:' + r['group']) for r in manifest if r['split'] == 'val']
    negatives = [dict(path=str(path), label=0, source_index=i) for i, path in enumerate(sorted((ROOT / 'presence_data/coco128').glob('*.jpg'))) if i not in EXCLUDED_COCO]
    for row in negatives:
        exact, phash, dhash = fingerprint(Path(row['path']))
        row.update(pixels_sha256=exact, phash=phash, dhash=dhash)
    # Keep perceptually related negative images within a split.
    parent = list(range(len(negatives)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, row in enumerate(negatives):
        for j in range(i):
            if related(row, negatives[j]):
                parent[find(i)] = find(j)
    groups = {}
    for i, row in enumerate(negatives):
        groups.setdefault(find(i), []).append(row)
    groups = list(groups.values())
    rng.shuffle(groups)
    count = 0
    for i, group in enumerate(groups):
        split = 'val' if count < 20 else ('test' if count < 40 else 'train')
        for row in group:
            row.update(split=split, group=f'coco_group_{i}')
        count += len(group)
    records += negatives
    output.mkdir(parents=True)
    model_path = ROOT / 'models/shrimp_model_best.pt'
    model = YOLO(str(model_path))
    layer = len(model.model.model) - 2
    # Do not extract/evaluate negative holdout features during model selection.
    fit_rows = [r for r in records if r['split'] in ('train', 'val')]
    features = embed_images(model, [r['path'] for r in fit_rows], layer)
    train_mask = np.array([r['split'] == 'train' for r in fit_rows])
    y = np.array([r['label'] for r in fit_rows], dtype=np.float32)
    # Standardization fitted on training only; clip reduces outlier feature scale.
    mean = features[train_mask].mean(axis=0)
    scale = np.maximum(features[train_mask].std(axis=0), .05)
    normalized = np.clip((features - mean) / scale, -8, 8)
    x = torch.tensor(normalized[train_mask])
    targets = torch.tensor(y[train_mask])
    sample_weight = torch.where(targets == 1, .5 / (targets == 1).sum(), .5 / (targets == 0).sum())
    candidates = []
    for regularization in (.01, .1, 1.):
        weight = torch.zeros(x.shape[1], requires_grad=True)
        bias = torch.zeros(1, requires_grad=True)
        optimizer = torch.optim.LBFGS([weight, bias], max_iter=150, line_search_fn='strong_wolfe')
        def closure():
            optimizer.zero_grad()
            loss = (torch.nn.functional.binary_cross_entropy_with_logits(x @ weight + bias, targets, reduction='none') * sample_weight).sum()
            loss = loss + regularization * weight.square().sum() / 2
            loss.backward()
            return loss
        optimizer.step(closure)
        w, b = weight.detach().numpy(), bias.detach().numpy()
        scores = 1 / (1 + np.exp(-np.clip(normalized @ w + b, -50, 50)))
        stats = presence_stats(scores[~train_mask], y[~train_mask])
        candidates.append((stats['binary_balanced_accuracy'], regularization, w, b, scores, stats))
    best = max(candidates, key=lambda item: item[0])
    _, regularization, weight, bias, scores, stats = best
    checkpoint_sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    artifact = output / 'gate.npz'
    np.savez(artifact, mean=mean, scale=scale, weight=weight, bias=bias)
    metadata = dict(feature_model_sha256=checkpoint_sha, feature_layer=layer,
                    feature_dimension=int(features.shape[1]), regularization=regularization,
                    lower_threshold=.05, upper_threshold=.95,
                    artifact_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                    status='initial_internal_gate', validation=stats,
                    limitations=['Negatives are a small COCO128 subset; not representative of all non-shrimp images.',
                                 'Legacy capture/source IDs unavailable; perceptual grouping only.',
                                 'Scores are not calibrated probabilities.'])
    (output / 'metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    validation_rows = [dict(path=r['path'], actual=r['label'], score=float(score)) for r, score in zip(fit_rows, scores) if r['split'] == 'val']
    (output / 'validation_predictions.json').write_text(json.dumps(validation_rows, indent=2), encoding='utf-8')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()
