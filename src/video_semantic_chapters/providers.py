"""Optional provider SDKs; no provider imports in the analysis core."""
import json
import os


class ModalProvider:
    def submit(self, attempt):
        import modal
        worker = modal.Cls.from_name(os.environ["CHAPTER_MODAL_APP"], "ChapterWorker")()
        call = worker.run.spawn(attempt)
        return {"callId": call.object_id}
    def inspect(self, execution):
        import modal
        try:
            modal.FunctionCall.from_id(execution["callId"]).get(timeout=0)
            return "completed"
        except TimeoutError: return "running"
        except Exception: return "failed"
    def cancel(self, execution):
        import modal
        modal.FunctionCall.from_id(execution["callId"]).cancel()


class DaytonaProvider:
    def __init__(self):
        from daytona import Daytona
        self.client = Daytona()
    def submit(self, attempt):
        from daytona import CreateSandboxFromSnapshotParams, SessionExecuteRequest
        sandbox = self.client.create(CreateSandboxFromSnapshotParams(
            snapshot=os.environ["CHAPTER_DAYTONA_SNAPSHOT"], auto_stop_interval=30,
            auto_delete_interval=0, ttl_minutes=25, labels={"chapterAttempt": attempt["attemptId"]}, env_vars={
                "CHAPTER_ATTEMPT": json.dumps(attempt),
                "CHAPTER_CONTROL_ORIGIN": os.environ["CHAPTER_CONTROL_ORIGIN"],
                "CHAPTER_DEVICE": os.getenv("CHAPTER_DEVICE", "cpu"),
            }))
        # No credentials in command arguments or process logs.
        session = "analysis"
        try:
            sandbox.process.create_session(session)
            command = sandbox.process.execute_session_command(session, SessionExecuteRequest(
                command="timeout --signal=TERM --kill-after=5s 1200s video-semantic-chapters worker", run_async=True))
        except Exception:
            self.client.delete(sandbox)
            raise
        return {"sandboxId": sandbox.id, "sessionId": session, "commandId": command.cmd_id}
    def recover(self, attempt):
        from daytona import ListSandboxesQuery
        for sandbox in self.client.list(ListSandboxesQuery(labels={"chapterAttempt": attempt["attemptId"]})):
            # A sandbox created without a session/command still needs exact cleanup.
            return {"sandboxId": sandbox.id}
        return None
    def inspect(self, execution):
        if not execution.get("commandId"): return "unknown"
        sandbox = self.client.get(execution["sandboxId"])
        command = sandbox.process.get_session_command(execution["sessionId"], execution["commandId"])
        if command.exit_code is None: return "running"
        return "completed" if command.exit_code == 0 else "failed"
    def cancel(self, execution):
        self.client.delete(self.client.get(execution["sandboxId"]))


def provider(name):
    if name == "modal": return ModalProvider()
    if name == "daytona": return DaytonaProvider()
    raise ValueError("provider_invalid")

