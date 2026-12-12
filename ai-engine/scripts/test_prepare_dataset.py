import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from prepare_dataset import prepare


class DatasetPreparationTests(unittest.TestCase):
    def test_groups_conflicts_duplicates_and_freezes_holdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / 'source'
            rng = np.random.default_rng(123)
            for label in ('a', 'b'):
                directory = source / 'train' / label
                directory.mkdir(parents=True)
                for index in range(12):
                    Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(directory / f'{index}.png')
            # Same pixels in a different encoding, across old splits.
            (source / 'val' / 'a').mkdir(parents=True)
            with Image.open(source / 'train/a/0.png') as image:
                image.save(source / 'val/a/duplicate.bmp')
            # A genuine cross-label conflict must quarantine BOTH labels.
            with Image.open(source / 'train/a/1.png') as image:
                image.save(source / 'train/b/conflict.bmp')
            original = {str(p): p.read_bytes() for p in source.rglob('*') if p.is_file()}
            with patch('prepare_dataset.CLASSES', {'a', 'b'}), contextlib.redirect_stdout(io.StringIO()):
                prepare(source, base / 'v1')
                prepare(source, base / 'v2')
                with self.assertRaises(ValueError):
                    prepare(source, base / 'v1')
            manifest = json.loads((base / 'v1/manifest.json').read_text())
            self.assertEqual(manifest, json.loads((base / 'v2/manifest.json').read_text()))
            quarantined = [r for r in manifest if r['split'] == 'quarantine']
            self.assertEqual(len(quarantined), 3)
            active = [r for r in manifest if r['split'] != 'quarantine']
            self.assertEqual(len({r['pixels_sha256'] for r in active}), len(active))
            for label in ('a', 'b'):
                self.assertEqual({r['split'] for r in active if r['label'] == label}, {'train', 'val', 'test'})
            self.assertEqual(original, {str(p): p.read_bytes() for p in source.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
