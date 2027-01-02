"""Run every evaluation row, preserving failures; no external inference APIs."""
import json
import re
import time
from pathlib import Path
from .contracts import AnalysisRequest, ModelSpec, Recipe
from .engine import analyze
from .models import EvidenceAdapter
from .evaluation import dataset_hash, frozen_thresholds
from .measurement import ResourceMeter, workload_hash


def comparison_recipes(siglip: ModelSpec, places: ModelSpec, objects: ModelSpec,
                       embeddings: ModelSpec | None = None) -> tuple[dict[str, Recipe], dict[str, Recipe]]:
    if (siglip.kind, places.kind, objects.kind) != ('siglip2', 'places365', 'grounding_dino') or (
        embeddings is not None and embeddings.kind != 'dinov2'
    ):
        raise ValueError('benchmark_model_role_invalid')
    recipes = {
        'siglip-alone': Recipe(models=[siglip]), 'siglip-objects': Recipe(models=[siglip, objects]),
        'places-alone': Recipe(models=[places]), 'places-objects': Recipe(models=[places, objects]),
    }
    revisit = {name: Recipe(models=[*recipe.models, embeddings]) for name, recipe in recipes.items()} if embeddings else {}
    return recipes, revisit


def run_matrix(dataset, output, siglip, places, objects, embeddings=None, *, device='cpu'):
    recipes, revisit = comparison_recipes(siglip, places, objects, embeddings)
    frozen = frozen_thresholds(dataset)
    if any(recipe.identity not in frozen for recipe in [*recipes.values(), *revisit.values()]):
        raise ValueError('benchmark_thresholds_not_frozen')
    directory = Path(output)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / 'matrix-report.json'
    if manifest.exists():
        raise ValueError('benchmark_output_exists')
    comparison = {name: run_dataset(dataset, recipe, directory / name, device, held_out_only=True)
                  for name, recipe in recipes.items()}
    revisit_runs = {name: run_dataset(dataset, recipe, directory / 'revisit' / name, device, held_out_only=True)
                    for name, recipe in revisit.items()}
    workloads = {report['heldOutWorkloadHash'] for report in [*comparison.values(), *revisit_runs.values()]}
    if len(workloads) != 1:
        raise ValueError('benchmark_workload_mismatch')
    report = {'datasetHash': dataset_hash(dataset), 'workloadHash': workloads.pop(),
              'classifierComparison': {name: result['configHash'] for name, result in comparison.items()},
              'separateRevisitRuns': {name: result['configHash'] for name, result in revisit_runs.items()}}
    with manifest.open('x') as stream:
        json.dump(report, stream, indent=2)
    return report


def run_dataset(dataset, recipe, output, device='cpu', *, held_out_only=False):
    recipe = Recipe.model_validate(recipe)
    frozen = frozen_thresholds(dataset)
    fingerprint = dataset_hash(dataset)
    if dataset.get('datasetHash') and dataset['datasetHash'] != fingerprint:
        raise ValueError('dataset_changed_after_freeze')
    rows = dataset['videos']
    held_out = [row for row in rows if row['split'] == 'test']
    if held_out and recipe.identity not in frozen:
        raise ValueError('benchmark_thresholds_not_frozen')
    if held_out_only and not held_out:
        raise ValueError('benchmark_holdout_empty')
    requests = []
    names, checksums, property_splits = set(), set(), {}
    for row in rows:
        if row.get('evaluationAuthorized') is not True:
            raise ValueError('evaluation_permission_missing')
        name = row['id']
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', name) or name == 'execution-report':
            raise ValueError('dataset_id_invalid')
        if name in names or row['checksum'] in checksums:
            raise ValueError('dataset_empty_or_duplicate')
        names.add(name)
        checksums.add(row['checksum'])
        split = row['split']
        if split not in {'train', 'development', 'test'}:
            raise ValueError('dataset_split_invalid')
        if property_splits.setdefault(row['propertyId'], split) != split:
            raise ValueError('dataset_leakage')
        if not held_out_only or split == 'test':
            request = AnalysisRequest(inputId=name, outputRevision=row['outputRevision'],
                checksum=row['checksum'], durationMs=row['durationMs'], recipe=recipe)
            requests.append((row, request))
    if not requests:
        raise ValueError('dataset_empty_or_duplicate')
    directory = Path(output)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError('benchmark_output_exists')
    started = time.monotonic()
    model = None
    startup_error = None
    try:
        model = EvidenceAdapter(recipe, device)
    except Exception as error:
        startup_error = type(error).__name__
    cold = time.monotonic() - started
    records = []
    for row, request in requests:
        name = request.inputId
        if startup_error:
            records.append({'id': name, 'state': 'failed', 'errorType': startup_error, 'stage': 'model_startup'})
            continue
        target = directory / f'{name}.json'
        tick = time.monotonic()
        try:
            with ResourceMeter(directory) as meter:
                result = analyze(Path(row['path']), request, model)
            with target.open('x') as stream:
                stream.write(result.model_dump_json(indent=2)+'\n')
            records.append({'id':name, 'state':'completed', 'elapsedSeconds':time.monotonic()-tick, 'resources':meter.report(), 'analyzedFrames':result.analyzedFrames})
        except Exception as error:
            # No customer paths or decoder output in portable benchmark metadata.
            records.append({'id':name, 'state':'failed', 'errorType':type(error).__name__,
                            'elapsedSeconds':time.monotonic()-tick})
    report = {'configHash':recipe.identity, 'datasetHash': fingerprint,
              'heldOutWorkloadHash': workload_hash([dict(row, inputId=row['id']) for row in held_out]) if held_out else None,
              'device':device, 'coldLoadSeconds':cold,
              'videos':records, 'billingReconciled':False, 'qualityQualified':False}
    with (directory / 'execution-report.json').open('x') as stream:
        json.dump(report, stream, indent=2)
    return report
