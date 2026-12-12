import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from presence_gate import decision, score_feature
from predict import predict_shrimp


class PresenceGateTests(unittest.TestCase):
    def test_three_way_boundaries_and_invalid_scores(self):
        for score, expected in [(0, 'no_shrimp'), (.05, 'no_shrimp'), (.5, 'uncertain'), (.95, 'shrimp'), (1, 'shrimp')]:
            self.assertEqual(decision(score), expected)
        for score in [float('nan'), float('inf'), -1, 2]:
            with self.assertRaises(ValueError):
                decision(score)

    def test_feature_validation(self):
        parameters = dict(mean=np.zeros(2), scale=np.ones(2), weight=np.ones(2), bias=np.zeros(1))
        self.assertAlmostEqual(score_feature([0, 0], parameters), .5)
        for feature in ([1], [float('nan'), 0]):
            with self.assertRaises(ValueError):
                score_feature(feature, parameters)

    def test_non_shrimp_and_uncertain_images_do_not_run_species_classification(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'image.png'
            Image.new('RGB', (32, 32), 'blue').save(path)
            for status in ('no_shrimp', 'uncertain'):
                model = Mock()
                with patch('predict.get_model_path', return_value=path), patch('predict.load_model', return_value=(model, 'version')):
                    with patch('predict.assess_presence', return_value=dict(status=status, score=.01 if status == 'no_shrimp' else .5, version='gate')):
                        result = predict_shrimp(str(path))
                self.assertTrue(result['success'])
                self.assertIsNone(result['candidate_species'])
                self.assertEqual(result['confidence'], 0)
                model.predict.assert_not_called()

    def test_missing_gate_is_not_silently_bypassed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'image.png'
            Image.new('RGB', (32, 32)).save(path)
            with patch('predict.get_model_path', return_value=path), patch('predict.load_model', return_value=(Mock(), 'v')):
                with patch('predict.assess_presence', side_effect=FileNotFoundError('gate.npz')):
                    result = predict_shrimp(str(path))
            self.assertFalse(result['success'])
            self.assertNotIn('species', result)


if __name__ == '__main__':
    unittest.main()
