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
