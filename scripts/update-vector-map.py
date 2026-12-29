"""Build and atomically publish a validated upper-map archive. No print data writes."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

URL='https://download.geofabrik.de/europe/lithuania/lithuania-latest-free.gpkg.zip'
ROOT=Path('/srv/storage/map-data/navigation-v2')
TIPPECANOE=Path('/srv/storage/map-data/nav-v2-build/tool/usr/bin/tippecanoe.bin')
SCRIPTS=Path(__file__).resolve().parent
LIMIT=750*1024**2
LAYERS=('land','water','streams','roads','buildings','places','rail')


def read_state(root):
    path=root/'state.json'
    return json.loads(path.read_text()) if path.exists() else {}


def write_state(root,state):
    with tempfile.NamedTemporaryFile(mode='w',dir=root,delete=False) as file:
        json.dump(state,file,indent=2)
        file.write('\n')
        file.flush()
        os.fsync(file.fileno())
        path=Path(file.name)
    try:
        path.chmod(0o644)
        path.replace(root/'state.json')
        fd=os.open(root,os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        path.unlink(missing_ok=True)


def validate(archive):
    subprocess.run([sys.executable,str(SCRIPTS/'verify-vector-archive.py'),str(archive)],check=True)


def activate(root,candidate,state,source=None):
    validate(candidate)
    with candidate.open('rb') as file:
        revision=hashlib.file_digest(file,'sha256').hexdigest()[:12]
    target=root/f'{revision}.pmtiles'
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as file:
            staging=Path(file.name)
        try:
            shutil.copyfile(candidate,staging)
            staging.chmod(0o644)
            with staging.open('rb') as file:
                os.fsync(file.fileno())
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
    if revision!=state.get('active'):
        state={**state,'active':revision,'previous':state.get('active')}
    if source:
        state={**state,'last_processed':source}
    write_state(root,state)
    print(f'Active archive {revision}. Previous archive {state.get("previous")}.',flush=True)
    return state


def rollback(root,state):
    revision=state.get('previous')
    if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{12}',revision):
        raise ValueError('No previous archive to restore')
    validate(root/f'{revision}.pmtiles')
    write_state(root,{**state,'active':revision,'previous':state['active']})
    print(f'Restored archive {revision}.',flush=True)


def fingerprint(headers):
    return {key:headers[key] for key in ('ETag','Last-Modified') if headers.get(key)}


def download(path,expected):
    with urlopen(Request(URL,headers={'User-Agent':'MGRS-Maps-LT/1.0'}),timeout=45) as response:
        if fingerprint(response.headers)!=expected:
            raise ValueError('Upstream changed between metadata check and download')
        with path.open('wb') as file:
            remaining=LIMIT
            while chunk:=response.read(1024*1024):
                remaining-=len(chunk)
                if remaining<0:
                    raise ValueError('Download exceeded size limit')
                file.write(chunk)


def extract(path,target):
    with zipfile.ZipFile(path) as archive:
        matches=[entry for entry in archive.infolist() if entry.filename.lower().endswith('.gpkg')]
        if len(matches)!=1 or not 0<matches[0].file_size<=4*1024**3:
            raise ValueError('Expected one bounded GeoPackage')
        with archive.open(matches[0]) as source,target.open('wb') as output:
            shutil.copyfileobj(source,output)


def update(root,state,tippecanoe):
    request=Request(URL,method='HEAD',headers={'User-Agent':'MGRS-Maps-LT/1.0'})
    with urlopen(request,timeout=30) as response:
        source=fingerprint(response.headers)
        length=int(response.headers.get('Content-Length','0'))
    if not source or not 0<length<=LIMIT:
        raise ValueError('Source version or bounded download size unavailable')
    if source==state.get('last_processed'):
        print('Upstream archive unchanged.',flush=True)
        return
    if shutil.disk_usage(root).free < 12*1024**3:
        raise RuntimeError('Insufficient workspace for tile generation')
    if not tippecanoe.is_file():
        raise FileNotFoundError(tippecanoe)
    with tempfile.TemporaryDirectory(prefix='build-',dir=root) as temporary:
        work=Path(temporary)
        bundle=work/'source.zip'
        gpkg=work/'source.gpkg'
        print(f'Downloading Geofabrik navigation source ({length/1e6:.0f} MB)',flush=True)
        download(bundle,source)
        extract(bundle,gpkg)
        subprocess.run([sys.executable,str(SCRIPTS/'build-vector-input.py'),str(gpkg)],
                       cwd=work,check=True)
        candidate=work/'candidate.pmtiles'
        args=[str(tippecanoe),f'--temporary-directory={work}', '-o',str(candidate),
              '-Z8','-z15','--drop-densest-as-needed','--coalesce-densest-as-needed']
        for name in LAYERS:
            args.extend(('-L',f'{name}:{name}.geojsonseq'))
        log=root/'last-build.log'
        with log.open('w') as stream:
            subprocess.run(args,cwd=work,check=True,env={**os.environ,'TIPPECANOE_MAX_THREADS':'2'},
                           stdout=stream,stderr=subprocess.STDOUT)
        state=activate(root,candidate,state,source)
    # Keep the active and rollback versions plus all archives used in the last month.
    cutoff=time.time()-30*86400
    for archive in root.glob('*.pmtiles'):
        if (re.fullmatch(r'[0-9a-f]{12}',archive.stem)
                and archive.stem not in {state['active'],state['previous']}
                and archive.stat().st_mtime<cutoff):
            archive.unlink()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--tippecanoe',type=Path,default=TIPPECANOE)
    parser.add_argument('--publish',type=Path,help='Validate and activate an existing nationwide archive')
    parser.add_argument('--rollback',action='store_true')
    args=parser.parse_args()
    args.root.mkdir(parents=True,exist_ok=True)
    with (args.root/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=read_state(args.root)
        if args.rollback:
            rollback(args.root,state)
        elif args.publish:
            activate(args.root,args.publish,state)
        else:
            update(args.root,state,args.tippecanoe)

if __name__=='__main__':
    main()
