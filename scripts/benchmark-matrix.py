"""Run both classifiers, alone and with object evidence, using explicit model locks."""
import argparse
import json
from pathlib import Path
from video_semantic_chapters.benchmark import run_dataset
from video_semantic_chapters.contracts import Recipe, ModelSpec
parser=argparse.ArgumentParser();parser.add_argument('dataset');parser.add_argument('--siglip',required=True)
parser.add_argument('--places',required=True);parser.add_argument('--objects',required=True);parser.add_argument('--embeddings')
parser.add_argument('--output',required=True);parser.add_argument('--device',default='cpu');args=parser.parse_args()
read=lambda name:json.loads(Path(name).read_text())
models={name:ModelSpec.model_validate(read(getattr(args,name))) for name in ('siglip','places','objects')}
for name in ('siglip','places'):
    for objects in (False,True):
        selected=[models[name]]+([models['objects']] if objects else [])
        suffix='-objects' if objects else '-alone'
        run_dataset(read(args.dataset),Recipe(models=selected).model_dump(mode='json'),Path(args.output)/(name+suffix),args.device)
        if args.embeddings:
            run_dataset(read(args.dataset),Recipe(models=selected+[ModelSpec.model_validate(read(args.embeddings))]).model_dump(mode='json'),
                        Path(args.output)/(name+suffix+'-identity'),args.device)
