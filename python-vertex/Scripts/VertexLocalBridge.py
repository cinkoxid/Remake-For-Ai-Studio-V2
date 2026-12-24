# -*- coding: utf-8 -*-
"""
VertexLocalBridge.py
Authenticated local file & command bridge for AI Studio Remake Userscript
and PythonVertex dashboard.

Reuses VertexLocalTools.py for filesystem inspection and guarded editing,
adding:
  - CSPRNG Bearer token authentication (constant-time compare)
  - Strict Origin enforcement (rejects Origin: null and unknown hosts)
  - Canonical path + realpath root boundary & permanent secret self-protection
  - Dry-run unified diff preview & guarded backup revert for edit_file_block
  - Command allowlist/denylist + shell-metacharacter inspection + safe execution
  - Server-side permission preset ceiling (off/readonly/review/allowlist/turbo)
  - Thread-safe rolling JSONL audit logging
"""
from __future__ import annotations

import difflib
import fnmatch
import hmac
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import VertexLocalTools as vlocal

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SCRIPT_DIR)
CONFIG_DIR = os.path.join(BASE_DIR, "Config")
TOKEN_PATH = os.path.join(CONFIG_DIR, "local_bridge_token.json")
CONFIG_PATH = os.path.join(CONFIG_DIR, "local_bridge_config.json")
AUDIT_PATH = os.path.join(CONFIG_DIR, "local_tools_audit.jsonl")
BACKUP_DIR = os.path.join(CONFIG_DIR, "EditBackups")

AUDIT_MAX_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_REQUEST_BYTES = 4 * 1024 * 1024  # 4 MB

PRESET_ORDER: Dict[str, int] = {
    "off": 0,
    "readonly": 1,
    "review": 2,
    "allowlist": 3,
    "turbo": 4,
}

OP_CATEGORY: Dict[str, str] = {
    "list_directory": "read",
    "inspect_file_outline": "read",
    "search_in_file": "read",
    "read_file_lines": "read",
    "edit_file_block": "edit",
    "revert_edit": "edit",
    "write_drive_file": "edit",
    "run_cmd": "cmd",
}

GOOGLE_STUB_EXTS: Tuple[str, ...] = (".gdoc", ".gsheet", ".gslides", ".gdraw", ".gmap")

DEFAULT_ALLOWED_ROOTS: List[str] = [
    r"C:\Workspace",
    r"G:\My Drive\workspace",
    r"G:\My Drive\AI",
    BASE_DIR,
]

# Permanently blocked even when respect_exclusions=False (bridge self-protection)
HARD_PROTECTED_SUBSTRINGS: Tuple[str, ...] = (
    "local_bridge_token.json",
    "gcp_vertex_sa.json",
    "connect-pharmapnp",
)

EXTRA_EXCLUDED_PATTERNS: List[str] = [
    "*.pfx",
    "*.p12",
    "*.kdbx",
    "*local_bridge_token*",
    "*connect-pharmapnp*",
    "*local_tools_audit.jsonl*",
]

DEFAULT_CMD_ALLOWLIST: List[str] = [
    "node --check",
    "python -m py_compile",
    "python.exe -m py_compile",
    "git status",
    "git diff",
    "git log",
    "git show",
    "Invoke-FxJson.ps1",
    "Test-CanvasFullFlight.ps1",
    "Repair-Syntax.ps1",
    "query_js_index.py",
    "export_pa_repomap.py",
    "pa_index_core.py",
]

DEFAULT_CMD_DENYLIST_REGEX: List[str] = [
    r"\bformat(?:\.com)?\s+[a-z]:",
    r"\bdiskpart\b",
    r"\bbcdedit\b",
    r"\breg\s+delete\b",
    r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(?:\s|$)",
    r"\bcipher\s+/w\b",
    r"\bvssadmin\s+delete\b",
    r"\bshutdown\b",
    r"\bRemove-Item\b.*-Recurse\b.*\b[a-z]:\\(?:\s|$)",
    r"\bStop-Process\b.*python",
]

DEFAULT_CONFIG: Dict[str, Any] = {
    "max_preset": "turbo",
    "trusted_folders_only": True,
    "allowed_roots": list(DEFAULT_ALLOWED_ROOTS),
    "local_drive_root": r"G:\My Drive",
    "drive_writeback_primary": "cloud_drive_id",
    "respect_exclusions": True,
    "cmd_allowlist": list(DEFAULT_CMD_ALLOWLIST),
    "cmd_denylist_regex": list(DEFAULT_CMD_DENYLIST_REGEX),
    "default_timeout_sec": 30,
    "max_timeout_sec": 120,
    "max_output_bytes": 65536,
}

# Shell chaining / redirection / command substitution metacharacters
_SHELL_METACHAR_RE = re.compile(r"(?:&&|\|\||[;|><`\r\n]|\$\(|(?<!\\)&)")
_SENSITIVE_CMD_RE = re.compile(
    r"(?:local_bridge_token|gcp_vertex_sa|connect-pharmapnp|\.env\b|\.pfx\b|\.pem\b|\.key\b|id_rsa)",
    re.IGNORECASE,
)

_LOCK = threading.RLock()
_AUDIT_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Origin helpers (stricter than dashboard CORS: rejects Origin: null)
# ---------------------------------------------------------------------------

def is_localhost_origin(origin: Optional[str]) -> bool:
    o = (origin or "").strip().lower()
    if not o:
        return True
    return (
        o.startswith("http://127.0.0.1")
        or o.startswith("http://localhost")
        or o.startswith("https://127.0.0.1")
        or o.startswith("https://localhost")
    )


def is_allowed_bridge_origin(origin: Optional[str]) -> bool:
    o = (origin or "").strip().lower()
    if not o:
        return True
    if o == "null":
        return False
    if o == "https://aistudio.google.com":
        return True
    return is_localhost_origin(o)


# ---------------------------------------------------------------------------
# Bearer token storage & constant-time verification
# ---------------------------------------------------------------------------

def _atomic_write_json(path: str, data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    text = json.dumps(data, indent=2, ensure_ascii=False)
    with open(tmp_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)
    os.replace(tmp_path, path)


def ensure_token() -> Dict[str, Any]:
    with _LOCK:
        if os.path.exists(TOKEN_PATH):
            try:
                with open(TOKEN_PATH, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                tok = str(obj.get("token") or "").strip()
                if len(tok) >= 32:
                    return obj
            except Exception:
                pass
        obj = {
            "token": secrets.token_hex(32),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        _atomic_write_json(TOKEN_PATH, obj)
        return obj


def rotate_token() -> Dict[str, Any]:
    with _LOCK:
        obj = {
            "token": secrets.token_hex(32),
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "rotated": True,
        }
        _atomic_write_json(TOKEN_PATH, obj)
        append_audit("token_rotate", "local_bridge_token", "ok", "system", 0)
        return obj


def extract_bearer_token(auth_header: Optional[str]) -> str:
    h = (auth_header or "").strip()
    if not h:
        return ""
    parts = h.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def verify_bearer_token(auth_header: Optional[str]) -> bool:
    provided = extract_bearer_token(auth_header)
    if not provided:
        return False
    expected = str(ensure_token().get("token") or "")
    if len(expected) < 32:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


# ---------------------------------------------------------------------------
# Bridge configuration (server-side guardrails)
# ---------------------------------------------------------------------------

def _sanitize_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if not isinstance(raw, dict):
        return cfg

    mp = str(raw.get("max_preset") or cfg["max_preset"]).strip().lower()
    if mp in PRESET_ORDER:
        cfg["max_preset"] = mp

    if isinstance(raw.get("allowed_roots"), list):
        roots = []
        seen = set()
        for r in raw["allowed_roots"]:
            s = str(r or "").strip()
            if not s or not os.path.isabs(s):
                continue
            norm = os.path.normcase(os.path.abspath(s))
            if norm not in seen:
                seen.add(norm)
                roots.append(os.path.abspath(s))
        if roots:
            cfg["allowed_roots"] = roots

    if "trusted_folders_only" in raw:
        cfg["trusted_folders_only"] = bool(raw["trusted_folders_only"])
    if "respect_exclusions" in raw:
        cfg["respect_exclusions"] = bool(raw["respect_exclusions"])
    if "local_drive_root" in raw:
        ldr = str(raw.get("local_drive_root") or "").strip()
        if ldr and os.path.isabs(ldr):
            cfg["local_drive_root"] = os.path.abspath(ldr)
    if "drive_writeback_primary" in raw:
        dwp = str(raw.get("drive_writeback_primary") or "").strip().lower()
        if dwp in ("cloud_drive_id", "local_drive_root"):
            cfg["drive_writeback_primary"] = dwp

    if isinstance(raw.get("cmd_allowlist"), list):
        cfg["cmd_allowlist"] = [str(x).strip() for x in raw["cmd_allowlist"] if str(x).strip()]
    if isinstance(raw.get("cmd_denylist_regex"), list):
        valid_rx = []
        for rx_s in raw["cmd_denylist_regex"]:
            s = str(rx_s or "").strip()
            if not s:
                continue
            try:
                re.compile(s, re.IGNORECASE)
                valid_rx.append(s)
            except re.error:
                continue
        cfg["cmd_denylist_regex"] = valid_rx

    if "default_timeout_sec" in raw:
        try:
            cfg["default_timeout_sec"] = max(1, min(int(raw["default_timeout_sec"]), 120))
        except Exception:
            pass
    if "max_timeout_sec" in raw:
        try:
            cfg["max_timeout_sec"] = max(5, min(int(raw["max_timeout_sec"]), 300))
        except Exception:
            pass
    if "max_output_bytes" in raw:
        try:
            cfg["max_output_bytes"] = max(4096, min(int(raw["max_output_bytes"]), 262144))
        except Exception:
            pass

    return cfg


def load_config() -> Dict[str, Any]:
    with _LOCK:
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return _sanitize_config(data)
            except Exception:
                pass
        return _sanitize_config({})


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        merged = load_config()
        if isinstance(updates, dict):
            for k, v in updates.items():
                if k in DEFAULT_CONFIG:
                    merged[k] = v
        cleaned = _sanitize_config(merged)
        cleaned["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _atomic_write_json(CONFIG_PATH, cleaned)
        append_audit("config_update", "local_bridge_config", "ok", "localhost", 0, extra={"max_preset": cleaned["max_preset"]})
        return cleaned


def get_bridge_info() -> Dict[str, Any]:
    cfg = load_config()
    policy = vlocal.load_policy()
    return {
        "success": True,
        "status": "ok",
        "version": "1.0.0",
        "max_preset": cfg["max_preset"],
        "trusted_folders_only": cfg["trusted_folders_only"],
        "allowed_roots": cfg["allowed_roots"],
        "local_drive_root": cfg["local_drive_root"],
        "drive_writeback_primary": cfg["drive_writeback_primary"],
        "google_stub_exts": list(GOOGLE_STUB_EXTS),
        "respect_exclusions": cfg["respect_exclusions"],
        "turbo_unrestricted": True,
        "cmd_allowlist": cfg["cmd_allowlist"],
        "cmd_denylist_regex": cfg["cmd_denylist_regex"],
        "default_timeout_sec": cfg["default_timeout_sec"],
        "max_timeout_sec": cfg["max_timeout_sec"],
        "max_output_bytes": cfg["max_output_bytes"],
        "excluded_patterns": policy.get("excluded_patterns") or [],
        "default_excluded": list(policy.get("default_excluded") or []) + list(EXTRA_EXCLUDED_PATTERNS),
        "ops": list(OP_CATEGORY.keys()),
        "backup_dir": BACKUP_DIR,
    }


# ---------------------------------------------------------------------------
# Audit log (rolling JSONL, never records tokens)
# ---------------------------------------------------------------------------

def append_audit(
    op: str,
    target: str,
    status: str,
    decision: str,
    duration_ms: int,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    try:
        with _AUDIT_LOCK:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if os.path.exists(AUDIT_PATH) and os.path.getsize(AUDIT_PATH) >= AUDIT_MAX_BYTES:
                rotated = AUDIT_PATH + ".1"
                try:
                    if os.path.exists(rotated):
                        os.remove(rotated)
                    os.replace(AUDIT_PATH, rotated)
                except Exception:
                    pass
            entry: Dict[str, Any] = {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "op": str(op)[:64],
                "target": str(target or "")[:320],
                "status": str(status)[:64],
                "decision": str(decision)[:64],
                "duration_ms": int(max(0, duration_ms)),
            }
            if isinstance(extra, dict):
                safe_extra = {}
                for k, v in extra.items():
                    if "token" in str(k).lower() or "secret" in str(k).lower():
                        continue
                    safe_extra[str(k)[:40]] = v if isinstance(v, (int, float, bool, type(None))) else str(v)[:180]
                if safe_extra:
                    entry["extra"] = safe_extra
            with open(AUDIT_PATH, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_audit(limit: int = 80) -> List[Dict[str, Any]]:
    cap = max(1, min(int(limit or 80), 300))
    if not os.path.exists(AUDIT_PATH):
        return []
    try:
        with _AUDIT_LOCK:
            with open(AUDIT_PATH, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        out = []
        for ln in reversed(lines[-cap:]):
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Path security validation
# ---------------------------------------------------------------------------

def _is_under_root(candidate_norm: str, root_path: str) -> bool:
    rn = os.path.normcase(os.path.realpath(os.path.abspath(root_path)))
    cn = os.path.normcase(candidate_norm)
    if cn == rn:
        return True
    sep = "" if rn.endswith(os.sep) else os.sep
    return cn.startswith(rn + sep)


def _is_google_stub_file(path_str: str) -> bool:
    ext = os.path.splitext(str(path_str or ""))[1].lower()
    return ext in GOOGLE_STUB_EXTS


def _is_hard_protected(path_str: str) -> Tuple[bool, str]:
    low = (path_str or "").lower().replace("/", "\\")
    for sub in HARD_PROTECTED_SUBSTRINGS:
        if sub in low:
            return True, f"Permanently protected secret file: {sub}"
    return False, ""


def _is_extra_excluded(path_str: str) -> Tuple[bool, str]:
    norm_l = (path_str or "").lower().replace("/", "\\")
    base_l = os.path.basename(norm_l)
    for pat in EXTRA_EXCLUDED_PATTERNS:
        pat_l = pat.lower().replace("/", "\\")
        if fnmatch.fnmatch(norm_l, pat_l) or fnmatch.fnmatch(base_l, pat_l):
            return True, f"Access denied by bridge exclusion rule: {pat}"
    return False, ""


def validate_path(
    raw_path: str,
    cfg: Dict[str, Any],
    *,
    enforce_roots: bool = True,
    respect_exclusions: bool = True,
    must_exist: bool = False,
) -> Tuple[bool, str, str]:
    """Validate path against hard protection, exclusions, and canonical allowed_roots.
    Returns (ok, canonical_path_or_empty, error_reason).
    """
    s = str(raw_path or "").strip()
    if not s:
        return False, "", "Path is required."
    if "\x00" in s:
        return False, "", "Invalid null byte in path."

    expanded = os.path.expandvars(os.path.expanduser(s))
    if not os.path.isabs(expanded):
        return False, "", f"Path must be absolute: {s}"

    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(abs_p)

    # Check both abs_p and real_p against hard protection (handles symlinks & direct paths)
    for p_chk in (abs_p, real_p):
        hp, reason = _is_hard_protected(p_chk)
        if hp:
            return False, "", reason

    if respect_exclusions:
        for p_chk in (abs_p, real_p):
            ex, reason = vlocal.is_path_excluded(p_chk)
            if ex:
                return False, "", reason
            ex2, reason2 = _is_extra_excluded(p_chk)
            if ex2:
                return False, "", reason2

    if enforce_roots:
        roots = cfg.get("allowed_roots") or DEFAULT_ALLOWED_ROOTS
        # Reject UNC paths unless explicitly configured under allowed_roots
        is_unc = abs_p.startswith("\\\\") or real_p.startswith("\\\\")
        if not any(_is_under_root(real_p, r) for r in roots) or (is_unc and not any(_is_under_root(abs_p, r) for r in roots)):
            return False, "", f"Path is outside allowed roots: {real_p}"

    if must_exist and not os.path.exists(real_p):
        return False, "", f"Path not found: {real_p}"

    return True, real_p, ""


# ---------------------------------------------------------------------------
# Command safety classification & execution
# ---------------------------------------------------------------------------

def _strip_quotes(tok: str) -> str:
    t = tok.strip()
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "'" and t[-1] == "'")):
        return t[1:-1]
    return t


def _has_unquoted_metachars(cmd: str) -> bool:
    """Detect chaining/redirection/substitution metacharacters.
    Backtick / $( / newline are flagged even inside double quotes (PowerShell expands them!).
    """
    if "\r" in cmd or "\n" in cmd or "$(" in cmd or "`" in cmd:
        return True
    in_sq = False
    in_dq = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch in ";|><&":
                return True
        i += 1
    return False


def classify_command(command: str, cfg: Dict[str, Any], extra_allowlist: Optional[List[str]] = None) -> Dict[str, Any]:
    cmd = str(command or "").strip()
    if not cmd:
        return {
            "denied": True,
            "allowed_in_allowlist": False,
            "has_metachars": False,
            "sensitive": False,
            "matched_rule": None,
            "reason": "Command is empty.",
        }

    # Check denylist regexes
    for rx_s in cfg.get("cmd_denylist_regex") or []:
        try:
            if re.search(rx_s, cmd, re.IGNORECASE):
                return {
                    "denied": True,
                    "allowed_in_allowlist": False,
                    "has_metachars": _has_unquoted_metachars(cmd),
                    "sensitive": bool(_SENSITIVE_CMD_RE.search(cmd)),
                    "matched_rule": rx_s,
                    "reason": f"Blocked by denylist pattern: {rx_s}",
                }
        except re.error:
            continue

    sensitive = bool(_SENSITIVE_CMD_RE.search(cmd))
    has_meta = _has_unquoted_metachars(cmd)

    # Hard block commands touching the bridge's own auth secret
    if "local_bridge_token" in cmd.lower():
        return {
            "denied": True,
            "allowed_in_allowlist": False,
            "has_metachars": has_meta,
            "sensitive": True,
            "matched_rule": "local_bridge_token",
            "reason": "Commands referencing bridge auth token file are permanently blocked.",
        }

    # Tokenize command conservatively for prefix allowlist matching
    try:
        tokens = [_strip_quotes(t) for t in shlex.split(cmd, posix=False)]
    except ValueError:
        tokens = []

    matched_rule = None
    if tokens and not has_meta and not sensitive:
        tok0_base = os.path.basename(tokens[0]).lower()
        norm_tokens = [tok0_base] + [t.lower() for t in tokens[1:]]
        rules = list(cfg.get("cmd_allowlist") or [])
        if extra_allowlist:
            rules.extend(str(x).strip() for x in extra_allowlist if str(x).strip())
        for rule in rules:
            try:
                rtoks = [_strip_quotes(t).lower() for t in shlex.split(rule, posix=False)]
            except ValueError:
                continue
            if not rtoks:
                continue
            r0 = os.path.basename(rtoks[0])
            rtoks_norm = [r0] + rtoks[1:]
            # Match from start of command tokens (e.g., ["node", "--check"])
            if len(norm_tokens) >= len(rtoks_norm) and norm_tokens[: len(rtoks_norm)] == rtoks_norm:
                matched_rule = rule
                break
            # Script basename match for single-entry script allowlist (e.g., "Invoke-FxJson.ps1" or "query_js_index.py")
            if len(rtoks_norm) == 1 and r0.endswith((".ps1", ".py")):
                if tok0_base == r0:
                    matched_rule = rule
                    break
                if tok0_base in ("python", "python.exe", "powershell", "powershell.exe") and len(norm_tokens) >= 2:
                    # Skip flags like -S / -File / -NoProfile to find the script token
                    script_tok = ""
                    for idx in range(1, min(len(norm_tokens), 5)):
                        cand = norm_tokens[idx]
                        if cand.startswith("-"):
                            continue
                        script_tok = os.path.basename(cand)
                        break
                    if script_tok == r0:
                        matched_rule = rule
                        break

    allowed = bool(matched_rule and not has_meta and not sensitive)
    if allowed:
        reason = f"Matched allowlist rule: {matched_rule}"
    elif sensitive:
        reason = "Command references sensitive file pattern."
    elif has_meta:
        reason = "Command contains shell chaining, redirection, or substitution operators."
    else:
        reason = "Command is not in allowlist."

    return {
        "denied": False,
        "allowed_in_allowlist": allowed,
        "has_metachars": has_meta,
        "sensitive": sensitive,
        "matched_rule": matched_rule,
        "reason": reason,
    }


def _truncate_utf8(data: bytes, max_bytes: int) -> Tuple[str, bool]:
    if len(data) <= max_bytes:
        return data.decode("utf-8", errors="replace"), False
    omitted = len(data) - max_bytes
    head = data[:max_bytes].decode("utf-8", errors="replace")
    return f"{head}\n... [truncated {omitted} bytes]", True


def _run_process_fallback(cmd: List[str], timeout_sec: int, cwd: Optional[str], max_output_bytes: int) -> Dict[str, Any]:
    out_f = tempfile.TemporaryFile(mode="w+b")
    err_f = tempfile.TemporaryFile(mode="w+b")
    proc = None
    timed_out = False
    try:
        flags = 0
        if os.name == "nt":
            if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                flags |= subprocess.CREATE_NEW_PROCESS_GROUP
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                flags |= subprocess.CREATE_NO_WINDOW
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out_f,
            stderr=err_f,
            cwd=cwd,
            creationflags=flags,
        )
        try:
            proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "nt":
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=5)
                except Exception:
                    pass
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass
        out_f.seek(0)
        err_f.seek(0)
        stdout_s, out_trunc = _truncate_utf8(out_f.read(), max_output_bytes)
        stderr_s, err_trunc = _truncate_utf8(err_f.read(), max_output_bytes)
        rc = proc.returncode if proc and proc.returncode is not None else (-1 if timed_out else 1)
        return {
            "exit_code": rc,
            "timed_out": timed_out,
            "stdout": stdout_s,
            "stderr": stderr_s,
            "truncated": bool(out_trunc or err_trunc),
        }
    finally:
        for fh in (out_f, err_f):
            try:
                fh.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Diff preview & safe revert helpers
# ---------------------------------------------------------------------------

def _build_unified_diff(file_path: str, old_text: str, new_text: str) -> Tuple[str, int, int]:
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{os.path.basename(file_path)}",
            tofile=f"b/{os.path.basename(file_path)}",
            lineterm="",
            n=3,
        )
    )
    additions = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    deletions = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    diff_text = "\n".join(diff_lines)
    if len(diff_text) > 32000:
        diff_text = diff_text[:32000] + "\n... [diff truncated at 32KB]"
    return diff_text, additions, deletions


def _edit_file_block_impl(
    abs_path: str,
    target_text: str,
    replacement_text: str,
    dry_run: bool,
    respect_exclusions: bool = True,
) -> Dict[str, Any]:
    if _is_google_stub_file(abs_path):
        return {
            "ok": False,
            "status": "stub_file_protected",
            "error": "Native Google Workspace shortcut (.gdoc/.gsheet/.gslides) cannot be edited as text. Use Google Docs tools (gdocs_*) instead.",
        }
    if not os.path.isfile(abs_path):
        return {"ok": False, "error": f"File not found: {abs_path}"}
    if not target_text:
        return {"ok": False, "error": "target_text cannot be empty."}

    text, has_bom, eol = vlocal._read_text_preserve_info(abs_path)
    norm_target = target_text.replace("\r\n", "\n").replace("\n", eol)
    norm_repl = replacement_text.replace("\r\n", "\n").replace("\n", eol)
    count = text.count(norm_target)
    if count == 0:
        return {"ok": False, "error": f"target_text not found in {abs_path}. Read the exact lines first."}
    if count > 1:
        return {
            "ok": False,
            "match_count": count,
            "error": f"target_text matched {count} times in {abs_path}. Provide more surrounding lines so it is unique.",
        }

    new_text = text.replace(norm_target, norm_repl, 1)
    diff_text, adds, dels = _build_unified_diff(abs_path, text, new_text)
    ext = os.path.splitext(abs_path)[1].lower()
    write_bom = True if ext in (".ps1", ".psm1", ".psd1") else (False if abs_path.lower().endswith(".pa.yaml") else has_bom)

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "path": abs_path,
            "match_count": 1,
            "additions": adds,
            "deletions": dels,
            "diff": diff_text,
            "encoding": "UTF-8-BOM" if write_bom else "UTF-8",
            "eol": "CRLF" if eol == "\r\n" else "LF",
            "result": f"DRY_RUN OK: 1 unique match (+{adds}/-{dels} lines). Ready to apply.",
        }

    # Snapshot existing backups to identify the exact backup created
    before_baks = set()
    if os.path.isdir(BACKUP_DIR):
        try:
            before_baks = set(os.listdir(BACKUP_DIR))
        except Exception:
            pass

    # Safe apply (handles BOM/EOL, backup, AST/JSON/PS/YAML validation & auto-rollback)
    # Hard-protected files (auth token, GCP SA key, certs) were already blocked by validate_path.
    raw_result = vlocal.edit_file_block(abs_path, target_text, replacement_text, respect_exclusions=respect_exclusions)

    backup_name = ""
    m_bak = re.search(r"(?:backup:\s*|from\s+)([^\r\n)]+?\.bak)", raw_result)
    if m_bak:
        backup_name = os.path.basename(m_bak.group(1).strip())
    elif os.path.isdir(BACKUP_DIR):
        try:
            after_baks = set(os.listdir(BACKUP_DIR))
            created = sorted(after_baks - before_baks)
            if created:
                backup_name = created[-1]
        except Exception:
            pass

    rolled_back = raw_result.startswith("VALIDATION_FAILED_ROLLED_BACK")
    ok = raw_result.startswith("SUCCESS:")
    return {
        "ok": ok,
        "dry_run": False,
        "rolled_back": rolled_back,
        "path": abs_path,
        "additions": adds,
        "deletions": dels,
        "diff": diff_text,
        "backup_name": backup_name,
        "encoding": "UTF-8-BOM" if write_bom else "UTF-8",
        "eol": "CRLF" if eol == "\r\n" else "LF",
        "result": raw_result,
        **({} if ok else {"error": raw_result}),
    }


def _revert_edit_impl(target_path: str, backup_name: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    bn = os.path.basename(str(backup_name or "").strip())
    if not bn or bn != str(backup_name or "").strip() or not bn.endswith(".bak"):
        return {"ok": False, "error": "Invalid backup_name."}
    bak_full = os.path.realpath(os.path.join(BACKUP_DIR, bn))
    if not _is_under_root(bak_full, BACKUP_DIR) or not os.path.isfile(bak_full):
        return {"ok": False, "error": f"Backup not found inside EditBackups: {bn}"}
    target_base = os.path.basename(target_path).lower()
    if not bn.lower().startswith(target_base + "."):
        return {"ok": False, "error": "Backup filename does not match target file."}
    shutil.copy2(bak_full, target_path)
    return {"ok": True, "path": target_path, "backup_name": bn, "result": f"Reverted {target_path} from {bn}."}


# ---------------------------------------------------------------------------
# Main authenticated dispatcher
# ---------------------------------------------------------------------------

def _write_drive_file_impl(
    args: Dict[str, Any],
    cfg: Dict[str, Any],
    *,
    enforce_roots: bool,
    respect_exclusions: bool,
) -> Tuple[int, Dict[str, Any]]:
    """Guarded Drive writeback: primary cloud file_id (GDriveCliBridge), fallback configurable local_drive_root.
    Always validates .ps1 UTF-8 BOM + CRLF, .pa.yaml No-BOM, backup to EditBackups, and AST syntax gate.
    """
    file_id = str(args.get("file_id") or "").strip()
    rel_path = str(args.get("local_rel_path") or "").strip().lstrip("\\/")
    explicit_local = str(args.get("local_path") or "").strip()
    file_name = os.path.basename(str(args.get("file_name") or rel_path or explicit_local or "drive_file.txt"))
    content = args.get("content")
    if content is None:
        return 400, {"ok": False, "error": "content is required."}
    text = str(content)

    if _is_google_stub_file(file_name) or _is_google_stub_file(explicit_local):
        return 403, {
            "ok": False,
            "status": "stub_file_protected",
            "error": "Native Google Workspace files (.gdoc/.gsheet/.gslides) must be edited via Google Docs tools (gdocs_*), not raw file writeback.",
        }

    ext = os.path.splitext(file_name)[1].lower()
    is_ps = ext in (".ps1", ".psm1", ".psd1")
    is_payaml = file_name.lower().endswith(".pa.yaml")
    norm_text = text.replace("\r\n", "\n").replace("\n", "\r\n") if (is_ps or is_payaml) else text
    write_bom = True if is_ps else False
    raw_bytes = norm_text.encode("utf-8")
    if write_bom:
        raw_bytes = b"\xef\xbb\xbf" + raw_bytes

    os.makedirs(BACKUP_DIR, exist_ok=True)
    tmp_dir = tempfile.mkdtemp(prefix="drv_wb_")
    tmp_path = os.path.join(tmp_dir, file_name)
    try:
        with open(tmp_path, "wb") as fw:
            fw.write(raw_bytes)
        ok_val, val_msg = vlocal._run_post_edit_validation(tmp_path, norm_text)
        if not ok_val:
            return 422, {
                "ok": False,
                "status": "validation_failed",
                "error": f"Pre-writeback syntax validation failed: {val_msg}",
            }

        prefer_cloud = cfg.get("drive_writeback_primary", "cloud_drive_id") == "cloud_drive_id"
        cloud_err = ""
        if prefer_cloud and file_id:
            try:
                import GDriveCliBridge as gdrv
                if gdrv.is_available():
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    bak_path = os.path.join(BACKUP_DIR, f"{file_name}.{file_id[:8]}.{ts}.cloud.bak")
                    bak_saved = ""
                    try:
                        dl = gdrv.download_to_path(file_id, bak_path)
                        if dl.get("success"):
                            bak_saved = os.path.basename(bak_path)
                    except Exception:
                        bak_saved = ""
                    up = gdrv.update_drive_file_content(file_id, tmp_path)
                    if up.get("success"):
                        return 200, {
                            "ok": True,
                            "mode": "cloud_drive_id",
                            "file_id": file_id,
                            "file_name": file_name,
                            "backup_name": bak_saved,
                            "encoding": "UTF-8-BOM" if write_bom else "UTF-8",
                            "validation": val_msg,
                            "result": f"Updated Drive file {file_id} ({file_name}) in-place. Validation: {val_msg}",
                        }
                    cloud_err = str(up.get("error") or "Cloud update failed")
                else:
                    cloud_err = "gdrive CLI unavailable"
            except Exception as exc:
                cloud_err = str(exc)

        local_root = str(args.get("local_drive_root") or cfg.get("local_drive_root") or r"G:\My Drive").strip()
        target_local = explicit_local if explicit_local else (os.path.join(local_root, rel_path) if rel_path else "")
        if not target_local:
            return 502, {
                "ok": False,
                "status": "writeback_failed",
                "error": f"Cloud writeback failed ({cloud_err or 'no file_id'}) and no local fallback path was provided.",
            }
        ok_p, canon_local, p_err = validate_path(target_local, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=False)
        if not ok_p:
            return 403, {"ok": False, "status": "path_blocked", "error": p_err, "cloud_error": cloud_err}
        if _is_google_stub_file(canon_local):
            return 403, {"ok": False, "status": "stub_file_protected", "error": "Cannot overwrite .gdoc/.gsheet/.gslides shortcut."}

        bak_saved = ""
        if os.path.isfile(canon_local):
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            bak_path = os.path.join(BACKUP_DIR, f"{os.path.basename(canon_local)}.{ts}.local.bak")
            shutil.copy2(canon_local, bak_path)
            bak_saved = os.path.basename(bak_path)
        os.makedirs(os.path.dirname(canon_local), exist_ok=True)
        with open(canon_local, "wb") as fw:
            fw.write(raw_bytes)
        return 200, {
            "ok": True,
            "mode": "local_drive_fallback" if file_id else "local_drive_root",
            "path": canon_local,
            "local_drive_root": local_root,
            "backup_name": bak_saved,
            "encoding": "UTF-8-BOM" if write_bom else "UTF-8",
            "validation": val_msg,
            "cloud_error": cloud_err,
            "result": f"Wrote local Drive fallback {canon_local} (validation: {val_msg}).",
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def execute_op(
    payload: Dict[str, Any],
    *,
    process_runner: Optional[Callable[..., Tuple[int, str, str, bool]]] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Execute one local tool request. Returns (http_status, json_body)."""
    t0 = time.monotonic()
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "JSON object payload required."}

    op = str(payload.get("op") or "").strip()
    args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
    client_preset = str(payload.get("preset") or "review").strip().lower()
    if client_preset not in PRESET_ORDER:
        client_preset = "review"

    if op not in OP_CATEGORY:
        append_audit(op or "unknown", "", "error", "unknown_op", 0)
        return 400, {"ok": False, "error": f"Unsupported op: {op}"}

    cfg = load_config()
    max_preset = cfg["max_preset"]
    cat = OP_CATEGORY[op]

    # Server-side preset ceiling enforcement (defense in depth)
    eff_preset_level = min(PRESET_ORDER.get(client_preset, 2), PRESET_ORDER.get(max_preset, 1))
    if eff_preset_level == 0:
        append_audit(op, str(args.get("path") or args.get("command") or ""), "denied", "preset_off", 0)
        return 403, {"ok": False, "status": "denied_by_server_policy", "error": "Local bridge is disabled (preset=off)."}
    if cat in ("edit", "cmd") and eff_preset_level < PRESET_ORDER["review"]:
        append_audit(op, str(args.get("path") or args.get("command") or ""), "denied", "server_readonly", 0)
        return 403, {"ok": False, "status": "denied_by_server_policy", "error": f"Operation '{op}' denied by readonly ceiling (max_preset={max_preset})."}

    # Turbo has unrestricted folder/command access (no allow_turbo_override gate required).
    # In non-turbo presets, trusted_folders_only controls allowed_roots & non-hard exclusions.
    is_turbo = eff_preset_level == PRESET_ORDER["turbo"]
    if is_turbo:
        enforce_roots = False
        respect_exclusions = False
    else:
        cfg_trusted = bool(cfg.get("trusted_folders_only", True))
        client_trusted = payload.get("trusted_folders_only")
        effective_trusted = cfg_trusted if client_trusted is None else (cfg_trusted and bool(client_trusted))
        enforce_roots = effective_trusted
        respect_exclusions = bool(cfg.get("respect_exclusions", True)) if effective_trusted else False

    # Read operations
    if op == "list_directory":
        raw_p = str(args.get("dir_path") or args.get("path") or "").strip()
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        res_txt = vlocal.list_directory(canon_p, max_entries=int(args.get("max_entries") or 80), respect_exclusions=respect_exclusions)
        # Redact permanently protected files if listed
        out_lines = []
        for ln in res_txt.splitlines():
            if any(sub in ln.lower() for sub in HARD_PROTECTED_SUBSTRINGS):
                out_lines.append("  [PROTECTED] (redacted)")
            else:
                out_lines.append(ln)
        final_txt = "\n".join(out_lines)
        ok_r = not final_txt.startswith("ERROR")
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, canon_p, "ok" if ok_r else "error", "auto_read", dur)
        return 200, {"ok": ok_r, "op": op, "path": canon_p, "result": final_txt, **({} if ok_r else {"error": final_txt})}

    if op == "inspect_file_outline":
        raw_p = str(args.get("file_path") or args.get("path") or "").strip()
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        res_txt = vlocal.inspect_file_outline(canon_p, respect_exclusions=respect_exclusions)
        ok_r = not res_txt.startswith("ERROR")
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, canon_p, "ok" if ok_r else "error", "auto_read", dur)
        return 200, {"ok": ok_r, "op": op, "path": canon_p, "result": res_txt, **({} if ok_r else {"error": res_txt})}

    if op == "search_in_file":
        raw_p = str(args.get("file_path") or args.get("path") or "").strip()
        pattern = str(args.get("pattern") or "")
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        if not pattern:
            return 400, {"ok": False, "op": op, "error": "pattern is required."}
        res_txt = vlocal.search_in_file(
            canon_p,
            pattern,
            max_matches=int(args.get("max_matches") or 40),
            case_sensitive=bool(args.get("case_sensitive", False)),
            respect_exclusions=respect_exclusions,
        )
        ok_r = not res_txt.startswith("ERROR")
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, f"{canon_p} :: {pattern[:60]}", "ok" if ok_r else "error", "auto_read", dur)
        return 200, {"ok": ok_r, "op": op, "path": canon_p, "result": res_txt, **({} if ok_r else {"error": res_txt})}

    if op == "read_file_lines":
        raw_p = str(args.get("file_path") or args.get("path") or "").strip()
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        start_line = int(args.get("start_line") or 1)
        end_line = int(args.get("end_line") or (start_line + 149))
        res_txt = vlocal.read_file_lines(canon_p, start_line=start_line, end_line=end_line, respect_exclusions=respect_exclusions)
        ok_r = not res_txt.startswith("ERROR")
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, f"{canon_p}:{start_line}-{end_line}", "ok" if ok_r else "error", "auto_read", dur)
        return 200, {"ok": ok_r, "op": op, "path": canon_p, "result": res_txt, **({} if ok_r else {"error": res_txt})}

    # Edit operations
    if op == "edit_file_block":
        raw_p = str(args.get("file_path") or args.get("path") or "").strip()
        dry_run = bool(args.get("dry_run", False))
        user_approved = bool(payload.get("user_approved", False))
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        if _is_google_stub_file(canon_p):
            return 403, {"ok": False, "op": op, "status": "stub_file_protected", "error": "Native Google Workspace shortcut (.gdoc/.gsheet/.gslides) cannot be edited as text. Use Google Docs tools (gdocs_*) instead."}
        if not dry_run and eff_preset_level == PRESET_ORDER["review"] and not user_approved:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, canon_p, "denied", "approval_required", dur, {"reason": "review mode"})
            return 403, {"ok": False, "op": op, "status": "approval_required", "error": "Edit requires explicit user approval in review mode."}
        target_text = str(args.get("target_text") if args.get("target_text") is not None else "")
        repl_text = str(args.get("replacement_text") if args.get("replacement_text") is not None else "")
        res = _edit_file_block_impl(canon_p, target_text, repl_text, dry_run=dry_run, respect_exclusions=respect_exclusions)
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(
            op,
            canon_p,
            "ok" if res.get("ok") else ("rolled_back" if res.get("rolled_back") else "error"),
            "dry_run" if dry_run else ("turbo" if is_turbo else client_preset),
            dur,
            {"adds": res.get("additions", 0), "dels": res.get("deletions", 0), "bak": res.get("backup_name", "")},
        )
        res["op"] = op
        return 200, res

    if op == "write_drive_file":
        user_approved = bool(payload.get("user_approved", False))
        if eff_preset_level == PRESET_ORDER["review"] and not user_approved:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, str(args.get("file_id") or args.get("file_name") or ""), "denied", "approval_required", dur)
            return 403, {"ok": False, "op": op, "status": "approval_required", "error": "Drive writeback requires explicit user approval in review mode."}
        st_code, res = _write_drive_file_impl(args, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions)
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, str(res.get("file_id") or res.get("path") or args.get("file_name") or ""), "ok" if res.get("ok") else "error", res.get("mode") or client_preset, dur)
        res["op"] = op
        return st_code, res

    if op == "revert_edit":
        raw_p = str(args.get("file_path") or args.get("path") or "").strip()
        backup_name = str(args.get("backup_name") or "").strip()
        user_approved = bool(payload.get("user_approved", False))
        ok_p, canon_p, err = validate_path(raw_p, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=False)
        if not ok_p:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, raw_p, "denied", "path_blocked", dur, {"reason": err})
            return 403, {"ok": False, "status": "path_blocked", "error": err}
        if eff_preset_level == PRESET_ORDER["review"] and not user_approved:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, canon_p, "denied", "approval_required", dur, {"reason": "review mode"})
            return 403, {"ok": False, "op": op, "status": "approval_required", "error": "Revert requires explicit user approval in review mode."}
        if _is_google_stub_file(canon_p):
            return 403, {"ok": False, "op": op, "status": "stub_file_protected", "error": "Native Google Workspace shortcut (.gdoc/.gsheet/.gslides) cannot be reverted as text."}
        res = _revert_edit_impl(canon_p, backup_name, cfg)
        dur = int((time.monotonic() - t0) * 1000)
        append_audit(op, canon_p, "ok" if res.get("ok") else "error", "revert", dur, {"bak": backup_name})
        res["op"] = op
        return (200 if res.get("ok") else 400), res

    # Command execution
    if op == "run_cmd":
        command = str(args.get("command") or "").strip()
        raw_cwd = str(args.get("cwd") or "").strip() or (cfg.get("allowed_roots") or [BASE_DIR])[0]
        shell = str(args.get("shell") or "powershell").strip().lower()
        if shell not in ("powershell", "cmd"):
            shell = "powershell"
        extra_allow = payload.get("client_allowlist") if isinstance(payload.get("client_allowlist"), list) else None
        user_approved = bool(payload.get("user_approved", False))

        cls = classify_command(command, cfg, extra_allowlist=extra_allow)
        if cls["denied"] and "local_bridge_token" in command.lower():
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, command, "denied", "denylist", dur, {"reason": cls["reason"]})
            return 403, {"ok": False, "op": op, "status": "command_denied", "classification": cls, "error": cls["reason"]}
        if cls["denied"] and not (is_turbo and user_approved):
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, command, "denied", "denylist", dur, {"reason": cls["reason"]})
            return 403, {"ok": False, "op": op, "status": "command_denied", "classification": cls, "error": cls["reason"]}

        # Validate cwd
        ok_cwd, canon_cwd, cwd_err = validate_path(raw_cwd, cfg, enforce_roots=enforce_roots, respect_exclusions=respect_exclusions, must_exist=True)
        if not ok_cwd or not os.path.isdir(canon_cwd):
            dur = int((time.monotonic() - t0) * 1000)
            err_msg = cwd_err or f"cwd is not a directory: {canon_cwd}"
            append_audit(op, command, "denied", "cwd_blocked", dur, {"cwd": raw_cwd, "reason": err_msg})
            return 403, {"ok": False, "op": op, "status": "cwd_blocked", "error": err_msg}

        # dry-run classification endpoint (used by client UI before showing modal)
        if bool(args.get("classify_only", False)):
            return 200, {"ok": True, "op": op, "cwd": canon_cwd, "shell": shell, "classification": cls}

        # Server-side fail-closed checks for review & allowlist modes
        if eff_preset_level == PRESET_ORDER["review"] and not user_approved:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, command, "denied", "approval_required", dur, {"reason": "review mode"})
            return 403, {
                "ok": False,
                "op": op,
                "status": "approval_required",
                "classification": cls,
                "error": "Command requires explicit user approval in review mode.",
            }
        if eff_preset_level == PRESET_ORDER["allowlist"] and not cls["allowed_in_allowlist"] and not user_approved:
            dur = int((time.monotonic() - t0) * 1000)
            append_audit(op, command, "denied", "not_in_allowlist", dur, {"reason": cls["reason"]})
            return 403, {
                "ok": False,
                "op": op,
                "status": "approval_required",
                "classification": cls,
                "error": f"Command requires approval ({cls['reason']})",
            }

        try:
            req_timeout = int(args.get("timeout_sec") or cfg["default_timeout_sec"])
        except Exception:
            req_timeout = cfg["default_timeout_sec"]
        timeout_sec = max(1, min(req_timeout, cfg["max_timeout_sec"]))
        max_out = int(cfg["max_output_bytes"])

        if shell == "cmd":
            cmd_vec = ["cmd.exe", "/d", "/s", "/c", command]
        else:
            wrapped = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "$OutputEncoding = [System.Text.Encoding]::UTF8; "
                + command
            )
            cmd_vec = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", wrapped]

        if process_runner is not None:
            rc, stdout_s, stderr_s, timed_out = process_runner(cmd_vec, timeout_sec=timeout_sec, cwd=canon_cwd)
            out_b = (stdout_s or "").encode("utf-8", errors="replace")
            err_b = (stderr_s or "").encode("utf-8", errors="replace")
            stdout_s, ot = _truncate_utf8(out_b, max_out)
            stderr_s, et = _truncate_utf8(err_b, max_out)
            run_res = {
                "exit_code": rc,
                "timed_out": timed_out,
                "stdout": stdout_s,
                "stderr": stderr_s,
                "truncated": bool(ot or et),
            }
        else:
            run_res = _run_process_fallback(cmd_vec, timeout_sec=timeout_sec, cwd=canon_cwd, max_output_bytes=max_out)

        dur = int((time.monotonic() - t0) * 1000)
        ok_cmd = (run_res["exit_code"] == 0) and not run_res["timed_out"]
        decision_tag = "allowlist" if cls["allowed_in_allowlist"] else ("turbo" if is_turbo else ("user_approved" if user_approved else client_preset))
        append_audit(
            op,
            command,
            "ok" if ok_cmd else ("timeout" if run_res["timed_out"] else f"exit_{run_res['exit_code']}"),
            decision_tag,
            dur,
            {"cwd": canon_cwd, "shell": shell},
        )
        return 200, {
            "ok": ok_cmd,
            "op": op,
            "cwd": canon_cwd,
            "shell": shell,
            "duration_ms": dur,
            "classification": cls,
            **run_res,
        }

    return 400, {"ok": False, "error": f"Unhandled op: {op}"}
