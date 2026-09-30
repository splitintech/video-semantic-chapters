"""Check a deployed Modal worker without admitting a customer-video job."""
import argparse
import json
from pathlib import Path
import modal

parser = argparse.ArgumentParser()
parser.add_argument('--app', default='video-semantic-chapters-0-2-0')
parser.add_argument('--output', type=Path)
args = parser.parse_args()
worker = modal.Cls.from_name(args.app, 'ChapterWorker')()
call = worker.health.spawn()
print('Health call: ' + call.object_id, flush=True)
try:
    result = call.get(timeout=600)
except BaseException:
    call.cancel(terminate_containers=True)
    raise
if args.output:
    args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if not result.get('ready'):
    raise SystemExit('Worker model process is not ready')
