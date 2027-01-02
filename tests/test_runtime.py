from video_semantic_chapters.runtime import dispatch_once, ControlClient
import pytest


def test_dispatch_uncertain_response_does_not_fail_and_immediately_requeue():
    class Store:
        def reconcile(self): return []
        def claim(self,p): return {'attemptId':'a'}
        def fail(self,*args): raise AssertionError('must preserve reservation')
    class Provider:
        def submit(self,a): raise TimeoutError()
    assert dispatch_once(Store(),Provider(),'modal')


def test_no_cross_provider_cancellation():
    class Store:
        def reconcile(self): return [{'provider':'daytona','execution':{'sandboxId':'a'}}]
        def claim(self,p): return None
    class Provider:
        def cancel(self,e): raise AssertionError('wrong provider')
    assert not dispatch_once(Store(),Provider(),'modal')


def test_reject_unsafe_control_urls():
    for url in ['http://example.com','https://user:pass@example.com','https://example.com?token=x']:
        with pytest.raises(ValueError): ControlClient(url,'test')


def test_acknowledgement_replays_after_control_plane_failure(tmp_path):
    from video_semantic_chapters.dispatch_journal import DispatchJournal
    class Store:
        failed=True
        records=[]
        def dispatched(self,a,e):
            if self.failed: raise ConnectionError()
            self.records.append((a,e))
        def reconcile(self): return []
        def claim(self,p): return {'attemptId':'a'}
    class Provider:
        calls=0
        def submit(self,a): self.calls+=1;return {'callId':'remote'}
    store=Store();provider=Provider();journal=DispatchJournal(tmp_path/'journal.db')
    assert dispatch_once(store,provider,'modal',journal=journal)
    store.failed=False
    dispatch_once(store,provider,'modal',cleanup_only=True,journal=journal)
    assert store.records==[({'attemptId':'a'},{'callId':'remote'})] and provider.calls==1
    journal.close()


def test_recovered_finished_sandbox_is_cleaned_on_its_provider():
    events=[]
    class Store:
        def reconcile(self):return [{'attemptId':'a','provider':'daytona','execution':None,'finished':True}]
        def dispatched(self,a,e):events.append('recorded')
        def cleaned(self,a):events.append('cleaned')
    class Provider:
        def recover(self,a):return {'sandboxId':'s'}
        def inspect(self,e):events.append('inspected');return 'completed'
        def cancel(self,e):events.append('deleted')
    assert not dispatch_once(Store(),Provider(),'daytona',cleanup_only=True)
    assert events==['recorded','inspected','deleted','cleaned']


def test_active_recovered_execution_is_not_cancelled():
    class Store:
        def reconcile(self):return [{'attemptId':'a','provider':'daytona','execution':None,'finished':False}]
        def dispatched(self,a,e):pass
    class Provider:
        def recover(self,a):return {'sandboxId':'s'}
        def cancel(self,e):raise AssertionError('active work cancelled')
    assert not dispatch_once(Store(),Provider(),'daytona',cleanup_only=True)


def test_restart_preserves_first_provider_receipt_and_rejects_conflicts(tmp_path):
    from video_semantic_chapters.dispatch_journal import DispatchJournal

    path = tmp_path / "dispatch.sqlite"
    attempt = {"attemptId": "revision-2-attempt-1"}
    receipt = {"callId": "x", "region": "r"}
    journal = DispatchJournal(path)
    journal.save(attempt, "modal", receipt)
    journal.close()
    recovered = DispatchJournal(path)
    try:
        recovered.save(attempt, "modal", dict(reversed(list(receipt.items()))))
        with pytest.raises(ValueError, match="conflicting_dispatch_receipt"):
            recovered.save(attempt, "daytona", {"sandboxId": "y"})
        with pytest.raises(ValueError, match="conflicting_dispatch_receipt"):
            recovered.save(attempt, "modal", {"callId": "y"})
        events = []
        class Store:
            def dispatched(self, job, execution):
                events.append((job, execution))
        recovered.flush(Store())
        recovered.flush(Store())
        assert events == [(attempt, receipt)]
    finally:
        recovered.close()
