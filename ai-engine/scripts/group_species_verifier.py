"""Optional second opinion for close-up shrimp group analysis."""

import os
from functools import lru_cache
from pathlib import Path


LABELS = ('tom_su', 'the_chan_trang', 'tom_cang_xanh', 'tom_dat', 'tom_tit',
          'tom_hum', 'tom_hum_dat', 'tep_kieng', 'other')

# These two groups are the ones for which this verifier showed useful evidence.
VERIFIED_GROUPS = {'tom_su', 'tom_cang_xanh'}


@lru_cache(maxsize=1)
def load_encoder(path, modified, size):
    import torch
    return torch.jit.load(path, map_location='cpu').eval()


@lru_cache(maxsize=1)
def preprocess():
    from torchvision.transforms import CenterCrop, Compose, InterpolationMode, Normalize, Resize, ToTensor

    return Compose([Resize(224, interpolation=InterpolationMode.BICUBIC), CenterCrop(224), ToTensor(),
                    Normalize((.48145466, .4578275, .40821073), (.26862954, .26130258, .27577711))])


def verifier_label(logits, threshold):
    votes = logits.argmax(dim=-1)
    scores = logits.mean(dim=0).softmax(dim=-1)
    index = int(scores.argmax())
    species = LABELS[index]
    confidence = float(scores[index]) * 100
    if species in VERIFIED_GROUPS and confidence >= max(90, threshold) and int((votes == index).sum()) >= 2:
        return species, confidence
    return None


def score_boxes(encoder, image, predictions, inset=0):
    import torch
    from PIL import Image, ImageOps

    transform = preprocess()
    width, height = image.size
    pixels = []
    for candidate, _, _ in predictions:
        left, top, right, bottom = candidate.box
        dx, dy = (right - left) * inset, (bottom - top) * inset
        x = int((left + dx) * width)
        y = int((top + dy) * height)
        crop = image.crop((x, y, max(x + 1, round((right - dx) * width)),
                           max(y + 1, round((bottom - dy) * height))))
        crop.thumbnail((448, 448))
        side = max(crop.size)
        padded = ImageOps.pad(crop, (side, side), color=(116, 114, 108))
        pixels.extend(transform(patch) for patch in (crop, padded, crop.resize((224, 224), Image.Resampling.BICUBIC)))
    return encoder(torch.stack(pixels)).reshape(len(predictions), 3, len(LABELS))


def get_verifier():
    if os.environ.get('SHRIMP_GROUP_VERIFIER', '1') == '0':
        return None
    root = Path(__file__).resolve().parent.parent
    path = root / os.environ.get('SHRIMP_GROUP_VERIFIER_PATH', 'models/bioclip/group_species_verifier.pt')
    if not path.is_file():
        return None

    stat = path.stat()
    return load_encoder(str(path), stat.st_mtime_ns, stat.st_size)


def exclude_conflicting_group_labels(image, predictions, threshold):
    if not predictions:
        return predictions
    encoder = get_verifier()
    if encoder is None:
        return []

    import torch

    retained = []
    with torch.inference_mode():
        for start in range(0, len(predictions), 6):
            batch = predictions[start:start + 6]
            for prediction, logits in zip(batch, score_boxes(encoder, image, batch), strict=True):
                scores = logits.mean(dim=0).softmax(dim=-1)
                index = int(scores.argmax())
                if (LABELS[index] not in {'other', prediction[1]} and
                        float(scores[index]) * 100 >= threshold and int((logits.argmax(dim=-1) == index).sum()) >= 2):
                    continue
                retained.append(prediction)
    return retained


def confirm_isolated_body(encoder, crop, prediction, threshold):
    import torch

    with torch.inference_mode():
        logits = score_boxes(encoder, crop, [prediction])[0]
        confirmed = verifier_label(logits, threshold)
    return confirmed is not None and confirmed[0] == prediction[1]


def verify_group_predictions(image, predictions, threshold):
    if not predictions:
        return predictions
    encoder = get_verifier()
    if encoder is None:
        return predictions

    import torch

    verified = []
    with torch.inference_mode():
        for start in range(0, len(predictions), 6):
            batch = predictions[start:start + 6]
            checks = [verifier_label(votes, threshold) for votes in score_boxes(encoder, image, batch)]
            retry = [i for i, (prediction, check) in enumerate(zip(batch, checks, strict=True))
                     if not check and prediction[2] < threshold]
            if retry:
                # Background at the edge can dominate a loose body proposal.
                tighter = score_boxes(encoder, image, [batch[i] for i in retry], inset=.04)
                for i, votes in zip(retry, tighter, strict=True):
                    checks[i] = verifier_label(votes, threshold)
            for prediction, checked in zip(batch, checks, strict=True):
                verified.append((prediction[0], *checked) if checked else prediction)
    return verified


BACKGROUND = (116, 114, 108)
DENSE_REFERENCE = Path(__file__).resolve().parent.parent / 'models' / 'bioclip' / 'dense_group_reference.npz'


@lru_cache(maxsize=1)
def load_dense_reference(path, modified_ns, size):
    import numpy as np
    import torch

    with np.load(path, allow_pickle=False) as reference:
        weight = torch.tensor(reference['weight'], dtype=torch.float32)
        bias = torch.tensor(reference['bias'], dtype=torch.float32)
        exemplars = tuple(torch.tensor(reference[key], dtype=torch.float32) for key in ('mantis', 'whiteleg'))
    return weight, bias, exemplars


def dense_species_models_available():
    return DENSE_REFERENCE.is_file() and get_verifier() is not None


def dense_body_views(image, prompt, box, outline):
    import math
    import numpy as np
    from PIL import Image, ImageDraw, ImageOps

    def crop_bounds(region):
        return tuple(round(value * side) for value, side in zip(region, image.size * 2, strict=True))

    context = image.crop(crop_bounds(prompt))
    square = context.resize((224, 224))
    context_views = (ImageOps.pad(context, (224, 224), color=BACKGROUND), square, square.rotate(90), square.rotate(270))

    left, top, right, bottom = crop_bounds(box)
    body = image.crop((left, top, right, bottom))
    mask = Image.new('L', body.size)
    ImageDraw.Draw(mask).polygon([(x * image.width - left, y * image.height - top) for x, y in outline], fill=255)
    pixels = np.column_stack(np.nonzero(np.asarray(mask)))[:, ::-1]
    if len(pixels) < 8:
        return None
    _, axes = np.linalg.eigh(np.cov(pixels.T))
    angle = math.degrees(math.atan2(axes[1, -1], axes[0, -1]))
    isolated = Image.composite(body, Image.new('RGB', body.size, BACKGROUND), mask)
    rotated_mask = mask.rotate(angle, expand=True)
    aligned = isolated.rotate(angle, expand=True, fillcolor=BACKGROUND).crop(rotated_mask.getbbox())
    square = aligned.resize((224, 224))
    body_views = (ImageOps.pad(aligned, (224, 224), color=BACKGROUND), square, ImageOps.mirror(square), square.rotate(180))

    x0, y0, x1, y1 = prompt
    dx, dy = .08 * (x1 - x0), .08 * (y1 - y0)
    patch = np.asarray(image.crop(crop_bounds((x0 - dx, y0 - dy, x1 + dx, y1 + dy))), dtype=np.int16)
    red, green, blue = np.moveaxis(patch, -1, 0)
    blue_fraction = float(np.mean((blue - red > 30) & (blue - green > 14) & (red < 125)))
    return context_views + body_views, blue_fraction


def classify_dense_evidence(context, body, context_head, body_head, similarities, blue_fraction, threshold):
    floor = threshold / 100
    for label in ('tom_su', 'tom_hum'):
        if context[label] >= floor and body[label] >= floor - .10:
            return label

    mantis, whiteleg = similarities
    if body['tom_tit'] >= floor or (
        body['tom_tit'] >= .10 and mantis >= .52 and mantis - whiteleg >= .08
    ):
        return 'tom_tit'

    if context['tom_cang_xanh'] >= floor or (
        context_head['tom_cang_xanh'] >= .54 and blue_fraction >= .02
    ):
        return 'tom_cang_xanh'

    if (body_head['the_chan_trang'] >= floor - .10 and
            context_head['the_chan_trang'] + context_head['tom_dat'] >= .55 and whiteleg >= mantis):
        return 'the_chan_trang'

    label = max(context, key=context.get)
    if label != 'other' and context[label] >= floor and body[label] >= floor:
        return label
    return None


def classify_dense_group_bodies(image, bodies, threshold):
    encoder = get_verifier()
    if encoder is None or not bodies or not DENSE_REFERENCE.is_file():
        return None

    import torch
    from torch.nn.functional import normalize

    stat = DENSE_REFERENCE.stat()
    weight, bias, exemplars = load_dense_reference(str(DENSE_REFERENCE), stat.st_mtime_ns, stat.st_size)
    labels = sorted(LABELS[:-1])
    transform = preprocess()
    predictions = []
    for prompt, box, outline in bodies:
        result = dense_body_views(image, prompt, box, outline)
        if result is None:
            predictions.append(None)
            continue
        views, blue_fraction = result
        with torch.inference_mode():
            pixels = torch.stack([transform(view) for view in views])
            features = normalize(encoder.vision(pixels)).reshape(2, 4, -1)
            means = features.mean(dim=1)
            text_scores = (means @ encoder.text.T * encoder.scale).softmax(dim=-1).tolist()
            head_scores = (means @ weight.T + bias).softmax(dim=-1).tolist()
            similarities = [float((features[0] @ bank.T).topk(4, dim=-1).values.mean(-1).max()) for bank in exemplars]
        context, body = (dict(zip(LABELS, scores, strict=True)) for scores in text_scores)
        context_head, body_head = (dict(zip(labels, scores, strict=True)) for scores in head_scores)
        predictions.append(classify_dense_evidence(context, body, context_head, body_head, similarities, blue_fraction, threshold))
    return predictions
