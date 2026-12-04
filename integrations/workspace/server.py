"""FRIDAY local application server, bound to loopback only."""
import json
import mimetypes
import os
import secrets
import sys
import time
import threading
import uuid
import webbrowser
import zipfile
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from .engine.store import Store
from .engine.runtime import Runtime
from .engine.services import http_json, model_message, diagnostics, check_dependencies, ollama_base
from .engine.media import output_path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('FRIDAY_PORT', '8765'))
DATA_ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else ROOT
DATA = Path(os.environ.get('FRIDAY_DATA_DIR', str(DATA_ROOT / 'data')))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, store, runtime_factory=Runtime, handler=None):
        from .engine.session import ServerLease
        self.lease = ServerLease(store.root)
        self.lease.acquire()
        try:
            super().__init__(address, handler or Handler)
            self.lease.publish(self.server_port)
            store.recover_jobs()
            self.store = store
            self.runtime = runtime_factory(store)
            self.token = secrets.token_urlsafe(32)
            self.recording_sessions = {}
            self.recording_lock = threading.Lock()
            self.runtime.start()
        except BaseException:
            self.server_close()
            raise

    def server_close(self):
        runtime = getattr(self, 'runtime', None)
        if runtime:
            runtime.stop()
        if getattr(self, 'socket', None):
            super().server_close()
        lease = getattr(self, 'lease', None)
        if lease:
            lease.close()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'dist'), **kwargs)

    def log_message(self, fmt, *args):
        # Avoid logging API tokens embedded in download URLs.
        sys.stderr.write(f'{self.command} {urlparse(self.path).path}\n')

    def end_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        super().end_headers()

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        port = self.server.server_port
        host = self.headers.get('Host', '')
        origin = self.headers.get('Origin')
        hosts = (f'127.0.0.1:{port}', f'localhost:{port}')
        return host in hosts and (not origin or origin in tuple('http://' + item for item in hosts))

    def authorized(self):
        supplied = self.headers.get('X-FRIDAY-Token') or parse_qs(urlparse(self.path).query).get('token', [''])[0]
        return self.valid_host() and secrets.compare_digest(supplied, self.server.token)

    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path
        if not self.valid_host():
            return self.reply(403, {'error': 'Bu sunucu yalnızca yerel adresten kullanılabilir'})
        if route == '/api/bootstrap':
            return self.reply(200, {'token': self.server.token, 'version': 'FRIDAY-1'})
        if not route.startswith('/api/'):
            try:
                return super().do_GET()
            except (BrokenPipeError, ConnectionResetError):
                return
        if not self.authorized():
            return self.reply(403, {'error': 'Oturumu yenile'})
        try:
            self.get_api(route, parse_qs(parsed.query))
        except (ValueError, KeyError, OSError) as error:
            self.reply(400, {'error': str(error)})
        except Exception as error:
            self.reply(500, {'error': str(error)})

    def get_api(self, route, query):
        store = self.server.store
        runtime = self.server.runtime
        if route == '/api/state':
            jobs = store.rows('SELECT id,kind,status,result,error,created,updated,payload FROM jobs ORDER BY created DESC LIMIT 100')
            artifact_projects = {}
            for job in jobs:
                payload=json.loads(job.pop('payload'))
                payload=payload if isinstance(payload,dict) else {}
                job['label']=str(payload.get('prompt') or payload.get('topic') or payload.get('title') or job['kind'])[:100]
                job['project_id']=payload.get('project_id')
                job['role']=payload.get('role')
                job['phase'] = runtime.phases.get(job['id'])
                job['result'] = json.loads(job['result']) if job['result'] else None
                if job['project_id'] and isinstance(job['result'],dict):
                    for name in job['result'].get('artifacts',[]):
                        artifact_projects.setdefault(name,job['project_id'])
            pending = store.rows("SELECT * FROM approvals WHERE status='pending'")
            for approval in pending:
                approval['action'] = json.loads(approval['action'])
            outputs = store.root / 'outputs'
            artifacts=[]
            if outputs.exists():
                for path in outputs.iterdir():
                    try:
                        if path.is_file() and not path.name.endswith('.part'):
                            details=path.stat()
                            artifacts.append({'name':path.name,'size':details.st_size,'modified':details.st_mtime,'path':str(path),'project_id':artifact_projects.get(path.name)})
                    except FileNotFoundError:
                        continue
            self.reply(200, {'jobs': jobs, 'approvals': pending, 'projects': store.rows('SELECT * FROM projects ORDER BY created DESC'), 'artifacts': artifacts,
                             'reminders': store.rows('SELECT * FROM reminders ORDER BY due'), 'documents': store.rows('SELECT id,title,length(content) AS size FROM documents'),
                             'memory': store.setting('memory', ''), 'memory_initialized': store.setting('memory', None) is not None, 'engines': store.setting('engines', {}), 'model': store.setting('model', None), 'exchange': store.setting('exchange', {'id':'binance','sandbox':True}),
                             'thermal': store.setting('thermal', {}), 'thermal_status': store.setting('thermal_status', {}), 'connection_checks':[dict(json.loads(row['value']),provider_id=row['key'].removeprefix('connection.')) for row in store.rows("SELECT key,value FROM settings WHERE key LIKE 'connection.%'")], 'providers': store.setting('providers', []), 'routing': store.setting('routing', {}), 'channels': store.setting('channels', []), 'schedules': store.rows('SELECT * FROM schedules ORDER BY due'), 'approved_tools': sorted(runtime.approved_tools), 'full_access_until': runtime.full_access_until, 'full_access_enabled':runtime.full_access_enabled, 'youtube_connected': (store.root / 'youtube-token.json').exists(), 'has_youtube_client': bool(store.setting('youtube_client'))})
        elif route == '/api/catalog':
            from .engine.features import SPECIALISTS
            self.reply(200, {'agents': [{'id': key, 'name': name, 'instructions': instructions} for key, name, instructions in SPECIALISTS]})
        elif route == '/api/logs':
            self.reply(200, {'events': store.rows('SELECT * FROM events ORDER BY seq DESC LIMIT 300')})
        elif route == '/api/channel-analysis':
            self.reply(200, store.setting('analysis.' + query['id'][0], {}))
        elif route == '/api/job':
            identifier = query['id'][0]
            self.reply(200, {'job': store.job(identifier), 'events': store.rows('SELECT * FROM events WHERE job_id=? ORDER BY seq', (identifier,))})
        elif route == '/api/diagnostics':
            self.reply(200, {**diagnostics(store.root), 'dependencies': check_dependencies()})
        elif route == '/api/models':
            base = ollama_base(store.setting('engines', {}))
            self.reply(200, {'installed': http_json(base + '/api/tags', timeout=10).get('models', []), 'running': http_json(base + '/api/ps', timeout=10).get('models', [])})
        elif route == '/api/files':
            root = store.project(query['project'][0])
            files = [str(path.relative_to(root)) for path in root.rglob('*') if path.is_file() and path.resolve().is_relative_to(root) and '.git' not in path.relative_to(root).parts][:1000]
            self.reply(200, {'files': files})
        elif route == '/api/file':
            path = store.resolve(query['project'][0], query['path'][0])
            if path.stat().st_size > 250000:
                raise ValueError('Metin önizlemesi için dosya 250 KB altında olmalı')
            self.reply(200, {'content': path.read_text(encoding='utf-8')})
        elif route == '/api/artifact':
            self.send_file(output_path(store, query['name'][0]))
        elif route == '/api/project-zip':
            identifier = query['id'][0]
            root = store.project(identifier)
            archive = store.root / (identifier + '.zip')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
                for path in root.rglob('*'):
                    if path.is_file() and path.resolve().is_relative_to(root):
                        output.write(path, str(path.relative_to(root)))
            self.send_file(archive)
        elif route == '/api/exchange':
            from .engine.finance import exchange
            client = exchange(runtime)
            if query.get('balance'):
                self.reply(200, {'balances': client.fetch_balance().get('total', {})})
            else:
                result = client.fetch_ticker(query.get('symbol', ['BTC/USDT'])[0])
                self.reply(200, {key: result.get(key) for key in ('symbol', 'last', 'bid', 'ask', 'timestamp')})
        elif route == '/api/youtube':
            from .engine.jobs import youtube_service
            result = youtube_service(store).channels().list(part='snippet,statistics,contentDetails', mine=True).execute()
            self.reply(200, result)
        else:
            self.reply(404, {'error': 'Yol bulunamadı'})

    def send_file(self, path):
        if not path.is_file():
            raise ValueError('Dosya bulunamadı')
        self.send_response(200)
        self.send_header('Content-Type', mimetypes.guess_type(str(path))[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(path.stat().st_size))
        self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + __import__('urllib.parse', fromlist=['quote']).quote(path.name))
        self.end_headers()
        with path.open('rb') as source:
            while chunk := source.read(1024 * 1024):
                self.wfile.write(chunk)

    def do_POST(self):
        if not self.authorized():
            return self.reply(403, {'error': 'Geçersiz yerel oturum'})
        route = urlparse(self.path).path
        try:
            length = int(self.headers.get('Content-Length', 0))
            if not 0 <= length <= 64 * 1024 * 1024:
                return self.reply(413, {'error': '64 MB yükleme sınırı aşıldı'})
            if route == '/api/upload':
                return self.upload(length)
            if route == '/api/recording-chunk':
                return self.recording_chunk(length)
            if not self.headers.get('Content-Type', '').startswith('application/json'):
                return self.reply(415, {'error': 'JSON gerekli'})
            data = json.loads(self.rfile.read(length)) if length else {}
            self.post_api(route, data)
        except (ValueError, KeyError, TypeError, OSError, ImportError) as error:
            self.reply(400, {'error': str(error)})
        except BrokenPipeError:
            pass
        except Exception as error:
            self.reply(500, {'error': str(error)})

    def recording_chunk(self, length):
        query = parse_qs(urlparse(self.path).query)
        identifier = query['id'][0]
        sequence = int(query['sequence'][0])
        if sequence < 0:
            raise ValueError('Kayıt parçasının sırası geçersiz')
        with self.server.recording_lock:
            session = self.server.recording_sessions.get(identifier)
            if not session or session.get('completed'):
                raise ValueError('Kayıt oturumu etkin değil')
            if sequence > session['sequence']:
                raise ValueError('Kayıt parçasının sırası hatalı')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError('Kayıt parçası kesildi')
            if sequence == session['sequence']:
                with session['path'].open('r+b') as output:
                    output.seek(0,2)
                    initial_size=output.tell()
                    try:
                        output.write(data)
                        output.flush()
                    except OSError:
                        output.truncate(initial_size)
                        raise
                session['sequence'] += 1
        self.reply(200, {'sequence':session['sequence']})

    def upload(self, length):
        query = parse_qs(urlparse(self.path).query)
        name = Path(query.get('name', ['file'])[0].replace('\\', '/')).name
        store = self.server.store
        if query.get('project'):
            path = store.resolve(query['project'][0], name)
            if path.exists():
                raise ValueError('Bu isimde dosya var. Yeniden adlandırıp yükle.')
        else:
            path = output_path(store, uuid.uuid4().hex[:8] + '-' + name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name('.upload-' + uuid.uuid4().hex)
        try:
            with temporary.open('wb') as output:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError('Yükleme kesildi')
                    output.write(chunk)
                    remaining -= len(chunk)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        self.reply(200, {'name': path.name})

    def post_api(self, route, data):
        store = self.server.store
        runtime = self.server.runtime
        if route == '/api/open-file':
            import subprocess
            path=output_path(store,data['name'])
            if not path.is_file():
                raise ValueError('Dosya bulunamadı')
            if os.name=='nt':
                if data.get('folder'):
                    subprocess.Popen(['explorer','/select,',str(path)])
                else:
                    os.startfile(str(path))
            else:
                command='open' if sys.platform=='darwin' else 'xdg-open'
                with (store.root/'open-file.log').open('ab') as log:
                    subprocess.Popen([command,str(path.parent if data.get('folder') else path)],stdout=log,stderr=log)
                store.event(None,'Dosyayı açma isteği gönderildi; işletim sistemi çıktısı open-file.log dosyasında')
            return self.reply(200,{'requested':True})
        if route == '/api/recording-start':
            identifier = uuid.uuid4().hex
            path = output_path(store, '.capture-' + identifier + '.part')
            path.touch()
            extension = '.mp4' if 'mp4' in data.get('mime_type','') else '.webm'
            with self.server.recording_lock:
                self.server.recording_sessions[identifier] = {'path':path,'sequence':0,'extension':extension}
            return self.reply(200, {'id':identifier})
        if route == '/api/recording-finish':
            with self.server.recording_lock:
                session = self.server.recording_sessions.get(data['id'])
                if not session:
                    raise ValueError('Kayıt oturumu bulunamadı')
                if not session.get('completed'):
                    if session['sequence'] != int(data['chunks']):
                        raise ValueError('Kayıt parçaları henüz tamamlanmadı')
                    name = 'workspace-ekran-' + data['id'] + session['extension']
                    session['path'].replace(output_path(store,name))
                    session['completed'] = name
            return self.reply(200, {'name':session['completed']})
        if route == '/api/chat':
            config = {'endpoint': data['endpoint'], 'model': data['model']}
            key = self.headers.get('Authorization', '').removeprefix('Bearer ')
            active=store.setting('model',{})
            if not key and config=={'endpoint':active.get('endpoint'),'model':active.get('model')}:
                key=runtime.key(active.get('provider','ollama'))
            reply = model_message(config, data['messages'], key)
            return self.reply(200, {'choices': [{'message': reply}]})
        if route == '/api/config':
            if 'model' in data and data['model']!=store.setting('model',None):
                store.execute("DELETE FROM settings WHERE key='connection.default'")
            for key in ('model', 'engines', 'memory', 'youtube_client', 'chat_backup', 'exchange', 'routing', 'channels', 'thermal'):
                if key in data:
                    store.set_setting(key, data[key])
            for secret in ('exchange_key', 'exchange_secret'):
                if secret in data:
                    runtime.keys[secret] = data[secret]
            if data.get('key') or data.get('clear_key') is True:
                provider=data.get('provider','ollama')
                if runtime.keys.get(provider,'')!=data.get('key',''):
                    store.execute('DELETE FROM settings WHERE key=?',('connection.'+provider,))
                    if store.setting('model',{}).get('provider','ollama')==provider:
                        store.execute("DELETE FROM settings WHERE key='connection.default'")
                runtime.keys[provider] = data.get('key','')
            return self.reply(200, {'saved': True})
        if route == '/api/backup':
            return self.reply(200, {'chats': store.setting('chat_backup', [])})
        if route == '/api/project':
            return self.reply(200, {'id': store.create_project(data['name'], data.get('root_path'))})
        if route == '/api/job':
            allowed = {'friday_tool', 'agent', 'improve', 'comfy', 'render', 'pipeline', 'youtube_auth', 'youtube_upload', 'model_pull', 'model_profile', 'tts', 'transcribe', 'train', 'voice_clone', 'debate', 'exchange_order', 'auto', 'arena', 'media_tool', 'subtitle', 'channel_analysis', 'backup', 'file_action', 'youtube_metadata', 'import_media', 'budget_order', 'voice_conversation', 'learn', 'quality_report'}
            if data['kind'] not in allowed:
                raise ValueError('Geçersiz görev türü')
            payload=data.get('payload',{})
            if not isinstance(payload,dict):
                raise ValueError('Görev parametreleri JSON nesnesi olmalı')
            return self.reply(200, {'id': runtime.submit(data['kind'], payload)})
        if route == '/api/job-restart':
            return self.reply(200,{'id':runtime.restart(data['id'],data.get('acknowledged') is True)})
        if route == '/api/provider-test':
            from .engine.services import check_model_connection
            return self.reply(200,check_model_connection(runtime,data.get('id','default')))
        if route == '/api/cancel':
            runtime.cancel(data['id'])
            return self.reply(200, {'cancelled': True})
        if route == '/api/approve':
            runtime.approve(data['id'], data['allowed'] is True, data.get('always') is True)
            return self.reply(200, {'saved': True})
        if route == '/api/provider':
            identifier = data.get('id') or uuid.uuid4().hex
            fields = ('name', 'endpoint', 'model', 'enabled')
            provider = {key: data[key] for key in fields if key in data}
            if not provider.get('endpoint') or not provider.get('model'):
                raise ValueError('API adresi ve model adı gerekli')
            if urlparse(provider['endpoint']).scheme not in ('http', 'https'):
                raise ValueError('Geçerli API adresi gerekli')
            provider['id'] = identifier
            previous=next((item for item in store.setting('providers',[]) if item['id']==identifier),None)
            if previous!=provider or (data.get('key') and runtime.key(identifier)!=data['key']) or data.get('clear_key'):
                store.execute('DELETE FROM settings WHERE key=?',('connection.'+identifier,))
            providers = [item for item in store.setting('providers', []) if item['id'] != identifier]
            providers.append(provider)
            store.set_setting('providers', providers)
            if data.get('key') or data.get('clear_key') is True:
                runtime.keys[identifier] = data.get('key','')
            return self.reply(200, {'id': identifier})
        if route == '/api/provider-delete':
            store.set_setting('providers', [item for item in store.setting('providers', []) if item['id'] != data['id']])
            runtime.keys.pop(data['id'], None)
            return self.reply(200, {'saved': True})
        if route == '/api/schedule':
            kinds = {'pipeline', 'channel_analysis', 'agent', 'auto', 'backup', 'budget_order'}
            if data['kind'] not in kinds:
                raise ValueError('Bu görev türü planlanamaz')
            payload = data.get('payload', {})
            if data['kind'] == 'budget_order':
                import hashlib
                key = runtime.keys.get('exchange_key')
                if not key:
                    raise ValueError('Önce borsa API hesabını bağla')
                payload = dict(payload, exchange_config=store.setting('exchange', {'id':'binance','sandbox':True}), account_fingerprint=hashlib.sha256(key.encode()).hexdigest())
            identifier = store.schedule(data['title'], data['kind'], payload, float(data['due']), float(data.get('interval_seconds', 0)))
            runtime.wake.set()
            return self.reply(200, {'id': identifier})
        if route == '/api/schedule-toggle':
            store.execute('UPDATE schedules SET enabled=? WHERE id=?', (int(data['enabled'] is True), data['id']))
            return self.reply(200, {'saved': True})
        if route == '/api/permissions-reset':
            runtime.approved_tools.clear()
            runtime.full_access_until = 0
            runtime.full_access_enabled = False
            return self.reply(200, {'saved': True})
        if route == '/api/authority':
            runtime.full_access_enabled = data.get('enabled') is True
            runtime.full_access_until = 0
            return self.reply(200, {'enabled':runtime.full_access_enabled,'until':runtime.full_access_until})
        if route == '/api/document':
            if len(data['content']) > 500000:
                raise ValueError('Belge 500 bin karakter sınırını geçti')
            store.execute('INSERT INTO documents VALUES (?,?,?)', (uuid.uuid4().hex, data['title'][:200], data['content']))
            return self.reply(200, {'saved': True})
        if route == '/api/document-delete':
            store.execute('DELETE FROM documents WHERE id=?', (data['id'],))
            return self.reply(200, {'deleted': True})
        if route == '/api/reminder':
            due = float(data['due'])
            if due <= time.time():
                raise ValueError('Hatırlatma zamanı gelecekte olmalı')
            store.execute('INSERT INTO reminders VALUES (?,?,?,0)', (uuid.uuid4().hex, data['text'][:2000], due))
            return self.reply(200, {'saved': True})
        if route == '/api/reminder-done':
            store.execute('UPDATE reminders SET done=1 WHERE id=?', (data['id'],))
            return self.reply(200, {'saved': True})
        if route == '/api/model-load':
            base = ollama_base(store.setting('engines', {}))
            result = http_json(base + '/api/generate', {'model': data['model'], 'keep_alive': '5m' if data.get('load') else 0, 'stream': False})
            return self.reply(200, result)
        if route == '/api/engine-test':
            engines = store.setting('engines', {})
            key = data['engine']
            if key not in ('comfy', 'music'):
                raise ValueError('Geçersiz motor')
            result = http_json(engines.get(key, 'http://127.0.0.1:8188').rstrip('/') + '/system_stats', timeout=10)
            return self.reply(200, result)
        self.reply(404, {'error': 'Yol bulunamadı'})


if __name__ == '__main__':
    from .engine.session import ExistingInstance
    try:
        server = Server(('127.0.0.1', PORT), Store(DATA,recover=False))
    except ExistingInstance as existing:
        if existing.port and not os.environ.get('FRIDAY_NO_BROWSER'):
            webbrowser.open(f'http://127.0.0.1:{existing.port}')
        raise SystemExit(str(existing)) from None
    url = f'http://127.0.0.1:{PORT}'
    print(f'FRIDAY 3 hazır: {url}\nVeri klasörü: {DATA.resolve()}\nKapatmak için Ctrl+C', flush=True)
    if not os.environ.get('FRIDAY_NO_BROWSER'):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
