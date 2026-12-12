"""Paired whole-image versus manually supplied ROI experiment on fixed subset.

Upper-bound crop experiment; does not include errors of automatic localization.
Source disease labels remain unverified and are not relabelled by the assistant.
"""
import json

import numpy as np
import torch
from ultralytics import YOLO

from prepare_cife_gill_roi import ROOT, OUT as DATA
from train_cife_gill_locator import checked_data,sha
from train_cife_pilot import NAMES, predictions
from improve_black_gill import features, weights
from evaluate_disease_pilot import metrics

OUT=ROOT/'models/cife_gill_crop_v1'


def train_variant(model,rows,variant,layer):
    folder=OUT/variant;folder.mkdir()
    changed=[dict(r,path=str((DATA/r['crop_path']).relative_to(ROOT))) if variant=='manual_roi' else dict(r) for r in rows]
    train=[r for r in changed if r['split']=='train'];val=[r for r in changed if r['split']=='val'];test=[r for r in changed if r['split']=='test']
    x=features(model,train,ROOT,layer,folder/'train_features.npy')
    v=features(model,val,ROOT,layer,folder/'val_features.npy')
    mean=x.mean(0);scale=np.maximum(x.std(0),.05)
    x=torch.tensor(np.clip((x-mean)/scale,-8,8));v=np.clip((v-mean)/scale,-8,8)
    target=torch.tensor([0 if r['label']=='infected_source' else 1 for r in train])
    sample_weight=torch.tensor(weights(train));candidates=[]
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
    _,penalty,w,b,validation=max(candidates,key=lambda c:c[0])
    np.savez(folder/'binary_head.npz',mean=mean,scale=scale,weight=w,bias=b)
    selection=dict(l2=penalty,validation=validation,candidates=[dict(l2=p,metrics=m) for _,p,_,_,m in candidates])
    (folder/'selection.json').write_text(json.dumps(selection,indent=2))
    t=features(model,test,ROOT,layer,folder/'old_test_features.npy')
    score=torch.softmax(torch.tensor(np.clip((t-mean)/scale,-8,8)@w+b),dim=1).numpy()
    pred=predictions(test,score)
    answer=dict(selection=selection,old_test_regression=metrics(pred,NAMES),predictions=pred,
                head_sha256=sha(folder/'binary_head.npz'),classes=NAMES)
    (folder/'report.json').write_text(json.dumps(answer,indent=2))
    print(variant,json.dumps(answer['old_test_regression']),flush=True)
    return answer


def main():
    if OUT.exists():raise FileExistsError(OUT)
    rows=checked_data();torch.set_num_threads(4)
    baseline=json.loads((ROOT/'models/disease_balanced_v3/report.json').read_text())
    checkpoint=ROOT/baseline['feature_checkpoint']
    assert sha(checkpoint)==baseline['feature_checkpoint_sha256']
    OUT.mkdir(parents=True)
    binding={str((DATA/r['crop_path']).relative_to(ROOT)):sha(DATA/r['crop_path']) for r in rows}
    binding[str((DATA/'manifest.json').relative_to(ROOT))]=sha(DATA/'manifest.json')
    (OUT/'input_hashes.json').write_text(json.dumps(binding,indent=2))
    model=YOLO(str(checkpoint));layer=baseline['feature_layer']
    results={variant:train_variant(model,rows,variant,layer) for variant in ['whole_image','manual_roi']}
    for path,digest in binding.items():
        assert sha(ROOT/path)==digest
    report=dict(status='exploratory_unverified_source_label_experiment_not_deployed',
                feature_checkpoint=baseline['feature_checkpoint'],feature_checkpoint_sha256=sha(checkpoint),feature_layer=layer,
                preprocessing='exif_rgb_letterbox_224_gray114_then_embed',
                data_manifest_sha256=sha(DATA/'manifest.json'),results=results,production_supported_species=[],
                limitations=['Manual ROI upper-bound experiment, not an automatic disease pipeline.',
                             'Same 32 train, 12 validation, 10 previously viewed test images for both variants.',
                             'Validation has only 2 normal images and highly correlated frames; unstable selection.',
                             'Disease source labels are unconfirmed; suspicious similar opposite-label sequences retained as uncertainty, never clinically relabelled.',
                             'Assistant boxes approximate gill cover, not anatomically verified tissue masks.',
                             'No independent external ROI-labelled set, diagnosis or eight-species claim.'])
    (OUT/'report.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':main()
