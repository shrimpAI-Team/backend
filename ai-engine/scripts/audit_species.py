"""Compare eight-class checkpoints before applying the app's presence gate and adapter."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageOps
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
SUFFIXES = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def counts(rows, threshold):
    correct = sum(actual == predicted for actual, predicted, _ in rows)
    accepted = [
        actual == predicted for actual, predicted, score in rows if score >= threshold
    ]
    return {
        'images': len(rows),
        'top1_correct': correct,
        'correct_below_threshold': correct - sum(accepted),
        'accepted_correct': sum(accepted),
        'accepted_wrong': len(accepted) - sum(accepted),
    }


def evaluate(checkpoint, split_dir, threshold, device):
    model = YOLO(str(checkpoint))
    labels = sorted(model.names.values())
    classes = sorted(path.name for path in split_dir.iterdir() if path.is_dir())
    if labels != classes or len(labels) != 8:
        raise ValueError(f'Checkpoint and dataset must share the eight labels: {classes}')
    files = sorted(
        path for label in labels for path in (split_dir / label).iterdir()
        if path.is_file() and path.suffix.lower() in SUFFIXES
    )
    if {path.parent.name for path in files} != set(labels):
        raise ValueError(f'Every class must contain images in {split_dir}')
    rows = []
    for start in range(0, len(files), 16):
        batch = files[start:start + 16]
        images = []
        for path in batch:
            with Image.open(path) as image:
                images.append(ImageOps.exif_transpose(image).convert('RGB'))
        results = model.predict(images, imgsz=224, device=device, verbose=False)
        for path, result in zip(batch, results, strict=True):
            score = float(result.probs.top1conf) * 100
            rows.append((path.parent.name, result.names[result.probs.top1], score))
    per_class = {}
    for label in labels:
        class_rows = [row for row in rows if row[0] == label]
        confusion = {
            other: sum(predicted == other for _, predicted, _ in class_rows)
            for other in labels if other != label
        }
        per_class[label] = {
            **counts(class_rows, threshold),
            'predicted_as_other': {name: count for name, count in confusion.items() if count},
        }
    return {'overall': counts(rows, threshold), 'per_class': per_class}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoints', nargs='+', type=Path)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'datasets_curated_v1')
    parser.add_argument('--split', choices=('train', 'val', 'test'), default='val')
    parser.add_argument('--threshold', type=float, default=80)
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.threshold <= 100:
        parser.error('--threshold must be between 1 and 100')
    report = {
        'dataset': str(args.dataset.resolve()),
        'split': args.split,
        'threshold': args.threshold,
        'scope': 'Raw classifier scores, before presence gate and species adapter',
        'checkpoints': {
            str(path): evaluate(path, args.dataset / args.split, args.threshold, args.device)
            for path in args.checkpoints
        },
    }
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(report, output, indent=2)


if __name__ == '__main__':
    main()
