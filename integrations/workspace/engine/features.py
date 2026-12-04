"""Routing, specialist roles and repeatable local task planning."""
import json
import re
import time
import uuid
from .services import model_message
from .media import output_path, ffmpeg, probe


SPECIALISTS = [
    ('genel', 'Genel asistan', 'Günlük soruları çöz ve görevleri planla.'),
    ('kod', 'Kod asistanı', 'Kod yaz, hataları düzelt ve gerçek test sonuçlarını bildir.'),
    ('medya', 'Medya araçları', 'Medya kesme, birleştirme ve dönüştürme görevlerini yürüt.'),
    ('ses', 'Ses üretim ajanı', 'Seslendirme, deşifre ve ses düzenleme görevlerini planla.'),
    ('havuz', 'Kanal video havuzu', 'Üretim dosyalarını yeniden kullanım için düzenle.'),
    ('yardim', 'Yardım', 'FRIDAY işlevlerini ve kurulum gereksinimlerini açıkla.'),
    ('youtube', 'YouTube kanal ajanı', 'Kanal başlıklarını, açıklamalarını ve yayın planını geliştir.'),
    ('is-yuku', 'İş yükü ajanı', 'Donanım ölçümlerini yorumla ve kaynak planı hazırla.'),
    ('gelistirme', 'Ajan geliştirme', 'Seçilen proje kodunu incele ve onayla iyileştir.'),
    ('belge', 'Belge ajanı', 'Belge ve metinleri incele, özetle ve kaynak sınırlarını belirt.'),
    ('veri', 'Veri analiz ajanı', 'Verileri incele ve proje içinde doğrulanabilir analiz kodu çalıştır.'),
    ('altyazi', 'Altyazı ve çeviri ajanı', 'Altyazı metnini anlamını ve zamanlamasını koruyarak çevir.'),
    ('dosya', 'Dosya düzenleme ajanı', 'Proje dosyalarını incele ve onayla düzenle.'),
    ('izleme', 'İzleme ajanı', 'Görev günlüğünü ve sonuçlarını incele.'),
    ('haber', 'Haber ajanı', 'Kullanıcının verdiği haber kaynaklarını oku, tarih ve kaynakları belirt.'),
    ('kitle', 'Kitle radarı', 'Kanal verilerinden hedef kitle ve içerik önerileri çıkar.'),
    ('otomasyon', 'Otomasyon akışları', 'Tekrarlanan işler için uygulama planı oluştur.'),
    ('bakim', 'Sistem bakım ajanı', 'Sistem bakım işlemlerini kullanıcı onayıyla planla.'),
    ('yedek', 'Yedek ajanı', 'Proje yedekleme ve geri yükleme planını hazırla.'),
    ('motor', 'Motor yöneticisi', 'Model ve üretim motoru bağlantılarını değerlendir.'),
    ('pazarlama', 'Satış ve pazarlama ajanı', 'Ürün ve kampanya metinleri oluştur.'),
    ('sosyal', 'Sosyal medya ajanı', 'Platforma uygun içerik ve paylaşım planı hazırla.'),
    ('muhasebe', 'Muhasebe ajanı', 'Kullanıcının sağladığı hesap verilerini düzenle, hesaplamaları doğrula.'),
    ('hukuk', 'Hukuk ajanı', 'Verilen hukuki belgeleri ve kaynakları özetle, yargı bölgesini sor.'),
    ('mimari', 'Mimari ajanı', 'Yazılım mimarisi ve uygulanabilir teknik tasarım hazırla.'),
    ('guvenlik', 'Güvenlik denetçisi', 'Seçilen projede güvenlik sorunlarını incele ve düzeltmeleri öner.'),
    ('performans', 'Performans ajanı', 'Seçilen projeyi ölç, darboğazları bul ve testle iyileştir.'),
    ('kurgu', 'Kurgu ajanı', 'Medya üretim ve kurgu planını hazırla.'),
    ('kalite', 'Kalite kontrol ajanı', 'Çıktıyı kullanıcı gereksinimlerine göre denetle.'),
    ('masaustu', 'Masaüstü uygulama ajanı', 'Masaüstü araçlarını onayla kullan ve işlemin sonucunu gözlemle.'),
    ('ceviri', 'Çeviri ajanı', 'Verilen metni hedef dile doğal ve anlamı koruyarak çevir.'),
    ('fotograf', 'Fotoğraf düzenleme ajanı', 'Görsel düzenleme işlemlerini planla ve proje araçlarını kullan.'),
    ('uzun-video', 'Uzun video hattı', 'Uzun video için sahne, müzik ve kurgu planı hazırla.'),
    ('trend', 'Trend radarı', 'Sağlanan güncel kaynaklardan eğilimleri ve tarihlerini çıkar.'),
    ('rakip', 'Rakip izleme', 'Verilen rakip kanal verilerini karşılaştır.'),
    ('egitmen', 'Eğitmen', 'Kullanıcının seviyesine göre örneklerle adım adım öğret.'),
    ('senaryo', 'Senaryo ajanı', 'Sahne ve çekim komutlarıyla ayrıntılı senaryo hazırla.'),
    ('baslik', 'Başlık ve kapak fikri', 'Kanal bağlamına uygun başlık ve kapak fikirleri oluştur.'),
    ('finans', 'Finans analiz ajanı', 'Verilen finansal verileri ve hesaplamaları incele, varsayımları belirt.'),
    ('proje', 'Proje yöneticisi', 'İşi küçük, doğrulanabilir adımlara böl ve ilerlemeyi değerlendir.'),
    ('gorsel', 'Görsel üretim ajanı', 'Kullanıcı isteğinden görsel üretim komutu hazırla ve bağlı görsel motorunu kullan.'),
    ('video', 'Video üretim ajanı', 'Sahneleri planla ve bağlı video motoruyla klip üret.'),
    ('muzik', 'Müzik ajanı', 'Tür, tempo ve enstrümanları belirleyip bağlı müzik motorunu kullan.'),
    ('web', 'Web araştırması', 'Verilen web kaynaklarını oku, karşılaştır ve kaynak URLlerini bildir.'),
    ('pc', 'PC araçları', 'Bilgisayar işlemlerini kullanıcı onayıyla yürüt.'),
    ('ders-video', 'Ders videosu ajanı', 'Öğretici anlatım, sahne ve altyazı planı oluştur.'),
    ('disk', 'Disk temizliği', 'Projedeki geçici dosyaları belirle, temizliği onaya sun.'),
    ('dis-yedek', 'Dış yedek', 'Dosyaların başka bir konuma yedeklenmesi için doğrulanabilir plan hazırla.'),
    ('egitim-verisi', 'Eğitim verisi ajanı', 'Verilen kaynaklardan doğrulanabilir soru yanıt eğitim örnekleri oluştur.'),
    ('planlayici', 'Görev planlayıcı', 'İşi zaman, kaynak ve bağımlılıklarına göre sırala.'),
    ('kasa', 'Güvenli kasa yardımcısı', 'Anahtarları çıktıya yazmadan uygulamanın hesap bağlantılarını yapılandırmaya yardımcı ol.'),
    ('hatirlatma', 'Hatırlatma ajanı', 'Kullanıcının iş ve zaman tercihlerini açık bir hatırlatma planına dönüştür.'),
    ('hakem', 'Kalite hakemi', 'Aday sonuçları gerçek test çıktıları ve gereksinimlere göre değerlendir.'),
    ('kanal-logo', 'Kanal logosu ajanı', 'Kanal kimliğine uygun logo üretim komutları hazırla.'),
    ('kanal-kapak', 'Kanal kapağı ajanı', 'Kanal kapak görseli için uygulanabilir üretim komutları hazırla.'),
    ('klip-hiz', 'Klip hız profili', 'Sahne temposu ve video süresine göre klip hız planı hazırla.'),
    ('kod-inceleme', 'Kod inceleme', 'Dosyaları ve çağıran kodu incele, somut hataları ve test gereksinimlerini belirle.'),
    ('animasyon', 'Animasyon ajanı', 'Karakter, sahne devamlılığı ve animasyon komutlarını hazırla.'),
    ('shorts', 'Kısa video ajanı', 'Uzun içerikten kısa video kesiti, başlık ve altyazı planı çıkar.'),
    ('miksaj', 'Müzik miksaj ajanı', 'Ses kaynakları için birleştirme ve ses düzeyi planını hazırla.'),
    ('dublaj', 'Dublaj ajanı', 'Konuşma, çeviri ve seslendirme akışını zamanlamaya göre planla.'),
    ('ocr', 'OCR belge ajanı', 'Görsellerden alınan metinleri incele ve belge düzenini çıkar.'),
    ('pdf', 'PDF belge ajanı', 'Verilen belge metnini özetle ve kaynak bölümünü belirt.'),
    ('csv', 'Tablo ajanı', 'CSV verilerindeki sorunları bul ve hesaplamaları kodla doğrula.'),
    ('depo', 'Depo yöneticisi', 'Proje dosyalarını ve sürüm kontrolü durumunu incele.'),
    ('paket', 'Paketleme ajanı', 'Uygulamanın bağımlılıklarını ve dağıtım paketini oluştur, çalıştırılabilirliğini denetle.'),
    ('test', 'Test ajanı', 'Gereksinimlere uygun testleri yaz ve gerçek test komutlarını çalıştır.'),
    ('ses-kalite', 'Ses kalite ajanı', 'Ses dosyalarında sessizlik, süre ve bozulma kontrollerini planla.'),
]


def route_role(prompt):
    text = prompt.lower()
    keywords = [('kod', ('kod', 'python', 'program', 'uygulama', 'bug', 'test')),
                ('altyazi', ('altyazı', 'subtitle')), ('ses', ('seslendir', 'deşifre', 'dublaj')),
                ('youtube', ('youtube', 'kanal')), ('kurgu', ('video', 'klip', 'kurgu', 'müzik')),
                ('veri', ('csv', 'veri analizi', 'tablo')), ('ceviri', ('çevir', 'translate'))]
    return next((role for role, words in keywords if any(word in text for word in words)), 'genel')


def model_for(store, role, explicit=None):
    from core.workspace_models import workload
    if explicit and str(explicit.get('model','')).startswith('provider:'): return dict(explicit,friday_role=workload(role))
    return {'endpoint': 'http://friday.internal', 'model': workload(role), 'provider': 'friday', 'friday_role':workload(role)}


def choose_channel(channels, prompt, explicit=None):
    if explicit:
        selected = next((item for item in channels if item['id'] == explicit), None)
        if not selected:
            raise ValueError('Seçilen kanal profili bulunamadı')
        return selected
    if not channels:
        raise ValueError('Önce bir kanal profili ekle')
    words = set(re.findall(r'\w+', prompt.lower()))
    ranked = []
    for channel in channels:
        terms = set(re.findall(r'\w+', ' '.join([channel.get('name', ''), channel.get('topics', ''), channel.get('notes', '')]).lower()))
        ranked.append((len(words & terms), channel))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        raise ValueError('Kanal eşleşmesi belirsiz. Kanalı seçerek yeniden başlat.')
    return ranked[0][1]


def dispatch(store, data):
    prompt = data['prompt']
    text = prompt.lower()
    for word, value in [('on beş',15),('yirmi',20),('on',10),('dokuz',9),('sekiz',8),('yedi',7),('altı',6),('beş',5),('dört',4),('üç',3),('iki',2),('bir',1)]:
        text = re.sub(r'\b' + word + r'\b', str(value), text)
    if any(word in text for word in ('müzik üret', 'muzik üret', 'video üret', 'video olsun')):
        if 'youtube' in text or 'kanal' in text or 'video olsun' in text:
            channel = choose_channel(store.setting('channels', []), prompt, data.get('channel_id'))
            duration = float(channel.get('duration', 180))
            for pattern, multiplier in ((r'(\d+)\s*saat', 3600), (r'(\d+)\s*dakika', 60), (r'(\d+)\s*saniye', 1)):
                match = re.search(pattern, text)
                if match:
                    duration = int(match.group(1)) * multiplier
                    break
            return 'pipeline', {'prompt': prompt, 'music_prompt': prompt, 'channel_id': channel['id'], 'duration': duration, 'count': 1,
                                'clip_count': int(re.search(r'(\d+)\s*(?:video|klip)', text).group(1)) if re.search(r'(\d+)\s*(?:video|klip)', text) else 1,
                                'music_count': int(re.search(r'(\d+)\s*(?:müzik|muzik|şarkı)', text).group(1)) if re.search(r'(\d+)\s*(?:müzik|muzik|şarkı)', text) else 1,
                                'auto_publish': False}
        music = 'müzik' in text or 'muzik' in text
        key = 'music_workflow' if music else 'video_workflow'
        workflow = store.setting('engines', {}).get(key)
        if not workflow:
            raise ValueError('İlgili üretim workflow’unu Motorlar ekranına ekle')
        return 'comfy', {'prompt': prompt, 'workflow': workflow, 'engine': 'music' if music else 'comfy'}
    return 'agent', dict(data, role=route_role(prompt))


def arena(runtime, job):
    from .jobs import agent_job
    data = job['payload']
    model_names = data['models']
    if not 2 <= len(model_names) <= 4:
        raise ValueError('Kod arenası için 2–4 model seç')
    projects = []
    for index, name in enumerate(model_names):
        runtime.check(job['id'])
        project = runtime.store.create_project(f'Arena {job["id"][:6]} · {index + 1}')
        config = dict(model_for(runtime.store, 'kod'), model=name)
        runtime.store.event(job['id'], f'Aday {index + 1} · {name}')
        result = agent_job(runtime, {'id': job['id'], 'payload': {'project_id': project, 'role': 'kod', 'config': config, 'prompt': data['prompt'] + '\nÇalışan dosyalar oluştur ve test komutlarını gerçekten çalıştır. Sonuçta nelerin doğrulandığını bildir.'}})
        projects.append({'project_id': project, 'model': name, 'result': result['answer'], 'actual_commands': result.get('commands', [])})
    config = dict(model_for(runtime.store, 'kalite'), model=data.get('judge') or model_names[0])
    judgment = model_message(config, [{'role': 'system', 'content': 'Aday sonuçlarını bildirilen gerçek test kanıtlarına ve gereksinimlere göre değerlendir. Yalnızca actual_commands içindeki gerçek komut sonuçlarını test kanıtı say. Boşsa çalıştırılmış test yoktur. En iyi adayın proje kimliğini ve gerekçesini Türkçe yaz.'}, {'role': 'user', 'content': json.dumps({'request': data['prompt'], 'candidates': projects}, ensure_ascii=False)}], runtime.key(config.get('provider', 'ollama')))
    target = output_path(runtime.store, job['id'] + '-arena.md')
    target.write_text(judgment.get('content', ''), encoding='utf-8')
    return {'answer': judgment.get('content'), 'candidates': projects, 'artifacts': [target.name]}


def media_tool(runtime, job):
    data = job['payload']
    source = output_path(runtime.store, data['file'])
    operation = data['operation']
    folder = runtime.store.root / 'temp' / job['id']
    folder.mkdir(parents=True, exist_ok=True)
    suffix = '.mp4'
    arguments = ['-i', str(source)]
    if operation == 'cut':
        start, duration = float(data['start']), float(data['duration'])
        if start < 0 or duration <= 0:
            raise ValueError('Başlangıç pozitif, süre sıfırdan büyük olmalı')
        arguments = ['-ss', str(start), '-i', str(source), '-t', str(duration), '-c:v', 'libx264', '-c:a', 'aac']
    elif operation == 'compress':
        arguments += ['-c:v', 'libx264', '-crf', '28', '-preset', 'fast', '-c:a', 'aac', '-b:a', '128k']
    elif operation == 'audio':
        suffix = '.wav'
        arguments += ['-vn', '-ar', '44100', '-ac', '2']
    elif operation == 'resize':
        width, height = int(data['width']), int(data['height'])
        if not 16 <= width <= 8192 or not 16 <= height <= 8192:
            raise ValueError('Boyutlar 16–8192 piksel olmalı')
        suffix = '.png'
        arguments += ['-vf', f'scale={width}:{height}:force_original_aspect_ratio=decrease', '-frames:v', '1']
    elif operation == 'pitch':
        suffix = '.wav'
        semitones = float(data.get('semitones', 0))
        if not -12 <= semitones <= 12:
            raise ValueError('Perde değişimi -12 ile 12 arasında olmalı')
        ratio = 2 ** (semitones / 12)
        arguments += ['-vn', '-af', f'aresample=44100,asetrate=44100*{ratio},atempo={1/ratio}']
    elif operation == 'ocr':
        import shutil
        if not shutil.which('tesseract'):
            raise ValueError('OCR için Tesseract kurulu olmalı')
        target = folder / 'ocr'
        result = runtime.run_process(job['id'], ['tesseract', str(source), str(target), '-l', data.get('language', 'tur+eng')], folder)
        if result['returncode']:
            raise ValueError(result['output'])
        final = output_path(runtime.store, job['id'] + '-ocr.txt')
        target.with_suffix('.txt').replace(final)
        return {'artifacts': [final.name]}
    else:
        raise ValueError('Bilinmeyen medya işlemi')
    temporary = folder / ('result' + suffix)
    ffmpeg(runtime, job, arguments + [str(temporary)])
    probe(temporary)
    target = output_path(runtime.store, job['id'] + '-' + operation + suffix)
    temporary.replace(target)
    return {'artifacts': [target.name]}


def subtitle(runtime, job):
    from faster_whisper import WhisperModel
    data = job['payload']
    source = output_path(runtime.store, data['file'])
    model = WhisperModel(runtime.store.setting('engines', {}).get('whisper_model', 'base'), device='cpu', compute_type='int8')
    segments, _ = model.transcribe(str(source), language=data.get('language', 'tr'))
    def stamp(seconds):
        milliseconds = round(seconds * 1000)
        hours, remainder = divmod(milliseconds, 3600000)
        minutes, remainder = divmod(remainder, 60000)
        seconds, milliseconds = divmod(remainder, 1000)
        return f'{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}'
    parts = []
    for index, segment in enumerate(segments, 1):
        runtime.check(job['id'])
        text = segment.text.strip()
        if data.get('target_language'):
            config = model_for(runtime.store, 'ceviri')
            answer = model_message(config, [{'role': 'system', 'content': f'Metni {data["target_language"]} diline çevir. Yalnızca çeviriyi yaz.'}, {'role': 'user', 'content': text}], runtime.key(config.get('provider', 'ollama')))
            text = answer.get('content', text)
        parts.append(f'{index}\n{stamp(segment.start)} --> {stamp(segment.end)}\n{text}\n')
    target = output_path(runtime.store, job['id'] + '.srt')
    target.write_text('\n'.join(parts), encoding='utf-8')
    return {'artifacts': [target.name]}
