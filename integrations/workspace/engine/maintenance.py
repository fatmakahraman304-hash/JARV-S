import json
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path
from .media import output_path


def backup(runtime, job):
    store = runtime.store
    folder = store.root / 'temp' / job['id']
    folder.mkdir(parents=True, exist_ok=True)
    snapshot = folder / 'workspace.sqlite3'
    with store.connect() as source, sqlite3.connect(snapshot) as destination:
        source.backup(destination)
        destination.execute('UPDATE projects SET root_path=NULL')
    archive_path = folder / 'backup.zip'
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.write(snapshot, 'data/workspace.sqlite3')
        for project in store.rows('SELECT id FROM projects'):
            root = store.project(project['id'])
            for path in root.rglob('*'):
                runtime.check(job['id'])
                if path.is_file() and path.resolve().is_relative_to(root):
                    archive.write(path, 'data/projects/' + project['id'] + '/' + str(path.relative_to(root)))
        for category in ('outputs', 'backups'):
            root = store.root / category
            if not root.exists():
                continue
            for path in root.rglob('*'):
                runtime.check(job['id'])
                if path.is_file() and path.resolve().is_relative_to(root) and not path.name.endswith('-backup.zip'):
                    archive.write(path, 'data/' + str(path.relative_to(store.root)))
    target = output_path(store, job['id'] + '-backup.zip')
    archive_path.replace(target)
    return {'artifacts': [target.name]}


def file_action(runtime, job):
    data = job['payload']
    store = runtime.store
    source = store.resolve(data['project_id'], data['path']) if data.get('project_id') else output_path(store, data['path'])
    if not source.is_file():
        raise ValueError('Dosya bulunamadı')
    if not runtime.permission(job['id'], 'file_action', data):
        return {'denied': True}
    if data['action'] == 'trash':
        target = store.root / 'trash' / (job['id'] + '-' + source.name)
        target.parent.mkdir(exist_ok=True)
        source.replace(target)
        return {'trashed': source.name}
    target = store.resolve(data['project_id'], data['new_name']) if data.get('project_id') else output_path(store, data['new_name'])
    if target.exists():
        raise ValueError('Hedef isim zaten mevcut')
    if data['action'] == 'rename':
        source.replace(target)
    elif data['action'] == 'copy':
        shutil.copy2(source, target)
    else:
        raise ValueError('Bilinmeyen dosya işlemi')
    return {'file': target.name}


def youtube_metadata(runtime, job):
    from .jobs import youtube_service
    data = job['payload']
    youtube = youtube_service(runtime.store, data.get('account_channel_id'))
    response = youtube.videos().list(part='snippet', id=data['video_id']).execute()
    if not response.get('items'):
        raise ValueError('Video bulunamadı')
    old = response['items'][0]['snippet']
    snippet = {key: old[key] for key in ('title', 'description', 'categoryId', 'tags', 'defaultLanguage', 'defaultAudioLanguage') if key in old}
    snippet.update({key: data[key] for key in ('title', 'description') if key in data})
    if data.get('revert_job'):
        previous = runtime.store.setting('youtube_edit.' + data['revert_job'])
        if not previous or previous['video_id'] != data['video_id']:
            raise ValueError('Geri alınacak düzenleme bulunamadı')
        snippet = previous['snippet']
    if not runtime.permission(job['id'], 'youtube_metadata', {'video_id': data['video_id'], 'before': old, 'after': snippet}):
        return {'denied': True}
    result = youtube.videos().update(part='snippet', body={'id': data['video_id'], 'snippet': snippet}).execute()
    runtime.store.set_setting('youtube_edit.' + job['id'], {'video_id': data['video_id'], 'snippet': {key: old[key] for key in ('title', 'description', 'categoryId', 'tags', 'defaultLanguage', 'defaultAudioLanguage') if key in old}, 'updated': time.time()})
    return {'video_id': result['id'], 'revert_job': job['id']}


def import_media(runtime, job):
    import uuid
    folder = Path(job['payload']['folder']).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError('Mevcut bir kaynak klasör seç')
    if not runtime.permission(job['id'], 'import_media', {'folder':str(folder)}):
        return {'denied': True}
    supported = {'.mp4','.webm','.mov','.mkv','.wav','.mp3','.flac','.m4a','.ogg','.png','.jpg','.jpeg','.webp','.srt'}
    known = runtime.store.setting('imports', {})
    artifacts = []
    for source in folder.rglob('*'):
        runtime.check(job['id'])
        if not source.is_file() or source.suffix.lower() not in supported or not source.resolve().is_relative_to(folder):
            continue
        fingerprint = str(source) + ':' + str(source.stat().st_size) + ':' + str(source.stat().st_mtime_ns)
        if fingerprint in known and output_path(runtime.store, known[fingerprint]).exists():
            artifacts.append(known[fingerprint])
            continue
        target = output_path(runtime.store, uuid.uuid4().hex[:8] + '-' + source.name)
        temporary = target.with_suffix(target.suffix + '.part')
        try:
            with source.open('rb') as input_file, temporary.open('wb') as output:
                while chunk := input_file.read(1024*1024):
                    runtime.check(job['id'])
                    output.write(chunk)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        known[fingerprint] = target.name
        runtime.store.set_setting('imports', known)
        artifacts.append(target.name)
        runtime.store.event(job['id'], 'Kaynak dosya alındı: ' + source.name)
    return {'artifacts':artifacts}



def quality_report(runtime,job):
    from .media import probe
    source=output_path(runtime.store,job['payload']['file'])
    runtime.phase(job['id'],'verify')
    data=probe(source)
    streams=data.get('streams',[])
    if not streams:
        raise ValueError('Dosyada geçerli medya akışı bulunamadı')
    duration=float(data.get('format',{}).get('duration',0))
    expected=job['payload'].get('expected_duration')
    if expected is not None and abs(duration-float(expected))>2:
        raise ValueError(f'Süre kontrolü başarısız. Beklenen {expected}, ölçülen {duration} saniye')
    result=runtime.run_process(job['id'],['ffmpeg','-v','error','-xerror','-i',str(source),'-f','null','-'],runtime.store.root,timeout=7200)
    if result['returncode']:
        raise ValueError('Medya çözümleme kontrolü başarısız: '+result['output'])
    runtime.phase(job['id'],'verify')
    target=output_path(runtime.store,job['id']+'-quality.json')
    report={'file':source.name,'duration':duration,'streams':[{'type':stream.get('codec_type'),'codec':stream.get('codec_name'),'width':stream.get('width'),'height':stream.get('height'),'sample_rate':stream.get('sample_rate')} for stream in streams],'decode_check':'passed'}
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return {'answer':'Medya akışları ve çözümleme kontrolü başarılı.','artifacts':[target.name],'report':report}
