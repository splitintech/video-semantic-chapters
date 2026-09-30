"""Validate release/account evidence before permitting qualification submissions."""
import argparse
import json
import re
from pathlib import Path
from video_semantic_chapters.attestation import engine_identity
parser=argparse.ArgumentParser();parser.add_argument('profile');args=parser.parse_args()
p=json.loads(Path(args.profile).read_text())
required=['provider','region','imageDigest','configHash','engineHash','cpu','memoryGiB','diskGiB','concurrencyQuota','worstCaseAttemptUsd']
if any(k not in p for k in required):raise SystemExit('Incomplete provider preflight')
if p['provider'] not in ('modal','daytona') or not p['region'] or not re.fullmatch(r'sha256:[a-f0-9]{64}',p['imageDigest']):raise SystemExit('Invalid provider identity')
if p['engineHash']!=engine_identity():raise SystemExit('Worker release mismatch')
if any(not isinstance(p[k],(int,float)) or p[k]<=0 for k in ['cpu','memoryGiB','diskGiB','worstCaseAttemptUsd']):raise SystemExit('Invalid resource reservation')
if p['concurrencyQuota']<4:raise SystemExit('Account quota cannot qualify the agreed concurrency')
print(json.dumps({'configurationValid':True,'liveQualified':False,'provider':p['provider'],'engineHash':p['engineHash']}))
