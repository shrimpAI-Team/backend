"""Audit CIFE classification export and freeze conservative day-separated splits.

Folder labels are source annotations, not independently confirmed diagnoses.
No clinical labels or eight-species identities are invented.
"""
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps
from prepare_dataset import fingerprint, related
from prepare_disease_sources import ROOT, safe_extract

SOURCE = ROOT / 'disease_data/external/cife'
OUTPUT = ROOT / 'disease_data/cife_day_v1'
DAY_SPLIT = {'20240613': 'train', '20240614': 'train', '20240703': 'train',
             '20240615': 'val', '20240625': 'test'}
LABELS = {'Infected-Shrimp': 'infected_source', 'normal shrimp': 'normal_source'}


def assign_day(name):
    match = re.match(r'IMG_(\d{8})_(\d{6})', name)
    if not match or match[1] not in DAY_SPLIT:
        raise ValueError(f'Unrecognised capture date: {name}')
    return match[1], DAY_SPLIT[match[1]], match[1] + '_' + match[2][:3]


def main():
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    archive = SOURCE / 'Black Gill Disease.v5i.folder.zip'
    raw = SOURCE / 'raw_v5'
    if not raw.exists():
        safe_extract(archive, raw)
    OUTPUT.mkdir(parents=True)
    rows, quarantine = [], []
    for path in sorted(raw.rglob('*')):
        if path.suffix.lower() not in {'.jpg', '.jpeg', '.png'}:
            continue
        parts = path.relative_to(raw).parts
        if len(parts) != 3 or parts[1] not in LABELS:
            quarantine.append(dict(original_path=str(path.relative_to(ROOT)), reason='unlabelled_or_unknown_folder'))
            continue
        day, split, burst = assign_day(path.name)
        try:
            exact, phash, dhash = fingerprint(path)
        except Exception as exc:
            quarantine.append(dict(original_path=str(path.relative_to(ROOT)), reason=f'invalid_image: {exc}'))
            continue
        rows.append(dict(path=str(path.relative_to(ROOT)), original_split=parts[0], label=LABELS[parts[1]],
                         day=day, split=split, group=burst, source='cife_v5', species='not_verified',
                         file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         pixels_sha256=exact, phash=phash, dhash=dhash))
        if len(rows) % 100 == 0:
            print(f'Inspected {len(rows)}', flush=True)
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    edges = []
    for i, left in enumerate(rows):
        for j in range(i):
            if related(left, rows[j]):
                parent[find(i)] = find(j)
                edges.append((i, j))
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[find(i)].append(row)
    known = json.loads((ROOT / 'disease_data/curated_v1/manifest.json').read_text())
    kept = []
    for gid, group in groups.items():
        reason = None
        if len({r['label'] for r in group}) > 1:
            reason = 'conflicting_source_labels_exact_or_near'
        elif len({r['split'] for r in group}) > 1:
            reason = 'near_image_group_crosses_reserved_capture_days'
        for row in group:
            matches = [k['path'] for k in known if related(row, k)]
            row['related_known'] = matches
        if any(r['related_known'] for r in group):
            reason = 'related_to_previous_model_data'
        seen = set()
        for row in group:
            row['near_group'] = f'near_{gid:04d}'
            if reason or row['pixels_sha256'] in seen:
                quarantine.append(dict(row, reason=reason or 'duplicate_pixels'))
            else:
                kept.append(row)
            seen.add(row['pixels_sha256'])
    for split in ['train', 'val', 'test']:
        assert {r['label'] for r in kept if r['split'] == split} == set(LABELS.values())
    for i, row in enumerate(kept):
        assert not any(related(row, other) for other in kept[:i] if row['split'] != other['split'])
    report = dict(source='https://universe.roboflow.com/precision-aquatics-cife/black-gill-disease/dataset/5',
                  archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), licence='CC BY 4.0 per exported README.dataset.txt',
                  total_images=len(rows)+sum(r['reason'].startswith(('unlabelled','invalid')) for r in quarantine),
                  labelled_readable=len(rows), kept=len(kept), quarantine=dict(Counter(r['reason'] for r in quarantine)),
                  original_near_edges_cross_split=sum(rows[i]['original_split']!=rows[j]['original_split'] for i,j in edges),
                  original_near_groups_cross_split=sum(len({r['original_split'] for r in g})>1 for g in groups.values()),
                  day_split=DAY_SPLIT, counts={s:dict(Counter(r['label'] for r in kept if r['split']==s)) for s in ['train','val','test']},
                  status='research_only_source_labels', production_supported_species=[],
                  limitation='Day inferred from filenames is not a verified animal/farm ID. No clinical confirmation, gill boxes/masks or eight-species annotation. This is binary image classification only.')
    for name, obj in [('manifest.json', kept), ('quarantine.json', quarantine), ('audit.json', report)]:
        (OUTPUT/name).write_text(json.dumps(obj, indent=2), encoding='utf-8')
    # Stratify samples by date and source label; review does not relabel the images.
    review = OUTPUT/'review'
    review.mkdir()
    for day in sorted(DAY_SPLIT):
        selected = []
        for label in sorted(LABELS.values()):
            items = [r for r in kept if r['day']==day and r['label']==label]
            selected += items[::max(1,len(items)//8)][:8]
        sheet = Image.new('RGB',(1200,((len(selected)+3)//4)*230),'white')
        draw = ImageDraw.Draw(sheet)
        for i,row in enumerate(selected):
            x,y=(i%4)*300,(i//4)*230
            with Image.open(ROOT/row['path']) as raw_image:
                im=ImageOps.exif_transpose(raw_image).convert('RGB');im.thumbnail((295,195));sheet.paste(im,(x,y))
            draw.text((x,y+196),row['label'],fill='black')
            draw.text((x,y+212),Path(row['path']).name[:25],fill='black')
        sheet.save(review/f'{day}.jpg')
    print(json.dumps(report,indent=2),flush=True)


if __name__ == '__main__':
    main()
