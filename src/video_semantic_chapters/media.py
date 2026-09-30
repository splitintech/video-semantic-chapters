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
    pass


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command: list[str], timeout: float, cancel: threading.Event) -> tuple[bytes, bytes]:
    # Disk-backed diagnostic streams prevent untrusted FFmpeg output filling RAM.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                   start_new_session=True)
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                if cancel.wait(0.05):
                    raise AnalysisError("analysis_cancelled")
                if time.monotonic() > deadline:
                    raise AnalysisError("decoder_timeout")
                if out.tell() + err.tell() > 8 * 1024 * 1024:
                    raise AnalysisError("decoder_output_limit")
            out.seek(0); err.seek(0)
            stdout, stderr = out.read(8*1024*1024), err.read(8*1024*1024)
            if process.returncode:
                raise AnalysisError("media_decode_failed")
            return stdout, stderr
        finally:
            if process.poll() is None:
                import signal
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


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


def frames(path: Path, requested: list[int], workspace: Path, cancel: threading.Event):
    """Select actual decoded PTS nearest at/after requested times; never invent PTS."""
    from PIL import Image
    if not requested:
        return
    # One bounded decode per pass. The select expression emits the first actual
    # frame in each requested interval, preserving VFR timing through showinfo.
    expression = "+".join(f"gte(t,{t/1000:.3f})*lt(prev_selected_t,{t/1000:.3f})" for t in requested)
    expression = f"isnan(prev_selected_t)+({expression})"
    pattern = str(workspace / "frame-%05d.jpg")
    _, log = run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-xerror",
                  "-protocol_whitelist", "file,pipe", "-threads", "2", "-i", str(path.resolve()),
                  "-an", "-sn", "-dn", "-vf",
                  f"setpts=PTS-STARTPTS,select='{expression}',scale=768:768:force_original_aspect_ratio=decrease,showinfo",
                  "-fps_mode", "vfr", "-frames:v", str(len(requested)+1), "-q:v", "3", pattern], 180, cancel)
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

