"""Prometheus text output; credentials and listing identities never become labels."""
import os
from video_semantic_chapters.runtime import ControlClient
client=ControlClient(os.environ['CHAPTER_CONTROL_URL'],os.environ['CHAPTER_DISPATCH_TOKEN'])
try:
    metrics=client.call('metrics',{})
    for key in ('queued','oldestQueueSeconds','active','unresolvedExecutions','cleanupBacklog','failed','completed'):
        value=metrics[key]
        if not isinstance(value,(float,int)) or value<0:raise ValueError('invalid_metric')
        print(f'semantic_chapters_{key} {value}')
    for key in ('limit_usd','spent_usd','reserved_usd'):
        print(f'semantic_chapters_{key} {float(metrics["budget"][key])}')
finally:client.close()
