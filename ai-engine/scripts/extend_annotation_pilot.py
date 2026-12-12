"""Add visually inspected images and explicit assistant-reviewed pilot labels.

Image-specific hand-traced coordinates, not a general auto-annotation algorithm.
The source remains the classification TRAIN pool. No expert certification implied.
"""
import csv
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageDraw

from segmentation_data import parse_polygons, sha

NEW = {
4: [[17,25],[24,21],[35,18],[49,17],[63,18],[76,21],[85,28],[92,39],[97,53],[97,66],[94,77],[88,85],[79,91],[70,97],[63,99],[56,97],[55,94],[61,90],[69,87],[76,82],[81,75],[82,65],[80,57],[75,49],[69,44],[62,41],[52,39],[42,36],[32,32],[24,29]],
8: [[20,65],[28,62],[38,59],[47,56],[54,51],[61,47],[67,46],[73,49],[79,55],[84,62],[89,69],[92,79],[96,92],[94,94],[90,88],[88,81],[84,74],[78,69],[73,66],[68,64],[63,64],[58,66],[52,69],[44,70],[36,70],[29,69]],
9: [[26,34],[35,33],[44,33],[54,32],[64,31],[72,33],[79,38],[84,45],[89,53],[92,58],[92,63],[89,69],[86,73],[81,75],[80,72],[82,66],[85,60],[83,54],[79,49],[74,45],[66,43],[58,43],[49,42],[40,40],[32,37]],
12: [[20,19],[30,24],[40,29],[51,36],[62,44],[70,48],[79,53],[85,61],[89,69],[88,75],[83,80],[75,84],[64,86],[53,85],[43,82],[33,78],[26,73],[21,67],[17,57],[15,47],[16,40],[20,45],[25,53],[30,57],[36,60],[42,61],[46,57],[47,53],[42,49],[36,43],[31,35],[25,27]],
32: [[67,25],[66,31],[63,37],[60,42],[58,49],[54,57],[48,64],[42,72],[37,78],[35,80],[39,84],[41,87],[38,88],[32,85],[29,82],[24,85],[20,83],[24,79],[30,76],[34,70],[36,62],[40,54],[44,48],[49,42],[54,37],[60,31],[64,26]],
49: [[20,9],[30,7],[43,7],[55,8],[68,8],[80,11],[89,17],[94,25],[97,36],[96,48],[94,61],[90,70],[84,77],[77,87],[71,94],[68,96],[66,93],[69,86],[75,76],[80,69],[82,61],[83,53],[81,45],[77,38],[70,33],[60,30],[49,28],[39,25],[29,23],[23,21],[20,17],[19,12]],
51: [[55,24],[59,25],[60,32],[61,39],[65,46],[68,54],[69,60],[67,66],[63,71],[57,75],[50,78],[43,79],[37,78],[35,76],[40,73],[46,73],[50,70],[53,64],[53,59],[50,53],[47,46],[47,40],[50,33],[53,28]],
54: [[54,16],[57,18],[59,23],[59,29],[57,35],[55,43],[53,52],[52,61],[53,67],[55,72],[56,77],[53,79],[49,76],[46,75],[43,78],[39,76],[40,72],[44,67],[45,62],[44,55],[43,47],[43,39],[44,32],[45,24],[48,19]],
69: [[19,85],[24,81],[29,75],[34,70],[40,67],[45,66],[50,66],[54,64],[59,62],[62,61],[63,63],[60,67],[57,72],[54,78],[48,82],[42,84],[35,83],[30,84],[26,87],[22,88]],
77: [[67,13],[73,12],[78,13],[79,17],[76,21],[73,24],[71,29],[69,35],[66,40],[61,45],[56,49],[51,51],[47,49],[44,46],[46,41],[50,36],[54,32],[58,27],[61,23],[64,18]],
78: [[43,31],[47,34],[50,40],[54,47],[58,54],[63,62],[68,70],[73,78],[77,84],[82,89],[86,94],[83,98],[78,98],[73,96],[69,91],[65,86],[59,79],[53,72],[47,64],[42,57],[39,50],[38,44],[39,38],[40,34]],
80: [[64,18],[68,17],[69,20],[67,25],[63,32],[60,40],[60,47],[61,53],[59,59],[55,64],[50,67],[48,64],[49,59],[50,52],[51,45],[54,38],[57,31],[59,25],[62,21]],
83: [[9,38],[15,34],[21,31],[26,28],[29,26],[34,28],[39,31],[44,35],[49,38],[54,40],[58,40],[61,36],[63,31],[65,30],[66,32],[64,38],[62,42],[58,45],[53,46],[47,44],[41,41],[35,39],[29,39],[23,40],[17,42],[11,43],[8,41]],
}


def main():
    root = Path(__file__).resolve().parent.parent
    batch = root / 'segmentation/annotation_batch_001'
    candidates = json.loads((batch / 'assistant_drafts/additional_candidates/candidates.json').read_text())
    manifest = batch / 'annotation_manifest.csv'
    with manifest.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    old_report = json.loads((batch / 'assistant_drafts/draft_report.json').read_text())
    selected = {row['image'] for row in old_report if row['index'] not in {26, 38, 54, 88}}
    backup = batch / 'assistant_drafts/manifest.before_pilot_selection.csv'
    if backup.exists():
        raise FileExistsError('Pilot selection already applied')
    backup.write_bytes(manifest.read_bytes())
    for index, polygon in NEW.items():
        source = candidates[index]
        name = 'extra_' + source['label'] + '_' + source['id'] + '.png'
        image_path = batch / 'images' / name
        label_path = batch / 'labels' / (Path(name).stem + '.txt')
        if image_path.exists() or label_path.exists():
            raise FileExistsError(name)
        original = root / 'datasets_curated_v1' / source['output_path']
        if sha(original) != source['file_sha256'] or source['split'] != 'train':
            raise ValueError('Unexpected source identity or split')
        text = '0 ' + ' '.join(f'{x / 100:.6f}' for point in polygon for x in point) + '\n'
        parse_polygons(text)
        with Image.open(original) as image:
            ImageOps.exif_transpose(image).convert('RGB').save(image_path)
        label_path.write_text(text, encoding='utf-8')
        rows.append(dict(image=name, group_id=source['group'], species_hint=source['label'],
                         original_path=source['output_path'], sha256=sha(image_path),
                         include='yes', reviewed='', confirmed_empty='no', notes=''))
        selected.add(name)
    for row in rows:
        row['include'] = 'yes' if row['image'] in selected else 'no'
        row['reviewed'] = ''
        row['reviewer'] = ''
        row['label_source'] = 'assistant_visual_polygon' if row['image'] in selected else ''
        row['confirmed_empty'] = 'no' if row['image'] in selected else row['confirmed_empty']
        row['notes'] = ('assistant_drawn; pending_final_overlay_review; not_expert_certified' if row['image'] in selected
                        else 'excluded_from_pilot: overlap/crop/blur/ambiguous_boundary_or_unannotated; retained_for_later_review')
    # Same tank series and hanging-shrimp views are conservatively one capture group.
    for indices, group_id in [([12, 17, 24], 'assistant_capture_tank_whiteleg'), ([5, 13], 'assistant_capture_hanging_whiteleg')]:
        for index in indices:
            rows[index]['group_id'] = group_id
    with manifest.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    selected_rows = [row for row in rows if row['include'] == 'yes']
    preview_dir = batch / 'assistant_drafts/pilot_review'
    preview_dir.mkdir()
    for row in selected_rows:
        with Image.open(batch / 'images' / row['image']) as image:
            image = image.convert('RGB')
            layer = Image.new('RGBA', image.size)
            draw = ImageDraw.Draw(layer)
            for polygon in parse_polygons((batch / 'labels' / (Path(row['image']).stem + '.txt')).read_text()):
                points = [(float(x * image.width), float(y * image.height)) for x, y in polygon]
                draw.polygon(points, fill=(0, 255, 120, 50))
                draw.line(points + [points[0]], fill=(0, 255, 100, 255), width=max(2, image.width // 250))
            Image.alpha_composite(image.convert('RGBA'), layer).convert('RGB').save(preview_dir / (Path(row['image']).stem + '.jpg'))
    for start in range(0, len(selected_rows), 12):
        sheet = Image.new('RGB', (1600, 1040), 'white')
        draw = ImageDraw.Draw(sheet)
        for offset, row in enumerate(selected_rows[start:start + 12]):
            x, y = offset % 4 * 400, offset // 4 * 345
            with Image.open(preview_dir / (Path(row['image']).stem + '.jpg')) as image:
                sheet.paste(image.resize((400, 300)), (x, y))
            draw.text((x + 4, y + 303), f"{start + offset}: {row['image']}", fill='black')
        sheet.save(preview_dir / f'sheet_{start // 12 + 1}.jpg')
    (preview_dir / 'selection.json').write_text(json.dumps([row['image'] for row in selected_rows], indent=2))
    print(json.dumps(dict(images_considered=len(rows), selected=len(selected_rows), added=len(NEW), excluded=len(rows) - len(selected_rows)), indent=2))


if __name__ == '__main__':
    main()
