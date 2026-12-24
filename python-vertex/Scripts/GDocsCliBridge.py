# -*- coding: utf-8 -*-
"""
GDocsCliBridge.py - Guarded Google Docs CLI wrapper for PythonVertex & AI Studio.

Wraps the Antigravity-downloaded gdocs CLI binary (mirroring GDriveCliBridge.py):
  - Read ops: read, structure, list_tabs, get_url, search_docs, check_open_comments
  - Mutate ops (permission-gated): create, append, sed, sync_md, add_comment
  - Explicitly blocked: delete-doc, delete-comment, public share
  - Rolling JSONL audit log: Config/gdocs_audit.jsonl
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SCRIPT_DIR)
CONFIG_DIR = os.path.join(BASE_DIR, "Config")
AUDIT_PATH = os.path.join(CONFIG_DIR, "gdocs_audit.jsonl")
AUDIT_MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_CHARS = 32000

GDOCS_CMD = r"C:\Users\User\.gemini\antigravity\bin\gdocs.cmd"
GDOCS_BIN_DIR = r"C:\Users\User\.gemini\antigravity\plugin_data\gdocs\bin"

READ_OPS = {"read", "structure", "list_tabs", "get_url", "search_docs", "check_open_comments", "status"}
MUTATE_OPS = {"create", "append", "sed", "sync_md", "add_comment"}
BLOCKED_OPS = {"delete_doc", "delete-doc", "delete_comment", "delete-comment", "share", "empty_trash"}

_PRESET_ORDER = {"off": 0, "readonly": 1, "review": 2, "allowlist": 3, "turbo": 4}
_DOC_ID_URL_RE = re.compile(r"/document/d/([a-zA-Z0-9_-]{12,})")
_DOC_ID_SAFE_RE = re.compile(r"^[a-zA-Z0-9_-]{10,128}$")
_AUDIT_LOCK = threading.Lock()


def _get_executable() -> str:
    if os.path.isdir(GDOCS_BIN_DIR):
        exes = sorted(
            (f for f in os.listdir(GDOCS_BIN_DIR) if f.startswith("gdocs") and f.lower().endswith(".exe")),
            reverse=True,
        )
        if exes:
            return os.path.join(GDOCS_BIN_DIR, exes[0])
    return GDOCS_CMD


def is_available() -> bool:
    return os.path.isfile(_get_executable()) or os.path.isfile(GDOCS_CMD)


def extract_doc_id(doc_id_or_url: str) -> str:
    raw = str(doc_id_or_url or "").strip()
    if not raw:
        return ""
    m = _DOC_ID_URL_RE.search(raw)
    if m:
        return m.group(1)
    if _DOC_ID_SAFE_RE.match(raw):
        return raw
    return ""


def _build_env() -> Dict[str, str]:
    env = os.environ.copy()
    user_cd = r"C:\Users\User"
    app_data = r"C:\Users\User\.gemini\antigravity"
    env["USERPROFILE"] = user_cd
    env["HOME"] = user_cd
    env["ANTIGRAVITY_APP_DATA_DIR"] = app_data
    if "systemprofile" in env.get("LOCALAPPDATA", "").lower() or not env.get("LOCALAPPDATA"):
        env["LOCALAPPDATA"] = r"C:\Users\User\AppData\Local"
    if "systemprofile" in env.get("APPDATA", "").lower() or not env.get("APPDATA"):
        env["APPDATA"] = r"C:\Users\User\AppData\Roaming"
    return env


def _run_gdocs(args: List[str], timeout_sec: int = 45) -> subprocess.CompletedProcess:
    exe = _get_executable()
    is_batch = exe.lower().endswith((".cmd", ".bat"))
    flags = 0
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags |= subprocess.CREATE_NO_WINDOW
    return subprocess.run(
        [exe] + list(args),
        capture_output=True,
        text=True,
        shell=is_batch,
        encoding="utf-8",
        errors="replace",
        timeout=max(5, min(int(timeout_sec or 45), 120)),
        env=_build_env(),
        creationflags=flags,
    )


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> Tuple[str, bool]:
    s = str(text or "")
    if len(s) <= limit:
        return s, False
    return s[:limit] + f"\n... [truncated at {limit:,} chars]", True


def _append_audit(op: str, target: str, status: str, decision: str, duration_ms: int, extra: Optional[Dict[str, Any]] = None) -> None:
    try:
        with _AUDIT_LOCK:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if os.path.exists(AUDIT_PATH) and os.path.getsize(AUDIT_PATH) >= AUDIT_MAX_BYTES:
                rot = AUDIT_PATH + ".1"
                try:
                    if os.path.exists(rot):
                        os.remove(rot)
                    os.replace(AUDIT_PATH, rot)
                except Exception:
                    pass
            entry: Dict[str, Any] = {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "op": str(op)[:64],
                "target": str(target or "")[:240],
                "status": str(status)[:48],
                "decision": str(decision)[:48],
                "duration_ms": int(max(0, duration_ms)),
            }
            if isinstance(extra, dict):
                safe = {str(k)[:32]: (v if isinstance(v, (int, float, bool, type(None))) else str(v)[:140]) for k, v in extra.items()}
                if safe:
                    entry["extra"] = safe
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


def get_status() -> Dict[str, Any]:
    exe = _get_executable()
    avail = is_available()
    if not avail:
        return {"ok": False, "available": False, "executable": exe, "error": "gdocs CLI binary not found."}
    try:
        r = _run_gdocs(["auth", "status"], timeout_sec=15)
        raw = (r.stdout or "") + (("\n" + r.stderr) if r.stderr else "")
        logged_in = "logged in" in raw.lower()
        account = ""
        m = re.search(r"Account:\s*(\S+)", raw)
        if m:
            account = m.group(1)
        return {
            "ok": r.returncode == 0 and logged_in,
            "available": True,
            "logged_in": logged_in,
            "account": account,
            "executable": os.path.basename(exe),
            "read_ops": sorted(READ_OPS - {"status"}),
            "mutate_ops": sorted(MUTATE_OPS),
            "blocked_ops": ["delete-doc", "delete-comment", "share"],
            "raw_status": raw.strip()[:800],
        }
    except Exception as exc:
        return {"ok": False, "available": avail, "logged_in": False, "error": str(exc)}


def search_docs(query: str, max_results: int = 20) -> Dict[str, Any]:
    try:
        import GDriveCliBridge as gdrv
        res = gdrv.search_files(query, max_results=max(1, min(int(max_results or 20), 50)))
        if not res.get("success"):
            return {"ok": False, "error": res.get("error") or "Drive search failed.", "docs": []}
        docs = [
            it for it in (res.get("results") or [])
            if str(it.get("mime_type") or "") == "application/vnd.google-apps.document"
        ]
        return {
            "ok": True,
            "query": query,
            "docs": docs,
            "count": len(docs),
            "result": json.dumps(docs, indent=2, ensure_ascii=False),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "docs": []}


def check_open_comments(doc_id_or_url: str) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL.", "open_comments": 0}
    try:
        r = _run_gdocs(["readonly", "read", doc_id, "--json"], timeout_sec=35)
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or r.stdout).strip()[:600], "open_comments": 0}
        data = json.loads(r.stdout or "{}")
        comments = data.get("comments") if isinstance(data.get("comments"), list) else []
        open_items = [c for c in comments if not bool(c.get("resolved"))]
        return {
            "ok": True,
            "doc_id": doc_id,
            "open_comments": len(open_items),
            "total_comments": len(comments),
            "preview": [
                {
                    "id": c.get("id"),
                    "author": (c.get("author") or {}).get("displayName") if isinstance(c.get("author"), dict) else c.get("author"),
                    "quote": str(c.get("quotedFileContent") or c.get("quote") or "")[:120],
                    "content": str(c.get("content") or "")[:160],
                }
                for c in open_items[:10]
            ],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "open_comments": 0}


def read_doc(doc_id_or_url: str, tab: Optional[str] = None, comments: bool = True) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    args = ["readonly", "read", doc_id]
    if tab:
        args.extend(["--tab", str(tab)])
    if not comments:
        args.append("--comments=false")
    r = _run_gdocs(args, timeout_sec=45)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout).strip()[:1200]}
    txt, trunc = _truncate(r.stdout)
    return {
        "ok": True,
        "doc_id": doc_id,
        "url": f"https://docs.google.com/document/d/{doc_id}/edit",
        "truncated": trunc,
        "result": txt,
    }


def structure_doc(doc_id_or_url: str, tab: Optional[str] = None) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    args = ["readonly", "structure", doc_id]
    if tab:
        args.extend(["--tab", str(tab)])
    r = _run_gdocs(args, timeout_sec=40)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout).strip()[:1200]}
    txt, trunc = _truncate(r.stdout)
    return {"ok": True, "doc_id": doc_id, "truncated": trunc, "result": txt}


def list_tabs(doc_id_or_url: str) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    r = _run_gdocs(["readonly", "list-tabs", doc_id], timeout_sec=30)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout).strip()[:1200]}
    return {"ok": True, "doc_id": doc_id, "result": _truncate(r.stdout)[0]}


def create_doc(title: str, markdown_text: Optional[str] = None) -> Dict[str, Any]:
    clean_title = str(title or "").strip()
    if not clean_title:
        return {"ok": False, "error": "Document title is required."}
    if markdown_text and str(markdown_text).strip():
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
                tf.write(str(markdown_text))
                tmp_path = tf.name
            r = _run_gdocs(["mutate", "import-md", tmp_path, "--title", clean_title], timeout_sec=60)
            out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
            if r.returncode != 0:
                # Fallback: plain create + append
                r2 = _run_gdocs(["mutate", "create", clean_title], timeout_sec=30)
                if r2.returncode != 0:
                    return {"ok": False, "error": (r2.stderr or r2.stdout or out).strip()[:1200]}
                out2 = ((r2.stdout or "") + "\n" + (r2.stderr or "")).strip()
                doc_id = extract_doc_id(out2)
                if doc_id:
                    _run_gdocs(["mutate", "append", doc_id, str(markdown_text)], timeout_sec=45)
                return {
                    "ok": True,
                    "doc_id": doc_id,
                    "url": f"https://docs.google.com/document/d/{doc_id}/edit" if doc_id else "",
                    "result": out2,
                }
            doc_id = extract_doc_id(out)
            return {
                "ok": True,
                "doc_id": doc_id,
                "url": f"https://docs.google.com/document/d/{doc_id}/edit" if doc_id else "",
                "result": out,
            }
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
    r = _run_gdocs(["mutate", "create", clean_title], timeout_sec=30)
    out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    if r.returncode != 0:
        return {"ok": False, "error": out[:1200]}
    doc_id = extract_doc_id(out)
    return {
        "ok": True,
        "doc_id": doc_id,
        "url": f"https://docs.google.com/document/d/{doc_id}/edit" if doc_id else "",
        "result": out,
    }


def append_doc(doc_id_or_url: str, text: str, tab: Optional[str] = None) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    if not str(text or ""):
        return {"ok": False, "error": "text is required."}
    args = ["mutate", "append", doc_id, str(text)]
    if tab:
        args.extend(["--tab", str(tab)])
    r = _run_gdocs(args, timeout_sec=45)
    out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    if r.returncode != 0:
        return {"ok": False, "error": out[:1200]}
    return {
        "ok": True,
        "doc_id": doc_id,
        "url": f"https://docs.google.com/document/d/{doc_id}/edit",
        "result": out or "Appended cleanly.",
    }


def sed_doc(
    doc_id_or_url: str,
    expressions: List[str],
    *,
    first: bool = False,
    case_insensitive: bool = False,
    tab: Optional[str] = None,
) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    exprs = [str(e).strip() for e in (expressions or []) if str(e).strip()]
    if not exprs:
        return {"ok": False, "error": "At least one sed expression is required."}
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".sed", encoding="utf-8", delete=False) as tf:
            tf.write("\n".join(exprs) + "\n")
            tmp_path = tf.name
        args = ["mutate", "sed", doc_id, "-f", tmp_path]
        if first:
            args.append("--first")
        if case_insensitive:
            args.append("-i")
        if tab:
            args.extend(["--tab", str(tab)])
        r = _run_gdocs(args, timeout_sec=60)
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        if r.returncode != 0:
            return {"ok": False, "error": out[:1200]}
        return {
            "ok": True,
            "doc_id": doc_id,
            "url": f"https://docs.google.com/document/d/{doc_id}/edit",
            "result": out or "Applied sed operations.",
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def sync_md_doc(doc_id_or_url: str, markdown_text: str, tab: Optional[str] = None) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
            tf.write(str(markdown_text or ""))
            tmp_path = tf.name
        args = ["mutate", "sync", doc_id, tmp_path]
        if tab:
            args.extend(["--tab", str(tab)])
        r = _run_gdocs(args, timeout_sec=60)
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        if r.returncode != 0:
            return {"ok": False, "error": out[:1200]}
        return {
            "ok": True,
            "doc_id": doc_id,
            "url": f"https://docs.google.com/document/d/{doc_id}/edit",
            "result": out or "Synced markdown to Google Doc.",
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def add_comment_doc(
    doc_id_or_url: str,
    text: str,
    quote: Optional[str] = None,
    tab: Optional[str] = None,
) -> Dict[str, Any]:
    doc_id = extract_doc_id(doc_id_or_url)
    if not doc_id:
        return {"ok": False, "error": "Invalid Google Docs ID or URL."}
    clean_text = str(text or "").strip()
    if not clean_text:
        return {"ok": False, "error": "Comment text is required."}
    args = ["mutate", "add-comment", doc_id, clean_text]
    if quote:
        args.extend(["--quote", str(quote)])
    if tab:
        args.extend(["--tab", str(tab)])
    r = _run_gdocs(args, timeout_sec=40)
    out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    if r.returncode != 0:
        return {"ok": False, "error": out[:1200]}
    return {
        "ok": True,
        "doc_id": doc_id,
        "url": f"https://docs.google.com/document/d/{doc_id}/edit",
        "result": out or "Comment added.",
    }


def execute_gdocs_op(payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    """Permission-gated dispatcher for /api/gdocs/exec."""
    t0 = time.monotonic()
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "JSON object payload required."}
    op = str(payload.get("op") or "").strip().lower()
    args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
    client_preset = str(payload.get("preset") or "review").strip().lower()
    if client_preset not in _PRESET_ORDER:
        client_preset = "review"
    user_approved = bool(payload.get("user_approved", False))
    allow_with_comments = bool(payload.get("allow_with_open_comments", False))

    if op in BLOCKED_OPS:
        _append_audit(op, str(args.get("doc_id") or ""), "denied", "hard_blocked", 0)
        return 403, {
            "ok": False,
            "status": "blocked_destructive",
            "error": f"Google Docs operation '{op}' is permanently blocked by bridge safety policy.",
        }

    if op not in READ_OPS and op not in MUTATE_OPS:
        return 400, {"ok": False, "error": f"Unsupported Google Docs op: {op}"}

    if client_preset == "off":
        return 403, {"ok": False, "status": "denied_by_policy", "error": "Google Docs tools are disabled (preset=off)."}

    if op in MUTATE_OPS:
        if client_preset == "readonly":
            return 403, {"ok": False, "status": "denied_by_policy", "error": f"'{op}' blocked in readonly mode."}
        if client_preset in ("review", "allowlist") and not user_approved:
            _append_audit(op, str(args.get("doc_id") or args.get("title") or ""), "denied", "approval_required", 0)
            return 403, {
                "ok": False,
                "status": "approval_required",
                "op": op,
                "error": f"Google Docs mutation '{op}' requires explicit user approval in {client_preset} mode.",
            }
        # Collaborative Review Protocol: warn before in-place mutation when open comments exist
        if op in ("sed", "sync_md") and args.get("doc_id") and not allow_with_comments:
            cc = check_open_comments(str(args.get("doc_id")))
            if cc.get("ok") and int(cc.get("open_comments") or 0) > 0:
                return 409, {
                    "ok": False,
                    "status": "open_comments_warning",
                    "op": op,
                    "open_comments": cc["open_comments"],
                    "preview": cc.get("preview") or [],
                    "error": f"Document has {cc['open_comments']} unresolved comment(s). Confirm allow_with_open_comments=true or add a comment / new tab instead.",
                }

    try:
        if op == "status":
            res = get_status()
        elif op == "search_docs":
            res = search_docs(str(args.get("query") or ""), int(args.get("max_results") or 20))
        elif op == "check_open_comments":
            res = check_open_comments(str(args.get("doc_id") or args.get("url") or ""))
        elif op == "read":
            res = read_doc(str(args.get("doc_id") or args.get("url") or ""), tab=args.get("tab"), comments=bool(args.get("comments", True)))
        elif op == "structure":
            res = structure_doc(str(args.get("doc_id") or args.get("url") or ""), tab=args.get("tab"))
        elif op == "list_tabs":
            res = list_tabs(str(args.get("doc_id") or args.get("url") or ""))
        elif op == "get_url":
            did = extract_doc_id(str(args.get("doc_id") or args.get("url") or ""))
            res = {"ok": bool(did), "doc_id": did, "url": f"https://docs.google.com/document/d/{did}/edit" if did else "", "error": "" if did else "Invalid doc_id"}
        elif op == "create":
            res = create_doc(str(args.get("title") or ""), markdown_text=args.get("markdown"))
        elif op == "append":
            res = append_doc(str(args.get("doc_id") or args.get("url") or ""), str(args.get("text") or ""), tab=args.get("tab"))
        elif op == "sed":
            exprs = args.get("expressions")
            if isinstance(exprs, str):
                exprs = [ln for ln in exprs.splitlines() if ln.strip()]
            res = sed_doc(
                str(args.get("doc_id") or args.get("url") or ""),
                exprs if isinstance(exprs, list) else [],
                first=bool(args.get("first", False)),
                case_insensitive=bool(args.get("case_insensitive", False)),
                tab=args.get("tab"),
            )
        elif op == "sync_md":
            res = sync_md_doc(str(args.get("doc_id") or args.get("url") or ""), str(args.get("markdown") or ""), tab=args.get("tab"))
        elif op == "add_comment":
            res = add_comment_doc(str(args.get("doc_id") or args.get("url") or ""), str(args.get("text") or ""), quote=args.get("quote"), tab=args.get("tab"))
        else:
            res = {"ok": False, "error": f"Unhandled op: {op}"}
    except subprocess.TimeoutExpired:
        res = {"ok": False, "error": f"gdocs CLI timed out during '{op}'."}
    except Exception as exc:
        res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    dur = int((time.monotonic() - t0) * 1000)
    target = str(res.get("doc_id") or args.get("doc_id") or args.get("title") or args.get("query") or "")
    _append_audit(op, target, "ok" if res.get("ok") else "error", client_preset if op in MUTATE_OPS else "auto_read", dur)
    res["op"] = op
    res["duration_ms"] = dur
    return (200 if res.get("ok") else 400), res
