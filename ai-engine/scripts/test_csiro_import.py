import contextlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import import_csiro_segmentation


class CsiroImportTests(unittest.TestCase):
    def test_unlabelled_images_are_not_treated_as_negatives_and_invalid_frames_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / 'segmentation/external/csiro_56434/dataset.tar'
            archive_path.parent.mkdir(parents=True)
            images = [dict(id=i, width=64, height=64, file_name=f'2021102{i}_P{i}_frame.jpg') for i in range(1, 6)]
            annotations = [dict(id=i, image_id=i, segmentation=[[8, 8, 56, 8, 56, 56, 8, 56]], iscrowd=0) for i in range(1, 4)]
            annotations.append(dict(id=4, image_id=4, segmentation=[[0, 0, 64, 64, 0, 64, 64, 0]], iscrowd=0))
            def add(archive, name, content):
                member = tarfile.TarInfo(name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
            with tarfile.open(archive_path, 'w') as archive:
                add(archive, 'dataset/annotations/1fold/train.json', json.dumps(dict(images=images[:3], annotations=annotations[:3])).encode())
                add(archive, 'dataset/annotations/1fold/test.json', json.dumps(dict(images=images[3:4], annotations=annotations[3:])).encode())
                add(archive, 'dataset/annotations/all_annotations.json', json.dumps(dict(images=images)).encode())
                rng = np.random.default_rng(18)
                for image in images:
                    stream = io.BytesIO()
                    Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(stream, format='JPEG')
                    add(archive, 'dataset/images/' + image['file_name'], stream.getvalue())
            with patch.object(import_csiro_segmentation, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()):
                import_csiro_segmentation.main()
            result = json.loads((root / 'segmentation/datasets/csiro_v1/ATTRIBUTION.json').read_text())
            self.assertEqual(result['archive_declared_images'], 5)
            self.assertEqual(result['published_fold_images'], 4)
            self.assertEqual(result['imported_images'], 3)
            self.assertEqual(result['imported_instances'], 3)
            self.assertEqual(len(result['excluded_images']), 1)
            summary = json.loads((root / 'segmentation/datasets/csiro_v1/summary.json').read_text())
            self.assertTrue(all(row['negatives'] == 0 for row in summary['counts'].values()))


if __name__ == '__main__':
    unittest.main()
