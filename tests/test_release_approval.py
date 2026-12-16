"""Approving the signed release from GÜNCELLE: only after the owner's yes, only what is listed."""
import io
import os
import unittest
from unittest import mock
from urllib.error import HTTPError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import release_approval as ra

SHA = "a" * 40
CUR = "b" * 40


def runs(status, conclusion=None, name=ra.WORKFLOW_NAME):
    return {"workflow_runs": [{"id": 77, "name": name, "status": status, "conclusion": conclusion,
                               "created_at": "2026-12-16T00:00:00Z", "html_url": "https://x/77"},
                              {"id": 5, "name": "FRIDAY regression tests", "status": "completed",
                               "conclusion": "success", "created_at": "2026-12-16T00:01:00Z"}]}


class Api:
    def __init__(self, **routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, path, tok="", body=None, timeout=20, step=""):
        self.calls.append((method, path, tok, body))
        for key, val in self.routes.items():
            if key in path:
                return val(method, path, body) if callable(val) else val
        return {}


class TokenTests(unittest.TestCase):
    def test_token_shape_and_secret_storage(self):
        self.assertTrue(ra.looks_like_token("github_pat_" + "A1b2_" * 12))
        self.assertFalse(ra.looks_like_token("hello"))
        with self.assertRaises(ra.ApprovalError):
            ra.save_token("not a token")
        from memory import secret_storage
        self.assertTrue(secret_storage._sensitive(ra.TOKEN_KEY))      # encrypted at rest like other keys


class PendingTests(unittest.TestCase):
    def test_states(self):
        for status, concl, want in (("waiting", None, "waiting"), ("in_progress", None, "running"),
                                    ("queued", None, "running"), ("completed", "success", "done"),
                                    ("completed", "cancelled", "failed")):
            api = Api(**{"/actions/runs?head_sha": runs(status, concl),
                         "/compare/": {"commits": [{"commit": {"message": "Yeni arayüz\n\nayrıntı"}}]}})
            with mock.patch.object(ra, "_call", api), mock.patch.object(ra, "token", return_value=""):
                p = ra.pending(SHA, CUR)
            self.assertEqual(p["state"], want, status)
            self.assertEqual(p["run_id"], 77)
            self.assertEqual(p["changes"], ["Yeni arayüz"] if want == "waiting" else [])

    def test_no_signing_run(self):
        with mock.patch.object(ra, "_call", Api(**{"/actions/runs?head_sha": {"workflow_runs": []}})), \
                mock.patch.object(ra, "token", return_value=""):
            self.assertEqual(ra.pending(SHA)["state"], "none")


class ApproveTests(unittest.TestCase):
    def test_approves_only_friday_release_that_this_user_may_approve(self):
        waits = [{"environment": {"id": 11, "name": "friday-release"}, "current_user_can_approve": True},
                 {"environment": {"id": 12, "name": "other"}, "current_user_can_approve": True}]
        api = Api(**{"/pending_deployments": lambda m, p, b: waits if m == "GET" else {}})
        with mock.patch.object(ra, "_call", api), mock.patch.object(ra, "token", return_value="github_pat_x"):
            self.assertEqual(ra.approve(77), 1)
        post = [c for c in api.calls if c[0] == "POST"]
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0][3]["environment_ids"], [11])
        self.assertEqual(post[0][3]["state"], "approved")
        self.assertEqual(post[0][2], "github_pat_x")

    def test_refuses_without_token_or_permission(self):
        with mock.patch.object(ra, "token", return_value=""):
            with self.assertRaises(ra.ApprovalError):
                ra.approve(77)
        waits = [{"environment": {"id": 11, "name": "friday-release"}, "current_user_can_approve": False}]
        api = Api(**{"/pending_deployments": waits})
        with mock.patch.object(ra, "_call", api), mock.patch.object(ra, "token", return_value="github_pat_x"):
            with self.assertRaises(ra.ApprovalError) as c:
                ra.approve(77)
        self.assertIn("onaylayıcı", str(c.exception))
        self.assertFalse([x for x in api.calls if x[0] == "POST"])

    def test_bad_token_is_a_clear_sentence(self):
        def boom(req, timeout=20):
            raise HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"message":"Bad credentials"}'))
        with mock.patch.object(ra, "urlopen", boom), mock.patch.object(ra, "forget_token") as forget:
            with self.assertRaises(ra.ApprovalError) as c:
                ra._call("GET", "/x", "github_pat_bad", step="onayı gönderme")
        msg = str(c.exception)
        self.assertIn("Bad credentials", msg)          # GitHub's own words are shown
        self.assertIn("onayı gönderme", msg)           # and which step failed
        forget.assert_called_once()                    # so the next GÜNCELLE asks for a new token

    def test_reading_runs_needs_no_token(self):
        api = Api(**{"/actions/runs?head_sha": runs("waiting"), "/compare/": {"commits": []}})
        with mock.patch.object(ra, "_call", api), mock.patch.object(ra, "token", return_value="github_pat_x"):
            ra.pending(SHA, CUR)
        self.assertTrue(all(c[2] == "" for c in api.calls))

    def test_wait_signed(self):
        seq = iter([{"state": "waiting"}, {"state": "running"}, {"state": "running"}, {"state": "done"}])
        said = []
        with mock.patch.object(ra, "pending", side_effect=lambda sha, cur="": next(seq)):
            ra.wait_signed(SHA, progress=said.append, sleep=lambda s: None)
        self.assertEqual(said, ["İmza bekleniyor (onay gerekli)…", "Sürüm imzalanıyor…"])
        with mock.patch.object(ra, "pending", return_value={"state": "failed", "conclusion": "failure"}):
            with self.assertRaises(ra.ApprovalError):
                ra.wait_signed(SHA, sleep=lambda s: None)


class UpdaterTests(unittest.TestCase):
    def test_missing_signature_is_pending_not_rejected(self):
        from core import app_updater, update_security as us

        def get(url, **kw):
            raise HTTPError(url, 404, "Not Found", {}, None)
        with mock.patch.object(us, "enrolled", return_value=True), mock.patch.object(us, "roots", return_value=[]), \
                mock.patch.object(app_updater, "_get", get), mock.patch.object(us, "log_event") as log:
            with self.assertRaises(app_updater.SignaturePending) as c:
                app_updater._verified_release(app_updater.ROOT, SHA, "main", lambda m: None, True)
        self.assertEqual(c.exception.sha, SHA)
        log.assert_not_called()                                  # not logged as a rejected release


class WindowFlowTests(unittest.TestCase):
    """The worker asks the window; approval happens only on the approve path."""

    def _win(self):
        from types import SimpleNamespace
        from gui.window import MainWindow
        emitted = {"progress": [], "done": [], "ask": []}
        w = SimpleNamespace(
            _update_progress_sig=SimpleNamespace(emit=emitted["progress"].append),
            _update_done_sig=SimpleNamespace(emit=lambda c, m: emitted["done"].append((c, m))),
            _update_approval_sig=SimpleNamespace(emit=emitted["ask"].append),
            _update_when_published=MainWindow._update_when_published)
        return (lambda *a: MainWindow._update_work(w, *a)), emitted

    def test_waiting_release_asks_and_approves_nothing(self):
        from core import app_updater
        work, out = self._win()
        with mock.patch.object(app_updater, "update", side_effect=app_updater.SignaturePending(SHA, CUR, "main")), \
                mock.patch.object(ra, "pending", return_value={"state": "waiting", "run_id": 77, "changes": ["x"]}), \
                mock.patch.object(ra, "approve") as appr:
            work()
        appr.assert_not_called()
        self.assertEqual(out["ask"][0]["run_id"], 77)
        self.assertEqual(out["ask"][0]["current"], CUR)
        self.assertEqual(out["done"], [])

    def test_after_yes_it_approves_waits_and_updates(self):
        from core import app_updater
        work, out = self._win()
        with mock.patch.object(app_updater, "update", return_value=(True, "Güncellendi · aaaaaaaa")), \
                mock.patch.object(ra, "approve") as appr, mock.patch.object(ra, "wait_signed") as wait:
            work(77, SHA)
        appr.assert_called_once_with(77)
        wait.assert_called_once()
        self.assertEqual(out["done"], [(True, "Güncellendi · aaaaaaaa")])

    def test_already_approved_just_waits(self):
        from core import app_updater
        work, out = self._win()
        calls = iter([app_updater.SignaturePending(SHA, CUR, "main"), (True, "ok")])

        def upd(progress=None):
            v = next(calls)
            if isinstance(v, Exception):
                raise v
            return v
        with mock.patch.object(app_updater, "update", side_effect=upd), \
                mock.patch.object(ra, "pending", return_value={"state": "running", "run_id": 77}), \
                mock.patch.object(ra, "wait_signed") as wait, mock.patch.object(ra, "approve") as appr:
            work()
        appr.assert_not_called()
        wait.assert_called_once()
        self.assertEqual(out["done"], [(True, "ok")])


if __name__ == "__main__":
    unittest.main()


class DialogTests(unittest.TestCase):
    def test_cancel_approves_nothing_and_shows_the_changes(self):
        from PyQt6.QtWidgets import QApplication, QMessageBox
        from types import SimpleNamespace
        from gui.window import MainWindow
        app = QApplication.instance() or QApplication([])
        seen = {}

        def fake_exec(box):
            seen["text"] = box.text()
            return 0
        done = []
        from PyQt6.QtWidgets import QWidget
        w2 = QWidget()
        w2._update_done = lambda c, m: done.append(m)
        w2._run_update_worker = mock.Mock()
        with mock.patch.object(QMessageBox, "exec", fake_exec):
            MainWindow._ask_release_approval(w2, {"sha": SHA, "run_id": 77, "changes": ["Yeni arayüz", "Video"]})
        self.assertIn("Yeni arayüz", seen["text"])
        self.assertIn("Video", seen["text"])
        w2._run_update_worker.assert_not_called()
        self.assertIn("onaylanmadı", done[0])


class PublishLagTests(unittest.TestCase):
    def test_signed_but_not_yet_published_is_retried(self):
        from core import app_updater
        from gui.window import MainWindow
        calls = iter([app_updater.SignaturePending(SHA, CUR, "main")] * 2 + [(True, "ok")])

        def upd(progress=None):
            v = next(calls)
            if isinstance(v, Exception):
                raise v
            return v
        said = []
        with mock.patch("time.sleep"):
            out = MainWindow._update_when_published(upd, said.append, ra, tries=5, pause=0)
        self.assertEqual(out, (True, "ok"))
        self.assertIn("İmzalı sürüm yayımlanıyor…", said)

    def test_gives_up_with_a_sentence(self):
        from core import app_updater
        from gui.window import MainWindow

        def upd(progress=None):
            raise app_updater.SignaturePending(SHA, CUR, "main")
        with mock.patch("time.sleep"), self.assertRaises(ra.ApprovalError):
            MainWindow._update_when_published(upd, lambda m: None, ra, tries=2, pause=0)
