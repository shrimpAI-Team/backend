"""Independent full-body proposals for crowded group scans."""

from functools import lru_cache
from pathlib import Path

MODEL_ID = 'IDEA-Research/grounding-dino-tiny'
MODEL_REVISION = 'a2bb814dd30d776dcf7e30523b00659f4f141c71'


@lru_cache(maxsize=1)
def load_group_localizer():
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    processor = AutoProcessor.from_pretrained(MODEL_ID, revision=MODEL_REVISION, local_files_only=True)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(
        MODEL_ID, revision=MODEL_REVISION, local_files_only=True, use_safetensors=True
    )
    return processor, model.eval()


def locate_group_bodies(image, *, detailed=False):
    import torch

    processor, model = load_group_localizer()
    size = {'shortest_edge': 800, 'longest_edge': 1333} if detailed else {
        'shortest_edge': 672, 'longest_edge': 1120
    }
    inputs = processor(images=image, text='shrimp . prawn .', size=size, return_tensors='pt')
    with torch.inference_mode():
        output = model(**inputs)
    result = processor.post_process_grounded_object_detection(
        output, inputs.input_ids, threshold=.18, target_sizes=[(image.height, image.width)]
    )[0]
    proposals = []
    for score, pixels in zip(result['scores'].tolist(), result['boxes'].tolist(), strict=True):
        box = [max(0., min(1., point / side)) for point, side in zip(pixels, image.size * 2, strict=True)]
        left, top, right, bottom = box
        # Exclude scene-wide regions and fragments before checking individual bodies.
        if left < right and top < bottom and .005 <= (right - left) * (bottom - top) <= .42:
            proposals.append((score, box))
    return sorted(proposals, key=lambda proposal: proposal[0], reverse=True)


@lru_cache(maxsize=1)
def load_body_isolator(path, modified_ns, size):
    from ultralytics import SAM

    return SAM(path)


def isolate_group_bodies(image, boxes):
    checkpoint = Path(__file__).resolve().parent.parent / 'models/mobile_sam.pt'
    if not checkpoint.is_file():
        return []
    stat = checkpoint.stat()
    isolator = load_body_isolator(str(checkpoint), stat.st_mtime_ns, stat.st_size)
    prompts = [[round(value * side) for value, side in zip(box, image.size * 2, strict=True)] for box in boxes]
    result = isolator.predict(image, bboxes=prompts, imgsz=1024, verbose=False)[0]
    if result.masks is None or result.boxes is None:
        return []
    return [(box, outline) for box, outline, score in zip(
        result.boxes.xyxyn.cpu().tolist(), result.masks.xyn, result.boxes.conf.cpu().tolist(), strict=True
    ) if score >= .8]
