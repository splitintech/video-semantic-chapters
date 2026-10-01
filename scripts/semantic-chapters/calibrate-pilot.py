"""Replay the two authorized pilot caches; no provider, database or storage writes.
Run with the standalone package installed, or its src directory on PYTHONPATH.
"""
import argparse
import json
import os
from pathlib import Path
from video_semantic_chapters.calibration import (CalibrationDataset, CalibrationSettings,
    calibrate, evaluate_calibration, evidence_recipe_hash, replay, frame_metrics)
from video_semantic_chapters.contracts import Recipe


def run(evidence, output):
    output=Path(output)
    if output.exists(): raise ValueError('output_directory_exists')
    output.mkdir(parents=True,mode=0o700)
    runs=evidence['runs']
    if len(runs)!=2 or {r['pilot'] for r in runs}!={'listing-01','listing-02'}:
        raise ValueError('pilot_scope_mismatch')
    if len({r['engineHash'] for r in runs})!=1: raise ValueError('mixed_pilot_engines')
    recipe=Recipe.model_validate(runs[0]['recipe'])
    if any(Recipe.model_validate(r['recipe']).identity!=recipe.identity for r in runs):
        raise ValueError('mixed_pilot_recipes')
    videos=[]
    for run in runs:
        labels=[{'atMs':x['atMs'],'areaType':x['label'],'status':'clear' if x['status']=='clear' else 'ambiguous',
                 'reviewer':'assistant-visual-review-2026-10-01','reviewerType':'assistant'}
                for x in evidence['visualReview']['allSamples'] if x['pilot']==run['pilot']]
        videos.append({'id':run['pilot'],'propertyId':run['pilot']+'-property','split':'development',
                       'checksum':run['result']['checksum'],'outputRevision':run['result']['outputRevision'],
                       'durationMs':run['result']['durationMs'],'evaluationAuthorized':True,
                       'observations':[{'atMs':o['atMs'],'scores':o['scores']} for o in run['observations']],
                       'labels':labels})
    dataset=CalibrationDataset.model_validate({'sourceEngineHash':runs[0]['engineHash'],'evidenceRecipeHash':evidence_recipe_hash(recipe),'videos':videos})
    strict=calibrate(dataset,recipe,CalibrationSettings())
    # Explicit exploratory support, never a release-policy default or qualification.
    pilot=calibrate(dataset,recipe,CalibrationSettings(minimum_accepted=3,minimum_properties=1))
    selected=Recipe.model_validate(pilot['selected']['recipe'])
    held_out=evaluate_calibration(dataset,pilot)
    crosschecks=[]
    for held in dataset.videos:
        partition=dataset.model_dump(mode='json')
        for video in partition['videos']:
            video['split']='test' if video['propertyId']==held.propertyId else 'development'
        partition=CalibrationDataset.model_validate(partition)
        fitted=calibrate(partition,recipe,CalibrationSettings(minimum_accepted=3,minimum_properties=1))
        crosschecks.append({'heldProperty':held.propertyId,'evaluation':evaluate_calibration(partition,fitted)})
    payloads={'development-property-crosscheck.json':{
                  'status':'development_diagnostic_not_independent_qualification',
                  'qualified':False,'folds':crosschecks},
              'dataset.development.json' :dataset.model_dump(mode='json'),
              'strict-support-report.json':strict,'pilot-calibration-report.json':pilot,
              'candidate.recipe.json':selected.model_dump(mode='json'),
              'private-suggestions.json':replay(dataset,selected),'held-out-status.json':held_out,
              'baseline-metrics.json':frame_metrics(dataset,recipe,'development')}
    for filename,payload in payloads.items():
        path=output/filename
        with path.open('x') as f:
            os.chmod(path,0o600);json.dump(payload,f,indent=2);f.write('\n')
    return {'productionChanged':False,'automaticPublication':False,'qualified':False,
            'selectedConfigHash':selected.identity,'baseline':payloads['baseline-metrics.json'],
            'candidate':pilot['selected']['metrics'],'heldOutStatus':held_out['status'],
            'chapterCounts':{v['id']:len(v['chapters']) for v in payloads['private-suggestions.json']['videos']}}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--evidence',default='scripts/semantic-chapters/evidence/classification-diagnostic-2026-10-01.json')
    parser.add_argument('--output',required=True);args=parser.parse_args()
    print(json.dumps(run(json.loads(Path(args.evidence).read_text()),args.output),indent=2))
