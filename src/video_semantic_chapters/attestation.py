"""Code identity independent of provider, checkout path, and bytecode caches."""
import hashlib
import os
from pathlib import Path

def engine_identity():
    root=Path(__file__).parent;digest=hashlib.sha256()
    for file in sorted(root.glob('*.py')):
        digest.update(file.name.encode()+b'\0'+file.read_bytes()+b'\0')
    return digest.hexdigest()

def verify_release():
    expected=os.environ.get('CHAPTER_ENGINE_HASH')
    if not expected or engine_identity()!=expected: raise RuntimeError('worker_release_mismatch')
    return expected
