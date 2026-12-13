"""GitHub Actions 2-profile 1-hour rotating runner for Bot + Student WebApp + Cloudflare Tunnel.

Runs bot.main + webapp.server (port 8080) + cloudflared tunnel together inside the active
runner so SQLite has zero write conflicts, updates docs/backend.json via GitHub API so the
static GitHub Pages WebApp overlay always points to the live Cloudflare tunnel, periodically
snapshots decentralised_network.db to the private `db-state` repo, and performs a
pre-warmed zero-gap handover every hour.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "decentralised_network.db"
DB_BRANCH = "db-state"
BACKUP_INTERVAL_SECONDS = int(os.environ.get("DB_BACKUP_INTERVAL_SECONDS", "60"))
MAX_RUNTIME_SECONDS = int(os.environ.get("MAX_RUNTIME_SECONDS", "3600"))
MAX_WEBAPP_RUNTIME_SECONDS = int(os.environ.get("MAX_WEBAPP_RUNTIME_SECONDS", "9000"))
STARTUP_DELAY_SECONDS = int(os.environ.get("STARTUP_DELAY_SECONDS", "4"))
HANDOVER_OVERLAP_SECONDS = int(os.environ.get("HANDOVER_OVERLAP_SECONDS", "25"))

_stop_requested = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _stop_requested
    print(f"[gh_runner] Received signal {signum}, shutting down gracefully...", flush=True)
    _stop_requested = True


signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)


def _data_repo_url() -> str:
    repo = os.environ.get("GITHUB_DATA_REPO") or ""
    token = os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN", "")
    if not token or not repo:
        try:
            from config.settings import get_settings
            s = get_settings()
            repo = repo or s.github_data_repo
            token = token or s.github_token
        except Exception:
            pass
    repo = repo or "pocomon9/decentralised-network-data"
    if token:
        return f"https://x-access-token:{token}@github.com/{repo}.git"
    return f"https://github.com/{repo}.git"


def get_remote_state_sha() -> str:
    """Return the current commit SHA of the `db-state` branch on GitHub."""
    url = _data_repo_url()
    res = subprocess.run(
        ["git", "ls-remote", url, f"refs/heads/{DB_BRANCH}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return ""
    return res.stdout.strip().split()[0]


def _restore_sqlite_file(src_file: Path, dst_file: Path) -> None:
    """Safely restore src_file into dst_file using SQLite online backup API."""
    if not dst_file.exists():
        shutil.copy2(src_file, dst_file)
        return
    src_conn = sqlite3.connect(str(src_file), timeout=30)
    dst_conn = sqlite3.connect(str(dst_file), timeout=30)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


STATE_SHA_FILE = ROOT_DIR / ".db_state_sha"


def pull_db_from_state_branch() -> str:
    """Download the latest decentralised_network.db from `db-state` and return its commit SHA."""
    remote_sha = ""
    try:
        remote_sha = get_remote_state_sha()
    except Exception:
        remote_sha = ""

    if remote_sha and DB_PATH.exists() and DB_PATH.stat().st_size > 0 and STATE_SHA_FILE.exists():
        if STATE_SHA_FILE.read_text(encoding="utf-8").strip() == remote_sha:
            return remote_sha

    url = _data_repo_url()
    with tempfile.TemporaryDirectory() as tmp:
        res = subprocess.run(
            [
                "git",
                "-c",
                "http.lowSpeedLimit=1000",
                "-c",
                "http.lowSpeedTime=10",
                "clone",
                "--depth",
                "1",
                "--branch",
                DB_BRANCH,
                url,
                tmp,
            ],
            capture_output=True,
            text=True,
            timeout=25,
        )
        if res.returncode != 0:
            print(f"[gh_runner] No existing '{DB_BRANCH}' branch found; starting with fresh/local DB.", flush=True)
            return ""
        remote_db = Path(tmp) / "decentralised_network.db"
        if remote_db.exists() and remote_db.stat().st_size > 0:
            _restore_sqlite_file(remote_db, DB_PATH)
            print(f"[gh_runner] Restored DB from '{DB_BRANCH}' ({DB_PATH.stat().st_size} bytes).", flush=True)
        sha_res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp, capture_output=True, text=True)
        sha = sha_res.stdout.strip() if sha_res.returncode == 0 else remote_sha
        if sha:
            STATE_SHA_FILE.write_text(sha, encoding="utf-8")
        return sha


def snapshot_sqlite_db(dest_path: Path) -> bool:
    """Create a crash-safe SQLite online backup of DB_PATH to dest_path."""
    if not DB_PATH.exists():
        return False
    src_conn = sqlite3.connect(str(DB_PATH), timeout=30)
    dst_conn = sqlite3.connect(str(dest_path), timeout=30)
    try:
        src_conn.backup(dst_conn)
        return True
    finally:
        dst_conn.close()
        src_conn.close()


def push_db_to_state_branch(commit_msg: str) -> bool:
    """Push a safe SQLite snapshot of decentralised_network.db to the `db-state` orphan branch."""
    if not DB_PATH.exists():
        return False
    url = _data_repo_url()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        clone_res = subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", DB_BRANCH, url, str(tmp_path)],
            capture_output=True,
            text=True,
        )
        if clone_res.returncode != 0:
            subprocess.run(["git", "init"], cwd=tmp_path, check=True)
            subprocess.run(["git", "checkout", "--orphan", DB_BRANCH], cwd=tmp_path, check=True)
            subprocess.run(["git", "remote", "add", "origin", url], cwd=tmp_path, check=True)

        subprocess.run(["git", "config", "user.name", "Decentralised Bot Runner"], cwd=tmp_path, check=True)
        subprocess.run(["git", "config", "user.email", "bot-runner@users.noreply.github.com"], cwd=tmp_path, check=True)

        snap_file = tmp_path / "decentralised_network.db"
        if not snapshot_sqlite_db(snap_file):
            return False

        subprocess.run(["git", "add", "decentralised_network.db"], cwd=tmp_path, check=True)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=tmp_path)
        if diff.returncode == 0:
            sha_res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True)
            if sha_res.returncode == 0 and sha_res.stdout.strip():
                STATE_SHA_FILE.write_text(sha_res.stdout.strip(), encoding="utf-8")
            print("[gh_runner] DB unchanged; skipping push.", flush=True)
            return True

        subprocess.run(["git", "commit", "-m", commit_msg], cwd=tmp_path, check=True)
        push_res = subprocess.run(
            ["git", "push", "origin", f"HEAD:{DB_BRANCH}", "--force"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        if push_res.returncode == 0:
            sha_res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True)
            if sha_res.returncode == 0 and sha_res.stdout.strip():
                STATE_SHA_FILE.write_text(sha_res.stdout.strip(), encoding="utf-8")
            print(f"[gh_runner] Synced DB snapshot to '{DB_BRANCH}'.", flush=True)
            return True
        print(f"[gh_runner] Failed to push DB snapshot: {push_res.stderr}", file=sys.stderr, flush=True)
        return False


def update_pages_backend_json(tunnel_url: str, profile_name: str) -> None:
    """Update docs/backend.json in the public repo so GitHub Pages points to the active Cloudflare tunnel."""
    token = os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("PAGES_REPO") or "pocomon9/decentralised-network-bot"
    if not token or not tunnel_url:
        return
    api_url = f"https://api.github.com/repos/{repo}/contents/docs/backend.json"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "decentralised-bot-runner",
    }
    sha = None
    existing_urls: list[dict[str, str]] = []
    try:
        with urllib.request.urlopen(urllib.request.Request(api_url, headers=headers), timeout=15) as r:
            meta = json.loads(r.read().decode())
            sha = meta.get("sha")
            old_cfg = json.loads(base64.b64decode(meta["content"]).decode())
            if isinstance(old_cfg.get("urls"), list):
                existing_urls = [x for x in old_cfg["urls"] if isinstance(x, dict) and x.get("url")]
    except Exception:
        pass

    now_iso = datetime.now(timezone.utc).isoformat()
    merged_urls = [{"url": tunnel_url, "profile": profile_name, "updated_at": now_iso}]
    for item in existing_urls:
        if item.get("profile") != profile_name and item.get("url") != tunnel_url:
            merged_urls.append(item)
            if len(merged_urls) >= 2:
                break

    payload = {
        "url": tunnel_url,
        "urls": merged_urls,
        "profile": profile_name,
        "updated_at": now_iso,
    }
    body: dict[str, object] = {
        "message": f"Update live WebApp tunnel ({profile_name}) [skip ci]",
        "content": base64.b64encode(json.dumps(payload, indent=2).encode("utf-8")).decode("ascii"),
    }
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(
        api_url,
        data=json.dumps(body).encode("utf-8"),
        method="PUT",
        headers={**headers, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"[gh_runner] Updated docs/backend.json -> {tunnel_url} (HTTP {r.status}).", flush=True)
    except Exception as exc:
        print(f"[gh_runner] Failed to update docs/backend.json: {exc}", file=sys.stderr, flush=True)


def start_cloudflare_tunnel(profile_name: str) -> tuple[subprocess.Popen[str] | None, str]:
    """Start cloudflared quick tunnel if installed and publish its URL to docs/backend.json."""
    cf_bin = shutil.which("cloudflared")
    if not cf_bin:
        print("[gh_runner] cloudflared not found; skipping tunnel.", flush=True)
        return None, ""

    cf_proc = subprocess.Popen(
        [cf_bin, "tunnel", "--url", "http://127.0.0.1:8080", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    found_url: list[str] = []

    def _reader() -> None:
        assert cf_proc.stdout is not None
        for line in cf_proc.stdout:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not found_url:
                found_url.append(m.group(0))
                print(f"[gh_runner] Cloudflare tunnel ready: {found_url[0]}", flush=True)
                update_pages_backend_json(found_url[0], profile_name)

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline and not found_url and cf_proc.poll() is None:
        time.sleep(0.5)
    return cf_proc, (found_url[0] if found_url else "")


def trigger_next_profile(
    next_workflow: str,
    *,
    repo_override: str = "",
    token_override: str = "",
    runner_role: str = "bot",
) -> None:
    """Trigger a workflow via GitHub Actions workflow_dispatch."""
    if not next_workflow:
        return
    token = token_override or os.environ.get("NEXT_GH_PAT") or os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN", "")
    repo = repo_override or os.environ.get("NEXT_REPO") or os.environ.get("GITHUB_REPOSITORY", "pocomon9/decentralised-network-bot")
    if not token:
        print("[gh_runner] No GH_PAT/GITHUB_TOKEN available to trigger next profile.", file=sys.stderr, flush=True)
        return

    api_url = f"https://api.github.com/repos/{repo}/actions/workflows/{next_workflow}/dispatches"
    body = json.dumps({"ref": "main", "inputs": {"runner_role": runner_role}}).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "decentralised-bot-runner",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"[gh_runner] Dispatched next profile '{next_workflow}' (HTTP {resp.status}).", flush=True)
    except urllib.error.HTTPError as exc:
        print(
            f"[gh_runner] Failed to dispatch '{next_workflow}': HTTP {exc.code} {exc.read().decode('utf-8', 'ignore')}",
            file=sys.stderr,
            flush=True,
        )
    except Exception as exc:
        print(f"[gh_runner] Error dispatching '{next_workflow}': {exc}", file=sys.stderr, flush=True)


def _get_pending_bot_updates() -> int:
    """Check Telegram getWebhookInfo pending_update_count (0 when bot is actively polling)."""
    bot_tok = os.environ.get("BOT_TOKEN", "").strip()
    if not bot_tok:
        return 0
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{bot_tok}/getWebhookInfo", timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return int((data.get("result") or {}).get("pending_update_count", 0))
    except Exception:
        return 0


def main() -> int:
    profile_name = os.environ.get("BOT_PROFILE", "profile-1")
    runner_role = (os.environ.get("RUNNER_ROLE") or "both").strip().lower()
    if runner_role not in {"bot", "webapp", "both"}:
        runner_role = "both"
    next_workflow = os.environ.get("NEXT_WORKFLOW", "")
    self_repo = os.environ.get("GITHUB_REPOSITORY", "pocomon9/decentralised-network-bot")
    self_workflow = os.environ.get("SELF_WORKFLOW") or ("bot_profile_1.yml" if "pocomon9" in self_repo else "bot_runner.yml")
    self_pat = os.environ.get("SELF_GH_PAT") or os.environ.get("GH_PAT") or ""
    role_limit_seconds = MAX_WEBAPP_RUNTIME_SECONDS if runner_role == "webapp" else MAX_RUNTIME_SECONDS
    print(f"[gh_runner] Starting {profile_name} (role={runner_role}, max_runtime={role_limit_seconds}s, next={next_workflow})", flush=True)

    if STARTUP_DELAY_SECONDS > 0 and runner_role in {"bot", "both"}:
        print(f"[gh_runner] Waiting {STARTUP_DELAY_SECONDS}s for previous runner socket cleanup...", flush=True)
        time.sleep(STARTUP_DELAY_SECONDS)

    last_state_sha = pull_db_from_state_branch()

    webapp_proc = None
    cf_proc = None
    cf_url = ""
    bot_proc = None

    if runner_role in {"webapp", "both"}:
        webapp_proc = subprocess.Popen([sys.executable, "-m", "webapp.server"], cwd=str(ROOT_DIR))
        cf_proc, cf_url = start_cloudflare_tunnel(profile_name)
    if runner_role in {"bot", "both"}:
        bot_proc = subprocess.Popen([sys.executable, "-m", "bot.main"], cwd=str(ROOT_DIR))

    start_ts = time.monotonic()
    last_backup_ts = start_ts
    last_remote_check_ts = start_ts
    last_cf_retry_ts = start_ts
    watchdog_interval = 90 if "profile-1" in profile_name else (150 if "profile-2" in profile_name else 210)
    last_watchdog_ts = start_ts
    last_recovery_ts = 0.0
    stale_bot_hits = 0
    dispatched_next = False
    handover_stop_ts: float | None = None

    def _sync_bidirectional(reason_msg: str, push_if_unchanged_remote: bool) -> None:
        nonlocal last_state_sha
        remote_sha = get_remote_state_sha()
        if remote_sha and remote_sha != last_state_sha:
            print("[gh_runner] Newer db-state commit detected (e.g. Local Admin); pulling instead of overwriting...", flush=True)
            last_state_sha = pull_db_from_state_branch()
            return
        if push_if_unchanged_remote and push_db_to_state_branch(reason_msg):
            new_sha = get_remote_state_sha()
            if new_sha:
                last_state_sha = new_sha

    try:
        while True:
            if bot_proc is not None:
                ret = bot_proc.poll()
                if ret is not None:
                    print(f"[gh_runner] bot.main exited unexpectedly with code {ret}; restarting in 3s...", flush=True)
                    time.sleep(3)
                    bot_proc = subprocess.Popen([sys.executable, "-m", "bot.main"], cwd=str(ROOT_DIR))
                    continue

            if webapp_proc is not None and webapp_proc.poll() is not None:
                print("[gh_runner] webapp.server exited unexpectedly; restarting in 2s...", flush=True)
                time.sleep(2)
                webapp_proc = subprocess.Popen([sys.executable, "-m", "webapp.server"], cwd=str(ROOT_DIR))
                continue

            now = time.monotonic()
            if _stop_requested:
                print("[gh_runner] Stop signal received; terminating services...", flush=True)
                break

            if runner_role in {"webapp", "both"} and (cf_proc is None or cf_proc.poll() is not None or not cf_url) and (now - last_cf_retry_ts >= 15):
                if cf_proc is not None and cf_proc.poll() is None:
                    cf_proc.terminate()
                print("[gh_runner] Restarting Cloudflare tunnel...", flush=True)
                cf_proc, cf_url = start_cloudflare_tunnel(profile_name)
                last_cf_retry_ts = now

            if not dispatched_next and (now - start_ts >= role_limit_seconds):
                print(f"[gh_runner] Reached rotation limit ({role_limit_seconds}s, role={runner_role}); rotating...", flush=True)
                _sync_bidirectional(f"Pre-handover DB backup from {profile_name} [skip ci]", True)
                if runner_role == "bot":
                    if next_workflow:
                        trigger_next_profile(next_workflow, runner_role="bot")
                    if self_pat:
                        trigger_next_profile(self_workflow, repo_override=self_repo, token_override=self_pat, runner_role="webapp")
                elif runner_role == "webapp":
                    if self_pat:
                        trigger_next_profile(self_workflow, repo_override=self_repo, token_override=self_pat, runner_role="webapp")
                else:
                    if next_workflow:
                        trigger_next_profile(next_workflow, runner_role="both")
                dispatched_next = True
                handover_stop_ts = time.monotonic() + HANDOVER_OVERLAP_SECONDS

            if handover_stop_ts is not None and now >= handover_stop_ts:
                print(f"[gh_runner] Handover overlap complete ({HANDOVER_OVERLAP_SECONDS}s); stopping services...", flush=True)
                break

            if now - last_remote_check_ts >= 15:
                _sync_bidirectional("", False)
                last_remote_check_ts = now

            if runner_role == "webapp" and next_workflow and (now - last_watchdog_ts >= watchdog_interval):
                last_watchdog_ts = now
                pending = _get_pending_bot_updates()
                if pending > 0:
                    stale_bot_hits += 1
                    print(f"[gh_runner] Watchdog: {pending} pending Telegram update(s) (hit {stale_bot_hits}/2).", flush=True)
                    if stale_bot_hits >= 2 and (now - last_recovery_ts >= 240):
                        print(f"[gh_runner] Watchdog: Bot offline — restarting bot on {next_workflow}!", flush=True)
                        trigger_next_profile(next_workflow, runner_role="bot")
                        last_recovery_ts = now
                        stale_bot_hits = 0
                else:
                    stale_bot_hits = 0

            if now - last_backup_ts >= BACKUP_INTERVAL_SECONDS:
                _sync_bidirectional(f"Periodic DB backup from {profile_name} [skip ci]", True)
                last_backup_ts = now
                last_remote_check_ts = now

            time.sleep(2)
    finally:
        for p in (bot_proc, webapp_proc, cf_proc):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=5)
        push_db_to_state_branch(f"Final DB backup from {profile_name} [skip ci]")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
