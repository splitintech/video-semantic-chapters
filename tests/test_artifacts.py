import hashlib
import threading
import httpx
import pytest
from video_semantic_chapters.artifacts import ScopedArtifactStore
from video_semantic_chapters.runtime import ControlClient
from video_semantic_chapters.media import AnalysisError

@pytest.mark.parametrize('body,size,checksum',[(b'large',1,'a'*64),(b'short',8,'a'*64),(b'valid',5,'a'*64)])
def test_stream_checks_actual_size_and_checksum(tmp_path,body,size,checksum):
    client=ControlClient('https://example.invalid/control','scoped',httpx.MockTransport(lambda r:httpx.Response(200,content=body)))
    with pytest.raises(AnalysisError):ScopedArtifactStore(client,'a',size,checksum).download(tmp_path/'video',threading.Event())
    client.close()

def test_redirects_are_not_followed(tmp_path):
    calls=[]
    def handler(r):calls.append(str(r.url));return httpx.Response(302,headers={'Location':'https://untrusted.invalid'})
    client=ControlClient('https://example.invalid/control','scoped',httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):ScopedArtifactStore(client,'a',1,'a'*64).download(tmp_path/'video',threading.Event())
    assert len(calls)==1
    client.close()
