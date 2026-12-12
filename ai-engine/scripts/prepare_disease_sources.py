"""Prepare original published labels, grouping duplicates across both sources.

Research labels are source-provided, not laboratory confirmations. No invented
eight-species annotations. Never use pre-augmented or annotated copies as new data.
"""
import hashlib
import json
import random
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from prepare_dataset import fingerprint, related

ROOT=Path(__file__).resolve().parent.parent
LABELS={'Black Gill':'black_gill','Healthy':'no_visible_target_sign','WSSV':'white_spot_like',
        'Yellowhead':'yellow_head_like','BG':'black_gill','BG_WSSV':'black_gill_white_spot_like','WSSV_BG':'black_gill_white_spot_like'}


def safe_extract(archive,destination):
    with zipfile.ZipFile(archive) as zipped:
        for info in zipped.infolist():
            name=info.filename.replace('\\','/')
            target=(destination/name).resolve()
            if destination.resolve() not in target.parents or ':' in name:
                raise ValueError('Unsafe archive path')
            if info.is_dir():continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with zipped.open(info) as source,target.open('wb') as output:
                shutil.copyfileobj(source,output)


def prepare():
    external=ROOT/'disease_data/external'
    inventory=json.loads((external/'download_manifest.json').read_text())
    required=[r for r in inventory if '/Original/' in r['path'] or r['path'].endswith('/Raw Images.zip')]
    for row in required:
        file=external/row['path']
        if not file.exists() or hashlib.sha256(file.read_bytes()).hexdigest()!=row['source']['content_details']['sha256_hash']:
            raise ValueError(f'Training originals not yet downloaded/verified: {file}')
    output=ROOT/'disease_data/curated_v1'
    if output.exists():raise FileExistsError(output)
    raw=external/'jhrtdj9txm/Root/Raw Images.zip'
    extracted=ROOT/'disease_data/raw_bd'
    if not extracted.exists():safe_extract(raw,extracted)
    candidates=[]
    for source,folder in [('tiger',external/'9dj4sk5d55/Original'),('bd',extracted)]:
        for path in sorted(folder.rglob('*')):
            if path.suffix.lower() not in {'.jpg','.jpeg','.png','.webp','.bmp'}:continue
            if '__MACOSX' in path.parts or path.name.startswith('._'):continue
            parts=[re.sub(r'^\d+[.\s_-]+','',p).strip() for p in path.relative_to(folder).parts[:-1]]
            labels=[LABELS[p] for p in parts if p in LABELS]
            if len(set(labels))!=1:raise ValueError(f'Unknown label {path}')
            exact,phash,dhash=fingerprint(path)
            candidates.append(dict(source=source,label=labels[0],original_path=str(path.relative_to(ROOT)),
                                   pixels_sha256=exact,phash=phash,dhash=dhash,
                                   file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),species='tom_su' if source=='tiger' else 'not_annotated',
                                   capture_family=(source+':'+labels[0]+':'+path.stem.split('-img-')[0]) if source=='bd' and '-img-' in path.stem else None,
                                   label_source='published_folder_label_not_independently_verified'))
    parent=list(range(len(candidates)))
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,row in enumerate(candidates):
        for j in range(i):
            if (row['capture_family'] and row['capture_family']==candidates[j]['capture_family']) or related(row,candidates[j]):parent[find(i)]=find(j)
    grouped=defaultdict(list)
    for i,row in enumerate(candidates):grouped[find(i)].append(row)
    strata=defaultdict(list);quarantine=[];seen=set()
    for index,group in grouped.items():
        if len({r['label'] for r in group})>1:
            quarantine.extend(dict(r,reason='conflicting_source_labels') for r in group);continue
        unique=[]
        for row in group:
            if row['pixels_sha256'] in seen:
                quarantine.append(dict(row,reason='duplicate_pixels'));continue
            seen.add(row['pixels_sha256']);row['group']=f'group_{index:05d}';unique.append(row)
        if unique:strata[unique[0]['label']].append(unique)
    rng=random.Random(4816);manifest=[]
    for label,groups in sorted(strata.items()):
        if len(groups)<3:raise ValueError(f'Insufficient groups {label}')
        rng.shuffle(groups);counts=Counter();total=sum(map(len,groups))
        for i,group in enumerate(groups):
            split='test' if counts['test']<total*.15 and i<len(groups)-2 else 'val' if counts['val']<total*.15 and i<len(groups)-1 else 'train'
            for row in group:
                original=ROOT/row['original_path'];relative=Path(split)/label/(row['file_sha256'][:20]+original.suffix.lower())
                target=output/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target)
                row.update(split=split,path=relative.as_posix());manifest.append(row)
            counts[split]+=len(group)
    output.mkdir(exist_ok=True,parents=True)
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2))
    (output/'quarantine.json').write_text(json.dumps(quarantine,indent=2))
    summary=dict(images=len(manifest),quarantined=len(quarantine),counts={s:dict(Counter(r['label'] for r in manifest if r['split']==s)) for s in ['train','val','test']},
                 scope='Tiger source: tiger shrimp; BD species not individually annotated. No eight-species disease validation.',
                 limitations='Perceptual groups reduce leakage but cannot prove animal/farm independence without capture IDs. Folder labels are not diagnoses.',
                 sources=['https://doi.org/10.17632/9dj4sk5d55.1','https://doi.org/10.17632/jhrtdj9txm.3'],licence='CC BY 4.0',
                 modifications='Original images only; remapped labels, excluded duplicates/conflicts, new grouped splits; pre-augmented images excluded.')
    (output/'ATTRIBUTION.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2),flush=True)


if __name__=='__main__':prepare()
