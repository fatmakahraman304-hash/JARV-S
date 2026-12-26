"""The repository's name stands in several places that cannot read it from one another: the updater, the receiver app (Java), the page.
On 25.12.2026 it was renamed (JARV-S → FRIDAY) and the phone's page, the projector's app and an approval stopped arriving. They say one name."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import adb_control, app_updater, release_approval, sync_hub

ROOT = Path(__file__).resolve().parents[1]
OWNER, NAME = app_updater.REPOSITORY.split("/")


class OneName(unittest.TestCase):
    def text(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_every_part_says_the_same(self):
        java = self.text("android-receiver/app/src/main/java/com/aether/alici/ReceiverService.java")
        self.assertEqual(re.search(r'String REPO = "([^"]+)"', java)[1], NAME)
        self.assertEqual(re.search(r'String HOST = "([^"]+)"', java)[1], f"{OWNER}.github.io")
        self.assertEqual(json.loads(self.text("update_channel.json"))["repository"], app_updater.REPOSITORY)
        self.assertEqual(release_approval.REPOSITORY, app_updater.REPOSITORY)
        self.assertEqual(sync_hub.WEB_URL, f"https://{OWNER}.github.io/{NAME}/")
        for url in (adb_control.ALICI_APK, adb_control.ALICI_MANIFEST, adb_control.ALICI_KEYRING, adb_control.ALICI_VERSION_URL):
            self.assertTrue(url.startswith(f"https://github.com/{app_updater.REPOSITORY}/releases/download/alici/"), url)
        for page in ("web/app.js", "web/alici/index.html"):
            found = re.findall(rf"{OWNER}/([\w-]+)/releases", self.text(page))
            self.assertTrue(found and set(found) == {NAME}, (page, found))

    def test_no_former_name_is_left_where_something_is_opened(self):
        former = {name.split("/")[1] for name in app_updater.FORMER} | {"MARK-LVII"}
        for path in [*ROOT.glob("android-receiver/app/src/**/*.java"), *ROOT.glob("web/**/*.js"), *ROOT.glob("web/**/*.html"), *ROOT.glob(".github/workflows/*.yml")]:
            text = path.read_text(encoding="utf-8")
            self.assertFalse([n for n in former if n in text], path.name)

    def test_the_receiver_trusts_only_its_own_page(self):
        bridge = self.text("android-receiver/app/src/main/java/com/aether/alici/Bridge.java")
        self.assertIn('path.startsWith("/" + ReceiverService.REPO + "/")', bridge)
        self.assertIn("ReceiverService.HOST.equalsIgnoreCase(origin.getHost())", bridge)


class AnOlderInstallation(unittest.TestCase):
    def test_it_still_counts_as_friday(self):
        from plugins import github_develop as g
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "Eski"
            (old / ".git").mkdir(parents=True)
            (old / "update_channel.json").write_text(json.dumps({"repository": app_updater.FORMER[0]}), encoding="utf-8")
            self.assertEqual(g._development_workspace(Path(d)), old)

    def test_the_prepared_update_takes_it_and_nobody_elses(self):
        import sys
        from tools import update_prepared_install as up
        for name, taken in ((app_updater.FORMER[0], True), (app_updater.REPOSITORY, True), ("someone/FRIDAY", False)):
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                target = Path(d).resolve()
                for file in ("main.py", "ui.py"):
                    (target / file).write_text("", encoding="utf-8")
                (target / "update_channel.json").write_text(json.dumps({"repository": name}), encoding="utf-8")
                with mock.patch.object(sys, "prefix", str(target / ".venv")), mock.patch.object(sys, "base_prefix", "/x"), \
                        mock.patch.object(up.subprocess, "run", side_effect=subprocess.TimeoutExpired("pip", 1)) as run, \
                        self.assertRaises((RuntimeError, subprocess.SubprocessError)):
                    up.apply(target, progress=lambda _t: None)
                self.assertEqual(run.called, taken)            # it came as far as asking pip


if __name__ == "__main__":
    unittest.main()
