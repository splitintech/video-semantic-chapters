import pytest
from video_semantic_chapters.measurement import qualification_report

def attempt(**changes):
    return dict(inputId='v',attemptId='a',provider='modal',region='test',imageDigest='sha256:x',configHash='h',durationMs=300000,
      readyAt=0,submittedAt=5,finishedAt=25,state='completed',actualUsd=.04,**changes)

def test_cost_includes_failed_attempt_and_completion_latency():
    failed=attempt();failed.update(attemptId='b',state='failed',actualUsd=.03)
    report=qualification_report({'configHash':'h'},[failed,attempt()],1)
    assert report['costPerFiveMinutesUsd']==.07 and report['p95TurnaroundSeconds']==25

def test_missing_billing_cannot_qualify():
    row=attempt();row['actualUsd']=None
    assert not qualification_report({'configHash':'h'},[row],1)['billingReconciled']

def test_failed_video_cannot_disappear_from_turnaround():
    row=attempt();row['state']='failed'
    assert qualification_report({'configHash':'h'},[row],1)['p95TurnaroundSeconds'] is None
