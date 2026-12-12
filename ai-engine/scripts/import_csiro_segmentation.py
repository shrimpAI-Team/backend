"""Import labelled frames from the CC-BY-4.0 CSIRO prawn archive.

Only images explicitly present in the first published fold are used. The archive
also lists unlabelled images; they MUST NOT be converted to negative examples.
Group by capture date/pond; the dataset builder additionally groups near matches.
"""
import csv
import hashlib
import json
import tarfile
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from segmentation_data import parse_polygons, sha, build

ROOT = Path(__file__).resolve().parent.parent


def main():
    archive_path = ROOT / 'segmentation/external/csiro_56434/dataset.tar'
    batch = ROOT / 'segmentation/annotation_batch_csiro'
    output = ROOT / 'segmentation/datasets/csiro_v1'
    if batch.exists() or output.exists():
        raise FileExistsError('Preserve existing imported versions')
    frames, annotations = {}, defaultdict(list)
    with tarfile.open(archive_path, 'r:') as archive:
        for member in archive:
            if '/annotations/1fold/' in member.name and member.name.endswith('.json'):
                data = json.load(archive.extractfile(member))
                frames.update({row['id']: row for row in data['images']})
                for annotation in data['annotations']:
                    annotations[annotation['image_id']].append(annotation)
            if member.name.endswith('all_annotations.json'):
                all_declared_images = len(json.load(archive.extractfile(member))['images'])
                break
    labels, excluded = {}, []
    for image_id, image in frames.items():
        name = Path(image['file_name']).name
        try:
            if not annotations[image_id]:
                raise ValueError('No explicit positive annotations; cannot assume negative')
            lines = []
            for annotation in annotations[image_id]:
                segments = annotation['segmentation']
                if annotation.get('iscrowd') or not isinstance(segments, list) or len(segments) != 1:
                    raise ValueError('Crowd/RLE/multipart annotation needs separate review')
                points = np.asarray(segments[0], dtype=np.float32).reshape(-1, 2)
                # Remove redundant vertices while retaining subpixel-scale detail.
                points = cv2.approxPolyDP(points.reshape(-1, 1, 2), .5, True).reshape(-1, 2)
                normalized = np.clip(points / [image['width'], image['height']], 0, 1)
                line = '0 ' + ' '.join(f'{value:.7f}' for value in normalized.flatten())
                parse_polygons(line)
                lines.append(line)
            labels[name] = '\n'.join(lines) + '\n'
        except (ValueError, KeyError) as exc:
            excluded.append(dict(image=name, reason=str(exc)))
    (batch / 'images').mkdir(parents=True)
    (batch / 'labels').mkdir()
    rows = []
    with tarfile.open(archive_path, 'r:') as archive:
        for member in archive:
            name = Path(member.name).name
            if '/images/' not in member.name or name not in labels or not member.isfile():
                continue
            if member.size > 20_000_000:
                raise ValueError('Unexpected image size')
            image_path = batch / 'images' / name
            if image_path.exists():
                raise ValueError('Duplicate image basename')
            image_path.write_bytes(archive.extractfile(member).read())
            (batch / 'labels' / (Path(name).stem + '.txt')).write_text(labels[name])
            parts = name.split('_')
            rows.append(dict(image=name, group_id='csiro_' + '_'.join(parts[:2]), species_hint='tom_su',
                             sha256=sha(image_path), include='yes', reviewed='yes', confirmed_empty='no',
                             reviewer='CSIRO_published_annotations', label_source='CSIRO_CC_BY_4_0_polygon_simplified_0_5px',
                             notes='Annotation semantics from provider; independent expert verification not performed here.'))
    if len(rows) != len(labels):
        raise ValueError('Some labelled images were not found in archive')
    with (batch / 'annotation_manifest.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    attribution = dict(title='Aquaculture Dataset: Black Tiger Prawn Segmentation',
                       authors='Xi, Mingze; Rahman, Ashfaqur; Nguyen, Chuong; Arnold, Stuart; McCulloch, John',
                       provider='CSIRO, 2022', doi='10.25919/02ve-8m73',
                       source='https://data.csiro.au/collection/csiro:56434',
                       license='CC BY 4.0', license_url='https://creativecommons.org/licenses/by/4.0/',
                       modification='COCO polygon to YOLO shrimp_body; 0.5px contour simplification; regrouped capture splits.',
                       archive_sha256=hashlib.sha256(archive_path.read_bytes()).hexdigest(),
                       archive_declared_images=all_declared_images, published_fold_images=len(frames),
                       imported_images=len(rows), imported_instances=sum(len(parse_polygons(labels[row['image']])) for row in rows),
                       excluded_images=excluded)
    (batch / 'ATTRIBUTION.json').write_text(json.dumps(attribution, indent=2))
    print(json.dumps({key: value for key, value in attribution.items() if key != 'excluded_images'}, indent=2), flush=True)
    build(batch, output)
    (output / 'ATTRIBUTION.json').write_text(json.dumps(attribution, indent=2))


if __name__ == '__main__':
    main()
