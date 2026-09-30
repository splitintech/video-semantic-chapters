"""Build and inspect distributable artifacts without publishing credentials or customer data."""
import hashlib
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
subprocess.run([sys.executable,'-m','build','--no-isolation',str(root)],check=True)
artifacts=[]
for file in sorted((root/'dist').glob('*')):
    if file.suffix=='.whl':
        with zipfile.ZipFile(file) as archive: names=archive.namelist()
    elif file.name.endswith('.tar.gz'):
        with tarfile.open(file) as archive:names=archive.getnames()
    else:continue
    forbidden={'private-data','artifacts','models','.env','.git'}
    if any(any(part in forbidden or part.startswith('.env.') for part in Path(name).parts) or Path(name).suffix in {'.mp4','.mov','.webm'} for name in names):
        raise SystemExit('Private or media artifact found in release')
    artifacts.append({'file':file.name,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'bytes':file.stat().st_size})
(root/'dist/release.json').write_text(json.dumps({'artifacts':artifacts,'published':False},indent=2)+'\n')
