"""Synthetic inference qualification against an existing Modal image (billable)."""
import json
import os
from pathlib import Path
import modal

app = modal.App('video-semantic-chapters-smoke')
image = (modal.Image.from_id(os.environ['CHAPTER_MODAL_IMAGE_ID'])
         if modal.is_local() else modal.Image.debian_slim())

@app.function(image=image, cpu=4, memory=8192, timeout=240, retries=0)
def smoke():
    import subprocess
    import tempfile
    import time
    from video_semantic_chapters.attestation import verify_release
    from video_semantic_chapters.contracts import AnalysisRequest, Recipe
    from video_semantic_chapters.engine import analyze
    from video_semantic_chapters.media import checksum
    from video_semantic_chapters.models import EvidenceAdapter
    started = time.monotonic()
    engine_hash = verify_release()
    recipe = Recipe.model_validate_json(Path(os.environ['CHAPTER_RECIPE_PATH']).read_text())
    with tempfile.TemporaryDirectory(prefix='chapters-smoke-') as directory:
        video = Path(directory)/'synthetic.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                        'testsrc2=size=360x640:rate=24','-t','6','-c:v','libx264',
                        '-pix_fmt','yuv420p',str(video)],check=True,timeout=30)
        request = AnalysisRequest(inputId='synthetic-modal-smoke', outputRevision='synthetic-v1',
                                  checksum=checksum(video),durationMs=6000,recipe=recipe)
        result = analyze(video, request, EvidenceAdapter(recipe, 'cpu'))
        return {'passed': True, 'syntheticMedia': True, 'qualityQualified': False,
                'engineHash': engine_hash, 'configHash': recipe.identity,
                'wallSeconds': time.monotonic()-started, 'result': result.model_dump(mode='json')}

@app.local_entrypoint()
def main(output: str = ''):
    result = smoke.remote()
    if output:
        Path(output).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
