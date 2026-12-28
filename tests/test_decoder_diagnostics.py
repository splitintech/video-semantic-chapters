import threading
import json
import pytest
from video_semantic_chapters.media import run, AnalysisError, sanitize_decoder_text
from video_semantic_chapters.contracts import DecoderDiagnostic


def test_probe_failure_preserves_safe_detail():
    with pytest.raises(AnalysisError) as e:
        run(['ffprobe','-v','error','/private/nonexistent-secret-video.mp4'],10,threading.Event())
    d=e.value.diagnostic
    assert d['stage']=='probe' and d['exitCode'] != 0
    assert '/private/' not in d['stderrTail']
    assert d['toolVersion']


def test_sanitizes_sensitive_values_and_unicode():
    s=sanitize_decoder_text('Authorization: Bearer examplecredential https://host/private?token=foo /private/video.mp4 \x1b[31merror')
    for value in ['examplecredential','https://','/private/','\x1b']: assert value not in s


def test_decoder_timeout_has_structured_diagnostic():
    with pytest.raises(AnalysisError) as e:
        run(['ffmpeg','-v','error','-re','-f','lavfi','-i','color=blue','-f','null','-'],.1,threading.Event(),'coarse_frames')
    assert e.value.diagnostic['code']=='decoder_timeout'
    assert e.value.diagnostic['signal'] is not None


def test_contract_rejects_extra_fields_and_large_utf8():
    d=dict(stage='probe',code='media_decode_failed',tool='ffprobe',toolVersion='v',elapsedMs=1,stderrTail='x',truncated=False)
    DecoderDiagnostic(**d)
    with pytest.raises(ValueError): DecoderDiagnostic(**d,secret='bad')
    d['stderrTail']='😀'*1000
    with pytest.raises(ValueError): DecoderDiagnostic(**d)


def test_dense_refinement_and_stale_files(tmp_path):
    from video_semantic_chapters.media import frames,run
    source=tmp_path/'long.mp4'
    run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=48x80:r=10','-t','91',
         '-c:v','libx264','-pix_fmt','yuv420p',str(source)],30,threading.Event())
    workspace=tmp_path/'frames';workspace.mkdir()
    (workspace/'frame-00001.jpg').write_bytes(b'stale unrelated pass')
    requested=[t for t in range(0,90000,200) if t%1000]
    result=list(frames(source,requested,workspace,threading.Event(),'refinement_frames'))
    assert len(result)==len(requested)+1
    assert [t for t,_ in result]==[0,*requested]
    assert result[0][1].height>result[0][1].width
    assert list(workspace.iterdir())==[workspace/'frame-00001.jpg']
    generator=frames(source,[0,1000,2000],workspace,threading.Event())
    next(generator);generator.close()
    assert list(workspace.iterdir())==[workspace/'frame-00001.jpg']


def test_failed_analysis_retains_stage_metrics(tmp_path):
    from video_semantic_chapters.engine import analyze
    from video_semantic_chapters.contracts import AnalysisRequest,Recipe
    from video_semantic_chapters.media import checksum
    source=tmp_path/'invalid.mp4';source.write_bytes(b'not media')
    request=AnalysisRequest(inputId='test',outputRevision='test',checksum=checksum(source),durationMs=1000,recipe=Recipe())
    with pytest.raises(AnalysisError) as caught: analyze(source,request,None)
    assert caught.value.diagnostic['stage']=='probe'
    assert caught.value.metrics['probeSeconds']>=0
    assert caught.value.metrics['analyzedFrames']==0
    assert 'modelStartupSeconds' not in caught.value.metrics


def test_attempt_metrics_reject_unknown_and_nonfinite():
    from video_semantic_chapters.contracts import AttemptMetrics
    for value in [{'elapsedSeconds':float('nan')},{'analyzedFrames':1201},{'arbitrarySecret':'secret'},{'peakRssBytes':True}]:
        with pytest.raises(ValueError): AttemptMetrics.model_validate(value)


def test_cancel_preserves_diagnostic_and_stops_process():
    cancel=threading.Event();cancel.set()
    with pytest.raises(AnalysisError) as caught:
        run(['ffmpeg','-v','error','-re','-f','lavfi','-i','color=blue','-f','null','-'],10,cancel,'refinement_frames')
    assert caught.value.diagnostic['code']=='analysis_cancelled'
    assert caught.value.diagnostic['signal']==9


def test_large_stderr_is_sanitized_and_bounded(tmp_path):
    tool=tmp_path/'ffmpeg'
    tool.write_text("#!/usr/bin/env python3\nimport sys\nif '-version' in sys.argv: print('test-ffmpeg');sys.exit(0)\nsys.stderr.write('detail '*1000+' Authorization: Bearer examplecredential https://host/token /private/file.mp4')\nsys.exit(1)\n")
    tool.chmod(0o700)
    with pytest.raises(AnalysisError) as caught: run([str(tool)],10,threading.Event(),'coarse_frames')
    diagnostic=caught.value.diagnostic
    assert len(diagnostic['stderrTail'].encode())<=2048 and diagnostic['truncated']
    assert 'examplecredential' not in diagnostic['stderrTail']
    assert len(json.dumps(diagnostic).encode())<=4096


def test_rotation_and_variable_frame_rate_use_actual_pts(tmp_path):
    from video_semantic_chapters.media import frames
    source=tmp_path/'vfr.mp4';rotated=tmp_path/'rotated.mp4';cancel=threading.Event()
    run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=128x72:r=30','-t','6',
         '-vf',"select='if(lt(t,3),not(mod(n,3)),not(mod(n,7)))'",'-fps_mode','vfr',
         '-c:v','libx264','-pix_fmt','yuv420p',str(source)],30,cancel)
    from video_semantic_chapters.media import decoder_version
    import re
    major=int(re.search(r'version (\d+)',decoder_version('ffmpeg')).group(1))
    rotation_args=['-display_rotation:v:0','90','-i',str(source),'-c','copy'] if major>=6 else ['-i',str(source),'-c','copy','-metadata:s:v:0','rotate=90']
    run(['ffmpeg','-v','error',*rotation_args,str(rotated)],30,cancel)
    raw,_=run(['ffprobe','-v','error','-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time','-of','json',str(rotated)],30,cancel)
    pts=[round(float(x['best_effort_timestamp_time'])*1000) for x in json.loads(raw)['frames']]
    requested=[0,150,350,3050,3550,5550]
    output=list(frames(rotated,requested,tmp_path,cancel,'refinement_frames'))
    assert [t for t,_ in output]==[next(t for t in pts if t>=n) for n in requested]
    assert all(img.height>img.width for _,img in output)
