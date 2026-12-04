import json
import re
import time
from .features import choose_channel, model_for
from .services import model_message
from .media import output_path, comfy, render_media


def token_path(store, channel_id=None):
    if channel_id:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', channel_id):
            raise ValueError('Geçersiz kanal kimliği')
        return store.root / 'tokens' / ('youtube-' + channel_id + '.json')
    return store.root / 'youtube-token.json'


def channel_snapshot(youtube, channel_id):
    response = youtube.channels().list(part='snippet,statistics,contentDetails', id=channel_id).execute()
    if not response.get('items'):
        raise ValueError('YouTube kanalı bulunamadı')
    channel = response['items'][0]
    playlist = channel['contentDetails']['relatedPlaylists']['uploads']
    recent = youtube.playlistItems().list(part='contentDetails', playlistId=playlist, maxResults=30).execute()
    ids = [item['contentDetails']['videoId'] for item in recent.get('items', [])]
    videos = youtube.videos().list(part='snippet,statistics,contentDetails', id=','.join(ids)).execute().get('items', []) if ids else []
    return {'channel_id': channel_id, 'name': channel['snippet']['title'], 'statistics': channel.get('statistics', {}),
            'videos': [{'id': item['id'], 'title': item['snippet']['title'], 'published': item['snippet'].get('publishedAt'),
                        'duration': item.get('contentDetails', {}).get('duration'), 'statistics': item.get('statistics', {})} for item in videos]}


def analyze_channel(runtime, job):
    from .jobs import youtube_service
    store = runtime.store
    data = job['payload']
    channel = choose_channel(store.setting('channels', []), data.get('prompt', ''), data.get('channel_id'))
    youtube = youtube_service(store, channel.get('account_channel_id'))
    snapshot = channel_snapshot(youtube, channel['youtube_id'])
    competitors = []
    for identifier in channel.get('competitors', [])[:5]:
        runtime.check(job['id'])
        competitors.append(channel_snapshot(youtube, identifier))
    popular = youtube.videos().list(part='snippet,statistics', chart='mostPopular', regionCode=channel.get('region', 'TR'), maxResults=10).execute().get('items', [])
    context = {'channel': snapshot, 'competitors': competitors, 'regional_popular_sample': [{'title': item['snippet']['title'], 'statistics': item.get('statistics', {})} for item in popular], 'preferences': channel}
    config = model_for(store, 'youtube')
    response = model_message(config, [{'role': 'system', 'content': 'Verilen gerçek YouTube verilerini analiz et. Bölgesel popüler örneklemi kanalın tüm kitlesi olarak genelleme. Kanal alışkanlıkları, rakipler, somut video fikirleri, başlıklar, hedef süre ve haftalık yayın planı öner. Türkçe yaz.'}, {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}], runtime.key(config.get('provider', 'ollama')))
    analysis = {'measured_at': time.time(), 'data': context, 'answer': response.get('content', '')}
    store.set_setting('analysis.' + channel['id'], analysis)
    target = output_path(store, job['id'] + '-channel-analysis.md')
    target.write_text(analysis['answer'], encoding='utf-8')
    return {'answer': analysis['answer'], 'artifacts': [target.name], 'channel_id': channel['id']}


def produce(runtime, job):
    from .jobs import upload
    store = runtime.store
    data = job['payload']
    channels = store.setting('channels', [])
    channel = choose_channel(channels, data['prompt'], data.get('channel_id')) if channels else None
    if data.get('auto_publish') and not channel:
        raise ValueError('Otomatik yayın için kanal profili gerekli')
    count = int(data.get('count', 1))
    clip_count, music_count = int(data.get('clip_count', 1)), int(data.get('music_count', 1))
    if not 1 <= count <= 100 or not 1 <= clip_count <= 100 or not 1 <= music_count <= 100:
        raise ValueError('Video, klip ve müzik adetleri 1–100 arasında olmalı')
    engines = store.setting('engines', {})
    if not engines.get('video_workflow') or not engines.get('music_workflow'):
        raise ValueError('Video ve müzik workflow JSON dosyaları gerekli')
    sources=[]
    source_input=data.get('sources',[])
    source_urls=source_input.split() if isinstance(source_input,str) else source_input
    for url in source_urls:
        if not isinstance(url,str) or not url.startswith(('http://','https://')):
            continue
        from .tools import run_tool
        result=run_tool(runtime,job,'fetch_web',{'url':url})
        if result.get('untrusted_page_text'):
            sources.append({'url':url,'text':result['untrusted_page_text'][:10000]})
    artifacts, publications = [], []
    for index in range(count):
        runtime.check(job['id'])
        prompt = data['prompt']
        if data.get('plan_with_model'):
            config = model_for(store, 'senaryo')
            analysis = store.setting('analysis.' + channel['id'], {}) if channel else {}
            response = model_message(config, [{'role': 'system', 'content': 'Kanal bilgileri ve isteğe göre bu video için tek, ayrıntılı görsel üretim promptu yaz. Yalnızca promptu ver.'}, {'role': 'user', 'content': json.dumps({'request': prompt, 'channel': channel, 'analysis': analysis.get('answer'), 'video_index': index + 1,'sources':sources,'source_notes':source_input if isinstance(source_input,str) else None,'language':data.get('language',channel.get('language','tr') if channel else 'tr'),'region':data.get('region',channel.get('region','TR') if channel else 'TR')}, ensure_ascii=False)}], runtime.key(config.get('provider', 'ollama')))
            prompt = response.get('content') or prompt
        videos, music = [], []
        for clip in range(clip_count):
            store.event(job['id'], f'Video {index+1}/{count} · Klip {clip+1}/{clip_count}')
            videos.extend(comfy(runtime, job, engines['video_workflow'], prompt))
        for track in range(music_count):
            store.event(job['id'], f'Video {index+1}/{count} · Müzik {track+1}/{music_count}')
            music.extend(comfy(runtime, job, engines['music_workflow'], data.get('music_prompt') or prompt, 'music'))
        duration = data.get('duration') or (channel.get('duration', 180) if channel else 180)
        result = render_media(runtime, job, videos, music, duration, True)
        renamed = []
        for name in result['artifacts']:
            source = output_path(store, name)
            target = source.with_name(f'{index+1}-' + source.name)
            source.replace(target)
            renamed.append(target.name)
        artifacts.extend(renamed)
        if data.get('auto_publish'):
            title = (data.get('title') or data['prompt'])[:85] + (f' · {index+1}' if count > 1 else '')
            selected_files = [name for name in renamed if name.endswith('-final.mp4') or (data.get('publish_shorts') and name.endswith('-short.mp4'))]
            for name in selected_files:
                publication = upload(runtime, {'id': job['id'], 'payload': {'file': name, 'title': title + (' #Shorts' if name.endswith('-short.mp4') else ''), 'description': data.get('description', ''), 'privacy': data.get('privacy', channel.get('privacy', 'private')), 'account_channel_id': channel.get('account_channel_id'), 'expected_channel_id': channel['youtube_id'], 'language':data.get('language',channel.get('language','tr')), 'is_short':name.endswith('-short.mp4'), 'cover':next((item for item in renamed if item.endswith('-cover.jpg')),None)}})
                publications.append(publication)
        if channel:
            store.set_setting('history.' + channel['id'], {'last_prompt': data['prompt'], 'last_job': job['id'], 'updated': time.time()})
    return {'artifacts': artifacts, 'publications': publications, 'channel_id': channel['id'] if channel else None, 'count': count}
