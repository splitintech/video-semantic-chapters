import json

import pytest

from video_semantic_chapters import benchmark
from video_semantic_chapters.contracts import AnalysisResult, ModelSpec, Recipe
from video_semantic_chapters.evaluation import evaluate, freeze_dataset


def annotation(area, start, end, **fields):
    return dict(areaType=area, startMs=start, endMs=end, reviewer='fixture-primary', **fields)


def row(index, annotations, split='test', duration=10_000):
    return {'id': f'fixture-{index}', 'propertyId': f'fixture-property-{index}', 'split': split,
            'evaluationAuthorized': True, 'checksum': f'{index:064x}', 'outputRevision': 'fixture-v1',
            'durationMs': duration, 'areas': annotations, 'path': 'unused-fixture.mp4'}


def prediction(video, config, indexes, identities=None):
    chapters = []
    for index in indexes:
        visit = video['areas'][index]
        identity = identities[index] if identities else None
        chapters.append(dict(id=f'chapter-{index}', areaType=visit['areaType'], areaInstanceId=identity,
            label=visit['areaType'], startMs=visit['startMs'], endMs=visit['endMs'], evidenceScore=.9))
    return AnalysisResult(inputId=video['id'], outputRevision=video['outputRevision'], checksum=video['checksum'],
        durationMs=video['durationMs'], configHash=config, elapsedSeconds=0, analyzedFrames=0, chapters=chapters,
        intervals=[dict(id='fixture', areaType='unknown', startMs=0, endMs=video['durationMs'], evidenceScore=0)])


def test_every_ambiguous_annotation_and_twenty_percent_of_all_annotations_need_review():
    reviewed_visit = annotation('kitchen', 0, 4000, secondReviewer='fixture-independent')
    ordinary = [annotation('unknown', t, t + 1000) for t in range(5000, 9000, 1000)]
    ambiguous = annotation('hallway', 9000, 10000, boundaryRangeMs=[8800, 9000])
    data = {'videos': [row(1, [reviewed_visit, *ordinary, ambiguous])]}
    report = evaluate(data, {}, {})
    assert report['totals']['eligible'] == 1
    assert report['totals']['annotations'] == 6
    assert report['totals']['ambiguousUnreviewed'] == 1
    assert not report['gates']['secondReview']
    ambiguous['secondReviewer'] = 'fixture-primary '
    assert not evaluate(data, {}, {})['gates']['secondReview']
    ambiguous['secondReviewer'] = 'fixture-independent'
    assert evaluate(data, {}, {})['gates']['secondReview']
    del reviewed_visit['secondReviewer']
    assert not evaluate(data, {}, {})['gates']['secondReview']


def test_frozen_thresholds_and_per_category_coverage_are_independent_gates():
    config = Recipe().identity
    thresholds = {'kitchen': .8, 'bedroom': .8}
    visits = [annotation('kitchen' if visit < 6 else 'bedroom', visit * 4000, (visit + 1) * 4000,
                         secondReviewer='fixture-independent') for visit in range(8)]
    videos = [row(index, visits, duration=32_000) for index in range(30)]
    results = {video['id']: prediction(video, config, range(7)) for video in videos}
    dataset = freeze_dataset({'videos': videos}, {config: thresholds})
    report = evaluate(dataset, results, thresholds)
    assert report['gates']['coverage'] and report['gates']['thresholdsFrozen']
    assert report['categories']['bedroom']['published'] == 30
    assert report['categories']['bedroom']['coverage'] == .5
    assert report['qualifiedCategories'] == ['kitchen'] and not report['qualified']

    results = {video['id']: prediction(video, config, range(8)) for video in videos}
    assert evaluate(dataset, results, thresholds)['qualified']
    assert not evaluate(freeze_dataset({'videos': videos}), results, thresholds)['qualified']
    with pytest.raises(ValueError, match='thresholds_changed_after_freeze'):
        evaluate(dataset, results, {'kitchen': .85, 'bedroom': .8})
    with pytest.raises(ValueError, match='dataset_changed_after_freeze'):
        evaluate({**dataset, 'qualificationThresholds': {config: {'kitchen': .85}}}, results, thresholds)


def test_matrix_binds_four_base_recipes_and_optional_revisit_to_the_same_holdout(tmp_path, monkeypatch):
    specs = [ModelSpec(kind=kind, repository='fixture', revision='a' * 40, files={'fixture.json': 'b' * 64})
             for kind in ('siglip2', 'places365', 'grounding_dino', 'dinov2')]
    baseline, revisit = benchmark.comparison_recipes(*specs)
    video = row(1, [])
    thresholds = {'kitchen': .8}
    policies = {recipe.identity: thresholds for recipe in [*baseline.values(), *revisit.values()]}
    dataset = freeze_dataset({'videos': [video, row(2, [], split='development')]}, policies)

    def unavailable_model(recipe, device):
        raise ValueError('synthetic model-load failure')

    monkeypatch.setattr(benchmark, 'EvidenceAdapter', unavailable_model)
    result = benchmark.run_matrix(dataset, tmp_path, *specs)
    assert len(result['classifierComparison']) == len(result['separateRevisitRuns']) == 4
    assert set(result['classifierComparison'].values()).isdisjoint(result['separateRevisitRuns'].values())
    executions = list(tmp_path.rglob('execution-report.json'))
    assert len(executions) == 8
    for path in executions:
        execution = json.loads(path.read_text())
        assert execution['heldOutWorkloadHash'] == result['workloadHash']
        assert execution['videos'] == [{'id': video['id'], 'state': 'failed', 'errorType': 'ValueError', 'stage': 'model_startup'}]
        assert evaluate(dataset, {}, thresholds, execution)['totals']['failedVideos'] == 1
        with pytest.raises(ValueError, match='prediction_workload_mismatch'):
            evaluate(dataset, {}, thresholds, dict(execution, heldOutWorkloadHash='other'))
    with pytest.raises(ValueError, match='benchmark_thresholds_not_frozen'):
        benchmark.run_matrix({'videos': [video]}, tmp_path / 'unfrozen', *specs)


def test_revisit_measures_matched_pairs_false_merges_and_abstentions_separately():
    config = Recipe().identity
    visits = [annotation('kitchen', index * 4000, (index + 1) * 4000, physicalRoomId=room)
              for index, room in enumerate(['a', 'a', 'b', 'b'])]
    video = row(1, visits, duration=16_000)
    dataset = {'videos': [video]}
    results = {video['id']: prediction(video, config, range(3), identities=['a', 'a', 'a', None])}
    report = evaluate(dataset, results, {'kitchen': .8}, revisit=True)
    assert report['revisitEvidence'] == dict(annotated=6, annotatedSame=2, abstained=3,
        trueSame=1, falseSame=2, trueDifferent=0, falseDifferent=0,
        sameRoomPrecision=1/3, sameRoomRecall=.5, pairCoverage=.5)
    assert 'revisitEvidence' not in evaluate(dataset, results, {'kitchen': .8})
