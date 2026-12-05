"""Recoverable workers and honest setup status, without user accounts."""
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core.tasks.engine import TaskEngine
from core.workspace_commands import dispatch
from core.workspace_service import Controller
from core.workspace_memory import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]


def wait_for(check, seconds=4):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.02)
    raise AssertionError('condition did not finish')


class WorkspaceHealth(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine = TaskEngine(self.root/'tasks', self.root/'reports', [ROOT/'agents'], autostart=False)
        self.controller = Controller(root=self.root/'workspace', engine=self.engine)
        self.addCleanup(self.engine.close)
        self.addCleanup(self.controller.stop)

    def test_setup_status_is_read_only_sanitized_and_not_live_acceptance(self):
        self.controller.start()
        self.controller.server.store.set_setting('engines', {'piper_model': '/private/model.onnx',
            'video_workflow': {'1': {'class_type': 'Example', 'inputs': {'token': 'secret-sentinel'}}}})
        with patch('core.workspace_models.providers', return_value=[{'id': 'existing'}]), \
             patch('core.workspace_health._module', return_value=False), \
             patch('core.workspace_health.shutil.which', return_value=None), \
             patch('socket.create_connection', side_effect=AssertionError('network not allowed')):
            result = dispatch({'op': 'health'}, controller=self.controller)['data']
        states = {c['id']: c['state'] for c in result['components']}
        self.assertEqual(states['models'], 'configured')
        self.assertEqual(states['video'], 'configured')
        self.assertEqual(states['ffmpeg'], 'missing')
        self.assertFalse(result['live_verified'])
        self.assertTrue(all(not c['live_verified'] for c in result['components']))
        self.assertNotIn('secret-sentinel', json.dumps(result))
        self.assertNotIn('/private/model', json.dumps(result))
        self.assertFalse(result['runtime']['task_scheduler_alive'])
        self.assertEqual(self.controller.server.store.rows('SELECT id FROM jobs'), [])

    def test_invalid_engine_settings_do_not_break_diagnostics(self):
        self.controller.start()
        for value in (None, [], 'invalid', {'video_workflow': {'1': {'inputs': {}}}}):
            with self.subTest(value=value), patch('core.workspace_models.providers', return_value=[]):
                self.controller.server.store.set_setting('engines', value)
                result = dispatch({'op': 'health'}, controller=self.controller)['data']
                self.assertEqual(next(c for c in result['components'] if c['id']=='video')['state'], 'missing')

    def test_queue_recovers_after_transient_database_read_failure(self):
        original = WorkspaceStore.rows
        failed = []
        def rows(store, sql, args=()):
            if "WHERE status='queued'" in sql and not failed:
                failed.append(True)
                raise sqlite3.OperationalError('private-sentinel')
            return original(store, sql, args)
        with patch.object(WorkspaceStore, 'rows', rows), self.assertLogs('core.workspace_service', level='WARNING'):
            self.controller.start()
            job = self.controller.server.store.create_job('agent', {'prompt': 'fixture'})
            wait_for(lambda: len(self.engine.list()) == 1)
            runtime = self.controller.server.runtime
            wait_for(lambda: runtime.health()['components']['queue']['state']=='healthy')
            self.assertTrue(runtime.worker.is_alive())
            self.assertGreaterEqual(runtime.health()['components']['queue']['failures'], 1)
            self.assertEqual(self.engine.list()[0]['workspace']['reference'], job)
            self.assertNotIn('private-sentinel', json.dumps(runtime.health()))

    def test_one_queue_entry_failure_does_not_starve_other_jobs(self):
        from core.tasks.workspaces import enqueue
        self.controller.start()
        runtime = self.controller.server.runtime
        # Stop just the scanner, then restart its loop with two known jobs.
        runtime.stopping.set();runtime.worker.join(2);runtime.clock.join(2)
        self.assertFalse(runtime.worker.is_alive())
        bad = runtime.store.create_job('agent', {'prompt': 'bad'})
        good = runtime.store.create_job('agent', {'prompt': 'good'})
        import threading
        runtime.stopping.clear()
        def queue(engine, name, reference, title, **kwargs):
            if reference == bad:
                raise OSError('fixture queue failure')
            return enqueue(engine, name, reference, title, **kwargs)
        with patch('core.tasks.workspaces.enqueue', side_effect=queue), self.assertLogs('core.workspace_service', level='WARNING'):
            runtime.worker = threading.Thread(target=runtime.work, daemon=True)
            runtime.worker.start()
            wait_for(lambda: len(self.engine.list()) == 1)
            self.assertEqual(self.engine.list()[0]['workspace']['reference'], good)
            runtime.stop();runtime.worker.join(2)

    def test_clock_survives_database_failure_without_database_logging(self):
        original = WorkspaceStore.enqueue_due
        failed = []
        def due(store):
            if not failed:
                failed.append(True)
                raise sqlite3.OperationalError('fixture failure')
            return original(store)
        with patch.object(WorkspaceStore, 'enqueue_due', due), self.assertLogs('integrations.workspace.engine.runtime', level='WARNING'):
            self.controller.start()
            runtime = self.controller.server.runtime
            wait_for(lambda: runtime.health()['components']['clock']['failures'] == 1)
            wait_for(lambda: runtime.health()['components']['clock']['state'] == 'healthy')
            self.assertTrue(runtime.clock.is_alive())

    def test_phase_state_is_released_after_every_outcome(self):
        from integrations.workspace.engine.runtime import Cancelled
        self.controller.start()
        runtime = self.controller.server.runtime
        for error, expected in ((None,'done'),(ValueError('fixture'),'failed'),(Cancelled(),'cancelled')):
            job = runtime.store.create_job('agent', {'prompt': 'fixture'})
            def execute(*args):
                runtime.phase(job, 'execute')
                if error:
                    raise error
                return {'answer': 'fixture'}
            with self.subTest(expected=expected), patch('integrations.workspace.engine.jobs.execute_job', side_effect=execute), patch.object(runtime, 'publish_result'):
                self.assertEqual(runtime.execute(job, {} )[0], expected)
            self.assertNotIn(job, runtime.phases)

    def test_stalled_heartbeat_and_stop_are_reported(self):
        from integrations.workspace.engine.runtime import Runtime
        runtime = Runtime(WorkspaceStore(self.root/'isolated'))
        runtime.heartbeat('clock')
        with runtime.health_lock:
            runtime.heartbeats['queue']={'at': time.monotonic()-100, 'error': '', 'failures': 0}
        with patch.object(runtime.worker, 'is_alive', return_value=True), patch.object(runtime.clock, 'is_alive', return_value=True):
            self.assertEqual(runtime.health()['state'], 'degraded')
            runtime.heartbeat('queue')
            self.assertEqual(runtime.health()['state'], 'healthy')
        runtime.stop()
        self.assertEqual(runtime.health()['state'], 'stopped')
