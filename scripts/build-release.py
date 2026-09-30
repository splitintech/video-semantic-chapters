"""Build CPU/GPU images from one immutable release input manifest. Never deploys."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

parser=argparse.ArgumentParser();parser.add_argument('manifest');parser.add_argument('--tag',required=True);parser.add_argument('--check',action='store_true')
args=parser.parse_args();root=Path(__file__).resolve().parents[1];manifest=json.loads(Path(args.manifest).read_text())
for profile in ('cpu','gpu'):
    base=manifest['baseImages'][profile]
    if not re.fullmatch(r'[a-zA-Z0-9./:_-]+@sha256:[a-f0-9]{64}',base): raise SystemExit('Digest-pinned base required for '+profile)
if not re.fullmatch(r'\d{8}T\d{6}Z',manifest['debianSnapshot']): raise SystemExit('Immutable Debian snapshot required')
if not re.fullmatch(r'[a-zA-Z0-9.+:~_-]+',manifest['ffmpegVersion']): raise SystemExit('Exact FFmpeg version required')
lock=root/'requirements-linux.lock'
if hashlib.sha256(lock.read_bytes()).hexdigest()!=manifest['dependencyLockSha256']: raise SystemExit('Dependency lock mismatch')
recipe=root/manifest['recipePath']
from video_semantic_chapters.contracts import Recipe
from video_semantic_chapters.attestation import engine_identity
recipe_data=Recipe.model_validate_json(recipe.read_text())
if not recipe_data.models: raise SystemExit('Pinned recipe required')
if args.check:
    print(json.dumps({'valid':True,'configHash':recipe_data.identity,'engineHash':engine_identity()}));raise SystemExit()
for profile in ('cpu','gpu'):
    subprocess.run(['docker','build','--platform','linux/amd64','--build-arg',f'BASE_IMAGE={manifest["baseImages"][profile]}',
      '--build-arg',f'DEBIAN_SNAPSHOT={manifest["debianSnapshot"]}','--build-arg',f'FFMPEG_VERSION={manifest["ffmpegVersion"]}',
      '--build-arg',f'RECIPE_PATH={manifest["recipePath"]}','--build-arg',f'ENGINE_HASH={engine_identity()}',
      '-t',f'{args.tag}-{profile}',str(root)],check=True)
