import contextlib
import csv
import io
import json
import tempfile
import unittest
import zipfile
import sys
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from segmentation_data import build, import_labels, parse_polygons, read_batch, sha, validate
from segmentation_model import count_summary, instance_summary, load_segmenter, train
from calibrate_segmentation_counts import select_threshold, SPECIES


class SegmentationTests(unittest.TestCase):
    def test_species_calibration_does_not_let_majority_hide_missing_groups(self):
        rows = [{'actual': 1, 'scores': [.3], 'species_hint': hint} for hint in SPECIES]
        rows += [{'actual': 1, 'scores': [.9, .3], 'species_hint': 'tom_su'} for _ in range(100)]
        rows += [{'actual': 0, 'scores': []}]
        pooled, _ = select_threshold(rows)
        balanced, _ = select_threshold(rows, species_balanced=True)
        self.assertGreater(pooled['threshold'], .3)
        self.assertLessEqual(balanced['threshold'], .3)
        with self.assertRaises(ValueError):
            select_threshold(rows[1:], species_balanced=True)

    def test_count_calibration_uses_positive_and_negative_errors(self):
        chosen, _ = select_threshold([
            {'actual': 2, 'scores': [.6, .3]},
            {'actual': 1, 'scores': [.4]},
            {'actual': 0, 'scores': [.08]},
        ])
        self.assertEqual(chosen['positive']['exact_count_accuracy'], 1)
        self.assertEqual(chosen['negative']['negative_images_with_false_detections'], 0)
        self.assertGreater(chosen['threshold'], .08)
        with self.assertRaises(ValueError):
            select_threshold([{'actual': 2, 'scores': [.6, .3]}])
    def create_batch(self, root):
        (root / 'images').mkdir()
        (root / 'labels').mkdir()
        rows = []
        rng = np.random.default_rng(84)
        for i in range(10):
            name = f'image_{i}.png'
            Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(root / 'images' / name)
            (root / 'labels' / f'image_{i}.txt').write_text('' if i == 9 else '0 0.1 0.1 0.9 0.1 0.9 0.9 0.1 0.9\n')
            rows.append(dict(image=name, group_id=f'capture_{i // 2}', sha256=sha(root / 'images' / name),
                             include='yes', reviewed='yes', confirmed_empty='yes' if i == 9 else 'no'))
        with (root / 'annotation_manifest.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_rejects_boxes_invalid_coordinates_and_crossing_polygons(self):
        for text in ('0 .5 .5 .2 .2', '1 0 0 1 0 1 1', '0 nan 0 1 0 1 1',
                     '0 0 0 2 0 1 1', '0 0 0 1 1 0 1 1 0',
                     '0 0 0 1 1 0 1 0.8 0'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_polygons(text)
        self.assertEqual(len(parse_polygons('0 0 0 1 0 1 1 0 1 0 0')), 1)

    def test_build_keeps_capture_groups_together_and_freezes_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / 'batch'
            batch.mkdir()
            self.create_batch(batch)
            output = root / 'v1'
            with contextlib.redirect_stdout(io.StringIO()):
                report = build(batch, output)
            self.assertEqual(report['images'], 10)
            self.assertEqual(report['instances'], 9)
            manifest = json.loads((output / 'manifest.json').read_text())
            for group_id in {r['group_id'] for r in manifest}:
                self.assertEqual(len({r['split'] for r in manifest if r['group_id'] == group_id}), 1)
            # Ultralytics caches must not invalidate a frozen file set.
            (output / 'labels/train.cache').write_bytes(b'cache')
            self.assertEqual(validate(output)['images'], 10)
            with self.assertRaises(ValueError):
                build(batch, output)
            first = output / manifest[0]['label_path']
            first.write_text('')
            with self.assertRaises(ValueError):
                validate(output)

    def test_unreviewed_or_missing_labels_never_become_negatives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.create_batch(root)
            (root / 'labels/image_0.txt').unlink()
            with self.assertRaises(ValueError):
                read_batch(root)
            (root / 'labels/image_0.txt').write_text('')
            with self.assertRaises(ValueError):
                read_batch(root)
            csv_path = root / 'annotation_manifest.csv'
            csv_path.write_text(csv_path.read_text().replace(',yes,yes,', ',yes,,', 1))
            with self.assertRaises(ValueError):
                read_batch(root)

    def test_import_validates_class_map_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / 'batch'
            batch.mkdir()
            self.create_batch(batch)
            (batch / 'labels/image_0.txt').unlink()
            archive = root / 'export.zip'
            with zipfile.ZipFile(archive, 'w') as zipped:
                zipped.writestr('data.yaml', 'names:\n  0: shrimp_body\n')
                zipped.writestr('labels/train/image_0.txt', '0 0 0 1 0 1 1')
                zipped.writestr('../../arbitrary.txt', 'not a label')
            with contextlib.redirect_stdout(io.StringIO()):
                import_labels(batch, archive)
            self.assertTrue((batch / 'labels/image_0.txt').exists())
            self.assertFalse((root / 'arbitrary.txt').exists())
            with self.assertRaises(ValueError):
                import_labels(batch, archive)

    def test_no_fake_measurements_for_zero_one_or_multiple_instances(self):
        polygon = [[0, 0], [10, 0], [10, 5], [0, 5]]
        for count in (0, 1, 2):
            result = instance_summary([polygon] * count, [.9] * count)
            self.assertEqual(result['detected_count'], count)
            self.assertIsNone(result['length_cm'])
            self.assertIsNone(result['weight_g'])
            self.assertIsNone(result['uniformity'])
        metrics = count_summary([{'actual': 2, 'predicted': 3}, {'actual': 0, 'predicted': 0}])
        self.assertEqual(metrics['mean_absolute_error'], .5)
        self.assertEqual(metrics['exact_count_accuracy'], .5)

    def test_unannotated_data_blocks_training_before_loading_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            factory = Mock()
            with patch.dict(sys.modules, {'ultralytics': SimpleNamespace(YOLO=factory)}):
                with self.assertRaises(FileNotFoundError):
                    train(Namespace(data=root / 'not-annotated', output=root / 'model'))
                factory.assert_not_called()
            self.assertFalse((root / 'model').exists())

    def test_preview_rejects_classifier_and_coco_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / 'model.pt'
            checkpoint.write_bytes(b'placeholder for mocked loader')
            for task, names in [('classify', {0: 'shrimp_body'}), ('segment', {0: 'person'})]:
                with patch.dict(sys.modules, {'ultralytics': SimpleNamespace(YOLO=lambda _: SimpleNamespace(task=task, names=names))}):
                    with self.assertRaises(ValueError):
                        load_segmenter(checkpoint)

    def test_assistant_labels_require_explicit_experimental_training_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            factory = Mock()
            with patch('segmentation_model.validate', return_value={'contains_assistant_labels': True}):
                with patch.dict(sys.modules, {'ultralytics': SimpleNamespace(YOLO=factory)}):
                    with self.assertRaisesRegex(ValueError, 'experimental'):
                        train(Namespace(data=root, output=root / 'model', allow_assistant_labels=False))
                    factory.assert_not_called()

    def test_each_species_hint_is_represented_in_all_new_splits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / 'batch'
            (batch / 'images').mkdir(parents=True)
            (batch / 'labels').mkdir()
            rng = np.random.default_rng(37)
            rows = []
            for species in range(8):
                for capture in range(3):
                    name = f'species_{species}_capture_{capture}.png'
                    image = batch / 'images' / name
                    Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(image)
                    (batch / 'labels' / (Path(name).stem + '.txt')).write_text('0 .1 .1 .9 .1 .9 .9 .1 .9')
                    rows.append(dict(image=name, group_id=Path(name).stem, species_hint=f'group_{species}',
                                     sha256=sha(image), include='yes', reviewed='yes', confirmed_empty='no'))
            with (batch / 'annotation_manifest.csv').open('w', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            with contextlib.redirect_stdout(io.StringIO()):
                build(batch, root / 'v1')
            manifest = json.loads((root / 'v1/manifest.json').read_text())
            for species in range(8):
                self.assertEqual({r['split'] for r in manifest if r['species_hint'] == f'group_{species}'}, {'train', 'val', 'test'})


if __name__ == '__main__':
    unittest.main()
