"""Stage human annotation batches and freeze validated YOLO instance masks."""
import argparse
import csv
import hashlib
import json
import random
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import yaml
from PIL import Image, ImageOps

from prepare_dataset import fingerprint, related

ROOT = Path(__file__).resolve().parent.parent
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def new_output(path):
    path = path.resolve()
    if path.exists():
        raise ValueError(f'Output exists; choose a new version: {path}')
    return path


def parse_polygons(text):
    polygons = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        if parts[0] != '0' or len(parts) < 7 or len(parts) % 2 != 1:
            raise ValueError(f'Line {line_number}: expected class 0 and at least 3 polygon points, not a box')
        values = np.asarray([float(x) for x in parts[1:]], dtype=np.float64)
        if not np.isfinite(values).all() or (values < 0).any() or (values > 1).any():
            raise ValueError(f'Line {line_number}: coordinates must be finite and normalized to [0,1]')
        points = values.reshape(-1, 2)
        if len(np.unique(points, axis=0)) < 3 or cv2.contourArea(points.astype(np.float32)) < 1e-7:
            raise ValueError(f'Line {line_number}: degenerate polygon')
        # Reject intersecting non-adjacent edges (including touching edges).
        def orientation(a, b, c):
            u, v = b - a, c - a
            return float(u[0] * v[1] - u[1] * v[0])

        def intersects(a, b, c, d):
            if (np.maximum(np.minimum(a, b), np.minimum(c, d)) > np.minimum(np.maximum(a, b), np.maximum(c, d)) + 1e-12).any():
                return False
            return orientation(a, b, c) * orientation(a, b, d) <= 0 and orientation(c, d, a) * orientation(c, d, b) <= 0

        # Exporters may repeat the first vertex at the end.
        if np.array_equal(points[0], points[-1]):
            points = points[:-1]
        if len(points) > 2000:
            raise ValueError('Polygon exceeds 2000 vertices; simplify it before review')
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                if j == i + 1 or (i == 0 and j == len(points) - 1):
                    continue
                if intersects(points[i], points[(i + 1) % len(points)], points[j], points[(j + 1) % len(points)]):
                    raise ValueError(f'Line {line_number}: polygon intersects itself')
        polygons.append(points)
    return polygons


def stage(source, output, per_class=30, seed=42, species=None, exclude_batch=None):
    output = new_output(output)
    source = source.resolve()
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    rng = random.Random(seed)
    selected = []
    excluded_paths, excluded_groups = set(), set()
    if exclude_batch:
        with (exclude_batch / 'annotation_manifest.csv').open(encoding='utf-8-sig', newline='') as stream:
            prior = list(csv.DictReader(stream))
        excluded_paths = {r['original_path'] for r in prior}
        excluded_groups = {r['group_id'] for r in prior}
    for label in (species or ('the_chan_trang', 'tom_su', 'tom_cang_xanh')):
        choices = [r for r in manifest if r['split'] == 'train' and r['label'] == label
                   and r['output_path'] not in excluded_paths and r['group'] not in excluded_groups]
        rng.shuffle(choices)
        seen = set()
        for row in choices:
            if row['group'] in seen:
                continue
            seen.add(row['group'])
            selected.append(row)
            if len(seen) == per_class:
                break
    if not selected:
        raise ValueError('No eligible training images')
    (output / 'images').mkdir(parents=True)
    (output / 'labels').mkdir()
    rows = []
    for row in selected:
        original = source / row['output_path']
        if sha(original) != row['file_sha256']:
            raise ValueError(f'Source changed: {original}')
        name = row['label'] + '_' + original.name
        # Normalize orientation before annotation and remove EXIF rotation.
        name = Path(name).stem + '.png'
        with Image.open(original) as image:
            ImageOps.exif_transpose(image).convert('RGB').save(output / 'images' / name)
        rows.append(dict(image=name, group_id=row['group'], species_hint=row['label'],
                         original_path=row['output_path'], sha256=sha(output / 'images' / name),
                         include='yes', reviewed='', confirmed_empty='', notes=''))
    with (output / 'annotation_manifest.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / 'classes.txt').write_text('shrimp_body\n', encoding='utf-8')
    (output / 'STATUS.txt').write_text(
        f'{len(rows)} images awaiting manual polygons. No labels have been generated.\n'
        'Use class 0: shrimp_body. Read SEGMENTATION_GUIDE.md before annotation.\n', encoding='utf-8')
    print(json.dumps({'output': str(output), 'images': len(rows), 'per_species': dict(Counter(r['species_hint'] for r in rows)), 'status': 'awaiting_annotation'}, indent=2))


def read_batch(batch):
    batch = batch.resolve()
    with (batch / 'annotation_manifest.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    records, errors = [], []
    seen_names, seen_stems = set(), set()
    for row in rows:
        if row.get('include', '').lower() == 'no':
            continue
        name = row.get('image', '')
        try:
            if not name or Path(name).name != name or name in seen_names or Path(name).stem in seen_stems:
                raise ValueError('Image must have a unique flat filename')
            seen_names.add(name)
            seen_stems.add(Path(name).stem)
            if row.get('reviewed', '').lower() != 'yes':
                raise ValueError('Manual review is required (reviewed=yes)')
            if not row.get('group_id', '').strip():
                raise ValueError('group_id is required for source/capture grouping')
            image = batch / 'images' / name
            label = batch / 'labels' / (Path(name).stem + '.txt')
            if sha(image) != row['sha256']:
                raise ValueError('Image changed after staging; do not resize/rename annotated images')
            polygons = parse_polygons(label.read_text(encoding='utf-8-sig'))
            confirmed_empty = row.get('confirmed_empty', '').lower()
            if confirmed_empty not in ('yes', 'no'):
                raise ValueError('Set confirmed_empty=yes for reviewed negatives, no for positive images')
            if (not polygons) != (confirmed_empty == 'yes'):
                raise ValueError('Empty label requires confirmed_empty=yes; positives require polygons')
            exact, phash, dhash = fingerprint(image)
            records.append(dict(image=name, image_path=image, label_path=label,
                                group_id=row['group_id'].strip(), pixels_sha256=exact,
                                phash=phash, dhash=dhash, instances=len(polygons),
                                reviewer=row.get('reviewer', 'unspecified'),
                                label_source=row.get('label_source', 'unspecified'),
                                species_hint=row.get('species_hint', 'unspecified'),
                                image_sha256=sha(image), label_sha256=sha(label)))
        except (ValueError, KeyError, OSError) as exc:
            errors.append(f'{name}: {exc}')
    if errors:
        raise ValueError('\n'.join(errors[:20]) + (f'\n... {len(errors)} errors total' if len(errors) > 20 else ''))
    if len(records) < 3 or sum(r['instances'] > 0 for r in records) < 3:
        raise ValueError('Need at least three reviewed positive images from independent groups')
    return records


def import_labels(batch, archive):
    """Read known .txt members from CVAT export; never extract arbitrary paths."""
    with (batch / 'annotation_manifest.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    expected = {Path(row['image']).stem for row in rows if row.get('include', '').lower() != 'no'}
    pending = {}
    with zipfile.ZipFile(archive) as zipped:
        configurations = [info for info in zipped.infolist() if Path(info.filename).name == 'data.yaml']
        if len(configurations) != 1 or configurations[0].file_size > 100000:
            raise ValueError('Expected one data.yaml in the exported archive')
        config = yaml.safe_load(zipped.read(configurations[0]))
        if config.get('names') not in ({0: 'shrimp_body'}, ['shrimp_body']):
            raise ValueError('Export must contain exactly one class: shrimp_body at index 0')
        for info in zipped.infolist():
            name = Path(info.filename)
            if name.suffix != '.txt' or name.stem not in expected:
                continue
            if name.stem in pending or info.file_size > 5_000_000:
                raise ValueError('Duplicate or oversized annotation in export')
            text = zipped.read(info).decode('utf-8-sig')
            parse_polygons(text)
            target = batch / 'labels' / (name.stem + '.txt')
            if target.exists():
                raise ValueError(f'Label already exists; import into a fresh batch or resolve manually: {target}')
            pending[name.stem] = text
    if not pending:
        raise ValueError('No matching polygon labels found. Preserve the staged image filenames on export.')
    (batch / 'labels').mkdir(exist_ok=True)
    for stem, text in pending.items():
        (batch / 'labels' / (stem + '.txt')).write_text(text, encoding='utf-8')
    print(json.dumps({'imported': len(pending), 'missing_labels': sorted(expected - set(pending)),
                      'note': 'Review remains mandatory; missing labels are not automatically treated as negatives.'}, indent=2))


def build(batch, output, seed=42):
    output = new_output(output)
    records = read_batch(batch)
    parent = list(range(len(records)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, row in enumerate(records):
        for j in range(i):
            if row['group_id'] == records[j]['group_id'] or related(row, records[j]):
                parent[find(i)] = find(j)
    groups = defaultdict(list)
    for i, row in enumerate(records):
        groups[find(i)].append(row)
    positive = [g for g in groups.values() if sum(r['instances'] for r in g)]
    negative = [g for g in groups.values() if not sum(r['instances'] for r in g)]
    if len(positive) < 3:
        raise ValueError('Need three independent positive groups to populate train/val/test')
    rng = random.Random(seed)
    rng.shuffle(positive)
    rng.shuffle(negative)
    counts = Counter()
    strata = defaultdict(list)
    for group in positive:
        hints = {row['species_hint'] for row in group}
        strata[next(iter(hints)) if len(hints) == 1 else 'mixed'].append(group)
    def assign(group, split):
        group_id = f'seg_group_{find(records.index(group[0])):05d}'
        for row in group:
            row['split'], row['group'] = split, group_id
        counts[split] += len(group)
    for hint, class_groups in sorted(strata.items()):
        if len(class_groups) < 3:
            raise ValueError(f'Need at least three independent positive groups for species hint {hint}')
        per_class = Counter()
        for index, group in enumerate(class_groups):
            split = ('train', 'val', 'test')[index] if index < 3 else min(
                ('train', 'val', 'test'), key=lambda s: per_class[s] / {'train': .7, 'val': .15, 'test': .15}[s])
            assign(group, split)
            per_class[split] += len(group)
    for group in negative:
        split = min(('train', 'val', 'test'), key=lambda s: counts[s] / {'train': .7, 'val': .15, 'test': .15}[s])
        assign(group, split)
    output.mkdir(parents=True)
    saved = []
    for row in records:
        image_rel = Path('images') / row['split'] / row['image']
        label_rel = Path('labels') / row['split'] / (Path(row['image']).stem + '.txt')
        for src, rel in ((row['image_path'], image_rel), (row['label_path'], label_rel)):
            (output / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, output / rel)
        saved.append({k: v for k, v in row.items() if k not in ('image_path', 'label_path')} | {'image_path': image_rel.as_posix(), 'label_path': label_rel.as_posix()})
    (output / 'data.yaml').write_text('train: images/train\nval: images/val\ntest: images/test\nnames:\n  0: shrimp_body\n', encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(saved, indent=2), encoding='utf-8')
    report = validate(output)
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    return report


def validate(dataset):
    dataset = dataset.resolve()
    config = yaml.safe_load((dataset / 'data.yaml').read_text(encoding='utf-8'))
    if config != {'train': 'images/train', 'val': 'images/val', 'test': 'images/test', 'names': {0: 'shrimp_body'}}:
        raise ValueError('data.yaml changed; expected local frozen splits and one class shrimp_body')
    rows = json.loads((dataset / 'manifest.json').read_text(encoding='utf-8'))
    seen, groups = set(), defaultdict(set)
    for row in rows:
        if row['split'] not in ('train', 'val', 'test'):
            raise ValueError('Invalid split')
        for field, hash_field in (('image_path', 'image_sha256'), ('label_path', 'label_sha256')):
            path = (dataset / row[field]).resolve()
            if dataset not in path.parents or sha(path) != row[hash_field]:
                raise ValueError(f'Manifest integrity check failed: {row[field]}')
        if row['image_path'] in seen:
            raise ValueError('Duplicate manifest image')
        seen.add(row['image_path'])
        if len(parse_polygons((dataset / row['label_path']).read_text(encoding='utf-8-sig'))) != row['instances']:
            raise ValueError('Object count changed')
        groups[row['group']].add(row['split'])
    if any(len(splits) > 1 for splits in groups.values()):
        raise ValueError('Capture group leaks across splits')
    if {r['split'] for r in rows if r['instances'] > 0} != {'train', 'val', 'test'}:
        raise ValueError('Each split requires positive examples')
    if {p.relative_to(dataset).as_posix() for p in (dataset / 'images').rglob('*') if p.is_file() and p.suffix.lower() in EXTENSIONS} != seen:
        raise ValueError('Image set differs from frozen manifest')
    if {p.relative_to(dataset).as_posix() for p in (dataset / 'labels').rglob('*.txt') if p.is_file()} != {r['label_path'] for r in rows}:
        raise ValueError('Label set differs from frozen manifest')
    for i, row in enumerate(rows):
        for other in rows[:i]:
            if row['split'] != other['split'] and related(row, other):
                raise ValueError('Exact/near duplicate leaks across splits')
    return {'dataset': str(dataset), 'images': len(rows), 'instances': sum(r['instances'] for r in rows),
            'contains_assistant_labels': any(r.get('label_source', '').startswith('assistant') for r in rows),
            'label_review': 'See per-image reviewer and label_source in manifest; assistant review is not expert certification.',
            'counts': {s: {'images': sum(r['split'] == s for r in rows),
                           'instances': sum(r['instances'] for r in rows if r['split'] == s),
                           'negatives': sum(r['split'] == s and not r['instances'] for r in rows)} for s in ('train', 'val', 'test')},
            'status': 'validated_format_and_integrity_not_semantic_quality'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    stage_parser = sub.add_parser('stage')
    stage_parser.add_argument('--source', type=Path, default=ROOT / 'datasets_curated_v1')
    stage_parser.add_argument('--output', type=Path, required=True)
    stage_parser.add_argument('--per-class', type=int, default=30)
    stage_parser.add_argument('--species', nargs='+', default=None, help='Species keys or all; segmentation retains one shrimp_body class')
    stage_parser.add_argument('--exclude-batch', type=Path)
    build_parser = sub.add_parser('build')
    build_parser.add_argument('--batch', type=Path, required=True)
    build_parser.add_argument('--output', type=Path, required=True)
    validate_parser = sub.add_parser('validate')
    validate_parser.add_argument('--data', type=Path, required=True)
    import_parser = sub.add_parser('import-labels')
    import_parser.add_argument('--batch', type=Path, required=True)
    import_parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'stage':
        if args.per_class < 1:
            parser.error('--per-class must be positive')
        species = args.species
        if species == ['all']:
            species = sorted({'the_chan_trang', 'tom_su', 'tom_cang_xanh', 'tom_hum', 'tom_tit', 'tom_dat', 'tom_hum_dat', 'tep_kieng'})
        if species and any(key not in {'the_chan_trang', 'tom_su', 'tom_cang_xanh', 'tom_hum', 'tom_tit', 'tom_dat', 'tom_hum_dat', 'tep_kieng'} for key in species):
            parser.error('Unknown species key')
        stage(args.source, args.output, args.per_class, species=species, exclude_batch=args.exclude_batch)
    elif args.command == 'build':
        build(args.batch, args.output)
    elif args.command == 'import-labels':
        import_labels(args.batch, args.archive)
    else:
        print(json.dumps(validate(args.data), indent=2))
