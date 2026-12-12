"""Merge real published multi-prawn masks with the small general-appearance pilot.

Limits redundant CSIRO training frames for CPU training; all validation/test
images and capture-group assignments remain frozen. Source attribution retained.
"""
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

from segmentation_data import validate

ROOT = Path(__file__).resolve().parent.parent


def main():
    destination = ROOT / 'segmentation/datasets/multi_prawn_v3'
    if destination.exists():
        raise FileExistsError(destination)
    sources = [('csiro', ROOT / 'segmentation/datasets/csiro_v1'),
               ('pilot', ROOT / 'segmentation/datasets/pilot_v2')]
    selected = []
    for prefix, source in sources:
        validate(source)
        rows = json.loads((source / 'manifest.json').read_text())
        if prefix == 'csiro':
            groups = defaultdict(list)
            for row in rows:
                if row['split'] == 'train':
                    groups[row['group']].append(row)
            rng = random.Random(120)
            groups = list(groups.values())
            rng.shuffle(groups)
            for group in groups:
                rng.shuffle(group)
            chosen = []
            while len(chosen) < 200 and any(groups):
                for group in groups:
                    if group and len(chosen) < 200:
                        chosen.append(group.pop())
            rows = [r for r in rows if r['split'] != 'train'] + chosen
        for row in rows:
            new = row.copy()
            new['group'] = prefix + ':' + row['group']
            new['group_id'] = prefix + ':' + row['group_id']
            new['source_dataset'] = prefix
            if new.get('source_groups'):
                new['source_groups'] = [prefix + ':' + g for g in new['source_groups']]
            for field in ('image_path', 'label_path'):
                rel = Path(row[field])
                renamed = rel.parent / (prefix + '_' + rel.name)
                target = destination / renamed
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / rel, target)
                new[field] = renamed.as_posix()
            new['image'] = Path(new['image_path']).name
            selected.append(new)
    (destination / 'manifest.json').write_text(json.dumps(selected, indent=2))
    shutil.copy2(sources[0][1] / 'data.yaml', destination / 'data.yaml')
    shutil.copy2(sources[0][1] / 'ATTRIBUTION.json', destination / 'CSIRO_ATTRIBUTION.json')
    report = validate(destination)
    report['scope'] = 'Primarily tiger prawn real multi-instance data plus a small three-group pilot. Not eight-group validation.'
    (destination / 'summary.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
