"""Rebalance the existing eight-group mask pilot; repeats are NOT new images.

Preserve capture splits and hashes. Retain confirmed negatives and a small
legacy training subset. No test image participates in training/calibration.
"""
import json
import shutil
from pathlib import Path

from segmentation_data import validate


def prepare(source, destination):
    validate(source)
    if destination.exists():
        raise FileExistsError(destination)
    rows=json.loads((source/'manifest.json').read_text())
    output=[]
    limits={}
    for row in rows:
        eight=row.get('source_dataset','').startswith('eight:')
        keep=eight
        if not eight:
            key=(row['split'],row['instances']==0)
            limits[key]=limits.get(key,0)+1
            keep=limits[key]<=(20 if row['split']=='train' else 10) and (row['instances']==0 or row['split']=='train')
        if not keep:
            continue
        for index in range(4 if eight and row['split']=='train' else 1):
            new=row.copy()
            for field in ('image_path','label_path'):
                path=Path(row[field])
                relative=path.parent/(f'repeat{index}_'+path.name)
                target=destination/relative
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source/path,target)
                new[field]=relative.as_posix()
            new['image']=Path(new['image_path']).name
            new['repeat_of']=row['image']
            output.append(new)
    (destination/'manifest.json').write_text(json.dumps(output,indent=2))
    for name in ('data.yaml','CSIRO_ATTRIBUTION.json'):
        shutil.copy2(source/name,destination/name)
    report=validate(destination)
    report['unique_images']=len({row['image_sha256'] for row in output})
    report['note']='Training repeats only change sampling frequency; do not count repeats as additional labelled evidence.'
    (destination/'summary.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    prepare(args.source,args.output)
