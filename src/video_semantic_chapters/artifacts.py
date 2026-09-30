"""Scoped control-plane artifacts; no worker-selected remote source URLs."""
import hashlib
import time
from pathlib import Path
from .media import AnalysisError, check_space

class ScopedArtifactStore:
    def __init__(self, client, attempt_id, size, checksum):
        if not isinstance(size,int) or not 0<size<=5*1024**3: raise AnalysisError('input_size_invalid')
        self.client,self.attempt_id,self.size,self.checksum=client,attempt_id,size,checksum
    def download(self,destination,cancel):
        path=Path(destination);check_space(path.parent,self.size)
        started=time.monotonic();digest=hashlib.sha256();count=0
        with self.client.client.stream('GET',f'{self.client.base}/input/{self.attempt_id}',timeout=120) as response:
            response.raise_for_status()
            with path.open('wb') as target:
                for chunk in response.iter_bytes(1024*1024):
                    if cancel.is_set() or time.monotonic()-started>600: raise AnalysisError('input_transfer_cancelled_or_timeout')
                    count+=len(chunk)
                    if count>self.size: raise AnalysisError('input_size_mismatch')
                    digest.update(chunk);target.write(chunk)
        if count!=self.size or digest.hexdigest()!=self.checksum: raise AnalysisError('input_integrity_failed')
    def write_diagnostics(self,metadata):
        allowed={'peakRssBytes','peakDiskBytes','peakGpuBytes','resourceSamples','elapsedSeconds','analyzedFrames'}
        if set(metadata)-allowed: raise ValueError('diagnostic_fields_invalid')
        self.client.call('diagnostics',{'attemptId':self.attempt_id,'metadata':metadata})
