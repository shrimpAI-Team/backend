import unittest

import numpy as np

from evaluate_eight_groups import mask_matches, summarize


class EightGroupEvaluationTests(unittest.TestCase):
    def test_same_count_at_wrong_location_is_not_a_correct_mask(self):
        a=np.array([[.1,.1],[.3,.1],[.3,.3],[.1,.3]])
        b=a+.6
        match=mask_matches([a],[b])
        self.assertEqual(match['true_positives'],0)
        self.assertEqual(match['false_positives'],1)
        self.assertEqual(match['false_negatives'],1)
        summary=summarize([dict(actual=1,predicted=1,mask_matching=match)])
        self.assertEqual(summary['exact_count_accuracy'],1)
        self.assertEqual(summary['mask_recall_iou50'],0)

    def test_duplicate_detections_match_one_instance_only(self):
        a=np.array([[.1,.1],[.5,.1],[.5,.5],[.1,.5]])
        match=mask_matches([a],[a,a])
        self.assertEqual(match['true_positives'],1)
        self.assertEqual(match['false_positives'],1)
        self.assertEqual(mask_matches([a],[])['false_negatives'],1)


if __name__=='__main__':
    unittest.main()
