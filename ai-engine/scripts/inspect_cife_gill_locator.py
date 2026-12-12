"""Inspect low-score proposals without changing the operational confidence gate."""
import json

from PIL import Image,ImageDraw,ImageOps
from ultralytics import YOLO

from train_cife_gill_locator import DATA, ROOT, iou, sha


def main():
    output=ROOT/'models/cife_gill_locator_v2'
    destination=output/'low_score_diagnostics'
    if destination.exists():raise FileExistsError(destination)
    report=json.loads((output/'report.json').read_text())
    checkpoint=output/'gill_cover_roi_best.pt'
    assert sha(checkpoint)==report['checkpoint_sha256']
    rows=json.loads((DATA/'manifest.json').read_text())
    model=YOLO(str(checkpoint));destination.mkdir()
    diagnostics={}
    for split in ['val','test']:
        selected=[r for r in rows if r['split']==split];pred=[]
        results=model.predict([str(DATA/r['detector_image']) for r in selected],imgsz=384,conf=.001,max_det=1,verbose=False,device='cpu')
        for row,result in zip(selected,results):
            box=result.boxes.xyxyn.cpu().tolist()[0] if len(result.boxes) else None
            score=float(result.boxes.conf[0]) if box else None
            pred.append(dict(review_id=row['review_id'],score=score,box=box,
                             iou=iou(row['bbox_xyxy_normalized'],box) if box else 0.))
            with Image.open(DATA/row['detector_image']) as raw:im=raw.convert('RGB')
            w,h=im.size;draw=ImageDraw.Draw(im)
            for current,colour in [(row['bbox_xyxy_normalized'],'lime'),(box,'orange')]:
                if current:draw.rectangle([current[0]*w,current[1]*h,current[2]*w,current[3]*h],outline=colour,width=3)
            draw.text((8,8),f'{row["review_id"]} LOW-SCORE PROPOSAL, not accepted detection: {score}',fill='magenta',stroke_width=1,stroke_fill='black')
            im.save(destination/f'{row["review_id"]}.jpg',quality=92)
        diagnostics[split]=dict(predictions=pred,reference_iou_at_least_05=sum(p['iou']>=.5 for p in pred),images=len(pred))
        for start in range(0,len(selected),6):
            sheet=Image.new('RGB',(1500,900),'white')
            for i,row in enumerate(selected[start:start+6]):
                with Image.open(destination/f'{row["review_id"]}.jpg') as im:
                    sheet.paste(ImageOps.pad(im,(500,450),color='white'),(i%3*500,i//3*450))
            sheet.save(destination/f'{split}_{start//6:02d}.jpg',quality=92)
    diagnostics['limitation']='Diagnostic proposals at conf=.001 only. No confidence threshold changed, no model selection or deployment based on these viewed test results. IoU uses assistant approximate boxes, not expert anatomy. No clinical accuracy claim.'
    (destination/'report.json').write_text(json.dumps(diagnostics,indent=2))
    print(json.dumps({s:{k:v for k,v in diagnostics[s].items() if k!='predictions'} for s in ['val','test']},indent=2))


if __name__=='__main__':main()
