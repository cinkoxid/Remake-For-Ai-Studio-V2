import http.server
import socketserver
import json
import os
import sys
import time
import threading
from urllib.parse import urlparse, parse_qs
import urllib.parse
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config") if os.path.exists(os.path.join(PACKAGE_ROOT, "Config")) else r"C:\Workspace\Config"

# Környezeti változók biztosítása a SYSTEM fiók alatt futó háttérfolyamat számára
if "USERPROFILE" not in os.environ or "systemprofile" in os.environ.get("USERPROFILE", "").lower():
    os.environ["USERPROFILE"] = r"C:\Users\User"
    os.environ["HOME"] = r"C:\Users\User"
if "ANTIGRAVITY_APP_DATA_DIR" not in os.environ or "systemprofile" in os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").lower():
    os.environ["ANTIGRAVITY_APP_DATA_DIR"] = r"C:\Users\User\.gemini\antigravity"
if "LOCALAPPDATA" not in os.environ or "systemprofile" in os.environ.get("LOCALAPPDATA", "").lower():
    os.environ["LOCALAPPDATA"] = r"C:\Users\User\AppData\Local"
if "APPDATA" not in os.environ or "systemprofile" in os.environ.get("APPDATA", "").lower():
    os.environ["APPDATA"] = r"C:\Users\User\AppData\Roaming"

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
sys.path.append(r"C:\Workspace\scripts")
_PA_INDEX_DIR = r"C:\Workspace\scripts\PaIndex"
if _PA_INDEX_DIR not in sys.path:
    sys.path.append(_PA_INDEX_DIR)

PORT = 8090
SERVER_BOOT_ID = f"{int(time.time())}_{os.getpid()}"
STATE_FILE = os.path.join(CONFIG_DIR, "swarm_live_state.json")
SESSIONS_DIR = os.path.join(CONFIG_DIR, "SwarmSessions")
TRACKER_FILE = os.path.join(CONFIG_DIR, "vertex_billing_tracker.json")
DIRECT_ACTIVITY_FILE = os.path.join(CONFIG_DIR, "vertex_direct_activity.json")

try:
    import VertexActivityLogger as act_logger
except Exception:
    act_logger = None

try:
    import VertexSessionCache as vsc
except Exception:
    vsc = None

try:
    import VertexWebConsole as vwc
except Exception:
    vwc = None

try:
    import VertexOpenAiProxy as vproxy
except Exception:
    vproxy = None

try:
    import GDriveCliBridge as gdrive_cli
except Exception:
    gdrive_cli = None

try:
    import VertexSwarm as vswarm
except Exception:
    vswarm = None

try:
    import VertexVectorRag as vrag
except Exception:
    vrag = None

try:
    import VertexBillingTracker as vbt
except Exception:
    vbt = None

try:
    import pa_index_core as pa_idx
except Exception:
    pa_idx = None

try:
    import VertexLocalBridge as vbridge
except Exception:
    vbridge = None

import importlib

MODULE_MTIMES: Dict[str, float] = {}

def check_and_reload_modules(force: bool = False) -> List[str]:
    reloaded = []
    modules_map = [
        ("VertexActivityLogger", "act_logger"),
        ("VertexSessionCache", "vsc"),
        ("VertexSwarm", "vswarm"),
        ("VertexWebConsole", "vwc"),
        ("VertexOpenAiProxy", "vproxy"),
        ("GDriveCliBridge", "gdrive_cli"),
        ("VertexVectorRag", "vrag"),
        ("VertexBillingTracker", "vbt"),
        ("VertexCacheLog", "vcachelog"),
        ("McpClientManager", "mcp_mgr"),
        ("VertexSwarmBuilder", "vswarm_builder"),
        ("MicrosoftLearnMcpClient", "ms_learn"),
        ("MicrosoftBestPracticeAuditor", "ms_auditor"),
        ("pa_index_core", "pa_idx"),
        ("VertexLocalBridge", "vbridge"),
    ]
    for mod_name, var_name in modules_map:
        try:
            mod = sys.modules.get(mod_name)
            if not mod:
                try:
                    mod = importlib.import_module(mod_name)
                    globals()[var_name] = mod
                except Exception:
                    continue
            fpath = getattr(mod, "__file__", None)
            if not fpath or not os.path.exists(fpath):
                continue
            mtime = os.path.getmtime(fpath)
            last_mtime = MODULE_MTIMES.get(mod_name, 0.0)
            if force or last_mtime == 0.0 or mtime > last_mtime:
                importlib.reload(mod)
                MODULE_MTIMES[mod_name] = mtime
                globals()[var_name] = mod
                if force or last_mtime > 0.0:
                    reloaded.append(mod_name)
        except Exception as e:
            sys.stderr.write(f"[HotReload] Error reloading {mod_name}: {e}\n")
    return reloaded

def cleanup_zombie_sessions():
    try:
        sdirs = [SESSIONS_DIR, r"C:\Workspace\Config\SwarmSessions", r"C:\Workspace\PythonVertex\Config\SwarmSessions"]
        for sdir in sdirs:
            if os.path.exists(sdir):
                for fname in os.listdir(sdir):
                    if fname.endswith(".json") and (fname.startswith("coding_") or fname.startswith("coding_v2_") or fname.startswith("patch_") or fname.startswith("debate_") or fname.startswith("debate_v2_") or fname.startswith("swarm_")):
                        fpath = os.path.join(sdir, fname)
                        try:
                            with open(fpath, "r", encoding="utf-8") as f:
                                data = json.load(f)
                            if data.get("active") is True and not data.get("paused"):
                                data["active"] = False
                                data["current_phase_name"] = "Megszakítva (Szerver újraindulás / Timeout)"
                                for n in data.get("nodes", []):
                                    if n.get("status") == "RUNNING":
                                        n["status"] = "FAILED"
                                        n["error"] = "Szerver újraindult vagy háttér timeout lépett fel"
                                diag_item = {
                                    "id": f"diag_{int(time.time())}",
                                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                    "severity": "error",
                                    "source": "server_lifecycle",
                                    "title": "Folyamat megszakadt (Szerver újraindulás / Timeout)",
                                    "message": "A Swarm folyamat félbeszakadt a Python szerver újraindulása vagy háttér időtúllépés miatt.",
                                    "details": f"Fájl: {fname}",
                                    "recoverable": True
                                }
                                data.setdefault("diagnostics", []).append(diag_item)
                                data["last_error"] = diag_item["message"]
                                with open(fpath, "w", encoding="utf-8") as f:
                                    json.dump(data, f, indent=2, ensure_ascii=False)

                                conv_id = data.get("conversation_id")
                                if conv_id and vwc:
                                    try:
                                        vwc.get_session(conv_id)
                                    except Exception:
                                        pass
                        except Exception:
                            pass
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    s = json.load(f)
                if s.get("active") is True and not s.get("paused"):
                    s["active"] = False
                    s["current_phase_name"] = "Megszakítva (Szerver újraindulás / Timeout)"
                    for n in s.get("nodes", []):
                        if n.get("status") == "RUNNING":
                            n["status"] = "FAILED"
                            n["error"] = "Szerver újraindult vagy háttér timeout lépett fel"
                    s.setdefault("diagnostics", []).append({
                        "id": f"diag_{int(time.time())}",
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "severity": "error",
                        "source": "server_lifecycle",
                        "title": "Folyamat megszakadt (Szerver újraindulás / Timeout)",
                        "message": "A Swarm folyamat félbeszakadt a Python szerver újraindulása vagy háttér időtúllépés miatt.",
                        "details": "Live state timeout",
                        "recoverable": True
                    })
                    with open(STATE_FILE, "w", encoding="utf-8") as f:
                        json.dump(s, f, indent=2, ensure_ascii=False)
            except Exception:
                pass
    except Exception as e:
        sys.stderr.write(f"[StartupCleanup] Warning: {e}\n")

DASHBOARD_HTML_PATH = os.path.join(PACKAGE_ROOT, "Web", "dashboard_v2.html")

_SWARM_SESSION_FILE_CACHE_LOCK = threading.Lock()
_SWARM_SESSION_FILE_CACHE: Dict[str, tuple] = {}


def _read_swarm_json_cached(fp: str) -> tuple:
    mtime = os.path.getmtime(fp)
    with _SWARM_SESSION_FILE_CACHE_LOCK:
        cached = _SWARM_SESSION_FILE_CACHE.get(fp)
        if cached and cached[0] == mtime:
            return mtime, dict(cached[1])
    with open(fp, "r", encoding="utf-8") as f:
        data = json.load(f)
    with _SWARM_SESSION_FILE_CACHE_LOCK:
        _SWARM_SESSION_FILE_CACHE[fp] = (mtime, data)
        if len(_SWARM_SESSION_FILE_CACHE) > 400:
            oldest_keys = list(_SWARM_SESSION_FILE_CACHE.keys())[:100]
            for k in oldest_keys:
                _SWARM_SESSION_FILE_CACHE.pop(k, None)
    return mtime, dict(data)


def get_all_sessions():
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    sessions = []
    seen_ids = set()
    
    # 1. ALWAYS read the primary live STATE_FILE (swarm_live_state.json)
    if os.path.exists(STATE_FILE):
        try:
            mtime, s = _read_swarm_json_cached(STATE_FILE)
            sid = s.get("session_id") or "live_swarm"
            s["session_id"] = sid
            
            if s.get("active") and not s.get("paused") and (time.time() - mtime) > 3600:
                s["active"] = False
                s["current_phase_name"] = "Swarm Run Completed"
                s["nodes"] = [
                    {**n, "status": "COMPLETED"} if n.get("status") == "RUNNING" else n
                    for n in s.get("nodes", [])
                ]

            s["_mtime"] = mtime
            sessions.append(s)
            seen_ids.add(sid)
        except Exception as e:
            sys.stderr.write(f"Error loading STATE_FILE: {e}\n")

    # 2. Read all files in SESSIONS_DIR (using mtime cache to avoid redundant JSON parsing on 750ms polls)
    files = [os.path.join(SESSIONS_DIR, f) for f in os.listdir(SESSIONS_DIR) if f.endswith(".json")]
    for fp in files:
        try:
            mtime, s = _read_swarm_json_cached(fp)
            sid = s.get("session_id") or os.path.splitext(os.path.basename(fp))[0]
            s["session_id"] = sid

            if sid in seen_ids or any(existing.get("goal") == s.get("goal") and abs(existing.get("_mtime", 0) - mtime) < 120 for existing in sessions):
                continue
            
            if s.get("active") and not s.get("paused") and (time.time() - mtime) > 3600:
                s["active"] = False
                s["current_phase_name"] = "Swarm Run Completed"
                s["nodes"] = [
                    {**n, "status": "COMPLETED"} if n.get("status") == "RUNNING" else n
                    for n in s.get("nodes", [])
                ]
                try:
                    with open(fp, "w", encoding="utf-8") as f:
                        json.dump(s, f, indent=2, ensure_ascii=False)
                    with _SWARM_SESSION_FILE_CACHE_LOCK:
                        _SWARM_SESSION_FILE_CACHE.pop(fp, None)
                except Exception:
                    pass

            s["_mtime"] = mtime
            sessions.append(s)
            seen_ids.add(sid)
        except Exception as e:
            sys.stderr.write(f"Error loading session file {fp}: {e}\n")

    sessions.sort(key=lambda x: (not x.get("active", False), -x.get("_mtime", 0)))
    return sessions

def get_active_swarms() -> List[Dict[str, Any]]:
    sessions = get_all_sessions()
    return [
        {
            "session_id": s.get("session_id"),
            "domain": s.get("domain"),
            "goal": (s.get("goal") or "")[:120],
        }
        for s in sessions if s.get("active")
    ]

_VSCODE_USAGE_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}

def get_vscode_usage_data(force: bool = False) -> Dict[str, Any]:
    now_ts = time.time()
    if not force and _VSCODE_USAGE_CACHE["data"] is not None and (now_ts - float(_VSCODE_USAGE_CACHE["ts"])) < 5.0:
        return _VSCODE_USAGE_CACHE["data"]
    if vbt and hasattr(vbt, "get_vscode_copilot_usage"):
        try:
            res = vbt.get_vscode_copilot_usage(limit_sessions=15)
            _VSCODE_USAGE_CACHE["ts"] = now_ts
            _VSCODE_USAGE_CACHE["data"] = res
            return res
        except Exception:
            pass
    return {"available": False, "total_calls": 0, "total_tokens": 0, "total_cost_usd": 0.0, "model_stats": {}, "recent_sessions": []}

def get_billing_data():
    billing_data = {
        "current_balance_usd": 300.0,
        "total_spend_usd": 0.0,
        "percent_remaining": 100.0,
        "expiration_date": "2027-02-10",
        "days_left": 88,
        "total_calls": 0,
        "model_stats": {},
        "vscode_usage": get_vscode_usage_data(force=False),
    }
    if os.path.exists(TRACKER_FILE):
        try:
            with open(TRACKER_FILE, "r", encoding="utf-8") as f:
                tr = json.load(f)
                billing_data["current_balance_usd"] = tr.get("current_balance_usd", 300.0)
                billing_data["total_spend_usd"] = tr.get("total_spend_usd", 0.0)
                billing_data["percent_remaining"] = tr.get("percent_remaining", 100.0)
                billing_data["expiration_date"] = tr.get("expiration_date", "2027-02-10")
                billing_data["total_calls"] = tr.get("total_calls", 0)
                billing_data["model_stats"] = tr.get("model_stats", {})
                try:
                    exp_dt = datetime.strptime(billing_data["expiration_date"], "%Y-%m-%d")
                    billing_data["days_left"] = max(0, (exp_dt - datetime.now()).days)
                except Exception:
                    billing_data["days_left"] = 88
        except Exception:
            pass

    try:
        import VertexAiMcpBridge as bridge
        billing_data["auth_mode"] = bridge.get_active_auth_mode()
        billing_data["engine_mode"] = bridge.get_active_auth_mode()
        billing_data["active_engine"] = bridge.get_effective_engine()
        billing_data["has_gemini_key"] = bool(bridge.get_active_gemini_api_key())
    except Exception:
        billing_data["auth_mode"] = "vertex"
        billing_data["engine_mode"] = "vertex"
        billing_data["active_engine"] = "vertex"
        billing_data["has_gemini_key"] = False

    try:
        import VertexBillingTracker as tracker
        if hasattr(tracker, "get_studio_quota_status"):
            billing_data["studio_quota"] = tracker.get_studio_quota_status()
    except Exception:
        billing_data["studio_quota"] = {}

    return billing_data

def get_direct_activity_data():
    if act_logger:
        try:
            return act_logger.get_activity_data()
        except Exception:
            pass
    if os.path.exists(DIRECT_ACTIVITY_FILE):
        try:
            with open(DIRECT_ACTIVITY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"active_call": None, "recent_calls": []}

MCP_AUTH_STATE_FILE = r"C:\Workspace\scripts\Logs\mcp_auth_state.json"

def _kill_process_tree(pid: int):
    if not pid:
        return
    try:
        import subprocess
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=5)
    except Exception:
        pass

def _run_process_tree(cmd: List[str], timeout_sec: int = 60, cwd: Optional[str] = None):
    """
    Futtat egy külső folyamatot ideiglenes fájl-alapú stdout/stderr átirányítással
    és teljes Windows processzfa-leállítással (taskkill /F /T).
    Megelőzi a Windows al-folyamat örökölt pipe deadlockokat (pl. powershell -> python -> pac/mcp).
    Visszatér: (returncode, stdout_text, stderr_text, timed_out)
    """
    import subprocess
    import tempfile

    out_f = tempfile.TemporaryFile(mode="w+b")
    err_f = tempfile.TemporaryFile(mode="w+b")
    proc = None
    timed_out = False
    try:
        creation_flags = 0
        if os.name == "nt" and hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            creation_flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            creation_flags |= subprocess.CREATE_NO_WINDOW

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out_f,
            stderr=err_f,
            cwd=cwd,
            creationflags=creation_flags
        )
        try:
            proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_process_tree(proc.pid)
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass

        out_f.seek(0)
        err_f.seek(0)
        stdout_text = out_f.read().decode("utf-8", errors="replace")
        stderr_text = err_f.read().decode("utf-8", errors="replace")
        rc = proc.returncode if proc and proc.returncode is not None else (-1 if timed_out else 1)
        return rc, stdout_text, stderr_text, timed_out
    finally:
        try:
            out_f.close()
        except Exception:
            pass
        try:
            err_f.close()
        except Exception:
            pass

_ALLOWED_DEPLOY_ROOTS = [
    os.path.normcase(os.path.abspath(r"C:\Workspace")),
    os.path.normcase(os.path.abspath(r"G:\My Drive\workspace")),
    os.path.normcase(os.path.abspath(PACKAGE_ROOT)),
]


def _is_allowed_deploy_path(target_path: str) -> bool:
    norm_t = os.path.normcase(os.path.abspath(target_path))
    base_low = os.path.basename(norm_t).lower()
    if any(s in base_low for s in ("connect-pharmapnp", "gcp_vertex_sa", ".env", ".pfx", ".pem", ".key")):
        return False
    for root in _ALLOWED_DEPLOY_ROOTS:
        if norm_t == root or norm_t.startswith(root + os.sep):
            return True
    return False


class SwarmHandler(http.server.BaseHTTPRequestHandler):
    def _cors_origin(self) -> Optional[str]:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return "http://127.0.0.1:8090"
        low = origin.lower()
        if (
            low.startswith("http://127.0.0.1")
            or low.startswith("http://localhost")
            or low.startswith("https://127.0.0.1")
            or low.startswith("https://localhost")
            or low.startswith("vscode-webview://")
            or low == "https://aistudio.google.com"
            or low == "null"
        ):
            return origin
        return None

    def _send_cors_headers(self):
        allow_origin = self._cors_origin()
        if allow_origin:
            self.send_header("Access-Control-Allow-Origin", allow_origin)
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")

    def _reject_if_active_tasks(self, action_label: str = "reload modules") -> bool:
        direct_data = get_direct_activity_data() or {}
        active_calls_map = direct_data.get("active_calls") if isinstance(direct_data.get("active_calls"), dict) else {}
        active_direct_count = len(active_calls_map) if active_calls_map else (1 if direct_data.get("active_call") else 0)
        active_swarms = get_active_swarms()
        if active_swarms or active_direct_count > 0:
            self.send_json_response({
                "success": False,
                "status": "BLOCKED_ACTIVE_TASKS",
                "message": f"Cannot {action_label} while active chats or Swarm runs are in progress.",
                "active_swarms": len(active_swarms),
                "active_direct": active_direct_count
            }, status_code=409)
            return True
        return False

    def _is_strict_bridge_origin(self, localhost_only: bool = False) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not vbridge:
            return False
        return vbridge.is_localhost_origin(origin) if localhost_only else vbridge.is_allowed_bridge_origin(origin)

    def _send_bridge_json(self, data: Any, status_code: int = 200, localhost_only: bool = False):
        try:
            origin = (self.headers.get("Origin") or "").strip()
            allow_origin = None
            if origin and vbridge:
                ok_orig = vbridge.is_localhost_origin(origin) if localhost_only else vbridge.is_allowed_bridge_origin(origin)
                if ok_orig:
                    allow_origin = origin
            resp_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            if allow_origin:
                self.send_header("Access-Control-Allow-Origin", allow_origin)
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
            self.end_headers()
            self.wfile.write(resp_bytes)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except Exception as e:
            sys.stderr.write(f"[_send_bridge_json] Error: {e}\n")

    def _require_bridge_auth(self, localhost_only_for_token: bool = False) -> bool:
        if not vbridge:
            self._send_bridge_json({"ok": False, "error": "VertexLocalBridge module not loaded."}, status_code=503)
            return False
        if not self._is_strict_bridge_origin(localhost_only=localhost_only_for_token):
            self._send_bridge_json({"ok": False, "error": "Origin not permitted for local bridge."}, status_code=403)
            return False
        if not localhost_only_for_token:
            auth_h = self.headers.get("Authorization") or ""
            if not vbridge.verify_bearer_token(auth_h):
                self._send_bridge_json({"ok": False, "status": "unauthorized", "error": "Valid Authorization: Bearer token required."}, status_code=401)
                return False
        return True

    def do_OPTIONS(self):
        parsed_opt = urlparse(self.path)
        if (parsed_opt.path.startswith("/api/local_tools/") and parsed_opt.path != "/api/local_tools/policy") or parsed_opt.path.startswith("/api/mcp/") or parsed_opt.path.startswith("/api/gdocs/"):
            localhost_only = parsed_opt.path in (
                "/api/local_tools/token",
                "/api/local_tools/token/rotate",
                "/api/mcp/servers",
                "/api/mcp/servers/delete",
                "/api/mcp/import",
            ) or parsed_opt.path.startswith("/api/mcp/servers/")
            origin = (self.headers.get("Origin") or "").strip()
            ok = bool(vbridge and (vbridge.is_localhost_origin(origin) if localhost_only else vbridge.is_allowed_bridge_origin(origin)))
            if not ok:
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
            self.end_headers()
            return
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/mcp/servers/"):
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            sid = parsed.path[len("/api/mcp/servers/"):].strip("/")
            try:
                import McpClientManager as mcm
                res = mcm.delete_custom_server(sid)
                status = 200 if res.get("success") else 400
                self._send_bridge_json({**res, "servers": mcm.discover_mcp_servers(include_tools=True)}, status_code=status, localhost_only=True)
            except Exception as e:
                self._send_bridge_json({"success": False, "error": str(e)}, status_code=500, localhost_only=True)
            return
        self.send_json_response({"error": "Not found"}, status_code=404)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        # GET /api/admin/reload - Explicit administrative reload protected against active tasks
        if parsed.path == "/api/admin/reload":
            if self._reject_if_active_tasks("reload modules"):
                return
            reloaded = check_and_reload_modules(force=True)
            self.send_json_response({"success": True, "reloaded": reloaded, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            return

        # GET /api/billing/vscode
        if parsed.path == "/api/billing/vscode":
            force_refresh = qs.get("refresh", ["0"])[0] in ("1", "true")
            self.send_json_response(get_vscode_usage_data(force=force_refresh))
            return

        # Endpoint: Delete Session
        if parsed.path == "/api/session/delete":
            session_id = qs.get("id", [""])[0]
            if session_id:
                for sdir in [SESSIONS_DIR, r"C:\Workspace\Config\SwarmSessions", r"C:\Workspace\PythonVertex\Config\SwarmSessions"]:
                    if os.path.exists(sdir):
                        for f_cand in [f"{session_id}.json", f"{session_id}_result.json", session_id]:
                            target_fp = os.path.join(sdir, f_cand)
                            if os.path.exists(target_fp):
                                try:
                                    os.remove(target_fp)
                                except Exception:
                                    pass
                for st_fp in [STATE_FILE, r"C:\Workspace\Config\swarm_live_state.json", r"C:\Workspace\PythonVertex\Config\swarm_live_state.json"]:
                    if os.path.exists(st_fp):
                        try:
                            with open(st_fp, "r", encoding="utf-8") as f:
                                s = json.load(f)
                            if s.get("session_id") == session_id:
                                standby_data = {
                                    "session_id": "standby",
                                    "domain": "standby",
                                    "active": False,
                                    "goal": "Nincs aktív Swarm folyamat",
                                    "current_phase": 0,
                                    "current_phase_name": "Készenlét (Standby)",
                                    "start_time": "",
                                    "elapsed_sec": 0.0,
                                    "nodes": [],
                                    "thoughts_log": [],
                                    "telemetry": [],
                                    "final_blueprint": ""
                                }
                                with open(st_fp, "w", encoding="utf-8") as f:
                                    json.dump(standby_data, f, indent=2, ensure_ascii=False)
                        except Exception:
                            pass
            self.send_json_response({"status": "DELETED", "session_id": session_id})
            return

        # Endpoint: Complete Session
        if parsed.path == "/api/session/complete":
            session_id = qs.get("id", [""])[0]
            if session_id:
                for sdir in [SESSIONS_DIR, r"C:\Workspace\Config\SwarmSessions", r"C:\Workspace\PythonVertex\Config\SwarmSessions"]:
                    if os.path.exists(sdir):
                        target_fp = os.path.join(sdir, f"{session_id}.json")
                        if os.path.exists(target_fp):
                            try:
                                with open(target_fp, "r", encoding="utf-8") as f:
                                    s = json.load(f)
                                s["active"] = False
                                s["current_phase_name"] = "Manuálisan lezárva (Completed)"
                                for n in s.get("nodes", []):
                                    if n.get("status") in ("RUNNING", "WAITING"):
                                        n["status"] = "COMPLETED"
                                with open(target_fp, "w", encoding="utf-8") as f:
                                    json.dump(s, f, indent=2, ensure_ascii=False)
                            except Exception:
                                pass
                for st_fp in [STATE_FILE, r"C:\Workspace\Config\swarm_live_state.json", r"C:\Workspace\PythonVertex\Config\swarm_live_state.json"]:
                    if os.path.exists(st_fp):
                        try:
                            with open(st_fp, "r", encoding="utf-8") as f:
                                s = json.load(f)
                            if s.get("session_id") == session_id:
                                s["active"] = False
                                s["current_phase_name"] = "Manuálisan lezárva (Completed)"
                                for n in s.get("nodes", []):
                                    if n.get("status") in ("RUNNING", "WAITING"):
                                        n["status"] = "COMPLETED"
                                with open(st_fp, "w", encoding="utf-8") as f:
                                    json.dump(s, f, indent=2, ensure_ascii=False)
                        except Exception:
                            pass
            self.send_json_response({"status": "COMPLETED", "session_id": session_id})
            return

        # Endpoint: Kill Direct Call
        if parsed.path == "/api/direct/kill":
            call_id = qs.get("id", [""])[0]
            if call_id and act_logger:
                try:
                    if hasattr(act_logger, "mark_call_killed"):
                        act_logger.mark_call_killed(call_id)
                    data = act_logger.get_activity_data()
                    active_calls = data.get("active_calls", {})
                    target_call = active_calls.get(call_id) or data.get("active_call")
                    if target_call and (target_call.get("call_id") == call_id or not call_id):
                        target_id = target_call.get("call_id", call_id)
                        if hasattr(act_logger, "mark_call_killed"):
                            act_logger.mark_call_killed(target_id)
                        start_ts = target_call.get("start_timestamp", 0)
                        elapsed = round(time.time() - start_ts, 2) if start_ts else 0.0
                        target_call["status"] = "KILLED"
                        target_call["elapsed_sec"] = elapsed
                        target_call["answer_text"] = "A hívást a felhasználó a Dashboard kezelőfelületéről manuálisan leállította (Kilövés)."
                        data.setdefault("recent_calls", []).insert(0, target_call)
                        if target_id in active_calls:
                            del active_calls[target_id]
                        data["active_calls"] = active_calls
                        data["active_call"] = list(active_calls.values())[-1] if active_calls else None
                        act_logger.save_activity_data(data)
                except Exception:
                    pass
            self.send_json_response({"status": "KILLED", "call_id": call_id})
            return

        # Endpoint: Kill All Running Direct Calls
        if parsed.path == "/api/direct/kill_all":
            killed_count = 0
            if act_logger:
                try:
                    data = act_logger.get_activity_data()
                    active_calls = data.get("active_calls", {})
                    now_ts = time.time()
                    for cid, target_call in list(active_calls.items()):
                        if hasattr(act_logger, "mark_call_killed"):
                            act_logger.mark_call_killed(cid)
                        start_ts = target_call.get("start_timestamp", 0)
                        elapsed = round(now_ts - start_ts, 2) if start_ts else 0.0
                        target_call["status"] = "KILLED"
                        target_call["elapsed_sec"] = elapsed
                        target_call["answer_text"] = "A hívást a felhasználó a Dashboard kezelőfelületéről manuálisan leállította (Tömeges kilövés)."
                        data.setdefault("recent_calls", []).insert(0, target_call)
                        del active_calls[cid]
                        killed_count += 1
                    data["active_calls"] = {}
                    data["active_call"] = None
                    act_logger.save_activity_data(data)
                except Exception:
                    pass
            self.send_json_response({"status": "ALL_KILLED", "killed_count": killed_count})
            return

        # Endpoint: Context & Cache Inspector
        if parsed.path == "/api/context_cache":
            cache_info = vsc.get_context_cache_inspector_data() if vsc else {}
            self.send_json_response(cache_info)
            return

        # Endpoint: Context Payload Inspector (Full System Instruction, Skills, Chat History, Files, Knowledge)
        if parsed.path == "/api/context_payload":
            call_id = qs.get("call_id", [""])[0]
            conv_id = qs.get("conv_id", [""])[0]
            if vsc:
                payload_data = vsc.get_detailed_context_payload(call_id=call_id, conv_id=conv_id)
            else:
                payload_data = {"error": "vsc module not available"}
            self.send_json_response(payload_data)
            return

        # Endpoint: List Available Context Payloads
        if parsed.path == "/api/context_payloads_list":
            if vsc:
                list_data = vsc.list_context_payloads(30)
            else:
                list_data = []
            self.send_json_response(list_data)
            return

        # Console: List Sessions
        if parsed.path == "/api/console/sessions":
            sessions = vwc.list_sessions() if vwc else []
            self.send_json_response(sessions)
            return

        # Console: Get Single Session
        if parsed.path == "/api/console/session":
            sess_id = qs.get("id", [""])[0] or qs.get("session_id", [""])[0]
            if vwc and sess_id:
                data = vwc.get_session(sess_id)
            else:
                data = {"error": "Missing session_id or vwc unavailable"}
            self.send_json_response(data)
            return

        # Console: Session Context Window & Token Breakdown
        if parsed.path == "/api/console/session/context_breakdown":
            sess_id = qs.get("id", [""])[0] or qs.get("session_id", [""])[0]
            model = qs.get("model", [""])[0] or None
            if vwc and sess_id:
                try:
                    data = vwc.get_session_context_breakdown(sess_id, model)
                except Exception as e:
                    data = {"error": str(e)}
            else:
                data = {"error": "Missing session_id or vwc unavailable"}
            self.send_json_response(data)
            return

        # Console: File Browser
        if parsed.path == "/api/console/files_browse":
            folder = qs.get("folder", [""])[0] or None
            res = vwc.browse_workspace_files(folder) if vwc else {}
            self.send_json_response(res)
            return

        # Console: Serve Image Attachment Preview safely
        if parsed.path == "/api/console/attachment":
            fp = qs.get("path", [""])[0]
            if not fp:
                self.send_json_response({"error": "Missing path"}, 400)
                return
            norm_fp = os.path.normpath(fp)
            base_low = os.path.basename(norm_fp).lower()
            if any(s in base_low for s in ["gcp_vertex_sa", "connect-pharmapnp", ".env", "secret", "token", ".pfx", ".pem", ".key"]):
                self.send_json_response({"error": "Forbidden"}, 403)
                return
            ext = os.path.splitext(norm_fp)[1].lower()
            img_mime_map = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".webp": "image/webp",
                ".gif": "image/gif",
                ".bmp": "image/bmp",
            }
            if ext not in img_mime_map:
                self.send_json_response({"error": "Unsupported attachment preview type"}, 400)
                return
            if not os.path.exists(norm_fp) or not os.path.isfile(norm_fp):
                self.send_json_response({"error": f"Fájl nem található: {norm_fp}"}, 404)
                return
            try:
                with open(norm_fp, "rb") as ff:
                    raw_bytes = ff.read()
                self.send_response(200)
                self.send_header("Content-Type", img_mime_map[ext])
                self.send_header("Content-Length", str(len(raw_bytes)))
                self.send_header("Cache-Control", "private, max-age=3600")
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(raw_bytes)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass
            except Exception as e:
                self.send_json_response({"error": str(e)}, 500)
            return

        # Console: Safe File Preview (Swarm & Context Inspector - Local + AI Studio Drive/Inline)
        if parsed.path == "/api/console/file_preview":
            import base64
            fp = qs.get("path", [""])[0]
            drive_id = qs.get("drive_id", [""])[0].strip()
            att_name = qs.get("name", [""])[0].strip()
            att_mime = qs.get("mime_type", [""])[0].strip()
            sess_id = qs.get("session_id", [""])[0].strip()
            chunk_idx_raw = qs.get("chunk_idx", [""])[0].strip()

            if fp.startswith("gdrive://") and not drive_id:
                drive_id = fp[len("gdrive://"):].strip()

            if not fp and not drive_id:
                self.send_json_response({"error": "Missing path or drive_id"}, 400)
                return

            # 1b. Vertex Studio Inline attachment (vs_inline_<c_idx>_<p_idx>)
            if drive_id.startswith("vs_inline_"):
                try:
                    parts_id = drive_id.split("_")
                    c_idx = int(parts_id[2])
                    p_idx = int(parts_id[3])
                    sess = vwc.get_session(sess_id) if (vwc and sess_id) else None
                    if not sess:
                        self.send_json_response({"error": "Session not found for Vertex Studio inline preview."}, 404)
                        return
                    src_file = sess.get("imported_from") or ""
                    if not src_file or not os.path.exists(src_file):
                        self.send_json_response({"error": "Cached Vertex Studio dataset file not found on disk."}, 404)
                        return
                    with open(src_file, "r", encoding="utf-8", errors="replace") as sf:
                        ds_json = json.load(sf)
                    meta_obj = json.loads(str((ds_json.get("metadata") or {}).get("text") or "{}"))
                    sp_obj = meta_obj.get("structured_prompt") or meta_obj.get("multimodal_prompt") or {}
                    contents = (sp_obj.get("prompt_message") or {}).get("contents") or []
                    if not contents:
                        contents = (((ds_json.get("metadata") or {}).get("promptApiSchema") or {}).get("multimodalPrompt") or {}).get("promptMessage", {}).get("contents") or []
                    if c_idx < 0 or c_idx >= len(contents):
                        self.send_json_response({"error": f"Content index {c_idx} out of range."}, 404)
                        return
                    parts = contents[c_idx].get("parts") or []
                    if p_idx < 0 or p_idx >= len(parts):
                        self.send_json_response({"error": f"Part index {p_idx} out of range."}, 404)
                        return
                    part = parts[p_idx]
                    iv = part.get("inline_data") or part.get("inlineData") or {}
                    mime_t = iv.get("mime_type") or iv.get("mimeType") or att_mime or "text/plain"
                    disp_name = att_name or f"vertex_inline_{c_idx}_{p_idx}"
                    b64_data = str(iv.get("data") or "")
                    if mime_t.startswith("image/"):
                        self.send_json_response({
                            "name": disp_name,
                            "path": f"gdrive://{drive_id}",
                            "size_kb": round(len(b64_data) * 3 / 4 / 1024, 1),
                            "is_image": True,
                            "mime_type": mime_t,
                            "data_url": f"data:{mime_t};base64,{b64_data}",
                            "content": "",
                            "truncated": False
                        })
                        return
                    try:
                        text_val = base64.b64decode(b64_data).decode("utf-8", errors="replace")
                    except Exception:
                        text_val = b64_data
                    max_chars = 200000
                    self.send_json_response({
                        "name": disp_name,
                        "path": f"gdrive://{drive_id}",
                        "size_kb": round(len(text_val.encode("utf-8", errors="ignore")) / 1024, 1),
                        "content": text_val[:max_chars],
                        "truncated": len(text_val) > max_chars,
                        "total_chars": len(text_val)
                    })
                    return
                except Exception as e:
                    self.send_json_response({"error": str(e)}, 500)
                    return

            # 1. AI Studio Inline attachment (inline_<idx>)
            if drive_id.startswith("inline_"):
                try:
                    c_idx = int(chunk_idx_raw) if chunk_idx_raw != "" else int(drive_id.split("_", 1)[1])
                    sess = vwc.get_session(sess_id) if (vwc and sess_id) else None
                    if not sess:
                        self.send_json_response({"error": "Session not found for inline attachment preview."}, 404)
                        return
                    src_candidates = []
                    if sess.get("imported_from"):
                        src_candidates.append(sess["imported_from"])
                    gid = sess.get("imported_gdrive_id")
                    if gid and vwc:
                        src_candidates.append(os.path.join(vwc.CONFIG_DIR, "AiStudioCache", f"{gid}.prompt"))
                        src_candidates.append(os.path.join(vwc.CONFIG_DIR, "AiStudioCache", f"{gid}.json"))
                    src_file = next((p for p in src_candidates if p and os.path.exists(p)), None)
                    if not src_file:
                        self.send_json_response({"error": "Source AI Studio file not found on disk for inline preview."}, 404)
                        return
                    with open(src_file, "r", encoding="utf-8", errors="replace") as sf:
                        raw_json = json.load(sf)
                    chunks = raw_json.get("chunkedPrompt", {}).get("chunks", []) or raw_json.get("chunks", [])
                    if c_idx < 0 or c_idx >= len(chunks):
                        self.send_json_response({"error": f"Inline chunk index {c_idx} out of range."}, 404)
                        return
                    chunk = chunks[c_idx]
                    iv = None
                    for ik in ("inlineFile", "inlineImage", "inlineData"):
                        if isinstance(chunk.get(ik), dict):
                            iv = chunk[ik]
                            break
                    if not iv:
                        self.send_json_response({"error": "No inline data found in chunk."}, 404)
                        return
                    mime_t = iv.get("mimeType") or att_mime or "text/plain"
                    disp_name = att_name or iv.get("displayName") or f"Inline_{c_idx}"
                    b64_data = str(iv.get("data") or "")
                    if mime_t.startswith("image/"):
                        self.send_json_response({
                            "name": disp_name,
                            "path": f"gdrive://{drive_id}",
                            "size_kb": round(len(b64_data) * 3 / 4 / 1024, 1),
                            "is_image": True,
                            "mime_type": mime_t,
                            "data_url": f"data:{mime_t};base64,{b64_data}",
                            "content": "",
                            "truncated": False
                        })
                        return
                    try:
                        decoded_bytes = base64.b64decode(b64_data)
                        text_val = decoded_bytes.decode("utf-8", errors="replace")
                    except Exception:
                        text_val = b64_data
                    max_chars = 200000
                    self.send_json_response({
                        "name": disp_name,
                        "path": f"gdrive://{drive_id}",
                        "size_kb": round(len(text_val.encode("utf-8", errors="ignore")) / 1024, 1),
                        "content": text_val[:max_chars],
                        "truncated": len(text_val) > max_chars,
                        "total_chars": len(text_val)
                    })
                    return
                except Exception as e:
                    self.send_json_response({"error": str(e)}, 500)
                    return

            # 2. AI Studio Google Drive attachment -> download/export to local cache first
            if drive_id:
                if not gdrive_cli or not gdrive_cli.is_available():
                    self.send_json_response({"error": "Google Drive CLI is unavailable for preview."}, 503)
                    return
                dl_res = gdrive_cli.download_or_export(drive_id, att_name or f"Drive_{drive_id}", att_mime)
                if not dl_res.get("success") or not dl_res.get("path"):
                    self.send_json_response({"error": dl_res.get("error") or "Failed to download file from Google Drive."}, 500)
                    return
                fp = dl_res["path"]

            norm_fp = os.path.normpath(fp)
            base_low = os.path.basename(norm_fp).lower()
            if any(s in base_low for s in ["gcp_vertex_sa", "connect-pharmapnp", ".env", "secret", "token", ".pfx", ".pem", ".key"]):
                self.send_json_response({"name": os.path.basename(norm_fp), "path": norm_fp, "size_kb": 0, "content": "[TITOKVÉDELEM: Bizalmas hitelesítő fájl tartalma nem jeleníthető meg.]", "truncated": False})
                return
            if not os.path.exists(norm_fp) or not os.path.isfile(norm_fp):
                self.send_json_response({"error": f"Fájl nem található: {norm_fp}"}, 404)
                return
            try:
                sz = os.path.getsize(norm_fp)
                ext = os.path.splitext(base_low)[1]
                img_mimes = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
                if ext in img_mimes:
                    if sz > 6 * 1024 * 1024:
                        self.send_json_response({"error": f"A kép túl nagy az előnézethez ({round(sz/1024/1024, 1)} MB)."}, 413)
                        return
                    with open(norm_fp, "rb") as imgf:
                        b64_img = base64.b64encode(imgf.read()).decode("ascii")
                    self.send_json_response({
                        "name": att_name or os.path.basename(norm_fp),
                        "path": norm_fp,
                        "size_kb": round(sz / 1024, 1),
                        "is_image": True,
                        "mime_type": img_mimes[ext],
                        "data_url": f"data:{img_mimes[ext]};base64,{b64_img}",
                        "content": "",
                        "truncated": False
                    })
                    return

                if ext == ".docx":
                    import zipfile
                    import xml.etree.ElementTree as ET
                    with zipfile.ZipFile(norm_fp, "r") as zf:
                        xml_bytes = zf.read("word/document.xml")
                    root = ET.fromstring(xml_bytes)
                    paras = []
                    for p in root.iter():
                        if p.tag.endswith("}p"):
                            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                            if texts:
                                paras.append("".join(texts))
                    raw_full = "\n".join(paras)
                    max_chars = 200000
                    self.send_json_response({
                        "name": att_name or os.path.basename(norm_fp),
                        "path": norm_fp,
                        "size_kb": round(sz / 1024, 1),
                        "content": raw_full[:max_chars],
                        "truncated": len(raw_full) > max_chars,
                        "total_chars": len(raw_full)
                    })
                    return

                max_chars = 200000
                with open(norm_fp, "r", encoding="utf-8", errors="replace") as ff:
                    raw = ff.read(max_chars)
                self.send_json_response({
                    "name": att_name or os.path.basename(norm_fp),
                    "path": norm_fp,
                    "size_kb": round(sz / 1024, 1),
                    "content": raw,
                    "truncated": sz > len(raw.encode("utf-8", errors="ignore"))
                })
            except Exception as e:
                self.send_json_response({"error": str(e)}, 500)
            return

        # Console: Export Session to DOCX
        if parsed.path == "/api/console/export/docx":
            sess_id = qs.get("id", [""])[0]
            if vwc and sess_id:
                try:
                    docx_path = vwc.export_session_to_docx(sess_id)
                    if os.path.exists(docx_path):
                        fn = os.path.basename(docx_path)
                        ascii_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', fn)
                        encoded_fn = urllib.parse.quote(fn)
                        with open(docx_path, "rb") as f:
                            docx_bytes = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fn}"; filename*=UTF-8\'\'{encoded_fn}')
                        self.send_header("Content-Length", str(len(docx_bytes)))
                        self.end_headers()
                        self.wfile.write(docx_bytes)
                        return
                    else:
                        self.send_json_response({"error": "A Word dokumentumot nem sikerült létrehozni"})
                        return
                except Exception as e:
                    self.send_json_response({"error": str(e)})
                    return
            else:
                self.send_json_response({"error": "Missing session_id"})
                return

        # Console: Export Session to Native PDF
        if parsed.path == "/api/console/export/pdf":
            sess_id = qs.get("id", [""])[0]
            if vwc and sess_id:
                try:
                    pdf_path = vwc.export_session_to_pdf(sess_id)
                    if os.path.exists(pdf_path):
                        fn = os.path.basename(pdf_path)
                        ascii_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', fn)
                        encoded_fn = urllib.parse.quote(fn)
                        with open(pdf_path, "rb") as f:
                            pdf_bytes = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/pdf")
                        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fn}"; filename*=UTF-8\'\'{encoded_fn}')
                        self.send_header("Content-Length", str(len(pdf_bytes)))
                        self.end_headers()
                        self.wfile.write(pdf_bytes)
                        return
                    else:
                        self.send_json_response({"error": "A PDF dokumentumot nem sikerült létrehozni"})
                        return
                except Exception as e:
                    self.send_json_response({"error": str(e)})
                    return
            else:
                self.send_json_response({"error": "Missing session_id"})
                return

        # Swarm: Export Blueprint to DOCX
        if parsed.path == "/api/swarm/export/docx":
            sess_id = qs.get("id", [""])[0]
            if vwc and sess_id:
                try:
                    target_fp = os.path.join(SESSIONS_DIR, f"{sess_id}.json")
                    if not os.path.exists(target_fp):
                        target_fp = os.path.join(r"C:\Workspace\Config\SwarmSessions", f"{sess_id}.json")
                    title = f"Swarm_Blueprint_{sess_id}"
                    bp_text = ""
                    if os.path.exists(target_fp):
                        with open(target_fp, "r", encoding="utf-8") as f:
                            s_data = json.load(f)
                        title = s_data.get("goal", title)[:45]
                        bp_text = s_data.get("final_blueprint") or ""
                        if not bp_text and s_data.get("nodes"):
                            for n in s_data.get("nodes", []):
                                if n.get("id") in ("aggregator", "judge") or "Aggregator" in n.get("name", "") or "Bíró" in n.get("name", ""):
                                    bp_text = n.get("output", "")
                    docx_path = vwc.export_blueprint_to_docx(title=title, blueprint_text=bp_text, session_id=sess_id)
                    if os.path.exists(docx_path):
                        fn = os.path.basename(docx_path)
                        ascii_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', fn)
                        encoded_fn = urllib.parse.quote(fn)
                        with open(docx_path, "rb") as f:
                            docx_bytes = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fn}"; filename*=UTF-8\'\'{encoded_fn}')
                        self.send_header("Content-Length", str(len(docx_bytes)))
                        self.end_headers()
                        self.wfile.write(docx_bytes)
                        return
                except Exception as e:
                    self.send_json_response({"error": str(e)})
                    return
            self.send_json_response({"error": "Invalid swarm session"})
            return

        # Swarm: Export Blueprint to Native PDF
        if parsed.path == "/api/swarm/export/pdf":
            sess_id = qs.get("id", [""])[0]
            if vwc and sess_id:
                try:
                    target_fp = os.path.join(SESSIONS_DIR, f"{sess_id}.json")
                    if not os.path.exists(target_fp):
                        target_fp = os.path.join(r"C:\Workspace\Config\SwarmSessions", f"{sess_id}.json")
                    title = f"Swarm_Blueprint_{sess_id}"
                    bp_text = ""
                    if os.path.exists(target_fp):
                        with open(target_fp, "r", encoding="utf-8") as f:
                            s_data = json.load(f)
                        title = s_data.get("goal", title)[:45]
                        bp_text = s_data.get("final_blueprint") or ""
                        if not bp_text and s_data.get("nodes"):
                            for n in s_data.get("nodes", []):
                                if n.get("id") in ("aggregator", "judge") or "Aggregator" in n.get("name", "") or "Bíró" in n.get("name", ""):
                                    bp_text = n.get("output", "")
                    pdf_path = vwc.export_blueprint_to_pdf(title=title, blueprint_text=bp_text, session_id=sess_id)
                    if os.path.exists(pdf_path):
                        fn = os.path.basename(pdf_path)
                        ascii_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', fn)
                        encoded_fn = urllib.parse.quote(fn)
                        with open(pdf_path, "rb") as f:
                            pdf_bytes = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/pdf")
                        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fn}"; filename*=UTF-8\'\'{encoded_fn}')
                        self.send_header("Content-Length", str(len(pdf_bytes)))
                        self.end_headers()
                        self.wfile.write(pdf_bytes)
                        return
                except Exception as e:
                    self.send_json_response({"error": str(e)})
                    return
            self.send_json_response({"error": "Invalid swarm session"})
            return


        # Console: Native Google Drive CLI List (folders + files combined into 'items')
        if parsed.path == "/api/console/gdrive/ls":
            folder_id = qs.get("folder_id", [""])[0] or None
            max_count = int(qs.get("max", ["120"])[0])
            if gdrive_cli:
                res = gdrive_cli.list_files(folder_id=folder_id, max_results=max_count)
                if res.get("success"):
                    res["items"] = list(res.get("folders", [])) + list(res.get("files", []))
            else:
                res = {"success": False, "error": "gdrive_cli unavailable", "items": []}
            self.send_json_response(res)
            return

        # Console: Native Google Drive CLI Recent
        if parsed.path == "/api/console/gdrive/recent":
            max_count = int(qs.get("limit", qs.get("max", ["40"]))[0])
            if gdrive_cli:
                res = gdrive_cli.list_recent_files(max_results=max_count)
                if res.get("success"):
                    res["items"] = res.get("results", [])
                    res["files"] = res.get("results", [])
            else:
                res = {"success": False, "error": "gdrive_cli unavailable", "items": [], "files": []}
            self.send_json_response(res)
            return

        # Console: Native Google Drive CLI Search
        if parsed.path == "/api/console/gdrive/search":
            query = qs.get("q", [""])[0]
            max_count = int(qs.get("max", ["50"])[0])
            if gdrive_cli:
                res = gdrive_cli.search_files(query=query, max_results=max_count)
                if res.get("success"):
                    res["items"] = res.get("results", [])
                    res["files"] = res.get("results", [])
            else:
                res = {"success": False, "error": "gdrive_cli unavailable", "items": [], "files": []}
            self.send_json_response(res)
            return

        # Console: Auto-Discover Google AI Studio Chats on Drive Root / Folders
        if parsed.path == "/api/console/aistudio/list":
            max_count = int(qs.get("max", ["120"])[0])
            res = gdrive_cli.list_ai_studio_chats(max_results=max_count) if gdrive_cli else {"success": False, "error": "gdrive_cli unavailable", "chats": []}
            self.send_json_response(res)
            return

        # Console: List Vertex AI Studio Saved Prompts
        if parsed.path == "/api/console/vertexstudio/list":
            proj_q = qs.get("project_id", [""])[0].strip() or None
            loc_q = qs.get("location", ["us-central1"])[0].strip() or "us-central1"
            sa_q = qs.get("service_account_path", [""])[0].strip() or None
            if vwc:
                try:
                    res = vwc.list_vertex_studio_prompts(project_id=proj_q, location=loc_q, service_account_path=sa_q)
                except Exception as e:
                    res = {"success": False, "error": str(e), "prompts": []}
            else:
                res = {"success": False, "error": "vwc unavailable", "prompts": []}
            self.send_json_response(res)
            return

        # GET /api/admin/credentials_config (API keys, GCP project, Service Account & physical paths)
        if parsed.path == "/api/admin/credentials_config":
            try:
                cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
                sa_default_path = os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")
                quota_path = os.path.join(CONFIG_DIR, "ai_studio_quota.json")
                cfg = {}
                if os.path.exists(cfg_path):
                    with open(cfg_path, "r", encoding="utf-8") as cf:
                        cfg = json.load(cf)
                active_sa_path = str(cfg.get("service_account_path") or sa_default_path).strip()
                sa_info = {"path": active_sa_path, "exists": os.path.exists(active_sa_path), "client_email": "", "project_id": "", "private_key_id": ""}
                if os.path.exists(active_sa_path):
                    try:
                        with open(active_sa_path, "r", encoding="utf-8") as sf:
                            sad = json.load(sf)
                        sa_info["client_email"] = sad.get("client_email", "")
                        sa_info["project_id"] = sad.get("project_id", "")
                        pkid = str(sad.get("private_key_id") or "")
                        sa_info["private_key_id"] = (pkid[:8] + "..." + pkid[-6:]) if len(pkid) > 14 else pkid
                    except Exception:
                        pass
                available_sa_files = []
                if os.path.exists(CONFIG_DIR):
                    for fn in sorted(os.listdir(CONFIG_DIR)):
                        if fn.lower().endswith(".json") and ("sa" in fn.lower() or "credential" in fn.lower() or "key" in fn.lower()):
                            available_sa_files.append(os.path.join(CONFIG_DIR, fn))
                res = {
                    "success": True,
                    "physical_files": {
                        "config_dir": CONFIG_DIR,
                        "gcp_config_json": cfg_path,
                        "gcp_config_exists": os.path.exists(cfg_path),
                        "service_account_json": active_sa_path,
                        "service_account_exists": os.path.exists(active_sa_path),
                        "aistudio_quota_json": quota_path,
                        "aistudio_quota_exists": os.path.exists(quota_path),
                    },
                    "config": {
                        "project_id": cfg.get("project_id", ""),
                        "location": cfg.get("location", "global"),
                        "auth_mode": cfg.get("auth_mode", "vertex"),
                        "gemini_api_key": cfg.get("gemini_api_key", ""),
                        "prefer_free_tier": bool(cfg.get("prefer_free_tier", False)),
                        "default_vertex_studio_project": cfg.get("default_vertex_studio_project", cfg.get("project_id", "your-gcp-project-id")),
                        "default_vertex_studio_location": cfg.get("default_vertex_studio_location", "us-central1"),
                        "service_account_path": active_sa_path,
                    },
                    "service_account_info": sa_info,
                    "available_sa_files": available_sa_files,
                    "env_overrides": {
                        "GEMINI_API_KEY_set": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),
                        "VERTEX_PROJECT_ID_set": bool(os.environ.get("VERTEX_PROJECT_ID") or os.environ.get("GCP_PROJECT_ID")),
                        "GOOGLE_APPLICATION_CREDENTIALS": os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
                    }
                }
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # Console: Antigravity Conversations List
        if parsed.path == "/api/console/antigravity/list":
            res = vwc.list_antigravity_conversations() if vwc else []
            self.send_json_response(res)
            return

        # Console: MCP Device Code Auth Status Polling
        if parsed.path == "/api/console/mcp_auth_status":
            state_data = {"status": "idle"}
            if os.path.exists(MCP_AUTH_STATE_FILE):
                try:
                    with open(MCP_AUTH_STATE_FILE, "r", encoding="utf-8") as sf:
                        state_data = json.load(sf)
                except Exception as se:
                    state_data = {"status": "error", "error": str(se)}
            self.send_json_response(state_data)
            return

        # Console: Local Tools Policy (excluded paths/globs)
        if parsed.path == "/api/local_tools/policy":
            try:
                import VertexLocalTools as vlocal
                self.send_json_response(vlocal.load_policy())
            except Exception as e:
                self.send_json_response({"error": str(e)}, status_code=500)
            return

        # Local Tools Bridge: Token fetch (localhost-only — never exposed to AI Studio or null origins)
        if parsed.path == "/api/local_tools/token":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            self._send_bridge_json({"ok": True, **vbridge.ensure_token()}, localhost_only=True)
            return

        # Local Tools Bridge: Info / health / policy summary (Bearer token required)
        if parsed.path == "/api/local_tools/bridge_info":
            if not self._require_bridge_auth():
                return
            self._send_bridge_json(vbridge.get_bridge_info())
            return

        # Local Tools Bridge: Server config (localhost or valid Bearer token)
        if parsed.path == "/api/local_tools/config":
            origin = (self.headers.get("Origin") or "").strip()
            if not vbridge:
                self._send_bridge_json({"ok": False, "error": "VertexLocalBridge not loaded."}, status_code=503)
                return
            if vbridge.is_localhost_origin(origin):
                self._send_bridge_json({"ok": True, **vbridge.load_config()}, localhost_only=True)
                return
            if not self._require_bridge_auth():
                return
            self._send_bridge_json({"ok": True, **vbridge.load_config()})
            return

        # Local Tools Bridge: Audit log (Bearer token required)
        if parsed.path == "/api/local_tools/audit":
            if not self._require_bridge_auth():
                return
            try:
                lim = int((qs.get("limit") or ["80"])[0])
            except Exception:
                lim = 80
            self._send_bridge_json({"ok": True, "entries": vbridge.read_audit(limit=lim)})
            return

        # OpenAI Compatible Endpoint: Models List (for Cline & OmniRoute)
        if parsed.path in ("/v1/models", "/api/v1/models"):
            if vproxy:
                try:
                    self.send_json_response(vproxy.get_models_list_response())
                except Exception as e:
                    self.send_json_response({
                        "error": {
                            "message": f"Model catalog lookup failed: {e}",
                            "type": "model_catalog_error"
                        }
                    }, status_code=502)
            else:
                self.send_json_response({"error": "vproxy unavailable"})
            return

        # Endpoint: Per-Model SDK Capabilities Matrix (Single Source of Truth)
        if parsed.path == "/api/models/capabilities":
            try:
                import VertexAiMcpBridge as bridge
                import VertexModelRegistry as registry
                engine = bridge.get_effective_engine()
                models_list = None
                if vproxy:
                    try:
                        models_list = vproxy.get_available_models()
                    except Exception:
                        models_list = None
                self.send_json_response(registry.get_model_capabilities_payload(models_list, engine=engine))
            except Exception as e:
                self.send_json_response({"error": str(e)}, status_code=500)
            return


        # Endpoint: State
        if parsed.path in ("/api/state", "/api/sessions"):
            sessions = get_all_sessions()
            billing_data = get_billing_data()
            direct_data = get_direct_activity_data()
            cache_info = vsc.get_context_cache_inspector_data() if vsc else {}

            top_session = sessions[0] if sessions else {}
            response_payload = {
                "server_boot_id": SERVER_BOOT_ID,
                "billing": billing_data,
                "sessions": sessions,
                "direct_activity": direct_data,
                "context_cache": cache_info,
                "active": top_session.get("active", False),
                "goal": top_session.get("goal", ""),
                "current_phase": top_session.get("current_phase", 1),
                "current_phase_name": top_session.get("current_phase_name", "Standby"),
                "nodes": top_session.get("nodes", []),
                "thoughts_log": top_session.get("thoughts_log", []),
                "telemetry": top_session.get("telemetry", []),
                "final_blueprint": top_session.get("final_blueprint", "")
            }
            self.send_json_response(response_payload)
            return

        # RAG: Status
        if parsed.path == "/api/rag/status":
            res = vrag.get_rag_status() if vrag else {"error": "VertexVectorRag unavailable", "indexed_files_count": 0, "total_chunks": 0, "files": []}
            self.send_json_response(res)
            return

        # Engine & Studio Free Tier Quota status
        if parsed.path == "/api/quota/studio":
            try:
                import VertexBillingTracker as tracker
                res = tracker.get_studio_quota_status()
            except Exception as e:
                res = {"error": str(e)}
            self.send_json_response(res)
            return

        if parsed.path == "/api/engine/status":
            try:
                import VertexAiMcpBridge as bridge
                import VertexBillingTracker as tracker
                res = {
                    "auth_mode": bridge.get_active_auth_mode(),
                    "active_engine": bridge.get_effective_engine(),
                    "has_gemini_key": bool(bridge.get_active_gemini_api_key()),
                    "studio_quota": tracker.get_studio_quota_status() if hasattr(tracker, "get_studio_quota_status") else {}
                }
            except Exception as e:
                res = {"error": str(e)}
            self.send_json_response(res)
            return

        # 512 KB Circular VS Code-style Cache Usage Log
        if parsed.path == "/api/cache_log":
            try:
                import VertexCacheLog as vcl
                proc_id = qs.get("process_id", [""])[0] or None
                sess_id = qs.get("session_id", [""])[0] or None
                limit = int(qs.get("limit", ["300"])[0] or 300)
                res = vcl.read_cache_log(process_id=proc_id or sess_id, limit=limit)
                if sess_id:
                    session_turns = []
                    sess_data = vwc.get_session(sess_id) if vwc else None
                    if sess_data and isinstance(sess_data.get("messages"), list):
                        turn_num = 0
                        last_user_preview = ""
                        for msg in sess_data["messages"]:
                            role = msg.get("role")
                            if role == "user":
                                turn_num += 1
                                last_user_preview = (msg.get("text") or "").strip().replace("\n", " ")[:90]
                            elif role in ("model", "assistant"):
                                tok = msg.get("tokens") or {}
                                p_tok = int(tok.get("prompt_tokens") or tok.get("prompt") or 0)
                                c_tok = int(tok.get("cached_tokens") or tok.get("cached") or 0)
                                out_tok = int(tok.get("candidate_tokens") or tok.get("candidate") or 0)
                                th_tok = int(tok.get("thoughts_tokens") or tok.get("thoughts") or 0)
                                cost_usd = float(msg.get("cost_usd") or tok.get("cost_usd") or 0.0)
                                hit_pct = round((c_tok / p_tok) * 100.0, 1) if p_tok > 0 else 0.0
                                session_turns.append({
                                    "turn": turn_num or len(session_turns) + 1,
                                    "timestamp": msg.get("timestamp") or "",
                                    "model": msg.get("model") or "",
                                    "execution_mode": msg.get("execution_mode") or "standard",
                                    "prompt_tokens": p_tok,
                                    "cached_tokens": c_tok,
                                    "cache_hit_pct": hit_pct,
                                    "completion_tokens": out_tok,
                                    "thoughts_tokens": th_tok,
                                    "cost_usd": cost_usd,
                                    "user_preview": last_user_preview,
                                })
                    res["session_id"] = sess_id
                    res["session_turns"] = session_turns
            except Exception as e:
                res = {"error": str(e), "entries": [], "summary": {}, "session_turns": []}
            self.send_json_response(res)
            return

        # Machine-wide + Custom MCP Server Discovery & Cached Tools (secrets ALWAYS masked)
        if parsed.path == "/api/mcp/servers":
            try:
                import McpClientManager as mcm
                servers = mcm.discover_mcp_servers(include_tools=True)
                res = {"success": True, "servers": servers}
            except Exception as e:
                res = {"success": False, "error": str(e), "servers": []}
            self.send_json_response(res)
            return

        if parsed.path == "/api/mcp/audit":
            if not self._require_bridge_auth():
                return
            try:
                import McpClientManager as mcm
                lim = int((qs.get("limit") or ["80"])[0])
                self._send_bridge_json({"ok": True, "entries": mcm.read_mcp_audit(limit=lim)})
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e), "entries": []}, status_code=500)
            return

        if parsed.path == "/api/gdocs/status":
            origin = (self.headers.get("Origin") or "").strip()
            is_local = bool(vbridge and vbridge.is_localhost_origin(origin))
            if not is_local and not self._require_bridge_auth():
                return
            try:
                import GDocsCliBridge as gdocs
                self._send_bridge_json(gdocs.get_status(), localhost_only=False)
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e)}, status_code=500)
            return

        if parsed.path == "/api/gdocs/audit":
            if not self._require_bridge_auth():
                return
            try:
                import GDocsCliBridge as gdocs
                lim = int((qs.get("limit") or ["80"])[0])
                self._send_bridge_json({"ok": True, "entries": gdocs.read_audit(limit=lim)})
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e), "entries": []}, status_code=500)
            return

        # Swarm Builder Templates
        if parsed.path == "/api/swarm/builder/templates":
            try:
                import VertexSwarmBuilder as vsb
                res = {"success": True, "templates": vsb.list_templates()}
            except Exception as e:
                res = {"success": False, "error": str(e), "templates": []}
            self.send_json_response(res)
            return

        # Skills Manager (Folder-backed Skills/ + shared Antigravity skills)
        if parsed.path == "/api/skills":
            try:
                import VertexSkillManager as vsm
                res = {"success": True, "skills": vsm.list_skills()}
            except Exception as e:
                res = {"success": False, "error": str(e), "skills": []}
            self.send_json_response(res)
            return

        # Rules Manager (Shared Antigravity rules + local Config/Rules/)
        if parsed.path == "/api/rules":
            try:
                import VertexSkillManager as vsm
                res = {"success": True, "rules": vsm.list_rules()}
            except Exception as e:
                res = {"success": False, "error": str(e), "rules": []}
            self.send_json_response(res)
            return

        # Selectable Microsoft Canvas Skills Catalog (Manual selection in Standard Chat)
        if parsed.path == "/api/specialized-skills":
            try:
                import VertexSessionCache as _vsc_skills
                res = {"success": True, "skills": _vsc_skills.list_specialized_skills_catalog()}
            except Exception as e:
                res = {"success": False, "error": str(e), "skills": []}
            self.send_json_response(res)
            return

        # Unified Modern Dashboard (served at /, /v2, /dashboard2)
        if parsed.path in ("/", "/index.html", "/v2", "/dashboard2"):
            v2_path = DASHBOARD_HTML_PATH
            if os.path.exists(v2_path):
                with open(v2_path, "r", encoding="utf-8") as vf:
                    v2_html = vf.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(v2_html.encode("utf-8"))
            else:
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"Dashboard template not found at {v2_path}".encode("utf-8"))
            return

        # Fallback: serve unified dashboard
        if os.path.exists(DASHBOARD_HTML_PATH):
            with open(DASHBOARD_HTML_PATH, "r", encoding="utf-8") as vf:
                v2_html = vf.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(v2_html.encode("utf-8"))
            return
        self.send_response(404)
        self.end_headers()

    def send_json_response(self, data: Any, status_code: int = 200):
        try:
            resp_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self._send_cors_headers()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
            self.end_headers()
            self.wfile.write(resp_bytes)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except Exception as e:
            sys.stderr.write(f"[send_json_response] Error: {e}\n")

    def do_POST(self):
        parsed = urlparse(self.path)
        content_len = int(self.headers.get("Content-Length", 0))
        if parsed.path.startswith("/api/local_tools/") and parsed.path != "/api/local_tools/policy":
            max_req = vbridge.MAX_REQUEST_BYTES if vbridge else (4 * 1024 * 1024)
            if content_len > max_req:
                self._send_bridge_json({"ok": False, "error": f"Payload too large ({content_len} > {max_req} bytes)."}, status_code=413)
                return
        try:
            post_body = self.rfile.read(content_len).decode("utf-8", errors="replace") if content_len > 0 else "{}"
        except Exception:
            post_body = "{}"
        try:
            payload = json.loads(post_body)
        except Exception:
            payload = {}

        # POST /api/console/session/new
        if parsed.path == "/api/console/session/new":
            if vwc:
                res = vwc.create_new_session(
                    session_id=payload.get("session_id"),
                    initial_model=payload.get("model", "gemini-4-neon"),
                    title=payload.get("title", "Új beszélgetés")
                )
            else:
                res = {"error": "vwc not available"}
            self.send_json_response(res)
            return

        # POST /api/console/session/delete
        if parsed.path == "/api/console/session/delete":
            sess_id = payload.get("id", "")
            if vwc and sess_id:
                res = vwc.delete_session(sess_id)
            else:
                res = {"error": "Invalid session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/sessions/clear_all
        if parsed.path == "/api/console/sessions/clear_all":
            if vwc:
                cnt = vwc.clear_all_sessions()
                res = {"success": True, "deleted_count": cnt, "message": f"Minden csevegés sikeresen törölve ({cnt} db). Antigravity és AI Studio élő fájlok garantáltan érintetlenek maradtak."}
            else:
                res = {"success": False, "error": "vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/message/stream (True browser SSE streaming for Standard Direct Chat)
        if parsed.path == "/api/console/message/stream":
            sess_id = payload.get("session_id", "")
            prompt = payload.get("prompt", "")
            model = payload.get("model", "gemini-4-neon")
            thinking = payload.get("thinking_level", "HIGH")
            attachments = payload.get("attachments", [])
            compare_model = payload.get("compare_model")
            compare_thinking = payload.get("compare_thinking_level", "HIGH")
            referenced_sessions = payload.get("referenced_sessions", [])
            web_search = payload.get("web_search", True)
            execution_mode = payload.get("execution_mode", "standard")
            enable_checkpoints = bool(payload.get("enable_checkpoints", False))
            use_rag = bool(payload.get("use_rag", False))
            circuit_breaker_usd = float(payload.get("circuit_breaker_usd", 0.0) or 0.0)
            auto_inject = bool(payload.get("auto_inject", False))
            include_history = bool(payload.get("include_history", True))
            include_system_prompt = bool(payload.get("include_system_prompt", True))
            included_message_ids = payload.get("included_message_ids")
            included_files = payload.get("included_files")

            if not (vwc and sess_id and (prompt or attachments or referenced_sessions)):
                self.send_json_response({"error": "Missing parameters or vwc not loaded"}, status_code=400)
                return

            import queue
            ev_q: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()

            def _emit(ev_obj: Dict[str, Any]) -> None:
                try:
                    ev_q.put(ev_obj)
                except Exception:
                    pass

            def _worker() -> None:
                try:
                    res = vwc.send_message(
                        session_id=sess_id,
                        prompt=prompt,
                        model=model,
                        thinking_level=thinking,
                        attachments=attachments,
                        compare_model=compare_model,
                        compare_thinking_level=compare_thinking,
                        referenced_sessions=referenced_sessions,
                        web_search=web_search,
                        execution_mode=execution_mode,
                        enable_checkpoints=enable_checkpoints,
                        use_rag=use_rag,
                        circuit_breaker_usd=circuit_breaker_usd,
                        auto_inject=auto_inject,
                        custom_swarm_config=payload.get("custom_swarm_config"),
                        sdk_options=payload.get("sdk_options"),
                        include_history=include_history,
                        include_system_prompt=include_system_prompt,
                        included_message_ids=included_message_ids,
                        included_files=included_files,
                        on_stream_event=_emit,
                    )
                    ev_q.put({"type": "done", "session": res})
                except Exception as exc:
                    ev_q.put({"type": "error", "error": str(exc)})
                finally:
                    ev_q.put(None)

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._send_cors_headers()
            self.end_headers()
            self.close_connection = True

            t = threading.Thread(target=_worker, daemon=True)
            t.start()

            try:
                while True:
                    try:
                        item = ev_q.get(timeout=15.0)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if item is None:
                        break
                    ev_type = item.get("type", "message")
                    payload_bytes = f"event: {ev_type}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(payload_bytes)
                    self.wfile.flush()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                try:
                    vwc.cancel_pending_interactions(sess_id)
                except Exception:
                    pass
            return

        # POST /api/console/interaction_reply (Resolve mid-turn interactive ask_question card)
        if parsed.path == "/api/console/interaction_reply":
            sess_id = payload.get("session_id", "")
            interaction_id = payload.get("interaction_id", "")
            selected_options = payload.get("selected_options") or []
            freeform_response = payload.get("freeform_response", "")
            skipped = bool(payload.get("skipped", False))
            if not (vwc and interaction_id):
                self.send_json_response({"error": "Missing interaction_id or vwc not loaded"}, status_code=400)
                return
            res = vwc.submit_interaction_reply(
                session_id=sess_id,
                interaction_id=interaction_id,
                selected_options=selected_options,
                freeform_response=freeform_response,
                skipped=skipped,
            )
            status_code = 200 if res.get("status") == "RESOLVED" else 404
            self.send_json_response(res, status_code=status_code)
            return

        # POST /api/console/message/send
        if parsed.path == "/api/console/message/send":
            sess_id = payload.get("session_id", "")
            prompt = payload.get("prompt", "")
            model = payload.get("model", "gemini-4-neon")
            thinking = payload.get("thinking_level", "HIGH")
            attachments = payload.get("attachments", [])
            compare_model = payload.get("compare_model")
            compare_thinking = payload.get("compare_thinking_level", "HIGH")
            referenced_sessions = payload.get("referenced_sessions", [])
            web_search = payload.get("web_search", True)
            execution_mode = payload.get("execution_mode", "standard")
            enable_checkpoints = bool(payload.get("enable_checkpoints", False))
            use_rag = bool(payload.get("use_rag", False))
            circuit_breaker_usd = float(payload.get("circuit_breaker_usd", 0.0) or 0.0)
            auto_inject = bool(payload.get("auto_inject", False))
            include_history = bool(payload.get("include_history", True))
            include_system_prompt = bool(payload.get("include_system_prompt", True))
            included_message_ids = payload.get("included_message_ids")
            included_files = payload.get("included_files")
            if vwc and sess_id and (prompt or attachments or referenced_sessions):
                res = vwc.send_message(
                    session_id=sess_id,
                    prompt=prompt,
                    model=model,
                    thinking_level=thinking,
                    attachments=attachments,
                    compare_model=compare_model,
                    compare_thinking_level=compare_thinking,
                    referenced_sessions=referenced_sessions,
                    web_search=web_search,
                    execution_mode=execution_mode,
                    enable_checkpoints=enable_checkpoints,
                    use_rag=use_rag,
                    circuit_breaker_usd=circuit_breaker_usd,
                    auto_inject=auto_inject,
                    custom_swarm_config=payload.get("custom_swarm_config"),
                    sdk_options=payload.get("sdk_options"),
                    include_history=include_history,
                    include_system_prompt=include_system_prompt,
                    included_message_ids=included_message_ids,
                    included_files=included_files,
                )
            else:
                res = {"error": "Missing parameters or vwc not loaded"}
            status = 409 if isinstance(res, dict) and res.get("already_running") else 200
            self.send_json_response(res, status_code=status)
            return

        # POST /api/local_tools/policy (Save excluded paths/globs)
        if parsed.path == "/api/local_tools/policy":
            try:
                import VertexLocalTools as vlocal
                patterns = payload.get("excluded_patterns") or []
                res = vlocal.save_policy(patterns)
                self.send_json_response({"status": "OK", **res})
            except Exception as e:
                self.send_json_response({"error": str(e)}, status_code=500)
            return

        # POST /api/local_tools/token/rotate (localhost-only)
        if parsed.path == "/api/local_tools/token/rotate":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            self._send_bridge_json({"ok": True, **vbridge.rotate_token()}, localhost_only=True)
            return

        # POST /api/local_tools/config (localhost-only — prevents remote origin lowering guardrails)
        if parsed.path == "/api/local_tools/config":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            try:
                saved = vbridge.save_config(payload if isinstance(payload, dict) else {})
                self._send_bridge_json({"ok": True, **saved}, localhost_only=True)
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e)}, status_code=500, localhost_only=True)
            return

        # POST /api/local_tools/exec (Authenticated local file & command execution bridge)
        if parsed.path == "/api/local_tools/exec":
            if not self._require_bridge_auth():
                return
            try:
                status_code, body = vbridge.execute_op(payload, process_runner=_run_process_tree)
                self._send_bridge_json(body, status_code=status_code)
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e)}, status_code=500)
            return

        # POST /api/swarm/resume (Infinite Pause Gate feloldása)
        if parsed.path == "/api/swarm/resume":
            sw_sid = payload.get("session_id", "")
            reply = payload.get("reply", "")
            extra_files = payload.get("extra_files", [])
            abort = bool(payload.get("abort", False))
            if vswarm and sw_sid:
                res = vswarm.resume_swarm_session(sw_sid, reply=reply, extra_files=extra_files, abort=abort)
            else:
                res = {"error": "Missing session_id or VertexSwarm unavailable"}
            self.send_json_response(res)
            return

        # POST /api/swarm/steer (Menet közbeni kiegészítés megszakítás nélkül)
        if parsed.path == "/api/swarm/steer":
            sw_sid = payload.get("session_id", "")
            text = payload.get("text", "")
            if vswarm and sw_sid and text:
                res = vswarm.append_swarm_steer(sw_sid, text)
            else:
                res = {"error": "Missing parameters or VertexSwarm unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/message/steer_append (Standard Direct Chat menet közbeni kiegészítés)
        if parsed.path == "/api/console/message/steer_append":
            sess_id = payload.get("session_id", "")
            text = payload.get("text", "")
            if vwc and sess_id and text:
                res = vwc.queue_direct_steer(sess_id, text)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/chat/meta-inspect (Live Thought Inspector & Meta-Copilot via Gemini 2.5 Flash)
        if parsed.path == "/api/chat/meta-inspect":
            sess_id = payload.get("session_id", "")
            question = payload.get("question", "")
            lang = payload.get("lang", "hu")
            if vwc and question:
                res = vwc.inspect_live_meta(session_id=sess_id, question=question, lang=lang)
            else:
                res = {"success": False, "error": "Missing question or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/admin/reload (Hot-reload protected against active tasks)
        if parsed.path == "/api/admin/reload":
            if self._reject_if_active_tasks("reload modules"):
                return
            reloaded = check_and_reload_modules(force=True)
            self.send_json_response({"success": True, "reloaded": reloaded, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            return

        # POST /api/admin/engine_mode (Switch AI Engine: 'studio', 'vertex', 'auto')
        if parsed.path == "/api/admin/engine_mode":
            mode = payload.get("mode", "")
            key = payload.get("gemini_api_key")
            try:
                import VertexAiMcpBridge as bridge
                if key is not None:
                    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
                    cfg = {}
                    if os.path.exists(cfg_path):
                        with open(cfg_path, "r", encoding="utf-8") as f:
                            cfg = json.load(f)
                    cfg["gemini_api_key"] = str(key).strip()
                    with open(cfg_path, "w", encoding="utf-8") as f:
                        json.dump(cfg, f, indent=2, ensure_ascii=False)
                if mode:
                    new_mode = bridge.set_active_auth_mode(mode)
                else:
                    cur = bridge.get_effective_engine()
                    next_mode = "studio" if cur == "vertex" else "vertex"
                    new_mode = bridge.set_active_auth_mode(next_mode)

                if vswarm and hasattr(vswarm, "_CLIENT_CACHE"):
                    with getattr(vswarm, "_CLIENT_LOCK", threading.Lock()):
                        vswarm._CLIENT_CACHE.clear()

                effective = bridge.get_effective_engine()
                res = {
                    "success": True,
                    "auth_mode": new_mode,
                    "active_engine": effective,
                    "has_gemini_key": bool(bridge.get_active_gemini_api_key()),
                    "message": f"Engine switched to {effective.upper()} ({new_mode} mode)"
                }
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/admin/credentials_config (Save gcp_config.json & optional Service Account JSON)
        if parsed.path == "/api/admin/credentials_config":
            try:
                import VertexAiMcpBridge as bridge
                cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
                cfg = {}
                if os.path.exists(cfg_path):
                    with open(cfg_path, "r", encoding="utf-8") as cf:
                        cfg = json.load(cf)

                for fld in ["project_id", "location", "auth_mode", "gemini_api_key", "default_vertex_studio_project", "default_vertex_studio_location", "service_account_path"]:
                    if fld in payload and payload[fld] is not None:
                        cfg[fld] = str(payload[fld]).strip()
                if "prefer_free_tier" in payload:
                    cfg["prefer_free_tier"] = bool(payload["prefer_free_tier"])

                sa_replaced = False
                sa_backup_path = ""
                new_sa_raw = str(payload.get("service_account_json") or "").strip()
                target_sa_path = str(cfg.get("service_account_path") or os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")).strip()
                if new_sa_raw:
                    sa_parsed = json.loads(new_sa_raw)
                    if not isinstance(sa_parsed, dict) or sa_parsed.get("type") != "service_account" or not sa_parsed.get("client_email") or not sa_parsed.get("private_key"):
                        raise ValueError("Invalid Service Account JSON (must contain type='service_account', client_email, private_key).")
                    if os.path.exists(target_sa_path):
                        sa_backup_path = f"{target_sa_path}.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                        import shutil as _sh
                        _sh.copy2(target_sa_path, sa_backup_path)
                    with open(target_sa_path, "w", encoding="utf-8") as sf:
                        json.dump(sa_parsed, sf, indent=2, ensure_ascii=False)
                    sa_replaced = True

                tmp_cfg = f"{cfg_path}.tmp"
                with open(tmp_cfg, "w", encoding="utf-8") as cf:
                    json.dump(cfg, cf, indent=2, ensure_ascii=False)
                os.replace(tmp_cfg, cfg_path)

                if cfg.get("auth_mode") in ("studio", "vertex", "auto"):
                    bridge.set_active_auth_mode(cfg["auth_mode"])
                if target_sa_path and os.path.exists(target_sa_path):
                    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = target_sa_path
                if vswarm and hasattr(vswarm, "_CLIENT_CACHE"):
                    with getattr(vswarm, "_CLIENT_LOCK", threading.Lock()):
                        vswarm._CLIENT_CACHE.clear()

                res = {
                    "success": True,
                    "gcp_config_path": cfg_path,
                    "service_account_path": target_sa_path,
                    "sa_replaced": sa_replaced,
                    "sa_backup_path": sa_backup_path,
                    "active_engine": bridge.get_effective_engine(),
                    "message": "Credentials and configuration saved and applied immediately."
                }
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/swarm/patch/toggle (Interaktív patch elfogadás/elutasítás a Swarm Studioban)
        if parsed.path == "/api/swarm/patch/toggle":
            sess_id = payload.get("session_id", "")
            patch_id = payload.get("patch_id", "")
            action = payload.get("action", "toggle")
            if vswarm and sess_id and patch_id:
                res = vswarm.toggle_patch(session_id=sess_id, patch_id=patch_id, action=action)
            else:
                res = {"success": False, "error": "Missing session_id or patch_id or vswarm unavailable"}
            self.send_json_response(res)
            return

        # POST /api/cache_log/clear
        if parsed.path == "/api/cache_log/clear":
            try:
                import VertexCacheLog as vcl
                res = vcl.clear_cache_log()
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/mcp/refresh
        if parsed.path == "/api/mcp/refresh":
            try:
                import McpClientManager as mcm
                server_id = payload.get("server_id")
                server_ids = payload.get("server_ids")
                if server_id:
                    probe = mcm.probe_server_tools(str(server_id))
                    res = {**probe, "servers": mcm.discover_mcp_servers(include_tools=True)}
                else:
                    res = {"success": True, **mcm.refresh_all_servers(server_ids=server_ids)}
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/mcp/servers (localhost-only CRUD create/update; DPAPI stores secrets)
        if parsed.path == "/api/mcp/servers":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            try:
                import McpClientManager as mcm
                res = mcm.save_custom_server(payload if isinstance(payload, dict) else {})
                status = 200 if res.get("success") else 400
                self._send_bridge_json({**res, "servers": mcm.discover_mcp_servers(include_tools=True)}, status_code=status, localhost_only=True)
            except Exception as e:
                self._send_bridge_json({"success": False, "error": str(e)}, status_code=500, localhost_only=True)
            return

        # POST /api/mcp/servers/delete (localhost-only)
        if parsed.path == "/api/mcp/servers/delete":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            try:
                import McpClientManager as mcm
                sid = str(payload.get("server_id") or payload.get("id") or "").strip()
                res = mcm.delete_custom_server(sid)
                status = 200 if res.get("success") else 400
                self._send_bridge_json({**res, "servers": mcm.discover_mcp_servers(include_tools=True)}, status_code=status, localhost_only=True)
            except Exception as e:
                self._send_bridge_json({"success": False, "error": str(e)}, status_code=500, localhost_only=True)
            return

        # POST /api/mcp/import (localhost-only JSON snippet import)
        if parsed.path == "/api/mcp/import":
            if not self._require_bridge_auth(localhost_only_for_token=True):
                return
            try:
                import McpClientManager as mcm
                res = mcm.import_mcp_servers_json(payload if isinstance(payload, dict) else {})
                self._send_bridge_json(res, status_code=(200 if res.get("success") else 400), localhost_only=True)
            except Exception as e:
                self._send_bridge_json({"success": False, "error": str(e)}, status_code=500, localhost_only=True)
            return

        # POST /api/mcp/test (localhost OR valid Bearer)
        if parsed.path == "/api/mcp/test":
            origin = (self.headers.get("Origin") or "").strip()
            is_local = bool(vbridge and vbridge.is_localhost_origin(origin))
            if not is_local and not self._require_bridge_auth():
                return
            try:
                import McpClientManager as mcm
                sid = str(payload.get("server_id") or payload.get("id") or "").strip()
                if not sid:
                    self._send_bridge_json({"success": False, "error": "server_id is required."}, status_code=400)
                    return
                res = mcm.probe_server_tools(sid, timeout_sec=float(payload.get("timeout_sec") or 15.0))
                self._send_bridge_json({**res, "servers": mcm.discover_mcp_servers(include_tools=True)}, status_code=(200 if res.get("success") else 502))
            except Exception as e:
                self._send_bridge_json({"success": False, "error": str(e)}, status_code=500)
            return

        # POST /api/mcp/call (Bearer + Origin Guard + Permission gating + Audit)
        if parsed.path == "/api/mcp/call":
            if not self._require_bridge_auth():
                return
            try:
                import McpClientManager as mcm
                status_code, body = mcm.execute_mcp_call_guarded(payload if isinstance(payload, dict) else {})
                self._send_bridge_json(body, status_code=status_code)
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e)}, status_code=500)
            return

        # POST /api/gdocs/exec (Bearer + Origin Guard + Permission gating + Collaborative Review check)
        if parsed.path == "/api/gdocs/exec":
            if not self._require_bridge_auth():
                return
            try:
                import GDocsCliBridge as gdocs
                status_code, body = gdocs.execute_gdocs_op(payload if isinstance(payload, dict) else {})
                self._send_bridge_json(body, status_code=status_code)
            except Exception as e:
                self._send_bridge_json({"ok": False, "error": str(e)}, status_code=500)
            return

        # POST /api/swarm/builder/templates
        if parsed.path == "/api/swarm/builder/templates":
            try:
                import VertexSwarmBuilder as vsb
                res = vsb.save_template(payload)
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/swarm/builder/templates/delete
        if parsed.path == "/api/swarm/builder/templates/delete":
            try:
                import VertexSwarmBuilder as vsb
                res = vsb.delete_template(str(payload.get("id") or ""))
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/swarm/builder/estimate
        if parsed.path == "/api/swarm/builder/estimate":
            try:
                import VertexSwarmBuilder as vsb
                res = {"success": True, **vsb.estimate_custom_swarm_cache(payload)}
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/skills/save
        if parsed.path == "/api/skills/save":
            try:
                import VertexSkillManager as vsm
                res = vsm.save_skill(payload)
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/skills/delete
        if parsed.path == "/api/skills/delete":
            try:
                import VertexSkillManager as vsm
                res = vsm.delete_skill(str(payload.get("id") or ""))
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/rules/save
        if parsed.path == "/api/rules/save":
            try:
                import VertexSkillManager as vsm
                res = vsm.save_rule(payload)
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/rules/delete
        if parsed.path == "/api/rules/delete":
            try:
                import VertexSkillManager as vsm
                res = vsm.delete_rule(str(payload.get("id") or ""))
            except Exception as e:
                res = {"success": False, "error": str(e)}
            self.send_json_response(res)
            return

        # POST /api/decisions/evaluate (Gemini Decisions API - gemini-decision-1)
        if parsed.path == "/api/decisions/evaluate":
            try:
                import VertexAiMcpBridge as bridge
                res_str = bridge.tool_gemini_decide(payload)
                self.send_json_response(json.loads(res_str))
            except Exception as e:
                self.send_json_response({"status": "ERROR", "error": str(e)}, status_code=400 if isinstance(e, ValueError) else 500)
            return

        # POST /api/agents/run (Google GenAI Managed Agents: Deep Research / Antigravity)
        if parsed.path == "/api/agents/run":
            try:
                import VertexAiMcpBridge as bridge
                res_str = bridge.tool_managed_agent(payload)
                self.send_json_response(json.loads(res_str))
            except Exception as e:
                self.send_json_response({"status": "ERROR", "error": str(e)}, status_code=400 if isinstance(e, ValueError) else 500)
            return

        # POST /api/swarm/builder/run
        if parsed.path == "/api/swarm/builder/run":
            try:
                import uuid
                import VertexSwarmBuilder as vsb
                wf_norm = vsb._normalize_workflow(payload)
                if not wf_norm["stages"]:
                    self.send_json_response({"success": False, "error": "Add at least one stage and one agent node."}, status_code=400)
                    return
                if not wf_norm["user_goal"]:
                    self.send_json_response({"success": False, "error": "Please enter a goal or prompt for the Swarm."}, status_code=400)
                    return
                sw_sid = f"custom_swarm_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"

                def _run_custom():
                    try:
                        vsb.orchestrate_custom_swarm(payload, session_id=sw_sid)
                    except Exception as run_e:
                        sys.stderr.write(f"[CustomSwarm] Error in {sw_sid}: {run_e}\n")

                threading.Thread(target=_run_custom, daemon=True).start()
                self.send_json_response({
                    "success": True,
                    "session_id": sw_sid,
                    "message": f"Custom Swarm launched ({sw_sid})"
                })
            except Exception as e:
                self.send_json_response({"success": False, "error": str(e)}, status_code=500)
            return

        # POST /api/console/mcp_auth_start (1-Kattintásos Microsoft MCP Device Code Hitelesítés)
        if parsed.path == "/api/console/mcp_auth_start":
            import subprocess
            validator_py = r"C:\Workspace\scripts\validate_canvas_mcp.py"
            if not os.path.exists(validator_py):
                self.send_json_response({"success": False, "error": f"Hiányzó validátor: {validator_py}"})
                return
            try:
                os.makedirs(os.path.dirname(MCP_AUTH_STATE_FILE), exist_ok=True)
                with open(MCP_AUTH_STATE_FILE, "w", encoding="utf-8") as sf:
                    json.dump({"status": "starting", "updated_at": time.time()}, sf)

                creation_flags = 0
                if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                    creation_flags |= subprocess.CREATE_NO_WINDOW
                subprocess.Popen(
                    [sys.executable, validator_py, "--auth-login", "--auth-state", MCP_AUTH_STATE_FILE],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation_flags
                )
                # Várjunk max 10 másodpercet a user_code vagy authenticated státusz megjelenésére
                state_data = {"status": "starting"}
                t0 = time.time()
                while time.time() - t0 < 10.0:
                    if os.path.exists(MCP_AUTH_STATE_FILE):
                        try:
                            with open(MCP_AUTH_STATE_FILE, "r", encoding="utf-8") as sf:
                                state_data = json.load(sf)
                            if state_data.get("status") in ("waiting_user", "authenticated", "error"):
                                break
                        except Exception:
                            pass
                    time.sleep(0.35)
                self.send_json_response({"success": True, **state_data})
            except Exception as ae:
                self.send_json_response({"success": False, "status": "error", "error": str(ae)})
            return

        # POST /api/console/deploy_artifact (1-Kattintásos mentés a Workspace-be és Test-CanvasFullFlight futtatás)
        if parsed.path == "/api/console/deploy_artifact":
            sess_id = payload.get("session_id", "")
            code_text = payload.get("code", "")
            raw_filename = (payload.get("filename", "") or "").strip()
            target_dir = (payload.get("target_dir", "") or "").strip()
            run_verify = bool(payload.get("run_verify", True))
            run_fx_json = bool(payload.get("run_fx_json", False))
            fx_json_verify2x = bool(payload.get("fx_json_verify2x", True))
            fx_json_optimize = bool(payload.get("fx_json_optimize", True))
            fx_json_fullflight = bool(payload.get("fx_json_fullflight", True))
            create_backup = bool(payload.get("create_backup", False))
            run_mcp_cloud = bool(payload.get("run_mcp_cloud", False))
            mcp_pack_msapp = bool(payload.get("mcp_pack_msapp", False))
            mcp_target_override = (payload.get("mcp_target", "") or "").strip()

            filename = os.path.basename(raw_filename)
            if not filename:
                m_fn = re.search(r'(?:file|path|fájl|spec):\s*([a-zA-Z0-9_\-\.]+\.(?:pa\.yaml|yaml|yml|ps1|json|py|md|txt|sql|html|css|js|ts))', code_text, re.IGNORECASE)
                if m_fn:
                    filename = os.path.basename(m_fn.group(1))
                elif code_text.lstrip().startswith(("{", "[")):
                    filename = f"spec_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
                elif "New-PaCtrl" in code_text or "Save-FxFile" in code_text or "Set-StrictMode" in code_text:
                    filename = "Build-GeneratedArtifact.ps1"
                elif "Screens:" in code_text or "ComponentDefinitions:" in code_text or "conRoot" in code_text:
                    filename = "scrGenerated.pa.yaml"
                else:
                    filename = "Update-ScrHCRUVisualAudit-v4.ps1"

            if not target_dir:
                lower_fn_init = filename.lower()
                if lower_fn_init.endswith(".json"):
                    target_dir = r"C:\Workspace\scripts\json"
                elif lower_fn_init.endswith((".pa.yaml", ".yaml", ".yml")):
                    src_candidate = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\src\Src"
                    target_dir = src_candidate if os.path.exists(src_candidate) else r"C:\Workspace\scripts"
                else:
                    default_dirs = [
                        r"C:\Workspace\scripts",
                        r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\src\Src",
                        r"C:\Workspace\Src",
                        os.path.join(PACKAGE_ROOT, "scratch")
                    ]
                    for d in default_dirs:
                        if os.path.exists(d):
                            target_dir = d
                            break
                    else:
                        target_dir = r"C:\Workspace\scripts"

            full_path = os.path.abspath(os.path.join(target_dir, filename))
            if not _is_allowed_deploy_path(full_path):
                self.send_json_response({
                    "success": False,
                    "error": f"Deploy target path is outside allowed workspace directories or blocked by security policy: {full_path}"
                }, status_code=403)
                return
            backup_path = None
            deploy_ok = False
            deploy_err = None

            try:
                os.makedirs(target_dir, exist_ok=True)
                if os.path.exists(full_path) and create_backup:
                    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
                    if os.path.basename(target_dir).lower() in ("src", "source"):
                        bkp_dir = os.path.join(os.path.dirname(target_dir), "Backups")
                        os.makedirs(bkp_dir, exist_ok=True)
                        backup_path = os.path.join(bkp_dir, f"{filename}.{ts}.bak")
                    else:
                        backup_path = f"{full_path}.{ts}.bak"
                    try:
                        import shutil
                        shutil.copyfile(full_path, backup_path)
                    except Exception as be:
                        sys.stderr.write(f"[Deploy] Backup failed: {be}\n")

                if os.path.exists(full_path):
                    try:
                        import stat
                        os.chmod(full_path, stat.S_IWRITE | stat.S_IREAD)
                    except Exception:
                        pass

                enc = "utf-8-sig" if filename.lower().endswith(".ps1") else "utf-8"
                with open(full_path, "w", encoding=enc, newline="\r\n") as f_out:
                    f_out.write(code_text)
                deploy_ok = True
            except Exception as we:
                deploy_ok = False
                deploy_err = str(we)

            verify_res = {"ran": False, "passed": True, "output": "Nincs futtatandó ellenőrzés."}
            if deploy_ok and run_verify:
                verify_script = r"C:\Workspace\scripts\Test-CanvasFullFlight.ps1"
                lower_fn = filename.lower()
                if lower_fn.endswith(".ps1"):
                    # 1) Mindig ellenőrizzük az újonnan mentett .ps1 saját PowerShell szintaxisát
                    ps_ast_cmd = (
                        f"$errs = $null; $null = [System.Management.Automation.Language.Parser]::ParseFile('{full_path.replace(chr(39), chr(39)*2)}', [ref]$null, [ref]$errs); "
                        f"if ($errs -and $errs.Count -gt 0) {{ $errs | ForEach-Object {{ Write-Output $_.ToString() }}; exit 1 }} else {{ Write-Output 'PS_SYNTAX_OK' }}"
                    )
                    ast_rc, ast_out, ast_err, ast_to = _run_process_tree(
                        ["powershell", "-NoProfile", "-Command", ps_ast_cmd], timeout_sec=15
                    )
                    ast_msg = (ast_out + ("\n" + ast_err if ast_err else "")).strip()
                    if ast_to or ast_rc != 0 or "PS_SYNTAX_OK" not in ast_out:
                        verify_res = {
                            "ran": True,
                            "passed": False,
                            "exit_code": ast_rc,
                            "output": f"[Mentett PS1 Szintaxis HIBA]\n{ast_msg}"
                        }
                    elif os.path.exists(verify_script):
                        rc, v_out, v_err, v_to = _run_process_tree(
                            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", verify_script],
                            timeout_sec=75
                        )
                        combined_v = (f"[Mentett PS1 AST Szintaxis: OK]\n" + v_out + ("\n" + v_err if v_err else "")).strip()
                        if v_to:
                            combined_v += "\n\n[IDŐTÚLLÉPÉS] A Test-CanvasFullFlight.ps1 túllépte a 75 másodperces limitet és le lett állítva."
                        verify_res = {
                            "ran": True,
                            "passed": (not v_to) and rc == 0,
                            "timed_out": v_to,
                            "exit_code": rc,
                            "output": combined_v
                        }
                    else:
                        verify_res = {
                            "ran": True,
                            "passed": True,
                            "exit_code": 0,
                            "output": "PowerShell AST szintaxis ellenőrzés SIKERES (PS_SYNTAX_OK)."
                        }
                elif lower_fn.endswith((".yaml", ".pa.yaml")):
                    try:
                        ind_errs = []
                        with open(full_path, "r", encoding="utf-8") as f_c:
                            for ln_idx, ln in enumerate(f_c, 1):
                                if "\t" in ln:
                                    ind_errs.append(f"Sor {ln_idx}: Tabulátor (\\t) karakter tilos YAML-ben!")
                                if ln.startswith("    ") and not ln.startswith("      "):
                                    ind_errs.append(f"Sor {ln_idx}: 4-szóközös behúzás detektálva (kötelező 2 vagy 6) -> {ln[:40].strip()}")
                        if ind_errs:
                            verify_res = {"ran": True, "passed": False, "exit_code": 1, "output": "\n".join(ind_errs[:10])}
                        else:
                            verify_res = {"ran": True, "passed": True, "exit_code": 0, "output": "YAML Indentáció Pre-Flight ellenőrzés SIKERES (2/6 szabály & tabmentesség OK)."}
                    except Exception as ye:
                        verify_res = {"ran": True, "passed": False, "exit_code": 1, "output": f"YAML vizsgálat hiba: {ye}"}
                elif lower_fn.endswith(".py"):
                    rc, p_out, p_err, p_to = _run_process_tree([sys.executable, "-m", "py_compile", full_path], timeout_sec=15)
                    verify_res = {
                        "ran": True,
                        "passed": (not p_to) and rc == 0,
                        "exit_code": rc,
                        "output": ("Python py_compile SIKERES." if rc == 0 and not p_to else (p_err or p_out or "py_compile hiba").strip())
                    }
                elif lower_fn.endswith(".json"):
                    try:
                        with open(full_path, "r", encoding="utf-8") as jf:
                            json.load(jf)
                        verify_res = {"ran": True, "passed": True, "exit_code": 0, "output": "JSON szintaxis érvényes."}
                    except Exception as je:
                        verify_res = {"ran": True, "passed": False, "exit_code": 1, "output": f"Hibás JSON: {je}"}

            fx_json_res = {"ran": False, "passed": True, "output": "Not run."}
            if deploy_ok and run_fx_json:
                fx_json_script = r"C:\Workspace\scripts\Invoke-FxJson.ps1"
                if not os.path.exists(fx_json_script):
                    fx_json_res = {
                        "ran": True,
                        "passed": False,
                        "exit_code": 1,
                        "spec_path": full_path,
                        "flags": {
                            "Verify2x": fx_json_verify2x,
                            "Optimize": fx_json_optimize,
                            "FullFlight": fx_json_fullflight,
                        },
                        "output": f"Missing Invoke-FxJson script: {fx_json_script}"
                    }
                else:
                    fx_cmd = [
                        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", fx_json_script,
                        "-SpecPath", full_path
                    ]
                    if fx_json_verify2x:
                        fx_cmd.append("-Verify2x")
                    if fx_json_optimize:
                        fx_cmd.append("-Optimize")
                    if fx_json_fullflight:
                        fx_cmd.append("-FullFlight")
                    try:
                        fj_rc, fj_out, fj_err, fj_to = _run_process_tree(fx_cmd, timeout_sec=120)
                        combined_fj = (fj_out + ("\n" + fj_err if fj_err else "")).strip()
                        if fj_to:
                            combined_fj += "\n\n[TIMEOUT] Invoke-FxJson.ps1 exceeded the 120-second limit and was terminated."
                        fx_json_res = {
                            "ran": True,
                            "passed": (not fj_to) and fj_rc == 0,
                            "timed_out": fj_to,
                            "exit_code": fj_rc,
                            "spec_path": full_path,
                            "flags": {
                                "Verify2x": fx_json_verify2x,
                                "Optimize": fx_json_optimize,
                                "FullFlight": fx_json_fullflight,
                            },
                            "output": combined_fj
                        }
                    except Exception as fje:
                        fx_json_res = {
                            "ran": True,
                            "passed": False,
                            "exit_code": 1,
                            "spec_path": full_path,
                            "output": f"Invoke-FxJson.ps1 execution error: {fje}"
                        }

            mcp_res = {"ran": False, "passed": True, "output": "Nincs futtatva.", "report_md_path": None, "report_json_path": None, "diag": None}
            if deploy_ok and run_mcp_cloud:
                mcp_script = r"C:\Workspace\scripts\Test-CanvasMcpCloudValidation.ps1"
                default_msapp = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\Vállalatirányítás.msapp"

                mcp_target = mcp_target_override
                if not mcp_target:
                    if filename.lower().endswith((".pa.yaml", ".yaml", ".msapp")):
                        mcp_target = full_path
                    else:
                        mcp_target = default_msapp
                if not os.path.exists(mcp_target):
                    mcp_target = default_msapp

                report_md = r"C:\Workspace\scripts\Logs\CanvasMcpValidationReport.md"
                report_json = r"C:\Workspace\scripts\Logs\CanvasMcpValidationReport.json"

                cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", mcp_script, "-Target", mcp_target, "-ReportPath", report_md]
                if mcp_pack_msapp:
                    cmd.append("-PackMsapp")

                try:
                    m_rc, m_out, m_err, m_to = _run_process_tree(cmd, timeout_sec=90)
                    diag_data = None
                    if os.path.exists(report_json):
                        try:
                            with open(report_json, "r", encoding="utf-8") as jf:
                                diag_data = json.load(jf)
                        except Exception as je:
                            sys.stderr.write(f"[Deploy MCP] Error reading json report: {je}\n")

                    combined_m = (m_out + ("\n" + m_err if m_err else "")).strip()
                    if m_to:
                        combined_m += "\n\n[IDŐTÚLLÉPÉS] Az MCP felhős validáció túllépte a 90 másodperces limitet, a teljes folyamatfa le lett állítva."

                    auth_req = bool((diag_data and diag_data.get("auth_required")) or m_rc == 2)
                    mcp_res = {
                        "ran": True,
                        "passed": (not m_to) and m_rc == 0,
                        "timed_out": m_to,
                        "auth_required": auth_req,
                        "verification_url": diag_data.get("verification_url") if diag_data else None,
                        "user_code": diag_data.get("user_code") if diag_data else None,
                        "exit_code": m_rc,
                        "target": mcp_target,
                        "pack_msapp": mcp_pack_msapp,
                        "output": combined_m,
                        "report_md_path": report_md if os.path.exists(report_md) else None,
                        "report_json_path": report_json if os.path.exists(report_json) else None,
                        "diag": diag_data
                    }
                except Exception as me:
                    mcp_res = {"ran": True, "passed": False, "output": f"MCP Felhős validáció futtatási hiba: {me}"}

            res = {
                "success": deploy_ok,
                "error": deploy_err,
                "deployed_path": full_path,
                "backup_path": backup_path,
                "filename": filename,
                "size_bytes": len(code_text.encode('utf-8')) if deploy_ok else 0,
                "verify": verify_res,
                "fx_json": fx_json_res,
                "mcp_cloud": mcp_res
            }
            self.send_json_response(res)
            return

        # POST /api/admin/restart (Önleállító / újraindító végpont Scheduled Task supervisorhoz + UI gombhoz)
        if parsed.path == "/api/admin/restart":
            check_active = bool((payload or {}).get("check_active", False))
            force = bool((payload or {}).get("force", False))
            if check_active and not force:
                active_swarms = get_active_swarms()
                direct_data = get_direct_activity_data() or {}
                active_calls_map = direct_data.get("active_calls") if isinstance(direct_data.get("active_calls"), dict) else {}
                active_direct_count = len(active_calls_map) if active_calls_map else (1 if direct_data.get("active_call") else 0)
                if active_swarms or active_direct_count > 0:
                    self.send_json_response({
                        "status": "BLOCKED_ACTIVE_TASKS",
                        "blocked": True,
                        "active_swarms": len(active_swarms),
                        "active_swarm_details": active_swarms,
                        "active_direct": active_direct_count,
                        "server_boot_id": SERVER_BOOT_ID,
                    })
                    return

            self.send_json_response({
                "status": "RESTARTING",
                "blocked": False,
                "previous_boot_id": SERVER_BOOT_ID,
                "message": "Server exiting for Task Scheduler restart."
            })
            def _die():
                time.sleep(0.35)
                os._exit(0)
            threading.Thread(target=_die, daemon=True).start()
            return

        # POST /api/console/knowledge/pin (1-kattintásos rögzítés a Session Tudástárba)
        if parsed.path == "/api/console/knowledge/pin":
            sess_id = payload.get("session_id", "")
            topic = payload.get("topic", "Rögzített Megállapítás")
            content = payload.get("content", "")
            source_url = payload.get("source_url", "")
            if vwc and sess_id and content:
                res = vwc.pin_to_knowledge(sess_id, topic, content, source_url)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/rag/index (Workspace szabvány fájlok vektoros indexelése)
        if parsed.path == "/api/rag/index":
            file_path = payload.get("file_path")
            if vrag:
                try:
                    if file_path:
                        rec = vrag.ensure_file_indexed(file_path)
                        res = {"status": "OK", "name": rec.get("name"), "chunks": len(rec.get("chunks", [])), "summary": vrag.get_rag_status()}
                    else:
                        res = vrag.index_standard_knowledge_files()
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "VertexVectorRag unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/ast_check (On-demand determinisztikus PS/YAML AST ellenőrző)
        if parsed.path == "/api/console/ast_check":
            text = payload.get("text", "")
            if vswarm:
                res = vswarm.run_deterministic_ast_gate(text)
            else:
                res = {"error": "VertexSwarm unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/save_artifact (Direct local save with allowlist + PS1 UTF-8 BOM/CRLF enforcement)
        if parsed.path == "/api/console/save_artifact":
            if not self._cors_origin():
                self.send_json_response({"success": False, "error": "Origin not permitted."}, status_code=403)
                return
            raw_path = (payload.get("path", "") or "").strip()
            code_text = payload.get("code", "")
            create_backup = bool(payload.get("create_backup", False))
            if not isinstance(code_text, str):
                code_text = str(code_text or "")
            if not raw_path or not os.path.isabs(raw_path):
                self.send_json_response({
                    "success": False,
                    "error": f"Destination path must be an absolute path: {raw_path}"
                }, status_code=400)
                return
            full_path = os.path.abspath(raw_path)
            if not _is_allowed_deploy_path(full_path):
                self.send_json_response({
                    "success": False,
                    "error": f"Save path is outside allowed workspace directories or blocked by security policy: {full_path}"
                }, status_code=403)
                return
            low_path = full_path.lower()
            is_ps = low_path.endswith((".ps1", ".psm1", ".psd1"))
            is_pa_yaml = low_path.endswith((".pa.yaml", ".yaml", ".yml"))
            if is_ps:
                enc = "utf-8-sig"
                line_end = "CRLF"
                out_text = code_text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
            elif is_pa_yaml:
                enc = "utf-8"
                line_end = "CRLF"
                out_text = code_text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
            else:
                enc = "utf-8"
                line_end = "LF"
                out_text = code_text.replace("\r\n", "\n").replace("\r", "\n")

            backup_path = None
            try:
                parent_dir = os.path.dirname(full_path)
                if parent_dir:
                    os.makedirs(parent_dir, exist_ok=True)
                if os.path.exists(full_path) and create_backup:
                    import shutil
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    backup_path = f"{full_path}.{ts}.bak"
                    shutil.copyfile(full_path, backup_path)
                if os.path.exists(full_path):
                    try:
                        import stat
                        os.chmod(full_path, stat.S_IWRITE | stat.S_IREAD)
                    except Exception:
                        pass
                with open(full_path, "w", encoding=enc, newline="") as f_out:
                    f_out.write(out_text)
                raw_bytes = os.path.getsize(full_path)
                self.send_json_response({
                    "success": True,
                    "path": full_path,
                    "bytes": raw_bytes,
                    "encoding": "UTF-8-BOM" if enc == "utf-8-sig" else "UTF-8",
                    "has_bom": enc == "utf-8-sig",
                    "line_endings": line_end,
                    "backup_path": backup_path,
                })
            except Exception as se:
                self.send_json_response({"success": False, "error": str(se)}, status_code=500)
            return

        # POST /api/console/bridge_ping (Lightweight health check for AI Studio userscript)
        if parsed.path == "/api/console/bridge_ping":
            default_src = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\src\Src"
            repair_ok = os.path.exists(r"C:\Workspace\scripts\Repair-Syntax.ps1")
            deep_ok = os.path.exists(r"C:\Workspace\scripts\Invoke-FxJson.ps1") and os.path.exists(r"C:\Workspace\scripts\Test-CanvasFullFlight.ps1")
            pa_ok = bool(pa_idx)
            self.send_json_response({
                "success": True,
                "status": "ok",
                "ast_available": bool(vswarm),
                "repair_syntax_available": repair_ok,
                "fxjson_deep_check_available": deep_ok,
                "learn_mcp_available": True,
                "pa_index_available": pa_ok,
                "pa_index_db_path": pa_idx.DEFAULT_DB_PATH if pa_ok else r"C:\Workspace\Cache\pa_idx.db",
                "default_pa_src_dir": default_src,
                "vertex_ai_cost": 0,
                "allowed_roots": [r"C:\Workspace", r"G:\My Drive\workspace", PACKAGE_ROOT],
            })
            return

        # POST /api/pa_index/{status,query,batch,rebuild} (Local SQLite + FTS5 Power Apps Code-Graph Bridge, 0 Vertex AI cost)
        if parsed.path in ("/api/pa_index/status", "/api/pa_index/query", "/api/pa_index/batch", "/api/pa_index/rebuild"):
            if not isinstance(payload, dict):
                self.send_json_response({"success": False, "ok": False, "error": "Request body must be a JSON object."}, status_code=400)
                return
            if not pa_idx:
                self.send_json_response({"success": False, "ok": False, "error": "pa_index_core module unavailable."}, status_code=503)
                return

            raw_src = payload.get("src_dir")
            raw_db = payload.get("db_path")
            try:
                if raw_src is not None and str(raw_src).strip() != "":
                    eff_src = pa_idx.validate_allowed_path(str(raw_src), allowed_roots=pa_idx.ALLOWED_ROOTS)
                else:
                    eff_src = pa_idx.validate_allowed_path(pa_idx.DEFAULT_SRC_DIR, allowed_roots=pa_idx.ALLOWED_ROOTS)
                eff_db = None
                if raw_db is not None and str(raw_db).strip() != "":
                    eff_db = pa_idx.validate_allowed_db_path(str(raw_db))
            except PermissionError as pe:
                self.send_json_response({
                    "success": False,
                    "ok": False,
                    "code": 403,
                    "error": str(pe),
                    "vertex_ai_cost": 0,
                }, status_code=403)
                return

            if not os.path.isdir(eff_src):
                self.send_json_response({
                    "success": False,
                    "ok": False,
                    "code": 400,
                    "error": f"Source directory does not exist: {eff_src}",
                    "vertex_ai_cost": 0,
                }, status_code=400)
                return

            try:
                eng = pa_idx.get_engine(
                    src_dir=eff_src,
                    db_path=eff_db,
                    allowed_roots=pa_idx.ALLOWED_ROOTS,
                    enforce_allowed_roots=True,
                )
                if parsed.path == "/api/pa_index/status":
                    res = eng.get_status()
                    self.send_json_response({"success": bool(res.get("ok")), "vertex_ai_cost": 0, **res}, status_code=200)
                    return

                if parsed.path == "/api/pa_index/rebuild":
                    full_flag = bool(payload.get("full", True))
                    rb = eng.rebuild(full=full_flag)
                    if rb.get("ok"):
                        st = eng.get_status()
                        out = {**st, "mode": rb.get("mode"), "build_ms": rb.get("build_ms", rb.get("fresh_ms", 0)), "reindexed_files": rb.get("reindexed_files", [])}
                    else:
                        out = rb
                    self.send_json_response({"success": bool(out.get("ok")), "vertex_ai_cost": 0, **out}, status_code=200)
                    return

                if parsed.path == "/api/pa_index/query":
                    res = eng.execute_query(payload)
                    self.send_json_response({"success": bool(res.get("ok")), "vertex_ai_cost": 0, **res}, status_code=200)
                    return

                if parsed.path == "/api/pa_index/batch":
                    queries = payload.get("queries")
                    if not isinstance(queries, list):
                        self.send_json_response({
                            "success": False,
                            "ok": False,
                            "error": "'queries' must be a JSON array.",
                            "results": [],
                            "vertex_ai_cost": 0,
                        }, status_code=400)
                        return
                    res = eng.run_batch(queries)
                    self.send_json_response({"success": bool(res.get("ok")), "vertex_ai_cost": 0, **res}, status_code=200)
                    return
            except PermissionError as pe:
                self.send_json_response({"success": False, "ok": False, "code": 403, "error": str(pe), "vertex_ai_cost": 0}, status_code=403)
                return
            except Exception as e:
                self.send_json_response({"success": False, "ok": False, "error": f"{type(e).__name__}: {e}", "vertex_ai_cost": 0}, status_code=400)
                return

        # POST /api/console/repair_syntax (Deterministic Repair-Syntax.ps1 wrapper, zero AI cost)
        if parsed.path == "/api/console/repair_syntax":
            code = payload.get("code", "")
            file_path = payload.get("file_path")
            doc_type = payload.get("type", "Auto")
            src_dir = payload.get("src_dir")
            dry_run = bool(payload.get("dry_run", True))
            try:
                import MicrosoftBestPracticeAuditor as ms_auditor
                if not code and file_path and os.path.exists(file_path):
                    with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                        code = f.read()
                if not code:
                    self.send_json_response({"success": False, "error": "No code or valid file_path provided."}, status_code=400)
                    return
                res = ms_auditor.run_repair_syntax_check(
                    code_text=code,
                    file_path=file_path,
                    doc_type=doc_type,
                    src_dir=src_dir,
                    dry_run=dry_run,
                )
                self.send_json_response({"success": True, **res})
            except Exception as e:
                self.send_json_response({"success": False, "error": str(e)}, status_code=500)
            return

        # POST /api/console/fxjson_deep_check (Isolated local sandbox Invoke-FxJson + FullFlight -SkipPack; zero cloud MCP / zero Vertex AI)
        if parsed.path == "/api/console/fxjson_deep_check":
            code = payload.get("code", "")
            file_path = payload.get("file_path")
            src_dir = payload.get("src_dir")
            verify_2x = bool(payload.get("verify_2x", True))
            try:
                import MicrosoftBestPracticeAuditor as ms_auditor
                if not code and file_path and os.path.exists(file_path):
                    with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                        code = f.read()
                if not code:
                    self.send_json_response({"success": False, "error": "No FXJSON code or valid file_path provided."}, status_code=400)
                    return
                res = ms_auditor.run_fxjson_sandbox_deep_check(
                    spec_text=code,
                    src_dir=src_dir,
                    verify_2x=verify_2x,
                )
                self.send_json_response(res)
            except Exception as e:
                self.send_json_response({"success": False, "error": str(e)}, status_code=500)
            return

        # POST /api/audit/microsoft_best_practices (Audits PowerShell/YAML/FXJSON using Repair-Syntax + static rules + free Learn MCP)
        if parsed.path == "/api/audit/microsoft_best_practices":
            code = payload.get("code", "")
            file_path = payload.get("file_path")
            language = payload.get("language")
            src_dir = payload.get("src_dir")
            enrich = bool(payload.get("enrich_with_learn_mcp", True))
            include_repair = bool(payload.get("include_repair_syntax", True))

            try:
                import MicrosoftBestPracticeAuditor as ms_auditor
                auditor = ms_auditor.get_auditor()

                if not code and file_path and os.path.exists(file_path):
                    with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                        code = f.read()

                if not code:
                    self.send_json_response({"success": False, "error": "No code or valid file_path provided."})
                    return

                res = auditor.audit_code(
                    code_text=code,
                    file_path=file_path,
                    language=language,
                    enrich_with_mcp=enrich,
                    src_dir=src_dir,
                    include_repair_syntax=include_repair,
                )
                res["markdown_report"] = auditor.generate_markdown_report(res)
                self.send_json_response({"success": True, **res})
            except Exception as e:
                self.send_json_response({"success": False, "error": str(e)})
            return

        # POST /api/learn/search (Direct query to official Microsoft Learn MCP server)
        if parsed.path == "/api/learn/search":
            query = payload.get("query", "").strip()
            action = payload.get("action", "search").lower().strip()
            language = payload.get("language")
            budget = int(payload.get("token_budget", 2000) or 2000)

            try:
                import MicrosoftLearnMcpClient as ms_learn
                client = ms_learn.get_learn_client()
                if action == "code" or language:
                    res = client.search_code_samples(query, language=language, token_budget=budget)
                elif action == "fetch" or "url" in payload:
                    url = payload.get("url", query)
                    markdown_doc = client.fetch_doc(url)
                    self.send_json_response({"success": True, "action": "fetch", "url": url, "markdown": markdown_doc})
                    return
                else:
                    res = client.search_docs(query, token_budget=budget)

                self.send_json_response({"success": True, "action": action, "query": query, "data": res.get("parsed") or res.get("raw_text")})
            except Exception as e:
                self.send_json_response({"success": False, "error": str(e)})
            return

        # POST /api/console/message/edit
        if parsed.path == "/api/console/message/edit":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            new_text = payload.get("new_text", "")
            save_only = bool(payload.get("save_only", False))
            model = payload.get("model")
            thinking = payload.get("thinking_level")
            attachments = payload.get("attachments")
            execution_mode = payload.get("execution_mode")
            if vwc and sess_id and msg_id:
                if save_only:
                    res = vwc.save_message_edit_only(
                        sess_id,
                        msg_id,
                        new_text,
                        attachments=attachments,
                    )
                else:
                    res = vwc.edit_message(
                        sess_id,
                        msg_id,
                        new_text,
                        model=model,
                        thinking_level=thinking,
                        attachments=attachments,
                        execution_mode=execution_mode,
                        custom_swarm_config=payload.get("custom_swarm_config"),
                        sdk_options=payload.get("sdk_options"),
                    )
            else:
                res = {"error": "Missing parameters"}
            status = 409 if isinstance(res, dict) and res.get("already_running") else 200
            self.send_json_response(res, status_code=status)
            return

        # POST /api/console/message/save_draft
        if parsed.path == "/api/console/message/save_draft":
            sess_id = payload.get("session_id", "")
            prompt_text = payload.get("prompt", "")
            attachments = payload.get("attachments") or []
            referenced_sessions = payload.get("referenced_sessions") or []
            if vwc and sess_id:
                res = vwc.save_user_message_draft(
                    sess_id,
                    prompt_text,
                    attachments=attachments,
                    referenced_sessions=referenced_sessions,
                )
            else:
                res = {"error": "Missing parameters"}
            self.send_json_response(res)
            return

        # POST /api/console/diagnostics/dismiss
        if parsed.path == "/api/console/diagnostics/dismiss":
            sess_id = payload.get("session_id", "")
            diag_id = payload.get("diagnostic_id")
            if vwc and sess_id:
                res = vwc.dismiss_session_diagnostic(sess_id, diag_id)
            else:
                res = {"error": "Missing parameters"}
            self.send_json_response(res)
            return

        # POST /api/console/message/delete
        if parsed.path == "/api/console/message/delete":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            if vwc and sess_id and msg_id:
                res = vwc.delete_message(sess_id, msg_id)
            else:
                res = {"error": "Missing parameters"}
            self.send_json_response(res)
            return

        # POST /api/console/session/abort
        if parsed.path == "/api/console/session/abort":
            sess_id = payload.get("session_id", "")
            if vwc and sess_id:
                res = vwc.abort_session_run(sess_id)
            else:
                res = {"error": "Missing session_id"}
            self.send_json_response(res)
            return

        # POST /api/console/message/regenerate
        if parsed.path == "/api/console/message/regenerate":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            new_model = payload.get("model")
            new_thinking = payload.get("thinking_level")
            execution_mode = payload.get("execution_mode")
            if vwc and sess_id and msg_id:
                res = vwc.regenerate_message(
                    sess_id,
                    msg_id,
                    model=new_model,
                    thinking_level=new_thinking,
                    execution_mode=execution_mode,
                    custom_swarm_config=payload.get("custom_swarm_config"),
                    sdk_options=payload.get("sdk_options"),
                )
            else:
                res = {"error": "Missing parameters"}
            status = 409 if isinstance(res, dict) and res.get("already_running") else 200
            self.send_json_response(res, status_code=status)
            return

        # POST /api/console/message/save_draft
        if parsed.path == "/api/console/message/save_draft":
            sess_id = payload.get("session_id", "")
            prompt_text = payload.get("prompt", "")
            attachments = payload.get("attachments") or []
            referenced_sessions = payload.get("referenced_sessions") or []
            if vwc and sess_id:
                res = vwc.save_user_message_draft(
                    sess_id,
                    prompt_text,
                    attachments=attachments,
                    referenced_sessions=referenced_sessions,
                )
            else:
                res = {"error": "Missing parameters"}
            self.send_json_response(res)
            return

        # POST /api/console/diagnostics/dismiss
        if parsed.path == "/api/console/diagnostics/dismiss":
            sess_id = payload.get("session_id", "")
            diag_id = payload.get("diagnostic_id")
            if vwc and sess_id:
                res = vwc.dismiss_session_diagnostic(sess_id, diag_id)
            else:
                res = {"error": "Missing parameters"}
            self.send_json_response(res)
            return

        # POST /api/console/aistudio/import (helyi útvonal, feltöltött fájltartalom vagy Drive file_id alapján)
        if parsed.path == "/api/console/aistudio/import":
            fp = payload.get("file_path", "")
            file_content = payload.get("file_content")
            raw_filename = payload.get("filename", "")
            gdrive_id = payload.get("gdrive_file_id", "")
            gdrive_name = payload.get("gdrive_name", "")
            use_sys = bool(payload.get("use_system_prompt", False))
            max_turns = payload.get("max_turns")
            if max_turns is not None:
                try:
                    max_turns = int(max_turns)
                    if max_turns <= 0:
                        max_turns = None
                except Exception:
                    max_turns = None
            auto_compact = bool(payload.get("auto_compact", False))
            if vwc and not fp and not gdrive_id and file_content is not None:
                try:
                    safe_fn = re.sub(r'[\\/:*?"<>|]+', '_', os.path.basename(str(raw_filename or "uploaded_chat.md"))).strip() or "uploaded_chat.md"
                    cache_dir = os.path.join(vwc.CONFIG_DIR, "AiStudioCache")
                    os.makedirs(cache_dir, exist_ok=True)
                    fp = os.path.join(cache_dir, safe_fn)
                    with open(fp, "w", encoding="utf-8") as f:
                        f.write(str(file_content))
                except Exception as e:
                    self.send_json_response({"error": f"Failed to save uploaded chat file: {e}"}, 500)
                    return
            if vwc and (fp or gdrive_id):
                try:
                    res = vwc.import_ai_studio_chat(
                        file_path=fp or None,
                        gdrive_file_id=gdrive_id or None,
                        gdrive_name=gdrive_name or None,
                        use_system_prompt=use_sys,
                        max_turns=max_turns,
                        auto_compact=auto_compact
                    )
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "Missing file_path/gdrive_file_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/aistudio/sync (Változások visszamentése a felhős Drive AI Studio fájlba)
        if parsed.path == "/api/console/aistudio/sync":
            sess_id = payload.get("session_id", "")
            update_sys = bool(payload.get("update_system_prompt", False))
            if vwc and sess_id:
                try:
                    res = vwc.sync_session_to_ai_studio(sess_id, update_system_prompt=update_sys)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/aistudio/publish (Upload a local chat to Google AI Studio)
        if parsed.path == "/api/console/aistudio/publish":
            sess_id = payload.get("session_id", "")
            title = payload.get("title", "") or None
            if vwc and sess_id:
                try:
                    res = vwc.publish_session_to_ai_studio(sess_id, title_override=title)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/vertexstudio/import (Google Cloud Vertex AI Studio Saved Prompt importálása)
        if parsed.path == "/api/console/vertexstudio/import":
            url_or_id = payload.get("url_or_id", "")
            project_id = payload.get("project_id", "") or None
            location = payload.get("location", "us-central1") or "us-central1"
            sa_path = payload.get("service_account_path", "") or None
            use_sys = bool(payload.get("use_system_prompt", True))
            max_turns_raw = payload.get("max_turns", None)
            max_turns = int(max_turns_raw) if (max_turns_raw is not None and str(max_turns_raw).isdigit() and int(max_turns_raw) > 0) else None
            auto_compact = bool(payload.get("auto_compact", False))
            if vwc and url_or_id:
                try:
                    sess = vwc.import_vertex_studio_chat(
                        url_or_id=url_or_id,
                        project_id=project_id,
                        location=location,
                        service_account_path=sa_path,
                        use_system_prompt=use_sys,
                        max_turns=max_turns,
                        auto_compact=auto_compact
                    )
                    res = {"success": True, "session": sess}
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing url_or_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/vertexstudio/sync (Változások visszaszinkronizálása Vertex AI Studio Saved Promptba)
        if parsed.path == "/api/console/vertexstudio/sync":
            sess_id = payload.get("session_id", "")
            update_sys = bool(payload.get("update_system_prompt", True))
            if vwc and sess_id:
                try:
                    res = vwc.sync_session_to_vertex_studio(sess_id, update_system_prompt=update_sys)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/vertexstudio/publish (Bármely helyi chat feltöltése / felülírása Vertex AI Studio Library-ban)
        if parsed.path == "/api/console/vertexstudio/publish":
            sess_id = payload.get("session_id", "")
            title_override = payload.get("title", "") or None
            location = payload.get("location", "us-central1") or "us-central1"
            force_new = bool(payload.get("force_new", False))
            if vwc and sess_id:
                try:
                    res = vwc.publish_session_to_vertex_studio(
                        sess_id,
                        title_override=title_override,
                        location=location,
                        force_new=force_new,
                    )
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/rename
        if parsed.path == "/api/console/session/rename":
            sess_id = payload.get("session_id", "")
            new_title = payload.get("title", "")
            if vwc and sess_id and new_title:
                res = vwc.rename_session(sess_id, new_title)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/generate_title
        if parsed.path == "/api/console/session/generate_title":
            sess_id = payload.get("session_id", "") or payload.get("id", "")
            prompt_hint = payload.get("prompt")
            if vwc and sess_id:
                try:
                    res = vwc.generate_session_title(sess_id, prompt_hint)
                except Exception as e:
                    res = {"error": f"Hiba a címgenerálás során: {str(e)}"}
            else:
                res = {"error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/system_prompt
        if parsed.path == "/api/console/session/system_prompt":
            sess_id = payload.get("session_id", "")
            sys_prompt = payload.get("system_prompt")
            if vwc and sess_id:
                res = vwc.set_session_system_prompt(sess_id, sys_prompt)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/branch
        if parsed.path == "/api/console/session/branch":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            title = payload.get("title")
            if vwc and sess_id and msg_id:
                res = vwc.branch_session(sess_id, msg_id, title)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/context_prune
        if parsed.path == "/api/console/session/context_prune":
            sess_id = payload.get("session_id", "")
            action = payload.get("action", "")
            if vwc and sess_id and action:
                try:
                    res = vwc.prune_session_context(sess_id, action, payload)
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "Missing session_id/action or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/compact (Gemini-alapú intelligens kontextus tömörítés)
        if parsed.path == "/api/console/session/compact":
            sess_id = payload.get("session_id", "")
            model = payload.get("model") or None
            preserve_n = payload.get("preserve_last_n", 2)
            compact_mode = payload.get("compact_mode", "keep_last")
            compact_first_n = payload.get("compact_first_n")
            preserve_attachments = bool(payload.get("preserve_attachments", True))
            dedup_attachments = bool(payload.get("dedup_attachments", True))
            preserve_user_messages = bool(payload.get("preserve_user_messages", True))
            preserve_artifacts = bool(payload.get("preserve_artifacts", True))
            try:
                preserve_n = int(preserve_n)
            except Exception:
                preserve_n = 2
            if vwc and sess_id:
                try:
                    res = vwc.compact_session_with_gemini(
                        session_id=sess_id,
                        model=model,
                        preserve_last_n=preserve_n,
                        compact_mode=compact_mode,
                        compact_first_n=compact_first_n,
                        preserve_attachments=preserve_attachments,
                        dedup_attachments=dedup_attachments,
                        preserve_user_messages=preserve_user_messages,
                        preserve_artifacts=preserve_artifacts
                    )
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/restore_compact (Restore session from PreCompact backup)
        if parsed.path == "/api/console/session/restore_compact":
            sess_id = payload.get("session_id", "")
            if vwc and sess_id:
                try:
                    res = vwc.restore_session_precompact(session_id=sess_id)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/message/compact (Single-message Gemini compression)
        if parsed.path == "/api/console/message/compact":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            model = payload.get("model") or None
            preserve_attachments = bool(payload.get("preserve_attachments", True))
            preserve_artifacts = bool(payload.get("preserve_artifacts", True))
            if vwc and sess_id and msg_id:
                try:
                    res = vwc.compact_single_message_with_gemini(
                        session_id=sess_id,
                        message_id=msg_id,
                        model=model,
                        preserve_attachments=preserve_attachments,
                        preserve_artifacts=preserve_artifacts
                    )
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id, message_id, or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/message/restore_compact (Restore single compacted message)
        if parsed.path == "/api/console/message/restore_compact":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            if vwc and sess_id and msg_id:
                try:
                    res = vwc.restore_single_message_precompact(session_id=sess_id, message_id=msg_id)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Missing session_id, message_id, or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/autoinject (Auto-injektálás kapcsoló mentése & token-újraszámítás)
        if parsed.path == "/api/console/session/autoinject":
            sess_id = payload.get("session_id", "")
            ai_val = bool(payload.get("auto_inject", False))
            if vwc and sess_id:
                try:
                    res = vwc.set_session_autoinject(sess_id, ai_val)
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "Missing session_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/message/compare_regenerate
        if parsed.path == "/api/console/message/compare_regenerate":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            cmp_model = payload.get("compare_model", "gemini-4-carbon")
            cmp_thinking = payload.get("compare_thinking_level", "HIGH")
            exec_mode = payload.get("execution_mode")
            custom_swarm_cfg = payload.get("custom_swarm_config")
            async_sw = bool(payload.get("async_swarm", True))
            if vwc and sess_id and msg_id and (cmp_model or exec_mode):
                try:
                    res = vwc.compare_regenerate_message(
                        sess_id,
                        msg_id,
                        cmp_model,
                        cmp_thinking,
                        execution_mode=exec_mode,
                        custom_swarm_config=custom_swarm_cfg,
                        async_swarm=async_sw,
                        sdk_options=payload.get("sdk_options"),
                    )
                except Exception as exc:
                    self.send_json_response({"error": f"Comparison error: {exc}"}, status_code=500)
                    return
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            status = 409 if isinstance(res, dict) and res.get("already_running") else (400 if isinstance(res, dict) and res.get("error") else 200)
            self.send_json_response(res, status_code=status)
            return

        # POST /api/console/message/bookmark (Könyvjelző ki/be kapcsolása)
        if parsed.path == "/api/console/message/bookmark":
            sess_id = payload.get("session_id", "")
            msg_id = payload.get("message_id", "")
            is_bm = payload.get("bookmarked")
            if vwc and sess_id and msg_id:
                res = vwc.toggle_bookmark(sess_id, msg_id, is_bm)
            else:
                res = {"error": "Missing parameters or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/antigravity/import
        if parsed.path == "/api/console/antigravity/import":
            conv_id = payload.get("conv_id", "")
            max_turns = payload.get("max_turns")
            if vwc and conv_id:
                try:
                    res = vwc.import_antigravity_conversation(conv_id, max_turns=max_turns)
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "Missing conv_id or vwc unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/session/reload (Importált chat frissítése/újratöltése a forrásból)
        if parsed.path == "/api/console/session/reload":
            sess_id = payload.get("session_id", "")
            if vwc and sess_id:
                try:
                    res = vwc.reload_imported_session(sess_id)
                except Exception as e:
                    res = {"success": False, "error": str(e)}
            else:
                res = {"success": False, "error": "Hiányzó session_id vagy a vwc modul nem elérhető."}
            self.send_json_response(res)
            return

        # POST /api/console/upload (Fájl feltöltés a felületről)
        if parsed.path == "/api/console/upload":
            import base64
            import uuid
            fn = payload.get("filename", f"upload_{int(time.time())}.txt")
            safe_fn = re.sub(r'[\\/:*?"<>|]+', '_', os.path.basename(str(fn))).strip() or f"upload_{int(time.time())}.bin"
            mime_type = str(payload.get("mime_type") or "").lower().strip()
            ext_from_mime = {
                "image/png": ".png",
                "image/jpeg": ".jpg",
                "image/jpg": ".jpg",
                "image/webp": ".webp",
                "image/gif": ".gif",
                "image/bmp": ".bmp",
            }
            if "." not in safe_fn and mime_type in ext_from_mime:
                safe_fn += ext_from_mime[mime_type]

            att_dir = os.path.join(CONFIG_DIR, "Attachments")
            os.makedirs(att_dir, exist_ok=True)
            out_fp = os.path.join(att_dir, safe_fn)
            if payload.get("unique") and os.path.exists(out_fp):
                stem, ext = os.path.splitext(safe_fn)
                safe_fn = f"{stem}_{int(time.time())}_{uuid.uuid4().hex[:4]}{ext}"
                out_fp = os.path.join(att_dir, safe_fn)

            if "data_base64" in payload:
                try:
                    raw_b64 = str(payload["data_base64"] or "")
                    if "," in raw_b64 and raw_b64.lstrip().startswith("data:"):
                        raw_b64 = raw_b64.split(",", 1)[1]
                    raw_bytes = base64.b64decode(raw_b64)
                    with open(out_fp, "wb") as f:
                        f.write(raw_bytes)
                except Exception as e:
                    self.send_json_response({"error": f"Upload decode error: {e}"}, 400)
                    return
            elif "text" in payload:
                with open(out_fp, "w", encoding="utf-8") as f:
                    f.write(payload["text"])
            else:
                self.send_json_response({"error": "No data_base64 or text provided"}, 400)
                return

            sz_kb = max(1, round(os.path.getsize(out_fp) / 1024, 1)) if os.path.exists(out_fp) else 0
            tok_info = vwc._estimate_file_content_tokens(out_fp) if (vwc and hasattr(vwc, "_estimate_file_content_tokens")) else {}
            self.send_json_response({
                "status": "OK",
                "path": out_fp,
                "name": safe_fn,
                "size_kb": sz_kb,
                "mime_type": mime_type or ext_from_mime.get(os.path.splitext(safe_fn)[1].lower(), ""),
                "approx_tokens": tok_info.get("approx_tokens", 0),
                "chars": tok_info.get("chars", 0),
                "is_image": tok_info.get("is_image", False),
                "skipped_too_large": tok_info.get("skipped_too_large", False),
            })
            return

        # POST /api/console/gdrive/download (Google Drive CLI letöltés & export)
        if parsed.path == "/api/console/gdrive/download":
            fid = payload.get("file_id", "")
            fn = payload.get("name", "document")
            mtype = payload.get("mime_type", "")
            if gdrive_cli and fid:
                res = gdrive_cli.download_or_export(fid, fn, mtype)
                if isinstance(res, dict) and res.get("path") and vwc and hasattr(vwc, "_estimate_file_content_tokens"):
                    tok_info = vwc._estimate_file_content_tokens(res["path"])
                    res.update({
                        "approx_tokens": tok_info.get("approx_tokens", 0),
                        "chars": tok_info.get("chars", 0),
                        "is_image": tok_info.get("is_image", False),
                        "skipped_too_large": tok_info.get("skipped_too_large", False),
                    })
            else:
                res = {"success": False, "error": "Missing file_id or gdrive_cli unavailable"}
            self.send_json_response(res)
            return

        # POST /api/console/estimate_tokens (Valós idejű bemeneti tokenbecslés az alsó sávhoz)
        if parsed.path == "/api/console/estimate_tokens":
            if vwc and hasattr(vwc, "estimate_console_input_tokens"):
                try:
                    res = vwc.estimate_console_input_tokens(payload)
                except Exception as e:
                    res = {"error": str(e)}
            else:
                res = {"error": "vwc unavailable"}
            self.send_json_response(res)
            return

        # OpenAI Compatible Endpoint: Chat Completions (for Cline & OmniRoute)
        if parsed.path in ("/v1/chat/completions", "/api/v1/chat/completions"):
            if vproxy:
                vproxy.handle_chat_completion(payload, self)
            else:
                self.send_json_response({"error": "vproxy unavailable"})
            return

        self.send_json_response({"error": "Unknown POST route", "path": parsed.path})


    def log_message(self, format, *args):
        pass

class ReusableThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

def start_server():
    cleanup_zombie_sessions()
    while True:
        try:
            with ReusableThreadingServer(("127.0.0.1", PORT), SwarmHandler) as httpd:
                print(f"[CommandCenter] Multi-threaded server listening on http://127.0.0.1:{PORT}")
                sys.stdout.flush()
                httpd.serve_forever()
        except KeyboardInterrupt:
            print("[CommandCenter] Server stopped by user.")
            break
        except Exception as e:
            sys.stderr.write(f"[CommandCenter] Server error: {e}. Restarting listener in 2s...\n")
            sys.stderr.flush()
            time.sleep(2)

if __name__ == "__main__":
    start_server()
