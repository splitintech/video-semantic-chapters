from __future__ import annotations
import tempfile
import threading
import time
from pathlib import Path
from .contracts import AnalysisRequest, AnalysisResult, ModelAdapter, Observation
from .media import AnalysisError, checksum, probe, frames, check_space
from .measurement import ResourceMeter
from .temporal import segment, refinement_times, chapter_candidates


def analyze(path: Path, request: AnalysisRequest, model: ModelAdapter,
            cancel: threading.Event | None = None, *, observation_sink=None) -> AnalysisResult:
    started = time.monotonic()
    cancel = cancel or threading.Event()
    metrics = {}
    observed: dict[int, Observation] = {}
    limited = False
    try:
        integrity_started = time.monotonic()
        if not path.is_file() or checksum(path) != request.checksum:
            raise AnalysisError("input_checksum_mismatch")
        metrics['integritySeconds'] = time.monotonic()-integrity_started
        probe_started = time.monotonic()
        try:
            metadata = probe(path, request.durationMs, cancel)
        finally:
            metrics['probeSeconds'] = time.monotonic()-probe_started
        stream = next(s for s in metadata["streams"] if s.get("codec_type") == "video")
        recipe = request.recipe
        with tempfile.TemporaryDirectory(prefix="semantic-chapters-") as directory, ResourceMeter(directory) as meter:
            workspace = Path(directory)
            import shutil, psutil
            metrics['availableDiskBytes'] = shutil.disk_usage(workspace).free
            metrics['availableMemoryBytes'] = psutil.virtual_memory().available
            check_space(workspace, 0, stream["width"], stream["height"], recipe.max_frames)
            def sample(times, stage):
                extraction = 0
                generator = frames(path, times, workspace, cancel, stage=stage)
                try:
                    while True:
                        tick = time.monotonic()
                        try:
                            timestamp, image = next(generator)
                        except StopIteration:
                            break
                        finally:
                            extraction += time.monotonic()-tick
                        if cancel.is_set() or time.monotonic()-started > 1200:
                            raise AnalysisError("analysis_cancelled_or_timeout")
                        if timestamp in observed or timestamp >= request.durationMs:
                            continue
                        if len(observed) >= recipe.max_frames:
                            return
                        scores, embedding = model.predict(image)
                        observed[timestamp] = Observation(atMs=timestamp, scores=scores, embedding=embedding)
                        if observation_sink is not None:
                            observation_sink(observed[timestamp].model_copy(update={"embedding": []}))
                finally:
                    generator.close()
                    metrics['coarseExtractionSeconds' if stage=='coarse_frames' else 'refinementExtractionSeconds'] = extraction
            try:
                coarse = list(range(0, request.durationMs, recipe.coarse_step_ms))
                sample(coarse[:recipe.max_frames], 'coarse_frames')
                if not observed: raise AnalysisError("no_decodable_frames")
                intervals = segment(list(observed.values()), request.durationMs, recipe)
                fine, limited = refinement_times(intervals, request.durationMs, recipe, set(observed))
                sample(fine, 'refinement_frames')
                intervals = segment(list(observed.values()), request.durationMs, recipe)
            finally:
                metrics['analyzedFrames'] = len(observed)
        metrics.update(meter.report())
    except AnalysisError as error:
        if 'meter' in locals() and hasattr(meter, 'elapsed'): metrics.update(meter.report())
        metrics['analysisSeconds'] = time.monotonic()-started
        metrics['analyzedFrames'] = len(observed)
        error.metrics.update(metrics)
        raise
    metrics['analysisSeconds'] = time.monotonic()-started
    return AnalysisResult(inputId=request.inputId, outputRevision=request.outputRevision,
        checksum=request.checksum, configHash=recipe.identity, durationMs=request.durationMs,
        intervals=intervals, chapters=chapter_candidates(intervals, recipe), analyzedFrames=len(observed),
        executionMetrics=metrics, refinementLimited=limited or len(coarse)>recipe.max_frames, elapsedSeconds=time.monotonic()-started)


def webvtt(result: AnalysisResult) -> str:
    def stamp(ms):
        seconds, millis = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"
    return "WEBVTT\n\n" + "\n\n".join(
        f"{c.id}\n{stamp(c.startMs)} --> {stamp(c.endMs)}\n{c.label.replace('&', '&amp;')}" for c in result.chapters) + "\n"

