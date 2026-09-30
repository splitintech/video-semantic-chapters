"""Deploy with: modal deploy --strategy recreate deploy/modal_dispatcher.py."""
import os
from pathlib import Path
import modal

app = modal.App('video-semantic-chapters-dispatcher-0-2-0')
# Reuse the smoke-tested engine image; do not rebuild or load inference models here.
image = modal.Image.from_id('im-cM4jZkXru7kGieyZJgfXV6').env({'CHAPTER_DISPATCH_RELEASE': '2026-09-30.2'})
if modal.is_local():
    image = image.add_local_file(Path(__file__).with_name('modal_dispatch_support.py'),
                                 '/root/modal_dispatch_support.py', copy=True)
state = modal.Volume.from_name('video-semantic-chapters-dispatch-state', create_if_missing=True)

@app.function(image=image, schedule=modal.Cron('* * * * *'), cpu=0.25, memory=512,
              timeout=120, max_containers=1, min_containers=0, retries=0,
              volumes={'/dispatch-state': state},
              secrets=[modal.Secret.from_name('video-semantic-chapters-dispatcher', required_keys=[
                  'CHAPTER_CONTROL_URL', 'CHAPTER_CONTROL_ORIGIN', 'CHAPTER_DISPATCH_TOKEN', 'CHAPTER_MODAL_APP'])])
def dispatch():
    import json
    from modal_dispatch_support import tick
    from video_semantic_chapters.runtime import ControlClient
    from video_semantic_chapters.providers import ModalProvider
    client = ControlClient(os.environ['CHAPTER_CONTROL_URL'], os.environ['CHAPTER_DISPATCH_TOKEN'])
    try:
        result = tick(client, ModalProvider(), state, '/dispatch-state/receipts.sqlite',
                      private_pilot=os.getenv('CHAPTER_PRIVATE_PILOT', 'true').lower() == 'true')
        print(json.dumps(result))
        return result
    except Exception as exc:
        response = getattr(exc, 'response', None)
        if response is not None:
            code = 'non_json_response'
            try:
                detail = response.json().get('detail', {})
                if isinstance(detail, dict): code = detail.get('code', 'unknown')
            except ValueError: pass
            raise RuntimeError(f"control_request_failed status={response.status_code} code={code} cf_mitigated={response.headers.get('cf-mitigated', '')}") from None
        raise
    finally:
        client.close()

@app.local_entrypoint()
def check():
    print(dispatch.remote())
