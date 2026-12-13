"""
Local-only Management App for Decentralised Network (127.0.0.1:4444).
Never exposed publicly; forwards Master Admin reads & mutations directly to the
active GitHub Actions runner (zero split-brain with @Logtst_bot) and falls back
to local SQLite + db-state sync when the runner is offline.
"""
import asyncio
import base64
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.settings import get_settings
from services.master_admin import fetch_overview, handle_mutation, master_admin_token

HTML_PATH = Path(__file__).parent / "index.html"
HOST = "127.0.0.1"
PORT = 4444
PAGES_BACKEND_URL = "https://pocomon9.github.io/decentralised-network-bot/backend.json"
REPO_BACKEND_API = "https://api.github.com/repos/pocomon9/decentralised-network-bot/contents/docs/backend.json"

_bg_loop = asyncio.new_event_loop()
threading.Thread(target=_bg_loop.run_forever, daemon=True).start()

_tunnel_cache: dict[str, object] = {"url": "", "ts": 0.0}


def _run_async(coro):
    return asyncio.run_coroutine_threadsafe(coro, _bg_loop).result(timeout=60)


def _discover_live_tunnel_url(force_refresh: bool = False) -> str:
    now = time.monotonic()
    cached_url = str(_tunnel_cache.get("url") or "")
    cached_ts = float(_tunnel_cache.get("ts") or 0.0)
    if not force_refresh and cached_url and (now - cached_ts) < 5.0:
        return cached_url

    # Prefer GitHub API docs/backend.json (instant) and fall back to GitHub Pages
    token = get_settings().github_token or os.environ.get("GH_TOKEN", "")
    if token:
        try:
            req = urllib.request.Request(
                REPO_BACKEND_API,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "dn-local-admin",
                },
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
                decoded = base64.b64decode(meta["content"]).decode("utf-8")
                url = str(json.loads(decoded).get("url", "")).rstrip("/")
                if url:
                    _tunnel_cache.update({"url": url, "ts": now})
                    return url
        except Exception:
            pass

    try:
        req = urllib.request.Request(
            f"{PAGES_BACKEND_URL}?t={int(time.time())}",
            headers={"User-Agent": "dn-local-admin"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            url = str(json.loads(resp.read().decode("utf-8")).get("url", "")).rstrip("/")
            if url:
                _tunnel_cache.update({"url": url, "ts": now})
                return url
    except Exception:
        pass

    return ""


def _proxy_live_admin(method: str, api_path: str, body: Optional[dict] = None) -> Optional[tuple[int, dict]]:
    settings = get_settings()
    admin_tok = master_admin_token(settings.bot_token)
    if not admin_tok:
        return None

    for force in (False, True):
        tunnel_url = _discover_live_tunnel_url(force_refresh=force)
        if not tunnel_url:
            continue
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "X-Master-Admin-Token": admin_tok,
            "User-Agent": "dn-local-admin",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{tunnel_url}{api_path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 400/403 from the live app itself should be surfaced, not retried as offline
            if exc.code in (400, 403):
                try:
                    return exc.code, json.loads(exc.read().decode("utf-8"))
                except Exception:
                    return exc.code, {"ok": False, "message": str(exc)}
            _tunnel_cache["url"] = ""
        except Exception:
            _tunnel_cache["url"] = ""
    return None


class LocalAdminHandler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/overview":
            try:
                live = _proxy_live_admin("GET", "/api/master-admin/overview")
                if live is not None:
                    code, data = live
                    self._send_json(code, data)
                    return

                if "sync=1" in (parsed.query or ""):
                    from scripts.gh_runner import pull_db_from_state_branch
                    pull_db_from_state_branch()
                data = _run_async(fetch_overview())
                data["live_source"] = "local_fallback"
                self._send_json(200, data)
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            return
        if path in ("/", "/index.html"):
            html = HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/action":
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            action = body.get("action", "")
            payload = body.get("payload", {})
            try:
                if action != "push_db_state":
                    live = _proxy_live_admin("POST", "/api/master-admin/action", body)
                    if live is not None:
                        code, res = live
                        self._send_json(code, res)
                        return

                res = _run_async(handle_mutation(action, payload))
                if res.get("ok") and action != "push_db_state":
                    from scripts.gh_runner import push_db_to_state_branch
                    push_db_to_state_branch(f"Local Admin fallback mutation: {action} [skip ci]")
                self._send_json(200, res)
            except Exception as exc:
                self._send_json(400, {"ok": False, "message": str(exc)})
            return
        self._send_json(404, {"error": "Not found"})


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), LocalAdminHandler)
    print(f"Decentralised Network Local Admin App running on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
