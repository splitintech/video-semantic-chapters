"""Create a reviewed, checksum-pinned local Places365 candidate without fetching weights."""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

MAPPING={'kitchen':'kitchen','bedroom':'bedroom','bathroom':'bathroom','living_room':'living_room',
 'dining_room':'dining','home_office':'office','laundromat':'laundry','closet':'closet',
 'balcony/interior':'balcony','balcony/exterior':'balcony','staircase':'stairs','garage/indoor':'garage',
 'corridor':'hallway','entrance_hall':'entry'}
parser=argparse.ArgumentParser();parser.add_argument('--weights',required=True);parser.add_argument('--categories',required=True)
parser.add_argument('--upstream-commit',required=True);parser.add_argument('--output',required=True)
args=parser.parse_args()
if not re.fullmatch('[a-f0-9]{40}',args.upstream_commit): raise SystemExit('Immutable upstream commit required')
root=Path(args.output);root.mkdir(parents=True,exist_ok=True)
rows=[line.split() for line in Path(args.categories).read_text().splitlines() if line.strip()]
if len(rows)!=365 or {int(index) for _,index in rows}!=set(range(365)): raise SystemExit('Full upstream category index required')
mapping={index:MAPPING.get(name[3:],'unknown') for name,index in rows}
(root/'residential-map.json').write_text(json.dumps(mapping,sort_keys=True,indent=2)+'\n')
shutil.copyfile(args.weights,root/'resnet18_places365.pth.tar')
files={}
for name in ('residential-map.json','resnet18_places365.pth.tar'):
    digest=hashlib.sha256()
    with (root/name).open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):digest.update(chunk)
    files[name]=digest.hexdigest()
# Manifest lives outside runtime directory so strict model loading sees only verified assets.
root.with_suffix('.lock.json').write_text(json.dumps({'kind':'places365','repository':'local:'+str(root.resolve()),
 'revision':args.upstream_commit,'files':files},indent=2)+'\n')
print('Created candidate mapping and lock. This is not category qualification.')
