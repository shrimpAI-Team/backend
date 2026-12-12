"""Download public GitHub sample files and run an exploratory agreement check.

No authentication, code execution, training or clinical-label claims. This
repository exposes images but no dataset licence; retain in local quarantine.
"""
import concurrent.futures
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import requests
import torch
from PIL import Image,ImageOps,ImageDraw
from ultralytics import YOLO

from prepare_dataset import fingerprint,related

ROOT=Path(__file__).resolve().parent.parent
REPO='eshaanmathakari/shrimpInfectionDetection'


def main():
    torch.set_num_threads(4)
    output=ROOT/'disease_data/external/github_shrimp_exploratory_v2'
    if output.exists():raise FileExistsError(output)
    revision=requests.get(f'https://api.github.com/repos/{REPO}/commits/main',timeout=60);revision.raise_for_status();commit=revision.json()['sha']
    tree=requests.get(f'https://api.github.com/repos/{REPO}/git/trees/{commit}?recursive=1',timeout=60);tree.raise_for_status()
    files=[r for r in tree.json()['tree'] if r['path'].startswith('dataset/Image_dataset/test/') and r['path'].lower().endswith(('.jpg','.jpeg','.png'))]
    output.mkdir(parents=True)
    known=json.loads((ROOT/'disease_data/curated_v1/manifest.json').read_text())
    def download(item):
        relative=item['path'];label=relative.split('/')[-2]
        url=f'https://raw.githubusercontent.com/{REPO}/{commit}/{relative}'
        response=requests.get(url,timeout=120);response.raise_for_status();body=response.content
        if hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()!=item['sha']:raise ValueError('Git blob hash mismatch')
        target=output/'images'/label/(item['sha']+Path(relative).suffix.lower());target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(body)
        exact,phash,dhash=fingerprint(target)
        record=dict(path=str(target.relative_to(output)),source_path=relative,source_url=url,source_label=label,
                    sha256=hashlib.sha256(body).hexdigest(),pixels_sha256=exact,phash=phash,dhash=dhash)
        record['related_known']=[r['path'] for r in known if related(record,r)]
        return record
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:rows=list(pool.map(download,files))
    (output/'manifest.json').write_text(json.dumps(rows,indent=2))
    settings=json.loads((ROOT/'models/disease_balanced_v3/report.json').read_text())
    checkpoint=ROOT/settings['feature_checkpoint']
    if hashlib.sha256(checkpoint.read_bytes()).hexdigest()!=settings['feature_checkpoint_sha256']:raise ValueError('Wrong feature checkpoint')
    headpath=ROOT/'models/disease_balanced_v3/balanced_head.npz'
    if hashlib.sha256(headpath.read_bytes()).hexdigest()!=settings['head_sha256']:raise ValueError('Wrong classification head')
    head=np.load(headpath);model=YOLO(str(checkpoint));classes=settings['classes'];predictions=[]
    novel=[r for r in rows if not r['related_known']]
    for row in novel:
        with Image.open(output/row['path']) as image:rgb=ImageOps.pad(ImageOps.exif_transpose(image).convert('RGB'),(224,224),color=(114,114,114))
        feature=model.predict(rgb,imgsz=224,embed=[settings['feature_layer']],verbose=False)[0].detach().cpu().numpy().reshape(-1)
        normalized=np.clip((feature-head['mean'])/head['scale'],-8,8)
        scores=torch.softmax(torch.tensor(normalized@head['weight']+head['bias']),dim=0).numpy()
        predictions.append(dict(path=row['path'],source_label=row['source_label'],predicted=classes[str(int(np.argmax(scores)))],score=float(np.max(scores))))
    sheets=output/'review';sheets.mkdir()
    for offset in range(0,len(predictions),16):
        sheet=Image.new('RGB',(1200,880),'white');draw=ImageDraw.Draw(sheet)
        for i,row in enumerate(predictions[offset:offset+16]):
            with Image.open(output/row['path']) as raw:im=ImageOps.exif_transpose(raw).convert('RGB');im.thumbnail((290,175))
            x=i%4*300;y=i//4*220;sheet.paste(im,(x,y));draw.text((x,y+177),row['source_label']+' -> '+row['predicted'],fill='black')
        sheet.save(sheets/f'page_{offset//16}.jpg')
    expected={'healthy':'no_visible_target_sign','wssv':'white_spot_like'}
    by_label={label:dict(images=sum(r['source_label']==label for r in predictions),predictions=dict(Counter(r['predicted'] for r in predictions if r['source_label']==label))) for label in expected}
    report=dict(source=f'https://github.com/{REPO}',commit=commit,downloaded=len(rows),excluded_related_to_known=sum(bool(r['related_known']) for r in rows),tested=len(predictions),
                by_source_label=by_label,label_agreement=sum(r['predicted']==expected.get(r['source_label']) for r in predictions)/len(predictions) if predictions else None,
                predictions=predictions,status='exploratory_only_not_training_data',new_confirmed_black_gill_images=0,
                limitation='Repository has no explicit dataset licence or clinical confirmation; labels may be web-derived. No black-gill positive class. Agreement is not diagnostic accuracy or black-gill recall. No training or production changes.')
    (output/'report.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='predictions'},indent=2),flush=True)


if __name__=='__main__':main()
