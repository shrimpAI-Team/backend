"""Train an isolated binary CIFE head; select on validation, inspect test once.

This learns source folder labels, not a clinically validated disease diagnosis.
"""
import hashlib
import json

import numpy as np
import torch
from ultralytics import YOLO

from prepare_cife import OUTPUT as DATA, ROOT
from prepare_dataset import related
from improve_black_gill import features, weights
from evaluate_disease_pilot import metrics

NAMES = {0:'infected_source', 1:'normal_source'}
OUT = ROOT/'models/cife_binary_v1'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_rows(rows):
    if not rows:
        raise ValueError('Empty data')
    for split in ['train','val','test']:
        if {r['label'] for r in rows if r['split']==split} != set(NAMES.values()):
            raise ValueError(f'Missing class: {split}')
    for i,row in enumerate(rows):
        if row.get('related_known'):
            raise ValueError('Previously exposed image')
        for other in rows[:i]:
            if row['split'] != other['split'] and (row['day']==other['day'] or related(row,other)):
                raise ValueError('Capture-day or near-image split leakage')


def predictions(rows, scores):
    return [dict(path=r['path'],day=r['day'],actual=r['label'],predicted=NAMES[int(s.argmax())],
                 score=float(s.max())) for r,s in zip(rows,scores)]


def main():
    torch.set_num_threads(4)
    if OUT.exists():
        raise FileExistsError(OUT)
    rows=json.loads((DATA/'manifest.json').read_text())
    validate_rows(rows)
    for row in rows:
        if sha(ROOT/row['path']) != row['file_sha256']:
            raise ValueError('Image changed since audit')
    baseline_report_path=ROOT/'models/disease_balanced_v3/report.json'
    baseline=json.loads(baseline_report_path.read_text())
    checkpoint=ROOT/baseline['feature_checkpoint']
    oldhead=ROOT/'models/disease_balanced_v3/balanced_head.npz'
    assert sha(checkpoint)==baseline['feature_checkpoint_sha256']
    assert sha(oldhead)==baseline['head_sha256']
    OUT.mkdir(parents=True)
    (OUT/'data_manifest.json').write_text(json.dumps(rows,indent=2))
    model=YOLO(str(checkpoint))
    layer=baseline['feature_layer']
    train=[r for r in rows if r['split']=='train']
    val=[r for r in rows if r['split']=='val']
    test=[r for r in rows if r['split']=='test']
    x=features(model,train,ROOT,layer,OUT/'train_features.npy')
    v=features(model,val,ROOT,layer,OUT/'val_features.npy')
    mean=x.mean(0);scale=np.maximum(x.std(0),.05)
    x=torch.tensor(np.clip((x-mean)/scale,-8,8))
    v=np.clip((v-mean)/scale,-8,8)
    target=torch.tensor([0 if r['label']=='infected_source' else 1 for r in train])
    sample_weight=torch.tensor(weights(train))
    candidates=[]
    for penalty in [.01,.1,1.]:
        w=torch.zeros((x.shape[1],2),requires_grad=True);b=torch.zeros(2,requires_grad=True)
        opt=torch.optim.LBFGS([w,b],max_iter=120,line_search_fn='strong_wolfe')
        def closure():
            opt.zero_grad()
            loss=(torch.nn.functional.cross_entropy(x@w+b,target,reduction='none')*sample_weight).sum()+penalty*w.square().sum()/2
            loss.backward();return loss
        opt.step(closure)
        wv,bv=w.detach().numpy(),b.detach().numpy()
        score=torch.softmax(torch.tensor(v@wv+bv),dim=1).numpy()
        report=metrics(predictions(val,score),NAMES)
        candidates.append((report['macro_recall'],penalty,wv,bv,report))
        print(f'Validation L2={penalty}, balanced accuracy={report["macro_recall"]:.4f}',flush=True)
    _,penalty,w,b,validation=max(candidates,key=lambda c:c[0])
    np.savez(OUT/'binary_head.npz',mean=mean,scale=scale,weight=w,bias=b)
    # Save the selection before accessing test features or test predictions.
    selection=dict(l2=penalty,validation=validation,threshold='binary_argmax_fixed_no_test_tuning')
    (OUT/'selection.json').write_text(json.dumps(selection,indent=2))
    t=features(model,test,ROOT,layer,OUT/'old_test_features.npy')
    score=torch.softmax(torch.tensor(np.clip((t-mean)/scale,-8,8)@w+b),dim=1).numpy()
    pred=predictions(test,score)
    frozen=np.load(oldhead)
    oldscore=np.clip((t-frozen['mean'])/frozen['scale'],-8,8)@frozen['weight']+frozen['bias']
    oldnames={int(k):v for k,v in baseline['classes'].items()}
    oldpred=[dict(path=r['path'],day=r['day'],actual=r['label'],
                  predicted='infected_source' if oldnames[int(s.argmax())] in {'black_gill','black_gill_white_spot_like'} else 'normal_source')
             for r,s in zip(test,oldscore)]
    report=dict(status='experimental_not_deployed',classes=NAMES,source='CIFE v5 CC BY 4.0, source-folder annotations',
                feature_checkpoint=str(checkpoint.relative_to(ROOT)),feature_checkpoint_sha256=sha(checkpoint),feature_layer=layer,
                head_sha256=sha(OUT/'binary_head.npz'),source_manifest_sha256=sha(DATA/'manifest.json'),
                preprocessing='exif_rgb_letterbox_224_gray114_then_embed',selection=selection,
                validation_candidates=[dict(l2=p,metrics=m) for _,p,_,_,m in candidates],
                test=metrics(pred,NAMES),frozen_previous_model_binary_mapping=metrics(oldpred,NAMES),
                test_predictions=pred,previous_model_test_predictions=oldpred,
                data_counts={s:sum(r['split']==s for r in rows) for s in ['train','val','test']},
                production_supported_species=[],
                limitations=['Source folder labels have no per-animal clinical evidence.',
                             'Filename dates separate capture days, not verified animals or farms.',
                             'Only one reserved day in validation and one in test; small domain scope.',
                             'Binary infected/normal source labels; no gill localization or cause diagnosis.',
                             'Previous-model binary collapse is an exploratory mapping of different label schemes.',
                             'Feature CNN is frozen; trained a new weighted binary classifier head only.',
                             'No eight-species validation or calibrated medical probabilities.'])
    (OUT/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:report[k] for k in ['test','frozen_previous_model_binary_mapping','data_counts']},indent=2),flush=True)


if __name__=='__main__':
    main()
