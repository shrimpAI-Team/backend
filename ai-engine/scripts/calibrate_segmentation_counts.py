"""Select a counting threshold on validation only, balancing positives/negatives.

Never use a test split or stress-audit observations to select the threshold.
The resulting profile is experimental; it does not activate application inference.
"""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageOps

from segmentation_data import validate
from segmentation_model import load_segmenter, count_summary


SPECIES = ('tep_kieng', 'the_chan_trang', 'tom_cang_xanh', 'tom_dat',
           'tom_hum', 'tom_hum_dat', 'tom_su', 'tom_tit')


def select_threshold(scored, species_balanced=False):
    if not any(row['actual'] > 0 for row in scored) or not any(row['actual'] == 0 for row in scored):
        raise ValueError('Calibration requires both positive and confirmed-negative validation images')
    if species_balanced and {r.get('species_hint') for r in scored if r['actual'] > 0} & set(SPECIES) != set(SPECIES):
        raise ValueError('Species-balanced calibration requires positive validation images from all eight groups')
    candidates = []
    for threshold in [.05, .1, .15, .2, .25, .3, .4, .5, .65, .8]:
        counts = [dict(actual=row['actual'], predicted=sum(score >= threshold for score in row['scores']), species_hint=row.get('species_hint')) for row in scored]
        positive = count_summary([row for row in counts if row['actual'] > 0])
        negative = count_summary([row for row in counts if row['actual'] == 0])
        by_species = {hint: count_summary([r for r in counts if r['actual'] > 0 and r.get('species_hint') == hint])
                      for hint in SPECIES if any(r['actual'] > 0 and r.get('species_hint') == hint for r in counts)}
        positive_mae = sum(r['mean_absolute_error'] for r in by_species.values()) / len(by_species) if species_balanced else positive['mean_absolute_error']
        positive_exact = sum(r['exact_count_accuracy'] for r in by_species.values()) / len(by_species) if species_balanced else positive['exact_count_accuracy']
        candidates.append(dict(threshold=threshold, positive=positive, negative=negative, by_species=by_species,
                               balanced_positive_exact_accuracy=positive_exact,
                               balanced_mae=(positive_mae + negative['mean_absolute_error']) / 2))
    # Do not let numerous empty images make an all-zero detector look successful.
    feasible = [row for row in candidates if row['negative']['negative_images_with_false_detections'] == 0]
    if not feasible:
        raise ValueError('No candidate threshold avoids detections on negative validation images')
    chosen = min(feasible, key=lambda row: (row['balanced_mae'], -row['balanced_positive_exact_accuracy'], -row['threshold']))
    return chosen, candidates


def main(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    dataset = args.data.resolve()
    validate(dataset)
    rows = [r for r in json.loads((dataset / 'manifest.json').read_text()) if r['split'] == 'val']
    model = load_segmenter(args.checkpoint)
    scored = []
    for index, row in enumerate(rows):
        with Image.open(dataset / row['image_path']) as image:
            rgb = ImageOps.exif_transpose(image).convert('RGB')
        result = model.predict(rgb, imgsz=args.imgsz, conf=.05, verbose=False)[0]
        scores = result.boxes.conf.cpu().tolist() if result.boxes is not None else []
        scored.append(dict(image=row['image_path'], actual=row['instances'], scores=scores,
                           source_dataset=row.get('source_dataset', 'unknown'), species_hint=row.get('species_hint')))
        if index % 30 == 0:
            print(f'Validation inference {index + 1}/{len(rows)}', flush=True)
    chosen, candidates = select_threshold(scored, species_balanced=args.species_balanced)
    report = dict(split='val', selected=chosen, all_candidates=candidates, predictions=scored,
                  checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
                  dataset_manifest_sha256=hashlib.sha256((dataset / 'manifest.json').read_bytes()).hexdigest(),
                  imgsz=args.imgsz, species_balanced=args.species_balanced, status='experimental_not_deployed',
                  note='Validation-selected operating point; not an unbiased accuracy estimate, not an eight-species certification.')
    args.output.write_text(json.dumps(report, indent=2))
    print(json.dumps(chosen, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--imgsz', type=int, default=512)
    parser.add_argument('--species-balanced', action='store_true', help='Weight each of the eight positive groups equally; require all eight on validation')
    main(parser.parse_args())
