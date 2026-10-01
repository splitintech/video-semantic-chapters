import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location('cost',Path(__file__).with_name('pilot-cost-report.py'));module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def test_unknown_charges_are_not_zero_and_failed_attempts_count():
    state={'budget':{'reserved_usd':2},'jobs':[], 'attempts':[{'id':'a','jobId':'j','started':'2026-10-01T10:00:00+00:00','finished':'2026-10-01T10:01:00+00:00','diagnostics':{'code':'media_decode_failed'},'reserved':2,'actual':None}]}
    data=module.report(state,[{'object_id':'worker','cost':'0.01'}],{'cpu_hour_cost':'0.0473','mem_gib_hour_cost':'0.008'},'worker',[],'dispatcher')
    assert not data['billingReconciled']
    assert data['attempts'][0]['reconciledUsd'] is None
    assert data['attempts'][0]['processingEstimateUsd']>0
    assert not data['attempts'][0]['succeeded']
    assert data['providerReportedToDateUsd']['worker_all_calls_including_startup']==.01

def test_unfinished_attempt_has_no_fake_zero_duration():
    state={'budget':{},'jobs':[], 'attempts':[{'id':'a','jobId':'j','started':None,'finished':None,'diagnostics':None,'reserved':2,'actual':None}]}
    data=module.report(state,[],{'cpu_hour_cost':'0.0473','mem_gib_hour_cost':'0.008'},'worker',[],'dispatcher')
    assert data['attempts'][0]['processingEstimateUsd'] is None
    assert data['attempts'][0]['modelStartupSeconds'] is None
