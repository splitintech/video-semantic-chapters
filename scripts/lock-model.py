"""Resolve a Hugging Face revision once; hash every downloaded runtime file."""
import argparse
import hashlib
import json
from pathlib import Path
from huggingface_hub import HfApi, snapshot_download

parser = argparse.ArgumentParser()
parser.add_argument('repository')
parser.add_argument('--kind', required=True, choices=['siglip2', 'grounding_dino', 'dinov2'])
parser.add_argument('--revision', required=True)
parser.add_argument('--output', required=True)
args = parser.parse_args()
revision = HfApi().model_info(args.repository, revision=args.revision).sha
root = Path(snapshot_download(args.repository, revision=revision,
    allow_patterns=['*.json', '*.safetensors', '*.txt', '*.model']))
files = {}
for path in sorted(root.rglob('*')):
    if path.is_file():
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b''): digest.update(chunk)
        files[str(path.relative_to(root))] = digest.hexdigest()
if not any(name.endswith('.safetensors') for name in files):
    raise SystemExit('No safetensors weights found; inspect the model repository.')
Path(args.output).write_text(json.dumps(dict(kind=args.kind, repository=args.repository,
    revision=revision, files=files), indent=2)+'\n')
