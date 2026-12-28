"""Operator-only local-file diagnostic; reserve provider compute before cloud use.

No URLs or provider credentials are accepted. The caller must obtain the exact
processed file through its trusted application boundary. Output contains no images.
"""
import argparse,json,threading,tempfile,time
from pathlib import Path
from video_semantic_chapters.media import AnalysisError,checksum,probe,frames,run,decoder_version
from video_semantic_chapters.contracts import Recipe

parser=argparse.ArgumentParser()
parser.add_argument('input',type=Path);parser.add_argument('--checksum',required=True)
parser.add_argument('--duration-ms',type=int,required=True);parser.add_argument('--recipe',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
if checksum(args.input)!=args.checksum: raise SystemExit('input_checksum_mismatch')
if not 0<args.duration_ms<=300000: raise SystemExit('duration_invalid')
cancel=threading.Event();records=[]
def measure(stage,operation):
    start=time.monotonic()
    try:
        value=operation();records.append({'stage':stage,'ok':True,'elapsedSeconds':time.monotonic()-start,'value':value})
        return True
    except AnalysisError as error:
        records.append({'stage':stage,'ok':False,'elapsedSeconds':time.monotonic()-start,'code':str(error),'diagnostic':error.diagnostic})
        return False
with tempfile.TemporaryDirectory(prefix='decoder-diagnostic-') as directory:
    root=Path(directory)
    measure('probe',lambda: bool(probe(args.input,args.duration_ms,cancel)))
    measure('null_decode',lambda: bool(run(['ffmpeg','-v','error','-xerror','-threads','2','-i',str(args.input.resolve()),'-an','-f','null','-'],180,cancel)))
    coarse=list(range(0,args.duration_ms,1000))
    fine=[t for t in range(0,args.duration_ms,200) if t%1000][:1200-len(coarse)]
    def extract(times,stage):
        values=[stamp for stamp,_ in frames(args.input,times,root,cancel,stage)]
        return {'count':len(values),'firstMs':values[0] if values else None,'lastMs':values[-1] if values else None}
    measure('coarse_frames',lambda:extract(coarse,'coarse_frames'))
    from video_semantic_chapters.models import EvidenceAdapter
    from PIL import Image
    start=time.monotonic();model=EvidenceAdapter(Recipe.model_validate_json(args.recipe.read_text()),'cpu')
    model.predict(Image.new('RGB',(224,224)))
    records.append({'stage':'model_startup','ok':True,'elapsedSeconds':time.monotonic()-start})
    measure('coarse_model_resident',lambda:extract(coarse,'coarse_frames'))
    measure('refinement_model_resident',lambda:extract(fine,'refinement_frames'))
args.output.write_text(json.dumps({'ffmpeg':decoder_version('ffmpeg'),'stages':records},indent=2)+'\n')
if any(not record['ok'] for record in records):raise SystemExit(1)
