"""Train a research-only detector of assistant approximate gill-cover ROIs."""
import argparse
import hashlib
import json
import re
import shutil

import torch
from PIL import Image, ImageDraw, ImageOps
from ultralytics import YOLO

from prepare_cife_gill_roi import OUT as DATA, ROOT
from train_cife_pilot import validate_rows

OUT=ROOT/'models/cife_gill_locator_v1'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def iou(a,b):
    intersect=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    area=lambda r:max(0,r[2]-r[0])*max(0,r[3]-r[1])
    union=area(a)+area(b)-intersect
    return intersect/union if union else 0.


def checked_data():
    rows=json.loads((DATA/'manifest.json').read_text())
    validate_rows(rows)
    for row in rows:
        if sha(ROOT/row['path'])!=row['reviewed_source_sha256']:
            raise ValueError('Reviewed original has changed')
        x1,y1,x2,y2=row['bbox_xyxy_normalized']
        expected=[(x1+x2)/2,(y1+y2)/2,x2-x1,y2-y1]
        path=DATA/'labels'/row['split']/f'{row["review_id"]}.txt'
        values=path.read_text().split()
        if len(values)!=5 or values[0]!='0' or max(abs(float(a)-b) for a,b in zip(values[1:],expected))>1e-7:
            raise ValueError('Detection labels disagree with reviewed manifest')
    return rows


def main():
    global OUT
    parser=argparse.ArgumentParser()
    parser.add_argument('--allow-assistant-roi',action='store_true')
    parser.add_argument('--version',default='cife_gill_locator_v1')
    parser.add_argument('--epochs',type=int,default=20)
    args=parser.parse_args()
    if not re.fullmatch(r'cife_gill_locator_v\d+',args.version) or not 1<=args.epochs<=200:
        raise ValueError('Invalid version or epoch bound')
    OUT=ROOT/'models'/args.version
    if not args.allow_assistant_roi:
        raise ValueError('Approximate assistant boxes are not expert ground truth; explicit research opt-in required')
    if OUT.exists():
        raise FileExistsError(OUT)
    torch.set_num_threads(4)
    rows=checked_data()
    OUT.mkdir(parents=True)
    inputs=[DATA/'dataset.yaml',DATA/'manifest.json']
    inputs += [DATA/r['detector_image'] for r in rows]
    inputs += [DATA/'labels'/r['split']/f'{r["review_id"]}.txt' for r in rows]
    binding={str(p.relative_to(ROOT)):sha(p) for p in inputs}
    (OUT/'input_hashes.json').write_text(json.dumps(binding,indent=2))
    model=YOLO(str(ROOT/'yolov8n.pt'))
    initial_sha=sha(ROOT/'yolov8n.pt')
    model.train(data=str(DATA/'dataset.yaml'),epochs=args.epochs,imgsz=384,batch=8,nbs=8,
                device='cpu',workers=0,project=str(OUT),name='training',exist_ok=False,
                optimizer='AdamW',lr0=.001,lrf=.1,warmup_epochs=1,weight_decay=.0005,
                freeze=6,amp=False,seed=20261118,deterministic=True,patience=20,
                mosaic=0,mixup=0,copy_paste=0,degrees=5,translate=.03,scale=.1,
                fliplr=.5,flipud=0,hsv_h=0,hsv_s=.1,hsv_v=.1,plots=False,verbose=False)
    for path,digest in binding.items():
        if sha(ROOT/path)!=digest:
            raise ValueError('Data changed during training')
    best=OUT/'training/weights/best.pt'
    final=OUT/'gill_cover_roi_best.pt'
    shutil.copy2(best,final)
    detector=YOLO(str(final))
    test=[r for r in rows if r['split']=='test']
    results=detector.predict([str(DATA/r['detector_image']) for r in test],imgsz=384,conf=.25,
                             max_det=1,device='cpu',verbose=False)
    pred=[];preview=OUT/'review';preview.mkdir()
    for row,result in zip(test,results):
        box=result.boxes.xyxyn.cpu().tolist()[0] if len(result.boxes) else None
        score=float(result.boxes.conf[0]) if box else None
        overlap=iou(row['bbox_xyxy_normalized'],box) if box else 0.
        pred.append(dict(review_id=row['review_id'],path=row['path'],predicted_box=box,
                         reference_box=row['bbox_xyxy_normalized'],score=score,iou=overlap))
        with Image.open(DATA/row['detector_image']) as raw:im=raw.convert('RGB')
        w,h=im.size;draw=ImageDraw.Draw(im)
        for current,colour in [(row['bbox_xyxy_normalized'],'lime'),(box,'red')]:
            if current:draw.rectangle([current[0]*w,current[1]*h,current[2]*w,current[3]*h],outline=colour,width=3)
        draw.text((10,10),f'{row["review_id"]} green=assistant ROI; red=prediction; IoU={overlap:.2f}',fill='magenta',stroke_width=1,stroke_fill='black')
        im.save(preview/f'{row["review_id"]}.jpg',quality=92)
    for start in range(0,len(test),6):
        sheet=Image.new('RGB',(1500,900),'white')
        for i,row in enumerate(test[start:start+6]):
            with Image.open(preview/f'{row["review_id"]}.jpg') as im:
                sheet.paste(ImageOps.pad(im,(500,450),color='white'),(i%3*500,i//3*450))
        sheet.save(preview/f'test_{start//6:02d}.jpg',quality=92)
    report=dict(status='assistant_roi_localizer_research_only_not_deployed',
                checkpoint_sha256=sha(final),initial_checkpoint_sha256=initial_sha,
                data_manifest_sha256=sha(DATA/'manifest.json'),maximum_epochs=args.epochs,imgsz=384,
                test_confidence=.25,max_detections=1,reference='assistant approximate gill-cover boxes, not expert tissue masks',
                old_test_regression=dict(images=len(test),detected=sum(p['predicted_box'] is not None for p in pred),
                                         reference_iou_at_least_05=sum(p['iou']>=.5 for p in pred),
                                         mean_iou=sum(p['iou'] for p in pred)/len(pred)),predictions=pred,
                limitations=['Already viewed same-source regression data, not an independent new benchmark.',
                             '54 approximate region boxes, 32 train; no lesion labels or clinical confirmation.',
                             'Dominant clearly visible lateral gill cover only; multiple/front/dorsal views unsupported.',
                             'No eight-species validation, tissue segmentation, or disease diagnosis.'],
                production_supported_species=[])
    (OUT/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report['old_test_regression'],indent=2),flush=True)


if __name__=='__main__':
    main()
