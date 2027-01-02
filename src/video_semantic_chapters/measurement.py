"""Portable peak resource sampling and qualification report assembly."""
import hashlib
import heapq
import json
import math
import re
from collections import defaultdict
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


def workload_hash(rows):
    """Identify exactly the source revisions, independent of provider, paths and timings."""
    keys = ("inputId", "checksum", "outputRevision", "durationMs")
    if any(not isinstance(row.get("checksum"), str)
           or not re.fullmatch(r"[a-f0-9]{64}", row["checksum"])
           or not isinstance(row.get("outputRevision"), str) or not row["outputRevision"].strip()
           for row in rows):
        return None
    values = sorted([row[key] for key in keys] for row in rows)
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _peak_day(completions):
    # Count distinct videos that both became ready and completed inside a single 24-hour window.
    # A window ending at a completion gives the same or a better count than any earlier endpoint.
    active_starts = []
    peak = 0
    for ready, finish in sorted(completions, key=lambda pair: pair[1]):
        heapq.heappush(active_starts, ready)
        while active_starts and active_starts[0] < finish - 86400:
            heapq.heappop(active_starts)
        peak = max(peak, len(active_starts))
    return peak


def _percentile95(values):
    return sorted(values)[math.ceil(len(values) * .95) - 1] if values else None


def qualification_report(quality, attempts, model_count):
    """Report one deployment's complete input timings and its actually reconciled charges."""
    if not attempts:
        raise ValueError("attempts_required")
    if type(model_count) is not int or model_count < 1:
        raise ValueError("model_count_invalid")
    required = {"inputId", "attemptId", "provider", "region", "imageDigest", "configHash", "durationMs",
                "readyAt", "submittedAt", "finishedAt", "state", "actualUsd"}
    identities = set()
    environment = None
    inputs = {}
    charges = []
    queue = []
    bursts = defaultdict(dict)
    states = {"completed", "failed", "cancelled", "canceled", "timed_out", "expired"}
    for row in attempts:
        if (not required <= row.keys() or row["configHash"] != quality.get("configHash")
            or any(not isinstance(row[key], str) or not row[key].strip()
                   for key in ("inputId", "attemptId", "provider", "region", "imageDigest", "configHash"))
            or row["attemptId"] in identities or row["state"] not in states):
            raise ValueError("attempt_identity_invalid")
        identities.add(row["attemptId"])
        deployment = (row["provider"], row["region"], row["imageDigest"], row.get("sdkVersion"),
                      json.dumps(row.get("resources"), sort_keys=True, separators=(",", ":")))
        if environment is not None and deployment != environment:
            raise ValueError("mixed_deployment")
        environment = deployment
        for key in ("durationMs", "readyAt", "submittedAt", "finishedAt"):
            if type(row[key]) not in (float, int) or not math.isfinite(row[key]):
                raise ValueError("attempt_metric_invalid")
        if not 0 < row["durationMs"] <= 300000 or not row["readyAt"] <= row["submittedAt"] <= row["finishedAt"]:
            raise ValueError("attempt_timeline_invalid")
        cost = row["actualUsd"]
        if cost is not None:
            if type(cost) not in (float, int) or not math.isfinite(cost) or cost < 0:
                raise ValueError("attempt_cost_invalid")
            charges.append(cost)
        key = row["inputId"]
        identity = (row["durationMs"], row["readyAt"], row.get("checksum"), row.get("outputRevision"))
        current = inputs.setdefault(key, {"row": row, "identity": identity, "complete": None})
        if current["identity"] != identity:
            raise ValueError("input_revision_or_readiness_changed")
        queue.append(row["submittedAt"] - row["readyAt"])
        if row["state"] == "completed":
            previous = current["complete"]
            current["complete"] = row["finishedAt"] if previous is None else min(previous, row["finishedAt"])
        burst = row.get("burstId")
        if isinstance(burst, str) and burst.strip():
            bursts[burst][key] = row["readyAt"]

    source = [record["row"] for record in inputs.values()]
    completions = [(record["row"]["readyAt"], record["complete"])
                   for record in inputs.values() if record["complete"] is not None]
    all_completed = len(completions) == len(inputs)
    p95 = _percentile95([end - start for start, end in completions]) if all_completed else None
    burst_size = max((len(group) for group in bursts.values()
                      if max(group.values()) - min(group.values()) <= 1
                      and all(inputs[key]["complete"] is not None for key in group)), default=0)
    volume = _peak_day(completions)
    digest = workload_hash(source)
    provider, region, image, sdk, resource_json = environment
    resources = json.loads(resource_json)
    billed = len(charges) == len(attempts)
    subtotal = math.fsum(charges)
    failed = sum(row["state"] != "completed" for row in attempts)
    gates = {
        "frozenWorkload": bool(digest and digest == quality.get("workloadHash")),
        "pinnedDeployment": bool(provider in {"modal", "daytona"} and re.fullmatch(r"sha256:[a-f0-9]{64}", image)
                                 and isinstance(sdk, str) and sdk.strip() and isinstance(resources, dict) and resources),
        "executionAndCleanup": all(isinstance(row.get("executionId"), str) and row["executionId"].strip()
                                   and row.get("cleanupConfirmed") is True for row in attempts),
        "billsReferenced": billed and all(isinstance(row.get("billingRef"), str)
                                          and row["billingRef"].strip() for row in attempts),
        "coldWarm": all(isinstance(row.get("coldStart"), bool) for row in attempts)
                    and {row.get("coldStart") for row in attempts} == {False, True},
        "failureRecovery": failed > 0 and all_completed,
        "burst20": burst_size >= 20,
        "hundredPerDay": volume >= 100,
    }
    return {
        "quality": quality, "configHash": quality["configHash"], "modelCount": model_count,
        "provider": provider, "providers": [provider], "region": region, "imageDigest": image,
        "sdkVersion": sdk, "resources": resources, "workloadHash": digest, "inputs": len(inputs),
        "attempts": len(attempts), "failedAttempts": failed, "p95TurnaroundSeconds": p95,
        "p95QueueSeconds": _percentile95(queue), "peakCompletedIn24h": volume,
        "largestCompletedBurst": burst_size, "billingReconciled": billed, "knownCostUsd": subtotal,
        "actualCostUsd": subtotal if billed else None,
        "costPerFiveMinutesUsd": subtotal * 300000 / sum(row["durationMs"] for row in source) if billed else None,
        "providerGates": gates, "providerEvidenceComplete": all(gates.values()),
    }
