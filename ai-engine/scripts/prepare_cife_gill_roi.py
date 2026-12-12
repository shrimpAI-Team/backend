"""Freeze assistant-reviewed approximate lateral gill-cover boxes, NOT tissue masks.

Coordinates were manually selected from rendered 500x390 padded review images.
Disease folder labels are preserved as unverified metadata, never corrected by AI.
"""
import hashlib
import json
from collections import Counter

import yaml
from PIL import Image, ImageOps, ImageDraw

from prepare_cife import ROOT
from train_cife_pilot import validate_rows

REVIEW = ROOT/'disease_data/cife_gill_review_v1'
OUT = ROOT/'disease_data/cife_gill_roi_v2'
# x1,y1,x2,y2 in each review cell's 500x390 padded image, excluding caption.
BOXES = {
 'C0000':[115,205,224,271], 'C0047':[150,194,236,258],
 'C0519':[194,201,284,260], 'C0526':[126,218,230,283],
 'C0547':[274,203,350,259], 'C0558':[151,218,208,258],
 'C0567':[262,176,323,229], 'C0217':[153,191,219,252],
 'C0260':[125,192,186,256], 'C0583':[295,181,371,241],
 'C0594':[139,182,223,240], 'C0608':[145,185,237,249],
 'C0622':[36,191,128,247], 'C0642':[120,216,192,273],
 'C0660':[191,190,252,235], 'C0856':[209,181,272,230],
 'C0355':[248,191,329,261], 'C0692':[250,196,332,271],
 'C0153':[276,190,357,263], 'C0162':[277,193,365,282],
 'C0163':[263,200,365,291], 'C0167':[285,202,376,293],
 'C0183':[276,197,355,273], 'C0176':[270,201,363,278],
 'C0127':[246,198,291,246], 'C0829':[276,180,359,257],
 'C0831':[289,201,383,274], 'C0832':[302,210,403,286],
 'C0364':[132,219,210,269], 'C0728':[110,213,189,275],
 'C0184':[272,198,356,268], 'C0187':[289,190,373,258],
 'C0192':[291,204,378,276], 'C0195':[294,172,378,237],
 'C0835':[277,191,364,253], 'C0841':[281,202,366,272],
 'C0369':[245,166,333,252], 'C0752':[236,173,333,264],
 'C0768':[129,219,211,281], 'C0784':[62,177,144,249],
 'C0001':[123,203,221,267], 'C0045':[130,199,179,247],
 'C0522':[158,234,215,282], 'C0528':[117,230,187,280],
 'C0546':[281,202,347,258], 'C0550':[249,174,331,240],
 'C0563':[112,198,211,280], 'C0231':[146,176,228,238],
 'C0258':[92,210,167,271], 'C0588':[150,192,230,263],
 'C0596':[161,184,251,256], 'C0612':[105,201,194,266],
 'C0252':[76,183,174,248], 'C0646':[105,233,183,291],
}
MULTIPLE = {'C0533','C0539','C0082','C0577','C0295','C0304','C0678','C0681','C0638'}
LOW_LIGHT = {'C0516','C0825','C0579','C0569','C0735','C0758'}
PARTIAL = {'C0838'}
FRONT_BLUR = {'C0578','C0850','C0853','C0401','C0741','C0796','C0800','C0859'}
SOURCE_AMBIGUITY = {'20240625': 'suspected_same_capture_sequence_opposite_labels_expert_review_required'}
# Second visual pass tightens lower edges that included walking appendages.
# v1 is preserved as superseded annotation draft and is never used for training.
BOXES.update({
 'C0260':[125,172,186,227], 'C0594':[139,172,223,224],
 'C0608':[145,174,237,232], 'C0622':[36,178,128,225],
 'C0355':[248,175,329,230], 'C0692':[250,182,332,239],
 'C0153':[276,190,357,247], 'C0162':[277,193,365,258],
 'C0163':[263,200,365,258], 'C0167':[285,202,376,263],
 'C0183':[276,197,355,250], 'C0176':[270,201,363,254],
 'C0829':[276,180,359,237], 'C0831':[289,201,383,253],
 'C0832':[302,210,403,265], 'C0184':[272,191,356,238],
 'C0187':[289,180,373,228], 'C0192':[291,185,378,236],
 'C0195':[294,162,378,215], 'C0835':[277,182,364,232],
 'C0841':[281,188,366,235], 'C0369':[240,153,326,219],
 'C0752':[236,155,333,224], 'C0768':[129,212,211,259],
 'C0784':[62,171,144,228], 'C0231':[146,165,228,222],
 'C0588':[150,175,230,230], 'C0596':[161,174,251,236],
 'C0612':[105,187,194,242], 'C0252':[76,174,174,225],
})


def unpad_box(box, size):
    """Map exact PIL pad preview geometry back to normalized EXIF-oriented image."""
    w,h=size
    contained=ImageOps.contain(Image.new('L',size),(500,390))
    rw,rh=contained.size
    dx,dy=round((500-rw)/2),round((390-rh)/2)
    x1,y1,x2,y2=box
    norm=[(x1-dx)/rw,(y1-dy)/rh,(x2-dx)/rw,(y2-dy)/rh]
    if not (0<=norm[0]<norm[2]<=1 and 0<=norm[1]<norm[3]<=1):
        raise ValueError(f'Invalid/outside image box {box} for {size}: {norm}')
    return norm


def main():
    if OUT.exists():
        raise FileExistsError(OUT)
    candidates=sum([json.loads((REVIEW/name).read_text()) for name in ['candidates.json','candidates_extra.json']],[])
    assert len({r['review_id'] for r in candidates})==len(candidates)
    assert set(BOXES)<=set(r['review_id'] for r in candidates)
    OUT.mkdir(parents=True)
    for split in ['train','val','test']:
        for kind in ['images','labels','crops','overlays']:
            (OUT/kind/split).mkdir(parents=True)
    annotations=[];excluded=[]
    for row in candidates:
        key=row['review_id']
        if key not in BOXES:
            reason='dorsal_or_oblique_view_gill_cover_not_clear'
            if key in MULTIPLE:reason='multiple_foreground_shrimp_or_ambiguous_target'
            elif key in LOW_LIGHT:reason='blur_or_strong_colour_cast_low_visibility'
            elif key in PARTIAL:reason='target_cut_by_frame'
            elif key in FRONT_BLUR:reason='frontal_or_blurred_gill_region_not_clear'
            excluded.append(dict(row,review_decision='exclude_from_roi_pilot',reason=reason))
            continue
        path=ROOT/row['path']
        assert hashlib.sha256(path.read_bytes()).hexdigest()==row['file_sha256']
        with Image.open(path) as raw:im=ImageOps.exif_transpose(raw).convert('RGB')
        norm=unpad_box(BOXES[key],im.size)
        x1,y1,x2,y2=norm; w,h=im.size
        pixels=[round(x1*w),round(y1*h),round(x2*w),round(y2*h)]
        assert pixels[2]-pixels[0]>=32 and pixels[3]-pixels[1]>=32
        small=im.copy();small.thumbnail((768,768))
        name=f'{key}.jpg'; split=row['split']
        small.save(OUT/'images'/split/name,quality=95)
        (OUT/'labels'/split/f'{key}.txt').write_text(f'0 {(x1+x2)/2:.8f} {(y1+y2)/2:.8f} {x2-x1:.8f} {y2-y1:.8f}\n')
        im.crop(pixels).save(OUT/'crops'/split/name,quality=95)
        draw=ImageDraw.Draw(small);sw,sh=small.size
        draw.rectangle([round(x1*sw),round(y1*sh),round(x2*sw),round(y2*sh)],outline=(0,255,90),width=3)
        draw.text((8,8),f'{key}: approximate gill-cover ROI',fill=(255,70,255),stroke_width=1,stroke_fill='black')
        small.save(OUT/'overlays'/split/name,quality=92)
        annotations.append(dict(row,bbox_xyxy_normalized=norm,preview_box=BOXES[key],annotation_type='approximate_gill_cover_box',
                                annotation_author='assistant_visual_review',anatomy_expert_verified=False,
                                disease_label_review='unverified_source_label_preserved',
                                source_label_warning=SOURCE_AMBIGUITY.get(row['day'],'no_clinical_evidence_provided'),
                                reviewed_source_sha256=row['file_sha256'],
                                detector_image=f'images/{split}/{name}',crop_path=f'crops/{split}/{name}',
                                bbox_scope='dominant_clear_lateral_gill_cover_region_not_exposed_gill_tissue'))
    validate_rows(annotations)
    (OUT/'manifest.json').write_text(json.dumps(annotations,indent=2))
    (OUT/'excluded_reviewed.json').write_text(json.dumps(excluded,indent=2))
    (OUT/'dataset.yaml').write_text(yaml.safe_dump(dict(path=str(OUT),train='images/train',val='images/val',test='images/test',names={0:'dominant_lateral_gill_cover_roi'})))
    all_count=len(json.loads((ROOT/'disease_data/cife_day_v1/manifest.json').read_text()))
    report=dict(reviewed_images=len(candidates),annotated=len(annotations),excluded_reviewed=len(excluded),
                not_visually_reviewed=all_count-len(candidates),disease_labels_changed=0,
                excluded_reasons=dict(Counter(r['reason'] for r in excluded)),
                counts={s:dict(Counter(r['label'] for r in annotations if r['split']==s)) for s in ['train','val','test']},
                status='assistant_approximate_roi_drafts_not_expert_or_clinically_verified',
                limitation='No tissue segmentation or verified disease relabelling. Capture-day splits preserved. Old test has already been inspected; subsequent results are exploratory regression. Same animal across dates cannot be ruled out. Other distant/obscured animals are not annotation targets.',
                attribution='Precision Aquatics CIFE, Black Gill Disease v5, CC BY 4.0 as exported README. Modifications: selected subset, assistant approximate boxes, crops, resized copies, preserved originals.',
                source='https://universe.roboflow.com/precision-aquatics-cife/black-gill-disease/dataset/5',
                anatomy_reference='https://www.dfo-mpo.gc.ca/science/aah-saa/diseases-maladies/blgillsp-eng.html')
    (OUT/'review_report.json').write_text(json.dumps(report,indent=2))
    # Contact sheets make every accepted annotation reviewable, not just crops.
    for start in range(0,len(annotations),12):
        batch=annotations[start:start+12];sheet=Image.new('RGB',(1600,900),'white');draw=ImageDraw.Draw(sheet)
        for i,r in enumerate(batch):
            x,y=i%4*400,i//4*300
            with Image.open(OUT/'overlays'/r['split']/f'{r["review_id"]}.jpg') as im:
                im=ImageOps.pad(im,(400,260),color='white');sheet.paste(im,(x,y))
            draw.text((x+4,y+263),f'{r["review_id"]} {r["split"]} {r["label"]}',fill='black')
        sheet.save(OUT/f'annotations_{start//12:02d}.jpg',quality=93)
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':
    main()
