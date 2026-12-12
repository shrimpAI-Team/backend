"""Report held-out per-class/source errors without selecting thresholds on test."""
import json
from pathlib import Path

import numpy as np
from ultralytics import YOLO

from train_published_disease import ROOT,validate


def metrics(rows,names):
    matrix=np.zeros((len(names),len(names)),dtype=int)
    indices={name:i for i,name in names.items()}
    for row in rows:matrix[indices[row['actual']],indices[row['predicted']]]+=1
    per_class={}
    for i,name in names.items():
        support=int(matrix[i].sum());predicted=int(matrix[:,i].sum());correct=int(matrix[i,i])
        per_class[name]=dict(support=support,precision=correct/predicted if predicted else 0,
                            recall=correct/support if support else None)
    recalls=[r['recall'] for r in per_class.values() if r['recall'] is not None]
    return dict(images=len(rows),top1=sum(r['actual']==r['predicted'] for r in rows)/len(rows),
                macro_recall=float(np.mean(recalls)),per_class=per_class,confusion_matrix=matrix.tolist(),class_order=list(names.values()))


def main(output=None):
    dataset=ROOT/'disease_data/curated_v1';rows=validate(dataset)
    output=Path(output).resolve() if output is not None else ROOT/'models/disease_published_v2'
    target=output/'heldout_detail.json'
    if target.exists():raise FileExistsError(target)
    model=YOLO(str(output/'visual_signs_best.pt'))
    heldout=[r for r in rows if r['split']=='test'];predictions=[]
    results=model.predict([str(dataset/r['path']) for r in heldout],imgsz=224,batch=16,device='cpu',stream=True,verbose=False)
    for row,result in zip(heldout,results):
        predictions.append(dict(path=row['path'],source=row['source'],actual=row['label'],
                                predicted=result.names[result.probs.top1],confidence=float(result.probs.top1conf)))
    report=dict(split='test',status='research_only_not_deployed',overall=metrics(predictions,model.names),
                per_source={source:metrics([r for r in predictions if r['source']==source],model.names) for source in {r['source'] for r in predictions}},
                predictions=predictions,production_supported_species=[],
                limitation='Source-folder labels only; unknown capture independence for Tiger data; test not suitable for eight-species claims. Softmax scores are not calibrated diagnostic probabilities.')
    target.write_text(json.dumps(report,indent=2))
    print(json.dumps(report['overall'],indent=2))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Directory containing the trained checkpoint')
    main(parser.parse_args().output)
