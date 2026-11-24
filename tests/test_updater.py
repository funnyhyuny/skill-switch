"""업데이트 테스트 — 가짜 앱 폴더·가짜 HOME에서, GitHub 대신 직접 만든 압축파일 사용."""
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import updater  # noqa: E402

REQ = {"core.py": "x = 1\n", "server.py": "y = 2\n", "updater.py": "z = 3\n", "meta.json": "{}",
       "static/index.html": "<html>new</html>"}


def make_tar(version, extra=None, files=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, text in {**(files if files is not None else REQ), "VERSION": version, **(extra or {})}.items():
            data = text.encode()
            info = tarfile.TarInfo(f"owner-skill-switch-abc123/{name}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = os.path.join(self.tmp, "app")
        os.makedirs(os.path.join(self.app, "static"))
        for n, t in {**REQ, "core.py": "old\n", "VERSION": "1.0.0",
                     "update.json": json.dumps({"repo": "o/r"})}.items():
            with open(os.path.join(self.app, n), "w") as f:
                f.write(t)
        self.p = [mock.patch.object(updater, "APP_DIR", self.app),
                  mock.patch.dict(os.environ, {"HOME": os.path.join(self.tmp, "home")})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp)

    def fake_get(self, latest, tar):
        def _get(url, **kw):
            if url.endswith("/releases/latest"):
                return json.dumps({"tag_name": f"v{latest}", "body": "고친 점"}).encode()
            return tar
        return mock.patch.object(updater, "_get", side_effect=_get)

    def test_version_compare(self):
        self.assertGreater(updater.parse("1.10.0"), updater.parse("1.9.9"))
        self.assertEqual(updater.parse("v2"), (2, 0, 0))

    def test_check_shows_available(self):
        with self.fake_get("1.1.0", b""):
            info = updater.Updater().check()
        self.assertTrue(info["available"])
        self.assertEqual(info["latest"], "1.1.0")
        self.assertEqual(info["notes"], "고친 점")

    def test_check_not_available_when_same(self):
        with self.fake_get("1.0.0", b""):
            self.assertFalse(updater.Updater().check()["available"])

    def test_apply_installs_and_backs_up(self):
        with self.fake_get("1.1.0", make_tar("1.1.0", {"core.py": "new = 1\n"})):
            self.assertEqual(updater.Updater().apply(), "1.1.0")
        self.assertEqual(open(os.path.join(self.app, "VERSION")).read(), "1.1.0")
        self.assertEqual(open(os.path.join(self.app, "core.py")).read(), "new = 1\n")
        bdir = os.path.join(self.tmp, "home", ".claude", "skill-switch", "app-backup")
        b = os.listdir(bdir)[0]
        self.assertEqual(open(os.path.join(bdir, b, "core.py")).read(), "old\n")

    def test_apply_rejects_broken_release(self):
        with self.fake_get("1.1.0", make_tar("1.1.0", {"server.py": "def (:\n"})):
            with self.assertRaises(updater.UpdateError):
                updater.Updater().apply()
        self.assertEqual(open(os.path.join(self.app, "VERSION")).read(), "1.0.0")

    def test_apply_rejects_missing_files(self):
        with self.fake_get("1.1.0", make_tar("1.1.0", files={"core.py": "x=1"})):
            with self.assertRaises(updater.UpdateError):
                updater.Updater().apply()
        self.assertEqual(open(os.path.join(self.app, "core.py")).read(), "old\n")

    def test_only_github_api_urls(self):
        with self.assertRaises(updater.UpdateError):
            updater._get("https://evil.example.com/x")


if __name__ == "__main__":
    unittest.main()
