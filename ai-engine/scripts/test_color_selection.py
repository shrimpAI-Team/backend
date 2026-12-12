import unittest
from select_color_profile import select


class SelectionTests(unittest.TestCase):
    def test_more_outputs_with_bad_masks_does_not_qualify(self):
        report=dict(split='val',imgsz=512,checkpoint_sha256='abc',settings=[
            dict(threshold=.3,correct=7,incorrect=1,images=[]),
            dict(threshold=.8,correct=0,incorrect=0,images=[])])
        self.assertFalse(select([('report',report)])['deploy'])
        self.assertEqual(select([('report',report)])['status'],'not_qualified')
        report['split']='test'
        with self.assertRaises(ValueError):select([('report',report)])


if __name__=='__main__':unittest.main()
