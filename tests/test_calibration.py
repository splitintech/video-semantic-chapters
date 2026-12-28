import copy
import json
import subprocess
import sys
from pathlib import Path
import pytest
from video_semantic_chapters.contracts import Recipe, DecisionPolicy, AreaDecision, Area, Observation
from video_semantic_chapters.calibration import (CalibrationDataset, CalibrationSettings, calibrate,
    evaluate_calibration, evidence_recipe_hash, frame_metrics, replay)
from video_semantic_chapters.temporal import smooth_observations, segment, chapter_candidates


def policy(window=0):
    return DecisionPolicy(development_hash='a'*64,smoothing_ms=window,
                          areas={Area.KITCHEN:AreaDecision(enabled=True,score_threshold=.01,margin=.001)})


def dataset():
    return {'sourceEngineHash':'c'*64,'evidenceRecipeHash':evidence_recipe_hash(Recipe()),'videos':[
        {'id':'dev','propertyId':'property1','split':'development','checksum':'a'*64,
         'outputRevision':'r','durationMs':6000,'evaluationAuthorized':True,
         'observations':[{'atMs':t,'scores':{'kitchen':.05,'bedroom':.001}} for t in range(0,6000,1000)],
         'labels':[{'atMs':t,'areaType':'kitchen','reviewer':'reviewer1','reviewerType':'human','status':'clear'} for t in range(0,6000,1000)]}]}


def fitted(data=None):
    return calibrate(CalibrationDataset.model_validate(data or dataset()),Recipe(),
                     CalibrationSettings(minimum_accepted=3,minimum_properties=1))


def test_legacy_hash_remains_unchanged_and_policy_changes_identity():
    r=Recipe()
    import hashlib
    legacy=r.model_dump(mode='json');legacy.pop('decision')
    assert r.identity==hashlib.sha256(json.dumps(legacy,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    assert r.model_copy(update={'decision':policy()}).identity!=r.identity


def test_low_useful_scores_recover_without_training_or_publication():
    report=fitted();selected=Recipe.model_validate(report['selected']['recipe'])
    assert selected.decision.areas[Area.KITCHEN].enabled
    assert report['selected']['metrics']['precision']==1
    assert not report['qualified'] and not report['automaticPublication']
    assert len(replay(CalibrationDataset.model_validate(dataset()),selected)['videos'][0]['chapters'])==1


def test_insufficient_property_support_abstains():
    report=calibrate(CalibrationDataset.model_validate(dataset()),Recipe(),CalibrationSettings())
    assert not any(r['enabled'] for r in report['selected']['recipe']['decision']['areas'].values())


def test_strong_wrong_label_cannot_be_accepted_by_relaxing_threshold():
    data=dataset();data['videos'][0]['labels'][0]['areaType']='entry'
    report=fitted(data)
    assert not report['selected']['recipe']['decision']['areas']['kitchen']['enabled']


def test_tuning_never_reads_held_out_labels():
    a=dataset();test=copy.deepcopy(a['videos'][0]);test.update(id='test',propertyId='p2',checksum='b'*64,split='test')
    a['videos'].append(test);one=fitted(a)
    for label in a['videos'][1]['labels']:label['areaType']='bedroom'
    two=fitted(a)
    assert one==two
    held=evaluate_calibration(CalibrationDataset.model_validate(a),one)
    assert held['metrics']['precision']==0 and not held['qualified']


def test_held_out_missing_predictions_reduce_coverage():
    a=dataset();test=copy.deepcopy(a['videos'][0]);test.update(id='test',propertyId='p2',checksum='b'*64,split='test',observations=[])
    a['videos'].append(test)
    held=evaluate_calibration(CalibrationDataset.model_validate(a),fitted())
    assert held['metrics']['counts']['missingPrediction']==6
    assert held['metrics']['sampleCoverage']==0


def test_empty_test_set_is_pending_not_passed():
    report=evaluate_calibration(CalibrationDataset.model_validate(dataset()),fitted())
    assert report['status']=='pending_independent_annotations' and not report['qualified']


@pytest.mark.parametrize('field,value',[('propertyId','property1'),('checksum','a'*64)])
def test_external_holdout_cannot_reuse_training_property_or_input(field,value):
    a=dataset();a['videos'][0].update(id='test',split='test',propertyId='p2',checksum='b'*64)
    a['videos'][0][field]=value
    with pytest.raises(ValueError,match='held_out_leakage'):
        evaluate_calibration(CalibrationDataset.model_validate(a),fitted())


def test_recipe_and_annotation_provenance():
    data=CalibrationDataset.model_validate(dataset());r=Recipe(coarse_step_ms=500)
    with pytest.raises(ValueError,match='cache_recipe_mismatch'):calibrate(data,r,CalibrationSettings())
    report=fitted();report['selected']['recipe']['decision']['smoothing_ms']=123
    with pytest.raises(ValueError,match='calibration_recipe_changed'):evaluate_calibration(data,report)


@pytest.mark.parametrize('mutation', ['nan','duplicate','beyond','permission','split'])
def test_invalid_cache_is_rejected(mutation):
    a=dataset();v=a['videos'][0]
    if mutation=='nan':v['observations'][0]['scores']['kitchen']=float('nan')
    if mutation=='duplicate':v['observations'].append(v['observations'][0])
    if mutation=='beyond':v['labels'][-1]['atMs']=6000
    if mutation=='permission':v['evaluationAuthorized']=False
    if mutation=='split':
        other=copy.deepcopy(v);other.update(id='test',checksum='b'*64,split='test');a['videos'].append(other)
    with pytest.raises(ValueError):CalibrationDataset.model_validate(a)


def test_smoothing_repairs_a_brief_known_label_outlier():
    observations=[Observation(atMs=t,scores={Area.KITCHEN:.2 if t!=2400 else .08,
                        Area.BEDROOM:.01 if t!=2400 else .12}) for t in range(0,6000,200)]
    recipe=Recipe(decision=policy(1600))
    chapters=chapter_candidates(segment(observations,6000,recipe),recipe)
    assert len(chapters)==1 and chapters[0].startMs==0 and chapters[0].endMs==6000


def test_explicit_unknown_is_not_smoothed_over():
    observations=[Observation(atMs=t,scores={Area.KITCHEN:.2} if t!=3000 else {Area.UNKNOWN:1}) for t in range(0,7000,200)]
    r=Recipe(decision=policy(1600));intervals=segment(observations,7000,r)
    assert any(i.areaType==Area.UNKNOWN and i.startMs==3000 for i in intervals)
    assert all(not(c.startMs<3000<c.endMs) for c in chapter_candidates(intervals,r))


def test_missing_frames_and_final_gap_do_not_extend_room():
    r=Recipe(decision=policy(1600))
    observations=[Observation(atMs=t,scores={Area.KITCHEN:.2}) for t in [0,1000,2000,6000]]
    intervals=segment(observations,10000,r)
    assert any(i.areaType==Area.UNKNOWN and i.startMs==3200 for i in intervals)
    assert intervals[-1].areaType==Area.UNKNOWN


def test_dense_frames_do_not_outvote_elapsed_time():
    observations=[Observation(atMs=0,scores={Area.KITCHEN:.2,Area.BEDROOM:.01})]
    observations += [Observation(atMs=t,scores={Area.KITCHEN:.01,Area.BEDROOM:.2}) for t in range(1000,1100,10)]
    observations.append(Observation(atMs=1100,scores={Area.KITCHEN:.2,Area.BEDROOM:.01}))
    result=smooth_observations(observations,2000,policy(1600))
    assert max(result[1].scores,key=result[1].scores.get)==Area.KITCHEN


def test_ambiguous_samples_remain_visible_and_do_not_become_ground_truth():
    a=dataset();a['videos'][0]['labels'][0].update(status='ambiguous',areaType=None)
    report=fitted(a)
    assert report['selected']['metrics']['counts']['ambiguousOrTransition']==1
    assert report['selected']['metrics']['counts']['clear']==5


def test_cli_fit_and_evaluate_refuses_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH",str(Path(__file__).resolve().parents[1]/"src"))
    d=tmp_path/'data.json';r=tmp_path/'recipe.json';o=tmp_path/'fit.json'
    d.write_text(json.dumps(dataset()));r.write_text(Recipe().model_dump_json())
    command=[sys.executable,'-m','video_semantic_chapters.cli','calibrate',str(d),'--recipe',str(r),'--output',str(o),'--minimum-properties','1','--minimum-accepted','3']
    subprocess.run(command,check=True,capture_output=True)
    assert json.loads(o.read_text())['qualified'] is False
    assert subprocess.run(command,capture_output=True).returncode!=0


def test_decision_gap_must_cover_coarse_sampling():
    with pytest.raises(ValueError,match='decision_gap_shorter'):
        Recipe(coarse_step_ms=2000,decision=policy())


def test_held_out_cache_requires_same_source_engine():
    a=dataset();a['sourceEngineHash']='d'*64
    with pytest.raises(ValueError,match='cache_engine_mismatch'):
        evaluate_calibration(CalibrationDataset.model_validate(a),fitted())
