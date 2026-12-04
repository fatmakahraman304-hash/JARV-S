import json
import sqlite3
import time
import uuid
from pathlib import Path


class ScopedConnection(sqlite3.Connection):
    """Complete the transaction and release SQLite handles at scope exit."""
    def __exit__(self,kind,value,traceback):
        try:return super().__exit__(kind,value,traceback)
        finally:self.close()


class Store:
    def __init__(self, root, recover=True):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        legacy=self.root/'umay.sqlite3'
        self.database = legacy if legacy.exists() else self.root/'workspace.sqlite3'
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                    payload TEXT NOT NULL, result TEXT, error TEXT, created REAL NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS job_restarts (source_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, message TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, action TEXT NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                    due REAL NOT NULL, interval_seconds REAL NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, last_job TEXT
                );
                CREATE TABLE IF NOT EXISTS reminders (id TEXT PRIMARY KEY, text TEXT NOT NULL, due REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0);
            ''')
            if 'root_path' not in {row['name'] for row in db.execute('PRAGMA table_info(projects)')}:
                db.execute('ALTER TABLE projects ADD COLUMN root_path TEXT')
        if recover:
            self.recover_jobs()

    def recover_jobs(self):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='interrupted', error='Uygulama yeniden başlatıldı. Görevi inceleyip yeniden oluştur.', updated=? WHERE status IN ('running','waiting')", (time.time(),))
            db.execute("UPDATE approvals SET status='expired' WHERE status='pending'")

    def connect(self):
        db = sqlite3.connect(self.database, timeout=30, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def setting(self, key, default=None):
        with self.connect() as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    def set_setting(self, key, value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, json.dumps(value, ensure_ascii=False)))

    def rows(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def execute(self, sql, args=()):
        with self.connect() as db:
            db.execute(sql, args)

    def event(self, job_id, message):
        self.execute('INSERT INTO events(job_id,message,created) VALUES (?,?,?)', (job_id, str(message)[:12000], time.time()))

    def create_job(self, kind, payload):
        identifier = uuid.uuid4().hex
        now = time.time()
        self.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)', (identifier, kind, 'queued', json.dumps(payload, ensure_ascii=False), None, None, now, now))
        self.event(identifier, 'Görev sıraya alındı')
        return identifier

    def job(self, identifier):
        rows = self.rows('SELECT * FROM jobs WHERE id=?', (identifier,))
        if not rows:
            raise ValueError('Görev bulunamadı')
        row = rows[0]
        row['payload'] = json.loads(row['payload'])
        row['result'] = json.loads(row['result']) if row['result'] else None
        return row

    def update_job(self, identifier, status, result=None, error=None):
        self.execute('UPDATE jobs SET status=?,result=?,error=?,updated=? WHERE id=?', (status, json.dumps(result, ensure_ascii=False) if result is not None else None, error, time.time(), identifier))

    def project(self, identifier):
        rows = self.rows('SELECT * FROM projects WHERE id=?', (identifier,))
        if not rows:
            raise ValueError('Proje bulunamadı')
        path = Path(rows[0]['root_path']) if rows[0].get('root_path') else self.root / 'projects' / identifier
        if rows[0].get('root_path') and not path.is_dir():
            raise ValueError('Seçilen proje klasörü artık mevcut değil')
        path.mkdir(parents=True, exist_ok=True)
        return path

    def create_project(self, name, root_path=None):
        selected = Path(root_path).expanduser().resolve() if root_path else None
        if selected and not selected.is_dir():
            raise ValueError('Mevcut bir proje klasörünü seç')
        identifier = uuid.uuid4().hex
        self.execute('INSERT INTO projects(id,name,created,root_path) VALUES (?,?,?,?)', (identifier, str(name).strip()[:100] or 'Yeni proje', time.time(), str(selected) if selected else None))
        self.project(identifier)
        return identifier

    def resolve(self, project_id, relative):
        root = self.project(project_id).resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or path == root:
            raise ValueError('Dosya yolu proje içinde olmalı')
        return path

    def search(self, query):
        terms = list(dict.fromkeys(str(query).lower().split()))[:12]
        documents = self.rows('SELECT * FROM documents')
        scored = [(sum(row['content'].lower().count(term) for term in terms), row) for row in documents]
        scored.sort(key=lambda item: item[0], reverse=True)
        return [dict(title=row['title'], content=row['content'][:6000]) for score, row in scored[:4] if score]

    def schedule(self, title, kind, payload, due, interval_seconds=0):
        if due <= time.time() or not 0 <= interval_seconds <= 366 * 86400:
            raise ValueError('Geçerli gelecek zaman ve tekrar aralığı gerekli')
        identifier = uuid.uuid4().hex
        self.execute('INSERT INTO schedules VALUES (?,?,?,?,?,?,1,NULL)', (identifier, title[:150], kind, json.dumps(payload, ensure_ascii=False), due, interval_seconds))
        return identifier

    def enqueue_due(self):
        now = time.time()
        created = []
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute('SELECT * FROM schedules WHERE enabled=1 AND due<=?', (now,)).fetchall():
                identifier = uuid.uuid4().hex
                db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)', (identifier, row['kind'], 'queued', row['payload'], None, None, now, now))
                interval = row['interval_seconds']
                next_due = row['due'] + ((int((now - row['due']) / interval) + 1) * interval) if interval else row['due']
                db.execute('UPDATE schedules SET due=?,enabled=?,last_job=? WHERE id=?', (next_due, int(interval > 0), identifier, row['id']))
                created.append(identifier)
        return created

    def restart_job(self, source_id, acknowledged=False):
        now=time.time()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT job_id FROM job_restarts WHERE source_id=?',(source_id,)).fetchone()
            if previous:
                return previous['job_id']
            source=db.execute('SELECT * FROM jobs WHERE id=?',(source_id,)).fetchone()
            if not source:
                raise ValueError('Görev bulunamadı')
            if source['status'] not in ('failed','cancelled','interrupted'):
                raise ValueError('Yalnızca hata alan, durdurulan veya kesilen görev yeniden başlatılabilir')
            payload=json.loads(source['payload'])
            if not isinstance(payload,dict):
                raise ValueError('Görevin kayıtlı parametreleri geçersiz')
            external=source['kind'] in ('youtube_upload','youtube_metadata','exchange_order','budget_order') or (source['kind']=='pipeline' and payload.get('auto_publish'))
            if external and not acknowledged:
                raise ValueError('Önce yayın veya borsa hesabındaki son işlem sonucunu kontrol edip yeniden başlatmayı onayla')
            identifier=uuid.uuid4().hex
            payload=dict(payload,retry_of=source_id)
            # A retry is a new operation, not the original transport request.
            payload.pop('_request_id',None)
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',(identifier,source['kind'],'queued',json.dumps(payload,ensure_ascii=False),None,None,now,now))
            db.execute('INSERT INTO job_restarts VALUES (?,?,?)',(source_id,identifier,now))
            db.execute('INSERT INTO events(job_id,message,created) VALUES (?,?,?)',(identifier,'Önceki görevden yeniden başlatıldı: '+source_id,now))
            db.execute('INSERT INTO events(job_id,message,created) VALUES (?,?,?)',(source_id,'Yeni deneme oluşturuldu: '+identifier,now))
        return identifier
