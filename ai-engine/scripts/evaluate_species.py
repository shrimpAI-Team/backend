"""Evaluate the selected checkpoint once on the frozen internal test split."""
import hashlib
import json
from pathlib import Path

import numpy as np
from ultralytics import YOLO


def main():
    root = Path(__file__).resolve().parent.parent
    checkpoint = root / 'models/species_curated_v1/shrimp_model_best.pt'
    dataset = root / 'datasets_curated_v1'
    output = root / 'models/species_curated_v1/test_evaluation'
    if output.exists():
        raise FileExistsError('Evaluation already exists; inspect the saved report instead of repeating test selection.')
    manifest = json.loads((dataset / 'manifest.json').read_text(encoding='utf-8'))
    expected = [r for r in manifest if r['split'] == 'test']
    actual = {str(p.relative_to(dataset)) for p in (dataset / 'test').rglob('*') if p.is_file()}
    assert actual == {r['output_path'] for r in expected}, 'Test file set changed'
    for row in expected:
        assert hashlib.sha256((dataset / row['output_path']).read_bytes()).hexdigest() == row['file_sha256']
    model = YOLO(str(checkpoint))
    metrics = model.val(data=str(dataset), split='test', imgsz=224, batch=16,
                        workers=0, project=str(output.parent), name=output.name,
                        plots=True, exist_ok=False)
    matrix = np.asarray(metrics.confusion_matrix.matrix, dtype=int)
    names = [model.names[i] for i in range(len(model.names))]
    # Ultralytics classification matrices: predicted rows, true columns.
    assert int(matrix.sum()) == len(expected)
    rows = []
    for index, name in enumerate(names):
        tp = int(matrix[index, index])
        support = int(matrix[:, index].sum())
        predicted = int(matrix[index, :].sum())
        precision = tp / predicted if predicted else 0
        recall = tp / support if support else 0
        rows.append(dict(label=name, support=support, correct=tp,
                         precision=precision, recall=recall,
                         f1=2 * precision * recall / (precision + recall) if precision + recall else 0))
    errors = sorted([{'actual': names[j], 'predicted': names[i], 'count': int(matrix[i, j])}
                     for i in range(len(names)) for j in range(len(names)) if i != j and matrix[i, j]],
                    key=lambda row: -row['count'])
    report = dict(checkpoint=str(checkpoint), checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
                  dataset=str(dataset), split='test', samples=len(expected),
                  accuracy_top1=float(metrics.top1), accuracy_top5=float(metrics.top5),
                  macro_f1=float(np.mean([r['f1'] for r in rows])),
                  per_class=rows, confusions=errors, matrix=matrix.tolist(),
                  limitation='Internal holdout; labels pending expert review and legacy source IDs unavailable. No non-shrimp rejection evaluated.')
    save_dir = Path(metrics.save_dir)
    (save_dir / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# Species classifier: frozen internal test', '',
             f"Top-1: {metrics.top1:.2%}; top-5: {metrics.top5:.2%}; images: {len(expected)}.", '',
             '| Class | Images | Precision | Recall | F1 |', '|---|---:|---:|---:|---:|']
    lines += [f"| {r['label']} | {r['support']} | {r['precision']:.2%} | {r['recall']:.2%} | {r['f1']:.2%} |" for r in rows]
    lines += ['', report['limitation'], '', 'Production checkpoint was not changed.']
    (save_dir / 'report.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
