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
