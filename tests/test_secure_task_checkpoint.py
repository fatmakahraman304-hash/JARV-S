import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from actions import background_tasks
from core import confirm
from core.neural_journal import JournalError
from core.tasks.agents import AgentProfile
from core.tasks.engine import TaskEngine
from core.tasks import secure_checkpoint as checkpoint


class SecureTaskCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = TaskEngine(self.root / "tasks", self.root / "reports", [], autostart=False, log=lambda *_: None)
        self.engine._agents = {"general": AgentProfile("general", tools=["notes", "write_file"], minutes=1)}
        self.task = self.engine.start("PRIVATE TASK", agent="general", deliver="silent")
        self.tid = self.task["id"]
        self.engine.store.save_turns(self.tid, [{"role": "user", "text": "PRIVATE TURN"}])
        work = self.engine.store.workdir(self.tid)
        work.mkdir(parents=True, exist_ok=True)
        (work / "notes.md").write_text("PRIVATE NOTE", encoding="utf-8")
        (work / "pages").mkdir()
        (work / "pages" / "page.txt").write_text("PRIVATE PAGE", encoding="utf-8")
        (work / "files").mkdir()
        (work / "files" / "out.txt").write_text("EXCLUDED OUTPUT", encoding="utf-8")
        (work / "inputs").mkdir()
        (work / "inputs" / "in.txt").write_text("EXCLUDED INPUT", encoding="utf-8")
        self.backup = self.engine.store.root / "_encrypted_checkpoint"

    def test_migration_preflight_is_read_only_and_blocks_unfinished_tasks(self):
        root = self.engine.store.root
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        result = checkpoint.migration_preflight(self.engine)
        self.assertEqual(result["tasks"], 1)
        self.assertEqual(result["turns"], 1)
        self.assertEqual(result["workspace_files"], 4)
        self.assertEqual(result["blockers"]["unfinished_task"], 1)
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual({p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}, before)
        self.assertFalse(self.backup.exists())
        self.engine.store.update(self.tid, status="done")
        self.assertEqual(checkpoint.migration_preflight(self.engine)["blockers"], {})

    def test_migration_preflight_detects_orphans_bad_json_and_memory_mismatch(self):
        root = self.engine.store.root
        self.engine.store.update(self.tid, status="done")
        (root / "tabcdef.turns.json").write_text("[]", encoding="utf-8")
        (root / "t123456").mkdir()
        path = self.engine.store._path(self.tid)
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["title"] = "EXTERNAL UPDATE"
        path.write_text(json.dumps(doc), encoding="utf-8")
        blockers = checkpoint.migration_preflight(self.engine)["blockers"]
        for reason in ("orphan_turns", "orphan_workspace", "memory_disk_mismatch"):
            self.assertIn(reason, blockers)
        (root / "broken.json").write_text("{invalid", encoding="utf-8")
        self.assertIn("source_validation_failed", checkpoint.migration_preflight(self.engine)["blockers"])

    def test_migration_preflight_requires_local_panel_and_never_starts_engine(self):
        with patch("core.tasks.desktop.engine", return_value=self.engine), \
             patch("core.tasks.desktop.ensure") as ensure:
            result = background_tasks.background_tasks({"action": "task_migration_preflight"})
            self.assertIn("status=failed", result)
            display = Mock()
            result = background_tasks.background_tasks({"action": "task_migration_preflight"}, display)
            self.assertIn("status=done", result)
            self.assertNotIn("PRIVATE", result + str(display.show_content.call_args))
            ensure.assert_not_called()

    def test_personal_agenda_persists_and_completes_through_desktop_tool(self):
        display = Mock()
        def invoke(action, **args):
            with patch("core.tasks.desktop.ensure", return_value=self.engine):
                return background_tasks.background_tasks(dict(action=action, **args), display)
        title = "PRIVATE EDUCATION TASK"
        result = invoke("agenda_add", day="2026-12-01", task=title)
        ident = result.split()[-1]
        self.assertEqual(len(ident), 32)
        self.assertNotIn(title.encode(), (self.backup / "neural_sync.sqlite3").read_bytes())
        self.assertNotIn(title, invoke("agenda_day", day="2026-12-01"))
        self.assertIn("Bekliyor · " + title, display.show_content.call_args.args[1])
        self.assertIn("complete", invoke("agenda_complete", task_id=ident))
        invoke("agenda_day", day="2026-12-01")
        self.assertIn("Tamamlandı · " + title, display.show_content.call_args.args[1])
        invoke("agenda_day", day="2026-12-02")
        self.assertNotIn(title, display.show_content.call_args.args[1])

    def test_plan_conflict_reschedule_and_versioned_personal_recovery(self):
        display = Mock()
        def invoke(action, **args):
            with patch("core.tasks.desktop.ensure", return_value=self.engine):
                return background_tasks.background_tasks(dict(action=action, **args), display)
        day = "2026-12-01"
        first = invoke("agenda_add", task="Ders", day=day, start_time="09:00", duration=60,
                       priority="high").split()[-1]
        second = invoke("agenda_add", task="Proje", day=day, start_time="09:30", duration=30).split()[-1]
        invoke("agenda_day", day=day)
        panel = display.show_content.call_args.args[1]
        self.assertLess(panel.index("Ders"), panel.index("Proje"))
        self.assertIn("Öneri 10:00", panel)
        checkpoint.checkpoint(self.engine)
        invoke("agenda_reschedule", task_id=second, start_time="10:00", duration=30)
        invoke("agenda_complete", task_id=first)
        invoke("agenda_day", day=day)
        self.assertNotIn("Çakışma", display.show_content.call_args.args[1])
        invoke("agenda_week", day=day)
        self.assertIn("2 görevin 1", display.show_content.call_args.args[1])
        checkpoint.checkpoint(self.engine)
        old = checkpoint.history(self.engine)[0]["id"]
        with patch("core.identity.data_home", return_value=self.root):
            prior = checkpoint.recover_to_isolated_folder(self.engine, old)
            latest = checkpoint.recover_to_isolated_folder(self.engine)
        record = Path("personal_agenda") / (second + ".json")
        self.assertEqual(json.loads((prior / record).read_bytes())["start"], 570)
        self.assertEqual(json.loads((latest / record).read_bytes())["start"], 600)

    def test_week_review_starts_only_after_consent_with_aggregate_counts(self):
        player, tokens = Mock(), []
        profile = AgentProfile("weekly_planner", tools=["notes"])
        self.engine._agents[profile.name] = profile
        confirm.bind(lambda _title, _detail, token: tokens.append(token), lambda: None)
        self.addCleanup(lambda: confirm.bind(None, None))
        with patch("core.tasks.desktop.ensure", return_value=self.engine):
            background_tasks.background_tasks({"action": "agenda_add", "task": "SENSITIVE TITLE"}, player)
            result = background_tasks.background_tasks({"action": "agenda_week_review"}, player)
        self.assertIn("CONFIRMATION_PENDING", result)
        confirm.resolve(True, "wrong")
        self.assertFalse(self.engine.cognitive.all())
        confirm.resolve(True, tokens[0])
        deadline = time.monotonic() + 3
        while not player.show_content.called and time.monotonic() < deadline:
            time.sleep(0.01)
        doc, = self.engine.cognitive.all()
        self.assertNotIn("SENSITIVE TITLE", json.dumps(doc))
        self.assertIn("görev: 1", doc["nodes"][0]["task"])
        self.assertEqual(doc["nodes"][0]["tools"], ["notes"])

    def test_routine_start_minute_blocks_suggested_slot(self):
        from datetime import datetime
        display = Mock()
        when = datetime(2026, 12, 1, 9, 30)
        routines = Mock()
        routines.list.return_value = [{"next_ts": when.timestamp(), "enabled": True, "name": "Ders"}]
        with patch("core.tasks.desktop.ensure", return_value=self.engine), patch("core.routines.desktop.engine", return_value=routines):
            background_tasks.background_tasks({"action": "agenda_add", "day": "2026-12-01", "task": "Proje",
                                               "start_time": "09:10", "duration": 35}, display)
            background_tasks.background_tasks({"action": "agenda_day", "day": "2026-12-01"}, display)
        self.assertIn("Öneri 09:31", display.show_content.call_args.args[1])

    def test_encrypted_snapshot_preserves_task_turns_and_notes_without_copying_outputs(self):
        info = checkpoint.checkpoint(self.engine)
        self.assertGreaterEqual(info["files"], 4)
        self.assertEqual(checkpoint.verify(self.engine)["files"], info["files"])
        raw = (self.backup / "neural_sync.sqlite3").read_bytes()
        for secret in (b"PRIVATE TASK", b"PRIVATE TURN", b"PRIVATE NOTE", b"PRIVATE PAGE"):
            self.assertNotIn(secret, raw)
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            saved = archive.load()
        files = {x["path"]: base64.b64decode(x["data"]) for x in saved["files"]}
        self.assertIn(f"{self.tid}.json", files)
        self.assertIn(f"{self.tid}.turns.json", files)
        self.assertEqual(files[f"{self.tid}/notes.md"], b"PRIVATE NOTE")
        self.assertEqual(files[f"{self.tid}/pages/page.txt"], b"PRIVATE PAGE")
        self.assertNotIn(f"{self.tid}/files/out.txt", files)
        self.assertNotIn(f"{self.tid}/inputs/in.txt", files)
        self.assertTrue((self.engine.store.root / f"{self.tid}.json").exists())

    def test_opt_in_artifacts_preserve_exact_bytes_and_recovery_scope(self):
        work = self.engine.store.workdir(self.tid)
        payload = b"\x00\xff\x80PRIVATE BINARY"
        (work / "inputs" / "binary.bin").write_bytes(payload)
        # Generated JSON may be incomplete; preserve its bytes as an artifact.
        (work / "files" / "draft.json").write_bytes(b"{unfinished")
        checkpoint.checkpoint(self.engine)
        original = checkpoint.verify(self.engine)
        self.assertFalse(original["artifacts_included"])
        info = checkpoint.checkpoint(self.engine, include_artifacts=True)
        self.assertTrue(info["artifacts_included"])
        self.assertNotIn(payload, (self.backup / "neural_sync.sqlite3").read_bytes())
        old = checkpoint.history(self.engine)[0]["id"]
        with patch("core.identity.data_home", return_value=self.root):
            restored = checkpoint.recover_to_isolated_folder(self.engine)
            prior = checkpoint.recover_to_isolated_folder(self.engine, old)
        self.assertEqual((restored / self.tid / "inputs" / "binary.bin").read_bytes(), payload)
        self.assertEqual((restored / self.tid / "files" / "draft.json").read_bytes(), b"{unfinished")
        self.assertFalse((prior / self.tid / "inputs").exists())
        self.assertTrue((work / "inputs" / "binary.bin").exists())

    def test_recovery_fingerprint_rejects_a_changed_latest_snapshot(self):
        checkpoint.checkpoint(self.engine)
        selected = checkpoint.verify(self.engine)
        self.engine.store.update(self.tid, title="new title")
        checkpoint.checkpoint(self.engine, include_artifacts=True)
        with patch("core.identity.data_home", return_value=self.root):
            with self.assertRaisesRegex(JournalError, "changed"):
                checkpoint.recover_to_isolated_folder(
                    self.engine, expected_fingerprint=selected["fingerprint"])
            self.assertFalse((self.root / "task_recovery").exists())
            old = checkpoint.history(self.engine)[0]["id"]
            recovered = checkpoint.recover_to_isolated_folder(
                self.engine, old, expected_fingerprint=selected["fingerprint"])
        self.assertTrue((recovered / f"{self.tid}.json").exists())

    def test_artifact_links_are_rejected_and_previous_snapshot_preserved(self):
        checkpoint.checkpoint(self.engine)
        before = checkpoint.verify(self.engine)
        outside = self.root / "outside.txt"
        outside.write_text("OUTSIDE PRIVATE")
        link = self.engine.store.workdir(self.tid) / "inputs" / "link.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic link creation is unavailable")
        with self.assertRaises(ValueError):
            checkpoint.checkpoint(self.engine, include_artifacts=True)
        self.assertEqual(checkpoint.verify(self.engine), before)

    def test_artifact_backup_action_requires_local_desktop_and_boolean(self):
        with patch("core.tasks.desktop.ensure", return_value=self.engine):
            result = background_tasks.background_tasks(
                {"action": "task_checkpoint", "include_artifacts": True})
            self.assertIn("status=failed", result)
            result = background_tasks.background_tasks(
                {"action": "task_checkpoint", "include_artifacts": "true"}, Mock())
            self.assertIn("status=failed", result)
            result = background_tasks.background_tasks(
                {"action": "task_checkpoint", "include_artifacts": True}, Mock())
            self.assertIn("status=done", result)
        self.assertTrue(checkpoint.verify(self.engine)["artifacts_included"])

    def test_history_retains_and_recovers_previous_encrypted_version(self):
        checkpoint.checkpoint(self.engine)
        self.engine.store.save_turns(self.tid, [{"role": "user", "text": "NEW PRIVATE TURN"}])
        checkpoint.checkpoint(self.engine)
        versions = checkpoint.history(self.engine)
        self.assertEqual(len(versions), 1)
        version = versions[0]["id"]
        self.assertEqual(checkpoint.verify(self.engine, version)["files"], checkpoint.verify(self.engine)["files"])
        with patch("core.identity.data_home", return_value=self.root):
            folder = checkpoint.recover_to_isolated_folder(self.engine, version)
        self.assertIn("PRIVATE TURN", (folder / f"{self.tid}.turns.json").read_text())
        self.assertNotIn("NEW PRIVATE TURN", (folder / f"{self.tid}.turns.json").read_text())
        self.assertNotIn(b"PRIVATE TURN", (self.backup / "neural_sync.sqlite3").read_bytes())
        self.assertIn("NEW PRIVATE TURN", str(self.engine.store.load_turns(self.tid)))

    def test_history_missing_or_tampered_version_fails_closed(self):
        checkpoint.checkpoint(self.engine)
        checkpoint.checkpoint(self.engine)
        version = checkpoint.history(self.engine)[0]["id"]
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            archive._db.execute("UPDATE task_snapshot_history SET data=? WHERE id=?", (b"corrupt", version))
            archive._db.commit()
        with self.assertRaises(JournalError):
            checkpoint.verify(self.engine, version)
        with self.assertRaises(JournalError):
            checkpoint.verify(self.engine, 99999)
        checkpoint.verify(self.engine)

    def test_persisted_limit_refuses_new_copy_without_evicting_old_version(self):
        checkpoint.checkpoint(self.engine)
        checkpoint.checkpoint(self.engine)
        old = checkpoint.history(self.engine)
        before = checkpoint.verify(self.engine)
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            archive.set_limit(1)
        (self.engine.store.workdir(self.tid) / "pages" / "large.txt").write_bytes(b"x" * 1024**2)
        with self.assertRaises(checkpoint.SnapshotLimitError):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(checkpoint.history(self.engine), old)
        self.assertEqual(checkpoint.verify(self.engine), before)

    def test_running_worker_refuses_without_replacing_previous_snapshot(self):
        before = checkpoint.checkpoint(self.engine)
        self.engine._workers["active"] = Mock(is_alive=lambda: True)
        with self.assertRaisesRegex(ValueError, "running"):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(checkpoint.verify(self.engine)["files"], before["files"])

    def test_invalid_live_json_and_symlink_do_not_replace_previous_snapshot(self):
        checkpoint.checkpoint(self.engine)
        original = checkpoint.verify(self.engine)
        (self.engine.store.root / "broken.json").write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid"):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(checkpoint.verify(self.engine)["files"], original["files"])
        (self.engine.store.root / "broken.json").unlink()
        link = self.engine.store.root / "escape.json"
        try:
            link.symlink_to(self.root / "outside")
        except (OSError, NotImplementedError):
            self.skipTest("symbolic link creation is unavailable")
        with self.assertRaisesRegex(ValueError, "regular"):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(checkpoint.verify(self.engine)["files"], original["files"])

    def test_tampering_and_missing_key_never_overwrite_the_checkpoint(self):
        checkpoint.checkpoint(self.engine)
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            archive._db.execute("UPDATE task_snapshot SET data=? WHERE id=1", (b"tampered",))
            archive._db.commit()
        with self.assertRaises(JournalError):
            checkpoint.verify(self.engine)
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(self.engine)
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            self.assertEqual(archive._db.execute("SELECT data FROM task_snapshot WHERE id=1").fetchone()[0], b"tampered")
        (self.backup / "neural_sync.key").unlink()
        with self.assertRaises(JournalError):
            checkpoint.verify(self.engine)
        self.assertFalse((self.backup / "neural_sync.key").exists())

    def test_process_exit_mid_transaction_keeps_previous_checkpoint(self):
        before = checkpoint.checkpoint(self.engine)
        script = ("import os,sys; from core.tasks.secure_checkpoint import TaskCheckpoint; "
                  "j=TaskCheckpoint(sys.argv[1]); j._db.execute('BEGIN IMMEDIATE'); "
                  "j._db.execute('UPDATE task_snapshot SET data=? WHERE id=1',(b'bad',)); os._exit(23)")
        result = subprocess.run([sys.executable, "-c", script, str(self.backup)], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 23, result.stderr.decode(errors="replace"))
        self.assertEqual(checkpoint.verify(self.engine)["files"], before["files"])

    def test_missing_table_fails_closed_without_recreating_it(self):
        checkpoint.checkpoint(self.engine)
        with checkpoint.TaskCheckpoint(self.backup) as archive:
            archive._db.execute("DROP TABLE task_snapshot")
            archive._db.commit()
        database = self.backup / "neural_sync.sqlite3"
        before = database.read_bytes()
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(database.read_bytes(), before)

    def test_missing_database_does_not_silently_reset_checkpoint(self):
        checkpoint.checkpoint(self.engine)
        (self.backup / "neural_sync.sqlite3").unlink()
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(self.engine)
        self.assertFalse((self.backup / "neural_sync.sqlite3").exists())
        self.assertTrue((self.backup / "neural_sync.key").exists())

    def test_symbolic_link_backup_directory_is_rejected(self):
        target = self.root / "target"
        target.mkdir()
        try:
            self.backup.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic link creation is unavailable")
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(self.engine)
        self.assertEqual(list(target.iterdir()), [])

    def test_recovery_requires_human_confirmation_and_never_changes_live_store(self):
        checkpoint.checkpoint(self.engine)
        self.engine.store.update(self.tid, title="LIVE MODIFIED")
        player, tokens = Mock(), []
        confirm.bind(lambda _title, _detail, token: tokens.append(token), lambda: None)
        self.addCleanup(lambda: confirm.bind(None, None))
        with patch("core.tasks.desktop.ensure", return_value=self.engine), \
             patch("core.identity.data_home", return_value=self.root / "user"):
            answer = background_tasks.background_tasks({"action": "task_checkpoint_recover"}, player=player)
            self.assertIn("CONFIRMATION_PENDING", answer)
            confirm.resolve(True, "forged")
            self.assertFalse((self.root / "user" / "task_recovery").exists())
            confirm.resolve(True, tokens[0])
            deadline = time.monotonic() + 5
            while not player.show_content.called and time.monotonic() < deadline:
                time.sleep(0.01)
        folder = Path(player.show_content.call_args.args[1])
        self.assertTrue((folder / f"{self.tid}.json").is_file())
        self.assertIn("PRIVATE TASK", (folder / f"{self.tid}.json").read_text(encoding="utf-8"))
        self.assertEqual(self.engine.get(self.tid)["title"], "LIVE MODIFIED")
        self.assertNotEqual(folder.parent, self.engine.store.root)

    def test_untrusted_restore_paths_are_rejected(self):
        for value in ("../outside", "/absolute", "C:/outside", "a\\..\\x", ".", "", "a//b", "a/./b", "NUL.txt", "x/COM1.log", "x/aux", "a?b"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                checkpoint._safe_path(value)


class ModelEvaluationTests(unittest.TestCase):
    def test_exact_score_and_unavailable(self):
        from tools.evaluate_task_brain import evaluate
        answers = iter(['{"bitis":"10:35"}', '', '{"tekrar":0}'])
        rows = list(evaluate(lambda *a, **k: next(answers), 'fast'))
        self.assertIsNone(rows[1]["elapsed_ms"])
        from types import SimpleNamespace
        response = SimpleNamespace(text='{"bitis":"10:35"}', model_version="fixture",
                                   usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=9))
        sample = next(evaluate(lambda *a, **k: response, "smart"))
        self.assertEqual((sample["input_tokens"], sample["output_tokens"]), (20, 9))
        self.assertIsNone(sample["cost_usd"])
        self.assertEqual([row["status"] for row in rows], ["passed", "unavailable", "failed"])


class LiveEncryptedRecordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "isolated"
        self.engines = []

    def engine(self):
        engine = TaskEngine(self.root, self.root.parent / "reports", [], autostart=False,
                            encrypted_records=True, tick=0.01, log=lambda *_: None,
                            ask_fn=lambda *_: {"text": "PRIVATE MODEL RESULT", "calls": []},
                            context_fn=lambda: {"assistant_name": "FRIDAY", "user_name": "", "language": "tr"})
        self.engines.append(engine)
        self.addCleanup(engine.close)
        engine._agents = {"general": AgentProfile("general", tools=["notes"], minutes=1)}
        return engine

    def test_atomic_import_rolls_back_and_refuses_overwrite(self):
        from core.tasks.encrypted_records import EncryptedRecords
        records = EncryptedRecords(self.root)
        self.addCleanup(records.close)
        a = self.root / "t123.json"
        b = self.root / "t456.json"
        value = {"id": "t123", "status": "done", "title": "PRIVATE IMPORT"}
        for batch in ([(a, value), (b, value)], [(a, value), (a, value)]):
            with self.assertRaises((ValueError, JournalError)):
                records.import_empty(batch)
            self.assertFalse(records.exists(a))
            self.assertFalse(records.exists(b))
        def interrupted():
            yield a, value
            raise OSError("interrupted source")
        with self.assertRaises(OSError):
            records.import_empty(interrupted())
        self.assertFalse(records.exists(a))
        self.assertEqual(records.import_empty([(a, value), (b, {"id": "t456"})]), 2)
        with self.assertRaises(JournalError):
            records.import_empty([(a, {"id": "t123"})])
        records.close()
        reopened = EncryptedRecords(self.root)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.read(a, None), value)
        self.assertEqual(reopened.read(b, None), {"id": "t456"})
        self.assertNotIn(b"PRIVATE IMPORT", (self.root / "_live_records" / "neural_sync.sqlite3").read_bytes())

    def test_atomic_import_rejects_authenticated_but_changed_content(self):
        from core.tasks.encrypted_records import EncryptedRecords, _AAD
        records = EncryptedRecords(self.root)
        self.addCleanup(records.close)
        a = self.root / "t123.json"
        b = self.root / "t456.json"
        value = {"id": "t123", "title": "original"}
        nonce = b"\x01" * 12
        changed = nonce + records.cipher.encrypt(
            nonce, b'{"id":"t123","title":"changed"}', _AAD + b"t123.json")

        def source():
            yield a, value
            records.db.execute("UPDATE live_records SET data=? WHERE name=?",
                               (changed, "t123.json"))
            yield b, {"id": "t456"}

        with self.assertRaisesRegex(JournalError, "content verification"):
            records.import_empty(source())
        self.assertFalse(records.exists(a))
        self.assertFalse(records.exists(b))
        self.assertEqual(records.import_empty([(a, value)]), 1)
        self.assertEqual(records.read(a, None), value)

    def test_real_engine_plan_graph_and_turns_persist_as_ciphertext(self):
        from core.tasks.store import TaskStore
        engine = self.engine()
        standalone = engine.start("PRIVATE STANDALONE", deliver="silent")
        plan = engine.plans.create("PRIVATE PLAN", [{"task": "PRIVATE STEP"}], deliver="silent")
        graph = engine.cognitive.create("PRIVATE GRAPH", [{"id": "a", "task": "PRIVATE NODE"}], deliver="silent")
        engine.store.save_turns(standalone["id"], [{"role": "user", "text": "PRIVATE TURN"}])
        engine.start_scheduler()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if (engine.get(standalone["id"])["status"] == "done"
                    and engine.plans.get(plan["id"])["status"] == "finished_unverified"
                    and engine.cognitive.get(graph["id"])["status"] == "finished_unverified"):
                break
            time.sleep(0.02)
        self.assertEqual(engine.get(standalone["id"])["status"], "done")
        self.assertEqual(engine.plans.get(plan["id"])["status"], "finished_unverified")
        self.assertEqual(engine.cognitive.get(graph["id"])["status"], "finished_unverified")
        engine.close()
        db = self.root / "_live_records" / "neural_sync.sqlite3"
        for secret in (b"PRIVATE STANDALONE", b"PRIVATE PLAN", b"PRIVATE STEP",
                       b"PRIVATE GRAPH", b"PRIVATE NODE", b"PRIVATE TURN", b"PRIVATE MODEL RESULT"):
            self.assertNotIn(secret, db.read_bytes())
        self.assertFalse(list(self.root.glob("*.json")))
        self.assertFalse(list((self.root / "plans").glob("*.json")))
        self.assertFalse(list((self.root / "cognitive").glob("*.json")))
        with self.assertRaisesRegex(RuntimeError, "explicit encrypted mode"):
            TaskStore(self.root)
        recovered = self.engine()
        self.assertEqual(recovered.get(standalone["id"])["result"], "PRIVATE MODEL RESULT")
        self.assertEqual(recovered.store.load_turns(standalone["id"])[0]["text"], "PRIVATE TURN")
        self.assertEqual(recovered.plans.get(plan["id"])["status"], "finished_unverified")
        self.assertEqual(recovered.cognitive.get(graph["id"])["status"], "finished_unverified")
        self.assertEqual(len(recovered.store.all()), 3)
        info = checkpoint.checkpoint(recovered)
        self.assertTrue(info["encrypted_live_records"])
        self.assertTrue(checkpoint.verify(recovered)["encrypted_live_records"])
        self.assertFalse(list(self.root.glob("*.json")))
        with patch("core.identity.data_home", return_value=self.root.parent):
            folder = checkpoint.recover_to_isolated_folder(recovered)
        self.assertEqual(json.loads((folder / (standalone["id"] + ".json")).read_text(encoding="utf-8")),
                         recovered.get(standalone["id"]))
        self.assertEqual(json.loads((folder / "plans" / (plan["id"] + ".json")).read_text(encoding="utf-8")),
                         recovered.plans.get(plan["id"]))
        self.assertEqual(json.loads((folder / "cognitive" / (graph["id"] + ".json")).read_text(encoding="utf-8")),
                         recovered.cognitive.get(graph["id"]))
        self.assertEqual(json.loads((folder / (standalone["id"] + ".turns.json")).read_text(encoding="utf-8")),
                         recovered.store.load_turns(standalone["id"]))
        self.assertEqual(len(recovered.store.all()), 3)

    def test_live_checkpoint_history_artifacts_and_mixed_store_rejection(self):
        engine = self.engine()
        task = engine.start("PRIVATE FIRST", deliver="silent")
        tid = task["id"]
        work = engine.store.workdir(tid) / "files"
        work.mkdir(parents=True, exist_ok=True)
        (work / "out.bin").write_bytes(b"PRIVATE BINARY")
        checkpoint.checkpoint(engine)
        engine.store.update(tid, title="PRIVATE SECOND")
        checkpoint.checkpoint(engine, include_artifacts=True)
        old = checkpoint.history(engine)[0]["id"]
        info = checkpoint.verify(engine)
        database = self.root / "_encrypted_checkpoint" / "neural_sync.sqlite3"
        for secret in (b"PRIVATE FIRST", b"PRIVATE SECOND", b"PRIVATE BINARY"):
            self.assertNotIn(secret, database.read_bytes())
        with patch("core.identity.data_home", return_value=self.root.parent):
            prior = checkpoint.recover_to_isolated_folder(engine, old)
            latest = checkpoint.recover_to_isolated_folder(engine)
        self.assertEqual(json.loads((prior / (tid + ".json")).read_text(encoding="utf-8"))["title"],
                         task["title"])
        self.assertEqual(json.loads((latest / (tid + ".json")).read_text(encoding="utf-8"))["title"],
                         "PRIVATE SECOND")
        self.assertEqual((latest / tid / "files" / "out.bin").read_bytes(), b"PRIVATE BINARY")
        self.assertFalse((prior / tid / "files").exists())
        (self.root / "unexpected.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(engine)
        self.assertEqual(checkpoint.verify(engine), info)
        self.assertTrue((self.root / "unexpected.json").exists())

    def test_changed_live_content_does_not_replace_existing_snapshot(self):
        engine = self.engine()
        task = engine.start("PRIVATE ORIGINAL", deliver="silent")
        checkpoint.checkpoint(engine)
        previous = checkpoint.verify(engine)
        original = engine.store.read_record
        changed = False

        def read_then_change(path, default):
            nonlocal changed
            value = original(path, default)
            if not changed and path.name == task["id"] + ".json":
                changed = True
                engine.store._records.write(path, dict(value, title="PRIVATE CHANGED"))
            return value

        with patch.object(engine.store, "read_record", side_effect=read_then_change):
            with self.assertRaisesRegex(JournalError, "content changed"):
                checkpoint.checkpoint(engine)
        self.assertTrue(changed)
        self.assertEqual(checkpoint.verify(engine), previous)

    def test_corrupt_live_record_does_not_replace_existing_snapshot(self):
        engine = self.engine()
        task = engine.start("PRIVATE TASK", deliver="silent")
        checkpoint.checkpoint(engine)
        previous = checkpoint.verify(engine)
        with engine.store._records.db:
            engine.store._records.db.execute("UPDATE live_records SET data=? WHERE name=?",
                                             (b"corrupt", task["id"] + ".json"))
        with self.assertRaises(JournalError):
            checkpoint.checkpoint(engine)
        self.assertEqual(checkpoint.verify(engine), previous)

    def test_encrypted_interruption_keeps_old_record_and_no_duplicate_graph_child(self):
        engine = self.engine()
        doc = engine.cognitive.create("PRIVATE GOAL", [{"id": "a", "task": "PRIVATE TASK"}], deliver="silent")
        real_write = engine.store.write_record
        def fail_graph(path, data):
            if path.parent == engine.cognitive.root:
                raise OSError("simulated interruption")
            return real_write(path, data)
        with patch.object(engine.store, "write_record", side_effect=fail_graph):
            with self.assertRaises(OSError):
                engine.cognitive.advance()
        child = doc["nodes"][0]["task_id"]
        self.assertIsNotNone(engine.get(child))
        with patch.object(engine.store._records, "write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                engine.store.update(child, title="NOT COMMITTED")
        self.assertNotEqual(engine.get(child)["title"], "NOT COMMITTED")
        engine.close()
        resumed = self.engine()
        resumed.cognitive.advance()
        self.assertEqual(len(resumed.store.all()), 1)
        self.assertEqual(resumed.cognitive.get(doc["id"])["nodes"][0]["task_id"], child)
        self.assertNotEqual(resumed.get(child)["title"], "NOT COMMITTED")

    def test_tampered_ciphertext_fails_before_any_scheduler_recovery(self):
        import sqlite3
        from contextlib import closing
        engine = self.engine()
        task = engine.start("PRIVATE TASK", deliver="silent")
        engine.close()
        db = self.root / "_live_records" / "neural_sync.sqlite3"
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute("UPDATE live_records SET data=? WHERE name=?",
                               (b"tampered", task["id"] + ".json"))
        with self.assertRaises(JournalError):
            self.engine()
        with closing(sqlite3.connect(db)) as connection:
            self.assertEqual(connection.execute("SELECT data FROM live_records").fetchone()[0], b"tampered")

    def test_missing_key_legacy_records_and_second_owner_are_not_overwritten(self):
        from core.tasks.store import TaskStore
        engine = self.engine()
        engine.start("PRIVATE TASK", deliver="silent")
        with self.assertRaises(JournalError):
            self.engine()
        engine.close()
        key = self.root / "_live_records" / "neural_sync.key"
        key.unlink()
        with self.assertRaises(JournalError):
            self.engine()
        self.assertFalse(key.exists())
        legacy = self.root.parent / "legacy"
        old = TaskStore(legacy)
        old.create({"id": "t1234567890", "status": "queued", "task": "LEGACY"})
        path = old._path("t1234567890")
        before = path.read_bytes()
        with self.assertRaises(JournalError):
            TaskStore(legacy, encrypted_records=True)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((legacy / "_live_records").exists())
