"""One-time held-out evaluation of the frozen initial presence gate."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from predict import load_model, predict_shrimp
from presence_gate import load_gate, score_feature
from train_presence_gate import embed_images, presence_stats

ROOT = Path(__file__).resolve().parent.parent


def main(regression_image=None):
    directory = ROOT / 'models/presence_gate_v1'
    output = directory / 'holdout_report.json'
    if output.exists():
        raise FileExistsError('Read the saved report; do not repeatedly select thresholds using the holdout')
    curated = ROOT / 'datasets_curated_v1'
    positive = [dict(path=str(curated / row['output_path']), label=1) for row in json.loads((curated / 'manifest.json').read_text()) if row['split'] == 'test']
    negatives = [row for row in json.loads((directory / 'manifest.json').read_text()) if row['label'] == 0 and row['split'] == 'test']
    rows = positive + negatives
    model, version = load_model()
    parameters, metadata = load_gate(version)
    features = embed_images(model, [row['path'] for row in rows], metadata['feature_layer'])
    scores = np.asarray([score_feature(feature, parameters) for feature in features])
    stats = presence_stats(scores, [row['label'] for row in rows], metadata['lower_threshold'], metadata['upper_threshold'])
    report = dict(validation=metadata['validation'], holdout=stats,
                  lower_threshold=metadata['lower_threshold'], upper_threshold=metadata['upper_threshold'],
                  model_version=version, gate_version=metadata['artifact_sha256'][:12],
                  limitations=metadata['limitations'], scope='Internal holdout only; not all non-shrimp categories or real-camera conditions.')
    (directory / 'holdout_predictions.json').write_text(json.dumps([dict(path=row['path'], actual=row['label'], score=float(score)) for row, score in zip(rows, scores)], indent=2), encoding='utf-8')
    if regression_image:
        result = predict_shrimp(str(regression_image))
        report['user_regression'] = dict(image_name=regression_image.name,
                                         success=result.get('success'), image_content_status=result.get('image_content_status'),
                                         species=result.get('species'), candidate_species=result.get('candidate_species'))
        assert result['success'] and result['image_content_status'] == 'no_shrimp'
        assert result.get('candidate_species') is None
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--regression-image', type=Path)
    main(parser.parse_args().regression_image)
