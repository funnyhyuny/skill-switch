"""GitHub 검색 + 설치 흐름(그룹 넣기·꺼두기) 테스트 — 가짜 GitHub, 가짜 HOME."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import discover  # noqa: E402
import server  # noqa: E402
from test_core import Base  # noqa: E402
from test_discover import DiscoverTest  # noqa: E402


class SearchTest(DiscoverTest):
    def test_search_keeps_only_installable_and_is_findable(self):
        items = self.d.search("pdf")
        self.assertEqual({i["repo"] for i in items}, {"a/plug", "b/skills"})
        self.assertTrue(all(i["search"] for i in items))
        self.d.search_state = {"q": "pdf", "items": items, "searching": False, "error": None}
        st = self.d.status()["search"]
        self.assertEqual(st["q"], "pdf")
        self.assertEqual(st["items"][0]["installed"], "none")
        self.assertEqual(self.d._find("b/skills")["kind"], "skill")  # 상세·설치에서 찾을 수 있음

    def test_search_rejects_bad_query(self):
        for q in ("", "a" * 61, "x; rm -rf /"):
            with self.assertRaises(discover.DiscoverError):
                self.d.search_async(q)

    def test_item_ids(self):
        self.d.search_state["items"] = self.d.search("x")
        self.assertEqual(self.d.item_ids("a/plug", ["p1"]), {"p1": "plugin:p1@plugmk"})
        self.assertEqual(self.d.item_ids("b/skills", ["two"]), {"two": "skill:two"})


class AfterInstallTest(Base):
    """설치가 끝난 뒤: 고른 그룹에 넣고, 꺼둔 채로, '새 항목'으로 다시 묻지 않음."""

    def setUp(self):
        super().setUp()
        self.store.new_items(self.store.scan())  # 첫 실행 기록
        self.app = server.App(self.store)
        self.app.translator.available = False
        # 방금 설치된 스킬 흉내
        d = os.path.join(self.home, ".claude", "skills", "fresh")
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write("---\nname: fresh\ndescription: Makes PDF reports.\n---\n")
        mock.patch.object(self.app.discover, "item_ids", return_value={"fresh": "skill:fresh"}).start()
        self.addCleanup(mock.patch.stopall)

    def test_puts_in_chosen_group_turned_off(self):
        out = self.app.after_install("o/r", ["fresh"], "docs")
        self.assertEqual(out, [{"id": "skill:fresh", "name": "fresh", "icon": out[0]["icon"], "enabled": False, "group": "docs"}])
        it = self.item("skill:fresh")
        self.assertFalse(it["enabled"])
        self.assertFalse(it["new"])
        self.assertEqual(self.store.group_overrides()["skill:fresh"], "docs")
        self.store.set_enabled("skill:fresh", True)  # 🔌 켜기
        self.assertTrue(self.item("skill:fresh")["enabled"])

    def test_adopt_with_chosen_groups_and_bad_group_ignored(self):
        self.store.adopt(["skill:fresh"], {"skill:fresh": "nope"})
        self.assertNotEqual(self.store.group_overrides().get("skill:fresh"), "nope")
        self.store.adopt(["skill:fresh"], {"skill:fresh": "data"})
        self.assertEqual(self.store.group_overrides()["skill:fresh"], "data")

    def test_new_items_hidden_while_installing(self):
        self.app.installing = 1
        self.assertEqual(self.app.state()["new_count"], 0)
        self.app.installing = 0
        self.assertEqual(self.app.state()["new_count"], 1)


if __name__ == "__main__":
    unittest.main()
