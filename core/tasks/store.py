"""core/tasks/store.py — tasks on disk, one JSON file each, written atomically.

A task is a small `<id>.json` holding what the task is and where it has got to
(the part the interface reads every couple of seconds), and one or more
`<id>[.<key>].turns.json` files holding model conversations — its checkpoints,
read only by the worker. Keeping them apart means listing tasks never parses a
conversation full of web pages. A research task keeps one conversation per
sub-question, hence the key.

Written through a temporary file and a rename, so a crash or a power cut
mid-write leaves the previous version rather than half of a new one.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path

_MAX_EVENTS = 200
_KEEP_FINISHED = 100


def new_id() -> str:
    return f"t{time.strftime('%m%d')}{secrets.token_hex(3)}"


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Each writer needs its own sibling: a shared .tmp can be truncated or
    # renamed by another worker before this writer reaches os.replace().
    payload = json.dumps(data, ensure_ascii=False, indent=1)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        # A virus scanner or indexer may briefly hold the target on Windows.
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


class TaskStore:
    def __init__(self, root: Path, *, encrypted_records=False):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tasks: dict[str, dict] = {}
        self._records = None
        self.encrypted_records = encrypted_records
        marker = self.root / "_live_records"
        if encrypted_records:
            from core.tasks.encrypted_records import EncryptedRecords
            self._records = EncryptedRecords(self.root)
        elif marker.exists() or marker.is_symlink():
            raise RuntimeError("Encrypted task root requires explicit encrypted mode")
        try:
            for path in self.record_paths(self.root, "*.json"):
                if path.name.endswith(".turns.json"):
                    continue
                data = self.read_record(path, None)
                if isinstance(data, dict) and data.get("id"):
                    self._tasks[data["id"]] = data
        except Exception:
            self.close()
            raise

    def read_record(self, path, default):
        with self._lock:
            return self._records.read(path, default) if self._records else read_json(path, default)

    def write_record(self, path, data):
        with self._lock:
            if self._records:
                self._records.write(path, data)
            else:
                write_json(path, data)

    def record_paths(self, folder, pattern):
        with self._lock:
            return self._records.paths(folder, pattern) if self._records else list(Path(folder).glob(pattern))

    def record_exists(self, path):
        with self._lock:
            return self._records.exists(path) if self._records else Path(path).exists()

    def close(self):
        with self._lock:
            if self._records:
                self._records.close()

    # ── tasks ────────────────────────────────────────────────────────────────
    def _path(self, tid: str) -> Path:
        return self.root / f"{tid}.json"

    def workdir(self, tid: str) -> Path:
        return self.root / tid

    def create(self, task: dict) -> dict:
        with self._lock:
            task = json.loads(json.dumps(task))
            self.write_record(self._path(task["id"]), task)
            self._tasks[task["id"]] = task
            self._prune()
            return json.loads(json.dumps(task))

    def get(self, tid: str) -> dict | None:
        with self._lock:
            t = self._tasks.get(str(tid or ""))
            return json.loads(json.dumps(t)) if t else None

    def mutate(self, tid: str, fn) -> dict | None:
        """Change a task under the lock and write it. `fn(task)` edits in place."""
        with self._lock:
            original = self._tasks.get(tid)
            if original is None:
                return None
            t = json.loads(json.dumps(original))
            fn(t)
            if len(t.get("events") or []) > _MAX_EVENTS:
                t["events"] = t["events"][-_MAX_EVENTS:]
            self.write_record(self._path(tid), t)
            self._tasks[tid] = t
            return json.loads(json.dumps(t))

    def update(self, tid: str, **fields) -> dict | None:
        return self.mutate(tid, lambda t: t.update(fields))

    def recent_statuses(self):
        """Metadata for the authenticated phone view. Never copy task bodies."""
        with self._lock:
            recent = sorted(self._tasks.values(), key=lambda task: task.get("created", 0), reverse=True)
            states = {"queued", "scheduled", "running", "waiting_quota", "done", "failed", "cancelled", "needs_review"}
            return [{"id": task["id"], "status": task["status"]} for task in recent[:20]
                    if re.fullmatch(r"t[0-9a-f-]{1,70}", str(task["id"])) and task.get("status") in states]

    def all(self) -> list[dict]:
        with self._lock:
            return sorted((json.loads(json.dumps(t)) for t in self._tasks.values()),
                          key=lambda t: t.get("created", 0))

    # ── checkpoints ──────────────────────────────────────────────────────────
    def _turns_path(self, tid: str, key: str = "") -> Path:
        return self.root / (f"{tid}.{key}.turns.json" if key else f"{tid}.turns.json")

    def load_turns(self, tid: str, key: str = "") -> list:
        with self._lock:
            data = self.read_record(self._turns_path(tid, key), [])
            return data if isinstance(data, list) else []

    def save_turns(self, tid: str, turns: list, key: str = "") -> None:
        with self._lock:
            self.write_record(self._turns_path(tid, key), turns)

    # ── housekeeping ─────────────────────────────────────────────────────────
    def _prune(self) -> None:
        """Keep the newest finished tasks; their reports live on regardless."""
        if self.encrypted_records:
            return  # no automatic deletion until encrypted retention is designed
        finished = sorted((t for t in self._tasks.values()
                           if t.get("status") in ("done", "failed", "cancelled")),
                          key=lambda t: t.get("created", 0))
        for t in finished[:-_KEEP_FINISHED]:
            tid = t["id"]
            self._tasks.pop(tid, None)
            for p in [self._path(tid)] + list(self.root.glob(f"{tid}.*turns.json")):
                try:
                    p.unlink()
                except OSError:
                    pass
            shutil.rmtree(self.workdir(tid), ignore_errors=True)
