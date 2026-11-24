"""인기 탭 테스트 — 가짜 GitHub + 가짜 HOME (인터넷·실제 설정 안 씀)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402
import discover  # noqa: E402


def repo(name, stars, created="2026-01-01T00:00:00Z"):
    return {"full_name": name, "name": name.split("/")[1], "stargazers_count": stars, "created_at": created,
            "pushed_at": "2026-11-20T00:00:00Z", "html_url": f"https://github.com/{name}", "default_branch": "main",
            "description": f"{name} desc", "forks_count": 1, "topics": ["claude-code"], "license": {"spdx_id": "MIT"}}


class FakeGH:
    def __init__(self, repos, trees, raws):
        self.repos, self.trees, self.raws, self.calls = repos, trees, raws, 0

    def api(self, path, **params):
        self.calls += 1
        if path == "search/repositories":
            return {"items": self.repos}
        name = path.split("/git/trees/")[0].removeprefix("repos/")
        return {"tree": [{"type": "blob", "path": p} for p in self.trees.get(name, [])]}

    def raw(self, repo, ref, path):
        return self.raws.get((repo, path))

    def readme(self, repo):
        return "# Hello"


class DiscoverTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ss-disc-")
        os.makedirs(os.path.join(self.home, ".claude", "skills"))
        self.paths = core.Paths(self.home)
        self.gh = FakeGH(
            [repo("a/plug", 1000), repo("b/skills", 500), repo("c/awesome-list", 99999)],
            {"a/plug": [".claude-plugin/marketplace.json", "README.md"],
             "b/skills": ["one/SKILL.md", "two/SKILL.md", "tests/x/SKILL.md"],
             "c/awesome-list": ["README.md"]},
            {("a/plug", ".claude-plugin/marketplace.json"): json.dumps(
                {"name": "plugmk", "plugins": [{"name": "p1", "description": "first"}, {"name": "bad name!"}]}),
             ("b/skills", "one/SKILL.md"): "---\nname: one-skill\ndescription: does one\n---\n"},
        )
        self.d = discover.Discover(self.paths, gh=self.gh)
        mock.patch.object(discover, "claude_bin", return_value=None).start()  # 한국어 생성 끔
        self.addCleanup(mock.patch.stopall)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_refresh_keeps_only_installable(self):
        self.d.refresh()
        items = {i["repo"]: i for i in self.d.status()["items"]}
        self.assertEqual(set(items), {"a/plug", "b/skills"})  # 설치할 게 없는 목록 저장소는 제외
        self.assertEqual(items["a/plug"]["marketplace"], "plugmk")
        self.assertEqual([s["name"] for s in items["a/plug"]["items"]], ["p1"])  # 이상한 이름 제외
        self.assertEqual([s["name"] for s in items["b/skills"]["items"]], ["one-skill", "two"])  # tests/ 제외
        self.assertEqual(items["b/skills"]["items"][0]["desc"], "does one")
        self.assertFalse(self.d.stale())

    def test_inspect_cached_by_pushed_at(self):
        self.d.refresh()
        before = self.gh.calls
        self.d.refresh()
        self.assertEqual(self.gh.calls - before, len(discover.QUERIES) + len(discover.NEW_QUERIES))  # 검색만 다시

    def test_hot_score_uses_history(self):
        hist = {"2026-11-20": {"x/y": 100}, "2026-11-23": {"x/y": 190}}
        self.assertEqual(discover.hot_score("x/y", 200, "2026-01-01T00:00:00Z", hist, "2026-11-24"), (25.0, "recent"))
        score, basis = discover.hot_score("z/w", 300, "2026-11-21T00:00:00Z", {}, "2026-11-24")
        self.assertEqual(basis, "avg")
        self.assertGreater(score, 50)

    def test_installed_state(self):
        self.d.refresh()
        with open(self.paths.settings, "w") as f:
            json.dump({"enabledPlugins": {"p1@plugmk": True}}, f)
        os.symlink(self.home, os.path.join(self.paths.skills, "two"))
        items = {i["repo"]: i for i in self.d.status()["items"]}
        self.assertEqual(items["a/plug"]["installed"], "all")
        self.assertEqual(items["b/skills"]["installed"], "some")

    def test_install_rejects_unknown(self):
        self.d.refresh()
        with self.assertRaises(discover.DiscoverError):
            self.d.install("evil/repo")
        with self.assertRaises(discover.DiscoverError):
            self.d.install("a/plug", ["not-in-list"])

    def test_plugin_install_command(self):
        self.d.refresh()
        with mock.patch.object(discover, "claude_bin", return_value="/bin/claude"), \
                mock.patch.object(self.d, "_run", return_value=(0, "ok")) as run:
            r = self.d.install("a/plug")
        self.assertEqual(r["done"], ["p1"])
        self.assertEqual(run.call_args[0][0],
                         ["/bin/claude", "plugin", "install", "p1", "--marketplace", "a/plug", "--scope", "user"])

    def test_skill_install_links(self):
        self.d.refresh()
        dest = os.path.join(self.d.skill_root, "skills")

        def fake_run(cmd, timeout=300, cwd=None):
            if "clone" in cmd:  # 가짜 clone: 폴더만 만듦
                for sub in ("one", "two"):
                    os.makedirs(os.path.join(dest, sub))
                    open(os.path.join(dest, sub, "SKILL.md"), "w").close()
            return 0, ""
        with mock.patch.object(self.d, "_run", side_effect=fake_run):
            r = self.d.install("b/skills", ["one-skill"])
        self.assertEqual(r["done"], ["one-skill"])
        link = os.path.join(self.paths.skills, "one-skill")
        self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(dest, "one")))


if __name__ == "__main__":
    unittest.main()
