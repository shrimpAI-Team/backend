import unittest
import tempfile
import json
import hashlib
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from types import SimpleNamespace
import numpy as np
from shell_color import measure_color, load_profile, observe_shell_color, simple_background_mask, mask_result


class ShellColorTests(unittest.TestCase):
    def test_simple_background_is_not_whole_frame_fallback(self):
        import cv2
        image=np.full((200,300,3),240,np.uint8)
        self.assertIsNone(simple_background_mask(image))
        cv2.ellipse(image,(150,100),(85,22),0,0,360,(130,75,45),-1)
        mask=simple_background_mask(image)
        self.assertIsNotNone(mask)
        answer=mask_result(image,mask,'simple_background_experimental')
        self.assertTrue(answer['assessed'])
        self.assertGreaterEqual(len(answer['body_polygon']),3)
        cv2.ellipse(image,(150,35),(50,15),0,0,360,(130,75,45),-1)
        self.assertIsNone(simple_background_mask(image))
        noise=np.random.default_rng(12).integers(0,256,(200,300,3),dtype=np.uint8)
        self.assertIsNone(simple_background_mask(noise))
    def test_inference_uses_bound_profile_and_rejects_multiple_masks(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'body_mask.pt';path.write_bytes(b'test')
            profile=dict(threshold=.5,imgsz=512,checkpoint_sha256=hashlib.sha256(b'test').hexdigest())
            (path.parent/'profile.json').write_text(json.dumps(profile))
            polygon=np.array([[25,25],[75,25],[75,75],[25,75]])
            fake=SimpleNamespace(predict=lambda *a,**kw:[SimpleNamespace(masks=SimpleNamespace(xy=[polygon,polygon]))])
            with patch.dict('os.environ',{'SHRIMP_COLOR_MODEL_PATH':str(path)}),patch('shell_color.load_segmenter',return_value=fake):
                self.assertFalse(observe_shell_color(Image.new('RGB',(100,100),(200,60,40)))['assessed'])
            calls=[]
            def predict(*args,**kwargs):
                calls.append(kwargs)
                return [SimpleNamespace(masks=SimpleNamespace(xy=[polygon]))]
            fake.predict=predict
            with patch.dict('os.environ',{'SHRIMP_COLOR_MODEL_PATH':str(path)}),patch('shell_color.load_segmenter',return_value=fake):
                result=observe_shell_color(Image.new('RGB',(100,100),(200,60,40)))
                self.assertTrue(result['assessed'])
            self.assertEqual(calls[0]['imgsz'],512)
            self.assertEqual(calls[0]['conf'],.5)

    def test_profile_requires_exact_checkpoint_and_valid_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'body_mask.pt';path.write_bytes(b'test')
            profile=dict(threshold=.5,imgsz=512,checkpoint_sha256=hashlib.sha256(b'test').hexdigest())
            (path.parent/'profile.json').write_text(json.dumps(profile))
            self.assertEqual(load_profile(path)['imgsz'],512)
            path.write_bytes(b'different')
            with self.assertRaises(ValueError):load_profile(path)
            profile['threshold']=float('nan')
            (path.parent/'profile.json').write_text(json.dumps(profile))
            with self.assertRaises(ValueError):load_profile(path)
    def test_background_does_not_change_body_color(self):
        image=np.zeros((100,100,3),np.uint8)
        image[:]=[0,0,255]
        image[25:75,25:75]=[210,60,45]
        mask=np.zeros((100,100),np.uint8);mask[25:75,25:75]=1
        result=measure_color(image,mask)
        self.assertTrue(result['assessed'])
        self.assertEqual(result['dominant_color'],'Đỏ / hồng')
        self.assertEqual(result['shell_transparency'],'Chưa đánh giá')

    def test_missing_mask_and_bad_exposure_do_not_fallback_to_frame(self):
        for value in (0,255):
            image=np.full((100,100,3),value,np.uint8)
            self.assertFalse(measure_color(image,np.ones((100,100),np.uint8))['assessed'])
        self.assertFalse(measure_color(image,np.zeros((100,100),np.uint8))['assessed'])


if __name__=='__main__':
    unittest.main()
