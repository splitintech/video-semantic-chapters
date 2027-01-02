"""One resident inference subprocess, forcibly stoppable during model load or inference."""
from __future__ import annotations
import multiprocessing
import os
import time
from pathlib import Path
from .contracts import AnalysisRequest, AnalysisResult, Recipe
from .media import AnalysisError


def _serve(connection, recipe_data, device):
    from .models import EvidenceAdapter
    from .engine import analyze
    recipe = Recipe.model_validate(recipe_data)
    try:
        startup = time.monotonic()
        model = EvidenceAdapter(recipe, device)
        connection.send({'ready': True, 'modelStartupSeconds': time.monotonic()-startup})
        while True:
            payload = connection.recv()
            if payload is None: return
            request = AnalysisRequest.model_validate(payload['request'])
            if request.recipe.identity != recipe.identity: raise AnalysisError('worker_recipe_mismatch')
            # Keep every frame/work file inside the parent's exact attempt workspace.
            import tempfile
            tempfile.tempdir = str(Path(payload['path']).parent)
            result = analyze(Path(payload['path']), request, model)
            connection.send({'result': result.model_dump(mode='json')})
    except EOFError:
        return
    except Exception as error:
        connection.send({'error': str(error) if isinstance(error, AnalysisError) else 'inference_failed', 'diagnostic': getattr(error, 'diagnostic', None), 'metrics': getattr(error, 'metrics', {})})
    finally:
        connection.close()


class InferenceProcess:
    def __init__(self, recipe: Recipe, device='cpu', target=_serve):
        self.identity = recipe.identity
        context = multiprocessing.get_context('spawn')
        self.connection, child = context.Pipe()
        self.process = context.Process(target=target, args=(child, recipe.model_dump(mode='json'), device), daemon=False)
        self.ready = False
        self.startup_seconds = None
        self._closed = False
        try:
            self.process.start()
        except BaseException:
            self.connection.close()
            raise
        finally:
            child.close()

    def receive(self, cancel, deadline):
        while True:
            if cancel.is_set() or time.monotonic() >= deadline:
                self.close()
                raise AnalysisError('inference_cancelled_or_timeout')
            try:
                if self.connection.poll(.1):
                    result = self.connection.recv()
                    break
            except (EOFError, OSError) as error:
                raise AnalysisError('inference_process_exited') from error
            if not self.process.is_alive():
                raise AnalysisError('inference_process_exited')
        if cancel.is_set() or time.monotonic() >= deadline:
            self.close()
            raise AnalysisError('inference_cancelled_or_timeout')
        if 'error' in result: raise AnalysisError(result['error'], result.get('diagnostic'), result.get('metrics'))
        return result

    def warm(self, cancel, deadline):
        if not self.ready:
            self.startup_seconds = self.receive(cancel, deadline).get('modelStartupSeconds')
            self.ready = True

    def analyze(self, path, request, cancel, deadline):
        self.warm(cancel, deadline)
        if cancel.is_set() or time.monotonic() >= deadline:
            self.close()
            raise AnalysisError('inference_cancelled_or_timeout')
        try:
            self.connection.send({'path': str(path), 'request': request.model_dump(mode='json')})
        except (EOFError, OSError) as error:
            raise AnalysisError('inference_process_exited') from error
        return AnalysisResult.model_validate(self.receive(cancel, deadline)['result'])

    def close(self):
        """Bound shutdown; cooperate when idle, then terminate a stuck worker."""
        import psutil
        if self._closed:
            return
        self.ready = False
        descendants = []
        try:
            if self.process.is_alive():
                try:
                    descendants = psutil.Process(self.process.pid).children(recursive=True)
                except (psutil.Error, OSError):
                    pass
                try:
                    self.connection.send(None)
                except (BrokenPipeError, EOFError, OSError):
                    pass
                self.process.join(timeout=2)
                if self.process.is_alive():
                    self.process.terminate()
                    self.process.join(timeout=1)
                if self.process.is_alive():
                    self.process.kill()
                    self.process.join(timeout=2)
            else:
                self.process.join(timeout=0)
            for child in descendants:
                try:
                    child.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            if self.process.is_alive():
                raise AnalysisError('inference_shutdown_timeout')
            self._closed = True
        finally:
            self.connection.close()
