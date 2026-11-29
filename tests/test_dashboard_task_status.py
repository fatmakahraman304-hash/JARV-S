import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from dashboard.server import DashboardServer, _DEPS_OK
from core.tasks.store import TaskStore


@unittest.skipUnless(_DEPS_OK, "requires FastAPI and uvicorn; covered by the Windows executive matrix")
class DashboardTaskStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_metadata_requires_live_https_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp))
            store.create({"id": "tabc123", "status": "running", "task": "PRIVATE", "result": "PRIVATE"})
            with patch("core.tasks.desktop.engine", return_value=SimpleNamespace(store=store)):
                server = DashboardServer()
                server._tokens["controller"] = time.time()
                transport = httpx.ASGITransport(app=server.app)
                async with httpx.AsyncClient(transport=transport, base_url="https://test") as client:
                    endpoint = "/api/task-status"
                    self.assertEqual((await client.get(endpoint)).status_code, 403)
                    headers = {"Authorization": "Bearer controller"}
                    response = await client.get(endpoint, headers=headers)
                    self.assertEqual(response.json(), {"tasks": [{"id": "tabc123", "status": "running"}]})
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual((await client.get("http://test" + endpoint, headers=headers)).status_code, 403)
                    server._tokens.clear()
                    self.assertEqual((await client.get(endpoint, headers=headers)).status_code, 403)


    async def test_cancel_only_pending_standalone_task_with_valid_secure_session(self):
        from core.tasks.engine import TaskEngine
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = TaskEngine(root / "tasks", root / "reports",
                                [Path(__file__).resolve().parents[1] / "agents"], autostart=False)
            self.addCleanup(engine.shutdown)
            eligible = engine.start("PRIVATE TASK", deliver="silent", not_before=time.time() + 3600)
            running = engine.start("Running", deliver="silent")
            engine.store.update(running["id"], status="running", started=time.time())
            resumed = engine.start("Resumed", deliver="silent")
            engine.store.update(resumed["id"], started=time.time(), attempts=1)
            graph = engine.start("Graph", deliver="silent", extra={"cognitive_ref": {"id": "graph"}})
            dispatched = engine.start("Dispatched", deliver="silent")
            engine._flags[dispatched["id"]] = {"cancel": False}
            with patch("core.tasks.desktop.engine", return_value=engine):
                server = DashboardServer()
                server._tokens["controller"] = time.time()
                transport = httpx.ASGITransport(app=server.app)
                async with httpx.AsyncClient(transport=transport, base_url="https://test") as client:
                    headers = {"Authorization": "Bearer controller"}
                    endpoint = lambda tid: f"/api/task-status/{tid}/cancel"
                    self.assertEqual((await client.post(endpoint(eligible["id"]))).status_code, 403)
                    self.assertEqual((await client.post("http://test" + endpoint(eligible["id"]), headers=headers)).status_code, 403)
                    self.assertEqual((await client.post(endpoint(eligible["id"]), headers={"Authorization": "controller"})).status_code, 403)
                    for tid in (running["id"], resumed["id"], graph["id"], dispatched["id"], "invalid"):
                        self.assertEqual((await client.post(endpoint(tid), headers=headers)).status_code, 409)
                    self.assertEqual(engine.get(eligible["id"])["status"], "scheduled")
                    response = await client.post(endpoint(eligible["id"]), headers=headers)
                    self.assertEqual(response.json(), {"id": eligible["id"], "status": "cancelled"})
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertNotIn("PRIVATE", response.text)
                    self.assertEqual(TaskStore(root / "tasks").get(eligible["id"])["status"], "cancelled")
                    self.assertEqual((await client.post(endpoint(eligible["id"]), headers=headers)).status_code, 409)
                    server._tokens.clear()
                    self.assertEqual((await client.post(endpoint(eligible["id"]), headers=headers)).status_code, 403)
            self.assertEqual(engine.get(running["id"])["status"], "running")
            self.assertEqual(engine.get(graph["id"])["status"], "queued")
            self.assertFalse(engine._flags[dispatched["id"]]["cancel"])
