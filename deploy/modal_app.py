"""Deploy with a release-specific app name; no floating production lookups."""
import os
import hashlib
import json
import tempfile
from pathlib import Path
import modal

release = os.environ.get("CHAPTER_RELEASE", "0-2-0")
app = modal.App(f"video-semantic-chapters-{release}")
# Registry mode remains portable; remote builds use the same pinned Dockerfile.
root = Path(__file__).resolve().parents[1]
if not modal.is_local():
    # Deployment image is already attached; never rebuild from container paths.
    image = modal.Image.debian_slim()
elif os.environ.get("CHAPTER_IMAGE_DIGEST"):
    image = modal.Image.from_registry(os.environ["CHAPTER_IMAGE_DIGEST"], add_python=None)
else:
    manifest = json.loads((root / "deploy/modal-release.json").read_text())
    lock_hash = hashlib.sha256((root / "requirements-linux.lock").read_bytes()).hexdigest()
    if lock_hash != manifest["dependencyLockSha256"]:
        raise RuntimeError("dependency_lock_mismatch")
    digest = hashlib.sha256()
    for source in sorted((root / "src/video_semantic_chapters").glob("*.py")):
        digest.update(source.name.encode() + b"\0" + source.read_bytes() + b"\0")
    if digest.hexdigest() != manifest["engineHash"]:
        raise RuntimeError("worker_release_mismatch")
    build_args = {"BASE_IMAGE": manifest["baseImage"],
                  "DEBIAN_SNAPSHOT": manifest["debianSnapshot"],
                  "FFMPEG_VERSION": manifest["ffmpegVersion"],
                  "RECIPE_PATH": manifest["recipePath"],
                  "ENGINE_HASH": manifest["engineHash"]}
    # Modal cannot resolve a global ARG in FROM; render only known build inputs.
    dockerfile = (root / "Dockerfile").read_text()
    for key, value in build_args.items():
        dockerfile = dockerfile.replace("${" + key + "}", value).replace("$" + key, value)
    dockerfile = "\n".join(line for line in dockerfile.splitlines() if not line.startswith("ARG "))
    _build_dir = tempfile.TemporaryDirectory(prefix="chapters-modal-build-")
    resolved = Path(_build_dir.name) / "Dockerfile"
    resolved.write_text(dockerfile)
    image = modal.Image.from_dockerfile(resolved, context_dir=root, build_args=build_args)



@app.cls(image=image, cpu=4, memory=8192, gpu=os.environ.get("CHAPTER_GPU") or None,
         max_containers=4, min_containers=0, timeout=1200, startup_timeout=600,
         secrets=[modal.Secret.from_name("video-semantic-chapters")], retries=0)
class ChapterWorker:
    @modal.enter()
    def initialize(self):
        self.models = {}
        import threading, time
        from video_semantic_chapters.attestation import verify_release
        verify_release()
        from pathlib import Path
        from video_semantic_chapters.contracts import Recipe
        from video_semantic_chapters.supervisor import InferenceProcess
        recipe = Recipe.model_validate_json(Path(os.environ["CHAPTER_RECIPE_PATH"]).read_text())
        resident = InferenceProcess(recipe, os.getenv("CHAPTER_DEVICE", "cpu"))
        self.models[recipe.identity] = resident
        try:
            resident.warm(threading.Event(), time.monotonic()+540)
        except BaseException:
            self.shutdown()
            raise

    @modal.exit()
    def shutdown(self):
        errors = []
        for resident in list(getattr(self, 'models', {}).values()):
            try:
                resident.close()
            except Exception as error:
                errors.append(type(error).__name__)
        if errors:
            raise RuntimeError('inference_cleanup_failed: ' + ','.join(errors))
        self.models = {}
        print('chapter_worker_shutdown_complete', flush=True)

    @modal.method()
    def run(self, attempt: dict):
        from video_semantic_chapters.runtime import run_attempt
        return run_attempt({**attempt, "execution": {"callId": modal.current_function_call_id()}}, self.models)

    @modal.method()
    def health(self):
        """Authenticated operational check; startup has already loaded the model."""
        import subprocess
        from video_semantic_chapters.attestation import verify_release
        from video_semantic_chapters.contracts import Recipe
        recipe = Recipe.model_validate_json(Path(os.environ["CHAPTER_RECIPE_PATH"]).read_text())
        return {"ready": all(model.ready and model.process.is_alive() for model in self.models.values()),
                "engineHash": verify_release(), "configHash": recipe.identity,
                "models": [{"repository": m.repository, "revision": m.revision} for m in recipe.models],
                "device": os.getenv("CHAPTER_DEVICE", "cpu"),
                "ffmpeg": subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]}
