"""자동 한국어 설명 테스트 — 진짜 claude는 부르지 않고 가짜 응답으로 확인."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import translator  # noqa: E402
from test_core import Base  # noqa: E402

GROUPS = {"dev", "etc", "docs"}


def good(name="새 기능", desc="새로운 일을 해줌", group="dev"):
    return {"name": name, "icon": "🆕", "desc": desc, "group": group,
            "detail": {"summary": "새로운 일을 대신 해주는 스킬이에요.", "uses": ["새 일을 할 때"], "notes": []}}


class ParseTests(unittest.TestCase):
    def test_extracts_json_from_chatter(self):
        text = "여기 있어요:\n" + json.dumps({"skill:x": good()}, ensure_ascii=False) + "\n끝"
        out = translator.parse_reply(text, ["skill:x"], GROUPS)
        self.assertEqual(out["skill:x"]["name"], "새 기능")
        self.assertEqual(out["skill:x"]["detail"]["uses"], ["새 일을 할 때"])

    def test_rejects_english_or_broken(self):
        self.assertEqual(translator.parse_reply("not json", ["a"], GROUPS), {})
        eng = json.dumps({"a": good(desc="Does a thing")})
        self.assertEqual(translator.parse_reply(eng, ["a"], GROUPS), {})

    def test_unknown_group_falls_back_to_etc_and_ignores_extra_ids(self):
        text = json.dumps({"a": good(group="nope"), "zzz": good()}, ensure_ascii=False)
        out = translator.parse_reply(text, ["a"], GROUPS)
        self.assertEqual(out["a"]["group"], "etc")
        self.assertNotIn("zzz", out)


class TranslatorTests(Base):
    def run_translator(self, ask):
        t = translator.Translator(self.store, ask=ask)
        t.kick(self.store.scan())
        t.thread.join(5)
        return t

    def test_new_skill_gets_korean_name_desc_detail(self):
        seen = []

        def ask(items, groups):
            seen.extend(i["id"] for i in items)
            return {i["id"]: good() for i in items if i["id"] == "skill:new-skill"}

        self.run_translator(ask)
        it = self.item("skill:new-skill")
        self.assertEqual((it["name"], it["desc"], it["group"]), ("새 기능", "새로운 일을 해줌", "dev"))
        self.assertTrue(it["detail"]["summary"])
        # meta.json에 없는 새 항목을 먼저 물어봄
        self.assertNotIn(seen[0], self.store.meta["items"])

    def test_meta_name_wins_but_detail_added(self):
        self.run_translator(lambda items, groups: {i["id"]: good(name="덮어쓰기") for i in items})
        krx = self.item("skill:krx-cli")
        self.assertEqual(krx["name"], "한국 주식 시세")  # 직접 정한 이름은 그대로
        self.assertTrue(krx["detail"]["summary"])          # 상세만 추가

    def test_failure_keeps_english_and_waits_before_retry(self):
        calls = []
        t = self.run_translator(lambda items, groups: calls.append(1) or {})
        self.assertEqual(self.item("skill:new-skill")["desc"], "Does a new thing.")
        n = len(calls)
        t.kick(self.store.scan())  # 바로 다시 불러도 10분 안에는 재시도 안 함
        if t.thread:
            t.thread.join(5)
        self.assertEqual(len(calls), n)

    def test_source_text_reads_skill_file(self):
        it = next(i for i in self.store.scan() if i["id"] == "skill:krx-cli")
        self.assertIn("Query KRX market data", self.store.source_text(it))


if __name__ == "__main__":
    unittest.main()
