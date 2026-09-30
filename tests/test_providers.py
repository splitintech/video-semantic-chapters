"""SDK contract checks: no provider accounts, network calls or billable launches."""
import types
from unittest.mock import Mock
import pytest
from video_semantic_chapters.providers import DaytonaProvider, ModalProvider


def test_daytona_pinned_sdk_session_contract(monkeypatch):
    daytona = pytest.importorskip('daytona')
    client=Mock(); sandbox=Mock(id='sandbox-1')
    sandbox.process.execute_session_command.return_value=types.SimpleNamespace(cmd_id='command-1')
    client.create.return_value=sandbox
    monkeypatch.setattr(daytona,'Daytona',lambda:client)
    monkeypatch.setenv('CHAPTER_DAYTONA_SNAPSHOT','pinned-release')
    monkeypatch.setenv('CHAPTER_CONTROL_ORIGIN','https://control.example')
    provider=DaytonaProvider()
    execution=provider.submit({'attemptId':'attempt-1','leaseToken':'scoped'})
    assert execution=={'sandboxId':'sandbox-1','sessionId':'analysis','commandId':'command-1'}
    params=client.create.call_args.args[0]
    assert params.ttl_minutes==25 and params.labels['chapterAttempt']=='attempt-1'
    command=sandbox.process.execute_session_command.call_args.args[1]
    assert command.run_async and 'scoped' not in command.command
    sandbox.process.get_session_command.return_value=types.SimpleNamespace(exit_code=None)
    client.get.return_value=sandbox
    assert provider.inspect(execution)=='running'
    provider.cancel(execution); client.delete.assert_called_once_with(sandbox)


def test_modal_records_function_call_identifier(monkeypatch):
    modal=pytest.importorskip('modal')
    worker=Mock(); worker.run.spawn.return_value=types.SimpleNamespace(object_id='fc-id')
    monkeypatch.setattr(modal.Cls,'from_name',lambda *args:lambda:worker)
    monkeypatch.setenv('CHAPTER_MODAL_APP','chapter-app')
    assert ModalProvider().submit({'attemptId':'a'})=={'callId':'fc-id'}


def test_daytona_recovers_lost_submission_by_attempt_label(monkeypatch):
    daytona=pytest.importorskip('daytona');client=Mock()
    client.list.return_value=iter([types.SimpleNamespace(id='lost-sandbox')])
    monkeypatch.setattr(daytona,'Daytona',lambda:client)
    assert DaytonaProvider().recover({'attemptId':'attempt'})=={'sandboxId':'lost-sandbox'}
    assert client.list.call_args.args[0].labels=={'chapterAttempt':'attempt'}
