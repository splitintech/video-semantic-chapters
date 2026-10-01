import importlib.util
from pathlib import Path
import pytest
from video_semantic_chapters.contracts import Recipe

spec=importlib.util.spec_from_file_location('calibrate_pilot',Path(__file__).with_name('calibrate-pilot.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def fixture():
    recipe=Recipe().model_dump(mode='json')
    return {'runs':[{'pilot':f'listing-{i:02}','engineHash':'c'*64,'recipe':recipe,
        'result':{'checksum':str(i)*64,'outputRevision':f'r{i}','durationMs':6000},
        'observations':[{'atMs':t,'scores':{'kitchen':.05,'bedroom':.001}} for t in range(0,6000,1000)]} for i in (1,2)],
        'visualReview':{'allSamples':[{'pilot':f'listing-{i:02}','atMs':t,'label':'kitchen','status':'clear'} for i in (1,2) for t in range(0,6000,1000)]}}


def test_pilot_run_does_not_qualify_or_publish(tmp_path):
    result=module.run(fixture(),tmp_path/'out')
    assert not result['qualified'] and not result['automaticPublication'] and not result['productionChanged']
    assert result['heldOutStatus']=='pending_independent_annotations'
    assert result['candidate']['counts']['humanReviewed']==0
    assert result['chapterCounts']=={'listing-01':1,'listing-02':1}
    with pytest.raises(ValueError,match='output_directory_exists'):module.run(fixture(),tmp_path/'out')


def test_extra_listing_or_mixed_engines_are_rejected(tmp_path):
    evidence=fixture();evidence['runs'][1]['pilot']='listing-03'
    with pytest.raises(ValueError,match='scope'):module.run(evidence,tmp_path/'one')
    evidence=fixture();evidence['runs'][1]['engineHash']='d'*64
    with pytest.raises(ValueError,match='mixed_pilot_engines'):module.run(evidence,tmp_path/'two')
