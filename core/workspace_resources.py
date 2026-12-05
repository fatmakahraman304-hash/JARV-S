"""Conservative single-accelerator policy for the embedded workspace.

Serializes FRIDAY requests, not GPU memory held by external services/apps.
It never changes power limits, drivers, model choice, or the user's local-only
preference. A model must still fit the actual free RAM/VRAM.
"""
from contextlib import contextmanager
import threading
import time

GPU_KINDS = frozenset({'comfy', 'pipeline', 'train', 'voice_clone', 'model_profile'})
_gpu = threading.RLock()


def group(kind):
    return 'local_gpu' if kind in GPU_KINDS else None


@contextmanager
def gpu_slot(check=None, timeout=None):
    started = time.monotonic()
    while True:
        if check:
            check()
        if _gpu.acquire(timeout=.1):
            break
        if timeout is not None and time.monotonic() - started >= timeout:
            raise TimeoutError('Yerel GPU başka bir FRIDAY görevi tarafından kullanılıyor')
    try:
        if check:
            check()
        yield
    finally:
        _gpu.release()


@contextmanager
def job_scope(runtime, job):
    # Pipelines acquire the slot per Comfy step; training acquires it only
    # after permission. Never reserve the GPU while awaiting user approval.
    if job['kind'] in ('pipeline', 'train') or not group(job['kind']):
        yield
        return
    runtime.phase(job['id'], 'resource_wait')
    with gpu_slot(lambda: runtime.check(job['id'])):
        yield


def policy():
    return {'local_gpu_slots': 1, 'profile': 'single_gpu_conservative',
            'scope': 'Çalışma alanının ağır üretim işleri ve yönlendirilen yerel model çağrıları',
            'notice': 'İşler sırayla yürütülür. Harici uygulamalar, servislerin bellekte tuttuğu modeller ve fiziksel VRAM uygunluğu ayrıca kontrol edilmelidir.',
            'hardware_verified': False}
