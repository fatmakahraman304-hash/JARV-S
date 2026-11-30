"""Encrypted live task records for an explicitly isolated engine.

Uses the existing NeuralJournal key protection and exclusive process lock.
Record names (opaque task/plan identifiers) remain SQLite metadata; all JSON
payloads are AES-GCM ciphertext authenticated against their record name.
Workspaces, reports, logs, and old task roots are NOT migrated by this module.
"""
from __future__ import annotations

from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from core.neural_journal import JournalError, NeuralJournal

_NAME = re.compile(
    r"(?:t[0-9a-f-]{1,70}(?:\.[A-Za-z0-9_-]{1,80})?\.turns\.json"
    r"|t[0-9a-f-]{1,70}\.json|plans/p[0-9a-f]{24}\.json"
    r"|cognitive/c[0-9a-f]{24}\.json)"
)
_AAD = b"FRIDAY/live-task-record/v1/"
_MAX_BYTES = 32_000_000


def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


class EncryptedRecords:
    def __init__(self, root):
        self.root = Path(root)
        self.journal = None
        directory = self.root / "_live_records"
        if is_link(self.root) or is_link(directory):
            raise JournalError("Encrypted task root cannot be a link")
        for folder in (self.root, self.root / "plans", self.root / "cognitive"):
            if is_link(folder) or any(folder.glob("*.json")):
                raise JournalError("Legacy records exist; automatic migration is disabled")
        database, key = directory / "neural_sync.sqlite3", directory / "neural_sync.key"
        if is_link(database) or is_link(key) or database.exists() != key.exists():
            raise JournalError("Encrypted record database or key is missing or unsafe")
        existing = database.exists()
        if directory.exists() and not existing:
            raise JournalError("Encrypted record files are missing; directory preserved")
        try:
            self.journal = NeuralJournal(directory, "live-task-records")
            self.db = self.journal._connection
            self.cipher = AESGCM(self.journal.key)
            if existing:
                if not self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_records'").fetchone():
                    raise JournalError("Live record table is missing; data preserved")
            else:
                with self.db:
                    self.db.execute("CREATE TABLE live_records (name TEXT PRIMARY KEY, data BLOB NOT NULL)")
            # Authenticate every existing record before the scheduler may resume.
            for name, blob in self.db.execute("SELECT name,data FROM live_records"):
                self._decode(name, blob)
        except Exception:
            self.close()
            raise

    def _name(self, path):
        name = Path(path).relative_to(self.root).as_posix()
        if not _NAME.fullmatch(name):
            raise ValueError("Invalid encrypted task record name")
        return name

    def _decode(self, name, blob):
        try:
            if not _NAME.fullmatch(name) or len(blob) > _MAX_BYTES + 28:
                raise ValueError("invalid record")
            raw = bytes(blob)
            value = json.loads(self.cipher.decrypt(raw[:12], raw[12:], _AAD + name.encode("ascii")))
            if name.endswith(".turns.json"):
                if not isinstance(value, list):
                    raise ValueError("invalid turns")
            elif not isinstance(value, dict) or value.get("id") != Path(name).stem:
                raise ValueError("invalid record identity")
            return value
        except Exception as exc:
            raise JournalError("Live task record authentication failed; data preserved") from exc

    def read(self, path, default):
        name = self._name(path)
        row = self.db.execute("SELECT data FROM live_records WHERE name=?", (name,)).fetchone()
        return default if row is None else self._decode(name, row[0])

    def write(self, path, value):
        name = self._name(path)
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(payload) > _MAX_BYTES:
            raise ValueError("Live task record exceeds size limit")
        nonce = os.urandom(12)
        blob = nonce + self.cipher.encrypt(nonce, payload, _AAD + name.encode("ascii"))
        self._decode(name, blob)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            # Do not replace an existing record that no longer authenticates.
            previous = self.db.execute("SELECT data FROM live_records WHERE name=?", (name,)).fetchone()
            if previous is not None:
                self._decode(name, previous[0])
            self.db.execute("INSERT OR REPLACE INTO live_records VALUES (?,?)", (name, blob))

    def import_empty(self, records):
        """Atomically populate an empty isolated backend; never activate it.

        Caller must own the store exclusively and validate source relationships
        and terminal states separately. No existing record may be overwritten.
        """
        seen = {}
        total = 0
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT 1 FROM live_records LIMIT 1").fetchone():
                raise JournalError("Import target must be empty")
            for path, value in records:
                name = self._name(path)
                if name in seen:
                    raise ValueError("Duplicate import record")
                if len(seen) >= 10000:
                    raise ValueError("Import record count exceeds limit")
                payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
                seen[name] = hashlib.sha256(payload).digest()
                total += len(payload)
                if len(payload) > _MAX_BYTES or total > 128_000_000:
                    raise ValueError("Import size exceeds limit")
                nonce = os.urandom(12)
                blob = nonce + self.cipher.encrypt(nonce, payload, _AAD + name.encode("ascii"))
                self._decode(name, blob)
                self.db.execute("INSERT INTO live_records VALUES (?,?)", (name, blob))
            if not seen:
                raise ValueError("Empty import")
            verified = set()
            for name, blob in self.db.execute("SELECT name,data FROM live_records"):
                value = self._decode(name, blob)
                payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if hashlib.sha256(payload).digest() != seen.get(name):
                    raise JournalError("Import content verification failed")
                verified.add(name)
            if verified != set(seen):
                raise JournalError("Import verification failed")
        return len(seen)

    def exists(self, path):
        return self.db.execute("SELECT 1 FROM live_records WHERE name=?", (self._name(path),)).fetchone() is not None

    def paths(self, folder, pattern):
        folder = Path(folder)
        return [self.root / name for (name,) in self.db.execute("SELECT name FROM live_records ORDER BY name")
                if (self.root / name).parent == folder and fnmatchcase((self.root / name).name, pattern)]

    def close(self):
        if self.journal is not None:
            self.journal.close()
            self.journal = None
