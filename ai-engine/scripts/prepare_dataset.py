"""Build a versioned classification dataset without changing the original images.

Groups exact/near duplicates before splitting; conflicting groups are quarantined.
Legacy images have no source/observation IDs, so perceptual grouping cannot prove
that different photos of the same animal or source have been separated.
"""
import argparse
import hashlib
import json
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

CLASSES = {
    'tep_kieng', 'the_chan_trang', 'tom_cang_xanh', 'tom_dat',
    'tom_hum', 'tom_hum_dat', 'tom_su', 'tom_tit',
}
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}


def fingerprint(path):
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.load()
        exact = hashlib.sha256(str(image.size).encode() + image.tobytes()).hexdigest()
        gray = image.convert('L')
        small = np.asarray(gray.resize((32, 32)), dtype=np.float32)
        dct = cv2.dct(small)[:8, :8].flatten()[1:]
        phash = sum(int(bit) << i for i, bit in enumerate(dct > np.median(dct)))
        thumb = np.asarray(gray.resize((9, 8)))
        dhash = sum(int(bit) << i for i, bit in enumerate((thumb[:, 1:] > thumb[:, :-1]).flatten()))
        return exact, phash, dhash


def related(left, right):
    return ((bool(left.get('source_url')) and left.get('source_url') == right.get('source_url')) or
            left['pixels_sha256'] == right['pixels_sha256'] or
            ((left['phash'] ^ right['phash']).bit_count() <= 6 and
             (left['dhash'] ^ right['dhash']).bit_count() <= 8))


def contact_sheets(records, output):
    output.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(records), 60):
        batch = records[start:start + 60]
        sheet = Image.new('RGB', (1200, ((len(batch) + 5) // 6) * 150), 'white')
        draw = ImageDraw.Draw(sheet)
        for index, record in enumerate(batch):
            x, y = (index % 6) * 200, (index // 6) * 150
            with Image.open(record['absolute_path']) as image:
                thumb = ImageOps.exif_transpose(image).convert('RGB')
                thumb.thumbnail((192, 112))
                sheet.paste(thumb, (x, y))
            draw.text((x, y + 113), f"{record['id']} {record['label']}", fill='black')
            draw.text((x, y + 128), record['group'], fill='black')
        sheet.save(output / f'review_{start // 60 + 1:03d}.jpg')


def prepare(source, output, seed=42):
    source, output = source.resolve(), output.resolve()
    if output.exists():
        raise ValueError('Output already exists; choose a new version. Existing splits are immutable.')
    if source == output or source in output.parents or output in source.parents:
        raise ValueError('Source and output must be separate directories.')
    records, invalid = [], []
    for split in ('train', 'val', 'test'):
        for label in sorted(CLASSES):
            for path in sorted((source / split / label).glob('*')):
                if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                    continue
                try:
                    exact, phash, dhash = fingerprint(path)
                except Exception as exc:
                    invalid.append({'path': str(path.relative_to(source)), 'error': str(exc)})
                    continue
                records.append({
                    'id': f'image_{len(records):05d}', 'label': label,
                    'source_path': str(path.relative_to(source)),
                    'absolute_path': str(path), 'original_split': split,
                    'file_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                    'pixels_sha256': exact, 'phash': phash, 'dhash': dhash,
                    'source_id': None, 'label_review': 'pending',
                })
                sidecar = path.with_suffix(path.suffix + '.source.json')
                if sidecar.exists():
                    metadata = json.loads(sidecar.read_text(encoding='utf-8'))
                    records[-1]['source_url'] = metadata.get('source_url')
    if not records:
        raise ValueError('No classification images found.')
    parent = list(range(len(records)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i, left in enumerate(records):
        for j in range(i):
            if related(left, records[j]):
                parent[find(i)] = find(j)
    groups = defaultdict(list)
    for i, record in enumerate(records):
        groups[find(i)].append(record)
    output.mkdir(parents=True)
    by_class = defaultdict(list)
    conflicts, duplicates, cross_split = [], [], []
    for index, group in enumerate(groups.values()):
        group_id = f'group_{index:05d}'
        for record in group:
            record['group'] = group_id
        if len({r['original_split'] for r in group}) > 1:
            cross_split.append(group_id)
        if len({r['label'] for r in group}) > 1:
            conflicts.append(group_id)
            for record in group:
                record['split'] = 'quarantine'
                record['reason'] = 'conflicting_labels_exact_or_near_duplicate'
            continue
        # Keep one instance of identical decoded pixels; retain near-duplicates
        # as a single group, never distributed between splits.
        seen = set()
        keep = []
        for record in group:
            if record['pixels_sha256'] in seen:
                record['split'] = 'quarantine'
                record['reason'] = 'duplicate_pixels'
                duplicates.append(record['id'])
            else:
                seen.add(record['pixels_sha256'])
                keep.append(record)
        if keep:
            by_class[group[0]['label']].append(keep)
    rng = random.Random(seed)
    for label, class_groups in sorted(by_class.items()):
        rng.shuffle(class_groups)
        if len(class_groups) < 3:
            raise ValueError(f'Not enough independent groups: {label}')
        total = sum(len(group) for group in class_groups)
        counts = Counter()
        # Fill test and validation by whole groups, train receives the remainder.
        for position, group in enumerate(class_groups):
            remaining = len(class_groups) - position
            if counts['test'] < max(1, round(total * .15)) and remaining > 2:
                split = 'test'
            elif counts['val'] < max(1, round(total * .15)) and remaining > 1:
                split = 'val'
            else:
                split = 'train'
            counts[split] += len(group)
            for record in group:
                record['split'] = split
    for split in ('train', 'val', 'test'):
        for label in sorted(CLASSES):
            (output / split / label).mkdir(parents=True, exist_ok=True)
    for record in records:
        destination = Path(record['split']) / record['label'] / (record['id'] + Path(record['source_path']).suffix.lower())
        record['output_path'] = str(destination)
        (output / destination).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(record['absolute_path'], output / destination)
        assert hashlib.sha256((output / destination).read_bytes()).hexdigest() == record['file_sha256']
    # Assert both group separation and exact duplicate removal before publishing.
    active = [r for r in records if r['split'] != 'quarantine']
    assert len({r['pixels_sha256'] for r in active}) == len(active)
    for group in groups.values():
        assert len({r['split'] for r in group if r['split'] != 'quarantine'}) <= 1
    contact_sheets([r for r in records if r['group'] in conflicts], output / 'review_conflicts')
    contact_sheets(active, output / 'review_all')
    summary = {
        'seed': seed, 'input_images': len(records), 'invalid': invalid,
        'counts': {s: dict(Counter(r['label'] for r in records if r['split'] == s)) for s in ('train', 'val', 'test', 'quarantine')},
        'conflicting_groups': conflicts, 'duplicate_images_removed': len(duplicates),
        'legacy_cross_split_groups': cross_split,
        'limitations': [
            'All semantic labels require human review; conflict images are excluded.',
            'Legacy source/observation IDs are unavailable; perceptual grouping is approximate.',
            'Test images came from the previous training/validation pool: retrain from base weights before evaluating.',
            'This is an internal holdout, not an external real-world test set.',
        ],
    }
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps([{k: v for k, v in r.items() if k != 'absolute_path'} for r in records], ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parent.parent / 'datasets')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    prepare(args.source, args.output, args.seed)
