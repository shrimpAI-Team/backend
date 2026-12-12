"""Evaluate fresh eight-group pilot masks with a frozen validation profile.

Small assistant-reviewed samples are diagnostic, not production certification.
Legacy test observations are deliberately excluded from this fresh-group report.
"""
import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from calibrate_segmentation_counts import SPECIES
from segmentation_data import parse_polygons, validate
from segmentation_model import count_summary, load_segmenter


def mask_matches(actual, predicted, size=512, threshold=.5):
    """Match normalized polygons one-to-one; prioritize number of valid IoU matches."""
    def raster(poly):
        mask=np.zeros((size,size),dtype=np.uint8)
        if len(poly)<3:
            return mask.astype(bool)
        points=np.rint(np.clip(poly,0,1)*(size-1)).astype(np.int32)
        cv2.fillPoly(mask,[points],1)
        return mask.astype(bool)
    ground=[raster(p) for p in actual]
    guesses=[raster(p) for p in predicted]
    overlaps=np.zeros((len(ground),len(guesses)))
    for i,a in enumerate(ground):
        for j,b in enumerate(guesses):
            union=np.logical_or(a,b).sum()
            overlaps[i,j]=np.logical_and(a,b).sum()/union if union else 0
    # Augmenting paths give maximum-cardinality one-to-one IoU>=threshold
    # matching without an additional scipy dependency. IoU only orders ties.
    assigned={}
    def augment(i,seen):
        for j in np.argsort(-overlaps[i]):
            j=int(j)
            if overlaps[i,j]<threshold or j in seen:
                continue
            seen.add(j)
            if j not in assigned or augment(assigned[j],seen):
                assigned[j]=i
                return True
        return False
    for i in range(len(ground)):
        augment(i,set())
    matched=[float(overlaps[i,j]) for j,i in assigned.items()]
    return dict(true_positives=len(matched),false_positives=len(guesses)-len(matched),
                false_negatives=len(ground)-len(matched),matched_mask_ious=matched)


def summarize(rows):
    counts=count_summary(rows)
    tp=sum(r['mask_matching']['true_positives'] for r in rows)
    fp=sum(r['mask_matching']['false_positives'] for r in rows)
    fn=sum(r['mask_matching']['false_negatives'] for r in rows)
    counts.update(mask_precision_iou50=tp/(tp+fp) if tp+fp else 0,
                  mask_recall_iou50=tp/(tp+fn) if tp+fn else 0,
                  mask_true_positives=tp,mask_false_positives=fp,mask_false_negatives=fn,
                  real_multi_images=sum(r['actual']>1 for r in rows))
    return counts


def main(args):
    dataset=args.data.resolve()
    validate(dataset)
    if args.output.exists():
        raise FileExistsError(args.output)
    profile=json.loads(args.calibration.read_text())
    digest=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest()
    if profile['split']!='val' or profile['checkpoint_sha256']!=digest:
        raise ValueError('Calibration must use validation and this exact checkpoint')
    if profile.get('dataset_manifest_sha256')!=hashlib.sha256((dataset/'manifest.json').read_bytes()).hexdigest():
        raise ValueError('Dataset must match the frozen calibration manifest')
    if not profile.get('species_balanced'):
        raise ValueError('Eight-group evaluation requires a species-balanced calibration profile')
    threshold=profile['selected']['threshold']
    rows=[r for r in json.loads((dataset/'manifest.json').read_text())
          if r['split']==args.split and r.get('source_dataset','').startswith('eight:')]
    if {r['species_hint'] for r in rows}!=set(SPECIES):
        raise ValueError('Fresh pilot must include all eight groups')
    args.output.mkdir(parents=True)
    model=load_segmenter(args.checkpoint)
    predictions=[]
    for index,row in enumerate(rows):
        with Image.open(dataset/row['image_path']) as raw:
            rgb=ImageOps.exif_transpose(raw).convert('RGB')
        actual=parse_polygons((dataset/row['label_path']).read_text())
        result=model.predict(rgb,imgsz=profile['imgsz'],conf=threshold,retina_masks=True,verbose=False)[0]
        polygons=result.masks.xyn if result.masks is not None else []
        predictions.append(dict(image=row['image_path'],species_hint=row['species_hint'],
                                actual=len(actual),predicted=len(polygons),
                                reviewer=row.get('reviewer'),label_source=row.get('label_source'),
                                mask_matching=mask_matches(actual,polygons)))
        ground=rgb.copy();draw=ImageDraw.Draw(ground)
        for poly in actual:
            points=[(float(x*ground.width),float(y*ground.height)) for x,y in poly]
            draw.line(points+[points[0]],fill=(0,255,0),width=max(2,ground.width//180))
        pair=Image.new('RGB',(1000,530),'white')
        pair.paste(ground.resize((500,500)),(0,30))
        pair.paste(Image.fromarray(result.plot()[...,::-1]).resize((500,500)),(500,30))
        ImageDraw.Draw(pair).text((4,5),f'{row["species_hint"]} | reference: {len(actual)} | predicted: {len(polygons)} | confidence: {threshold}',fill='black')
        pair.save(args.output/f'{index:02d}_{row["species_hint"]}.jpg')
    by_species={hint:summarize([r for r in predictions if r['species_hint']==hint]) for hint in SPECIES}
    report=dict(split=args.split,checkpoint_sha256=digest,confidence_threshold=threshold,
                imgsz=profile['imgsz'],mask_iou_grid=512,by_species=by_species,
                overall=summarize(predictions),images=predictions,status='experimental_not_deployed',
                limitation='Fresh small assistant-labelled diagnostic pilot. Most groups have one held-out image; not an independent expert benchmark or sufficient deployment evidence.')
    (args.output/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='images'},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--checkpoint',type=Path,required=True)
    parser.add_argument('--calibration',type=Path,required=True)
    parser.add_argument('--split',choices=['val','test'],default='test')
    parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args())
