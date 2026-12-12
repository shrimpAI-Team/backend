import unittest
from evaluate_disease_pilot import metrics


class DiseaseMetricsTests(unittest.TestCase):
    def test_high_accuracy_cannot_hide_complete_failure_of_rare_class(self):
        rows=[dict(actual='no_visible_target_sign',predicted='no_visible_target_sign') for _ in range(99)]
        rows.append(dict(actual='yellow_head_like',predicted='no_visible_target_sign'))
        report=metrics(rows,{0:'no_visible_target_sign',1:'yellow_head_like'})
        self.assertEqual(report['top1'],.99)
        self.assertEqual(report['macro_recall'],.5)
        self.assertEqual(report['per_class']['yellow_head_like']['recall'],0)


if __name__=='__main__':unittest.main()
