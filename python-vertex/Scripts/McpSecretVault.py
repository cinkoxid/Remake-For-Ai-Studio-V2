# -*- coding: utf-8 -*-
"""
McpSecretVault.py - Windows DPAPI-encrypted secret storage for custom MCP servers.

Invariants:
  - Secrets are NEVER stored in plaintext on disk.
  - Fails closed if DPAPI (win32crypt) is unavailable.
  - HTTP/UI layers only ever receive metadata ({has_secret, hint}), never raw values.
  - Atomic writes with thread locking prevent partial/corrupted vault files.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SCRIPT_DIR)
CONFIG_DIR = os.path.join(BASE_DIR, "Config")
VAULT_PATH = os.path.join(CONFIG_DIR, "mcp_secrets.json")

_APP_ENTROPY = b"VertexStudio.PythonVertex.McpSecretVault.v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_LOCK = threading.RLock()

_SECRET_ENV_NAME_RE = re.compile(
    r"(?:key|token|secret|pass|pwd|auth|cred|bearer|cookie|session|signature)",
    re.IGNORECASE,
)


def is_dpapi_available() -> bool:
    try:
        import win32crypt  # noqa: F401
        return True
    except Exception:
        return False


def is_secret_like_name(name: str) -> bool:
    return bool(_SECRET_ENV_NAME_RE.search(str(name or "")))


def make_hint(value: str) -> str:
    s = str(value or "")
    if not s:
        return ""
    if len(s) >= 8:
        return "..." + s[-4:]
    return "••••"


def _protect(plaintext: str) -> str:
    try:
        import win32crypt
    except Exception as exc:
        raise RuntimeError(f"DPAPI (win32crypt) unavailable; refusing to store plaintext secret: {exc}") from exc
    raw = str(plaintext).encode("utf-8")
    blob = win32crypt.CryptProtectData(
        raw,
        "PythonVertex MCP Secret",
        _APP_ENTROPY,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
    )
    return base64.b64encode(blob).decode("ascii")


def _unprotect(blob_b64: str) -> str:
    try:
        import win32crypt
    except Exception as exc:
        raise RuntimeError(f"DPAPI (win32crypt) unavailable; cannot decrypt secret: {exc}") from exc
    raw_blob = base64.b64decode(str(blob_b64).encode("ascii"))
    _desc, plain = win32crypt.CryptUnprotectData(
        raw_blob,
        _APP_ENTROPY,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
    )
    return plain.decode("utf-8")


def _load_vault_unlocked() -> Dict[str, Any]:
    if not os.path.exists(VAULT_PATH):
        return {"version": 1, "entries": {}}
    try:
        with open(VAULT_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return data
    except Exception:
        pass
    return {"version": 1, "entries": {}}


def _save_vault_unlocked(data: Dict[str, Any]) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_path = f"{VAULT_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
    text = json.dumps(data, indent=2, ensure_ascii=False)
    with open(tmp_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)
    os.replace(tmp_path, VAULT_PATH)


def set_secret(key: str, value: str) -> Dict[str, Any]:
    k = str(key or "").strip()
    if not k:
        raise ValueError("Secret key cannot be empty.")
    val = str(value if value is not None else "")
    if not val:
        delete_secret(k)
        return {"has_secret": False, "hint": ""}
    enc = _protect(val)
    hint = make_hint(val)
    now = time.time()
    with _LOCK:
        vault = _load_vault_unlocked()
        vault.setdefault("entries", {})[k] = {
            "dpapi_b64": enc,
            "hint": hint,
            "updated_at": now,
        }
        _save_vault_unlocked(vault)
    return {"has_secret": True, "hint": hint, "updated_at": now}


def get_secret(key: str) -> Optional[str]:
    k = str(key or "").strip()
    if not k:
        return None
    with _LOCK:
        vault = _load_vault_unlocked()
        entry = (vault.get("entries") or {}).get(k)
    if not isinstance(entry, dict) or not entry.get("dpapi_b64"):
        return None
    try:
        return _unprotect(entry["dpapi_b64"])
    except Exception:
        return None


def get_secret_meta(key: str) -> Dict[str, Any]:
    k = str(key or "").strip()
    if not k:
        return {"has_secret": False, "hint": ""}
    with _LOCK:
        vault = _load_vault_unlocked()
        entry = (vault.get("entries") or {}).get(k)
    if not isinstance(entry, dict) or not entry.get("dpapi_b64"):
        return {"has_secret": False, "hint": ""}
    return {
        "has_secret": True,
        "hint": str(entry.get("hint") or "••••"),
        "updated_at": entry.get("updated_at"),
    }


def has_secret(key: str) -> bool:
    return bool(get_secret_meta(key).get("has_secret"))


def delete_secret(key: str) -> bool:
    k = str(key or "").strip()
    if not k:
        return False
    with _LOCK:
        vault = _load_vault_unlocked()
        entries = vault.setdefault("entries", {})
        if k in entries:
            del entries[k]
            _save_vault_unlocked(vault)
            return True
    return False


def delete_server_secrets(server_id: str) -> int:
    prefix = f"mcp:{str(server_id or '').strip()}:"
    if prefix == "mcp::":
        return 0
    removed = 0
    with _LOCK:
        vault = _load_vault_unlocked()
        entries = vault.setdefault("entries", {})
        to_del = [k for k in entries if k.startswith(prefix)]
        for k in to_del:
            del entries[k]
            removed += 1
        if removed:
            _save_vault_unlocked(vault)
    return removed


def list_server_secret_keys(server_id: str) -> List[str]:
    prefix = f"mcp:{str(server_id or '').strip()}:"
    if prefix == "mcp::":
        return []
    with _LOCK:
        vault = _load_vault_unlocked()
        entries = vault.get("entries") or {}
        return sorted(k for k in entries if k.startswith(prefix))


def secret_fingerprint(server_id: str) -> str:
    """Return a non-reversible SHA-256 prefix covering all stored secrets for a server."""
    prefix = f"mcp:{str(server_id or '').strip()}:"
    h = hashlib.sha256()
    with _LOCK:
        vault = _load_vault_unlocked()
        entries = vault.get("entries") or {}
        for k in sorted(entries):
            if k.startswith(prefix):
                e = entries[k] or {}
                h.update(k.encode("utf-8"))
                h.update(b"\x00")
                h.update(str(e.get("updated_at") or "").encode("utf-8"))
                h.update(b"\x00")
                h.update(str(e.get("dpapi_b64") or "")[:64].encode("utf-8"))
                h.update(b"\n")
    return h.hexdigest()[:16]


def mask_secrets_in_text(text: str, known_secrets: Iterable[Optional[str]]) -> str:
    """Scrub any known secret values (length >= 4) from logs/errors/responses."""
    out = str(text or "")
    if not out:
        return out
    for sec in known_secrets or ():
        s = str(sec or "")
        if len(s) >= 4 and s in out:
            out = out.replace(s, "[REDACTED_SECRET]")
    return out
