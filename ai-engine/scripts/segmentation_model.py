"""Train, evaluate or preview an experimental, single-class shrimp-body segmenter.

This tool never overwrites the species classifier or enables unvalidated metrics
in the application. A manually annotated dataset must pass integrity checks first.
"""
import argparse
import hashlib
import json
import math
import os
import shutil
from pathlib import Path

os.environ.setdefault('YOLO_AUTOINSTALL', 'false')

import cv2
import numpy as np
from PIL import Image, ImageOps

from segmentation_data import validate, new_output


def load_segmenter(checkpoint):
    from ultralytics import YOLO
    checkpoint = checkpoint.resolve()
    if not checkpoint.is_file():
        raise FileNotFoundError(checkpoint)
    model = YOLO(str(checkpoint))
    if model.task != 'segment' or model.names != {0: 'shrimp_body'}:
        raise ValueError('Expected a trained shrimp_body instance segmenter, not a classifier or COCO base model')
    return model


def train(args):
    dataset = args.data.resolve()
    report = validate(dataset)
    if report.get('contains_assistant_labels') and not args.allow_assistant_labels:
        raise ValueError('This pilot contains assistant-reviewed labels, not expert ground truth. Review them or use --allow-assistant-labels for an experimental run only.')
    output = new_output(args.output)
    if args.epochs < 1 or args.batch < 1 or args.imgsz < 32:
        raise ValueError('epochs/batch must be positive and imgsz >=32')
    learning_rate = getattr(args, 'learning_rate', .0005)
    freeze = getattr(args, 'freeze', 10)
    if not math.isfinite(learning_rate) or not 0 < learning_rate <= .01 or freeze < 0:
        raise ValueError('learning-rate must be in (0,.01] and freeze >=0')
    from ultralytics import YOLO
    model = YOLO(args.base)
    if model.task != 'segment':
        raise ValueError('--base must be a segmentation model')
    # Absolute project path avoids Ultralytics silently nesting it under runs/.
    model.train(data=str(dataset / 'data.yaml'), epochs=args.epochs, batch=args.batch,
                imgsz=args.imgsz, device=args.device, workers=0, seed=42,
                project=str(output), name='training', exist_ok=False,
                overlap_mask=False, optimizer='AdamW', lr0=learning_rate,
                nbs=args.batch, warmup_epochs=0, warmup_bias_lr=0,
                freeze=freeze, mosaic=0, mixup=0, copy_paste=0,
                scale=.15, translate=.05, hsv_s=.2, hsv_v=.2,
                amp=False, patience=20)
    best = Path(model.trainer.best)
    if not best.is_file():
        raise FileNotFoundError(f'Training completed without checkpoint: {best}')
    target = output / 'shrimp_segment_best.pt'
    shutil.copy2(best, target)
    metadata = dict(task='segment', classes={0: 'shrimp_body'}, dataset=report,
                    checkpoint_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                    dataset_manifest_sha256=hashlib.sha256((dataset / 'manifest.json').read_bytes()).hexdigest(),
                    source='see_per_image_label_source_in_dataset_manifest', status='experimental_not_deployed',
                    training_profile=dict(nominal_batch=args.batch, optimizer='AdamW',
                                          learning_rate=learning_rate, freeze=freeze,
                                          warmup_epochs=0, mosaic=0),
                    optimizer_updates=getattr(getattr(model.trainer, 'ema', None), 'updates', None))
    (output / 'training_metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(f'Saved experimental checkpoint: {target}')


def evaluate(args):
    dataset = args.data.resolve()
    integrity = validate(dataset)
    output = new_output(args.output)
    if not math.isfinite(args.count_conf) or not 0 < args.count_conf <= 1:
        raise ValueError('--count-conf must be in (0,1]')
    model = load_segmenter(args.checkpoint)
    metrics = model.val(data=str(dataset / 'data.yaml'), split=args.split,
                        imgsz=args.imgsz, batch=args.batch, workers=0,
                        project=str(output.parent), name=output.name, plots=True, exist_ok=False)
    report = dict(split=args.split, dataset=integrity,
                  checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
                  box_map50=float(metrics.box.map50), box_map50_95=float(metrics.box.map),
                  mask_map50=float(metrics.seg.map50), mask_map50_95=float(metrics.seg.map),
                  note='Mask/box AP do not validate count error or physical measurement accuracy.')
    manifest = json.loads((dataset / 'manifest.json').read_text(encoding='utf-8'))
    counts = []
    for row in manifest:
        if row['split'] != args.split:
            continue
        with Image.open(dataset / row['image_path']) as image:
            rgb = ImageOps.exif_transpose(image).convert('RGB')
        result = model.predict(rgb, conf=args.count_conf, imgsz=args.imgsz, verbose=False)[0]
        predicted = len(result.boxes) if result.boxes is not None else 0
        counts.append(dict(image=row['image_path'], actual=row['instances'], predicted=predicted))
    report['count_metrics'] = count_summary(counts) | {'confidence_threshold': args.count_conf}
    positives = [row for row in counts if row['actual'] > 0]
    negatives = [row for row in counts if row['actual'] == 0]
    report['positive_count_metrics'] = count_summary(positives) if positives else None
    report['negative_count_metrics'] = count_summary(negatives) if negatives else None
    report['note'] = 'Count error uses a fixed confidence threshold; mask AP/count metrics do not validate physical measurements.'
    (Path(metrics.save_dir) / 'count_predictions.json').write_text(json.dumps(counts, indent=2), encoding='utf-8')
    (Path(metrics.save_dir) / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


def count_summary(rows):
    if not rows:
        raise ValueError('No images to evaluate')
    errors = [row['predicted'] - row['actual'] for row in rows]
    return dict(images=len(rows), mean_absolute_error=float(np.mean(np.abs(errors))),
                exact_count_accuracy=float(np.mean(np.asarray(errors) == 0)),
                mean_signed_error=float(np.mean(errors)),
                positive_images_missed=sum(row['actual'] > 0 and row['predicted'] == 0 for row in rows),
                negative_images_with_false_detections=sum(row['actual'] == 0 and row['predicted'] > 0 for row in rows))


def instance_summary(polygons, confidences):
    if len(polygons) != len(confidences):
        raise ValueError('Mask/confidence count mismatch')
    objects = []
    for polygon, confidence in zip(polygons, confidences):
        polygon = np.asarray(polygon, dtype=np.float32)
        if polygon.ndim != 2 or polygon.shape[1] != 2 or len(polygon) < 3 or not np.isfinite(polygon).all():
            raise ValueError('Invalid predicted polygon')
        if not math.isfinite(float(confidence)) or not 0 <= confidence <= 1:
            raise ValueError('Invalid object confidence')
        area = float(cv2.contourArea(polygon))
        if area <= 0:
            raise ValueError('Empty predicted mask')
        dimensions = cv2.minAreaRect(polygon)[1]
        objects.append(dict(confidence=round(float(confidence) * 100, 2),
                            polygon_px=polygon.tolist(), area_px2=round(area, 2),
                            projected_major_axis_px=round(float(max(dimensions)), 2)))
    return dict(detected_count=len(objects), instances=objects,
                length_cm=None, weight_g=None, uniformity=None,
                measurement_status='uncalibrated',
                note='Count is a model prediction. Projected mask extent is not anatomical length; no cm/weight/uniformity inferred.')


def predict(args):
    if not math.isfinite(args.conf) or not 0 < args.conf <= 1:
        raise ValueError('--conf must be in (0,1]')
    output = new_output(args.output)
    with Image.open(args.image) as image:
        rgb = ImageOps.exif_transpose(image).convert('RGB')
    model = load_segmenter(args.checkpoint)
    result = model.predict(rgb, imgsz=args.imgsz, conf=args.conf, retina_masks=True, verbose=False)[0]
    polygons = result.masks.xy if result.masks is not None else []
    confidences = result.boxes.conf.cpu().tolist() if result.boxes is not None else []
    report = instance_summary(polygons, confidences)
    report.update(image=str(args.image.resolve()), threshold=args.conf,
                  checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest())
    output.mkdir(parents=True)
    if not cv2.imwrite(str(output / 'overlay.jpg'), result.plot()):
        raise OSError('Could not write overlay')
    (output / 'prediction.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'instances'}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    training = sub.add_parser('train')
    training.add_argument('--data', type=Path, required=True, help='Frozen segmentation dataset directory, not classification folders')
    training.add_argument('--base', default='yolov8n-seg.pt')
    training.add_argument('--epochs', type=int, default=50)
    training.add_argument('--batch', type=int, default=4)
    training.add_argument('--imgsz', type=int, default=640)
    training.add_argument('--device', default='cpu', help='Use 0 for a supported NVIDIA GPU')
    training.add_argument('--learning-rate', type=float, default=.0005)
    training.add_argument('--freeze', type=int, default=10, help='Freeze the first backbone layers for the small-data pilot')
    training.add_argument('--output', type=Path, required=True)
    training.add_argument('--allow-assistant-labels', action='store_true', help='Explicitly allow experimental training on assistant-reviewed pilot labels')
    evaluation = sub.add_parser('evaluate')
    evaluation.add_argument('--data', type=Path, required=True)
    evaluation.add_argument('--checkpoint', type=Path, required=True)
    evaluation.add_argument('--split', choices=['val', 'test'], default='val')
    evaluation.add_argument('--imgsz', type=int, default=640)
    evaluation.add_argument('--batch', type=int, default=4)
    evaluation.add_argument('--count-conf', type=float, default=.5)
    evaluation.add_argument('--output', type=Path, required=True)
    prediction = sub.add_parser('predict')
    prediction.add_argument('--checkpoint', type=Path, required=True)
    prediction.add_argument('--image', type=Path, required=True)
    prediction.add_argument('--conf', type=float, default=.5)
    prediction.add_argument('--imgsz', type=int, default=640)
    prediction.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    {'train': train, 'evaluate': evaluate, 'predict': predict}[args.command](args)
