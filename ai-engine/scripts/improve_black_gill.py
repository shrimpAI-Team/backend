"""Source/class/capture-balanced classifier head on frozen disease features.

Preserve complete images via letterbox; augment TRAIN only. Source labels are
not clinical confirmations. Old test is regression data, no fresh accuracy claim.
"""
import hashlib
import json
from collections import Counter,defaultdict
from pathlib import Path

import numpy as np
import torch
from PIL import Image,ImageOps,ImageEnhance
from ultralytics import YOLO

from train_published_disease import ROOT,validate
from evaluate_disease_pilot import metrics
from tiger_signs_v5 import prepare_view


def weights(rows):
    groups=defaultdict(set);sizes=Counter();sources=defaultdict(set)
    for r in rows:
        sources[r['label']].add(r['source']);groups[r['label'],r['source']].add(r['group']);sizes[r['label'],r['source'],r['group']]+=1
    w=np.array([1/(len(sources)*len(sources[r['label']])*len(groups[r['label'],r['source']])*sizes[r['label'],r['source'],r['group']]) for r in rows],dtype=np.float32)
    return w/w.sum()


def image_for(row,root):
    with Image.open(root/row['path']) as raw:im=ImageOps.exif_transpose(raw).convert('RGB')
    if row.get('variant')=='flip':im=ImageOps.mirror(im)
    if row.get('variant')=='light':im=ImageEnhance.Brightness(im).enhance(1.12)
    if row.get('variant')=='dark':im=ImageEnhance.Brightness(im).enhance(.88)
    return prepare_view(im, row.get('rotation', 0))


def features(model,rows,root,layer,output):
    values=[]
    for start in range(0,len(rows),16):
        images=[image_for(r,root) for r in rows[start:start+16]]
        embeddings=model.predict(images,imgsz=224,embed=[layer],verbose=False)
        values.extend(t.detach().cpu().numpy().reshape(-1) for t in embeddings)
        if start%160==0:print(f'Features {start+len(images)}/{len(rows)}',flush=True)
    answer=np.asarray(values,np.float32);np.save(output,answer);return answer


def predictions(rows,scores,names):
    return [dict(path=r['path'],source=r['source'],actual=r['label'],predicted=names[int(np.argmax(s))],confidence=float(np.max(s))) for r,s in zip(rows,scores)]


def main():
    torch.set_num_threads(4)
    data=ROOT/'disease_data/curated_v1';rows=validate(data)
    output=ROOT/'models/disease_balanced_v3'
    if output.exists():raise FileExistsError(output)
    output.mkdir(parents=True)
    checkpoint=ROOT/'models/disease_published_v2/visual_signs_best.pt';model=YOLO(str(checkpoint));names=model.names
    labels={v:k for k,v in names.items()};layer=len(model.model.model)-2
    train=[dict(r,variant='original') for r in rows if r['split']=='train']
    # New training variants, not new independent diseased animals.
    additions=[dict(r,variant=variant) for r in train if r['label']=='black_gill' for variant in ['flip','light','dark']]
    train+=additions
    val=[r for r in rows if r['split']=='val'];test=[r for r in rows if r['split']=='test']
    (output/'training_manifest.json').write_text(json.dumps(train,indent=2))
    augdir=ROOT/'disease_data/black_gill_augmented_train';augdir.mkdir(exist_ok=False)
    for i,r in enumerate(additions):image_for(r,data).save(augdir/f'{i:04d}_{r["variant"]}.jpg')
    (augdir/'manifest.json').write_text(json.dumps(additions,indent=2))
    x=features(model,train,data,layer,output/'train_features.npy');v=features(model,val,data,layer,output/'val_features.npy')
    mean=x.mean(0);scale=np.maximum(x.std(0),.05)
    x=torch.tensor(np.clip((x-mean)/scale,-8,8));v=np.clip((v-mean)/scale,-8,8)
    target=torch.tensor([labels[r['label']] for r in train]);sample_weight=torch.tensor(weights(train))
    candidates=[]
    for penalty in [.01,.1,1.]:
        w=torch.zeros((x.shape[1],len(names)),requires_grad=True);b=torch.zeros(len(names),requires_grad=True)
        opt=torch.optim.LBFGS([w,b],max_iter=120,line_search_fn='strong_wolfe')
        def closure():
            opt.zero_grad();loss=(torch.nn.functional.cross_entropy(x@w+b,target,reduction='none')*sample_weight).sum()+penalty*w.square().sum()/2;loss.backward();return loss
        opt.step(closure)
        wv,bv=w.detach().numpy(),b.detach().numpy();scores=torch.softmax(torch.tensor(v@wv+bv),dim=1).numpy()
        report=metrics(predictions(val,scores,names),names);candidates.append((report['macro_recall'],penalty,wv,bv,report))
        print(f'Validation L2={penalty}, macro recall={report["macro_recall"]:.4f}',flush=True)
    chosen=max(candidates,key=lambda r:r[0]);_,penalty,w,b,validation=chosen
    np.savez(output/'balanced_head.npz',mean=mean,scale=scale,weight=w,bias=b)
    # Selection fixed before accessing old test; never tune from regression results.
    t=features(model,test,data,layer,output/'old_test_features.npy');t=np.clip((t-mean)/scale,-8,8)
    scores=torch.softmax(torch.tensor(t@w+b),dim=1).numpy();pred=predictions(test,scores,names)
    report=dict(status='research_only_not_deployed',classes=names,feature_checkpoint=str(checkpoint.relative_to(ROOT)),
                head_sha256=hashlib.sha256((output/'balanced_head.npz').read_bytes()).hexdigest(),
                training_manifest_sha256=hashlib.sha256((output/'training_manifest.json').read_bytes()).hexdigest(),
                source_manifest_sha256=hashlib.sha256((data/'manifest.json').read_bytes()).hexdigest(),
                feature_checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),feature_layer=layer,
                preprocessing='exif_rgb_letterbox_224_gray114_then_embed',regularization=penalty,
                augmented_train_images=len(additions),new_independent_images=0,validation=validation,
                validation_candidates=[dict(l2=p,metrics=m) for _,p,_,_,m in candidates],old_test_regression=metrics(pred,names),
                old_test_per_source={s:metrics([r for r in pred if r['source']==s],names) for s in {r['source'] for r in pred}},
                production_supported_species=[],limitation='Old test already inspected; targeted improvement is not a new independent benchmark. No eight-species disease claims or calibrated diagnosis.')
    (output/'report.json').write_text(json.dumps(report,indent=2));(output/'old_test_predictions.json').write_text(json.dumps(pred,indent=2))
    print(json.dumps(report['old_test_regression'],indent=2),flush=True)


if __name__=='__main__':main()
