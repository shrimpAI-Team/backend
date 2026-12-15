#!/usr/bin/env python3
"""Identify shrimp groups and assess supported visual signs."""

import sys
import os
import json
import time
import hashlib
import math
import threading
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import numpy as np

try:
    from .group_localizer import isolate_group_bodies, locate_group_bodies
    from .presence_gate import assess_presence
    from .group_species_verifier import (confirm_isolated_body, exclude_conflicting_group_labels,
                                         classify_dense_group_bodies, dense_species_models_available,
                                         get_verifier, verify_group_predictions)
    from .species_adaptation import apply_adapter
    from .tiger_signs_v5 import MODEL_VERSION as TIGER_SIGNS_VERSION, classify_images
except ImportError:
    from group_localizer import isolate_group_bodies, locate_group_bodies
    from presence_gate import assess_presence
    from group_species_verifier import (confirm_isolated_body, exclude_conflicting_group_labels,
                                        classify_dense_group_bodies, dense_species_models_available,
                                        get_verifier, verify_group_predictions)
    from species_adaptation import apply_adapter
    from tiger_signs_v5 import MODEL_VERSION as TIGER_SIGNS_VERSION, classify_images

# Serving requests must not trigger package installation or network retries.
os.environ.setdefault('YOLO_AUTOINSTALL', 'false')

# Đảm bảo in tiếng Việt chuẩn trên console Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Eight visual/commercial groups, not eight exact biological species.
SPECIES_METADATA = {
    "the_chan_trang": {
        "name": "Tôm thẻ chân trắng",
        "scientific_name": "Litopenaeus vannamei",
        "description": "Vỏ mỏng, trong suốt, chân bơi màu trắng hoặc hơi vàng nhạt.",
        "commercial_grade": "Loại 1 (Đạt chuẩn thương phẩm)",
    },
    "tom_su": {
        "name": "Tôm sú",
        "scientific_name": "Penaeus monodon",
        "description": "Vỏ dày, có các sọc vân đen vàng hoặc đen nâu đặc trưng trên lưng.",
        "commercial_grade": "Loại 1 (Xuất khẩu)",
    },
    "tom_cang_xanh": {
        "name": "Tôm càng xanh",
        "scientific_name": "Macrobrachium rosenbergii",
        "description": "Đặc trưng có đôi càng màu xanh dương dài, thân màu xanh lục hoặc xám nhạt.",
        "commercial_grade": "Đặc sản nước ngọt",
    },
    "tom_hum": {
        "name": "Tôm hùm",
        "scientific_name": "Panulirus spp.",
        "description": "Vỏ giáp dày cứng có nhiều gai nhọn, đôi râu dài, thân to bè, giá trị kinh tế rất cao.",
        "commercial_grade": "Hải sản cao cấp đặc biệt",
    },
    "tom_tit": {
        "name": "Tôm tít (Bề bề)",
        "scientific_name": "Stomatopoda (nhóm tôm tít)",
        "description": "Thân dài dẹp lưng bụng, đôi càng gấp như bọ ngựa, thịt ngọt thơm đậm đà.",
        "commercial_grade": "Hải sản tươi sống loại 1",
    },
    "tom_dat": {
        "name": "Tôm đất",
        "scientific_name": "Metapenaeus spp.",
        "description": "Vỏ mỏng màu nâu nhạt hoặc hồng đất, sống tự nhiên ở đầm phá, thịt giòn ngọt.",
        "commercial_grade": "Tôm tự nhiên sinh thái",
    },
    "tom_hum_dat": {
        "name": "Tôm hùm đất (Crawfish)",
        "scientific_name": "Procambarus / Cherax spp.",
        "description": "Vỏ đỏ cam sẫm, hai càng to bè chắc khỏe, sống vùng nước ngọt.",
        "commercial_grade": "Thương phẩm ẩm thực",
    },
    "tep_kieng": {
        "name": "Tép cảnh (Cherry Shrimp)",
        "scientific_name": "Neocaridina davidi",
        "description": "Kích thước nhỏ nhắn, màu đỏ tươi rực rỡ, nuôi làm cảnh thủy sinh.",
        "commercial_grade": "Sinh vật cảnh thủy sinh",
    }
}


INFERENCE_LOCK = threading.Lock()
ANALYSIS_CONTRACT_VERSION = 6
TIGER_VISUAL_SIGNS = {
    'black_gill': 'Bệnh đen mang (dự đoán qua ảnh)',
    'white_spot_like': 'Bệnh đốm trắng (dự đoán qua ảnh)',
    'yellow_head_like': 'Bệnh đầu vàng (dự đoán qua ảnh)',
    'no_visible_target_sign': 'Chưa thấy dấu hiệu mục tiêu qua ảnh',
}


def get_model_path():
    root = Path(__file__).resolve().parent.parent
    configured = Path(os.environ.get('SHRIMP_MODEL_PATH', 'models/shrimp_model_best.pt'))
    return (configured if configured.is_absolute() else root / configured).resolve()


def get_confidence_threshold():
    threshold = float(os.environ.get('SHRIMP_CONFIDENCE_THRESHOLD', '80'))
    if not math.isfinite(threshold) or not 1 <= threshold <= 100:
        raise ValueError('SHRIMP_CONFIDENCE_THRESHOLD must be between 1 and 100')
    return threshold


@lru_cache(maxsize=1)
def _load_model(path, modified_ns, size):
    from ultralytics import YOLO
    model = YOLO(path)
    if model.task != 'classify' or set(model.names.values()) != set(SPECIES_METADATA):
        raise ValueError('Checkpoint does not match the eight supported classification groups')
    version = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
    return model, version


def load_model():
    path = get_model_path()
    stat = path.stat()
    return _load_model(str(path), stat.st_mtime_ns, stat.st_size)


def classify_result(selected_class, confidence, threshold):
    if selected_class not in SPECIES_METADATA or not math.isfinite(confidence) or not 0 <= confidence <= 100:
        raise ValueError('Invalid classification result')
    meta = SPECIES_METADATA[selected_class]
    uncertain = confidence < threshold
    return {
        'identification_status': 'uncertain' if uncertain else 'identified',
        'classification_threshold': threshold,
        'species': 'Chưa xác định' if uncertain else meta['name'],
        'scientific_name': 'Chưa xác định' if uncertain else meta['scientific_name'],
        'class_id': None if uncertain else selected_class,
        'candidate_species': meta['name'] if uncertain else None,
        'candidate_scientific_name': meta['scientific_name'] if uncertain else None,
        'confidence': round(confidence, 1),
        'description': (
            f"Chưa đủ độ tin cậy để kết luận. Gợi ý: {meta['name']} ({confidence:.1f}%, ngưỡng {threshold:g}%). Hãy chụp lại ảnh rõ hơn."
            if uncertain else meta['description']
        ),
    }


@lru_cache(maxsize=2)
def load_group_segmenter(path, modified_ns, size):
    from ultralytics import YOLO
    model = YOLO(path)
    if model.task != 'segment' or model.names != {0: 'shrimp_body'}:
        raise ValueError('Expected a shrimp_body instance segmentation model')
    return model


def group_crop_bounds(image, box):
    width, height = image.size
    left, top, right, bottom = [value * scale for value, scale in zip(box, (width, height, width, height))]
    margin = .12 * max(right - left, bottom - top)
    return (max(0, math.floor(left - margin)), max(0, math.floor(top - margin)),
            min(width, math.ceil(right + margin)), min(height, math.ceil(bottom + margin)))


def group_crop(image, box):
    crop = image.crop(group_crop_bounds(image, box))
    crop.thumbnail((448, 448))
    return crop


def group_scan_windows(width, height, *, force_tiles=False):
    yield (0, 0, width, height)
    if max(width, height) < 960 and not force_tiles:
        return

    cols = min(width, 4 if width >= 1.2 * height else 2)
    rows = min(height, 4 if height >= 1.2 * width else 2)
    overlap = .07
    for row in range(rows):
        for col in range(cols):
            yield (max(0, round((col - overlap) * width / cols)),
                   max(0, round((row - overlap) * height / rows)),
                   min(width, round((col + 1 + overlap) * width / cols)),
                   min(height, round((row + 1 + overlap) * height / rows)))


def group_box_on_image(box, window, image_size):
    left, top, right, bottom = box
    x0, y0, x1, y1 = window
    width, height = image_size
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        return None
    # Ignore boxes that look cut by a tile edge inside the original image.
    if ((x0 > 0 and left < .01) or (y0 > 0 and top < .01) or
            (x1 < width and right > .99) or (y1 < height and bottom > .99)):
        return None
    return [(x0 + left * (x1 - x0)) / width, (y0 + top * (y1 - y0)) / height,
            (x0 + right * (x1 - x0)) / width, (y0 + bottom * (y1 - y0)) / height]


def group_boxes_overlap(a, b, *, min_iou=.5, min_coverage=.85):
    intersection_width = min(a[2], b[2]) - max(a[0], b[0])
    intersection_height = min(a[3], b[3]) - max(a[1], b[1])
    if intersection_width <= 0 or intersection_height <= 0:
        return False
    intersection = intersection_width * intersection_height
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return (intersection >= min_iou * (area_a + area_b - intersection) or
            (min_coverage is not None and intersection >= min_coverage * min(area_a, area_b)))


class GroupCandidate(NamedTuple):
    box: list[float]
    silhouette: np.ndarray | None
    silhouette_area: int


def group_candidate(box, polygon, window, image_size):
    if len(polygon) < 3:
        return GroupCandidate(box, None, 0)

    import cv2

    # Rasterize each body into the same bounded grid for cross-tile comparison.
    grid_size = 256
    x0, y0, x1, y1 = window
    points = (np.asarray(polygon) * (x1 - x0, y1 - y0) + (x0, y0)) / image_size
    points = np.rint(points * (grid_size - 1)).astype(np.int32)
    silhouette = np.zeros((grid_size, grid_size), np.uint8)
    cv2.fillPoly(silhouette, [points], 1)
    area = cv2.countNonZero(silhouette)
    return GroupCandidate(box, silhouette, area)


def same_group_individual(a, b, *, across_views=False):
    if not group_boxes_overlap(a.box, b.box, min_iou=.34 if across_views else .5,
                               min_coverage=.75 if across_views else .85):
        return False
    if min(a.silhouette_area, b.silhouette_area) < 8:
        return True

    import cv2

    intersection = cv2.countNonZero(cv2.bitwise_and(a.silhouette, b.silhouette))
    union = a.silhouette_area + b.silhouette_area - intersection
    coverage = .5 if across_views else .85
    return intersection >= .5 * union or intersection >= coverage * min(a.silhouette_area, b.silhouette_area)


def group_needs_tiles(boxes):
    # Close-ups with several large subjects lose more context than they gain from zooming.
    large = sum(max(right - left, bottom - top) >= .33 for left, top, right, bottom in boxes)
    return large < 3 or 2 * large < len(boxes)


def group_spans_image(box):
    left, top, right, bottom = box
    return (left <= .04 and right >= .96) or (top <= .04 and bottom >= .96)


def group_has_spanning_strips(boxes):
    # Several opposing-edge boxes can be strips of a crowded scene, rather than whole bodies.
    spanning = sum(map(group_spans_image, boxes))
    return spanning >= 3 and 2 * spanning >= len(boxes)


def scan_group_view(segmenter, region, window, image_size, *, flipped=False, size=640, limit=100):
    result = segmenter.predict(region, imgsz=size, conf=.4, max_det=limit, verbose=False)[0]
    if result.boxes is None:
        return []
    proposals = []
    polygons = result.masks.xyn if result.masks is not None else [()] * len(result.boxes)
    for box, score, polygon in zip(result.boxes.xyxyn.cpu().tolist(), result.boxes.conf.cpu().tolist(),
                                   polygons, strict=True):
        if flipped:
            left, top, right, bottom = box
            box = [1 - right, top, 1 - left, bottom]
            if len(polygon):
                polygon = polygon.copy()
                polygon[:, 0] = 1 - polygon[:, 0]
        mapped = group_box_on_image(box, window, image_size)
        if mapped is not None:
            proposals.append((score, group_candidate(mapped, polygon, window, image_size)))
    return proposals


def merge_group_views(views, *, discard_isolated_fragments=False):
    # Retain a few alternate crops without letting one view dominate a body's proposals.
    proposals = sorted(((score, index, candidate) for index, view in enumerate(views)
                        for score, candidate in view), key=lambda item: item[0], reverse=True)
    groups = []
    for score, index, candidate in proposals:
        group = next((group for group in groups if same_group_individual(group[0][2], candidate, across_views=True)), None)
        if group is None:
            groups.append([(score, index, candidate)])
        elif len(group) < 6 and sum(previous_index == index for _, previous_index, _ in group) < 2:
            group.append((score, index, candidate))
    merged = []
    for group in groups:
        # A tiny, isolated mask in a close-up may be a claw or piece of background.
        # Keep small bodies when another view supports them.
        if discard_isolated_fragments and len({index for _, index, _ in group}) == 1 and all(
            candidate.silhouette is not None and
            candidate.silhouette_area < .0015 * candidate.silhouette.size and
            max(candidate.box[2] - candidate.box[0], candidate.box[3] - candidate.box[1]) < .1
            for _, _, candidate in group
        ):
            continue
        merged.append([candidate for _, _, candidate in group])
    return merged[:100]


def scan_group_tiles(segmenter, image, windows):
    return [proposal for window in windows for proposal in
            scan_group_view(segmenter, image.crop(window), window, image.size, limit=25)]


def confirm_group_tiles(segmenter, image, windows):
    from PIL import Image, ImageOps

    upright = [(score, candidate) for score, candidate in scan_group_tiles(segmenter, image, windows)
               if candidate.silhouette_area >= 8]
    if not upright:
        return []

    # A spurious strip may come back in tiles. Check that a distinct view finds
    # the same body silhouette before passing any of these crops to the classifier.
    turned = image.transpose(Image.Transpose.ROTATE_90)
    turned_windows = iter(group_scan_windows(*turned.size, force_tiles=True))
    next(turned_windows)
    corroborating = []
    for _, candidate in scan_group_tiles(segmenter, turned, turned_windows):
        if candidate.silhouette_area >= 8:
            left, top, right, bottom = candidate.box
            corroborating.append(GroupCandidate(
                [1 - bottom, left, 1 - top, right],
                np.ascontiguousarray(np.rot90(candidate.silhouette, -1)),
                candidate.silhouette_area,
            ))

    matched = [(score, candidate) for score, candidate in upright
               if any(same_group_individual(candidate, other) for other in corroborating)]
    if not matched:
        # The segmenter can miss bodies when the image is rotated. Compare
        # against mirrored tiles with their boxes and masks mapped back.
        corroborating = [candidate for window in windows for _, candidate in
                         scan_group_view(segmenter, ImageOps.mirror(image.crop(window)),
                                         window, image.size, flipped=True, limit=25)
                         if candidate.silhouette_area >= 8]
        matched = [(score, candidate) for score, candidate in upright
                   if any(same_group_individual(candidate, other) for other in corroborating)]
    return merge_group_views([matched])


def locate_group_candidates(segmenter, image):
    from PIL import ImageEnhance, ImageFilter, ImageOps

    windows = iter(group_scan_windows(*image.size))
    full_window = next(windows)
    full = scan_group_view(segmenter, image, full_window, image.size)
    full_boxes = [candidate.box for _, candidate in full]
    if group_has_spanning_strips(full_boxes):
        recovery_windows = iter(group_scan_windows(*image.size, force_tiles=True))
        next(recovery_windows)
        return confirm_group_tiles(segmenter, image, list(recovery_windows)), True, True
    if group_needs_tiles(full_boxes):
        tiles = scan_group_tiles(segmenter, image, windows)
        tiles.sort(key=lambda proposal: proposal[0], reverse=True)
        return [[candidate] for _, candidate in (full + tiles)[:100]], False, len(full) >= 4

    # Wider views preserve the bodies of nearby animals when a tile would cut them in half.
    mirror = ImageOps.mirror(image)
    reduced_color = ImageEnhance.Color(mirror).enhance(.4)
    views = [full,
             scan_group_view(segmenter, mirror, full_window, image.size, flipped=True),
             scan_group_view(segmenter, reduced_color, full_window, image.size, flipped=True, size=768)]
    softened = mirror.filter(ImageFilter.GaussianBlur(min(3, max(image.size) / 640)))
    views.append(scan_group_view(segmenter, softened, full_window, image.size, flipped=True, size=768))
    root = Path(__file__).resolve().parent.parent
    extra_path = root / os.environ.get('SHRIMP_COLOR_MODEL_PATH', 'models/shell_color_v2/body_mask.pt')
    try:
        stat = extra_path.stat()
        second_model = load_group_segmenter(str(extra_path), stat.st_mtime_ns, stat.st_size)
        views.append(scan_group_view(second_model, mirror, full_window, image.size, flipped=True))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'Additional body model unavailable: {exc}', file=sys.stderr)
    return merge_group_views(views, discard_isolated_fragments=True), True, True


def check_group_body(classifier, image, candidate, label, threshold, *, small_body=False):
    from PIL import Image, ImageFilter

    if candidate.silhouette is None:
        return True
    left, top, right, bottom = candidate.box
    mask_height, mask_width = candidate.silhouette.shape
    box_area = (right - left) * (bottom - top) * mask_width * mask_height
    if small_body:
        if candidate.silhouette_area >= .015 * candidate.silhouette.size:
            return True
    elif candidate.silhouette_area >= .25 * box_area:
        return True

    # A loose box can contain claws, netting or a neighbor. Check that the visible
    # body still supports its label when detail outside its outline is blurred.
    x0, y0, x1, y1 = group_crop_bounds(image, candidate.box)
    crop = image.crop((x0, y0, x1, y1))
    scale_x, scale_y = mask_width / image.width, mask_height / image.height
    mask = Image.fromarray(candidate.silhouette * 255).transform(
        crop.size, Image.Transform.AFFINE, (scale_x, 0, x0 * scale_x, 0, scale_y, y0 * scale_y),
        resample=Image.Resampling.BILINEAR)
    blur_radius = max(crop.size) / (10 if small_body else 24)
    softened = Image.composite(crop, crop.filter(ImageFilter.GaussianBlur(blur_radius)), mask)
    softened.thumbnail((448, 448))
    views = [softened, softened.resize((224, 224), Image.Resampling.LANCZOS)]
    results = classifier.predict(views, imgsz=224, embed=None, verbose=False)
    return any(result.names[result.probs.top1] == label and float(result.probs.top1conf) * 100 >= threshold
               for result in results)


def classify_closeup_group(classifier, image, group, threshold):
    from PIL import Image, ImageOps

    crops = [group_crop(image, candidate.box) for candidate in group]
    stretched = [crop.resize((224, 224), Image.Resampling.LANCZOS) for crop in crops]
    results = classifier.predict(crops + stretched + [ImageOps.mirror(crop) for crop in stretched],
                                 imgsz=224, embed=None, verbose=False)
    native, forward, reverse = np.asarray([result.probs.data.detach().cpu().numpy() for result in results]).reshape(3, len(group), -1)
    # The square view keeps the whole body when the standard center crop would trim it.
    normalized = (forward + reverse) / 2
    scores = np.maximum(native, normalized)
    evidence = scores.max(axis=0)
    label = int(evidence.argmax())
    runner_up = np.partition(evidence, -2)[-2]
    confidence = float(evidence[label]) * 100
    # Align the visible box with the crop that provided the strongest evidence.
    index = int(scores[:, label].argmax())
    candidate = group[index]
    species_id = results[0].names[label]
    if (evidence[label] - runner_up < .10 or (len(group) == 1 and confidence < max(threshold, 92)) or
            (confidence >= threshold and not check_group_body(classifier, image, candidate, species_id, threshold))):
        confidence = 0
    return candidate, species_id, confidence


def classify_group_candidates(classifier, image, groups, closeup, threshold):
    if closeup:
        for group in groups:
            yield classify_closeup_group(classifier, image, group, threshold)
        return

    candidates = [group[0] for group in groups]
    for offset in range(0, len(candidates), 16):
        batch = candidates[offset:offset + 16]
        results = classifier.predict([group_crop(image, candidate.box) for candidate in batch],
                                     imgsz=224, embed=None, verbose=False)
        for candidate, result in zip(batch, results, strict=True):
            yield candidate, result.names[result.probs.top1], float(result.probs.top1conf) * 100


def recover_isolated_group_labels(classifier, image, boxes, threshold, *, align_body=False):
    from PIL import Image, ImageOps

    if not boxes:
        return []
    encoder = get_verifier()
    if encoder is None:
        return []
    boxes = boxes[:8]
    masks = isolate_group_bodies(image, boxes)
    predictions = []
    for body_box, outline in masks:
        prompt = next((box for box in boxes if group_boxes_overlap(
            box, body_box, min_iou=.45, min_coverage=.9
        )), None)
        if prompt is None:
            continue
        candidate = group_candidate(body_box, outline, (0, 0, *image.size), image.size)
        if candidate.silhouette_area < 8 or any(
            same_group_individual(candidate, previous) for previous, _, _ in predictions
        ):
            continue
        if align_body:
            left, top, right, bottom = [value * side for value, side in zip(
                body_box, image.size * 2, strict=True
            )]
            margin = .05 * max(right - left, bottom - top)
            pixels = (max(0, math.floor(left - margin)), max(0, math.floor(top - margin)),
                      min(image.width, math.ceil(right + margin)), min(image.height, math.ceil(bottom + margin)))
        else:
            pixels = tuple(round(value * side) for value, side in zip(prompt, image.size * 2, strict=True))
        crop = image.crop(pixels)
        mask = Image.fromarray(candidate.silhouette * 255).resize(image.size, Image.Resampling.BICUBIC).crop(pixels)
        isolated = Image.composite(crop, Image.new('RGB', crop.size, (116, 114, 108)), mask)
        if align_body:
            points = np.column_stack(np.nonzero(np.asarray(mask) > 128))[:, ::-1]
            if len(points) < 8:
                continue
            _, axes = np.linalg.eigh(np.cov(points.T))
            angle = math.degrees(math.atan2(axes[1, -1], axes[0, -1]))
            bounds = mask.rotate(angle, expand=True).getbbox()
            aligned = isolated.rotate(angle, expand=True, fillcolor=(116, 114, 108)).crop(bounds)
            padded = ImageOps.pad(aligned, (224, 224), color=(116, 114, 108))
            views = [padded, ImageOps.mirror(padded), padded.rotate(90), padded.rotate(270)]
        else:
            padded = ImageOps.pad(isolated, (224, 224), color=(116, 114, 108))
            views = [padded, ImageOps.mirror(padded), isolated.resize((224, 224), Image.Resampling.LANCZOS)]
        results = classifier.predict(views, imgsz=224, embed=None, verbose=False)
        labels = {result.names[result.probs.top1] for result in results}
        confidence = min(float(result.probs.top1conf) * 100 for result in results)
        if len(labels) == 1 and confidence >= threshold:
            label = labels.pop()
            whole_crop = GroupCandidate([0., 0., 1., 1.], None, 0)
            verification_crop = crop if align_body else isolated
            if confirm_isolated_body(encoder, verification_crop, (whole_crop, label, confidence), threshold):
                predictions.append((candidate, label, confidence))
    return predictions


def locate_corroborated_group_region(image, bounds, existing_boxes):
    from PIL import ImageOps

    window = tuple(round(value * side) for value, side in zip(bounds, image.size * 2, strict=True))
    region = image.crop(window)
    original = locate_group_bodies(region)
    reflected = [[1 - right, top, 1 - left, bottom]
                 for _, (left, top, right, bottom) in locate_group_bodies(ImageOps.mirror(region))]
    proposals = []
    for _, box in original:
        mapped = group_box_on_image(box, window, image.size)
        if mapped is None or not any(group_boxes_overlap(box, other) for other in reflected):
            continue
        if (any(group_boxes_overlap(mapped, previous) for previous in existing_boxes) or
                any(group_boxes_overlap(mapped, other) for other in proposals)):
            continue
        proposals.append(mapped)
    return proposals


def scan_crowded_group_center(classifier, image, predictions, threshold):
    existing_boxes = [candidate.box for candidate, _, _ in predictions]
    proposals = locate_corroborated_group_region(image, (.20, .25, .80, .90), existing_boxes)
    return recover_isolated_group_labels(classifier, image, proposals, threshold, align_body=True)


def recover_unidentified_group_boxes(classifier, version, image, existing_boxes, *, deadline=None):
    # Start with the half least covered by existing results. A new location needs
    # agreement across both views, an isolated body mask and shrimp presence in its crop.
    left = (.08, .08, .55, .90)
    right = (.45, .08, .92, .90)
    left_count = sum(x0 + x1 <= 1 for x0, _, x1, _ in existing_boxes)
    regions = (left, right) if 2 * left_count <= len(existing_boxes) else (right, left)
    occupied = list(existing_boxes)
    recovered = []
    for bounds in regions:
        if deadline is not None and time.monotonic() >= deadline:
            break
        proposals = locate_corroborated_group_region(image, bounds, occupied)[:8]
        if not proposals:
            continue
        for box, outline in isolate_group_bodies(image, proposals):
            candidate = group_candidate(box, outline, (0, 0, *image.size), image.size)
            if (candidate.silhouette_area < 8 or
                    not any(group_boxes_overlap(box, proposal) for proposal in proposals) or
                    any(group_boxes_overlap(box, other) for other in occupied)):
                continue
            if assess_presence(classifier, group_crop(image, box), version)['status'] == 'shrimp':
                recovered.append(box)
                occupied.append(box)
        if recovered and existing_boxes:
            break
    return recovered


def refine_group_boxes(segmenter, classifier, image, threshold, *, require_body_mask):
    from PIL import ImageOps

    original = locate_group_bodies(image, detailed=require_body_mask)
    if not original:
        return [], []
    mirror = ImageOps.mirror(image)
    reflected = [[1 - right, top, 1 - left, bottom]
                 for _, (left, top, right, bottom) in locate_group_bodies(mirror, detailed=require_body_mask)]
    boxes = []
    for _, box in original:
        if (any(group_boxes_overlap(box, other, min_iou=.55, min_coverage=.96) for other in reflected) and
                not any(group_boxes_overlap(box, other, min_iou=.54, min_coverage=.90) for other in boxes)):
            boxes.append(box)
        if len(boxes) == 16:
            break
    if not boxes:
        return [], []

    if require_body_mask:
        # When the initial scan found no reliable label, corroborate the new location
        # with a higher-resolution body mask before classifying the crop.
        window = (0, 0, *image.size)
        masks = [candidate.box for size in (960, 1088) for _, candidate in
                 scan_group_view(segmenter, image, window, image.size, size=size, limit=25)
                 if candidate.silhouette_area >= 8]
        boxes = [box for box in boxes if any(
            group_boxes_overlap(box, mask, min_iou=.48, min_coverage=.85) and
            group_boxes_overlap(box, mask, min_iou=.32, min_coverage=None) for mask in masks
        )]
    if not boxes:
        return [], []

    views = []
    for left, top, right, bottom in boxes:
        for inset in (0, .06):
            dx, dy = (right - left) * inset, (bottom - top) * inset
            width, height = image.size
            x0, y0 = math.floor((left + dx) * width), math.floor((top + dy) * height)
            x1, y1 = math.ceil((right - dx) * width), math.ceil((bottom - dy) * height)
            crop = image.crop((x0, y0, x1, y1))
            padded = ImageOps.pad(crop, (224, 224), color=(116, 114, 108))
            views.extend((padded, ImageOps.mirror(padded)))

    results = classifier.predict(views, imgsz=224, embed=None, verbose=False)
    predictions = []
    for index, box in enumerate(boxes):
        votes = results[index * 4:(index + 1) * 4]
        labels = [result.names[result.probs.top1] for result in votes]
        if len(set(labels)) != 1:
            continue
        scores = [float(result.probs.top1conf) * 100 for result in votes]
        confidence = max(min(scores[:2]), min(scores[2:]))
        if confidence >= threshold:
            predictions.append((GroupCandidate(box, None, 0), labels[0], confidence))
    if require_body_mask:
        predictions = exclude_conflicting_group_labels(image, predictions, threshold)
        unresolved = [box for box in boxes if not any(
            group_boxes_overlap(box, candidate.box) for candidate, _, _ in predictions
        )]
        try:
            predictions.extend(recover_isolated_group_labels(classifier, image, unresolved, threshold))
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'Additional body isolation unavailable: {exc}', file=sys.stderr)
        if 0 < len(predictions) < 3 and len(predictions) < len(boxes):
            try:
                extra = scan_crowded_group_center(classifier, image, predictions, threshold)
                predictions.extend(prediction for prediction in extra if not any(
                    same_group_individual(prediction[0], previous[0]) for previous in predictions
                ))
            except (OSError, ValueError, RuntimeError) as exc:
                print(f'Crowded center scan unavailable: {exc}', file=sys.stderr)
    remaining = [box for box in boxes if not any(
        group_boxes_overlap(box, candidate.box) for candidate, _, _ in predictions
    )]
    detections = [dict(species_id=label, species=classify_result(label, confidence, threshold)['species'],
                       box=candidate.box)
                  for candidate, label, confidence in predictions]
    return detections, remaining


def scan_dense_group(image, threshold):
    if not dense_species_models_available():
        return None
    proposals = []
    for score, box in locate_group_bodies(image, detailed=True):
        if score < .27 or group_spans_image(box):
            continue
        if not any(group_boxes_overlap(box, previous, min_coverage=.88) for previous in proposals):
            proposals.append(box)
        if len(proposals) == 32:
            break

    if len(proposals) < 10:
        return None
    masks = isolate_group_bodies(image, proposals)
    if 3 * len(masks) < 2 * len(proposals):
        return None

    # Keep one crop per proposal. Strongly overlapping masks in the same box
    # can otherwise count one individual more than once.
    bodies = []
    for box, outline in masks:
        matching = [proposal for proposal in proposals if group_boxes_overlap(
            box, proposal, min_iou=.34, min_coverage=.88
        )]
        if not matching or any(group_boxes_overlap(box, previous) for _, previous, _ in bodies):
            continue
        prompt = min(matching, key=lambda candidate: sum(abs(a - b) for a, b in zip(box, candidate, strict=True)))
        bodies.append((prompt, box, outline))

    predictions = classify_dense_group_bodies(image, bodies, threshold)
    if predictions is None:
        return None
    detections = []
    unidentified = []
    for (_, box, _), prediction in zip(bodies, predictions, strict=True):
        if prediction is None:
            unidentified.append(box)
        else:
            detections.append(dict(species_id=prediction, species=SPECIES_METADATA[prediction]['name'], box=box))

    if len(detections) < 6:
        return None
    return detections, unidentified


def scan_group_image(segmenter, classifier, version, threshold, image, *, retry_eligible=False):
    detections = []
    identified = []
    unidentified = []
    candidates, closeup, crowded = locate_group_candidates(segmenter, image)
    if crowded and len(candidates) >= 12 and os.environ.get('SHRIMP_GROUP_LOCALIZER', '1') != '0':
        try:
            dense = scan_dense_group(image, threshold)
            if dense is not None:
                return *dense, False, crowded
        except (ImportError, OSError, KeyError, RuntimeError, ValueError) as exc:
            print(f'Dense group analysis unavailable: {exc}', file=sys.stderr)
    predictions = classify_group_candidates(classifier, image, candidates, closeup, threshold)
    if closeup:
        predictions = list(predictions)
        try:
            predictions = verify_group_predictions(image, predictions, threshold)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'Group species verifier unavailable: {exc}', file=sys.stderr)
    for candidate, species_id, confidence in predictions:
        # Check that the visible body supports the final label, including
        # labels revised by the verifier.
        if closeup and confidence >= threshold and not check_group_body(
            classifier, image, candidate, species_id, threshold, small_body=True
        ):
            confidence = 0
        classified = classify_result(species_id, confidence, threshold)
        if classified['class_id'] is None:
            unidentified.append(candidate)
        elif not any(same_group_individual(candidate, previous) for previous in identified):
            identified.append(candidate)
            detections.append(dict(species_id=species_id, species=classified['species'], box=candidate.box))

    overlapping = closeup and any(
        group_boxes_overlap(candidate.box, previous.box, min_iou=.33, min_coverage=.8)
        for index, candidate in enumerate(identified) for previous in identified[:index]
    )

    # Low-confidence proposals alone are weak evidence on non-shrimp photos.
    no_shrimp = False
    if not detections and (unidentified or retry_eligible or crowded):
        try:
            no_shrimp = assess_presence(classifier, image, version)['status'] == 'no_shrimp'
            if no_shrimp:
                unidentified.clear()
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            print(f'Group presence check unavailable: {exc}', file=sys.stderr)

    if os.environ.get('SHRIMP_GROUP_LOCALIZER', '1') != '0' and (
        overlapping or (not detections and unidentified)
    ):
        try:
            refined, remaining = refine_group_boxes(segmenter, classifier, image, threshold,
                                                    require_body_mask=not detections)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            print(f'Independent group localizer unavailable: {exc}', file=sys.stderr)
        else:
            if refined:
                return refined, remaining, no_shrimp, crowded

    unidentified_boxes = []
    for candidate in unidentified:
        if (group_spans_image(candidate.box) or
                any(same_group_individual(candidate, previous) for previous in identified) or
                any(group_boxes_overlap(candidate.box, previous) for previous in unidentified_boxes)):
            continue
        unidentified_boxes.append(candidate.box)
    return detections, unidentified_boxes, no_shrimp, crowded


def predict_group(image_path: str):
    from PIL import Image, ImageOps

    # Leave time for the extra detector passes within the backend's 120-second timeout.
    recovery_deadline = time.monotonic() + 75
    try:
        root = Path(__file__).resolve().parent.parent
        checkpoint = root / os.environ.get('SHRIMP_GROUP_MODEL_PATH',
                                           'models/segmentation_eight_v5/training/weights/best.pt')
        stat = checkpoint.stat()
        segmenter = load_group_segmenter(str(checkpoint), stat.st_mtime_ns, stat.st_size)
        classifier, version = load_model()
        threshold = get_confidence_threshold()

        with Image.open(image_path) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')

        retry_size = 1600
        longest_side = max(image.size)
        retry_eligible = longest_side < retry_size
        with INFERENCE_LOCK:
            detections, unidentified_boxes, no_shrimp, crowded = scan_group_image(
                segmenter, classifier, version, threshold, image, retry_eligible=retry_eligible
            )
            if retry_eligible and not detections and not no_shrimp:
                # Normalized boxes from the retry still align with the original.
                scaled_size = tuple(max(1, round(side * retry_size / longest_side)) for side in image.size)
                try:
                    enlarged = image.resize(scaled_size, Image.Resampling.LANCZOS)
                    retried, retry_unidentified, _, retry_crowded = scan_group_image(
                        segmenter, classifier, version, threshold, enlarged
                    )
                    crowded = crowded or retry_crowded
                    if retried:
                        detections, unidentified_boxes = retried, retry_unidentified
                    elif not unidentified_boxes:
                        # The larger view can locate distinct bodies even when their species remains unclear.
                        unidentified_boxes = retry_unidentified
                except (OSError, ValueError, RuntimeError) as exc:
                    print(f'Resized group scan unavailable: {exc}', file=sys.stderr)
            if crowded and not no_shrimp and len(detections) <= 3 and os.environ.get('SHRIMP_GROUP_LOCALIZER', '1') != '0':
                occupied = [detection['box'] for detection in detections] + unidentified_boxes
                try:
                    unidentified_boxes.extend(recover_unidentified_group_boxes(
                        classifier, version, image, occupied, deadline=recovery_deadline
                    ))
                except (ImportError, OSError, KeyError, ValueError, RuntimeError) as exc:
                    print(f'Additional crowded group localization unavailable: {exc}', file=sys.stderr)
        return {'success': True, 'detections': detections, 'unidentified_count': len(unidentified_boxes),
                'unidentified_boxes': unidentified_boxes}
    except Exception as exc:
        print(f'Group inference failed: {exc}', file=sys.stderr)
        return {'success': False, 'error': 'Không thể nhận diện nhiều giống tôm lúc này.'}


def predict_shrimp(image_path: str):
    start_time = time.time()
    if not get_model_path().is_file():
        return {"success": False, "error": "Chưa có mô hình phân loại tôm."}
    try:
        from PIL import Image
        from PIL import ImageOps
        with Image.open(image_path) as image:
            image.load()
            width, height = image.size
            rgb = ImageOps.exif_transpose(image).convert('RGB')
        threshold = get_confidence_threshold()
        model, version = load_model()
        adapter_version = None
        with INFERENCE_LOCK:
            presence = assess_presence(model, rgb, version, include_feature=True)
            if presence['status'] == 'shrimp':
                # Explicitly reset embed: Ultralytics predictor retains overrides.
                result = model.predict(rgb, imgsz=224, embed=None, verbose=False)[0]
                selected_class = result.names[result.probs.top1]
                confidence = float(result.probs.top1conf) * 100
                if 'feature' in presence:
                    try:
                        original = result.probs.data.detach().cpu().numpy()
                        names = tuple(result.names[index] for index in range(len(original)))
                        scores, adapter_version = apply_adapter(presence['feature'], original, version, names, threshold / 100)
                        if adapter_version:
                            selected = int(scores.argmax())
                            selected_class = names[selected]
                            confidence = float(scores[selected]) * 100
                    except (OSError, KeyError, ValueError, RuntimeError) as exc:
                        print(f'Species adapter unavailable: {exc}', file=sys.stderr)
                classification = classify_result(selected_class, confidence, threshold)
            else:
                confidence = 0
                rejected = presence['status'] == 'no_shrimp'
                classification = dict(
                    identification_status='no_shrimp' if rejected else 'uncertain',
                    classification_threshold=threshold,
                    species='Không phát hiện tôm' if rejected else 'Chưa xác định',
                    scientific_name='Không áp dụng' if rejected else 'Chưa xác định',
                    class_id=None, candidate_species=None, candidate_scientific_name=None,
                    confidence=0,
                    description='Không phát hiện tôm trong ảnh. Vui lòng tải ảnh có tôm.' if rejected else
                    'Chưa xác định ảnh có tôm hay không. Vui lòng chọn ảnh có tôm nhìn rõ.',
                )
    except Exception as exc:
        print(f"Species inference failed: {exc}", file=sys.stderr)
        return {"success": False, "error": "Không thể phân tích ảnh bằng mô hình AI. Vui lòng thử lại."}

    try:
        from .shell_color import observe_shell_color, unavailable
    except ImportError:
        from shell_color import observe_shell_color, unavailable
    color = observe_shell_color(rgb) if presence['status'] == 'shrimp' else unavailable('Chưa xác nhận ảnh có tôm.')
    abnormalities = {
        'assessed': False,
        'abnormal_detected': False,
        'health_summary': 'Chưa đánh giá',
        'alerts': [],
        'details': ['Hiện chỉ hỗ trợ phân tích dấu hiệu qua ảnh khi nhận diện được tôm sú.'],
    }
    if classification['class_id'] == 'tom_su':
        try:
            sign, = classify_images([rgb])
            summary = TIGER_VISUAL_SIGNS[sign]
            detected = sign != 'no_visible_target_sign'
            abnormalities = {
                'assessed': True, 'visual_sign': sign, 'model_version': TIGER_SIGNS_VERSION,
                'abnormal_detected': detected, 'health_summary': summary, 'alerts': [summary] if detected else [],
                'details': ['Kết quả thử nghiệm qua ảnh tôm sú, cần kiểm tra thêm để xác nhận bệnh.'],
            }
        except Exception as exc:
            print(f'Tiger-shrimp sign inference failed: {exc}', file=sys.stderr)
            abnormalities['details'] = ['Mô hình dấu hiệu tôm sú hiện chưa sẵn sàng.']

    return {
        **classification,
        "analysis_contract_version": ANALYSIS_CONTRACT_VERSION,
        "color_analysis": color,
        "success": True,
        "model_status": "YOLO_SPECIES_WITH_PRESENCE_GATE",
        "model_version": version,
        "species_adapter_version": adapter_version,
        "image_content_status": presence['status'],
        "presence_score": presence['score'],
        "presence_gate_version": presence['version'],
        "processing_time": f"{time.time() - start_time:.2f} giây",
        "image_dimensions": f"{width} x {height} px",
        "health_status": "Chưa đánh giá",
        "commercial_grade": "Chưa đánh giá",
        "abnormal_detected": abnormalities['abnormal_detected'],
        "alerts": abnormalities['alerts'],
        "abnormalities": abnormalities,
        "angle_guidance": {
            "needs_reshoot": presence['status'] == 'shrimp' and classification['identification_status'] == 'uncertain',
            "confidence": round(confidence, 1),
            "threshold": threshold,
            "warning": classification['description'] if presence['status'] != 'shrimp' else
                ("Chưa đủ độ tin cậy để kết luận loại tôm; hãy thử ảnh rõ hơn." if confidence < threshold else "Độ tin cậy chỉ áp dụng cho phân loại loại tôm; chưa đánh giá góc chụp."),
            "instructions": [],
        },
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({
            "error": "Cần truyền đường dẫn file ảnh: python predict.py <path_to_image>"
        }, ensure_ascii=False, indent=2))
        sys.exit(1)

    img_arg = sys.argv[1]
    res = predict_group(img_arg) if sys.argv[2:] == ['--group'] else predict_shrimp(img_arg)
    print(json.dumps(res, ensure_ascii=False, indent=2))
