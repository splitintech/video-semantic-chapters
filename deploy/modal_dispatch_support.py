"""Modal scheduling adapters; the portable analysis engine remains unchanged."""
from pathlib import Path


class VolumeJournal:
    """Close SQLite before synchronously committing each receipt to a Modal Volume.

    Run with a single writer and recreate deployments (no overlapping versions).
    Modal's asynchronous background volume commits alone are not sufficient.
    """
    def __init__(self, path, volume):
        self.path = str(Path(path))
        self.volume = volume
        volume.reload()

    def _run(self, method, *args):
        from video_semantic_chapters.dispatch_journal import DispatchJournal
        journal = DispatchJournal(self.path)
        try:
            return getattr(journal, method)(*args)
        finally:
            journal.close()
            self.volume.commit()

    def save(self, attempt, provider, execution):
        return self._run('save', attempt, provider, execution)

    def flush(self, store):
        return self._run('flush', store)

    def close(self):
        pass


def tick(client, provider, volume, state_path, private_pilot=True):
    from video_semantic_chapters.runtime import HttpJobStore, dispatch_once
    metrics = client.call('metrics', {})
    if metrics.get('scopeEnforced') is not True:
        raise RuntimeError('chapter_scope_migration_required')
    if private_pilot and (metrics.get('broadAdmissionPolicies', 0) or metrics.get('automaticPublicationPolicies', 0)):
        raise RuntimeError('chapter_private_pilot_policy_required')
    journal = VolumeJournal(state_path, volume)
    try:
        submitted = dispatch_once(HttpJobStore(client), provider, 'modal', journal=journal)
        return {'status': 'submitted' if submitted else 'idle',
                'queuedBefore': metrics.get('queued', 0),
                'activeBefore': metrics.get('active', 0),
                'admissionPolicies': metrics.get('admissionPolicies', 0),
                'scopedRevisions': metrics.get('scopedRevisions', 0)}
    finally:
        journal.close()
