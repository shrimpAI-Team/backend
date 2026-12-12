import unittest
import tempfile
from pathlib import Path
from PIL import Image

from improve_black_gill import weights,image_for


class BlackGillBalanceTests(unittest.TestCase):
    def test_majority_class_source_or_repeat_cannot_dominate_training(self):
        rows=[dict(label='healthy',source='one',group='a') for _ in range(100)]
        rows += [dict(label='black_gill',source='one',group='b') for _ in range(20)]
        rows += [dict(label='black_gill',source='two',group='c'),dict(label='black_gill',source='two',group='d')]
        w=weights(rows)
        self.assertAlmostEqual(float(w[:100].sum()),.5,places=5)
        self.assertAlmostEqual(float(w[100:120].sum()),.25,places=5)
        self.assertAlmostEqual(float(w[120:].sum()),.25,places=5)

    def test_letterbox_preserves_both_ends_of_wide_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);im=Image.new('RGB',(500,100),'white')
            for x in list(range(20))+list(range(480,500)):
                for y in range(100):im.putpixel((x,y),(200,0,0))
            im.save(root/'wide.png')
            result=image_for(dict(path='wide.png'),root)
            self.assertEqual(result.size,(224,224))
            self.assertGreater(result.getpixel((2,112))[0],150)
            self.assertLess(result.getpixel((2,112))[1],30)
            self.assertLess(result.getpixel((221,112))[1],30)


if __name__=='__main__':unittest.main()
