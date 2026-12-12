"""Choose an experimental colour mask configuration on validation only.

Refuse a candidate that returns colour from contaminated masks on this pilot.
Small validation evidence never certifies all eight groups.
"""
import argparse
import json
from pathlib import Path


def select(reports):
    choices=[]
    for source, report in reports:
        if report.get('split')!='val':
            raise ValueError('Only validation may select a profile')
        for setting in report['settings']:
            if setting['incorrect']==0 and setting['correct']>=2:
                choices.append(dict(source=str(source),checkpoint_sha256=report['checkpoint_sha256'],
                                    imgsz=report['imgsz'],threshold=setting['threshold'],
                                    correct=setting['correct'],incorrect=0,
                                    observed_groups=sorted({r['species'] for r in setting['images'] if r['correct']})))
    if not choices:
        return dict(status='not_qualified',reason='No validation configuration produced at least two correct body-colour samples without a contaminated/negative/multi-image acceptance.',
                    deploy=False)
    chosen=max(choices,key=lambda r:(r['correct'],r['threshold']))
    return dict(status='validation_candidate_only',deploy=False,selected=chosen,
                limitation='Eight positive validation images only; evaluate frozen candidate on held-out data and visually inspect before any rollout.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reports',nargs='+',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError(args.output)
    result=select([(p,json.loads(p.read_text())) for p in args.reports])
    args.output.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
