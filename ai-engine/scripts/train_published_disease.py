"""Offline five-label visual-sign research pilot. Never activates disease UI.

No source establishes eight-species coverage. Source labels denote appearance
categories, not definitive pathogen diagnoses or a general healthy status.
"""
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def validate(data):
    rows=json.loads((data/'manifest.json').read_text())
    groups={};seen={}
    for row in rows:
        path=(data/row['path']).resolve()
        if data.resolve() not in path.parents or hashlib.sha256(path.read_bytes()).hexdigest()!=row['file_sha256']:
            raise ValueError('Dataset integrity failure')
        for key,dictionary in [(row['group'],groups),(row['pixels_sha256'],seen)]:
            if key in dictionary and dictionary[key]!=row['split']:raise ValueError('Split leakage')
            dictionary[key]=row['split']
    labels={r['label'] for r in rows}
    actual={p.relative_to(data).as_posix() for split in ['train','val','test'] for p in (data/split).rglob('*') if p.is_file() and p.suffix.lower() in {'.jpg','.jpeg','.png','.webp','.bmp'}}
    if actual!={r['path'] for r in rows}:raise ValueError('Image set differs from frozen manifest')
    for split in ['train','val','test']:
        if {r['label'] for r in rows if r['split']==split}!=labels:raise ValueError('Missing class in split')
    return rows


def train(epochs=8, output=None, device='cpu'):
    from ultralytics import YOLO
    data=ROOT/'disease_data/curated_v1';rows=validate(data)
    output=Path(output).resolve() if output is not None else ROOT/'models/disease_published_v2'
    if output.exists():raise FileExistsError(output)
    model=YOLO(str(ROOT/'yolov8n-cls.pt'))
    model.train(data=str(data),epochs=epochs,imgsz=224,batch=16,device=device,workers=0,
                optimizer='AdamW',lr0=.0003,nbs=16,warmup_epochs=1,
                freeze=8,amp=False,seed=4816,project=str(output),name='training',exist_ok=False,
                hsv_h=.01,hsv_s=.15,hsv_v=.15,auto_augment=None,erasing=0,patience=10)
    best=Path(model.trainer.best);target=output/'visual_signs_best.pt';shutil.copy2(best,target)
    selected=YOLO(str(target))
    validation=selected.val(data=str(data),split='val',imgsz=224,batch=16,workers=0,device=device,project=str(output),name='validation',exist_ok=False)
    test=selected.val(data=str(data),split='test',imgsz=224,batch=16,workers=0,device=device,project=str(output),name='test',exist_ok=False)
    report=dict(status='research_only_not_deployed',checkpoint_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                manifest_sha256=hashlib.sha256((data/'manifest.json').read_bytes()).hexdigest(),
                classes=selected.names,validation_top1=float(validation.top1),test_top1=float(test.top1),
                counts={s:dict(Counter(r['label'] for r in rows if r['split']==s)) for s in ['train','val','test']},
                production_supported_species=[],species_coverage='TigerShrimpBD is tiger shrimp; BD images lack individual species labels. Eight-species disease evaluation unavailable.',
                warning='Appearance research labels only. No pathogen diagnosis, general healthy claim, treatment guidance or eight-species deployment.',
                remaining='Review labels and source/animal independence; evaluate external sources and calibrate abstention before enabling species-scoped visual alerts.')
    (output/'report.json').write_text(json.dumps(report,indent=2));shutil.copy2(data/'ATTRIBUTION.json',output/'ATTRIBUTION.json')
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--epochs',type=int,default=8)
    parser.add_argument('--output', type=Path, help='New directory for checkpoints and evaluation reports')
    parser.add_argument('--device', default='cpu', help='Training and evaluation device, such as cpu or 0')
    args=parser.parse_args()
    train(args.epochs, output=args.output, device=args.device)
