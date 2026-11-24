"""토글 엔진 테스트 — 가짜 HOME에서만 동작 (실제 설정은 건드리지 않음)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402

REAL_HOME = os.path.expanduser("~")


def snapshot(home):
    """HOME 아래 관련 파일/링크의 상태를 통째로 기록."""
    out = {}
    for rel in (".claude/settings.json", ".claude.json"):
        p = os.path.join(home, rel)
        if os.path.exists(p):
            out[rel] = open(p, "rb").read()
    for d in (".claude/skills", ".claude/commands"):
        full = os.path.join(home, d)
        for name in sorted(os.listdir(full)) if os.path.isdir(full) else []:
            p = os.path.join(full, name)
            out[f"{d}/{name}"] = ("link", os.readlink(p)) if os.path.islink(p) else ("entry",)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ss-test-")
        c = os.path.join(self.home, ".claude")
        self.src = os.path.join(self.home, "Desktop", "Skill")
        os.makedirs(os.path.join(self.src, "주식_krx", ), exist_ok=True)
        with open(os.path.join(self.src, "주식_krx", "SKILL.md"), "w") as f:
            f.write("---\nname: krx-cli\ndescription: Query KRX market data. More text.\n---\nbody")
        os.makedirs(os.path.join(c, "skills", "synced", "org_acct", "pdf"))
        os.symlink(os.path.join(self.src, "주식_krx"), os.path.join(c, "skills", "krx-cli"))
        os.makedirs(os.path.join(c, "skills", "new-skill"))
        with open(os.path.join(c, "skills", "new-skill", "SKILL.md"), "w") as f:
            f.write("---\nname: new-skill\ndescription: >\n  Does a new thing.\n---\n")
        os.makedirs(os.path.join(c, "commands"))
        with open(os.path.join(c, "commands", "mail.md"), "w") as f:
            f.write("# 메일 작성\n")
        with open(os.path.join(c, "settings.json"), "w") as f:
            f.write('{\n  "permissions": {"allow": ["Bash(ls)"]},\n  "enabledPlugins": {\n'
                    '    "a@m": true,\n    "b@m": false\n  },\n  "theme": "dark"\n}\n')
        with open(os.path.join(self.home, ".claude.json"), "w") as f:
            f.write(json.dumps({"numStartups": 3, "mcpServers": {
                "notion": {"type": "http", "url": "https://mcp.notion.com/mcp"},
                "rea": {"command": "rea", "args": ["mcp"]},
                "zeta": {"command": "z"}}, "claudeAiMcpEverConnected": ["claude.ai Gmail"],
                "projects": {}}, indent=2, ensure_ascii=False))
        self.store = core.Store(core.Paths(self.home))

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def item(self, iid):
        return next(i for i in self.store.scan() if i["id"] == iid)


class ScanTests(Base):
    def test_finds_all_kinds(self):
        ids = {i["id"] for i in self.store.scan()}
        for want in ("skill:krx-cli", "skill:new-skill", "command:mail", "plugin:a@m", "plugin:b@m",
                     "mcp:notion", "mcp:rea", "cloud:Gmail", "synced:pdf"):
            self.assertIn(want, ids)
        self.assertNotIn("skill:synced", ids)

    def test_meta_and_fallback_description(self):
        krx = self.item("skill:krx-cli")
        self.assertEqual(krx["name"], "한국 주식 시세")
        self.assertEqual(krx["group"], "stock")
        new = self.item("skill:new-skill")
        self.assertEqual(new["desc"], "Does a new thing.")
        self.assertEqual(new["group"], "etc")
        self.assertTrue(self.item("cloud:Gmail")["readonly"])

    def test_group_override(self):
        self.store.set_group("skill:new-skill", "dev")
        self.assertEqual(self.item("skill:new-skill")["group"], "dev")


class ToggleTests(Base):
    def roundtrip(self, iid):
        before = snapshot(self.home)
        start = self.item(iid)["enabled"]
        self.store.set_enabled(iid, not start)
        self.assertEqual(self.item(iid)["enabled"], not start)
        self.assertNotEqual(snapshot(self.home), before)
        self.store.set_enabled(iid, start)
        self.assertEqual(self.item(iid)["enabled"], start)
        self.assertEqual(snapshot(self.home), before, f"{iid}: 원래대로 복원되지 않음")

    def test_skill_roundtrip_keeps_source(self):
        self.roundtrip("skill:krx-cli")
        self.assertTrue(os.path.exists(os.path.join(self.src, "주식_krx", "SKILL.md")))

    def test_skill_off_moves_link_only(self):
        self.store.set_enabled("skill:krx-cli", False)
        off = os.path.join(self.home, ".claude", "skills-off", "krx-cli")
        self.assertTrue(os.path.islink(off))
        self.assertTrue(os.path.isdir(os.path.join(self.src, "주식_krx")))

    def test_command_roundtrip(self):
        self.roundtrip("command:mail")

    def test_plugin_roundtrip_both_ways(self):
        self.roundtrip("plugin:a@m")
        self.roundtrip("plugin:b@m")

    def test_plugin_edit_keeps_other_settings(self):
        self.store.set_enabled("plugin:a@m", False)
        d = json.load(open(os.path.join(self.home, ".claude", "settings.json")))
        self.assertEqual(d["theme"], "dark")
        self.assertEqual(d["permissions"], {"allow": ["Bash(ls)"]})

    def test_mcp_roundtrip_keeps_order(self):
        self.roundtrip("mcp:rea")  # 가운데 항목 — 순서까지 복원돼야 함

    def test_mcp_off_is_kept_in_vault(self):
        self.store.set_enabled("mcp:notion", False)
        vault = json.load(open(os.path.join(self.home, ".claude", "skill-switch", "mcp-off.json")))
        self.assertEqual(vault["servers"]["notion"]["config"]["url"], "https://mcp.notion.com/mcp")
        self.assertFalse(self.item("mcp:notion")["enabled"])

    def test_backup_created_and_pruned(self):
        for _ in range(7):
            self.store.set_enabled("plugin:a@m", False)
            self.store.set_enabled("plugin:a@m", True)
        bdir = os.path.join(self.home, ".claude", "skill-switch", "backup")
        self.assertLessEqual(len(os.listdir(bdir)), core.MAX_BACKUPS)
        self.assertGreater(len(os.listdir(bdir)), 0)

    def test_cloud_is_readonly(self):
        with self.assertRaises(core.SwitchError):
            self.store.set_enabled("cloud:Gmail", False)

    def test_rejects_path_tricks(self):
        for bad in ("skill:../settings.json", "skill:synced", "command:../x"):
            with self.assertRaises(core.SwitchError):
                self.store.set_enabled(bad, False)

    def test_failed_verification_restores_backup(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        before = open(path, "rb").read()
        with self.assertRaises(core.SwitchError):
            self.store._write_json_checked(path, "{ broken json", lambda d: True)
        self.assertEqual(open(path, "rb").read(), before)


class RealFileRoundtrip(unittest.TestCase):
    """내 컴퓨터의 실제 설정 파일 '복사본'으로 끄고 켜기 → 바이트 단위로 같은지."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ss-real-")
        os.makedirs(os.path.join(self.home, ".claude"))
        for rel in (".claude/settings.json", ".claude.json", ".claude/plugins/installed_plugins.json"):
            src = os.path.join(REAL_HOME, rel)
            if not os.path.exists(src):
                self.skipTest(f"{rel} 없음")
            os.makedirs(os.path.dirname(os.path.join(self.home, rel)), exist_ok=True)
            shutil.copy2(src, os.path.join(self.home, rel))
        self.store = core.Store(core.Paths(self.home))

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_every_plugin_and_mcp_roundtrips(self):
        items = [i for i in self.store.scan() if i["kind"] in ("plugin", "mcp")]
        self.assertTrue(items)
        for it in items:
            before = snapshot(self.home)
            self.store.set_enabled(it["id"], not it["enabled"])
            self.store.set_enabled(it["id"], it["enabled"])
            self.assertEqual(snapshot(self.home), before, it["id"])


if __name__ == "__main__":
    unittest.main()


class NewItemTests(Base):
    """새로 설치된 항목 감지 → 자동 분류 → 정리."""

    def install_skill(self, name, desc):
        d = os.path.join(self.home, ".claude", "skills", name)
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write(f"---\nname: {name}\ndescription: {desc}\n---\n")

    def test_first_run_marks_everything_known(self):
        self.assertFalse(any(i["new"] for i in self.store.scan()))

    def test_new_skill_flagged_and_classified(self):
        self.store.scan()  # 첫 실행 기록
        self.install_skill("fastapi-crud", "Build REST API endpoints with FastAPI and PostgreSQL database models.")
        it = self.item("skill:fastapi-crud")
        self.assertTrue(it["new"])
        self.assertEqual(it["group"], "backend")
        self.assertIn("app", it["suggested_presets"])
        self.assertNotIn("minimal", it["suggested_presets"])

    def test_frontend_skill_goes_to_design_and_app(self):
        self.store.scan()
        self.install_skill("react-forms", "Accessible React form components styled with Tailwind CSS.")
        it = self.item("skill:react-forms")
        self.assertEqual(it["group"], "design")
        self.assertIn("app", it["suggested_presets"])

    def test_unrelated_skill_not_in_app_mode(self):
        self.store.scan()
        self.install_skill("kospi-watch", "코스피 주식 시세를 알려줌")
        it = self.item("skill:kospi-watch")
        self.assertEqual(it["group"], "stock")
        self.assertNotIn("app", it["suggested_presets"])
        self.assertIn("stock", it["suggested_presets"])

    def test_adopt_adds_to_presets_and_clears_new(self):
        self.store.scan()
        self.install_skill("fastapi-crud", "Build REST API endpoints with FastAPI and PostgreSQL.")
        self.store.adopt(["skill:fastapi-crud"])
        it = self.item("skill:fastapi-crud")
        self.assertFalse(it["new"])
        self.assertIn("app", it["presets"])
        app = next(p for p in self.store.presets() if p["id"] == "app")
        self.assertIn("skill:fastapi-crud", app["on"])
        self.assertEqual(self.store.group_overrides()["skill:fastapi-crud"], "backend")

    def test_keyword_word_boundary(self):
        self.assertFalse(core._kw_in("ui", "build tools"))
        self.assertTrue(core._kw_in("ui", "a ui kit"))
        self.assertTrue(core._kw_in("주식", "한국주식 조회"))
