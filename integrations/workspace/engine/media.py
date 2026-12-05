import json
import secrets
import shutil
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from .services import http_json


def output_path(store, name):
    folder = store.root / 'outputs'
    folder.mkdir(exist_ok=True)
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or path == folder:
        raise ValueError('Geçersiz üretim dosyası')
    return path


def comfy(runtime, job, template, prompt, engine='comfy'):
    from core.workspace_resources import gpu_slot
    with gpu_slot(lambda: runtime.check(job['id'])):
        return _comfy(runtime, job, template, prompt, engine)


def _comfy(runtime, job, template, prompt, engine='comfy'):
    runtime.phase(job['id'], 'execute')
    store = runtime.store
    config = store.setting('engines', {})
    base = config.get(engine, 'http://127.0.0.1:8188').rstrip('/')
    if not isinstance(template, dict) or not template:
        raise ValueError('ComfyUI üzerinden API formatında dışa aktarılmış workflow JSON gerekli')
    def replace(value):
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        if isinstance(value, list):
            return [replace(item) for item in value]
        if value == '{{seed}}':
            return secrets.randbelow(2**32)
        if isinstance(value, str):
            return value.replace('{{prompt}}', prompt)
        return value
    graph = replace(template)
    queued = http_json(base + '/prompt', {'prompt': graph, 'client_id': job['id']})
    prompt_id = queued.get('prompt_id')
    if not prompt_id:
        raise ValueError('Workflow kabul edilmedi: ' + json.dumps(queued, ensure_ascii=False)[:2000])
    store.event(job['id'], 'ComfyUI işi: ' + prompt_id)
    started = time.monotonic()
    try:
        while time.monotonic() - started < 7200:
            runtime.check(job['id'])
            history = http_json(base + '/history/' + prompt_id, timeout=30).get(prompt_id)
            if history:
                status = history.get('status', {})
                if status.get('status_str') == 'error':
                    raise ValueError('ComfyUI üretim hatası: ' + json.dumps(status.get('messages', []), ensure_ascii=False)[:3000])
                files = []
                for node in history.get('outputs', {}).values():
                    for key in ('images', 'gifs', 'audio', 'videos'):
                        for item in node.get(key, []):
                            if not isinstance(item, dict) or not item.get('filename'):
                                continue
                            suffix = Path(item['filename']).suffix or '.bin'
                            target = output_path(store, job['id'] + '-' + uuid.uuid4().hex[:8] + suffix)
                            query = urlencode({key: item.get(key, default) for key, default in [('filename', ''), ('subfolder', ''), ('type', 'output')]})
                            partial = target.with_suffix(target.suffix + '.part')
                            try:
                                with urlopen(base + '/view?' + query, timeout=300) as response, partial.open('wb') as output:
                                    while True:
                                        runtime.check(job['id'])
                                        chunk = response.read(1024 * 1024)
                                        if not chunk:
                                            break
                                        output.write(chunk)
                                partial.replace(target)
                            finally:
                                partial.unlink(missing_ok=True)
                            files.append(target.name)
                if not files:
                    raise ValueError('Workflow tamamlandı ancak kaydedilmiş çıktı yok. SaveImage, SaveAudio veya video kayıt düğümünü kontrol et.')
                return files
            runtime.stopping.wait(1)
        raise TimeoutError('ComfyUI üretimi 2 saat sınırına ulaştı')
    except BaseException:
        # Remove only this app's pending prompt. Interrupting the engine globally
        # could stop another user's generation, so running generation stays owned by ComfyUI.
        try:
            http_json(base + '/queue', {'delete': [prompt_id]}, timeout=5)
        except Exception:
            pass
        store.event(job['id'], 'ComfyUI bekleyen işi kaldırıldı. Motor üzerinde başlamış üretim varsa ComfyUI ekranından durdurabilirsin.')
        raise


def probe(path):
    import subprocess
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError('Medya doğrulanamadı: ' + result.stderr[-1000:])
    return json.loads(result.stdout)


def ffmpeg(runtime, job, arguments):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise ValueError('FFmpeg ve FFprobe PATH üzerinde kurulu olmalı')
    result = runtime.run_process(job['id'], ['ffmpeg', '-hide_banner', '-y'] + arguments, runtime.store.root, timeout=7200)
    if result['returncode']:
        raise ValueError('FFmpeg işlemi başarısız: ' + result['output'][-4000:])


def render_media(runtime, job, videos, audios, duration, extras=True):
    store = runtime.store
    duration = float(duration)
    if not 1 <= duration <= 86400:
        raise ValueError('Süre 1 saniye ile 24 saat arasında olmalı')
    if not videos:
        raise ValueError('En az bir görsel veya video gerekli')
    prepared = []
    work = store.root / 'temp' / job['id']
    work.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(videos):
        runtime.check(job['id'])
        source = output_path(store, name)
        target = work / f'clip-{index}.mp4'
        arguments = ['-i', str(source)]
        if source.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
            arguments = ['-loop', '1', '-i', str(source), '-t', '5']
        arguments += ['-vf', 'scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24', '-an', '-c:v', 'libx264', '-preset', 'fast', '-pix_fmt', 'yuv420p', str(target)]
        ffmpeg(runtime, job, arguments)
        prepared.append(target)
    manifest = work / 'clips.txt'
    manifest.write_text(''.join("file '" + str(path).replace('\\', '/').replace("'", "'\\''") + "'\n" for path in prepared), encoding='utf-8')
    joined = work / 'joined.mp4'
    ffmpeg(runtime, job, ['-f', 'concat', '-safe', '0', '-i', str(manifest), '-c', 'copy', str(joined)])
    target = work / (job['id'] + '-final.mp4')
    arguments = ['-stream_loop', '-1', '-i', str(joined)]
    if audios:
        audio_files = []
        for index, name in enumerate(audios):
            source = output_path(store, name)
            normalized = work / f'audio-{index}.wav'
            ffmpeg(runtime, job, ['-i', str(source), '-vn', '-ar', '44100', '-ac', '2', '-c:a', 'pcm_s16le', str(normalized)])
            audio_files.append(normalized)
        audio_manifest = work / 'audio.txt'
        audio_manifest.write_text(''.join("file '" + str(path).replace('\\', '/').replace("'", "'\\''") + "'\n" for path in audio_files), encoding='utf-8')
        audio = work / 'combined.wav'
        ffmpeg(runtime, job, ['-f', 'concat', '-safe', '0', '-i', str(audio_manifest), '-vn', '-ar', '44100', '-ac', '2', str(audio)])
        arguments += ['-stream_loop', '-1', '-i', str(audio), '-map', '0:v:0', '-map', '1:a:0', '-c:a', 'aac']
    arguments += ['-t', str(duration), '-c:v', 'copy', '-movflags', '+faststart', str(target)]
    ffmpeg(runtime, job, arguments)
    runtime.phase(job['id'], 'verify')
    store.event(job['id'], 'Son kalite kontrolü yapılıyor')
    information = probe(target)
    actual = float(information.get('format', {}).get('duration', 0))
    if abs(actual - duration) > 2:
        raise ValueError(f'Son kalite kontrol başarısız. Beklenen {duration} sn, alınan {actual} sn')
    artifacts = [target.name]
    if extras:
        cover = work / (job['id'] + '-cover.jpg')
        short = work / (job['id'] + '-short.mp4')
        ffmpeg(runtime, job, ['-i', str(target), '-frames:v', '1', str(cover)])
        ffmpeg(runtime, job, ['-i', str(target), '-t', str(min(60, duration)), '-vf', 'scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280', '-c:v', 'libx264', '-preset', 'fast', '-c:a', 'aac', str(short)])
        artifacts += [cover.name, short.name]
    for name in artifacts:
        (work / name).replace(output_path(store, name))
    return {'artifacts': artifacts, 'duration': actual, 'quality_check': 'passed'}
