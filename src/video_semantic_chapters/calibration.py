"""Offline decision calibration. No model training, provider calls or publication.

Score caches are bound to the input and inference recipe. Separate property-level
held-out data is mandatory for an independent result. Missing predictions count.
"""
from __future__ import annotations
import hashlib
import json
from collections import Counter
from typing import Literal
from pydantic import Field, model_validator
from .contracts import (Contract, Sha256, Millis, Area, HIDDEN, Recipe, Observation,
                        DecisionPolicy, AreaDecision)
from .temporal import smooth_observations, winner, segment, chapter_candidates


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def evidence_recipe_hash(recipe):
    """Only inference-equivalent caches may be replayed (includes prompt/model config)."""
    value = recipe.model_dump(mode='json')
    for field in ('decision', 'score_threshold', 'margin', 'persistence_ms', 'minimum_visit_ms'):
        value.pop(field, None)
    return digest(value)


class FrameLabel(Contract):
    atMs: Millis
    areaType: Area | None = None
    reviewer: str = Field(min_length=1, max_length=100)
    reviewerType: Literal['human', 'assistant']
    status: Literal['clear', 'ambiguous', 'transition']

    @model_validator(mode='after')
    def clear_label(self):
        if self.status == 'clear' and self.areaType is None:
            raise ValueError('clear_label_missing')
        return self


class CalibrationVideo(Contract):
    id: str = Field(min_length=1, max_length=200)
    propertyId: str = Field(min_length=1, max_length=200)
    split: Literal['development', 'test']
    checksum: Sha256
    outputRevision: str = Field(min_length=1, max_length=200)
    durationMs: Millis
    evaluationAuthorized: Literal[True]
    observations: list[Observation] = Field(max_length=1200)
    labels: list[FrameLabel] = Field(max_length=1200)

    @model_validator(mode='after')
    def timeline(self):
        if not self.durationMs: raise ValueError('duration_invalid')
        for items in (self.observations, self.labels):
            times = [item.atMs for item in items]
            if times != sorted(set(times)) or any(t>=self.durationMs for t in times):
                raise ValueError('cache_timeline_invalid')
        return self


class CalibrationDataset(Contract):
    schemaVersion: Literal[1] = 1
    sourceEngineHash: Sha256
    evidenceRecipeHash: Sha256
    videos: list[CalibrationVideo] = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def unique_inputs(self):
        for field in ('id', 'checksum'):
            if len({getattr(v,field) for v in self.videos}) != len(self.videos):
                raise ValueError('duplicate_video_or_content')
        properties = {}
        for video in self.videos:
            if properties.setdefault(video.propertyId, video.split) != video.split:
                raise ValueError('property_split_leakage')
        return self

    def fingerprint(self, split):
        rows = [v.model_dump(mode='json') for v in self.videos if v.split==split]
        return digest({'sourceEngineHash':self.sourceEngineHash,'evidenceRecipeHash': self.evidenceRecipeHash,
                       'videos': sorted(rows,key=lambda r:r['id'])})


class CalibrationSettings(Contract):
    target_precision: float = Field(default=.95, gt=0, le=1)
    minimum_accepted: int = Field(default=10, ge=1, le=1000)
    minimum_properties: int = Field(default=3, ge=1, le=100)
    smoothing_windows_ms: list[int] = Field(default_factory=lambda:[0,800,1600],min_length=1,max_length=10)

    @model_validator(mode='after')
    def windows(self):
        if any(type(v) is not int or v<0 or v>3000 for v in self.smoothing_windows_ms):
            raise ValueError('smoothing_window_invalid')
        if len(set(self.smoothing_windows_ms)) != len(self.smoothing_windows_ms):
            raise ValueError('duplicate_window')
        return self


def _rows(dataset, split, policy):
    rows = []
    for video in dataset.videos:
        if video.split != split: continue
        observed = {o.atMs:o for o in smooth_observations(video.observations,video.durationMs,policy)}
        for label in video.labels:
            # Keep unclear views visible in reporting; they are not invented labels.
            rows.append((video, label, observed.get(label.atMs)))
    return rows


def frame_metrics(dataset, recipe, split):
    policy = recipe.decision or DecisionPolicy(development_hash=dataset.fingerprint('development'))
    counts = Counter(); confusion = Counter(); categories = {}; errors = []; properties = set()
    for video, label, observation in _rows(dataset, split, policy):
        properties.add(video.propertyId); counts['reviewed'] += 1
        if label.status != 'clear': counts['ambiguousOrTransition'] += 1; continue
        counts['clear'] += 1; counts['humanReviewed'] += label.reviewerType=='human'
        if observation is None: counts['missingPrediction'] += 1
        predicted = winner(observation,recipe)[0] if observation else Area.UNKNOWN
        accepted = observation is not None and predicted != Area.UNKNOWN
        correct = accepted and predicted==label.areaType
        counts['accepted'] += accepted; counts['correct'] += correct
        counts['abstained'] += not accepted
        confusion[f'{label.areaType.value}->{predicted.value}'] += 1
        area = categories.setdefault(label.areaType.value, {'samples':0,'correct':0,'abstained':0})
        area['samples'] += 1; area['correct'] += correct; area['abstained'] += not accepted
        if not correct:
            errors.append({'videoId':video.id,'atMs':label.atMs,'expected':label.areaType.value,
                           'predicted':predicted.value,'missing':observation is None})
    return {'counts':dict(counts),'properties':len(properties),
            'precision':counts['correct']/counts['accepted'] if counts['accepted'] else None,
            'sampleCoverage':counts['correct']/counts['clear'] if counts['clear'] else 0,
            'confusion':dict(confusion),'categories':categories,'errors':errors}


def calibrate(dataset: CalibrationDataset, recipe: Recipe, settings: CalibrationSettings):
    if dataset.evidenceRecipeHash != evidence_recipe_hash(recipe):
        raise ValueError('cache_recipe_mismatch')
    development = [v for v in dataset.videos if v.split=='development']
    if not development: raise ValueError('development_data_missing')
    fingerprint = dataset.fingerprint('development')
    candidates = []
    # Test labels/observations are never read by fitting or configuration selection.
    for window in settings.smoothing_windows_ms:
        policy = DecisionPolicy(development_hash=fingerprint,smoothing_ms=window,
                                max_gap_ms=max(1200, recipe.coarse_step_ms))
        rows = _rows(dataset,'development',policy)
        support = {}
        for area in Area:
            if area == Area.UNKNOWN: continue
            positives = [(v,l,o) for v,l,o in rows if l.status=='clear' and l.areaType==area]
            cases = []
            for video,label,observation in rows:
                if label.status!='clear' or observation is None or not observation.scores: continue
                ranked = sorted(observation.scores.items(),key=lambda x:x[1],reverse=True)
                if ranked[0][0] != area: continue
                score=ranked[0][1]; margin=score-(ranked[1][1] if len(ranked)>1 else 0)
                cases.append((score,margin,label.areaType==area,video.propertyId))
            # Small bounded deterministic grid. Includes actual score breakpoints.
            def grid(values):
                values=sorted(set([0.0,1.0,*values]))
                return values if len(values)<=32 else [values[round(i*(len(values)-1)/31)] for i in range(32)]
            best = None
            for threshold in grid([c[0] for c in cases]):
                for margin in grid([c[1] for c in cases]):
                    accepted=[c for c in cases if c[0]>=threshold and c[1]>=margin]
                    correct=sum(c[2] for c in accepted)
                    properties=len({c[3] for c in accepted if c[2]})
                    if (len(accepted)<settings.minimum_accepted or properties<settings.minimum_properties
                            or correct/len(accepted)<settings.target_precision): continue
                    key=(correct,correct/len(accepted),threshold,margin)
                    if best is None or key>best[0]: best=(key,threshold,margin,len(accepted),properties)
            policy.areas[area]=AreaDecision(enabled=best is not None,
                 score_threshold=best[1] if best else 1,margin=best[2] if best else 1)
            support[area.value]={'positiveSamples':len(positives),'accepted':best[3] if best else 0,
                                'supportingProperties':best[4] if best else 0,
                                'status':'development_candidate' if best else 'insufficient_or_conflicting_evidence'}
        candidate=recipe.model_copy(update={'decision':policy})
        metrics=frame_metrics(dataset,candidate,'development')
        candidates.append({'recipe':candidate.model_dump(mode='json'),'configHash':candidate.identity,
                           'metrics':metrics,'categorySupport':support})
    selected=max(candidates,key=lambda c:(c['metrics']['counts'].get('correct',0),
                        c['metrics']['precision'] or 0,-c['recipe']['decision']['smoothing_ms']))
    return {'schemaVersion':1,'developmentHash':fingerprint,
            'developmentProperties':sorted({v.propertyId for v in development}),
            'developmentChecksums':sorted({v.checksum for v in development}),
            'sourceEngineHash':dataset.sourceEngineHash,'evidenceRecipeHash':dataset.evidenceRecipeHash,'settings':settings.model_dump(),
            'selected':selected,'candidates':candidates,'automaticPublication':False,
            'qualified':False,'status':'development_only','heldOutDataUsedForSelection':False}


def evaluate_calibration(dataset, report):
    recipe=Recipe.model_validate(report['selected']['recipe'])
    if recipe.identity!=report['selected']['configHash'] or recipe.decision is None:
        raise ValueError('calibration_recipe_changed')
    if recipe.decision.development_hash!=report['developmentHash']:
        raise ValueError('calibration_provenance_mismatch')
    if dataset.sourceEngineHash!=report['sourceEngineHash']: raise ValueError('cache_engine_mismatch')
    if (dataset.evidenceRecipeHash!=report['evidenceRecipeHash'] or
            dataset.evidenceRecipeHash!=evidence_recipe_hash(recipe)):
        raise ValueError('cache_recipe_mismatch')
    test=[v for v in dataset.videos if v.split=='test']
    if any(v.propertyId in report['developmentProperties'] or v.checksum in report['developmentChecksums'] for v in test):
        raise ValueError('held_out_leakage')
    metrics=frame_metrics(dataset,recipe,'test')
    return {'schemaVersion':1,'configHash':recipe.identity,'datasetHash':dataset.fingerprint('test'),
            'status':'held_out_frame_evaluation' if test else 'pending_independent_annotations',
            'metrics':metrics,'qualified':False,'automaticPublication':False,
            'boundaryQualification':'requires_full_visit_annotations_and_existing_evaluate_command'}


def replay(dataset, recipe):
    if dataset.evidenceRecipeHash!=evidence_recipe_hash(recipe): raise ValueError('cache_recipe_mismatch')
    videos=[]
    for video in dataset.videos:
        intervals=segment(video.observations,video.durationMs,recipe)
        videos.append({'id':video.id,'missingPredictions':not video.observations,
                       'intervals':[x.model_dump(mode='json') for x in intervals],
                       'chapters':[x.model_dump(mode='json') for x in chapter_candidates(intervals,recipe)]})
    return {'schemaVersion':1,'configHash':recipe.identity,'videos':videos,
            'privateSuggestionsOnly':True,'qualified':False,
            'samplingLimitation':'Replays cached timestamps; new analysis may refine different windows.'}
