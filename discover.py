"""Skill Switch — 🔥 인기 탭: GitHub에서 뜨는 Claude Code 플러그인·스킬 30개.

- 하루 한 번 GitHub 검색 → 별 개수 기록(history) → '하루 평균 늘어난 별'로 순위
- 설치 버튼: 플러그인은 `claude plugin install 이름 --marketplace 저장소`,
  스킬은 ~/Desktop/Skill/오픈소스/ 에 받아서 ~/.claude/skills/ 에 링크
- 단독 실행: `python3 discover.py --refresh` (LaunchAgent가 매일 호출)
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402

TOP_N = 30
MAX_INSPECT = 150          # 설치 가능 여부를 확인할 최대 후보 수
STALE_SECONDS = 20 * 3600  # 이보다 오래되면 새로 받음
HISTORY_DAYS = 35
QUERIES = [
    "topic:claude-code-plugin", "topic:claude-code-plugins", "topic:claude-plugin",
    "topic:claude-code-marketplace", "topic:claude-skills", "topic:claude-code-skills",
    "topic:claude-skill", "topic:agent-skills",
]
NEW_QUERIES = ["topic:claude-code-plugin", "topic:claude-skills", "topic:agent-skills", "topic:claude-code-skills"]
SKIP_PATH = re.compile(r"(^|/)(node_modules|\.git|tests?|fixtures|examples?|templates?)/", re.I)
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
UA = "skill-switch"
SEARCH_INSPECT = 24        # 검색 결과 중 설치 가능 여부를 확인할 최대 수
SEARCH_Q = re.compile(r"^[\w가-힣 ._+#-]{1,60}$")


class DiscoverError(Exception):
    pass


# ───────────────────────── 외부 도구 ─────────────────────────
def _which(name, extra):
    found = shutil.which(name)
    if found:
        return found
    for p in extra:
        p = os.path.expanduser(p)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def claude_bin():
    return _which("claude", ["~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"])


def _token():
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok.strip()
    gh = _which("gh", ["/opt/homebrew/bin/gh", "/usr/local/bin/gh"])
    if gh:
        try:
            r = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


class GitHub:
    def __init__(self):
        self.token = _token()

    def _req(self, url, accept="application/vnd.github+json", timeout=20):
        headers = {"User-Agent": UA, "Accept": accept}
        if self.token and url.startswith("https://api.github.com/"):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (403, 429):
                raise DiscoverError("GitHub 요청 한도 초과 — 잠시 뒤 다시 시도해 주세요 (gh auth login 하면 한도가 늘어나요)") from e
            raise DiscoverError(f"GitHub 오류 {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise DiscoverError("GitHub에 연결할 수 없어요 (인터넷 확인)") from e

    def api(self, path, **params):
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        data = self._req(f"https://api.github.com/{path}{q}")
        return json.loads(data) if data else None

    def raw(self, repo, ref, path):
        url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(ref)}/{urllib.parse.quote(path)}"
        data = self._req(url, accept="*/*")
        return data.decode("utf-8", "replace") if data else None

    def readme(self, repo):
        data = self._req(f"https://api.github.com/repos/{repo}/readme", accept="application/vnd.github.raw")
        return data.decode("utf-8", "replace") if data else ""


# ───────────────────────── 순위 계산 ─────────────────────────
def _parse_time(s):
    return _dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)


def hot_score(repo, stars, created_at, history, today, now=None):
    """(하루 평균 늘어난 별, 근거). 7일 안의 가장 오래된 기록과 비교, 없으면 생성 후 평균."""
    today_d = _dt.date.fromisoformat(today)
    best = None
    for day in sorted(history):
        d = _dt.date.fromisoformat(day)
        gap = (today_d - d).days
        if 1 <= gap <= 7 and repo in history[day]:
            best = (gap, history[day][repo])
            break  # 정렬했으므로 첫 번째가 가장 오래된 것
    if best:
        gap, then = best
        return max(0.0, (stars - then) / gap), "recent"
    now = now or _dt.datetime.now(_dt.timezone.utc)
    age = max(1.0, (now - _parse_time(created_at)).total_seconds() / 86400)
    return stars / age, "avg"


def _frontmatter(text):
    if not text or not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    fm = text[3:end if end > 0 else len(text)]
    out = {}
    for key in ("name", "description"):
        m = re.search(rf"^{key}:\s*(.+?)(?=^\w[\w-]*:|\Z)", fm, re.S | re.M)
        if m:
            v = re.sub(r"^[>|][-+]?\s*", "", m.group(1).strip())
            out[key] = " ".join(v.split()).strip().strip("\"'")
    return out


# ───────────────────────── 본체 ─────────────────────────
class Discover:
    def __init__(self, paths: core.Paths | None = None, gh=None):
        self.p = paths or core.Paths()
        self._gh = gh
        self.cache_path = os.path.join(self.p.app, "discover.json")
        self.history_path = os.path.join(self.p.app, "discover-history.json")
        self.skill_root = os.path.join(self.p.home, "Desktop", "Skill", "오픈소스")
        self.lock = threading.Lock()          # 새로고침 1개만
        self.install_lock = threading.Lock()  # 설치 1개씩
        self.refreshing = False
        self.error = None
        self.installing = None
        self._readme = {}
        self.ko_path = os.path.join(self.p.app, "discover-ko.json")
        self.ko_pending: set[str] = set()   # "cards" 또는 저장소 이름
        self.ko_lock = threading.Lock()
        self.search_state = {"q": "", "items": [], "searching": False, "error": None}
        self._search_inspect = {}           # 검색할 때 본 저장소 (pushed_at이 같으면 다시 안 봄)

    @property
    def gh(self):
        if self._gh is None:
            self._gh = GitHub()
        return self._gh

    # ── 저장 ──
    def _load(self, path, default):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return default

    def _save(self, path, obj):
        core._atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1))

    def cache(self):
        return self._load(self.cache_path, {"items": [], "fetched_at": None, "inspect": {}})

    def stale(self):
        c = self.cache()
        if not c.get("fetched_at"):
            return True
        try:
            age = time.time() - _dt.datetime.fromisoformat(c["fetched_at"]).timestamp()
        except ValueError:
            return True
        return age > STALE_SECONDS

    # ── 새로고침 ──
    def refresh_async(self, force=False):
        if self.refreshing or (not force and not self.stale()):
            return False
        threading.Thread(target=self._refresh_safe, daemon=True).start()
        return True

    def _refresh_safe(self):
        try:
            self.refresh()
        except Exception as e:  # noqa: BLE001 — 화면에 보여주기만
            self.error = str(e) if isinstance(e, DiscoverError) else f"새로고침 실패: {e}"

    def refresh(self):
        if not self.lock.acquire(blocking=False):
            return
        self.refreshing, self.error = True, None
        try:
            self._refresh()
        finally:
            self.refreshing = False
            self.lock.release()

    def _search(self):
        found = {}
        since = (_dt.date.today() - _dt.timedelta(days=90)).isoformat()
        qs = [(q, 50) for q in QUERIES] + [(f"{q} created:>{since}", 30) for q in NEW_QUERIES]
        for q, n in qs:
            res = self.gh.api("search/repositories", q=q, sort="stars", order="desc", per_page=n) or {}
            for r in res.get("items", []):
                if r.get("archived") or r.get("fork"):
                    continue
                found[r["full_name"]] = r
        if not found:
            raise DiscoverError("GitHub 검색 결과가 없어요")
        return found

    def _inspect(self, r):
        """저장소 안을 보고 설치 방법을 정한다. 설치할 수 없으면 None."""
        repo, ref = r["full_name"], r.get("default_branch") or "main"
        tree = self.gh.api(f"repos/{repo}/git/trees/{urllib.parse.quote(ref)}", recursive="1") or {}
        paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
        if ".claude-plugin/marketplace.json" in paths:
            try:
                mk = json.loads(self.gh.raw(repo, ref, ".claude-plugin/marketplace.json") or "{}")
            except json.JSONDecodeError:
                mk = {}
            plugins = [
                {"name": p["name"], "desc": " ".join(str(p.get("description") or "").split())[:400]}
                for p in mk.get("plugins") or [] if isinstance(p, dict) and SAFE_NAME.match(str(p.get("name", "")))
            ]
            if plugins and SAFE_NAME.match(str(mk.get("name", ""))):
                return {"kind": "plugin", "marketplace": mk["name"], "items": plugins[:200]}
        skill_files = [p for p in paths if p.rsplit("/", 1)[-1] == "SKILL.md" and not SKIP_PATH.search("/" + p)]
        if not skill_files:
            return None
        skill_files = sorted(skill_files, key=lambda p: (p.count("/"), p))[:100]
        with ThreadPoolExecutor(8) as ex:  # 앞 20개만 이름·설명을 읽음 (raw는 API 한도와 무관)
            heads = list(ex.map(lambda p: _frontmatter(self.gh.raw(repo, ref, p)), skill_files[:20]))
        items, seen = [], set()
        for i, path in enumerate(skill_files):
            d = path.rsplit("/", 1)[0] if "/" in path else ""
            fm = heads[i] if i < len(heads) else {}
            name = fm.get("name") or (d.rsplit("/", 1)[-1] if d else r["name"])
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:80]
            if not name or name in seen or not SAFE_NAME.match(name):
                continue
            seen.add(name)
            items.append({"name": name, "desc": (fm.get("description") or "")[:400], "path": d})
        return {"kind": "skill", "items": items} if items else None

    def _refresh(self):
        now = _dt.datetime.now(_dt.timezone.utc)
        today = _dt.date.today().isoformat()
        found = self._search()

        history = self._load(self.history_path, {})
        history[today] = {k: v["stargazers_count"] for k, v in found.items()}
        cutoff = (_dt.date.today() - _dt.timedelta(days=HISTORY_DAYS)).isoformat()
        history = {d: v for d, v in history.items() if d >= cutoff}
        self._save(self.history_path, history)

        scored = []
        for name, r in found.items():
            hot, basis = hot_score(name, r["stargazers_count"], r["created_at"], history, today, now)
            scored.append((hot, name, basis))
        scored.sort(reverse=True)

        old = self.cache()
        old_rank = {it["repo"]: it["rank"] for it in old.get("items", [])}
        inspect = old.get("inspect", {})
        items, checked = [], 0
        for hot, name, basis in scored:
            if len(items) >= TOP_N or checked >= MAX_INSPECT:
                break
            r = found[name]
            cached = inspect.get(name)
            if cached and cached.get("pushed_at") == r.get("pushed_at"):
                info = cached.get("info")
            else:
                checked += 1
                try:
                    info = self._inspect(r)
                except DiscoverError:
                    raise
                except Exception:  # noqa: BLE001 — 이상한 저장소 하나 때문에 전체를 멈추지 않음
                    info = None
                inspect[name] = {"pushed_at": r.get("pushed_at"), "info": info}
            if not info:
                continue
            rank = len(items) + 1
            items.append({
                "repo": name, "rank": rank, "prev_rank": old_rank.get(name),
                "url": r["html_url"], "desc": (r.get("description") or "").strip(),
                "stars": r["stargazers_count"], "forks": r.get("forks_count", 0),
                "language": r.get("language"), "topics": r.get("topics") or [],
                "license": (r.get("license") or {}).get("spdx_id"),
                "created_at": r["created_at"], "pushed_at": r.get("pushed_at"),
                "homepage": r.get("homepage") or "",
                "hot": round(hot, 1), "hot_basis": basis, **info,
            })
        keep = {i["repo"] for i in items} | set(list(found)[:MAX_INSPECT])
        inspect = {k: v for k, v in inspect.items() if k in keep}
        self._save(self.cache_path, {"fetched_at": now.astimezone().isoformat(timespec="seconds"),
                                     "items": items, "inspect": inspect})
        self._readme.clear()
        self.ko_cards_async()

    # ── 한국어 설명 (설치된 claude -p 사용, 없으면 영어 그대로) ──
    def _ko(self):
        return self._load(self.ko_path, {})

    def _ko_update(self, repo, **fields):
        with self.ko_lock:
            ko = self._ko()
            ko.setdefault(repo, {}).update(fields)
            self._save(self.ko_path, ko)

    def ko_cards_async(self, items=None, key="cards"):
        if key in self.ko_pending or not claude_bin():
            return
        ko = self._ko()
        items = self.cache().get("items", []) if items is None else items
        todo = [it for it in items
                if ko.get(it["repo"], {}).get("src") != it["desc"] or not ko.get(it["repo"], {}).get("desc")]
        if not todo:
            return
        self.ko_pending.add(key)
        threading.Thread(target=self._ko_cards, args=(todo, key), daemon=True).start()

    def _ko_cards(self, todo, key="cards"):
        try:
            payload = [{"repo": it["repo"], "description": it["desc"][:300],
                        "contains": [s["name"] for s in it["items"][:8]]} for it in todo]
            prompt = f"""GitHub의 Claude Code 플러그인/스킬 저장소 목록이다. 한국어 앱 카드에 보여줄 한 줄 설명을 만들어라.
description 원문에 근거해서만 쓰고 지어내지 마라.
각 저장소마다 desc: 무엇을 해주는지 한국어 한 줄 (30자 안팎, "~해줌" 말투), icon: 알맞은 이모지 1개.

{json.dumps(payload, ensure_ascii=False, indent=1)}

JSON 객체 하나만 출력하라. 코드블록 표시 없이.
형식: {{"<repo>": {{"desc": "...", "icon": "..."}}, ...}}"""
            data = ask_claude(prompt) or {}
            for it in todo:
                v = data.get(it["repo"])
                if isinstance(v, dict) and HANGUL.search(str(v.get("desc", ""))):
                    self._ko_update(it["repo"], src=it["desc"], desc=str(v["desc"]).strip()[:60],
                                    icon=str(v.get("icon") or "").strip()[:4])
        finally:
            self.ko_pending.discard(key)

    def _ko_detail(self, it, readme):
        repo = it["repo"]
        try:
            payload = {"repo": repo, "description": it["desc"], "kind": it["kind"],
                       "contains": [{"name": s["name"], "desc": s["desc"][:200]} for s in it["items"][:30]],
                       "readme": readme[:14000]}
            prompt = f"""GitHub의 Claude Code {'플러그인' if it['kind'] == 'plugin' else '스킬'} 저장소를 한국어 사용자에게 자세히 소개하려 한다.
아래 원문(설명·README)에 근거해서만 쓰고, 원문에 없는 내용은 지어내지 마라.
개발을 잘 모르는 사람도 이해하게 쉬운 말로, "~해요" 말투로.

- summary: 무엇이고 무엇을 해주는지 3~4문장
- features: 주요 기능 3~6개 (각 한 문장)
- uses: 이럴 때 쓰면 좋아요 — 구체적인 상황 2~4개
- how: 설치 후 어떻게 쓰는지 1~3개 (예: 어떤 명령어를 입력, 자동으로 불려옴 등. 원문에 없으면 [])
- notes: 주의할 점 0~3개 (필요한 프로그램·API 키·유료 서비스·용량 등. 없으면 [])
- items: contains에 있는 각 항목의 한국어 한 줄 설명 {{"<name>": "..."}} (contains가 비면 {{}})

{json.dumps(payload, ensure_ascii=False, indent=1)}

JSON 객체 하나만 출력하라. 코드블록 표시 없이.
형식: {{"summary": "...", "features": ["..."], "uses": ["..."], "how": ["..."], "notes": ["..."], "items": {{}}}}"""
            d = ask_claude(prompt, timeout=300)
            if isinstance(d, dict) and HANGUL.search(str(d.get("summary", ""))):
                lst = lambda k, n: [str(x).strip()[:240] for x in (d.get(k) or []) if str(x).strip()][:n]
                items = d.get("items") if isinstance(d.get("items"), dict) else {}
                self._ko_update(repo, detail={
                    "summary": str(d["summary"]).strip()[:800], "features": lst("features", 6),
                    "uses": lst("uses", 4), "how": lst("how", 3), "notes": lst("notes", 3),
                    "items": {str(k): str(v).strip()[:160] for k, v in items.items()},
                }, detail_src=it.get("pushed_at"))
            else:
                self._ko_update(repo, detail_failed=time.time())
        finally:
            self.ko_pending.discard(repo)

    # ── 화면용 ──
    def _installed_plugins(self):
        keys = set()
        try:
            keys |= set((core._read_json(self.p.settings, {}) or {}).get("enabledPlugins") or {})
            keys |= set(((core._read_json(self.p.plugins_installed, {}) or {}).get("plugins") or {}))
        except core.SwitchError:
            pass
        return keys

    def _skill_installed(self, name):
        return any(os.path.lexists(os.path.join(d, name)) for d in (self.p.skills, self.p.skills_off))

    def _decorate(self, raw_items):
        plugins = self._installed_plugins()
        ko = self._ko()
        items = []
        for it in raw_items:
            it = dict(it)
            k = ko.get(it["repo"], {})
            if k.get("desc") and k.get("src") == it["desc"]:
                it["desc_ko"], it["icon"] = k["desc"], k.get("icon") or ""
            subs = []
            for s in it["items"]:
                s = dict(s)
                s["installed"] = (f"{s['name']}@{it['marketplace']}" in plugins if it["kind"] == "plugin"
                                  else self._skill_installed(s["name"]))
                subs.append(s)
            it["items"] = subs
            n = sum(s["installed"] for s in subs)
            it["installed"] = "all" if n == len(subs) else ("some" if n else "none")
            items.append(it)
        return items

    def status(self):
        c = self.cache()
        s = self.search_state
        return {"items": self._decorate(c.get("items", [])), "fetched_at": c.get("fetched_at"),
                "refreshing": self.refreshing, "error": self.error, "installing": self.installing,
                "search": {"q": s["q"], "items": self._decorate(s["items"]), "searching": s["searching"],
                           "error": s["error"]},
                "ko_cards_pending": bool({"cards", "search"} & self.ko_pending), "auto_ko": bool(claude_bin())}

    def _find(self, repo):
        for it in self.cache().get("items", []) + self.search_state["items"]:
            if it["repo"] == repo:
                return it
        raise DiscoverError("목록에 없는 저장소예요 — 새로고침 후 다시 시도해 주세요")

    # ── GitHub 검색 ──
    def search_async(self, q):
        q = " ".join(str(q or "").split())
        if not SEARCH_Q.match(q):
            raise DiscoverError("검색어는 60자 이내의 글자·숫자로 입력해 주세요")
        if self.search_state["searching"]:
            raise DiscoverError("검색 중이에요 — 잠시만 기다려 주세요")
        self.search_state = {"q": q, "items": [], "searching": True, "error": None}
        threading.Thread(target=self._search_safe, args=(q,), daemon=True).start()

    def clear_search(self):
        if not self.search_state["searching"]:
            self.search_state = {"q": "", "items": [], "searching": False, "error": None}

    def _search_safe(self, q):
        try:
            items = self.search(q)
            if self.search_state["q"] == q:
                self.search_state = {"q": q, "items": items, "searching": False,
                                     "error": None if items else "설치할 수 있는 플러그인·스킬을 찾지 못했어요 — 다른 말로 검색해 보세요"}
                self.ko_cards_async(items, key="search")
        except Exception as e:  # noqa: BLE001 — 화면에 보여주기만
            if self.search_state["q"] == q:
                self.search_state = {"q": q, "items": [], "searching": False,
                                     "error": str(e) if isinstance(e, DiscoverError) else f"검색 실패: {e}"}

    def search(self, q):
        """키워드로 GitHub 저장소를 찾고, 실제로 설치할 수 있는 것만 돌려준다."""
        found = {}
        for query, n in ((f"{q} claude in:name,description,topics", 30),
                         (f"{q} topic:claude-code-plugin", 15), (f"{q} topic:claude-skills", 15),
                         (f"{q} topic:agent-skills", 15)):
            res = self.gh.api("search/repositories", q=query, per_page=n) or {}
            for r in res.get("items", []):
                if not (r.get("archived") or r.get("fork")):
                    found.setdefault(r["full_name"], r)
        known = self.cache().get("inspect", {})
        cands = list(found.values())[:SEARCH_INSPECT]

        def look(r):
            name = r["full_name"]
            for store in (self._search_inspect, known):
                c = store.get(name)
                if c and c.get("pushed_at") == r.get("pushed_at"):
                    return c.get("info")
            try:
                info = self._inspect(r)
            except DiscoverError:
                raise
            except Exception:  # noqa: BLE001
                info = None
            self._search_inspect[name] = {"pushed_at": r.get("pushed_at"), "info": info}
            return info

        with ThreadPoolExecutor(6) as ex:
            infos = list(ex.map(look, cands))
        items = []
        for r, info in zip(cands, infos):
            if not info:
                continue
            items.append({
                "repo": r["full_name"], "rank": len(items) + 1, "prev_rank": None, "search": True,
                "url": r["html_url"], "desc": (r.get("description") or "").strip(),
                "stars": r["stargazers_count"], "forks": r.get("forks_count", 0),
                "language": r.get("language"), "topics": r.get("topics") or [],
                "license": (r.get("license") or {}).get("spdx_id"),
                "created_at": r["created_at"], "pushed_at": r.get("pushed_at"),
                "homepage": r.get("homepage") or "", "hot": 0, "hot_basis": "search", **info,
            })
        return items

    def item_ids(self, repo, names):
        """설치한 항목이 '내 스킬'에서 갖게 될 id."""
        it = self._find(repo)
        if it["kind"] == "plugin":
            return {n: f"plugin:{n}@{it['marketplace']}" for n in names}
        return {n: f"skill:{n}" for n in names}

    def describe(self, repo, names):
        """그룹 추천용 글: 저장소 설명 + 한국어 설명 + 고른 항목 이름·설명 + 토픽."""
        it = self._find(repo)
        k = self._ko().get(repo, {})
        subs = [s for s in it["items"] if s["name"] in set(names)] or it["items"][:5]
        parts = [repo, it.get("desc", ""), k.get("desc", ""), " ".join(it.get("topics") or [])]
        parts += [f"{s['name']} {s.get('desc', '')}" for s in subs]
        return {"key": " ".join(s["name"] for s in subs), "name": repo.split("/")[1], "raw_desc": " ".join(parts),
                "desc": k.get("desc", "")}

    def detail(self, repo):
        it = self._find(repo)
        out = {"repo": repo, "url": it["url"], "branch_url": f"{it['url']}/blob/HEAD/", "readme": ""}
        if repo not in self._readme:
            try:
                self._readme[repo] = self.gh.readme(repo)[:80000]
            except DiscoverError as e:
                out["readme_error"] = str(e)
        out["readme"] = self._readme.get(repo, "")
        k = self._ko().get(repo, {})
        if k.get("detail") and k.get("detail_src") == it.get("pushed_at"):
            out["ko"] = k["detail"]
        elif repo in self.ko_pending:
            out["ko_pending"] = True
        elif claude_bin() and time.time() - k.get("detail_failed", 0) > 600:
            self.ko_pending.add(repo)
            out["ko_pending"] = True
            threading.Thread(target=self._ko_detail, args=(it, out["readme"]), daemon=True).start()
        elif k.get("detail"):
            out["ko"] = k["detail"]  # 저장소가 바뀌었지만 다시 만들 수 없으면 예전 설명이라도
        return out

    # ── 설치 ──
    def install(self, repo, names=None):
        if not REPO_RE.match(repo or ""):
            raise DiscoverError("잘못된 저장소 이름")
        it = self._find(repo)
        valid = {s["name"]: s for s in it["items"]}
        names = list(names or valid)
        bad = [n for n in names if n not in valid]
        if bad or not names:
            raise DiscoverError("설치할 항목을 골라 주세요")
        if not self.install_lock.acquire(blocking=False):
            raise DiscoverError("다른 설치가 진행 중이에요")
        self.installing = repo
        try:
            if it["kind"] == "plugin":
                return self._install_plugins(repo, names)
            return self._install_skills(repo, [valid[n] for n in names])
        finally:
            self.installing = None
            self.install_lock.release()

    def _run(self, cmd, timeout=300, cwd=None):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env,
                               stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as e:
            raise DiscoverError("시간이 너무 오래 걸려서 멈췄어요") from e
        except OSError as e:
            raise DiscoverError(f"실행 실패: {e}") from e
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def _install_plugins(self, repo, names):
        cb = claude_bin()
        if not cb:
            raise DiscoverError("claude 명령을 찾을 수 없어요")
        done, failed = [], []
        for n in names:
            code, out = self._run([cb, "plugin", "install", n, "--marketplace", repo, "--scope", "user"])
            if code == 0:
                done.append(n)
            else:
                msg = _last_message(out)
                failed.append({"name": n, "error": msg,
                               "manual": f"claude plugin install {n} --marketplace {repo}"})
        return {"kind": "plugin", "done": done, "failed": failed}

    def _install_skills(self, repo, skills):
        git = _which("git", ["/usr/bin/git", "/opt/homebrew/bin/git"])
        if not git:
            raise DiscoverError("git을 찾을 수 없어요")
        dest = os.path.join(self.skill_root, repo.split("/")[1])
        url = f"https://github.com/{repo}.git"
        if os.path.isdir(os.path.join(dest, ".git")):
            code, origin = self._run([git, "-C", dest, "remote", "get-url", "origin"], 30)
            if origin.strip().removesuffix(".git").lower() != url.removesuffix(".git").lower():
                raise DiscoverError(f"{dest} 폴더가 이미 다른 저장소예요")
            self._run([git, "-C", dest, "pull", "--ff-only", "-q"], 180)
        elif os.path.exists(dest):
            raise DiscoverError(f"{dest} 폴더가 이미 있어요")
        else:
            os.makedirs(self.skill_root, exist_ok=True)
            code, out = self._run([git, "clone", "--depth", "1", "-q", url, dest], 300)
            if code != 0:
                raise DiscoverError(f"내려받기 실패: {_last_message(out)}")
        os.makedirs(self.p.skills, exist_ok=True)
        done, failed = [], []
        real_dest = os.path.realpath(dest)
        for s in skills:
            src = os.path.realpath(os.path.join(dest, s["path"])) if s["path"] else real_dest
            link = os.path.join(self.p.skills, s["name"])
            if not (src == real_dest or src.startswith(real_dest + os.sep)) or not os.path.isfile(os.path.join(src, "SKILL.md")):
                failed.append({"name": s["name"], "error": "SKILL.md를 찾을 수 없어요"})
            elif self._skill_installed(s["name"]):
                failed.append({"name": s["name"], "error": "같은 이름의 스킬이 이미 있어요"})
            else:
                os.symlink(src, link)
                done.append(s["name"])
        return {"kind": "skill", "done": done, "failed": failed, "folder": dest}


HANGUL = re.compile(r"[가-힣]")


def ask_claude(prompt, timeout=240):
    """설치된 Claude Code에게 묻고 JSON 객체를 돌려받는다. 실패하면 None."""
    cb = claude_bin()
    if not cb:
        return None
    cmd = [cb, "-p", "--model", "haiku", "--tools", "", "--disable-slash-commands",
           "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
    try:
        with tempfile.TemporaryDirectory(prefix="skill-switch-discover-") as cwd:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except (OSError, subprocess.SubprocessError):
        return None
    text = r.stdout or ""
    a, b = text.find("{"), text.rfind("}")
    if r.returncode != 0 or a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except json.JSONDecodeError:
        return None


def _last_message(out):
    lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
    for l in reversed(lines):  # --json 결과가 있으면 그 안의 메시지
        if l.startswith("{"):
            try:
                d = json.loads(l)
                return str(d.get("error") or d.get("message") or l)[:300]
            except json.JSONDecodeError:
                pass
    return (lines[-1] if lines else "알 수 없는 오류")[:300]


if __name__ == "__main__":
    if "--refresh" in sys.argv:
        d = Discover()
        d._refresh_safe()
        t = time.time()
        while d.ko_pending and time.time() - t < 600:  # 한국어 한 줄 설명이 끝날 때까지
            time.sleep(2)
        st = d.status()
        print(f"{len(st['items'])}개 갱신 ({st['fetched_at']})" + (f" — {d.error}" if d.error else ""))
    else:
        print(__doc__)
