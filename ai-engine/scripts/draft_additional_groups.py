"""Image-specific draft masks for five previously unlabelled groups.

These are assistant visual approximations and remain excluded until reviewed.
They are not part of any current trained checkpoint or expert test set.
"""
import csv
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from segmentation_data import parse_polygons

POINTS = {
1: [[48,39],[50,42],[51,47],[50,52],[47,57],[44,60],[40,65],[39,65],[41,60],[44,55],[45,49],[46,44]],
5: [[36,32],[40,32],[44,35],[48,38],[52,43],[56,48],[60,53],[64,58],[67,63],[65,66],[61,65],[57,61],[53,57],[49,52],[46,47],[43,42],[40,38],[38,35]],
8: [[84,64],[77,64],[71,63],[65,62],[59,59],[53,56],[49,51],[45,46],[41,44],[39,45],[38,50],[39,57],[39,64],[36,61],[34,53],[33,45],[34,39],[37,34],[42,31],[48,30],[54,34],[60,40],[66,47],[72,55],[79,60]],
30: [[74,27],[79,28],[76,30],[69,31],[63,35],[59,41],[55,49],[51,56],[47,62],[44,66],[42,65],[44,60],[46,54],[48,47],[51,39],[55,33],[61,29],[67,27]],
34: [[34,70],[38,66],[43,63],[49,63],[54,66],[60,67],[65,66],[70,61],[73,57],[74,58],[73,63],[69,69],[64,73],[58,75],[52,75],[47,73],[43,72],[38,74],[34,74]],
39: [[17,43],[25,41],[34,39],[42,36],[51,32],[59,31],[67,34],[74,38],[80,43],[85,48],[91,52],[91,54],[87,54],[82,51],[76,48],[70,46],[63,45],[55,47],[47,50],[38,52],[30,51],[24,49]],
44: [[43,47],[47,47],[50,51],[51,57],[53,63],[54,69],[54,76],[52,81],[54,86],[51,90],[46,90],[42,91],[38,89],[39,85],[41,81],[40,76],[40,70],[39,64],[39,59],[40,54],[41,50]],
54: [[36,30],[43,31],[51,33],[60,36],[67,38],[70,39],[67,42],[61,43],[54,43],[47,42],[41,40],[35,37],[32,34],[33,32]],
56: [[58,26],[62,27],[66,32],[69,38],[69,43],[66,48],[64,53],[63,60],[63,67],[60,74],[57,76],[55,70],[55,63],[56,57],[54,51],[55,46],[54,40],[55,34],[56,29]],
58: [[42,31],[46,31],[49,36],[50,41],[54,46],[57,51],[60,58],[60,61],[56,64],[51,62],[48,57],[45,52],[43,47],[41,41],[41,35]],
71: [[50,60],[53,61],[53,65],[51,69],[49,73],[47,77],[45,81],[42,84],[38,84],[36,81],[38,78],[40,74],[42,70],[45,66],[47,63]],
72: [[12,56],[19,51],[28,47],[38,46],[45,43],[53,39],[57,35],[61,35],[64,40],[65,46],[63,50],[59,53],[53,54],[50,58],[45,61],[38,63],[31,64],[24,63],[17,61],[12,60]],
77: [[53,35],[56,35],[59,39],[60,47],[60,55],[61,64],[63,71],[62,76],[59,79],[55,78],[52,76],[50,72],[50,67],[50,60],[51,52],[52,44],[52,39]],
}


# Boundary refinements after overlay inspection.
POINTS.update({77: [[47, 35], [50, 35], [53, 39], [54, 47], [54, 55], [55, 64], [57, 71], [56, 76], [53, 79], [49, 78], [46, 76], [44, 72], [44, 67], [44, 60], [45, 52], [46, 44], [46, 39]], 71: [[48, 58], [51, 59], [51, 63], [49, 67], [47, 71], [45, 75], [43, 79], [40, 82], [36, 82], [34, 79], [36, 76], [38, 72], [40, 68], [43, 64], [45, 61]], 44: [[42, 44], [46, 44], [49, 47], [51, 53], [51, 57], [53, 63], [54, 69], [54, 76], [52, 81], [54, 86], [51, 90], [46, 90], [42, 91], [38, 89], [39, 85], [41, 81], [40, 76], [40, 70], [39, 64], [39, 59], [40, 54], [41, 50]]})

def main():
    batch = Path(__file__).resolve().parent.parent / 'segmentation/annotation_batch_eight_groups'
    manifest = batch / 'annotation_manifest.csv'
    with manifest.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    output = batch / 'draft_review'
    if output.exists():
        raise FileExistsError(output)
    output.mkdir()
    report = []
    for index, polygon in POINTS.items():
        row = rows[index]
        path = batch / 'labels' / (Path(row['image']).stem + '.txt')
        if path.exists():
            raise FileExistsError(path)
        points = np.asarray(polygon) / 100
        text = '0 ' + ' '.join(f'{v:.6f}' for v in points.flatten()) + '\n'
        parse_polygons(text)
        path.write_text(text)
        row['notes'] = 'assistant_visual_draft; approximate_boundary; not_used_for_training; confirmation_pending'
        row['reviewed'] = ''
        row['confirmed_empty'] = 'no'
        with Image.open(batch / 'images' / row['image']) as image:
            image = image.convert('RGB')
            layer = Image.new('RGBA', image.size)
            coordinates = [(float(x * image.width), float(y * image.height)) for x, y in points]
            draw = ImageDraw.Draw(layer)
            draw.polygon(coordinates, fill=(0, 255, 100, 50))
            draw.line(coordinates + [coordinates[0]], fill=(0, 255, 100, 255), width=max(2, image.width // 250))
            Image.alpha_composite(image.convert('RGBA'), layer).convert('RGB').save(output / (Path(row['image']).stem + '.jpg'))
        report.append(dict(image=row['image'], species_hint=row['species_hint'], status='draft_not_training_ground_truth'))
    with manifest.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / 'report.json').write_text(json.dumps(report, indent=2))
    for start in range(0, len(report), 8):
        sheet = Image.new('RGB', (1600, 680), 'white')
        draw = ImageDraw.Draw(sheet)
        for j, row in enumerate(report[start:start + 8]):
            x, y = (j % 4) * 400, (j // 4) * 340
            with Image.open(output / (Path(row['image']).stem + '.jpg')) as image:
                sheet.paste(image.resize((400, 300)), (x, y))
            draw.text((x + 3, y + 304), 'DRAFT ' + row['image'], fill='black')
        sheet.save(output / f'sheet_{start // 8 + 1}.jpg')
    print(f'Created {len(report)} draft masks, explicitly excluded from training until reviewed.')


if __name__ == '__main__':
    main()
