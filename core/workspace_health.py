"""Read-only setup checks; configuration is never presented as live acceptance."""
from __future__ import annotations

import importlib.util
import shutil
import time
from pathlib import Path


def _module(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _file(value):
    try:
        return isinstance(value, str) and bool(value.strip()) and Path(value).expanduser().is_file()
    except (OSError, ValueError):
        return False


def _workflow(value):
    return isinstance(value, dict) and bool(value) and all(
        isinstance(node, dict) and isinstance(node.get('class_type'), str)
        and bool(node['class_type']) and isinstance(node.get('inputs'), dict)
        for node in value.values())


def snapshot(controller):
    """No subprocess, network request, model download, key, or personal path."""
    store = controller.server.store
    runtime = controller.server.runtime
    components = []

    def add(identifier, title, check, instruction):
        try:
            present = bool(check())
            state = 'configured' if present else 'missing'
        except Exception:
            state = 'unknown'
        components.append({'id': identifier, 'name': title, 'state': state,
                           'next_step': 'Gerçek kullanım testi gerekli.' if state == 'configured' else instruction,
                           'live_verified': False})

    try:
        engines = store.setting('engines', {})
        if not isinstance(engines, dict):
            engines = {}
    except Exception:
        engines = {}

    def model_configured():
        from core.workspace_models import providers
        return bool(providers())

    add('models', 'Sohbet ve kod modelleri', model_configured,
        'FRIDAY Motor ve Sağlayıcılar ekranında model ve hesap bağlantısını kontrol et.')
    add('ffmpeg', 'Video kurgu ve ses birleştirme',
        lambda: shutil.which('ffmpeg') and shutil.which('ffprobe'),
        'FFmpeg ve FFprobe programlarını kur ve PATH üzerinden erişilebilir yap.')
    add('video', 'Yerel video workflow’u', lambda: _workflow(engines.get('video_workflow')),
        'Motorlar ekranına ComfyUI API formatında video workflow JSON ekle; modeli ve servisi başlat.')
    add('music', 'Yerel müzik workflow’u', lambda: _workflow(engines.get('music_workflow')),
        'Motorlar ekranına ComfyUI API formatında müzik workflow JSON ekle; modeli ve servisi başlat.')
    add('tts', 'Yerel Piper seslendirme',
        lambda: shutil.which('piper') and _file(engines.get('piper_model')),
        'Piper programını ve .onnx ses modelini Motorlar ekranında yapılandır.')
    add('transcribe', 'Whisper deşifre bağımlılığı', lambda: _module('faster_whisper'),
        'İsteğe bağlı faster-whisper bağımlılığını kur; ilk kullanımda model dosyası gerekir.')
    add('clone', 'Ses klonlama bağımlılıkları', lambda: _module('TTS') and _module('torch'),
        'Ses klonlama bağımlılıklarını ve XTTS modelini kur; gerçek örnek kayıtla test et.')
    add('train', 'LoRA eğitim bağımlılıkları',
        lambda: all(_module(name) for name in ('torch', 'transformers', 'peft')),
        'Eğitim bağımlılıklarını, taban modeli ve veri kümesini hazırla; bellek kapasitesini kontrol et.')
    add('youtube', 'YouTube yetkilendirme kaydı',
        lambda: all(_module(name) for name in ('googleapiclient', 'google_auth_oauthlib'))
        and ((store.root / 'youtube-token.json').is_file() or any((store.root / 'tokens').glob('youtube-*.json'))),
        'YouTube bağımlılıklarını kur ve seçilen kanal için hesap yetkilendirmesini tamamla.')
    add('exchange', 'Borsa bağlantısı',
        lambda: _module('ccxt') and bool(runtime.keys.get('exchange_key')) and bool(runtime.keys.get('exchange_secret')),
        'CCXT bağımlılığını ve bu oturumun hesap bağlantısını kontrol et; önce sandbox kabulü yap.')
    add('tools', 'FRIDAY araç köprüsü',
        lambda: callable(getattr(controller.player, 'run_tool', None))
        and callable(getattr(controller.player, 'tool_catalog', None)),
        'Komuta Merkezi’ni ana FRIDAY uygulamasından aç; etkin araçları ve izinlerini kontrol et.')

    health = runtime.health()
    scheduler = getattr(runtime.engine, '_thread', None)
    health['task_scheduler_alive'] = bool(scheduler and scheduler.is_alive())
    if not health['task_scheduler_alive'] and health['state'] != 'stopped':
        health['state'] = 'degraded'
    from core.workspace_resources import policy
    return {'checked_at': time.time(), 'runtime': health, 'components': components, 'resource_policy': policy(),
            'configured': sum(c['state'] == 'configured' for c in components),
            'total': len(components), 'live_verified': False,
            'notice': 'Bu kontrol kurulum ve çalışan kuyruk durumunu gösterir. Canlı servis, hesap, donanım ve kesintisiz çalışma kabulü değildir.'}
