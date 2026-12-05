"""Conservative single-accelerator policy for the embedded workspace.

Serializes FRIDAY requests, not GPU memory held by external services/apps.
It never changes power limits, drivers, model choice, or the user's local-only
preference. A model must still fit the actual free RAM/VRAM.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time

GPU_KINDS = frozenset({'comfy', 'pipeline', 'train', 'voice_clone', 'model_profile'})
_gpu = threading.RLock()
_cancel_check = ContextVar('friday_workspace_cancel_check', default=None)


def group(kind):
    return 'local_gpu' if kind in GPU_KINDS else None


@contextmanager
def gpu_slot(check=None, timeout=None):
    check = check or _cancel_check.get()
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
    check = lambda: runtime.check(job['id'])
    token = _cancel_check.set(check)
    try:
        if job['kind'] in ('pipeline', 'train') or not group(job['kind']):
            yield
        else:
            runtime.phase(job['id'], 'resource_wait')
            with gpu_slot(check):
                yield
    finally:
        _cancel_check.reset(token)


def check_cancelled():
    check = _cancel_check.get()
    if check:
        check()


def policy():
    return {'local_gpu_slots': 1, 'profile': 'single_gpu_conservative',
            'scope': 'Çalışma alanının ağır üretim işleri ve yönlendirilen yerel model çağrıları',
            'notice': 'İşler sırayla yürütülür. Harici uygulamalar, servislerin bellekte tuttuğu modeller ve fiziksel VRAM uygunluğu ayrıca kontrol edilmelidir.',
            'hardware_verified': False}
