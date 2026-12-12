"""Preserve pilot holdouts, add screened negatives and training-only cutout scenes.

Synthetic scenes are augmentation, not evidence of real multi-shrimp accuracy.
All source cutouts come from the existing segmentation training split only.
"""
import hashlib
import json
import random
import shutil
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from segmentation_data import fingerprint, parse_polygons, sha, validate

ROOT = Path(__file__).resolve().parent.parent


def main():
    source = ROOT / 'segmentation/datasets/pilot_v1'
    target = ROOT / 'segmentation/datasets/pilot_v2'
    validate(source)
    if target.exists():
        raise FileExistsError(target)
    rows = json.loads((source / 'manifest.json').read_text())
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('*.cache', 'summary.json'))
    rng = random.Random(221)

    def register(image, label, split, group, instances, label_source, **extra):
        exact, phash, dhash = fingerprint(target / image)
        rows.append(dict(image=Path(image).name, image_path=image, label_path=label,
                         group_id=group, group=group, split=split, instances=instances,
                         reviewer='assistant_visual_review' if instances == 0 else 'generated_from_train_masks',
                         label_source=label_source, image_sha256=sha(target / image),
                         label_sha256=sha(target / label), pixels_sha256=exact, phash=phash, dhash=dhash, **extra))

    negatives = json.loads((ROOT / 'models/presence_gate_v1/manifest.json').read_text())
    for split, limit in [('train', 40), ('val', 10), ('test', 10)]:
        choices = [r for r in negatives if r['label'] == 0 and r['split'] == split]
        rng.shuffle(choices)
        for item in choices[:limit]:
            name = 'negative_' + Path(item['path']).stem
            image = f'images/{split}/{name}.jpg'
            label = f'labels/{split}/{name}.txt'
            shutil.copy2(item['path'], target / image)
            (target / label).write_text('')
            register(image, label, split, item['group'], 0, 'assistant_screened_coco128_negative')
    train_rows = [r for r in rows if r['split'] == 'train' and r['instances'] == 1]
    for index in range(24):
        count = 2 + index % 3
        background = tuple(rng.randint(170, 240) for _ in range(3))
        scene = Image.new('RGB', (640, 640), background)
        labels, source_groups = [], []
        cells = rng.sample([(10, 10), (330, 10), (10, 330), (330, 330)], count)
        for row, (cell_x, cell_y) in zip(rng.sample(train_rows, count), cells):
            with Image.open(source / row['image_path']) as image:
                image = image.convert('RGB')
                polygon = parse_polygons((source / row['label_path']).read_text())[0]
                pixel_points = polygon * [image.width, image.height]
                left, top = np.floor(pixel_points.min(axis=0)).astype(int)
                right, bottom = np.ceil(pixel_points.max(axis=0)).astype(int)
                mask = Image.new('L', image.size)
                ImageDraw.Draw(mask).polygon([tuple(p) for p in pixel_points], fill=255)
                crop = image.crop((left, top, right + 1, bottom + 1))
                alpha = mask.crop((left, top, right + 1, bottom + 1))
                scale = min(280 / crop.width, 280 / crop.height)
                width, height = max(1, round(crop.width * scale)), max(1, round(crop.height * scale))
                sx, sy = width / crop.width, height / crop.height
                crop = crop.resize((width, height))
                alpha = alpha.resize((width, height))
                x, y = cell_x + rng.randint(0, 300 - width), cell_y + rng.randint(0, 300 - height)
                scene.paste(crop, (x, y), alpha)
                transformed = (pixel_points - [left, top]) * [sx, sy] + [x, y]
                normalized = transformed / 640
                labels.append('0 ' + ' '.join(f'{v:.6f}' for v in normalized.flatten()))
                source_groups.append(row['group'])
        name = f'synthetic_train_{index:03d}'
        image, label = f'images/train/{name}.png', f'labels/train/{name}.txt'
        scene.save(target / image)
        text = '\n'.join(labels) + '\n'
        parse_polygons(text)
        (target / label).write_text(text)
        register(image, label, 'train', 'synthetic_train_only', count,
                 'assistant_synthetic_train_cutouts', source_groups=source_groups, synthetic=True)
    (target / 'manifest.json').write_text(json.dumps(rows, indent=2))
    report = validate(target)
    report['limitations'] = ['Real positive holdouts remain five single-instance images per split.',
                             'Training-only synthetic multi-instance scenes are not real multi-shrimp evidence.',
                             'Negatives are screened COCO128 photos and may have been in COCO pretraining.',
                             'Assistant-reviewed approximate labels are not expert-certified ground truth.']
    (target / 'summary.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
