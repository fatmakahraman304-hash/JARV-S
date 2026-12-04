import json
import os
import platform
import shutil
import subprocess
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse


def http_json(url, payload=None, key='', timeout=300):
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username:
        raise ValueError('Geçerli HTTP veya HTTPS adresi gerekli')
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = Request(url, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read(3000).decode('utf-8', 'replace')
        if key:
            detail=detail.replace(key,'[anahtar gizlendi]')
        raise ValueError(f'Model/servis HTTP {error.code}: {detail}') from None
    except (URLError, TimeoutError) as error:
        raise ValueError(f'Servise ulaşılamadı: {parsed.hostname}. Adresi ve çalışan motoru kontrol et.') from error


def model_message(config, messages, key='', tools=None):
    from core import gemini
    model=config.get('model','general')
    provider=model.removeprefix('provider:') if model.startswith('provider:') else config.get('friday_provider','')
    return gemini.agent_message(messages, tools=tools, role=config.get('friday_role') or ('general' if provider else model), provider=provider)


def ollama_base(config):
    return config.get('ollama', 'http://127.0.0.1:11434').rstrip('/')


def diagnostics(root):
    result = {'platform': platform.platform(), 'python': platform.python_version(),
              'ffmpeg': bool(shutil.which('ffmpeg')), 'ffprobe': bool(shutil.which('ffprobe')),
              'piper': bool(shutil.which('piper')), 'cpu': None, 'ram': None, 'gpus': []}
    try:
        import psutil
        result['cpu'] = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        result['ram'] = {'percent': memory.percent, 'total_gb': round(memory.total / 1024**3, 1), 'used_gb': round(memory.used / 1024**3, 1)}
        disk = psutil.disk_usage(str(root))
        result['disk'] = {'percent': disk.percent, 'free_gb': round(disk.free / 1024**3, 1)}
    except ImportError:
        result['telemetry_note'] = 'CPU ve RAM ölçümü için psutil kur'
    try:
        process = subprocess.run(['nvidia-smi', '--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=4)
        if process.returncode == 0:
            for row in process.stdout.strip().splitlines():
                values = [value.strip() for value in row.split(',')]
                if len(values) == 6:
                    result['gpus'].append(dict(zip(['name', 'load', 'memory_used', 'memory_total', 'temperature', 'power'], values)))
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return result


def check_dependencies():
    import importlib.util
    return {name: importlib.util.find_spec(name) is not None for name in ['psutil', 'pyautogui', 'faster_whisper', 'googleapiclient', 'google_auth_oauthlib', 'torch', 'transformers', 'peft']}


def check_model_connection(runtime, provider_id='default'):
    store=runtime.store
    if provider_id=='default':
        config=store.setting('model',{})
        key=runtime.key(config.get('provider','ollama'))
    else:
        config=next((item for item in store.setting('providers',[]) if item['id']==provider_id),None)
        if not config:
            raise ValueError('Sağlayıcı bulunamadı')
        key=runtime.key(provider_id)
    if not config.get('endpoint') or not config.get('model'):
        raise ValueError('API adresi ve model adı gerekli')
    measured=time.time()
    started=time.monotonic()
    result={'provider_id':provider_id,'model':config['model'],'endpoint':config['endpoint'],'checked_at':measured}
    try:
        message=model_message(config,[{'role':'user','content':'Yalnızca Hazır yaz.'}])
        if not isinstance(message.get('content'),str) or not message['content'].strip():
            raise ValueError('Modelden metin yanıtı alınamadı')
        result.update(status='success',latency_ms=round((time.monotonic()-started)*1000),response=message['content'][:300])
    except (ValueError,TypeError,KeyError,IndexError) as error:
        result.update(status='error',latency_ms=round((time.monotonic()-started)*1000),error=str(error))
    store.set_setting('connection.'+provider_id,result)
    return result
