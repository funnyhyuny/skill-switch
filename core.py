"""Skill Switch — 스캐너 + 토글 엔진.

Claude Code에 연결된 스킬·명령·플러그인·MCP 커넥터를 찾고, 지우지 않고(이동/보관만) 켜고 끈다.
HOME은 환경변수 SKILL_SWITCH_HOME으로 바꿀 수 있다(테스트용).
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import os
import re
import shutil
import tempfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SKIP_SKILL_DIRS = {"synced"}  # claude.ai 계정에서 동기화되는 폴더 — 건드리지 않음
MAX_BACKUPS = 10


class SwitchError(Exception):
    pass


# ───────────────────────── 경로 ─────────────────────────
class Paths:
    def __init__(self, home: str | None = None):
        self.home = home or os.environ.get("SKILL_SWITCH_HOME") or os.path.expanduser("~")
        c = os.path.join(self.home, ".claude")
        self.claude = c
        self.settings = os.path.join(c, "settings.json")
        self.claude_json = os.path.join(self.home, ".claude.json")
        self.skills = os.path.join(c, "skills")
        self.skills_off = os.path.join(c, "skills-off")
        self.commands = os.path.join(c, "commands")
        self.commands_off = os.path.join(c, "commands-off")
        self.app = os.path.join(c, "skill-switch")
        self.mcp_off = os.path.join(self.app, "mcp-off.json")
        self.backup = os.path.join(self.app, "backup")
        self.groups = os.path.join(self.app, "groups.json")
        self.presets = os.path.join(self.app, "presets.json")
        self.presets_extra = os.path.join(self.app, "presets-extra.json")  # 자동 정리로 모드에 추가된 항목
        self.known = os.path.join(self.app, "known.json")  # 이미 본 항목 (새 항목 알림용)
        self.auto_meta = os.path.join(self.app, "auto-meta.json")  # 자동으로 만든 한국어 이름·설명·상세
        self.plugins_installed = os.path.join(c, "plugins", "installed_plugins.json")


# ───────────────────────── 파일 유틸 ─────────────────────────
def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as e:
        raise SwitchError(f"{os.path.basename(path)} 파일이 깨져 있어요: {e}") from e


def _real(path):
    return os.path.realpath(path) if os.path.islink(path) else path


def _atomic_write(path, text):
    """임시 파일에 쓰고 교체. 권한(모드)은 원본 유지."""
    target = _real(path)
    d = os.path.dirname(target)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".skill-switch-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(target):
            shutil.copymode(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _detect_indent(text):
    m = re.search(r"\n([ \t]+)\"", text)
    return m.group(1) if m else "  "


def _dump(obj, indent, like=None):
    """like: 원본 텍스트 — 끝 줄바꿈 여부를 원본과 맞춘다."""
    out = json.dumps(obj, indent=indent, ensure_ascii=False)
    if like is None or like.endswith("\n"):
        out += "\n"
    return out


def _frontmatter_description(md_path):
    try:
        with open(md_path, encoding="utf-8") as f:
            text = f.read(8000)
    except OSError:
        return ""
    if not text.startswith("---"):
        # 명령 파일: 첫 의미 있는 줄
        for line in text.splitlines():
            line = line.strip().lstrip("#").strip()
            if line:
                return line[:120]
        return ""
    end = text.find("\n---", 3)
    fm = text[3:end if end > 0 else len(text)]
    m = re.search(r"^description:\s*(.+?)(?=^\w[\w-]*:|\Z)", fm, re.S | re.M)
    if not m:
        return ""
    desc = re.sub(r"^[>|][-+]?\s*", "", m.group(1).strip())  # YAML 여러 줄 표기(>, |) 제거
    return " ".join(desc.split()).strip().strip("\"'")


# ───────────────────────── 메타정보 ─────────────────────────
def load_meta():
    with open(os.path.join(APP_DIR, "meta.json"), encoding="utf-8") as f:
        return json.load(f)


def _short(desc, n=60):
    desc = desc.strip()
    # 첫 문장만
    m = re.split(r"(?<=[.!?。])\s|(?<=다\.)\s", desc, maxsplit=1)
    s = m[0] if m else desc
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


class Store:
    """백업 + 상태 보관 + 토글."""

    def __init__(self, paths: Paths | None = None):
        self.p = paths or Paths()
        self.meta = load_meta()
        self._backup_stamp = None

    # ── 백업 ──
    def _backup(self, *files):
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = os.path.join(self.p.backup, stamp)
        os.makedirs(dest, exist_ok=True)
        for src in files:
            if os.path.exists(src):
                shutil.copy2(_real(src), os.path.join(dest, os.path.basename(src) or "file"))
        self._prune_backups()
        return dest

    def _prune_backups(self):
        if not os.path.isdir(self.p.backup):
            return
        dirs = sorted(d for d in os.listdir(self.p.backup) if not d.startswith("."))
        for old in dirs[:-MAX_BACKUPS]:
            shutil.rmtree(os.path.join(self.p.backup, old), ignore_errors=True)

    def _write_json_checked(self, path, text, check):
        """쓰기 → 다시 읽어 검증 → 실패하면 백업으로 복구."""
        backup_dir = self._backup(path)
        try:
            _atomic_write(path, text)
            with open(_real(path), encoding="utf-8") as f:
                data = json.load(f)
            if not check(data):
                raise SwitchError("변경 후 확인에 실패했어요")
        except Exception as e:
            b = os.path.join(backup_dir, os.path.basename(path))
            if os.path.exists(b):
                shutil.copy2(b, _real(path))
            raise SwitchError(f"{os.path.basename(path)} 수정 실패 — 원래대로 되돌렸어요 ({e})") from e

    # ── 자동 한국어 설명 (translator.py가 채움) ──
    def auto_meta(self):
        try:
            return _read_json(self.p.auto_meta, {}) or {}
        except SwitchError:
            return {}

    def save_auto_meta(self, entries):
        data = self.auto_meta()
        for iid, v in entries.items():
            data[iid] = {**data.get(iid, {}), **v}
        os.makedirs(self.p.app, exist_ok=True)
        _atomic_write(self.p.auto_meta, _dump(data, "  "))

    def source_text(self, it, limit=2500):
        """상세 설명을 만들 때 참고할 원문 (SKILL.md 본문, 플러그인 README 등)."""
        src = it.get("_src") or ""
        cands = []
        if os.path.isdir(src):
            cands = [os.path.join(src, n) for n in ("SKILL.md", ".claude-plugin/plugin.json", "README.md")]
            for sub in ("skills", "commands", "agents"):
                d = os.path.join(src, sub)
                if os.path.isdir(d):
                    names = sorted(n.removesuffix(".md") for n in os.listdir(d) if not n.startswith("."))
                    cands.append(f"[{sub}] " + ", ".join(names[:30]))
        elif os.path.isfile(src):
            cands = [src]
        parts = []
        for c in cands:
            if c.startswith("["):
                parts.append(c)
                continue
            try:
                with open(c, encoding="utf-8", errors="replace") as f:
                    parts.append(f.read(limit))
            except OSError:
                continue
        text = "\n\n".join(parts).strip() or it.get("raw_desc", "")
        return text[:limit]

    # ── 사용자 설정(그룹 변경) ──
    def group_overrides(self):
        return _read_json(self.p.groups, {}) or {}

    def set_group(self, item_id, group):
        g = self.group_overrides()
        if group:
            g[item_id] = group
        else:
            g.pop(item_id, None)
        os.makedirs(self.p.app, exist_ok=True)
        _atomic_write(self.p.groups, _dump(g, "  "))

    def presets(self):
        base = _read_json(self.p.presets) or self.meta["presets"]
        extra = _read_json(self.p.presets_extra, {}) or {}
        out = []
        for pr in base:
            on = list(pr.get("on", []))
            for iid in extra.get(pr["id"], []):
                if iid not in on:
                    on.append(iid)
            out.append({**pr, "on": on})
        return out

    # ───────────────────────── 자동 분류 ─────────────────────────
    def classify(self, it):
        """이름·설명 키워드로 그룹과 들어갈 모드를 추천."""
        name = " ".join([it.get("key", ""), it.get("name", "")]).lower().replace("-", " ").replace("_", " ")
        desc = " ".join([it.get("raw_desc", ""), it.get("desc", "")]).lower()
        text = name + " " + desc
        rules = self.meta.get("auto_rules", {})
        best, best_score = None, 0
        for rule in rules.get("groups", []):
            # 이름에 있는 단어는 3점, 설명에만 있으면 1점
            score = sum(3 if _kw_in(kw, name) else 1 if _kw_in(kw, desc) else 0 for kw in rule["keywords"])
            if score > best_score:
                best, best_score = rule["group"], score
        presets = []
        if not it.get("readonly"):
            for pid, kws in rules.get("presets", {}).items():
                if any(_kw_in(kw, text) for kw in kws):
                    presets.append(pid)
        return best, presets

    def new_items(self, items):
        """처음 보는 항목들. 기록이 아예 없으면(첫 실행) 지금 것을 모두 '본 것'으로 저장."""
        data = _read_json(self.p.known)
        ids = [i["id"] for i in items]
        if data is None:
            os.makedirs(self.p.app, exist_ok=True)
            _atomic_write(self.p.known, _dump({"known": ids}, "  "))
            return []
        known = set(data.get("known", []))
        return [i for i in items if i["id"] not in known]

    def adopt(self, ids, groups=None):
        """새 항목 정리: 그룹 고정(groups에 고른 게 있으면 그것, 없으면 추천) + 추천 모드에 추가 + '본 것'으로 기록."""
        groups = {k: v for k, v in (groups or {}).items() if v in {g["id"] for g in self.meta["groups"]}}
        items = {i["id"]: i for i in self.scan()}
        extra = _read_json(self.p.presets_extra, {}) or {}
        overrides = self.group_overrides()
        preset_ids = {p["id"] for p in self.presets()}
        done = []
        for iid in ids:
            it = items.get(iid)
            if not it:
                continue
            if iid in groups:
                overrides[iid] = groups[iid]
            elif iid not in overrides and iid not in self.meta["items"]:
                overrides[iid] = it["group"]
            for pid in it.get("suggested_presets", []):
                if pid in preset_ids and iid not in extra.setdefault(pid, []):
                    extra[pid].append(iid)
            done.append(iid)
        os.makedirs(self.p.app, exist_ok=True)
        _atomic_write(self.p.groups, _dump(overrides, "  "))
        _atomic_write(self.p.presets_extra, _dump(extra, "  "))
        known = (_read_json(self.p.known, {}) or {}).get("known", [])
        _atomic_write(self.p.known, _dump({"known": sorted(set(known) | set(done))}, "  "))
        return done

    # ───────────────────────── 스캐너 ─────────────────────────
    def scan(self):
        items = []
        items += self._scan_dir_items("skill", self.p.skills, self.p.skills_off, is_skill=True)
        items += self._scan_dir_items("command", self.p.commands, self.p.commands_off, is_skill=False)
        items += self._scan_plugins()
        items += self._scan_mcp()
        items += self._scan_cloud()
        overrides = self.group_overrides()
        in_preset = {}
        for pr in self.presets():
            for iid in pr.get("on", []):
                in_preset.setdefault(iid, []).append(pr["id"])
        auto = self.auto_meta()
        for it in items:
            self._decorate(it, overrides, auto)
            it["presets"] = in_preset.get(it["id"], [])
        new = {i["id"] for i in self.new_items(items)}
        for it in items:
            it["new"] = it["id"] in new
            if it["new"]:
                _, sp = self.classify(it)
                it["suggested_presets"] = [p for p in sp if p not in it["presets"]]
        return items

    def _scan_dir_items(self, kind, on_dir, off_dir, is_skill):
        out = []
        for folder, enabled in ((on_dir, True), (off_dir, False)):
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                if name.startswith(".") or name in SKIP_SKILL_DIRS:
                    continue
                full = os.path.join(folder, name)
                if is_skill:
                    if not os.path.isdir(full):
                        continue
                    key = name
                    desc = _frontmatter_description(os.path.join(full, "SKILL.md"))
                else:
                    if not name.endswith(".md"):
                        continue
                    key = name[:-3]
                    desc = _frontmatter_description(full)
                out.append({
                    "id": f"{kind}:{key}", "kind": kind, "key": key, "enabled": enabled,
                    "raw_desc": desc, "path": full,
                    "broken": os.path.islink(full) and not os.path.exists(full),
                })
        return out

    @staticmethod
    def _plugin_path(key, installed):
        for rec in (installed.get("plugins", {}).get(key) or []):
            if os.path.isdir(rec.get("installPath", "")):
                return rec["installPath"]
        return ""

    def _plugin_desc(self, key, installed):
        for rec in (installed.get("plugins", {}).get(key) or []):
            for cand in (".claude-plugin/plugin.json", "plugin.json"):
                pj = _read_json(os.path.join(rec.get("installPath", ""), cand))
                if pj and pj.get("description"):
                    return pj["description"]
        return ""

    def _scan_plugins(self):
        settings = _read_json(self.p.settings, {}) or {}
        installed = _read_json(self.p.plugins_installed, {}) or {}
        out = []
        for key, val in (settings.get("enabledPlugins") or {}).items():
            out.append({
                "id": f"plugin:{key}", "kind": "plugin", "key": key, "enabled": bool(val),
                "raw_desc": self._plugin_desc(key, installed), "path": self._plugin_path(key, installed),
            })
        return out

    def _scan_mcp(self):
        cj = _read_json(self.p.claude_json, {}) or {}
        off = (_read_json(self.p.mcp_off, {}) or {}).get("servers", {})
        out = []
        for name, cfg in (cj.get("mcpServers") or {}).items():
            out.append({"id": f"mcp:{name}", "kind": "mcp", "key": name, "enabled": True,
                        "raw_desc": _mcp_summary(cfg)})
        for name, rec in off.items():
            if name in (cj.get("mcpServers") or {}):
                continue
            out.append({"id": f"mcp:{name}", "kind": "mcp", "key": name, "enabled": False,
                        "raw_desc": _mcp_summary(rec.get("config", {}))})
        return out

    def _scan_cloud(self):
        cj = _read_json(self.p.claude_json, {}) or {}
        names = cj.get("claudeAiMcpEverConnected")
        if names is None:
            names = ["claude.ai " + n for n in self.meta.get("cloud_default", [])]
        out = []
        for full in names:
            key = full.replace("claude.ai ", "", 1)
            out.append({"id": f"cloud:{key}", "kind": "cloud", "key": key, "enabled": True,
                        "readonly": True, "raw_desc": ""})
        # claude.ai에서 동기화된 계정 스킬 (보기 전용)
        for d in glob.glob(os.path.join(self.p.skills, "synced", "*", "*")):
            if os.path.isdir(d):
                name = os.path.basename(d)
                out.append({"id": f"synced:{name}", "kind": "synced", "key": name, "enabled": True,
                            "readonly": True, "path": d,
                            "raw_desc": _frontmatter_description(os.path.join(d, "SKILL.md"))})
        return out

    def _decorate(self, it, overrides, auto=None):
        a = (auto or {}).get(it["id"]) or {}
        m = self.meta["items"].get(it["id"]) or a
        default_name = it["key"].split("@")[0]
        it["name"] = m.get("name") or default_name
        it["original"] = it["key"]
        it["icon"] = m.get("icon") or self.meta["kind_icons"].get(it["kind"], "📦")
        it["desc"] = m.get("desc") or (_short(it.get("raw_desc", "")) if it.get("raw_desc") else "")
        it["group"] = (overrides.get(it["id"]) or m.get("group")
                       or self.classify(it)[0] or self.meta["kind_default_group"].get(it["kind"], "etc"))
        it["readonly"] = bool(it.get("readonly"))
        it["detail"] = a.get("detail")
        it["_src"] = it.pop("path", None) or ""  # 화면에는 안 보냄 (server가 _로 시작하는 키 제거)

    # ───────────────────────── 토글 엔진 ─────────────────────────
    def set_enabled(self, item_id, enabled: bool):
        kind, _, key = item_id.partition(":")
        if not key:
            raise SwitchError("잘못된 항목이에요")
        if kind == "skill":
            self._move_entry(self.p.skills, self.p.skills_off, key, enabled)
        elif kind == "command":
            self._move_entry(self.p.commands, self.p.commands_off, key + ".md", enabled)
        elif kind == "plugin":
            self._set_plugin(key, enabled)
        elif kind == "mcp":
            self._set_mcp(key, enabled)
        else:
            raise SwitchError("이 항목은 여기서 바꿀 수 없어요 (claude.ai 설정에서 관리)")

    def _move_entry(self, on_dir, off_dir, name, enabled):
        if "/" in name or name in ("", ".", "..") or name in SKIP_SKILL_DIRS:
            raise SwitchError("잘못된 이름이에요")
        src_dir, dst_dir = (off_dir, on_dir) if enabled else (on_dir, off_dir)
        src, dst = os.path.join(src_dir, name), os.path.join(dst_dir, name)
        if os.path.lexists(dst) and not os.path.lexists(src):
            return  # 이미 원하는 상태
        if not os.path.lexists(src):
            raise SwitchError(f"'{name}'을(를) 찾을 수 없어요")
        if os.path.lexists(dst):
            raise SwitchError(f"'{name}'이(가) 양쪽에 다 있어요. 직접 확인해 주세요: {dst_dir}")
        os.makedirs(dst_dir, exist_ok=True)
        os.rename(src, dst)  # 링크 자체를 옮김 — 원본 폴더는 그대로

    def _set_plugin(self, key, enabled):
        path = self.p.settings
        try:
            with open(_real(path), encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            raise SwitchError("settings.json이 없어요")
        data = json.loads(text)
        plugins = data.get("enabledPlugins") or {}
        if key not in plugins:
            raise SwitchError(f"플러그인 '{key}'을(를) 찾을 수 없어요")
        if bool(plugins[key]) == enabled:
            return
        # 서식을 그대로 두려고 해당 값만 글자 단위로 바꾼다
        pat = re.compile(r'(' + re.escape(json.dumps(key, ensure_ascii=False)) + r'\s*:\s*)(true|false)')
        matches = pat.findall(text)
        if len(matches) == 1:
            new_text = pat.sub(lambda m: m.group(1) + ("true" if enabled else "false"), text)
        else:
            plugins[key] = enabled
            data["enabledPlugins"] = plugins
            new_text = _dump(data, _detect_indent(text), text)
        self._write_json_checked(
            path, new_text,
            lambda d: d.get("enabledPlugins", {}).get(key) is enabled
            and {k: v for k, v in d.items() if k != "enabledPlugins"}
            == {k: v for k, v in data.items() if k != "enabledPlugins"},
        )

    def _set_mcp(self, name, enabled):
        path = self.p.claude_json
        with open(_real(path), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text)
        indent = _detect_indent(text)
        servers = data.get("mcpServers")
        if servers is None:
            servers = {}
        vault = _read_json(self.p.mcp_off, {}) or {}
        vault.setdefault("servers", {})
        os.makedirs(self.p.app, exist_ok=True)

        if not enabled:
            if name not in servers:
                if name in vault["servers"]:
                    return
                raise SwitchError(f"커넥터 '{name}'을(를) 찾을 수 없어요")
            order = list(servers.keys())
            vault["servers"][name] = {"config": servers[name], "index": order.index(name),
                                      "removed_at": _dt.datetime.now().isoformat(timespec="seconds")}
            # 보관함 먼저 저장 → 그다음 원본에서 제거 (설정이 사라지는 순간이 없도록)
            self._backup(self.p.mcp_off)
            _atomic_write(self.p.mcp_off, _dump(vault, "  "))
            new_servers = {k: v for k, v in servers.items() if k != name}
            data["mcpServers"] = new_servers
            self._write_json_checked(path, _dump(data, indent, text),
                                     lambda d: name not in (d.get("mcpServers") or {}))
        else:
            if name in servers:
                vault["servers"].pop(name, None)
                _atomic_write(self.p.mcp_off, _dump(vault, "  "))
                return
            rec = vault["servers"].get(name)
            if not rec:
                raise SwitchError(f"보관함에 '{name}'이(가) 없어요")
            items = list(servers.items())
            idx = min(max(int(rec.get("index", len(items))), 0), len(items))
            items.insert(idx, (name, rec["config"]))
            data["mcpServers"] = dict(items)
            self._write_json_checked(path, _dump(data, indent, text),
                                     lambda d: (d.get("mcpServers") or {}).get(name) == rec["config"])
            vault["servers"].pop(name, None)
            _atomic_write(self.p.mcp_off, _dump(vault, "  "))


def _kw_in(kw, text):
    """키워드 포함 여부. 영문은 단어 경계로(‘ui’가 ‘build’에 걸리지 않게), 한글은 그냥 포함."""
    kw = kw.lower()
    if re.fullmatch(r"[a-z0-9.+#/ -]+", kw):
        return re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text) is not None
    return kw in text


def _mcp_summary(cfg):
    if not isinstance(cfg, dict):
        return ""
    if cfg.get("url"):
        return f"원격 서버 · {cfg['url']}"
    cmd = " ".join([str(cfg.get("command", ""))] + [str(a) for a in (cfg.get("args") or [])[:3]])
    return f"실행: {cmd}".strip()
