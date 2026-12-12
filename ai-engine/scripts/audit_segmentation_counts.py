"""Preselected-threshold, qualitative stress check on four real multi-shrimp images.

Visible-instance counts were visually assigned by the assistant. Images may be
cropped/occluded and sources may relate to training images; this is not an
independent benchmark or expert-certified evaluation. Never tune on this audit.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from PIL import Image, ImageOps

from segmentation_model import load_segmenter, count_summary

ROOT = Path(__file__).resolve().parent.parent
REFERENCE_COUNTS = {18: 4, 29: 6, 37: 3, 45: 6}


def main(args):
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    batch = ROOT / 'segmentation/annotation_batch_001'
    with (batch / 'annotation_manifest.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    model = load_segmenter(args.checkpoint)
    if not math.isfinite(args.conf) or not 0 < args.conf <= 1:
        raise ValueError('--conf must be in (0,1]')
    output.mkdir(parents=True)
    counts = []
    for index, actual in REFERENCE_COUNTS.items():
        row = rows[index]
        path = batch / 'images' / row['image']
        with Image.open(path) as image:
            rgb = ImageOps.exif_transpose(image).convert('RGB')
        result = model.predict(rgb, imgsz=args.imgsz, conf=args.conf, retina_masks=True, verbose=False)[0]
        predicted = len(result.boxes) if result.boxes is not None else 0
        counts.append(dict(image=row['image'], image_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           actual=actual, predicted=predicted, reference='assistant_visible_instance_count'))
        Image.fromarray(result.plot()[..., ::-1]).save(output / (Path(row['image']).stem + '.jpg'))
    report = dict(count_metrics=count_summary(counts), images=counts, confidence_threshold=args.conf,
                  checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
                  limitation='Qualitative stress check only; assistant counts, incomplete legacy provenance, cropped/occluded examples. No anatomical mask accuracy measured.')
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--imgsz', type=int, default=384)
    parser.add_argument('--conf', type=float, default=.5, help='Select on validation before running this audit; do not tune on audit outputs')
    main(parser.parse_args())
