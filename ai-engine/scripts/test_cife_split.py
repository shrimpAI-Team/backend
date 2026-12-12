import unittest

from prepare_cife import assign_day
from train_cife_pilot import validate_rows


class CifeSplitTests(unittest.TestCase):
    def test_reserved_days_and_unknown_names(self):
        self.assertEqual(assign_day('IMG_20240625_190515_jpg.rf.hash.jpg')[1],'test')
        self.assertEqual(assign_day('IMG_20240615_120001.jpg')[1],'val')
        with self.assertRaises(ValueError):
            assign_day('untraceable.jpg')

    def test_detects_different_files_of_same_capture_day_across_splits(self):
        rows=[]
        for i,split in enumerate(['train','val','test']):
            for j,label in enumerate(['infected_source','normal_source']):
                rows.append(dict(split=split,label=label,day=str(i),pixels_sha256=str((i,j)),
                                 phash=0 if i==0 else (2**63-1 if i==1 else 0xAAAAAAAAAAAAAAA),
                                 dhash=0 if i==0 else (2**64-1 if i==1 else 0xAAAAAAAAAAAAAAAA)))
        validate_rows(rows)
        rows[-1]['day']='0'
        with self.assertRaisesRegex(ValueError,'leakage'):
            validate_rows(rows)


if __name__=='__main__':
    unittest.main()
