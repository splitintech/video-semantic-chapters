from __future__ import annotations
import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from .contracts import AnalysisRequest
from .media import AnalysisError


class ControlClient:
    def __init__(self, base: str, token: str, transport=None):
        parsed = urlsplit(base)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("control_url_invalid")
        allowed = os.environ.get("CHAPTER_CONTROL_ORIGIN", "")
        if allowed and f"{parsed.scheme}://{parsed.netloc}" != allowed:
            raise ValueError("control_origin_invalid")
        self.base = base.rstrip("/")
        self.client = httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=30,
                                   follow_redirects=False, transport=transport)

    def call(self, action: str, body: dict):
        response = self.client.post(f"{self.base}/{action}", json=body)
        response.raise_for_status()
        return response.json()

    def close(self): self.client.close()


class HttpJobStore:
    def __init__(self, client): self.client = client
    def claim(self, provider): return self.client.call("claim", {"provider": provider})
    def dispatched(self, attempt, execution):
        return self.client.call("dispatched", {"attemptId": attempt["attemptId"], "execution": execution})
    def reconcile(self): return self.client.call("reconcile", {})
    def heartbeat(self, attempt): return self.client.call("heartbeat", attempt).get("renewed", False)
    def complete(self, attempt, result): return self.client.call("complete", {**attempt, "result": result.model_dump(mode="json")})
    def fail(self, attempt, code, retryable): return self.client.call("fail", {**attempt,"code":code,"retryable":retryable})
    def cleaned(self, attempt): return self.client.call("cleaned", {"attemptId": attempt["attemptId"]})


def dispatch_once(store, provider, provider_name: str, cleanup_only: bool = False, journal=None):
    if journal is not None:
        try: journal.flush(store)
        except Exception: return False
    for abandoned in store.reconcile():
        # Reconciliation returns recorded provider identity; never cancel on the wrong backend.
        if abandoned.get("provider") != provider_name: continue
        if not abandoned.get("execution") and hasattr(provider, "recover"):
            execution = provider.recover(abandoned)
            if execution:
                store.dispatched(abandoned, execution)
                abandoned["execution"] = execution
        if abandoned.get("finished", True) and abandoned.get("execution"):
            try:
                # Read provider state for reconciliation; cleanup still runs for finished
                # sandboxes because completed compute can retain a billable resource.
                if hasattr(provider, "inspect"): provider.inspect(abandoned["execution"])
                provider.cancel(abandoned["execution"])
                store.cleaned(abandoned)
            except Exception:
                continue  # Retry exact execution cleanup on the next tick.
    if cleanup_only: return False
    attempt = store.claim(provider_name)
    if not attempt: return False
    try:
        execution = provider.submit(attempt)
    except Exception:
        # Submission can succeed remotely even if the response is lost. Leave the
        # reserved attempt for lease reconciliation; do not launch another now.
        return True
    if journal is not None: journal.save(attempt, provider_name, execution)
    try:
        if journal is not None: journal.flush(store)
        else: store.dispatched(attempt, execution)
    except Exception:
        return True  # Durable journal replays this acknowledgement before another launch.
    return True


def run_attempt(envelope: dict, model_cache: dict | None = None):
    from .supervisor import InferenceProcess
    from .attestation import verify_release
    release_hash = verify_release()
    cache = model_cache if model_cache is not None else {}
    client = ControlClient(envelope["controlUrl"], envelope["leaseToken"])
    body = {"attemptId": envelope["attemptId"]}
    cancel = threading.Event()
    done = threading.Event()
    started = time.monotonic()
    def heartbeat():
        while not done.wait(20):
            try:
                if time.monotonic()-started > 1200 or not client.call("heartbeat", body).get("renewed"):
                    cancel.set(); return
            except Exception:
                cancel.set(); return
    thread = None
    metrics = {}
    try:
        execution = envelope.get("execution")
        if not execution and os.getenv("MODAL_TASK_ID"):
            import modal
            execution = {"callId": modal.current_function_call_id()}
        if execution: client.call("register", {**body, "execution": execution})
        descriptor = client.call("start", {**body, "engineHash": release_hash})
        if descriptor is None: return {"status": "already_claimed_or_finished"}
        request = AnalysisRequest.model_validate(descriptor["request"])
        if request.recipe.identity != envelope["configHash"] or envelope["engineVersion"] != "0.2.0" or envelope.get("engineHash") != release_hash:
            raise AnalysisError("worker_version_mismatch")
        thread = threading.Thread(target=heartbeat, daemon=True); thread.start()
        with tempfile.TemporaryDirectory(prefix="chapter-attempt-") as directory:
            path = Path(directory) / "input.mp4"
            from .artifacts import ScopedArtifactStore
            artifacts = ScopedArtifactStore(client,envelope["attemptId"],descriptor["bytes"],request.checksum)
            transfer_started = time.monotonic()
            try: artifacts.download(path,cancel)
            finally: metrics['transferSeconds'] = time.monotonic()-transfer_started
            key = request.recipe.identity
            if key not in cache:
                for resident in cache.values(): resident.close()
                cache.clear()
                cache[key] = InferenceProcess(request.recipe, os.getenv("CHAPTER_DEVICE", "cpu"))
            if cancel.is_set(): raise AnalysisError("lease_lost")
            resident = cache[key]
            already_warm = resident.ready
            try:
                result = resident.analyze(path, request, cancel, started + 1200)
            finally:
                metrics['modelStartupSeconds'] = 0.0 if already_warm else resident.startup_seconds
            if cancel.is_set(): raise AnalysisError("lease_lost")
            if (result.inputId, result.outputRevision, result.checksum, result.durationMs, result.configHash) != (
                request.inputId, request.outputRevision, request.checksum, request.durationMs, key
            ):
                raise AnalysisError("worker_result_mismatch")
            artifacts.write_diagnostics({**result.executionMetrics, **metrics, "analyzedFrames": result.analyzedFrames})
            acknowledgement = client.call("complete", {**body, "result": result.model_dump(mode="json")})
            # The control plane may close a stale or cancelled attempt with a null response.
            accepted = isinstance(acknowledgement, dict) and acknowledgement.get("completed") is True
            return {"status": "completed" if accepted else "completion_abstained"}
    except Exception as error:
        done.set()
        for resident in cache.values():
            try: resident.close()
            except Exception: pass  # Preserve the original processing error.
        cache.clear()
        code = str(error) if isinstance(error, AnalysisError) else "worker_failure"
        if len(code) > 100 or not code.replace("_", "").isalnum(): code = "worker_failure"
        retryable = not cancel.is_set() and (
            isinstance(error, (httpx.TransportError, httpx.HTTPStatusError))
            or code in {"worker_failure", "insufficient_disk", "inference_process_exited", "inference_cancelled_or_timeout"}
        )
        from .contracts import AttemptMetrics
        metrics.update(getattr(error, 'metrics', {}))
        metrics['elapsedSeconds'] = time.monotonic()-started
        metrics = AttemptMetrics.model_validate(metrics).model_dump(mode='json', exclude_none=True)
        try: client.call("fail", {**body, "code": code, "retryable": retryable, "metrics": metrics, **({"diagnostic": error.diagnostic} if isinstance(error, AnalysisError) and error.diagnostic else {})})
        except Exception:
            import json
            print(json.dumps({'event':'chapter_failure_report_unavailable','code':code,
                'diagnostic':getattr(error,'diagnostic',None), 'metrics':metrics}), flush=True)
        raise AnalysisError(code, getattr(error, "diagnostic", None)) from None
    finally:
        done.set()
        try:
            if cancel.is_set() or model_cache is None:
                for resident in cache.values(): resident.close()
                cache.clear()
        finally:
            if thread: thread.join(timeout=31)
            client.close()
