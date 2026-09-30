"""Portable peak resource sampling and qualification report assembly."""
import math
import os
import subprocess
import threading
import time
from pathlib import Path
import psutil

class ResourceMeter:
    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self.stop = threading.Event()
        self.peak_memory = self.peak_disk = self.peak_gpu = 0
        self.gpu_measured = False
        self.samples = 0
    def sample(self):
        process = psutil.Process()
        memory = process.memory_info().rss
        for child in process.children(recursive=True):
            try: memory += child.memory_info().rss
            except psutil.NoSuchProcess: pass
        self.peak_memory = max(self.peak_memory, memory)
        self.peak_disk = max(self.peak_disk, sum(p.stat().st_size for p in self.workspace.rglob('*') if p.is_file()))
        try:
            result = subprocess.run(['nvidia-smi','--query-compute-apps=pid,used_memory','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2,check=True)
            pids = {process.pid, *(p.pid for p in process.children(recursive=True))}
            total = sum(int(size)*1024**2 for pid,size in (line.split(',') for line in result.stdout.splitlines()) if int(pid) in pids)
            self.peak_gpu = max(self.peak_gpu,total); self.gpu_measured = True
        except (OSError,ValueError,subprocess.SubprocessError): pass
        self.samples += 1
    def __enter__(self):
        self.started = time.monotonic()
        self.sample()
        def monitor():
            while not self.stop.wait(.5):
                try: self.sample()
                except (OSError,psutil.Error): pass
        self.thread = threading.Thread(target=monitor,daemon=True); self.thread.start()
        return self
    def __exit__(self,*args):
        self.stop.set(); self.thread.join(timeout=3)
        self.elapsed = time.monotonic()-self.started
    def report(self):
        return {'peakRssBytes':self.peak_memory,'peakDiskBytes':self.peak_disk,
                'peakGpuBytes':self.peak_gpu if self.gpu_measured else None,
                'resourceSamples':self.samples,'elapsedSeconds':self.elapsed}


def qualification_report(quality, attempts, model_count):
    """All attempts, including failures/cold starts, contribute their actual charges."""
    if not attempts: raise ValueError('attempts_required')
    required={'inputId','attemptId','provider','region','imageDigest','configHash','durationMs','readyAt','submittedAt','finishedAt','state','actualUsd'}
    identities=set(); durations={}; latencies=[]; queue=[]; total=0; reconciled=True
    for a in attempts:
        if not required<=a.keys() or a['attemptId'] in identities or a['configHash']!=quality['configHash']:
            raise ValueError('attempt_identity_invalid')
        identities.add(a['attemptId'])
        for key in ['durationMs','readyAt','submittedAt','finishedAt']:
            if not isinstance(a[key],(float,int)) or not math.isfinite(a[key]): raise ValueError('attempt_metric_invalid')
        if not 0<a['durationMs']<=300000 or not a['readyAt']<=a['submittedAt']<=a['finishedAt']: raise ValueError('attempt_timeline_invalid')
        if a['actualUsd'] is None: reconciled=False
        elif not isinstance(a['actualUsd'],(float,int)) or not math.isfinite(a['actualUsd']) or a['actualUsd']<0: raise ValueError('attempt_cost_invalid')
        else: total+=a['actualUsd']
        durations[a['inputId']]=a['durationMs']
        queue.append(a['submittedAt']-a['readyAt'])
        if a['state']=='completed': latencies.append(a['finishedAt']-a['readyAt'])
    percentile=lambda values: sorted(values)[max(0,math.ceil(len(values)*.95)-1)] if values else None
    completed={a['inputId'] for a in attempts if a['state']=='completed'}
    # Missing completions cannot disappear from the turnaround gate.
    p95=percentile(latencies) if len(completed)==len(durations) else None
    return {'quality':quality,'configHash':quality['configHash'],'modelCount':model_count,
      'p95TurnaroundSeconds':p95,'p95QueueSeconds':percentile(queue),'costPerFiveMinutesUsd':total/(sum(durations.values())/300000),
      'billingReconciled':reconciled,'attempts':len(attempts),'failedAttempts':sum(a['state']!='completed' for a in attempts),
      'providers':sorted({a['provider'] for a in attempts}),'actualCostUsd':total}
