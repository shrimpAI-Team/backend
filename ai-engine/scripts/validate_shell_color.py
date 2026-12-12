"""Compare mask candidates on validation only; never treat detection as mask truth."""
import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from shell_color import load_segmenter, measure_color, sampling_core
from segmentation_data import parse_polygons, validate


def inspect(checkpoint, dataset, output, imgsz=512, split="val", thresholds=None):
    validate(dataset)
    output.mkdir(parents=True,exist_ok=False)
    stat=checkpoint.stat();model=load_segmenter(str(checkpoint.resolve()),stat.st_mtime_ns,stat.st_size)
    rows=[r for r in json.loads((dataset/'manifest.json').read_text()) if r['split']==split]
    scored=[]
    for index,row in enumerate(rows):
        image=Image.open(dataset/row['image_path']).convert('RGB')
        result=model.predict(image,imgsz=imgsz,conf=.05,retina_masks=True,verbose=False)[0]
        actual=parse_polygons((dataset/row['label_path']).read_text())
        scores=result.boxes.conf.cpu().tolist() if result.boxes is not None else []
        polygons=result.masks.xy if result.masks is not None else []
        ground=np.zeros((image.height,image.width),np.uint8)
        if len(actual)==1:
            cv2.fillPoly(ground,[np.rint(actual[0]*[image.width,image.height]).astype(np.int32)],1)
        candidates=[]
        for confidence,polygon in zip(scores,polygons):
            mask=np.zeros_like(ground)
            if len(polygon)>=3:cv2.fillPoly(mask,[np.rint(polygon).astype(np.int32)],1)
            union=np.count_nonzero(mask|ground)
            iou=float(np.count_nonzero(mask&ground)/union) if union else 0.0
            fraction=float(mask.mean())
            color=measure_color(np.asarray(image),mask)
            core=sampling_core(mask).astype(np.uint8)
            core_count=np.count_nonzero(core)
            purity=float(np.count_nonzero(core&ground)/core_count) if core_count else 0.0
            coverage=float(np.count_nonzero(core&ground)/max(1,np.count_nonzero(ground)))
            candidates.append(dict(score=confidence,iou=iou,body_pixel_precision=purity,body_coverage=coverage,color_assessed=color['assessed'],area_ok=.02<=fraction<=.85))
        scored.append(dict(image=row['image_path'],species=row.get('species_hint'),actual=len(actual),candidates=candidates))
        if actual:
            Image.fromarray(result.plot()[...,::-1]).save(output/f'{index:02d}.jpg')
    settings=[]
    for threshold in (thresholds or [.3,.4,.5,.65,.8]):
        accepted=[]
        for row in scored:
            selected=[r for r in row['candidates'] if r['score']>=threshold]
            if len(selected)==1 and selected[0]['area_ok'] and selected[0]['color_assessed']:
                candidate=selected[0]
                accepted.append(dict(image=row['image'],species=row['species'],correct=row['actual']==1 and candidate['body_pixel_precision']>=.9 and candidate['body_coverage']>=.1,
                                     iou=candidate['iou'],body_pixel_precision=candidate['body_pixel_precision'],body_coverage=candidate['body_coverage']))
        settings.append(dict(threshold=threshold,accepted=len(accepted),correct=sum(r['correct'] for r in accepted),incorrect=sum(not r['correct'] for r in accepted),images=accepted))
    report=dict(checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),imgsz=imgsz,split=split,settings=settings,predictions=scored,
                criterion='For colour sampling: >=90% core pixels inside reference body and >=10% reference-body coverage, single actual animal. This does not certify anatomical segmentation or colour accuracy.',
                limitation='Only eight positive validation images, assistant masks; not evidence of eight-species production accuracy.')
    (output/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(settings,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint',type=Path,required=True)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--imgsz',type=int,default=512)
    args=parser.parse_args();inspect(args.checkpoint,args.data,args.output,args.imgsz)
