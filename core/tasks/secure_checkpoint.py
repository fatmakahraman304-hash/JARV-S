"""Encrypted, transactional *copy* of local task records for recovery.

Live task records remain unchanged; encrypted-mode records are exported in memory.
This is deliberately not an
automatic migration or a license to restart recovered tasks. Attachments and generated files inside known task workspaces are optional;
external reports are not included.
"""
from __future__ import annotations

import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from core.neural_journal import JournalError, NeuralJournal

_AAD = b"FRIDAY/task-checkpoint/v1"
_MAX_BYTES = 32_000_000
_MAX_FILES = 5000
_TASK = re.compile(r"^t[0-9a-f-]{1,70}$")
_LOCK = threading.RLock()


def _safe_path(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\0" in value:
        raise ValueError("invalid checkpoint path")
    path = PurePosixPath(value)
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved.update(prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³")
    for part in value.split("/"):
        if (part in ("", ".", "..") or part.endswith((" ", "."))
                or any(ord(ch) < 32 or ch in '<>"|?*' for ch in part)
                or part.split(".")[0].rstrip(" ").upper() in reserved):
            raise ValueError("invalid checkpoint path")
    if not path.parts or path.is_absolute():
        raise ValueError("invalid checkpoint path")
    return path


def _is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _workspace_files(directory):
    """Walk only regular files in a task workspace; never follow links."""
    if _is_link(directory):
        raise ValueError("a checkpoint source directory is a link")
    if not directory.exists():
        return
    if not directory.is_dir():
        raise ValueError("a checkpoint workspace is not a directory")

    def fail(error):
        raise error

    for root, dirs, names in os.walk(directory, followlinks=False, onerror=fail):
        root = Path(root)
        if _is_link(root):
            raise ValueError("a checkpoint source directory is a link")
        for name in dirs:
            if _is_link(root / name):
                raise ValueError("a checkpoint source directory is a link")
        for name in names:
            path = root / name
            if _is_link(path) or not path.is_file():
                raise ValueError("checkpoint source is not a regular file")
            yield path


def _candidates(engine, include_artifacts=False):
    root = engine.store.root
    if _is_link(root):
        raise ValueError("task root cannot be a link")
    files = set(root.glob("*.json"))
    for name in ("plans", "cognitive"):
        directory = root / name
        if _is_link(directory):
            raise ValueError("a checkpoint source directory is a symbolic link")
        if directory.exists():
            files.update(directory.glob("*.json"))
    for task in engine.store.all():
        ident = str(task.get("id") or "")
        if not _TASK.fullmatch(ident):
            raise ValueError("invalid task identity in store")
        work = root / ident
        if _is_link(work):
            raise ValueError("a task directory is a symbolic link")
        for name in ("notes.md", "plan.json", "sources.json", "findings.jsonl"):
            path = work / name
            if path.is_symlink() or path.exists():
                files.add(path)
        folders = ("pages", "inputs", "files") if include_artifacts else ("pages",)
        for name in folders:
            for path in _workspace_files(work / name):
                files.add(path)
                if len(files) > _MAX_FILES:
                    raise ValueError("task checkpoint has too many files")
    return sorted(files, key=lambda p: str(p))


def _live_record_paths(store):
    """Enumerate logical records without producing plaintext files."""
    paths = []
    for folder in (store.root, store.root / "plans", store.root / "cognitive"):
        if _is_link(folder) or any(folder.glob("*.json")):
            raise JournalError("Unexpected plaintext records in encrypted task root")
        paths.extend(store.record_paths(folder, "*.json"))
        if len(paths) > _MAX_FILES:
            raise ValueError("task checkpoint has too many records")
    return sorted(paths, key=str)


def _collect(engine, include_artifacts=False):
    root = engine.store.root
    entries, total, observed = [], 0, {}
    candidates = _candidates(engine, include_artifacts)
    encrypted = engine.store.encrypted_records
    logical = _live_record_paths(engine.store) if encrypted else []
    if len(candidates) + len(logical) > _MAX_FILES:
        raise ValueError("task checkpoint has too many files")
    folded = set()
    for path in logical:
        rel = path.relative_to(root).as_posix()
        _safe_path(rel)
        if rel.casefold() in folded:
            raise ValueError("checkpoint paths collide on case-insensitive filesystems")
        folded.add(rel.casefold())
        record = engine.store.read_record(path, None)
        if record is None:
            raise JournalError("Live record disappeared during checkpoint")
        data = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
        total += len(data)
        if total > _MAX_BYTES:
            raise ValueError("task checkpoint exceeds size limit")
        entries.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(),
                        "data": base64.b64encode(data).decode("ascii")})
    for path in candidates:
        if _is_link(path) or not path.is_file():
            raise ValueError("checkpoint source is not a regular file")
        rel = path.relative_to(root).as_posix()
        parts = _safe_path(rel).parts
        if rel.casefold() in folded:
            raise ValueError("checkpoint paths collide on case-insensitive filesystems")
        folded.add(rel.casefold())
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("checkpoint source escaped task root")
        artifact = len(parts) >= 3 and parts[1] in ("inputs", "files")
        before = path.stat()
        if artifact and before.st_nlink != 1:
            raise ValueError("linked task artifacts cannot be backed up")
        if before.st_size > _MAX_BYTES - total:
            raise ValueError("task checkpoint exceeds size limit")
        with path.open("rb") as handle:
            data = handle.read(_MAX_BYTES - total + 1)
        if len(data) > _MAX_BYTES - total:
            raise ValueError("task checkpoint exceeds size limit")
        after = path.stat()
        stamp = lambda s: (s.st_size, s.st_mtime_ns, s.st_ino)
        if stamp(before) != stamp(after) or len(data) != before.st_size:
            raise ValueError("task file changed while being read")
        if path.suffix == ".json" and not artifact:
            try:
                json.loads(data)
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError("a task JSON file is invalid; existing data was not changed") from exc
        total += len(data)
        observed[path] = stamp(after)
        entries.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(),
                        "data": base64.b64encode(data).decode("ascii")})
    if _candidates(engine, include_artifacts) != candidates or any(_is_link(p) or stamp(p.stat()) != v for p, v in observed.items()):
        raise ValueError("task files changed while creating checkpoint")
    if encrypted:
        if _live_record_paths(engine.store) != logical:
            raise JournalError("Live record set changed during checkpoint")
        for path, entry in zip(logical, entries):
            record = engine.store.read_record(path, None)
            if record is None:
                raise JournalError("Live record disappeared during checkpoint")
            data = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise JournalError("Live record content changed during checkpoint")
    scope = ("task-json-turns-research-notes; includes workspace attachments and generated files; excludes external reports"
             if include_artifacts else
             "task-json-turns-research-notes; excludes attachments, generated files and reports")
    return {"version": 1, "created": time.time(), "files": entries, "total_bytes": total,
            "scope": scope, "artifacts_included": include_artifacts,
            "encrypted_live_records": encrypted}


class SnapshotLimitError(ValueError):
    pass


class TaskCheckpoint:
    def __init__(self, directory):
        self._journal = None
        self._locked = False
        _LOCK.acquire()
        self._locked = True
        try:
            directory = Path(directory)
            if _is_link(directory):
                raise JournalError("Checkpoint directory cannot be a symbolic link or junction")
            database = directory / "neural_sync.sqlite3"
            had_database = database.exists()
            if (directory / "neural_sync.key").exists() and not had_database:
                raise JournalError("Checkpoint database is missing; the key was preserved")
            if database.is_symlink():
                raise JournalError("Checkpoint database cannot be a symbolic link")
            if had_database:
                try:
                    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as probe:
                        table = probe.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_snapshot'").fetchone()
                except sqlite3.Error as exc:
                    raise JournalError("Checkpoint database cannot be read; it was preserved") from exc
                if table is None:
                    raise JournalError("Checkpoint table is missing; the database was preserved")
            self._journal = NeuralJournal(directory, "task-checkpoint-v1")
            self._db = self._journal._connection
            self._db.execute("CREATE TABLE IF NOT EXISTS task_snapshot (id INTEGER PRIMARY KEY CHECK(id=1), data BLOB NOT NULL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS task_snapshot_history (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, data BLOB NOT NULL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS snapshot_policy (id INTEGER PRIMARY KEY CHECK(id=1), limit_mib INTEGER NOT NULL)")
            self._db.commit()
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            if self._journal is not None:
                self._journal.close()
                self._journal = None
        finally:
            if self._locked:
                self._locked = False
                _LOCK.release()

    def include_agenda(self, snapshot):
        from core.tasks.agenda import read_record
        if not self._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_tasks'").fetchone():
            return
        cipher = AESGCM(self._journal.key)
        for ident, blob in self._db.execute("SELECT id,data FROM personal_tasks ORDER BY id"):
            if not re.fullmatch("[0-9a-f]{32}", ident):
                raise ValueError("invalid agenda identity")
            item = read_record(cipher, ident, blob)
            data = json.dumps(item, ensure_ascii=False).encode("utf-8")
            snapshot["total_bytes"] += len(data)
            if snapshot["total_bytes"] > _MAX_BYTES or len(snapshot["files"]) >= _MAX_FILES:
                raise ValueError("personal agenda exceeds checkpoint limit")
            snapshot["files"].append({"path": f"personal_agenda/{ident}.json",
                                      "sha256": hashlib.sha256(data).hexdigest(),
                                      "data": base64.b64encode(data).decode("ascii")})
        snapshot["scope"] += "; includes personal agenda"

    def set_limit(self, limit_mib):
        if type(limit_mib) is not int or not 1 <= limit_mib <= 65536:
            raise ValueError("checkpoint limit must be 1 to 65536 MiB")
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO snapshot_policy VALUES (1, ?)", (limit_mib,))

    def save(self, snapshot):
        if self._db.execute("SELECT 1 FROM task_snapshot WHERE id=1").fetchone() is not None:
            self.load()  # Never overwrite an unreadable/tampered older checkpoint.
        raw = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        nonce = os.urandom(12)
        encrypted = nonce + AESGCM(self._journal.key).encrypt(nonce, raw, _AAD)
        with self._db:
            old = self._db.execute("SELECT data FROM task_snapshot WHERE id=1").fetchone()
            policy = self._db.execute("SELECT limit_mib FROM snapshot_policy WHERE id=1").fetchone()
            if policy:
                history_size = self._db.execute(
                    "SELECT COALESCE(SUM(length(data)),0) FROM task_snapshot_history").fetchone()[0]
                current_size = len(old[0]) if old is not None else 0
                if history_size + current_size + len(encrypted) > policy[0] * 1024 ** 2:
                    raise SnapshotLimitError("Configured encrypted snapshot limit reached; existing versions preserved")
            if old is not None:
                self._db.execute("INSERT INTO task_snapshot_history(created,data) VALUES (?,?)", (time.time(), old[0]))
            self._db.execute("INSERT OR REPLACE INTO task_snapshot(id,data) VALUES (1,?)", (encrypted,))

    def versions(self):
        """List history identifiers, newest first; contents stay encrypted."""
        return [{"id": row[0], "archived_at": row[1]} for row in
                self._db.execute("SELECT id,created FROM task_snapshot_history ORDER BY id DESC")]

    def load(self, version=None):
        if version is None:
            row = self._db.execute("SELECT data FROM task_snapshot WHERE id=1").fetchone()
        else:
            row = self._db.execute("SELECT data FROM task_snapshot_history WHERE id=?", (version,)).fetchone()
        if row is None:
            raise JournalError("No encrypted task checkpoint exists")
        try:
            raw = bytes(row[0])
            doc = json.loads(AESGCM(self._journal.key).decrypt(raw[:12], raw[12:], _AAD))
            if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("files"), list):
                raise ValueError("invalid checkpoint")
            if len(doc["files"]) > _MAX_FILES:
                raise ValueError("too many files")
            total, paths = 0, set()
            for item in doc["files"]:
                path = _safe_path(item["path"])
                folded = str(path).casefold()
                if folded in paths:
                    raise ValueError("duplicate checkpoint path")
                paths.add(folded)
                data = base64.b64decode(item["data"], validate=True)
                total += len(data)
                if total > _MAX_BYTES or hashlib.sha256(data).hexdigest() != item["sha256"]:
                    raise ValueError("invalid checkpoint data")
            if total != doc.get("total_bytes"):
                raise ValueError("invalid checkpoint size")
            return doc
        except Exception as exc:
            raise JournalError("Task checkpoint could not be authenticated; it was preserved") from exc


def checkpoint(engine, include_artifacts=False):
    if type(include_artifacts) is not bool:
        raise ValueError("include_artifacts must be boolean")
    # Freeze scheduling and record changes; never capture worker files while a
    # worker can still be writing. External processes are only detected by stat.
    with engine._lock:
        if any(worker.is_alive() for worker in engine._workers.values()):
            raise ValueError("A task is running; wait for it to stop before creating a checkpoint")
        with engine.store._lock:
            snapshot = _collect(engine, include_artifacts)
            with TaskCheckpoint(engine.store.root / "_encrypted_checkpoint") as archive:
                archive.include_agenda(snapshot)
                archive.save(snapshot)
    return {"files": len(snapshot["files"]), "bytes": snapshot["total_bytes"],
            "artifacts_included": include_artifacts,
            "encrypted_live_records": snapshot["encrypted_live_records"]}


def migration_preflight(engine):
    """Read-only legacy inventory. A clean scan never authorizes migration."""
    from core.tasks.encrypted_records import _NAME
    from core.tasks.engine import ACTIVE
    result = {"tasks": 0, "turns": 0, "plans": 0, "graphs": 0,
              "workspace_files": 0, "bytes": 0, "blockers": {}}
    blockers = result["blockers"]

    def block(reason):
        blockers[reason] = blockers.get(reason, 0) + 1

    with engine._lock, engine.store._lock:
        if engine.store.encrypted_records:
            block("already_encrypted")
            return result
        marker = engine.store.root / "_live_records"
        if marker.exists() or _is_link(marker):
            block("mixed_store")
            return result
        if (any(worker.is_alive() for worker in engine._workers.values())
                or engine.cognitive._replanning):
            block("active_workers")
            return result
        try:
            snapshot = _collect(engine, include_artifacts=True)
        except (ValueError, OSError, JournalError):
            block("source_validation_failed")
            return result
        result["bytes"] = snapshot["total_bytes"]
        tasks, turns, coordinators = {}, [], []
        for entry in snapshot["files"]:
            path = PurePosixPath(entry["path"])
            name = str(path)
            if len(path.parts) >= 2 and _TASK.fullmatch(path.parts[0]):
                result["workspace_files"] += 1
                continue
            if not _NAME.fullmatch(name):
                block("unsupported_record_name")
                continue
            try:
                value = json.loads(base64.b64decode(entry["data"], validate=True))
                json.dumps(value, ensure_ascii=False, allow_nan=False)
            except (ValueError, TypeError):
                block("invalid_record_payload")
                continue
            if name.endswith(".turns.json"):
                result["turns"] += 1
                if not isinstance(value, list):
                    block("invalid_turns")
                turns.append(path.name.split(".", 1)[0])
                continue
            if not isinstance(value, dict) or value.get("id") != path.stem:
                block("record_identity_mismatch")
                continue
            if len(path.parts) == 1:
                result["tasks"] += 1
                tasks[path.stem] = value
                state = value.get("status")
                if state in ACTIVE or state == "needs_review":
                    block("unfinished_task")
                elif state not in ("done", "failed", "cancelled"):
                    block("unknown_task_state")
            else:
                key = "plans" if path.parts[0] == "plans" else "graphs"
                result[key] += 1
                coordinators.append((key, value))
                if value.get("status") not in ("finished_unverified", "failed", "cancelled"):
                    block("unfinished_or_unknown_workflow")
        for tid in turns:
            if tid not in tasks:
                block("orphan_turns")
        if tasks != {t["id"]: t for t in engine.store.all()}:
            block("memory_disk_mismatch")
        for key, value in coordinators:
            nodes = value.get("steps" if key == "plans" else "nodes")
            if not isinstance(nodes, list) or not nodes:
                block("invalid_workflow")
                continue
            for node in nodes:
                if not isinstance(node, dict):
                    block("invalid_workflow")
                    continue
                tid = node.get("task_id")
                if not isinstance(tid, str) or not _TASK.fullmatch(tid):
                    block("invalid_child_identity")
                elif node.get("status") != "pending" and tid not in tasks:
                    block("missing_workflow_child")
        for path in engine.store.root.iterdir():
            if _TASK.fullmatch(path.name) and path.name not in tasks:
                block("orphan_workspace")
    return result


def history(engine):
    with TaskCheckpoint(engine.store.root / "_encrypted_checkpoint") as archive:
        return archive.versions()


def _fingerprint(snapshot):
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def verify(engine, version=None):
    with TaskCheckpoint(engine.store.root / "_encrypted_checkpoint") as archive:
        snapshot = archive.load(version)
    return {"files": len(snapshot["files"]), "bytes": snapshot["total_bytes"], "created": snapshot["created"],
            "artifacts_included": snapshot.get("artifacts_included") is True,
            "encrypted_live_records": snapshot.get("encrypted_live_records") is True,
            "fingerprint": _fingerprint(snapshot)}


def recover_to_isolated_folder(engine, version=None, expected_fingerprint=None):
    """Export plaintext to a new isolated folder; never touches live tasks."""
    with TaskCheckpoint(engine.store.root / "_encrypted_checkpoint") as archive:
        snapshot = archive.load(version)
        if expected_fingerprint is not None and _fingerprint(snapshot) != expected_fingerprint:
            raise JournalError("The selected snapshot changed; request a new confirmation")
    from core.identity import data_home
    base = data_home() / "task_recovery"
    base.mkdir(parents=True, exist_ok=True)
    if _is_link(base):
        raise ValueError("recovery directory cannot be a symbolic link or junction")
    staging = Path(tempfile.mkdtemp(prefix=".partial-", dir=base))
    destination = base / ("recovery-" + secrets.token_hex(12))
    try:
        for item in snapshot["files"]:
            path = staging.joinpath(*_safe_path(item["path"]).parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            data = base64.b64decode(item["data"], validate=True)
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        (staging / "RECOVERY_INFO.txt").write_text(
            "Offline recovery copy. Do not run tasks automatically. External reports are not included.\n"
            + ("Workspace attachments and generated files included. Treat them as untrusted; do not execute them automatically.\n"
               if snapshot.get("artifacts_included") is True else "Attachments and generated files not included.\n"),
            encoding="utf-8")
        staging.rename(destination)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return destination
