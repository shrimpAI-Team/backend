"""Build the optional BioCLIP verifier from the published Imageomics checkpoint."""

import argparse
from pathlib import Path

from group_species_verifier import LABELS

BIOCLIP_REPO = 'imageomics/bioclip'
BIOCLIP_REVISION = 'ce901ab3c6a913f9e9ef94ce6d27761069f4f01c'

PROMPTS = {
    'tom_su': ('Penaeus monodon', 'black tiger prawn', 'giant tiger shrimp'),
    'the_chan_trang': ('Litopenaeus vannamei', 'Penaeus vannamei', 'Pacific whiteleg shrimp'),
    'tom_cang_xanh': ('Macrobrachium rosenbergii', 'giant freshwater prawn', 'giant river prawn'),
    'tom_dat': ('Metapenaeus ensis', 'Metapenaeus', 'greasyback shrimp'),
    'tom_tit': ('Stomatopoda', 'mantis shrimp'),
    'tom_hum': ('Panulirus', 'spiny lobster'),
    'tom_hum_dat': ('Procambarus', 'crayfish'),
    'tep_kieng': ('Neocaridina davidi', 'cherry shrimp'),
    'other': ('plastic basket', 'hand', 'water', 'pond', 'net', 'seafood pile', 'cooked shrimp', 'fish', 'rock'),
}


def export(output):
    import open_clip
    import torch
    from huggingface_hub import snapshot_download
    from torch.nn.functional import normalize

    if output.exists():
        raise FileExistsError(output)

    source = snapshot_download(
        BIOCLIP_REPO, revision=BIOCLIP_REVISION,
        allow_patterns=['open_clip_config.json', 'open_clip_pytorch_model.bin'],
    )
    model, _, _ = open_clip.create_model_and_transforms(f'local-dir:{source}')
    model.eval()
    tokenizer = open_clip.get_tokenizer('ViT-B-16')

    class VerificationEncoder(torch.nn.Module):
        def __init__(self, vision, text, scale):
            super().__init__()
            self.vision = vision
            self.register_buffer('text', text)
            self.register_buffer('scale', scale)

        def forward(self, pixels):
            return (normalize(self.vision(pixels)) @ self.text.T) * self.scale

    with torch.no_grad():
        text = torch.stack([normalize(normalize(model.encode_text(tokenizer([
            f'a photo of {term}.' for term in PROMPTS[label]
        ]))).mean(dim=0), dim=0) for label in LABELS])
        encoder = VerificationEncoder(model.visual, text, model.logit_scale.exp()).eval()
        traced = torch.jit.trace(encoder, torch.zeros(1, 3, 224, 224), check_trace=False)
        example = torch.rand(3, 3, 224, 224)
        torch.testing.assert_close(traced(example), encoder(example), rtol=1e-4, atol=1e-4)
        output.parent.mkdir(parents=True, exist_ok=True)
        traced.save(str(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    export(parser.parse_args().output)
