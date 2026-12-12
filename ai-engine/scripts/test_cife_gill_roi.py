import unittest

from prepare_cife_gill_roi import unpad_box
from train_cife_gill_locator import iou,checked_data


class GillRoiTests(unittest.TestCase):
    def test_inverse_pad_preserves_roi_for_wide_and_tall_images(self):
        for size,box,expected in [((1000,500),[50,120,450,270],[.1,.2,.9,.8]),
                                  ((200,1000),[219,39,281,351],[8/78,.1,70/78,.9])]:
            for value,target in zip(unpad_box(box,size),expected):
                self.assertAlmostEqual(value,target,places=6)
        with self.assertRaises(ValueError):
            unpad_box([0,0,100,100],(1000,200))

    def test_iou_uses_overlap_and_never_divides_by_zero(self):
        self.assertEqual(iou([0,0,1,1],[0,0,1,1]),1.)
        self.assertEqual(iou([0,0,.1,.1],[.5,.5,1,1]),0.)
        self.assertEqual(iou([0,0,0,0],[0,0,0,0]),0.)
        self.assertAlmostEqual(iou([0,0,1,1],[.5,0,1,1]),.5)

    def test_frozen_annotations_have_matching_labels_and_no_split_leakage(self):
        self.assertEqual(len(checked_data()),54)


if __name__=='__main__':
    unittest.main()
