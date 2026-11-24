"""GitHub에 올리기 — git 없이 GitHub API(gh CLI 로그인)로 커밋·릴리스.

사용:
  python3 tools/publish.py -m "설명"                   # 코드만 올리기 (앱에 업데이트 안 뜸)
  python3 tools/publish.py -m "설명" --release          # VERSION 버전으로 릴리스 → 앱에 업데이트 버튼
  python3 tools/publish.py --create                     # 처음 한 번: 비공개 저장소 만들기

릴리스 전에 VERSION 숫자를 올리고, CHANGELOG.md 맨 위에 바뀐 점을 적어 두면 그 내용이 업데이트 안내에 나온다.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXCLUDE_DIRS = {"__pycache__", ".git", ".venv", "node_modules"}
EXCLUDE_FILES = {".DS_Store"}
GH = shutil.which("gh") or "/opt/homebrew/bin/gh"


def gh(method, path, body=None, ok404=False):
    cmd = [GH, "api", "-X", method, path, "-H", "Accept: application/vnd.github+json"]
    if body is not None:
        cmd += ["--input", "-"]
    r = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                       capture_output=True, text=True)
    if r.returncode != 0:
        if ok404 and ("404" in r.stderr or "Not Found" in r.stdout):
            return None
        sys.exit(f"GitHub API 실패: {method} {path}\n{r.stdout}\n{r.stderr}")
    return json.loads(r.stdout) if r.stdout.strip() else {}


def repo():
    with open(os.path.join(ROOT, "update.json"), encoding="utf-8") as f:
        return json.load(f)["repo"]


def version():
    with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
        return f.read().strip()


def files():
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = sorted(x for x in dirs if x not in EXCLUDE_DIRS)
        for n in sorted(names):
            if n in EXCLUDE_FILES or n.endswith(".pyc"):
                continue
            full = os.path.join(d, n)
            if os.path.islink(full):
                continue
            yield os.path.relpath(full, ROOT), full


def changelog_top():
    p = os.path.join(ROOT, "CHANGELOG.md")
    if not os.path.exists(p):
        return ""
    text = open(p, encoding="utf-8").read()
    parts = re.split(r"(?m)^## ", text)
    return parts[1].split("\n", 1)[1].strip() if len(parts) > 1 and "\n" in parts[1] else ""


def create(r):
    owner, name = r.split("/")
    if gh("GET", f"/repos/{r}", ok404=True):
        print(f"이미 있어요: https://github.com/{r}")
        return
    gh("POST", "/user/repos", {"name": name, "private": True, "auto_init": True,
                               "description": "Claude Code 스킬·플러그인·커넥터를 스위치로 켜고 끄는 Mac 앱"})
    print(f"비공개 저장소를 만들었어요: https://github.com/{r}")


def push(r, message):
    ref = gh("GET", f"/repos/{r}/git/ref/heads/main")
    parent = ref["object"]["sha"]
    tree = []
    for rel, full in files():
        with open(full, "rb") as f:
            content = base64.b64encode(f.read()).decode()
        blob = gh("POST", f"/repos/{r}/git/blobs", {"content": content, "encoding": "base64"})
        mode = "100755" if os.access(full, os.X_OK) and not full.endswith((".py", ".md", ".json")) else "100644"
        tree.append({"path": rel.replace(os.sep, "/"), "mode": mode, "type": "blob", "sha": blob["sha"]})
    t = gh("POST", f"/repos/{r}/git/trees", {"tree": tree})  # base_tree 없음 = 지운 파일도 반영
    if gh("GET", f"/repos/{r}/git/commits/{parent}")["tree"]["sha"] == t["sha"]:
        print("바뀐 파일이 없어요")
        return parent
    c = gh("POST", f"/repos/{r}/git/commits", {"message": message, "tree": t["sha"], "parents": [parent]})
    gh("PATCH", f"/repos/{r}/git/refs/heads/main", {"sha": c["sha"]})
    print(f"올렸어요 ({len(tree)}개 파일): {c['html_url']}")
    return c["sha"]


def release(r, sha):
    v = version()
    tag = f"v{v}"
    if gh("GET", f"/repos/{r}/releases/tags/{tag}", ok404=True):
        sys.exit(f"{tag} 릴리스가 이미 있어요 — VERSION 숫자를 올려 주세요")
    rel = gh("POST", f"/repos/{r}/releases", {"tag_name": tag, "target_commitish": sha,
                                              "name": f"Skill Switch {tag}", "body": changelog_top() or tag})
    print(f"릴리스 {tag}: {rel['html_url']}  → 앱에 업데이트 버튼이 떠요")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-m", "--message", default=None)
    ap.add_argument("--release", action="store_true")
    ap.add_argument("--create", action="store_true")
    a = ap.parse_args()
    r = repo()
    if a.create:
        create(r)
        if not a.message:
            return
    sha = push(r, a.message or f"v{version()}")
    if a.release:
        release(r, sha)


if __name__ == "__main__":
    main()
