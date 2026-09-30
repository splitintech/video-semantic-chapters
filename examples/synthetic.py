"""Create project-owned sample media and a request for the pinned SigLIP2 recipe."""
import json
import subprocess
from pathlib import Path
from video_semantic_chapters.contracts import AnalysisRequest,Recipe
from video_semantic_chapters.media import checksum
root=Path('artifacts');root.mkdir(exist_ok=True)
video=root/'synthetic.mp4'
subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=360x640:rate=24',
 '-t','6','-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True)
recipe=Recipe.model_validate_json(Path('examples/siglip2.recipe.json').read_text())
request=AnalysisRequest(inputId='synthetic',outputRevision='synthetic-v1',checksum=checksum(video),durationMs=6000,recipe=recipe)
(root/'synthetic-request.json').write_text(request.model_dump_json(indent=2)+'\n')
print('Analyze with: video-semantic-chapters analyze artifacts/synthetic.mp4 --request artifacts/synthetic-request.json --output artifacts/synthetic-result.json')
