"""Collect candidates for an eight-group external evaluation, pending visual review."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlencode

from collect_species_review import LICENSES, fetch
from prepare_dataset import fingerprint, related

TAXA = {
    'the_chan_trang': ('Penaeus vannamei',),
    'tom_dat': ('Metapenaeus',),
    'tom_su': ('Penaeus monodon',),
    'tom_cang_xanh': ('Macrobrachium rosenbergii',),
    'tom_hum': ('Panulirus',),
    'tom_hum_dat': ('Procambarus', 'Cherax'),
    'tom_tit': ('Oratosquilla oratoria', 'Squilla mantis',
                'Lysiosquillina maculata', 'Odontodactylus scyllarus'),
    'tep_kieng': ('Neocaridina davidi',),
}


def collect(stage, manifests):
    reference = [
        row for path in manifests
        for row in json.loads(path.read_text(encoding='utf-8'))
    ]
    stage.mkdir(exist_ok=False)
    for label, taxa in TAXA.items():
        candidates = []
        observers = set()
        limit = 9 if label in {'the_chan_trang', 'tom_dat', 'tom_su'} else 6
        for taxon in taxa:
            query = urlencode(dict(taxon_name=taxon, quality_grade='research',
                                   photo_license=','.join(sorted(LICENSES)), per_page=50))
            observations = json.loads(fetch('https://api.inaturalist.org/v1/observations?' + query))
            for observation in observations['results']:
                if len(candidates) >= limit:
                    break
                taxon_data = observation['taxon']
                observer = observation['user']['login']
                source_url = observation['uri']
                if taxon_data['rank'] != 'species' or observer in observers:
                    continue
                if any(row.get('source_url') == source_url for row in reference):
                    continue
                for photo in observation['photos']:
                    if photo['license_code'] not in LICENSES:
                        continue
                    url = photo['url'].replace('/square.', '/medium.')
                    path = stage / f"inat_{observation['id']}_{photo['id']}{Path(url.split('?')[0]).suffix}"
                    path.write_bytes(fetch(url))
                    pixels, phash, dhash = fingerprint(path)
                    row = dict(file=path.name, label=label, scientific_name=taxon_data['name'],
                               label_review='iNaturalist research grade, pending visual review',
                               observation_id=observation['id'], source_url=source_url,
                               observer=observer, attribution=photo['attribution'],
                               license=photo['license_code'], photo_url=url,
                               pixels_sha256=pixels, phash=phash, dhash=dhash)
                    if any(related(row, previous) for previous in reference):
                        path.unlink()
                        continue
                    candidates.append(row)
                    reference.append(row)
                    observers.add(observer)
                    break
        (stage / f'{label}.json').write_text(json.dumps(candidates, indent=2), encoding='utf-8')
        print(f'{label}: {len(candidates)}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', type=Path)
    parser.add_argument('manifests', nargs='+', type=Path)
    args = parser.parse_args()
    collect(args.stage, args.manifests)
