"""Run every evaluation row, preserving failures; no external inference APIs."""
import json
import time
from pathlib import Path
from .contracts import AnalysisRequest, Recipe
from .engine import analyze
from .models import EvidenceAdapter
from .measurement import ResourceMeter


def run_dataset(dataset, recipe, output, device='cpu'):
    recipe = Recipe.model_validate(recipe)
    directory = Path(output)
    directory.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    model = EvidenceAdapter(recipe, device)
    cold = time.monotonic()-started
    records = []
    for row in dataset['videos']:
        if row.get('evaluationAuthorized') is not True:
            raise ValueError('evaluation_permission_missing')
        # Dataset is operator-supplied local input, never an inference request URL.
        name = row['id']
        if not name or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in name):
            raise ValueError('dataset_id_invalid')
        request = AnalysisRequest(inputId=name, outputRevision=row['outputRevision'],
            checksum=row['checksum'], durationMs=row['durationMs'], recipe=recipe)
        target = directory/f'{name}.json'
        if target.exists(): raise ValueError('benchmark_output_exists')
        tick = time.monotonic()
        try:
            with ResourceMeter(directory) as meter:
                result = analyze(Path(row['path']), request, model)
            target.write_text(result.model_dump_json(indent=2)+'\n')
            records.append({'id':name, 'state':'completed', 'elapsedSeconds':time.monotonic()-tick, 'resources':meter.report(), 'analyzedFrames':result.analyzedFrames})
        except Exception as error:
            # No customer paths or decoder output in portable benchmark metadata.
            records.append({'id':name, 'state':'failed', 'errorType':type(error).__name__,
                            'elapsedSeconds':time.monotonic()-tick})
    report = {'configHash':recipe.identity, 'device':device, 'coldLoadSeconds':cold,
              'videos':records, 'billingReconciled':False, 'qualityQualified':False}
    (directory/'execution-report.json').write_text(json.dumps(report, indent=2)+'\n')
    return report
