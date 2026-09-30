"""Persist launch acknowledgements before contacting the control plane."""
import json
import os
import sqlite3
from pathlib import Path

class DispatchJournal:
    def __init__(self, path):
        file = Path(path)
        file.parent.mkdir(parents=True,exist_ok=True)
        self.db = sqlite3.connect(file)
        os.chmod(file,0o600)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS pending(attempt TEXT PRIMARY KEY, provider TEXT, execution TEXT)')
    def save(self, attempt, provider, execution):
        with self.db: self.db.execute('INSERT OR REPLACE INTO pending VALUES(?,?,?)',(attempt['attemptId'],provider,json.dumps(execution)))
    def flush(self, store):
        for attempt, provider, execution in self.db.execute('SELECT * FROM pending').fetchall():
            store.dispatched({'attemptId':attempt},json.loads(execution))
            with self.db: self.db.execute('DELETE FROM pending WHERE attempt=?',(attempt,))
    def close(self): self.db.close()
