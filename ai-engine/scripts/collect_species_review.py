"""Stage openly licensed iNaturalist photos for review before training."""
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from prepare_dataset import fingerprint, related

ROOT = Path(__file__).resolve().parent.parent
TAXA = {
    'the_chan_trang': 'Penaeus vannamei',
    'tom_su': 'Penaeus monodon',
    'tom_dat': 'Metapenaeus',
}
LICENSES = {'cc0', 'cc-by'}


def fetch(url):
    request = Request(url, headers={'User-Agent': 'shrimpAI dataset review/1.0'})
    with urlopen(request, timeout=20) as response:
        return response.read()


def main():
    baseline = ROOT / 'datasets_curated_v1'
    stage = ROOT / 'species_review_v2'
    stage.mkdir(exist_ok=False)
    reference = json.loads((baseline / 'manifest.json').read_text(encoding='utf-8'))
    records = []
    for label, taxon in TAXA.items():
        query = urlencode(dict(taxon_name=taxon, quality_grade='research',
                               photo_license=','.join(sorted(LICENSES)), per_page=100))
        response = json.loads(fetch('https://api.inaturalist.org/v1/observations?' + query))
        for observation in response['results']:
            name = observation['taxon']['name']
            if name != taxon and not (label == 'tom_dat' and name.startswith(taxon + ' ')):
                continue
            for photo in observation['photos']:
                license_code = photo['license_code']
                if license_code not in LICENSES:
                    continue
                url = photo['url'].replace('/square.', '/medium.')
                extension = Path(url.split('?')[0]).suffix
                path = stage / f"inat_{observation['id']}_{photo['id']}{extension}"
                path.write_bytes(fetch(url))
                pixels, phash, dhash = fingerprint(path)
                row = dict(file=path.name, label=label, scientific_name=name,
                           observation_id=observation['id'], source_url=observation['uri'],
                           attribution=photo['attribution'], license=license_code,
                           photo_url=url, pixels_sha256=pixels, phash=phash, dhash=dhash)
                if any(related(row, previous) for previous in reference):
                    path.unlink()
                    continue
                records.append(row)
                reference.append(row)
                break
    (stage / 'candidates.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    print(f'Staged {len(records)} images in {stage}')


if __name__ == '__main__':
    main()
