import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from calibrate_segmentation_counts import SPECIES
from finalize_eight_groups import main


class FinalizationTests(unittest.TestCase):
    def test_selects_on_validation_before_opening_test_without_deploying(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'training/weights').mkdir(parents=True)
            (root/'training_metadata.json').write_text('{}')
            (root/'shrimp_segment_best.pt').write_bytes(b'best')
            (root/'training/weights/last.pt').write_bytes(b'last')
            order=[]
            def calibration(args):
                order.append('validation')
                value=.2 if args.checkpoint.name=='last.pt' else .5
                args.output.write_text(json.dumps(dict(selected=dict(balanced_mae=value,balanced_positive_exact_accuracy=.5))))
            def evaluation(args):
                order.append('test')
                self.assertEqual(args.checkpoint.read_bytes(),b'last')
                args.output.mkdir()
                metrics=dict(images=1,mean_absolute_error=0,exact_count_accuracy=1,
                             mask_precision_iou50=1,mask_recall_iou50=1)
                (args.output/'report.json').write_text(json.dumps(dict(confidence_threshold=.4,by_species={s:metrics for s in SPECIES})))
            with patch('finalize_eight_groups.calibrate',side_effect=calibration),patch('finalize_eight_groups.evaluate',side_effect=evaluation):
                main(Namespace(model=root,data=root/'data'))
            self.assertEqual(order,['validation','validation','test'])
            selected=json.loads((root/'candidate_selection.json').read_text())
            self.assertEqual(selected['selected'],'last')
            self.assertEqual(selected['supported_production_species'],[])
            self.assertEqual((root/'shrimp_segment_best.pt').read_bytes(),b'best')


if __name__=='__main__':
    unittest.main()
