import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from prepare_disease_sources import safe_extract
from train_published_disease import validate


class DiseaseDataTests(unittest.TestCase):
    def test_zip_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);archive=root/'x.zip'
            with zipfile.ZipFile(archive,'w') as zipped:zipped.writestr('../outside.txt','bad')
            with self.assertRaises(ValueError):safe_extract(archive,root/'output')
            self.assertFalse((root/'outside.txt').exists())

    def test_frozen_data_rejects_capture_or_pixel_leakage(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);rows=[]
            for split in ['train','val','test']:
                p=root/split/'black_gill'/'sample.jpg';p.parent.mkdir(parents=True);p.write_bytes(split.encode())
                rows.append(dict(path=p.relative_to(root).as_posix(),file_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),split=split,label='black_gill',group=split,pixels_sha256=split))
            manifest=root/'manifest.json';manifest.write_text(json.dumps(rows));self.assertEqual(len(validate(root)),3)
            rows[1]['group']='train';manifest.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):validate(root)
            rows[1]['group']='val';rows[1]['pixels_sha256']='train';manifest.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):validate(root)


if __name__=='__main__':unittest.main()
