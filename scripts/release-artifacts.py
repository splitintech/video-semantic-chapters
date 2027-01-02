"""Build and inspect distributable artifacts without publishing credentials or customer data."""
import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, default=root / 'dist')
args = parser.parse_args()
directory = args.output.resolve()
directory.mkdir(parents=True, exist_ok=True)
if any(directory.iterdir()):
    raise SystemExit('Choose an empty release output directory')
subprocess.run([sys.executable,'-m','build','--no-isolation','--outdir',str(directory),str(root)],check=True)
artifacts=[]
formats = []
for file in sorted(directory.iterdir()):
    if file.suffix=='.whl':
        with zipfile.ZipFile(file) as archive: names=archive.namelist()
        formats.append('wheel')
    elif file.name.endswith('.tar.gz'):
        with tarfile.open(file) as archive:names=archive.getnames()
        formats.append('sdist')
    else:continue
    forbidden={'private-data','artifacts','models','.env','.git','evidence','private-suggestions.json'}
    media = {'.mp4', '.mov', '.webm', '.safetensors', '.bin', '.pth', '.pt'}
    if any(any(part in forbidden or part.startswith('.env.') for part in Path(name).parts) or Path(name).suffix.lower() in media for name in names):
        raise SystemExit('Private or media artifact found in release')
    artifacts.append({'file':file.name,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'bytes':file.stat().st_size})
if sorted(formats) != ['sdist', 'wheel']:
    raise SystemExit('Expected one wheel and one source distribution')
(directory/'release.json').write_text(json.dumps({'artifacts':artifacts,'published':False},indent=2)+'\n')
