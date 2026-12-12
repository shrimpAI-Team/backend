"""Apply a recorded image review to training only, preserving the holdout bytes."""
import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(stage, output):
    baseline = ROOT / 'datasets_curated_v1'
    review = read_json(stage / 'decisions.json')
    original = read_json(baseline / 'manifest.json')
    candidates = read_json(stage / 'candidates.json')
    exclusions = review['exclude_train']
    rejected = review['exclude_candidates']
    if set(exclusions) - {row['id'] for row in original if row['split'] == 'train'}:
        raise ValueError('Review exclusions must reference existing training images')
    if set(rejected) - {row['file'] for row in candidates}:
        raise ValueError('Unknown candidate exclusion')

    output.mkdir(exist_ok=False)
    records = []
    for row in original:
        if row['split'] == 'quarantine' or row['id'] in exclusions:
            continue
        source = baseline / row['output_path']
        if digest(source) != row['file_sha256']:
            raise ValueError(f'Source image checksum changed: {source}')
        destination = output / row['output_path']
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        records.append(row)

    added = Counter()
    for row in candidates:
        if row['file'] in rejected:
            continue
        source = stage / row['file']
        relative = Path('train') / row['label'] / source.name
        shutil.copy2(source, output / relative)
        records.append({**row, 'id': source.stem, 'split': 'train',
                        'output_path': str(relative), 'file_sha256': digest(source),
                        'label_review': row.get('label_review', 'research_grade_and_visual_screen')})
        added[row['label']] += 1
    (output / 'manifest.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    summary = dict(added=added, excluded_train=exclusions, excluded_candidates=rejected,
                   holdout_images=sum(row['split'] in ('val', 'test') for row in records))
    (output / 'review.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, default=ROOT / 'species_review_v2')
    parser.add_argument('--output', type=Path, default=ROOT / 'datasets_species_review_v2')
    args = parser.parse_args()
    build(args.stage, args.output)
