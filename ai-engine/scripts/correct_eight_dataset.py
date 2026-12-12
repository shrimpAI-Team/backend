"""Version a corrected annotation without changing any frozen image/split.

Full-resolution review found seven, rather than five, animals in image_01096.
The old run stays available as superseded provenance, not a deployment candidate.
"""
import csv
import json
import shutil
from pathlib import Path

from segmentation_data import parse_polygons, sha, validate

ROOT=Path(__file__).resolve().parent.parent


def main():
    source=ROOT/'segmentation/datasets/eight_groups_v4'
    target=ROOT/'segmentation/datasets/eight_groups_v5'
    batch=ROOT/'segmentation/annotation_batch_eight_reviewed_v3'
    validate(source)
    if target.exists():
        raise FileExistsError(target)
    shutil.copytree(source,target,ignore=shutil.ignore_patterns('*.cache','summary.json'))
    reviewed={r['image']:r for r in csv.DictReader((batch/'annotation_manifest.csv').open(encoding='utf-8-sig'))}
    rows=json.loads((target/'manifest.json').read_text())
    changes=[]
    for row in rows:
        if not row.get('source_dataset','').startswith('eight:'):
            continue
        original=row['image'].removeprefix('eight_')
        if original not in reviewed:
            raise ValueError(f'Missing reviewed source {original}')
        label=batch/'labels'/(Path(original).stem+'.txt')
        if sha(label)!=row['label_sha256']:
            before=row['instances']
            shutil.copy2(label,target/row['label_path'])
            row['instances']=len(parse_polygons(label.read_text()))
            row['label_sha256']=sha(label)
            row['annotation_revision']='full_resolution_instance_count_review_v3'
            changes.append(dict(image=row['image'],split=row['split'],before=before,after=row['instances']))
    (target/'manifest.json').write_text(json.dumps(rows,indent=2))
    report=validate(target)
    report['annotation_corrections']=changes
    (target/'summary.json').write_text(json.dumps(report,indent=2))
    (target/'CORRECTIONS.json').write_text(json.dumps(dict(source_dataset=str(source),changes=changes,
                                                        splits_and_images_unchanged=True),indent=2))
    (ROOT/'models/segmentation_eight_v4/STATUS.txt').write_text('Superseded: a training photograph had 5 labels for 7 visible animals. Use the corrected v5 dataset/run; this run is only a warm-start experiment.\n')
    (ROOT/'segmentation/annotation_batch_eight_reviewed_v2/STATUS.txt').write_text('SUPERSEDED by annotation_batch_eight_reviewed_v3: full-resolution review corrected image_01096 from 5 to 7 instances. Do not train this revision.\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
