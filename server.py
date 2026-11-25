"""Skill Switch — 로컬 서버 (표준 라이브러리만 사용).

python3 server.py [--port 47821] [--no-open] [--idle-exit 180]
127.0.0.1에서만 열리고, 다른 웹사이트가 몰래 설정을 바꾸지 못하도록
POST 요청은 전용 헤더(X-Skill-Switch)와 Host 확인을 요구한다.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402
import translator  # noqa: E402
import updater  # noqa: E402
import discover  # noqa: E402
from urllib.parse import parse_qs, urlsplit  # noqa: E402

STATIC = os.path.join(core.APP_DIR, "static")


class App:
    def __init__(self, store: core.Store):
        self.store = store
        self.lock = threading.Lock()
        self.last_action = None  # {"label": str, "changes": [(id, 이전값)]}
        self.last_seen = time.time()
        self.updater = updater.Updater()
        self.restart = False
        self.installing = 0  # 앱 안에서 설치하는 중이면 그 항목을 '새 항목'으로 띄우지 않음
        self.discover = discover.Discover(store.p)
        self.translator = translator.Translator(store)

    # ── 상태 ──
    def state(self):
        items = self.store.scan()
        self.translator.kick(items)       # 한국어 설명이 없는 항목은 백그라운드로 만들기
        self.translator.mark(items)
        for it in items:                  # 내부용 키(_로 시작)는 화면에 안 보냄
            for k in [k for k in it if k.startswith("_")]:
                del it[k]
        meta = self.store.meta
        toggleable = [i for i in items if not i["readonly"]]
        return {
            "items": items,
            "groups": meta["groups"],
            "kind_labels": meta["kind_labels"],
            "presets": self.store.presets(),
            "cloud_settings_url": meta["cloud_settings_url"],
            "counts": {"on": sum(i["enabled"] for i in toggleable), "total": len(toggleable)},
            "undo": self.last_action["label"] if self.last_action else None,
            "version": updater.local_version(),
            "new_count": 0 if self.installing else sum(1 for i in items if i.get("new")),
            "auto_ko": self.translator.available,
        }

    def _apply(self, changes):
        """changes: [(id, 원하는 값)] — 중간에 실패하면 앞서 바꾼 것을 되돌린다."""
        before = {i["id"]: i["enabled"] for i in self.store.scan()}
        done = []
        try:
            for iid, val in changes:
                if iid not in before or before[iid] == val:
                    continue
                self.store.set_enabled(iid, val)
                done.append((iid, before[iid]))
        except Exception:
            for iid, prev in reversed(done):
                try:
                    self.store.set_enabled(iid, prev)
                except Exception:
                    pass
            raise
        return done

    # ── 앱 안에서 설치: 그룹 추천 → 설치 → 고른 그룹에 넣고 꺼둔 채로 (켜기 버튼으로 켬) ──
    def suggest_group(self, repo, names):
        text = self.discover.describe(repo, names)
        group, _ = self.store.classify(text)
        return group or "etc"

    def after_install(self, repo, done, group):
        ids = list(self.discover.item_ids(repo, done).values())
        items = {i["id"]: i for i in self.store.scan()}
        for iid in ids:
            if items.get(iid, {}).get("enabled"):
                self.store.set_enabled(iid, False)
        self.store.adopt([i for i in ids if i in items], {i: group for i in ids})
        items = {i["id"]: i for i in self.store.scan()}
        return [{"id": i, "name": items[i]["name"], "icon": items[i]["icon"], "enabled": items[i]["enabled"],
                 "group": items[i]["group"]} for i in ids if i in items]

    def toggle(self, iid, enabled):
        done = self._apply([(iid, bool(enabled))])
        if done:
            name = next((i["name"] for i in self.store.scan() if i["id"] == iid), iid)
            self.last_action = {"label": f"{name} {'켜기' if enabled else '끄기'}", "changes": done}

    def preset_plan(self, pid):
        preset = next((p for p in self.store.presets() if p["id"] == pid), None)
        if not preset:
            raise core.SwitchError("프리셋을 찾을 수 없어요")
        want = set(preset["on"])
        plan = []
        for it in self.store.scan():
            if it["readonly"]:
                continue
            target = it["id"] in want
            if it["enabled"] != target:
                plan.append({"id": it["id"], "name": it["name"], "icon": it["icon"], "enabled": target})
        return preset, plan

    def apply_preset(self, pid):
        preset, plan = self.preset_plan(pid)
        done = self._apply([(p["id"], p["enabled"]) for p in plan])
        if done:
            self.last_action = {"label": f"{preset['name']} 적용", "changes": done}
        return len(done)

    def undo(self):
        if not self.last_action:
            raise core.SwitchError("되돌릴 변경이 없어요")
        self._apply([(iid, prev) for iid, prev in reversed(self.last_action["changes"])])
        self.last_action = None


def make_handler(app: App, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "SkillSwitch/1.0"

        def log_message(self, fmt, *args):  # 조용히
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            app.last_seen = time.time()
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            path = self.path.split("?", 1)[0]
            if path == "/api/state":
                try:
                    with app.lock:
                        return self._send(200, app.state())
                except core.SwitchError as e:
                    return self._send(500, {"error": str(e)})
            if path == "/api/update":
                return self._send(200, app.updater.check(force="force=1" in self.path))
            if path == "/api/discover":
                return self._send(200, app.discover.status())
            if path == "/api/discover/detail":
                repo = (parse_qs(urlsplit(self.path).query).get("repo") or [""])[0]
                try:
                    return self._send(200, app.discover.detail(repo))
                except discover.DiscoverError as e:
                    return self._send(404, {"error": str(e)})
            if path == "/api/ping":
                return self._send(200, {"ok": True, "app": "skill-switch"})
            if path == "/":
                path = "/index.html"
            full = os.path.realpath(os.path.join(STATIC, path.lstrip("/")))
            if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            with open(full, "rb") as f:
                return self._send(200, f.read(), ctype)

        def do_POST(self):
            app.last_seen = time.time()
            origin = self.headers.get("Origin")
            if (not self._host_ok() or self.headers.get("X-Skill-Switch") != "1"
                    or (origin and origin.split("://", 1)[-1] not in allowed_hosts)):
                return self._send(403, {"error": "forbidden"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except (ValueError, json.JSONDecodeError):
                return self._send(400, {"error": "잘못된 요청"})
            path = self.path
            # 인기 탭: 오래 걸리므로 app.lock 밖에서 (다른 화면이 멈추지 않게)
            if path == "/api/discover/refresh":
                app.discover.refresh_async(force=True)
                return self._send(200, app.discover.status())
            if path == "/api/discover/search":
                try:
                    app.discover.search_async(body.get("q", ""))
                except discover.DiscoverError as e:
                    return self._send(409, {"error": str(e)})
                return self._send(200, app.discover.status())
            if path == "/api/discover/search/clear":
                app.discover.clear_search()
                return self._send(200, app.discover.status())
            if path == "/api/discover/suggest":
                try:
                    names = [str(n) for n in body.get("names") or []]
                    with app.lock:
                        group = app.suggest_group(str(body.get("repo", "")), names)
                except discover.DiscoverError as e:
                    return self._send(409, {"error": str(e)})
                return self._send(200, {"group": group})
            if path == "/api/discover/install":
                repo = str(body.get("repo", ""))
                group = str(body.get("group") or "etc")
                app.installing += 1
                try:
                    names = body.get("names")
                    result = app.discover.install(repo, [str(n) for n in names] if isinstance(names, list) else None)
                    try:
                        with app.lock:
                            result["installed"] = app.after_install(repo, result["done"], group) if result["done"] else []
                    except (core.SwitchError, discover.DiscoverError, OSError) as e:
                        result["installed"], result["warn"] = [], f"설치는 됐지만 그룹 정리에 실패했어요: {e}"
                except discover.DiscoverError as e:
                    return self._send(409, {"error": str(e)})
                except OSError as e:
                    return self._send(500, {"error": f"파일 작업 실패: {e}"})
                finally:
                    app.installing -= 1
                return self._send(200, {"result": result, "status": app.discover.status()})
            try:
                with app.lock:
                    if path == "/api/toggle":
                        app.toggle(str(body["id"]), bool(body["enabled"]))
                    elif path == "/api/preset/plan":
                        preset, plan = app.preset_plan(str(body["id"]))
                        return self._send(200, {"preset": preset, "plan": plan})
                    elif path == "/api/preset/apply":
                        app.apply_preset(str(body["id"]))
                    elif path == "/api/undo":
                        app.undo()
                    elif path == "/api/group":
                        app.store.set_group(str(body["id"]), body.get("group") or None)
                    elif path == "/api/new/adopt":
                        ids = body.get("ids") or [i["id"] for i in app.store.scan() if i.get("new")]
                        groups = body.get("groups") if isinstance(body.get("groups"), dict) else {}
                        app.store.adopt([str(x) for x in ids], {str(k): str(v) for k, v in groups.items()})
                    elif path == "/api/update/apply":
                        try:
                            new = app.updater.apply()
                        except updater.UpdateError as e:
                            return self._send(409, {"error": str(e)})
                        app.restart = True
                        threading.Thread(target=self.server.shutdown, daemon=True).start()
                        return self._send(200, {"ok": True, "version": new})
                    elif path == "/api/quit":
                        threading.Thread(target=self.server.shutdown, daemon=True).start()
                        return self._send(200, {"ok": True})
                    else:
                        return self._send(404, {"error": "not found"})
                    return self._send(200, app.state())
            except core.SwitchError as e:
                return self._send(409, {"error": str(e)})
            except (KeyError, TypeError):
                return self._send(400, {"error": "잘못된 요청"})
            except OSError as e:
                return self._send(500, {"error": f"파일 작업 실패: {e}"})

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("SKILL_SWITCH_PORT", 47821)))
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--idle-exit", type=int, default=180, help="화면이 닫힌 뒤 N초 지나면 종료 (0=계속 실행)")
    args = ap.parse_args()

    try:
        os.makedirs(os.path.join(os.path.expanduser("~"), ".claude", "skill-switch"), exist_ok=True)
        with open(os.path.join(os.path.expanduser("~"), ".claude", "skill-switch", "app-dir"), "w", encoding="utf-8") as f:
            f.write(core.APP_DIR)
    except OSError:
        pass
    app = App(core.Store())
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app, args.port))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Skill Switch: {url}", flush=True)

    if args.idle_exit > 0:
        def watchdog():
            while True:
                time.sleep(10)
                if time.time() - app.last_seen > args.idle_exit:
                    httpd.shutdown()
                    return
        threading.Thread(target=watchdog, daemon=True).start()

    def daily_discover():  # 켜져 있는 동안 하루 한 번 인기 목록 갱신
        while True:
            app.discover.refresh_async()
            time.sleep(3600)
    threading.Thread(target=daily_discover, daemon=True).start()

    if not args.no_open:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    if app.restart:  # 업데이트 후 새 코드로 다시 시작 (같은 포트)
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "--port", str(args.port),
                                  "--no-open", "--idle-exit", str(args.idle_exit)])


if __name__ == "__main__":
    main()
