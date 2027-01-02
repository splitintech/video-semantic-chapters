"""Persist launch acknowledgements before contacting the control plane."""
import json
import os
import sqlite3
from pathlib import Path


class DispatchJournal:
    def __init__(self, path):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(file)
        os.chmod(file, 0o600)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS pending(attempt TEXT PRIMARY KEY, provider TEXT, execution TEXT)")

    def save(self, attempt, provider, execution):
        key = attempt["attemptId"]
        encoded = json.dumps(execution, sort_keys=True, separators=(",", ":"))
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO pending VALUES(?,?,?)", (key, provider, encoded))
            previous_provider, previous_execution = self.db.execute(
                "SELECT provider, execution FROM pending WHERE attempt=?", (key,)
            ).fetchone()
            # Also accept earlier versions of the journal that used different JSON spacing.
            if previous_provider != provider or json.loads(previous_execution) != execution:
                raise ValueError("conflicting_dispatch_receipt")

    def flush(self, store):
        for key, provider, encoded in self.db.execute("SELECT attempt, provider, execution FROM pending").fetchall():
            store.dispatched({"attemptId": key}, json.loads(encoded))
            with self.db:
                self.db.execute("DELETE FROM pending WHERE attempt=? AND provider=? AND execution=?",
                                (key, provider, encoded))

    def close(self):
        self.db.close()
