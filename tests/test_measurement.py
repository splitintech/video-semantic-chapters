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


def test_retries_do_not_weight_percentiles_or_replace_input_revisions():
    rows = [dict(attempt(), inputId=f"v{i}", attemptId=f"a{i}", finishedAt=150 if i == 4 else 25)
            for i in range(5)]
    rows.extend(dict(rows[0], attemptId=f"duplicate-{i}", finishedAt=30) for i in range(40))
    report = qualification_report({"configHash": "h"}, rows, 1)
    assert report["p95TurnaroundSeconds"] == 150 and report["inputs"] == 5
    for key, value, error in [("durationMs", 1000, "input_revision"), ("outputRevision", "other", "input_revision"),
                              ("provider", "daytona", "mixed_deployment"), ("region", "other", "mixed_deployment"),
                              ("imageDigest", "sha256:other", "mixed_deployment"), ("state", "running", "identity")]:
        with pytest.raises(ValueError, match=error):
            qualification_report({"configHash": "h"}, [rows[0], dict(rows[0], attemptId="next", **{key: value})], 1)
    partial = qualification_report({"configHash": "h"}, [rows[0], dict(rows[1], actualUsd=None)], 1)
    assert partial["knownCostUsd"] == .04
    assert partial["costPerFiveMinutesUsd"] is None and partial["actualCostUsd"] is None


def test_provider_selection_requires_equal_pinned_inputs_bills_and_exercised_load():
    from video_semantic_chapters.evaluation import select_recipe
    from video_semantic_chapters.measurement import workload_hash

    rows = [dict(attempt(), inputId=f"input-{i}", attemptId=f"attempt-{i}", checksum=f"{i:064x}",
                 outputRevision="r1", imageDigest="sha256:" + "a" * 64, sdkVersion="1",
                 resources={"cpu": 2}, executionId=f"execution-{i}", cleanupConfirmed=True,
                 billingRef="test-invoice", coldStart=i % 2 == 1, burstId="same-ready-time")
            for i in range(100)]
    quality = {"qualified": True, "datasetHash": "frozen", "configHash": "h", "workloadHash": workload_hash(rows)}

    def report(entries):
        retry = dict(entries[0], attemptId="failure", executionId="failed-execution", state="failed", finishedAt=9)
        return qualification_report(quality, [*entries, retry], 1)

    modal = report(rows)
    daytona = report([dict(r, provider="daytona") for r in rows])
    assert modal["providerEvidenceComplete"] and modal["peakCompletedIn24h"] == modal["largestCompletedBurst"] == 100
    assert select_recipe([modal]) is None
    assert select_recipe([modal, daytona]) in [modal, daytona]
    for field, value in [("billingRef", ""), ("executionId", ""), ("cleanupConfirmed", False),
                         ("checksum", None), ("outputRevision", "r2")]:
        missing = report([dict(rows[0], **{field: value}), *rows[1:]])
        assert not missing["providerEvidenceComplete"]
        assert select_recipe([missing, daytona]) is None
    late = report([dict(r, readyAt=86401, submittedAt=86402, finishedAt=86410) if i >= 50 else r
                   for i, r in enumerate(rows)])
    assert late["peakCompletedIn24h"] == 50 and late["largestCompletedBurst"] == 0
    assert not late["providerEvidenceComplete"]
