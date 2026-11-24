"""GitHub Releases로 새 버전 확인·설치.

- 비공개 저장소도 되도록 `gh auth token`(GitHub CLI 로그인)을 사용, 없으면 토큰 없이 시도.
- 설치: 릴리스 압축파일 받기 → 검사 → 현재 앱 백업 → 파일 교체. 사용자 데이터(~/.claude/skill-switch)는 건드리지 않음.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REQUIRED = ("core.py", "server.py", "updater.py", "VERSION", "meta.json", "static/index.html")
CHECK_TTL = 3600  # 1시간에 한 번만 GitHub에 물어봄


def local_version() -> str:
    try:
        with open(os.path.join(APP_DIR, "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "0.0.0"


def repo() -> str | None:
    try:
        with open(os.path.join(APP_DIR, "update.json"), encoding="utf-8") as f:
            return json.load(f).get("repo")
    except (OSError, ValueError):
        return None


def parse(v: str) -> tuple:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def _token() -> str | None:
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    for gh in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", shutil.which("gh") or ""):
        if gh and os.path.exists(gh):
            try:
                out = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=5)
                if out.returncode == 0 and out.stdout.strip():
                    return out.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
    return None


def _get(url: str, accept="application/vnd.github+json", timeout=15) -> bytes:
    if not url.startswith("https://api.github.com/"):
        raise UpdateError("허용되지 않은 주소")
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "skill-switch-updater",
                                               "X-GitHub-Api-Version": "2022-11-28"})
    tok = _token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("저장소나 릴리스를 찾을 수 없어요 (비공개라면 `gh auth login` 필요)") from e
        raise UpdateError(f"GitHub 응답 오류 {e.code}") from e
    except OSError as e:
        raise UpdateError(f"인터넷 연결을 확인해 주세요 ({e})") from e


class UpdateError(Exception):
    pass


class Updater:
    def __init__(self):
        self._cache = None
        self._cache_at = 0.0

    def check(self, force=False) -> dict:
        cur = local_version()
        r = repo()
        base = {"current": cur, "repo": r, "available": False}
        if not r:
            return {**base, "error": "update.json에 저장소가 없어요"}
        if not force and self._cache and time.time() - self._cache_at < CHECK_TTL:
            return {**self._cache, "current": cur, "available": parse(self._cache["latest"]) > parse(cur)}
        try:
            rel = json.loads(_get(f"https://api.github.com/repos/{r}/releases/latest"))
        except UpdateError as e:
            return {**base, "error": str(e)}
        info = {
            "repo": r,
            "latest": rel.get("tag_name", "").lstrip("v"),
            "tag": rel.get("tag_name", ""),
            "notes": (rel.get("body") or "").strip()[:2000],
            "url": rel.get("html_url", ""),
            "published": rel.get("published_at", ""),
        }
        self._cache, self._cache_at = info, time.time()
        return {**info, "current": cur, "available": parse(info["latest"]) > parse(cur)}

    def apply(self) -> str:
        info = self.check(force=True)
        if info.get("error"):
            raise UpdateError(info["error"])
        if not info["available"]:
            raise UpdateError("이미 최신 버전이에요")
        data = _get(f"https://api.github.com/repos/{info['repo']}/tarball/{info['tag']}",
                    accept="application/vnd.github+json", timeout=60)
        with tempfile.TemporaryDirectory(prefix="skill-switch-update-") as tmp:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                tf.extractall(tmp, filter="data")  # 경로 조작·링크 공격 차단
            roots = [d for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d))]
            if len(roots) != 1:
                raise UpdateError("받은 파일 구조가 이상해요")
            src = os.path.join(tmp, roots[0])
            for req in REQUIRED:
                if not os.path.exists(os.path.join(src, req)):
                    raise UpdateError(f"받은 파일에 {req}이(가) 없어요 — 설치 취소")
            # 문법 검사: 깨진 버전이면 설치하지 않음
            for py in ("core.py", "server.py", "updater.py"):
                with open(os.path.join(src, py), encoding="utf-8") as f:
                    try:
                        compile(f.read(), f"<새 버전>/{py}", "exec")
                    except SyntaxError as e:
                        raise UpdateError(f"새 버전의 {py}에 오류가 있어 설치를 취소했어요") from e
            backup = self._backup_current()
            try:
                self._install(src)
            except Exception as e:
                self._install(backup)
                raise UpdateError(f"설치 중 오류 — 이전 버전으로 되돌렸어요 ({e})") from e
        return info["latest"]

    def _backup_current(self) -> str:
        root = os.path.join(os.path.expanduser("~"), ".claude", "skill-switch", "app-backup")
        dest = os.path.join(root, f"{local_version()}-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copytree(APP_DIR, dest, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        olds = sorted(os.listdir(root))
        for old in olds[:-3]:  # 최근 3개만
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
        return dest

    def _install(self, src: str):
        for name in os.listdir(src):
            if name in (".git", ".github"):
                continue
            s, d = os.path.join(src, name), os.path.join(APP_DIR, name)
            if os.path.isdir(s):
                shutil.copytree(s, d, dirs_exist_ok=True)
            else:
                shutil.copy2(s, d)
        # ~/Applications에 설치된 실행기도 같이 갱신
        app_name = "Skill Switch.app"
        installed = os.path.join(os.path.expanduser("~"), "Applications", app_name)
        if os.path.isdir(os.path.join(src, app_name)) and os.path.isdir(installed):
            shutil.copytree(os.path.join(src, app_name), installed, dirs_exist_ok=True)
