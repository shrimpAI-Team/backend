"""Run the offline tiger-shrimp v5 visual-sign classifier on local images."""

import argparse
import json
from pathlib import Path
from PIL import Image, ImageOps

from tiger_signs_v5 import classify_images


def classify(paths):
    images = []
    paths = [path.resolve(strict=True) for path in paths]
    for path in paths:
        with Image.open(path) as image:
            images.append(ImageOps.exif_transpose(image).convert('RGB'))
    return [dict(image=str(path), visual_sign=sign)
            for path, sign in zip(paths, classify_images(images), strict=True)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs='+')
    args = parser.parse_args()
    print(json.dumps(classify(args.images), indent=2, ensure_ascii=False))
