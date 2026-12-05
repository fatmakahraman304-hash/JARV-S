import json
import os
import signal
import subprocess
import threading
import time
import uuid


class Cancelled(Exception):
    pass


class Runtime:
    def __init__(self, store):
        self.store = store
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self.cancel_events = {}
        self.lock = threading.Lock()
        self.keys = {}
        self.phases = {}
        self.started_at = time.monotonic()
        self.health_lock = threading.Lock()
        self.heartbeats = {}
        self.full_access_until = 0
        self.full_access_enabled = False
        self.approved_tools = set()
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.clock = threading.Thread(target=self.tick, daemon=True)

    def start(self):
        self.worker.start()
        self.clock.start()

    def stop(self):
        self.stopping.set()
        with self.lock:
            for event in self.cancel_events.values():
                event.set()
        self.wake.set()

    def heartbeat(self, component, error=None):
        now = time.monotonic()
        with self.health_lock:
            previous = self.heartbeats.get(component, {})
            self.heartbeats[component] = {
                'at': now, 'last_success': previous.get('last_success') if error else now,
                'failures': previous.get('failures', 0) + int(error is not None),
                'consecutive_failures': previous.get('consecutive_failures', 0) + 1 if error else 0,
                # Never expose raw exception text, URLs, paths or credentials.
                'error': type(error).__name__ if error else '',
            }
            return self.heartbeats[component]['consecutive_failures']

    def health(self):
        now = time.monotonic()
        with self.health_lock:
            beats = {key: dict(value) for key, value in self.heartbeats.items()}
        components = {}
        for key, thread in (('queue', self.worker), ('clock', self.clock)):
            beat = beats.get(key, {})
            age = now - beat['at'] if beat else None
            state = 'stopped' if self.stopping.is_set() else 'degraded' if (not thread.is_alive() or beat.get('error') or (age is not None and age > 90)) else 'starting' if not beat else 'healthy'
            components[key] = {'state': state, 'alive': thread.is_alive(),
                               'heartbeat_age_seconds': round(age, 2) if age is not None else None,
                               'failures': beat.get('failures', 0), 'error': beat.get('error', '')}
        state = 'stopped' if self.stopping.is_set() else 'degraded' if any(c['state'] == 'degraded' for c in components.values()) else 'starting' if any(c['state'] == 'starting' for c in components.values()) else 'healthy'
        return {'state': state, 'uptime_seconds': round(max(0, now - self.started_at), 2), 'components': components}

    def key(self, provider):
        return self.keys.get(provider, '')

    def phase(self, job_id, name):
        self.phases[job_id] = name

    def check(self, job_id):
        if self.stopping.is_set() or self.cancel_events.get(job_id, threading.Event()).is_set():
            raise Cancelled('Görev durduruldu')

    def submit(self, kind, payload):
        identifier = self.store.create_job(kind, payload)
        self.wake.set()
        return identifier

    def restart(self, source_id, acknowledged=False):
        identifier=self.store.restart_job(source_id,acknowledged)
        self.wake.set()
        return identifier

    def cancel(self, identifier):
        with self.lock:
            job = self.store.job(identifier)
            if job['status'] in ('completed', 'failed', 'cancelled', 'interrupted'):
                return
            if job['status'] == 'queued':
                self.store.update_job(identifier, 'cancelled')
            else:
                self.cancel_events.setdefault(identifier, threading.Event()).set()
        self.wake.set()

    def approve(self, identifier, allowed, always=False):
        with self.store.connect() as db:
            row = db.execute('SELECT * FROM approvals WHERE id=?', (identifier,)).fetchone()
            if not row or row['status'] != 'pending':
                raise ValueError('Onay isteği artık etkin değil')
            db.execute('UPDATE approvals SET status=? WHERE id=?', ('approved' if allowed else 'denied', identifier))
            if allowed and always:
                self.approved_tools.add(json.loads(row['action'])['tool'])
        self.wake.set()

    def permission(self, job_id, name, arguments, required=True):
        self.check(job_id)
        if not required or self.full_access_enabled or time.time() < self.full_access_until or name in self.approved_tools:
            return True
        identifier = uuid.uuid4().hex
        self.store.execute('INSERT INTO approvals VALUES (?,?,?,?,?)', (identifier, job_id, json.dumps({'tool': name, 'arguments': arguments}, ensure_ascii=False), 'pending', time.time()))
        self.store.update_job(job_id, 'waiting')
        self.phase(job_id, 'permission')
        self.store.event(job_id, name + ' için onay bekleniyor')
        try:
            while True:
                self.check(job_id)
                row = self.store.rows('SELECT status FROM approvals WHERE id=?', (identifier,))[0]
                if row['status'] != 'pending':
                    return row['status'] == 'approved'
                self.wake.wait(.3)
                self.wake.clear()
        finally:
            self.store.execute("UPDATE approvals SET status='expired' WHERE id=? AND status='pending'", (identifier,))
            self.store.update_job(job_id, 'running')

    def run_process(self, job_id, arguments, cwd, timeout=180, stdin=None):
        self.check(job_id)
        self.phase(job_id, 'execute')
        self.store.event(job_id, 'Çalıştırılıyor: ' + ' '.join(map(str, arguments))[:2000])
        # A file keeps verbose compiler output from blocking a pipe or exhausting RAM.
        log = self.store.root / (job_id + '.process.log')
        with log.open('wb') as output:
            kwargs = {'start_new_session': True} if os.name != 'nt' else {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
            # The captured log is decoded as UTF-8 below. Python children must
            # use the same encoding, including when FRIDAY starts via pythonw
            # on a Turkish Windows locale. Do not mutate the parent's env.
            env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
            process = subprocess.Popen(arguments, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, **kwargs)
            try:
                if stdin is not None:
                    process.stdin.write(stdin.encode())
                    process.stdin.close()
                started = time.monotonic()
                while process.poll() is None:
                    self.check(job_id)
                    if time.monotonic() - started > timeout:
                        raise TimeoutError('İşlem süre sınırına ulaştı')
                    self.stopping.wait(.15)
            except BaseException:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait(timeout=10)
                raise
        with log.open('rb') as output:
            offset = max(0, log.stat().st_size - 24000)
            output.seek(offset)
            raw = output.read()
            if offset:
                # The bounded tail may begin inside one UTF-8 character.
                while raw and raw[0] & 0xC0 == 0x80:
                    raw = raw[1:]
            text = raw.decode('utf-8', 'replace')
        self.store.event(job_id, f'Çıkış kodu {process.returncode}\n{text}')
        return {'returncode': process.returncode, 'output': text}

    def tick(self):
        from .hardware import thermal_tick
        next_thermal = 0
        while not self.stopping.is_set():
            try:
                for scheduled in self.store.enqueue_due():
                    self.store.event(scheduled, 'Planlanmış görev sıraya alındı')
                    self.wake.set()
                if time.monotonic() >= next_thermal:
                    next_thermal = time.monotonic() + 5
                    try:
                        thermal_tick(self.store)
                    except Exception as error:
                        config = self.store.setting('thermal', {})
                        self.store.set_setting('thermal', dict(config, enabled=False))
                        self.store.set_setting('thermal_status', {'error': str(error), 'updated': time.time()})
                self.heartbeat('clock')
            except Exception as error:
                failures = self.heartbeat('clock', error)
                if not self.stopping.is_set():
                    if failures == 1 or failures % 10 == 0:
                        import logging
                        logging.getLogger(__name__).warning('FRIDAY clock delayed: %s', type(error).__name__)
            self.stopping.wait(.5)

    def work(self):
        from .jobs import execute_job
        while not self.stopping.is_set():
            with self.lock:
                rows = self.store.rows("SELECT id FROM jobs WHERE status='queued' ORDER BY created LIMIT 1")
                if rows:
                    identifier = rows[0]['id']
                    self.cancel_events[identifier] = threading.Event()
                    self.store.update_job(identifier, 'running')
            if not rows:
                self.wake.wait(.5)
                self.wake.clear()
                continue
            try:
                result = execute_job(self, self.store.job(identifier))
                self.check(identifier)
                self.store.update_job(identifier, 'completed', result)
                self.store.event(identifier, 'Görev tamamlandı')
            except Cancelled:
                self.store.update_job(identifier, 'cancelled')
                self.store.event(identifier, 'Görev durduruldu')
            except Exception as error:
                self.store.update_job(identifier, 'failed', error=str(error))
                self.store.event(identifier, 'Hata: ' + str(error))
            finally:
                with self.lock:
                    self.cancel_events.pop(identifier, None)
                    self.phases.pop(identifier, None)
