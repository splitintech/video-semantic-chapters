import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('dispatch_support',Path(__file__).resolve().parents[1]/'deploy/modal_dispatch_support.py')
support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)

class Volume:
    commits=0
    def reload(self):pass
    def commit(self):self.commits+=1

class Store:
    def __init__(self,fail=False):self.fail=fail;self.receipts=[]
    def dispatched(self,attempt,execution):
        if self.fail:raise RuntimeError('network interrupted')
        self.receipts.append((attempt,execution))

def test_receipt_survives_restart_and_failed_acknowledgement(tmp_path):
    volume=Volume();path=tmp_path/'state.sqlite'
    support.VolumeJournal(path,volume).save({'attemptId':'a'},'modal',{'callId':'fc-a'})
    assert volume.commits==1
    with pytest.raises(RuntimeError):support.VolumeJournal(path,volume).flush(Store(True))
    store=Store();support.VolumeJournal(path,volume).flush(store)
    assert store.receipts==[({'attemptId':'a'},{'callId':'fc-a'})]
    fresh=Store();support.VolumeJournal(path,volume).flush(fresh)
    assert fresh.receipts==[]

@pytest.mark.parametrize('metrics',[{}, {'scopeEnforced':True,'broadAdmissionPolicies':1},
                                    {'scopeEnforced':True,'automaticPublicationPolicies':1}])
def test_pilot_guard_runs_before_provider_or_journal(tmp_path,metrics):
    class Client:
        def call(self,action,body):assert action=='metrics';return metrics
    with pytest.raises(RuntimeError):support.tick(Client(),object(),object(),tmp_path/'state')

def test_empty_queue_is_successful_idle_tick(tmp_path):
    class Client:
        def call(self,action,body):
            return {'metrics':{'scopeEnforced':True,'queued':0},'reconcile':[],'claim':None}[action]
    result=support.tick(Client(),object(),Volume(),tmp_path/'state')
    assert result['status']=='idle'
