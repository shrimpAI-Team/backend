"""Download published CC BY 4.0 sources, preserving source paths and SHA256.

Tiger augmented files are archived but must not be randomly split for training.
"""
import concurrent.futures
import hashlib
import json
import time
import threading
from pathlib import Path

import requests

ROOT=Path(__file__).resolve().parent.parent/'disease_data/external'
HEADERS={'Accept':'application/vnd.mendeley-public-dataset.1+json'}
LOCAL=threading.local()


def get(url,**kwargs):
    for attempt in range(5):
        try:
            if not hasattr(LOCAL,'session'):LOCAL.session=requests.Session()
            response=LOCAL.session.get(url,timeout=120,**kwargs);response.raise_for_status();return response
        except requests.RequestException:
            if attempt==4:raise
            time.sleep(2**attempt)


def main():
    entries=[]
    for dataset,version in [('9dj4sk5d55',1),('jhrtdj9txm',3)]:
        base=f'https://data.mendeley.com/public-api/datasets/{dataset}'
        folders=get(f'{base}/folders/{version}',headers=HEADERS).json()
        lookup={r['id']:r for r in folders}
        def folder_path(folder):
            row=lookup[folder]
            return (folder_path(row['parent_id']) if row.get('parent_id') else Path())/row['name']
        for folder in folders:
            start=0
            while True:
                files=get(base+'/files',params={'folder_id':folder['id'],'version':version,'$start':start,'$limit':1000},headers=HEADERS).json()
                if not isinstance(files,list):raise ValueError(files)
                for item in files:
                    name=item['filename']
                    if Path(name).name!=name:raise ValueError('Unsafe source filename')
                    entries.append(dict(dataset=dataset,version=version,source=item,path=(Path(dataset)/folder_path(folder['id'])/name).as_posix()))
                if len(files)<1000:break
                start+=1000
    ROOT.mkdir(parents=True,exist_ok=True)
    (ROOT/'download_manifest.json').write_text(json.dumps(entries,indent=2))
    print(f'Files: {len(entries)}; bytes: {sum(r["source"]["size"] for r in entries)}',flush=True)
    def download(row):
        path=ROOT/row['path'];details=row['source']['content_details'];expected=details['sha256_hash']
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()==expected:return
        path.parent.mkdir(parents=True,exist_ok=True)
        response=get(details['download_url'],stream=True)
        temporary=path.with_suffix(path.suffix+'.partial');digest=hashlib.sha256()
        with temporary.open('wb') as stream:
            for block in response.iter_content(1024*1024):
                stream.write(block);digest.update(block)
        if digest.hexdigest()!=expected:raise ValueError(f'Hash mismatch {path}')
        temporary.replace(path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for index,_ in enumerate(pool.map(download,entries)):
            if index%100==0:print(f'Verified {index+1}/{len(entries)}',flush=True)
    (ROOT/'DOWNLOAD_COMPLETE.json').write_text(json.dumps(dict(files=len(entries),hashes_verified=True,sources=['10.17632/9dj4sk5d55.1','10.17632/jhrtdj9txm.3'],licence='CC BY 4.0'),indent=2))


if __name__=='__main__':main()
