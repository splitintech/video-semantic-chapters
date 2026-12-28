from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path


class AnalysisError(RuntimeError):
    def __init__(self, code, diagnostic=None, metrics=None):
        super().__init__(code)
        self.diagnostic = diagnostic
        self.metrics = metrics or {}


def sanitize_decoder_text(value):
    value = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', value)
    value = re.sub(r'(?i)authorization\s*[:=]\s*(?:bearer\s+|basic\s+)?[^\s,;]+', '[redacted]', value)
    value = re.sub(r'(?i)(authorization|bearer|apikey|api_key|token|secret|password)\s*[:=]?\s*[^\s,;]+', '[redacted]', value)
    value = re.sub(r'https?://[^\s]+', '[url]', value)
    value = re.sub(r'(?<![\w])(?:[A-Za-z]:[\\/]|/)[^\s\"\']+', '[path]', value)
    value = re.sub(r'[A-Za-z0-9_-]{32,}(?:\.[A-Za-z0-9_-]+)*', '[identifier]', value)
    return ''.join(c for c in value if c in '\n\t' or (ord(c)>=32 and ord(c)!=127))


from functools import lru_cache
@lru_cache(maxsize=2)
def decoder_version(tool):
    try:
        return subprocess.check_output([tool, '-version'], timeout=5, stderr=subprocess.DEVNULL).decode(errors='replace').splitlines()[0][:160]
    except (OSError, subprocess.SubprocessError):
        return 'unavailable'



def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command: list[str], timeout: float, cancel: threading.Event, stage='probe') -> tuple[bytes, bytes]:
    started = time.monotonic()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                   start_new_session=True)
        code = None
        try:
            while process.poll() is None:
                if cancel.wait(.05): code = 'analysis_cancelled'; break
                if time.monotonic()-started > timeout: code = 'decoder_timeout'; break
                if os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > 8*1024*1024:
                    code = 'decoder_output_limit'; break
        finally:
            if process.poll() is None:
                import signal
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                process.wait(timeout=5)
        if os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > 8*1024*1024:
            code = code or 'decoder_output_limit'
        out.seek(0); err.seek(0)
        stdout = out.read(8*1024*1024)
        stderr_size = os.fstat(err.fileno()).st_size
        if code or process.returncode:
            err.seek(0)
            raw = err.read(8*1024*1024).decode(errors='replace')
            category = code or ('decoder_configuration_invalid' if 'Error while parsing expression' in raw else
                'decoder_resource_exhausted' if any(t in raw.lower() for t in ['pthread_create failed','resource temporarily unavailable','cannot allocate memory']) else
                'invalid_media' if 'Invalid data found when processing input' in raw else 'media_decode_failed')
            raw = re.sub(r"expression '[^']{256,}'", "expression '[selection-expression]'", raw)
            safe = sanitize_decoder_text(raw)
            tail = safe.encode()[-2048:].decode(errors='ignore')
            while len(json.dumps(tail, ensure_ascii=False).encode()) > 3000:
                tail = tail[128:]
            while len(json.dumps(tail, ensure_ascii=False).encode()) > 3000:
                tail = tail[128:]
            from .contracts import DecoderDiagnostic
            tool = Path(command[0]).name
            if tool not in {'ffmpeg', 'ffprobe'}:
                raise AnalysisError(code or 'media_decode_failed')
            diagnostic = DecoderDiagnostic(stage=stage, code=category, tool=tool,
                toolVersion=decoder_version(tool), exitCode=process.returncode,
                signal=-process.returncode if process.returncode and process.returncode<0 else None,
                elapsedMs=round((time.monotonic()-started)*1000), stderrTail=tail,
                truncated=stderr_size>8*1024*1024 or len(safe.encode())>2048).model_dump(mode='json')
            raise AnalysisError(code or 'media_decode_failed', diagnostic)
        return stdout, err.read(8*1024*1024)


def probe(path: Path, expected_duration: int, cancel: threading.Event) -> dict:
    raw, _ = run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams",
                  "-show_format", "-of", "json", str(path.resolve())], 30, cancel)
    info = json.loads(raw)
    stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not stream:
        raise AnalysisError("video_missing")
    duration = float(info["format"].get("duration", 0))
    if not 0 < duration <= 300.1 or abs(duration * 1000 - expected_duration) > 250:
        raise AnalysisError("duration_invalid")
    if not 0 < stream.get("width", 0) <= 4096 or not 0 < stream.get("height", 0) <= 4096:
        raise AnalysisError("dimensions_invalid")
    return info


def frames(path: Path, requested: list[int], workspace: Path, cancel: threading.Event, stage='coarse_frames'):
    """Select actual decoded PTS nearest at/after requested times; never invent PTS."""
    from PIL import Image
    if not requested:
        return
    # One bounded decode per pass. The select expression emits the first actual
    # frame in each requested interval, preserving VFR timing through showinfo.
    terms = [f"gte(t,{t/1000:.3f})*lt(prev_selected_t,{t/1000:.3f})" for t in requested]
    # FFmpeg's expression evaluator has bounded recursive tree traversal. A flat
    # sum produces a left-deep tree that fails on dense refinement requests.
    def balanced(items):
        if len(items)==1: return items[0]
        middle=len(items)//2
        return f"({balanced(items[:middle])}+{balanced(items[middle:])})"
    expression = f"isnan(prev_selected_t)+{balanced(terms)}"
    with tempfile.TemporaryDirectory(prefix='frames-', dir=workspace) as frame_directory:
        yield from _extract_frames(path, requested, Path(frame_directory), cancel, stage, expression)


def _extract_frames(path, requested, workspace, cancel, stage, expression):
    from PIL import Image
    pattern = str(workspace / "frame-%05d.jpg")
    _, log = run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-xerror",
                  "-protocol_whitelist", "file,pipe", "-threads", "2", "-i", str(path.resolve()),
                  "-an", "-sn", "-dn", "-vf",
                  f"setpts=PTS-STARTPTS,select='{expression}',scale=768:768:force_original_aspect_ratio=decrease,showinfo",
                  "-fps_mode", "vfr", "-frames:v", str(len(requested)+1), "-q:v", "3", pattern], 180, cancel, stage=stage)
    timestamps = [round(float(t) * 1000) for t in re.findall(rb"\bn:\s*\d+.*?pts_time:([\d.eE+-]+)", log)]
    files = sorted(workspace.glob("frame-*.jpg"))
    if len(files) != len(timestamps):
        raise AnalysisError("sample_timestamp_mismatch")
    for timestamp, frame in zip(timestamps, files):
        if cancel.is_set():
            raise AnalysisError("analysis_cancelled")
        with Image.open(frame) as image:
            yield timestamp, image.convert("RGB")
        frame.unlink()


def check_space(path: Path, source_bytes: int, width: int = 768, height: int = 768, frame_budget: int = 1200):
    if not 0 < width <= 4096 or not 0 < height <= 4096 or not 0 < frame_budget <= 1200:
        raise AnalysisError("resource_metadata_invalid")
    scale = min(768/width,768/height,1)
    # Bound all extracted RGB pixels plus decode/model temporary-file headroom.
    required = source_bytes + int(width*scale)*int(height*scale)*3*frame_budget + 512*1024**2
    if shutil.disk_usage(path).free < required:
        raise AnalysisError("insufficient_disk")

