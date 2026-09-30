"""Exercise the actual deployment module without contacting Modal."""
import runpy
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT = Path(__file__).resolve().parents[1]


def fake_modal(captured):
    def build(path, **kwargs):
        captured['dockerfile'] = Path(path).read_text()
        captured['args'] = kwargs
        return object()
    class App:
        def __init__(self, name): pass
        def cls(self, **kwargs): return lambda cls: cls
    return SimpleNamespace(App=App, is_local=lambda: True, Image=SimpleNamespace(from_dockerfile=build, debian_slim=lambda: object()),
        Secret=SimpleNamespace(from_name=lambda name: name),
        enter=lambda: (lambda fn: fn), exit=lambda: (lambda fn: fn), method=lambda: (lambda fn: fn))


def test_remote_build_resolves_pinned_dockerfile(monkeypatch):
    captured = {}
    monkeypatch.delenv('CHAPTER_IMAGE_DIGEST', raising=False)
    monkeypatch.setitem(sys.modules, 'modal', fake_modal(captured))
    runpy.run_path(str(ROOT/'deploy/modal_app.py'))
    dockerfile = captured['dockerfile']
    assert 'FROM python@sha256:' in dockerfile
    assert '${' not in dockerfile
    assert '$DEBIAN_SNAPSHOT' not in dockerfile
    assert '$FFMPEG_VERSION' not in dockerfile
    assert 'COPY examples ./examples' in dockerfile
    assert 'RUN cp "examples/siglip2.recipe.json" /opt/chapters/recipe.json' in dockerfile
    assert not any(line.startswith('ARG ') for line in dockerfile.splitlines())


def test_changed_dependency_lock_stops_before_remote_build(tmp_path, monkeypatch):
    (tmp_path/'deploy').mkdir()
    for name in ('modal_app.py', 'modal-release.json'):
        shutil.copy2(ROOT/'deploy'/name, tmp_path/'deploy'/name)
    (tmp_path/'requirements-linux.lock').write_text('changed')
    captured = {}
    monkeypatch.delenv('CHAPTER_IMAGE_DIGEST', raising=False)
    monkeypatch.setitem(sys.modules, 'modal', fake_modal(captured))
    with pytest.raises(RuntimeError, match='dependency_lock_mismatch'):
        runpy.run_path(str(tmp_path/'deploy/modal_app.py'))
    assert not captured


def test_container_import_does_not_read_local_build_files(tmp_path, monkeypatch):
    module = tmp_path/'modal_app.py'
    shutil.copy2(ROOT/'deploy/modal_app.py', module)
    captured = {}
    fake = fake_modal(captured)
    fake.is_local = lambda: False
    monkeypatch.setitem(sys.modules, 'modal', fake)
    runpy.run_path(str(module))
    assert not captured


def test_shutdown_closes_all_models_and_is_repeatable(monkeypatch):
    fake = fake_modal({}); fake.is_local = lambda: False
    monkeypatch.setitem(sys.modules, 'modal', fake)
    worker = runpy.run_path(str(ROOT/'deploy/modal_app.py'))['ChapterWorker']()
    closed = []
    worker.models = {'a': SimpleNamespace(close=lambda: closed.append('a')),
                     'b': SimpleNamespace(close=lambda: closed.append('b'))}
    worker.shutdown(); worker.shutdown()
    assert closed == ['a', 'b']


def test_failed_warmup_closes_partial_model(monkeypatch, tmp_path):
    from video_semantic_chapters import supervisor, attestation
    fake = fake_modal({}); fake.is_local = lambda: False
    monkeypatch.setitem(sys.modules, 'modal', fake)
    monkeypatch.setattr(attestation, 'verify_release', lambda: None)
    recipe = tmp_path/'recipe.json'; recipe.write_text('{}')
    monkeypatch.setenv('CHAPTER_RECIPE_PATH', str(recipe))
    closed = []
    class Resident:
        def __init__(self, *args): pass
        def warm(self, *args): raise RuntimeError('load failed')
        def close(self): closed.append(True)
    monkeypatch.setattr(supervisor, 'InferenceProcess', Resident)
    worker = runpy.run_path(str(ROOT/'deploy/modal_app.py'))['ChapterWorker']()
    with pytest.raises(RuntimeError, match='load failed'): worker.initialize()
    assert closed == [True]
    assert worker.models == {}
