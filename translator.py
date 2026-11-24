"""스킬·플러그인·커넥터에 한국어 이름·한 줄 설명·상세 설명을 자동으로 붙인다.

meta.json에 없는 새 항목(이름·한 줄 설명)과, 상세 설명이 아직 없는 모든 항목을 찾아
설치된 Claude Code(`claude -p`)에게 백그라운드로 물어보고,
결과를 ~/.claude/skill-switch/auto-meta.json에 저장한다(앱 업데이트해도 유지).
API 키가 필요 없고, claude가 없거나 실패하면 원래 영어 설명을 그대로 보여준다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

import core

BATCH = 8              # 한 번에 물어볼 항목 수
TIMEOUT = 240          # 초
RETRY_AFTER = 10 * 60  # 실패한 항목은 10분 뒤 다시 시도
PENDING_TEXT = "한국어 설명 만드는 중…"
HANGUL = re.compile(r"[가-힣]")


def find_claude():
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    for p in (os.path.join(home, ".local", "bin", "claude"), os.path.join(home, ".claude", "local", "claude"),
              "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def build_prompt(items, groups):
    group_lines = "\n".join(f'- "{g["id"]}": {g["name"]}' for g in groups)
    payload = [{"id": i["id"], "kind": i["kind"], "key": i["key"], "source": i.get("source") or i.get("raw_desc") or ""}
               for i in items]
    return f"""Claude Code에 설치된 스킬/플러그인/커넥터를 한국어 스위치 앱에 보여주려고 한다.
kind 뜻: skill=스킬, command=슬래시 명령, plugin=플러그인, mcp=MCP 커넥터, cloud=claude.ai 커넥터, synced=claude.ai 계정 스킬.
source는 원문(설명·문서 일부)이다. 원문에 근거해서만 쓰고, 모르는 내용은 지어내지 마라.

각 항목마다:
- name: 한국어 짧은 이름 (2~12자, 고유명사·제품명은 영어 그대로 써도 됨. 예: "React 성능 가이드", "노션", "보안 경고")
- icon: 내용에 맞는 이모지 1개
- desc: 무엇을 해주는지 한국어 한 줄 (25자 안팎, "~해줌" 말투. 예: "코스피·코스닥 시세를 찾아줌")
- group: 아래 그룹 id 중 가장 알맞은 것 하나
{group_lines}
- detail: 자세한 한국어 설명. 개발을 잘 모르는 사람도 이해하게 쉬운 말로, "~해요" 말투로.
  - summary: 무엇이고 무엇을 해주는지 2~3문장
  - uses: 이럴 때 켜두면 좋음 — 구체적인 상황 2~4개 (각 한 문장)
  - notes: 알아두면 좋은 점 0~2개 (예: 필요한 프로그램, 다른 항목과 겹침, 자동으로 불려옴). 없으면 []

항목:
{json.dumps(payload, ensure_ascii=False, indent=1)}

JSON 객체 하나만 출력하라. 설명 문장, 코드블록 표시(```) 없이.
형식: {{"<id>": {{"name": "...", "icon": "...", "desc": "...", "group": "...", "detail": {{"summary": "...", "uses": ["..."], "notes": ["..."]}}}}, ...}}"""


def _clean_list(v, n, size):
    if not isinstance(v, list):
        return []
    return [str(x).strip()[:size] for x in v if str(x).strip()][:n]


def parse_reply(text, wanted_ids, group_ids):
    """claude 응답에서 JSON을 꺼내 검사한다. 형식이 맞는 항목만 돌려준다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    out = {}
    for iid in wanted_ids:
        v = data.get(iid)
        if not isinstance(v, dict):
            continue
        name = str(v.get("name") or "").strip()[:24]
        desc = str(v.get("desc") or "").strip()[:48]
        icon = str(v.get("icon") or "").strip()[:4]
        group = v.get("group") if v.get("group") in group_ids else "etc"
        d = v.get("detail") if isinstance(v.get("detail"), dict) else {}
        summary = str(d.get("summary") or "").strip()[:400]
        if not name or not HANGUL.search(desc) or not HANGUL.search(summary):
            continue
        out[iid] = {"name": name, "icon": icon, "desc": desc, "group": group,
                    "detail": {"summary": summary, "uses": _clean_list(d.get("uses"), 4, 160),
                               "notes": _clean_list(d.get("notes"), 2, 160)}}
    return out


def ask_claude(items, groups, claude=None, run=subprocess.run):
    claude = claude or find_claude()
    if not claude:
        return {}
    cmd = [claude, "-p", "--model", "haiku", "--tools", "", "--disable-slash-commands",
           "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
    with tempfile.TemporaryDirectory(prefix="skill-switch-ko-") as cwd:  # 프로젝트 CLAUDE.md 영향 없게
        r = run(cmd, input=build_prompt(items, groups), capture_output=True, text=True,
                timeout=TIMEOUT, cwd=cwd)
    if r.returncode != 0:
        return {}
    return parse_reply(r.stdout, [i["id"] for i in items], {g["id"] for g in groups})


class Translator:
    def __init__(self, store: core.Store, ask=ask_claude):
        self.store = store
        self.ask = ask
        self.lock = threading.Lock()
        self.pending: set[str] = set()
        self.failed: dict[str, float] = {}
        self.thread = None
        self.available = ask is not ask_claude or find_claude() is not None

    def missing(self, items):
        """한국어 이름이 없는 새 항목을 먼저, 그다음 상세 설명이 없는 항목."""
        auto = self.store.auto_meta()
        now = time.time()
        todo = [i for i in items
                if not (auto.get(i["id"]) or {}).get("detail")
                and now - self.failed.get(i["id"], 0) > RETRY_AFTER]
        return sorted(todo, key=lambda i: i["id"] in self.store.meta["items"])

    def kick(self, items):
        """만들 게 있으면 백그라운드 작업을 시작한다(이미 돌고 있으면 무시)."""
        if not self.available:
            return
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            todo = self.missing(items)
            if not todo:
                return
            for it in todo:
                it["source"] = self.store.source_text(it)
            self.pending = {i["id"] for i in todo}
            self.thread = threading.Thread(target=self._run, args=(todo,), daemon=True)
            self.thread.start()

    def _run(self, todo):
        try:
            for k in range(0, len(todo), BATCH):
                chunk = todo[k:k + BATCH]
                try:
                    got = self.ask(chunk, self.store.meta["groups"])
                except Exception:
                    got = {}
                if got:
                    self.store.save_auto_meta(got)
                for it in chunk:
                    if it["id"] not in got:
                        self.failed[it["id"]] = time.time()
                    self.pending.discard(it["id"])
        finally:
            self.pending = set()

    def mark(self, items):
        """만드는 중인 항목 표시: 한국어 이름이 아직 없으면 한 줄 설명 자리에 '만드는 중'."""
        for it in items:
            if it["id"] in self.pending:
                it["detail_pending"] = True
                if it["id"] not in self.store.meta["items"] and not it.get("detail"):
                    it["desc"] = PENDING_TEXT
