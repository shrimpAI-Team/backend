"""Combine frozen splits, retaining eight-group provenance and published credit.

Use a smaller, capture-balanced CSIRO training subset for CPU fine-tuning.
Validation/test stay frozen; overlap across sources is rejected, never hidden.
"""
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

from segmentation_data import validate

ROOT = Path(__file__).resolve().parent.parent


def main():
    destination = ROOT / 'segmentation/datasets/eight_groups_v4'
    if destination.exists():
        raise FileExistsError(destination)
    sources = [('legacy', ROOT/'segmentation/datasets/multi_prawn_v3'),
               ('eight', ROOT/'segmentation/datasets/eight_groups_masks_v1')]
    result=[]
    for prefix,source in sources:
        validate(source)
        rows=json.loads((source/'manifest.json').read_text())
        if prefix=='legacy':
            groups=defaultdict(list)
            for row in rows:
                if row['split']=='train' and row.get('source_dataset')=='csiro':
                    groups[row['group']].append(row)
            rng=random.Random(410)
            groups=list(groups.values())
            for group in groups:
                rng.shuffle(group)
            chosen=[]
            while len(chosen)<40 and any(groups):
                for group in groups:
                    if group and len(chosen)<40:
                        chosen.append(group.pop())
            rows=[r for r in rows if not(r['split']=='train' and r.get('source_dataset')=='csiro')]+chosen
        for row in rows:
            new=row.copy()
            new['group']=prefix+':'+row['group']
            new['group_id']=prefix+':'+row['group_id']
            new['source_dataset']=prefix+':'+row.get('source_dataset','eight_manual')
            for field in ('image_path','label_path'):
                rel=Path(row[field]);renamed=rel.parent/(prefix+'_'+rel.name)
                target=destination/renamed
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source/rel,target)
                new[field]=renamed.as_posix()
            new['image']=Path(new['image_path']).name
            result.append(new)
    (destination/'manifest.json').write_text(json.dumps(result,indent=2))
    shutil.copy2(sources[0][1]/'data.yaml',destination/'data.yaml')
    shutil.copy2(sources[0][1]/'CSIRO_ATTRIBUTION.json',destination/'CSIRO_ATTRIBUTION.json')
    report=validate(destination)
    report['scope']='Eight species hints represented, small assistant-labelled pilot; not eight-species certification.'
    report['species_split_counts']={hint:{split:sum((r.get('species_hint') or 'unspecified')==hint and r['split']==split for r in result) for split in ('train','val','test')} for hint in sorted({r.get('species_hint') or 'unspecified' for r in result})}
    (destination/'summary.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
