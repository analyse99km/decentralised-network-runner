"""
Local-only Management App for Decentralised Network (127.0.0.1:4444).
Never exposed publicly; syncs directly with the private GitHub storage repo
(`pocomon9/decentralised-network-data`, branch `db-state`) so Local Master Admin,
the Bot, and the Mini App all share the same GitHub-backed state independently.
"""
import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.gh_runner import pull_db_from_state_branch, push_db_to_state_branch
from services.master_admin import fetch_overview, handle_mutation

HTML_PATH = Path(__file__).parent / "index.html"
HOST = "127.0.0.1"
PORT = 4444

_bg_loop = asyncio.new_event_loop()
threading.Thread(target=_bg_loop.run_forever, daemon=True).start()
_db_sync_lock = threading.Lock()


def _run_async(coro):
    return asyncio.run_coroutine_threadsafe(coro, _bg_loop).result(timeout=60)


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
                sync_warning = ""
                if "sync=1" in (parsed.query or ""):
                    with _db_sync_lock:
                        try:
                            pull_db_from_state_branch()
                        except Exception as exc:
                            sync_warning = str(exc)
                data = _run_async(fetch_overview())
                data["live_source"] = "github_private_repo"
                if sync_warning:
                    data["sync_warning"] = sync_warning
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
                with _db_sync_lock:
                    if action == "push_db_state":
                        ok = push_db_to_state_branch("Local Admin manual DB push [skip ci]")
                        self._send_json(200, {"ok": ok, "message": "Pushed DB to private db-state repo!" if ok else "Failed to push DB."})
                        return

                    pull_db_from_state_branch()
                    res = _run_async(handle_mutation(action, payload))
                    if res.get("ok"):
                        pushed = push_db_to_state_branch(f"Local Admin: {action} [skip ci]")
                        if not pushed:
                            res["message"] = f"{res.get('message', 'Done')} (warning: GitHub db-state push failed)"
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
