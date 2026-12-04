"""One server process per local data directory."""
import json
import os
from pathlib import Path


class ExistingInstance(RuntimeError):
    def __init__(self, port=None):
        self.port = port
        address = f' http://127.0.0.1:{port}' if port else ''
        super().__init__('Bu veri klasörü için FRIDAY zaten çalışıyor.' + address)


class ServerLease:
    def __init__(self, root):
        self.root = Path(root)
        self.file = None

    def acquire(self):
        path = self.root / 'server.lock'
        self.file = path.open('a+b')
        if path.stat().st_size == 0:
            self.file.write(b'1')
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            self.file = None
            try:
                metadata = json.loads((self.root / 'server.json').read_text(encoding='utf-8'))
                port = int(metadata['port'])
                port = port if 0 < port < 65536 else None
            except (OSError, ValueError, TypeError, KeyError):
                port = None
            raise ExistingInstance(port) from None

    def publish(self, port):
        target = self.root / 'server.json'
        temporary = self.root / 'server.json.tmp'
        temporary.write_text(json.dumps({'port': port, 'pid': os.getpid()}), encoding='utf-8')
        temporary.replace(target)

    def close(self):
        if not self.file:
            return
        self.file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        finally:
            self.file.close()
            self.file = None
