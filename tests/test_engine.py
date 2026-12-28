import hashlib
import threading
from pathlib import Path
import pytest
from video_semantic_chapters.contracts import AnalysisRequest, AnalysisResult, Area, Observation, Recipe
from video_semantic_chapters.temporal import segment, chapter_candidates, refinement_times
from video_semantic_chapters.engine import analyze, webvtt
from video_semantic_chapters.evaluation import evaluate, select_recipe
from video_semantic_chapters.media import run, checksum


def obs(time, area, score=.95): return Observation(atMs=time, scores={area:score})


def test_transitions_backdate_after_persistence_and_do_not_require_embedding():
    recipe=Recipe()
    intervals=segment([obs(t,Area.KITCHEN if t<5000 else Area.BEDROOM) for t in range(0,10000,1000)],10000,recipe)
    assert [(s.areaType,s.startMs,s.endMs) for s in intervals]==[(Area.KITCHEN,0,5000),(Area.BEDROOM,5000,10000)]


def test_glimpses_do_not_create_rooms_but_unknown_does_not_inherit_label():
    recipe=Recipe()
    intervals=segment([obs(0,Area.KITCHEN),obs(1000,Area.KITCHEN),obs(2000,Area.KITCHEN),
        obs(3000,Area.BEDROOM),obs(4000,Area.KITCHEN),obs(5000,Area.UNKNOWN)],7000,recipe)
    assert intervals[0].areaType == Area.KITCHEN
    assert all(s.areaType == Area.UNKNOWN for s in intervals[1:])
    assert intervals[1].suggestedArea == Area.BEDROOM
    assert chapter_candidates(intervals,recipe)[0].endMs==3000


def test_budget_deduplicates_overlapping_windows():
    recipe=Recipe(max_frames=12)
    intervals=segment([obs(t,Area.KITCHEN if t<3000 else Area.BEDROOM) for t in range(0,7000,1000)],7000,recipe)
    existing=set(range(0,7000,1000))
    times,limited=refinement_times(intervals,7000,recipe,existing)
    assert len(times)<=5 and limited and len(set(times))==len(times) and not set(times)&existing


def test_small_refinement_samples_cannot_artificially_satisfy_persistence():
    intervals=segment([obs(0,Area.KITCHEN),obs(200,Area.KITCHEN),obs(400,Area.KITCHEN)],1000,Recipe())
    assert intervals[0].areaType==Area.UNKNOWN


def test_contract_rejects_overlapping_or_out_of_range_results():
    with pytest.raises(ValueError):
        AnalysisResult(inputId='a',outputRevision='r',checksum='a'*64,configHash='b'*64,durationMs=1000,
          intervals=[],chapters=[],analyzedFrames=1,elapsedSeconds=1)


def test_synthetic_video_real_ffmpeg_pts_and_same_timeline(tmp_path):
    path=tmp_path/'sample.mp4'
    run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=90x160:r=12','-t','6',
         '-c:v','libx264','-pix_fmt','yuv420p',str(path)],30,threading.Event())
    class Fake:
        def predict(self,image): return {Area.KITCHEN:.95},[]
    request=AnalysisRequest(inputId='synthetic',outputRevision='v1',checksum=checksum(path),durationMs=6000,recipe=Recipe())
    recorded=[]
    result=analyze(path,request,Fake(),observation_sink=recorded.append)
    assert len(recorded)==result.analyzedFrames
    assert all(not o.embedding for o in recorded)
    assert result.chapters[0].startMs==0 and result.chapters[0].endMs==6000
    assert result.analyzedFrames<=1200 and '00:00:06.000' in webvtt(result)


def test_missing_results_are_counted_and_leakage_is_rejected():
    row={'id':'a','propertyId':'p','split':'test','checksum':'a'*64,'evaluationAuthorized':True,
         'areas':[{'areaType':'kitchen','startMs':0,'endMs':4000}]}
    report=evaluate({'videos':[row]}, {}, {'kitchen':.8})
    assert report['coverage']==0 and report['totals']['failedVideos']==1 and not report['qualified']
    with pytest.raises(ValueError,match='leakage'):
        evaluate({'videos':[row,{**row,'id':'b','split':'development'}]}, {}, {})


def test_unreconciled_cost_never_qualifies():
    assert select_recipe([{'quality':{'qualified':True},'p95TurnaroundSeconds':100,'costPerFiveMinutesUsd':.01}]) is None



def test_final_short_room_is_private_unknown_instead_of_previous_room():
    intervals=segment([obs(t,Area.KITCHEN if t<3000 else Area.BEDROOM) for t in range(0,5000,1000)],5000,Recipe())
    assert intervals[-1].areaType==Area.UNKNOWN
    assert intervals[-1].suggestedArea==Area.BEDROOM
    assert chapter_candidates(intervals,Recipe())[0].endMs==3000


def test_repeated_checksum_cannot_count_as_distinct_properties():
    row={'id':'a','propertyId':'p','split':'test','checksum':'a'*64,'evaluationAuthorized':True,'areas':[]}
    with pytest.raises(ValueError,match='duplicate_content'):
        evaluate({'videos':[row,{**row,'id':'b','propertyId':'another'}]}, {}, {})


def test_freeze_detects_annotation_changes():
    from video_semantic_chapters.evaluation import freeze_dataset
    data=freeze_dataset({'videos':[{'id':'a','propertyId':'p','split':'test','checksum':'a'*64,'evaluationAuthorized':True,'areas':[]}]})
    data['videos'][0]['areas']=[{'areaType':'kitchen','startMs':0,'endMs':4000}]
    with pytest.raises(ValueError,match='changed_after_freeze'): evaluate(data,{}, {})


@pytest.mark.parametrize('content', [b'not a movie',b'\x00\x00\x00\x18ftypmp42'])
def test_malformed_and_truncated_media_fail(tmp_path,content):
    from video_semantic_chapters.media import probe,AnalysisError
    path=tmp_path/'bad.mp4';path.write_bytes(content)
    with pytest.raises(AnalysisError):probe(path,1000,threading.Event())


def test_frame_budget_rejects_long_coarse_request():
    with pytest.raises(ValueError):AnalysisRequest(inputId='v',outputRevision='r',checksum='a'*64,durationMs=300000,recipe=Recipe(max_frames=100))


def test_same_reviewer_does_not_count_as_independent():
    row={'id':'v','propertyId':'p','split':'test','checksum':'a'*64,'evaluationAuthorized':True,
        'areas':[{'areaType':'kitchen','startMs':0,'endMs':4000,'reviewer':'person','secondReviewer':'person'}]}
    assert evaluate({'videos':[row]}, {}, {})['totals']['independentlyReviewed']==0
