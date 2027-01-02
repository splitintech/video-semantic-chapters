import threading
import time
from video_semantic_chapters.supervisor import InferenceProcess
from video_semantic_chapters.contracts import Recipe
from video_semantic_chapters.media import AnalysisError
import pytest


def blocked_loader(connection, recipe, device):
    time.sleep(60)


def test_blocked_model_loading_is_killed_on_lease_loss():
    resident=InferenceProcess(Recipe(),target=blocked_loader)
    cancel=threading.Event();cancel.set()
    with pytest.raises(AnalysisError,match='cancelled_or_timeout'):
        resident.warm(cancel,time.monotonic()+10)
    assert not resident.process.is_alive()


def test_blocked_inference_startup_has_hard_deadline():
    resident=InferenceProcess(Recipe(),target=blocked_loader)
    with pytest.raises(AnalysisError,match='cancelled_or_timeout'):
        resident.warm(threading.Event(),time.monotonic()+.2)
    assert not resident.process.is_alive()


def idle_worker(connection, recipe, device):
    connection.send({'ready': True})
    if connection.recv() is None:
        connection.close()


def test_idle_shutdown_is_graceful_and_repeatable():
    resident = InferenceProcess(Recipe(), target=idle_worker)
    resident.warm(threading.Event(), time.monotonic()+10)
    resident.close(); resident.close()
    assert resident.process.exitcode == 0
    assert not resident.ready


def test_blocked_worker_shutdown_is_bounded_and_repeatable():
    resident = InferenceProcess(Recipe(), target=blocked_loader)
    started = time.monotonic()
    resident.close(); resident.close()
    assert time.monotonic()-started < 6
    assert not resident.process.is_alive()


def uncooperative_worker(connection, recipe, device):
    import signal
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    connection.send({'ready': True})
    time.sleep(60)


def test_worker_ignoring_termination_is_force_killed():
    resident = InferenceProcess(Recipe(), target=uncooperative_worker)
    resident.warm(threading.Event(), time.monotonic()+10)
    started = time.monotonic()
    resident.close()
    assert time.monotonic()-started < 6
    assert not resident.process.is_alive()
    assert resident.process.exitcode != 0


def diagnostic_child(connection,recipe,device):
    connection.send({'ready':True})
    connection.recv()
    connection.send({'error':'media_decode_failed','diagnostic':{'version':1,'stage':'refinement_frames'},'metrics':{'analyzedFrames':92}})
    connection.close()


def test_structured_failure_survives_child_boundary():
    import threading,time
    from pathlib import Path
    from video_semantic_chapters.supervisor import InferenceProcess
    from video_semantic_chapters.contracts import Recipe,AnalysisRequest
    from video_semantic_chapters.media import AnalysisError
    import pytest
    recipe=Recipe();worker=InferenceProcess(recipe,target=diagnostic_child)
    try:
        with pytest.raises(AnalysisError) as caught:
            worker.analyze(Path('unused'),AnalysisRequest(inputId='x',outputRevision='y',checksum='a'*64,durationMs=1000,recipe=recipe),threading.Event(),time.monotonic()+10)
        assert caught.value.diagnostic['stage']=='refinement_frames'
        assert caught.value.metrics['analyzedFrames']==92
    finally: worker.close()


def exiting_worker(connection, recipe, device):
    connection.send({'ready': True, 'modelStartupSeconds': 0.1})
    connection.recv()
    connection.close()


def test_worker_loss_after_warmup_is_classified_when_pipe_is_readable():
    from pathlib import Path
    from video_semantic_chapters.contracts import AnalysisRequest

    recipe = Recipe()
    resident = InferenceProcess(recipe, target=exiting_worker)
    request = AnalysisRequest(inputId='input', outputRevision='revision', checksum='a'*64, durationMs=1000, recipe=recipe)
    try:
        with pytest.raises(AnalysisError, match='inference_process_exited'):
            resident.analyze(Path('unused'), request, threading.Event(), time.monotonic()+10)
    finally:
        resident.close()
