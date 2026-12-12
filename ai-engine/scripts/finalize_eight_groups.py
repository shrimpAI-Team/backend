"""Compare best/last on validation, then open the fresh eight-group test once.

Never installs the candidate into the serving API. Outputs are immutable runs.
"""
import argparse
import hashlib
import json
import shutil
from argparse import Namespace
from pathlib import Path

from calibrate_segmentation_counts import main as calibrate
from evaluate_eight_groups import main as evaluate


def main(args):
    root=args.model.resolve()
    if not (root/'training_metadata.json').is_file():
        raise ValueError('Wait for training to finish before finalizing')
    candidates=[('best',root/'shrimp_segment_best.pt'),('last',root/'training/weights/last.pt')]
    scored=[]
    for name,path in candidates:
        output=root/f'calibration_{name}.json'
        calibrate(Namespace(data=args.data,checkpoint=path,output=output,imgsz=512,species_balanced=True))
        report=json.loads(output.read_text())
        scored.append((name,path,output,report))
    chosen=min(scored,key=lambda item:(item[3]['selected']['balanced_mae'],-item[3]['selected']['balanced_positive_exact_accuracy']))
    name,checkpoint,profile,report=chosen
    target=root/'eight_group_candidate.pt'
    if target.exists():
        raise FileExistsError(target)
    shutil.copy2(checkpoint,target)
    shutil.copy2(profile,root/'threshold_calibration.json')
    selection=dict(selected=name,checkpoint_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                   criterion='validation species-balanced count MAE with zero observed negative false detections; tie macro exact accuracy',
                   candidates={n:r['selected'] for n,_,_,r in scored},
                   status='experimental_not_deployed',supported_production_species=[],
                   limitation='Small assistant-labelled pilot, not expert-certified; no automatic activation.')
    (root/'candidate_selection.json').write_text(json.dumps(selection,indent=2))
    evaluate(Namespace(data=args.data,checkpoint=target,calibration=root/'threshold_calibration.json',
                       split='test',output=root/'eight_group_test'))
    result=json.loads((root/'eight_group_test/report.json').read_text())
    lines=['# Kết quả pilot 8 nhóm','',
           '**Trạng thái: thử nghiệm, chưa bật trên ứng dụng.**','',
           'Chọn best/last và ngưỡng bằng validation, sau đó mở test mới một lần. Các nhãn là nhãn assistant, chưa được chuyên gia xác nhận.',
           '',f'Checkpoint: `{target.name}`; ngưỡng: {result["confidence_threshold"]}.','',
           '| Nhóm | Ảnh test | Sai số đếm TB | Đếm đúng | Mask precision IoU50 | Mask recall IoU50 |',
           '|---|---:|---:|---:|---:|---:|']
    for hint,m in result['by_species'].items():
        lines.append(f'| {hint} | {m["images"]} | {m["mean_absolute_error"]:.2f} | {m["exact_count_accuracy"]:.1%} | {m["mask_precision_iou50"]:.1%} | {m["mask_recall_iou50"]:.1%} |')
    lines += ['', 'Mỗi nhóm chỉ có 1–2 ảnh test mới; phần lớn là ảnh một con. Tỷ lệ trên mẫu rất nhỏ không chứng minh độ chính xác thực tế. Đếm đúng số lượng vẫn có thể khoanh sai; cần xem cả mask và ảnh đối chiếu trong `eight_group_test`.',
              '', 'Phần 4 còn cần dữ liệu nhiều con cho từng nhóm và test độc lập đủ lớn. Không tự suy ra cm, gram, độ đồng đều hoặc bệnh lý từ checkpoint này.']
    (root/'EIGHT_GROUP_RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(f'Finished experimental report: {root / "EIGHT_GROUP_RESULTS.md"}')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--model',type=Path,required=True)
    main(parser.parse_args())
