"""Cross-source regression on already-inspected old test, never used for selection."""
import json

import numpy as np
import torch

from train_cife_pilot import ROOT, OUT, NAMES, sha
from evaluate_disease_pilot import metrics


def main():
    target=OUT/'cross_source_regression.json'
    if target.exists():
        raise FileExistsError(target)
    pilot=json.loads((OUT/'report.json').read_text())
    previous=ROOT/'models/disease_balanced_v3'
    old=json.loads((previous/'report.json').read_text())
    manifest=ROOT/'disease_data/curated_v1/manifest.json'
    assert sha(manifest)==old['source_manifest_sha256']
    assert pilot['feature_checkpoint_sha256']==old['feature_checkpoint_sha256']
    assert pilot['preprocessing']==old['preprocessing']
    rows=[r for r in json.loads(manifest.read_text()) if r['split']=='test']
    previous_predictions=json.loads((previous/'old_test_predictions.json').read_text())
    assert [r['path'] for r in rows]==[r['path'] for r in previous_predictions]
    all_features=np.load(previous/'old_test_features.npy')
    assert all_features.shape[0]==len(rows)
    headpath=OUT/'binary_head.npz'
    assert sha(headpath)==pilot['head_sha256']
    head=np.load(headpath)
    scores=torch.softmax(torch.tensor(np.clip((all_features-head['mean'])/head['scale'],-8,8)@head['weight']+head['bias']),dim=1).numpy()
    mapped={'black_gill':'infected_source','black_gill_white_spot_like':'infected_source',
            'no_visible_target_sign':'normal_source'}
    predictions=[]
    for row,score in zip(rows,scores):
        if row['label'] in mapped:
            predictions.append(dict(path=row['path'],source=row['source'],source_label=row['label'],
                                     actual=mapped[row['label']],predicted=NAMES[int(score.argmax())],score=float(score.max())))
    report=dict(status='exploratory_cross_source_old_test_regression',
                used_for_model_selection=False,overall=metrics(predictions,NAMES),
                per_source={s:metrics([r for r in predictions if r['source']==s],NAMES) for s in sorted({r['source'] for r in predictions})},
                predictions=predictions,
                limitations='Already-inspected test, different source label definitions; black-gill and combined signs mapped positive, no-visible-target-sign mapped negative. White-spot-only and yellow-head labels excluded. Not clinical accuracy or eight-species validation. Cached features bound by checkpoint, preprocessing, manifest hash and prediction order.')
    target.write_text(json.dumps(report,indent=2))
    print(json.dumps(report['overall'],indent=2))


if __name__=='__main__':
    main()
