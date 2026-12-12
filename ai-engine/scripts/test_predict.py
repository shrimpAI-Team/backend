import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from predict import classify_result, get_confidence_threshold, get_model_path, predict_shrimp


class PredictionContractTests(unittest.TestCase):
    def test_low_confidence_is_suggestion_only(self):
        result = classify_result('tom_su', 35, 80)
        self.assertEqual(result['species'], 'Chưa xác định')
        self.assertEqual(result['identification_status'], 'uncertain')
        self.assertEqual(result['candidate_species'], 'Tôm sú')
        self.assertIsNone(result['class_id'])

    def test_threshold_boundary_is_applied_before_rounding(self):
        self.assertEqual(classify_result('tom_su', 79.99, 80)['identification_status'], 'uncertain')
        self.assertEqual(classify_result('tom_su', 80, 80)['identification_status'], 'identified')
        self.assertIsNone(classify_result('tom_su', 90, 80)['candidate_species'])

    def test_invalid_predictions_do_not_become_identifications(self):
        for value in (math.nan, math.inf, -1, 101):
            with self.assertRaises(ValueError):
                classify_result('tom_su', value, 80)
        with self.assertRaises(ValueError):
            classify_result('untrained_class', 99, 80)

    def test_configuration_is_validated(self):
        for value in ('nan', '0', '101', 'invalid'):
            with patch.dict(os.environ, {'SHRIMP_CONFIDENCE_THRESHOLD': value}):
                with self.assertRaises(ValueError):
                    get_confidence_threshold()
        with patch.dict(os.environ, {'SHRIMP_MODEL_PATH': 'models/custom.pt'}):
            self.assertEqual(get_model_path().name, 'custom.pt')

    def test_missing_checkpoint_returns_failure_without_label(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'SHRIMP_MODEL_PATH': str(Path(directory) / 'missing.pt')}):
                result = predict_shrimp('not-an-image.jpg')
        self.assertFalse(result['success'])
        self.assertNotIn('species', result)


if __name__ == '__main__':
    unittest.main()
