"""
VertexWebConsole.py - VertexStudio Vállalati Web Prompt Konzol Modul
Kezeli az önálló csevegési session-öket, üzeneteket, compare módot,
fájlcsatolásokat, modellek közötti váltást, branch módot, egyedi system promptot,
csevegések közötti kereszt-hivatkozást (Cross-Session Reference),
Google AI Studio chatek közvetlen importálását és a Google Drive tallózást.
"""

import os
import sys
import json
import time
import uuid
import shutil
import re
import threading
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple, Set
from decimal import Decimal

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config") if os.path.exists(os.path.join(PACKAGE_ROOT, "Config")) else r"C:\Workspace\Config"
SWARM_SESSIONS_DIR = os.path.join(CONFIG_DIR, "SwarmSessions")
SESSIONS_DIR = os.path.join(CONFIG_DIR, "ConsoleSessions")
LEGACY_SESSIONS_DIR = os.path.join(CONFIG_DIR, "WebChatSessions")

os.makedirs(SESSIONS_DIR, exist_ok=True)
os.makedirs(SWARM_SESSIONS_DIR, exist_ok=True)

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

try:
    import VertexStateManager as state_manager
except ImportError:
    state_manager = None

def _migrate_legacy_sessions():
    """Automatikusan átmásolja és egyesíti a korábbi WebChatSessions csevegéseket a ConsoleSessions-be."""
    if os.path.exists(LEGACY_SESSIONS_DIR):
        try:
            for fname in os.listdir(LEGACY_SESSIONS_DIR):
                if fname.endswith(".json"):
                    src = os.path.join(LEGACY_SESSIONS_DIR, fname)
                    dst = os.path.join(SESSIONS_DIR, fname)
                    if not os.path.exists(dst):
                        shutil.copy2(src, dst)
                        print(f"[VertexWebConsole] Migrated legacy session: {fname}")
        except Exception as e:
            print(f"[VertexWebConsole] Warning during legacy migration: {e}")

_migrate_legacy_sessions()

_SESSION_FILE_LOCKS_GUARD = threading.Lock()
_SESSION_FILE_LOCKS: Dict[str, threading.RLock] = {}


def _get_session_lock(session_id: str) -> threading.RLock:
    """Visszaadja az adott session fájl műveleteihez tartozó reentráns zárat."""
    key = str(session_id or "_default")
    with _SESSION_FILE_LOCKS_GUARD:
        lock = _SESSION_FILE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _SESSION_FILE_LOCKS[key] = lock
        return lock


def _save_session_atomic(session_id: str, sess: Dict[str, Any]):
    """Biztonságos, szálbiztos és Windows-zár tűrő atomi fájlbaírás ideiglenes fájlon keresztül."""
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    target_file = os.path.join(SESSIONS_DIR, f"{session_id}.json")
    tmp_file = os.path.join(SESSIONS_DIR, f"{session_id}.json.tmp_{uuid.uuid4().hex[:6]}")
    lock = _get_session_lock(session_id)
    with lock:
        try:
            with open(tmp_file, "w", encoding="utf-8") as sf:
                json.dump(sess, sf, indent=2, ensure_ascii=False)
            last_err: Optional[Exception] = None
            for attempt in range(12):
                try:
                    os.replace(tmp_file, target_file)
                    last_err = None
                    break
                except (PermissionError, OSError) as exc:
                    last_err = exc
                    time.sleep(0.04 * (attempt + 1))
            if last_err is not None:
                raise last_err

            # Dual-write to SQLite WAL for atomic concurrency & transactional durability
            if state_manager:
                try:
                    state_manager.save_session_state(session_id, sess)
                except Exception:
                    pass
        except Exception as e:
            if os.path.exists(tmp_file):
                try:
                    os.remove(tmp_file)
                except Exception:
                    pass
            raise e

_ACTIVE_CHAT_JOBS_LOCK = threading.Lock()
_ACTIVE_CHAT_JOBS: Dict[str, Dict[str, Any]] = {}
_CURRENT_JOB_CTX = threading.local()


def get_active_chat_job(session_id: str) -> Optional[Dict[str, Any]]:
    """Visszaadja az adott chathez jelenleg futó aktív job adatait, ha van ilyen."""
    with _ACTIVE_CHAT_JOBS_LOCK:
        job = _ACTIVE_CHAT_JOBS.get(session_id)
        return dict(job) if job else None


def _acquire_chat_job(
    session_id: str,
    job_kind: str,
    mode: str = "standard",
    sw_session_id: Optional[str] = None
) -> Tuple[bool, Dict[str, Any]]:
    """
    Szálbiztosan lefoglalja az egyetlen aktív job slotot az adott chathez.
    Egy chathez egyszerre legfeljebb 1 aktív job tartozhat (swarm vagy standalone).
    Perzisztens lemezes állapotot is ellenőriz, hogy modul-újratöltés (hot-reload) esetén se indulhasson párhuzamos futás.
    """
    with _ACTIVE_CHAT_JOBS_LOCK:
        existing = _ACTIVE_CHAT_JOBS.get(session_id)
        if existing:
            return False, dict(existing)

        # Perzisztens lemezes ellenőrzés (hot-reload / importlib.reload védelem)
        fp = os.path.join(SESSIONS_DIR, f"{session_id}.json")
        if os.path.exists(fp):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    disk_sess = json.load(f)
                if disk_sess.get("async_running"):
                    sw_id = disk_sess.get("swarm_session_id")
                    is_really_active = False
                    if sw_id:
                        sw_fp = os.path.join(SWARM_SESSIONS_DIR, f"{sw_id}.json")
                        if os.path.exists(sw_fp):
                            try:
                                with open(sw_fp, "r", encoding="utf-8") as sf:
                                    sw_data = json.load(sf)
                                is_really_active = bool(sw_data.get("active") is True)
                            except Exception:
                                pass
                        if not is_really_active:
                            live_fp = os.path.join(CONFIG_DIR, "swarm_live_state.json")
                            if os.path.exists(live_fp):
                                try:
                                    with open(live_fp, "r", encoding="utf-8") as lf:
                                        live_data = json.load(lf)
                                    if live_data.get("session_id") == sw_id and live_data.get("active") is True:
                                        is_really_active = True
                                except Exception:
                                    pass
                    if is_really_active:
                        synthetic_existing = {
                            "job_id": "disk_recovered",
                            "session_id": session_id,
                            "kind": "swarm",
                            "mode": mode,
                            "swarm_session_id": sw_id,
                            "started_at": disk_sess.get("updated_at", "")
                        }
                        _ACTIVE_CHAT_JOBS[session_id] = synthetic_existing
                        return False, dict(synthetic_existing)
            except Exception:
                pass

        # SQLite WAL tranzakcionális zár ellenőrzés és lefoglalás
        if state_manager:
            try:
                acquired, lock_err = state_manager.acquire_job_lock(
                    session_id=session_id,
                    job_type=job_kind,
                    metadata={"mode": mode, "swarm_session_id": sw_session_id}
                )
                if not acquired:
                    synthetic_existing = {
                        "job_id": "sqlite_lock",
                        "session_id": session_id,
                        "kind": job_kind,
                        "mode": mode,
                        "swarm_session_id": sw_session_id,
                        "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "reason": lock_err
                    }
                    _ACTIVE_CHAT_JOBS[session_id] = synthetic_existing
                    return False, dict(synthetic_existing)
            except Exception:
                pass

        job_info = {
            "job_id": uuid.uuid4().hex[:12],
            "session_id": session_id,
            "kind": job_kind,
            "mode": mode,
            "swarm_session_id": sw_session_id,
            "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        _ACTIVE_CHAT_JOBS[session_id] = job_info
        return True, dict(job_info)


def _release_chat_job(session_id: str, job_id: Optional[str] = None) -> None:
    """Felszabadítja a chat aktív job slotját (csak ha a job_id egyezik, vagy nincs megadva)."""
    with _ACTIVE_CHAT_JOBS_LOCK:
        existing = _ACTIVE_CHAT_JOBS.get(session_id)
        if not existing:
            return
        if job_id is None or existing.get("job_id") == job_id:
            _ACTIVE_CHAT_JOBS.pop(session_id, None)
            if state_manager:
                try:
                    state_manager.release_job_lock(session_id)
                except Exception:
                    pass


def _handoff_chat_job() -> Optional[str]:
    """Jelzi, hogy az aktuális szálon futó job átadásra került egy háttérszálnak."""
    _CURRENT_JOB_CTX.handed_off = True
    return getattr(_CURRENT_JOB_CTX, "job_id", None)


def _build_already_running_error(session_id: str, existing: Dict[str, Any]) -> Dict[str, Any]:
    """Egységes hibaobjektum, ha már fut aktív job az adott chathez."""
    kind = existing.get("kind", "job")
    mode = existing.get("mode", "standard")
    started = existing.get("started_at", "")
    return {
        "error": f"Ehhez a chathez már fut egy aktív folyamat ({kind}, mód: {mode}, indult: {started}). Egyszerre csak 1 aktív job tartozhat egy chathez!",
        "already_running": True,
        "active_job": existing,
        "session_id": session_id
    }


def _single_chat_job(default_kind: str = "standalone"):
    """Dekorátor, amely garantálja, hogy egy chathez egyszerre legfeljebb 1 aktív job tartozzon."""
    def decorator(fn):
        def wrapper(*args, **kwargs):
            session_id = kwargs.get("session_id") if "session_id" in kwargs else (args[0] if args else "")
            if not session_id:
                return fn(*args, **kwargs)
            exec_mode = kwargs.get("execution_mode") or "standard"
            is_sw = exec_mode in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm")
            job_kind = "swarm" if is_sw else default_kind
            acquired, job_info = _acquire_chat_job(session_id=session_id, job_kind=job_kind, mode=exec_mode)
            if not acquired:
                return _build_already_running_error(session_id, job_info)
            job_id = job_info["job_id"]
            _CURRENT_JOB_CTX.job_id = job_id
            _CURRENT_JOB_CTX.handed_off = False
            try:
                return fn(*args, **kwargs)
            finally:
                if not getattr(_CURRENT_JOB_CTX, "handed_off", False):
                    _release_chat_job(session_id, job_id)
                _CURRENT_JOB_CTX.job_id = None
                _CURRENT_JOB_CTX.handed_off = False
        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper
    return decorator

def add_session_diagnostic(
    sess: Dict[str, Any],
    severity: str,
    source: str,
    title: str,
    message: str,
    details: Optional[str] = None,
    target_msg_id: Optional[str] = None,
    recoverable: bool = True
) -> Dict[str, Any]:
    """Rögzít egy lényeges, releváns diagnosztikai eseményt a csevegéshez (maximum 15 utolsó bejegyzés)."""
    if "diagnostics" not in sess or not isinstance(sess["diagnostics"], list):
        sess["diagnostics"] = []

    diag_id = f"diag_{int(time.time())}_{uuid.uuid4().hex[:4]}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    item = {
        "id": diag_id,
        "timestamp": now_str,
        "severity": severity,  # "error" | "warning"
        "source": source,      # "server" | "swarm_orchestrator" | "vertex_api" | "ast_gate" | "deploy"
        "title": title,
        "message": message,
        "details": details or "",
        "target_msg_id": target_msg_id,
        "recoverable": recoverable
    }
    filtered = [d for d in sess["diagnostics"] if not (d.get("title") == title and d.get("target_msg_id") == target_msg_id and d.get("severity") == severity)]
    filtered.insert(0, item)
    sess["diagnostics"] = filtered[:15]
    if severity == "error":
        sess["last_error"] = message
    return item

def dismiss_session_diagnostic(session_id: str, diag_id: Optional[str] = None) -> Dict[str, Any]:
    """Elrejt/töröl egy adott diagnosztikai bejegyzést vagy mindet a megadott sessionből."""
    sess = get_session(session_id)
    if "diagnostics" in sess and isinstance(sess["diagnostics"], list):
        if diag_id and diag_id != "all":
            sess["diagnostics"] = [d for d in sess["diagnostics"] if d.get("id") != diag_id]
            if not any(d.get("severity") == "error" for d in sess["diagnostics"]):
                sess["last_error"] = None
        else:
            sess["diagnostics"] = []
            sess["last_error"] = None
        _save_session_atomic(session_id, sess)
    return sess

def _approx_tokens(char_count: int) -> int:
    return max(0, round(char_count / 3.8))


def _estimate_attachment_tokens(
    raw_bytes: Optional[bytes] = None,
    local_path: Optional[str] = None,
    mime_type: str = "",
    size_bytes: int = 0,
    decoded_text: str = "",
    filename: str = "",
) -> int:
    """Pontosabb tokenbecslés csatolmányokhoz (szöveg, kép, PDF oldalszám + szöveg)."""
    if decoded_text:
        return max(1, _approx_tokens(len(decoded_text)))

    mime_l = (mime_type or "").lower()
    ext = os.path.splitext(filename or local_path or "")[1].lower()
    if mime_l.startswith("image/") or ext in _IMAGE_EXTS:
        return 258

    is_pdf = (mime_l == "application/pdf") or (ext == ".pdf")
    if is_pdf:
        try:
            import pymupdf
            doc = None
            if raw_bytes:
                doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
            elif local_path and os.path.isfile(local_path):
                doc = pymupdf.open(local_path)
            if doc is not None:
                pages = max(1, len(doc))
                txt_len = sum(len(pg.get_text() or "") for pg in doc)
                doc.close()
                return max(258 * pages, _approx_tokens(txt_len))
        except Exception:
            pass
        # Fallback ha nincs helyi PDF bájt: ~15 KB/oldal heurisztika a nyers bájt/4 helyett
        est_pages = max(1, round(max(0, size_bytes) / 15000)) if size_bytes > 0 else 2
        return min(25000, est_pages * 258)

    if local_path and os.path.isfile(local_path):
        try:
            return max(1, _estimate_file_content_tokens(local_path).get("approx_tokens", 0))
        except Exception:
            pass

    return max(258, _approx_tokens(size_bytes)) if size_bytes > 0 else 500


def _reconcile_drive_attachment_tokens(da: Dict[str, Any]) -> int:
    """Ha egy mentett PDF/kép csatolmány régi hibás (size_bytes/4) tokenszámmal lett elmentve, újraszámolja."""
    stored_tok = int(da.get("token_count") or 0)
    sz_b = int(da.get("size_bytes") or 0)
    mime_l = str(da.get("mime_type") or "").lower()
    name = str(da.get("name") or "")
    ext = os.path.splitext(name)[1].lower()
    local_path = str(da.get("local_path") or "").strip()

    if not local_path or not os.path.isfile(local_path):
        did = str(da.get("id") or "").strip()
        if did:
            for cand_dir in (
                os.path.join(CONFIG_DIR, "GDriveCache"),
                os.path.join(CONFIG_DIR, "VertexStudioCache", "InlineFiles"),
            ):
                if os.path.isdir(cand_dir):
                    for fn in os.listdir(cand_dir):
                        if did in fn or (name and fn.endswith(name)):
                            cand_p = os.path.join(cand_dir, fn)
                            if os.path.isfile(cand_p):
                                local_path = cand_p
                                break
                if local_path and os.path.isfile(local_path):
                    break

    is_pdf_or_img = (mime_l == "application/pdf") or (ext == ".pdf") or mime_l.startswith("image/") or (ext in _IMAGE_EXTS)
    if is_pdf_or_img:
        looks_like_raw_bytes_div4 = (sz_b > 5000) and (stored_tok <= 0 or abs(stored_tok - (sz_b / 3.9)) < max(500, sz_b * 0.08))
        if looks_like_raw_bytes_div4 or (local_path and os.path.isfile(local_path) and stored_tok > 10000):
            return _estimate_attachment_tokens(
                local_path=local_path if (local_path and os.path.isfile(local_path)) else None,
                mime_type=mime_l,
                size_bytes=sz_b,
                filename=name,
            )
    if stored_tok > 0:
        return stored_tok
    return _estimate_attachment_tokens(
        local_path=local_path if (local_path and os.path.isfile(local_path)) else None,
        mime_type=mime_l,
        size_bytes=sz_b,
        filename=name,
    )


def _extract_fenced_blocks(text: str) -> List[Dict[str, Any]]:
    """Kinyeri a markdown kódblokkokat pontosan ugyanazzal a szabállyal, mint a frontend artifact kinyerő."""
    if not text:
        return []
    lines = text.splitlines(keepends=True)
    results: List[Dict[str, Any]] = []
    offset = 0
    line_offsets: List[int] = []
    for ln in lines:
        line_offsets.append(offset)
        offset += len(ln)

    i = 0
    block_idx = 0
    while i < len(lines):
        raw_line = lines[i].rstrip("\r\n")
        m_open = re.match(r"^\s*(`{3,})\s*([A-Za-z0-9_.+\-]*)\s*$", raw_line)
        if not m_open:
            i += 1
            continue
        fence = m_open.group(1)
        start_pos = line_offsets[i]
        ctx_before = [l.rstrip("\r\n") for l in lines[max(0, i - 14):i]]
        i += 1
        code_lines: List[str] = []
        close_re = re.compile(r"^\s*" + ("`" * len(fence)) + r"\s*$")
        while i < len(lines):
            if close_re.match(lines[i].rstrip("\r\n")):
                i += 1
                break
            code_lines.append(lines[i].rstrip("\r\n"))
            i += 1
        end_pos = line_offsets[i] if i < len(lines) else offset
        code = "\n".join(code_lines).rstrip()
        if not code.strip():
            continue
        explicit_marker = any(
            re.search(r"\[ARTIFACT\]|(?:File|Fájl|Fájlnév|Filename|Save as|Mentés mint)\s*:|<artifact\b", l, re.I)
            for l in ctx_before
        )
        if not explicit_marker and len(code_lines) < 3 and len(code) < 120:
            continue
        results.append({
            "block_idx": block_idx,
            "start_pos": start_pos,
            "end_pos": end_pos,
            "code_len": len(code),
        })
        block_idx += 1
    return results


def _get_effective_message_text(m: Dict[str, Any], prefer_answer: bool = False) -> str:
    """Visszaadja az üzenet kontextusba kerülő szövegét, kihagyva a kizárt (excluded_artifacts) kódblokkokat."""
    if prefer_answer:
        txt = (m.get("answer_text") or m.get("text") or "").strip()
    else:
        txt = (m.get("text") or m.get("answer_text") or "").strip()
    excl = set()
    for x in (m.get("excluded_artifacts") or []):
        try:
            excl.add(int(x))
        except Exception:
            pass
    if not txt or not excl:
        return txt
    blocks = _extract_fenced_blocks(txt)
    if not blocks:
        return txt
    out_parts: List[str] = []
    cursor = 0
    for b in blocks:
        if b["block_idx"] in excl:
            out_parts.append(txt[cursor:b["start_pos"]])
            out_parts.append(f"[Excluded artifact #{b['block_idx'] + 1}]\n")
            cursor = b["end_pos"]
    out_parts.append(txt[cursor:])
    return "".join(out_parts).strip()

def _calculate_session_context_tokens(sess: Dict[str, Any]) -> int:
    """
    Kiszámítja a teljes csevegés kontextusának valós, pontos Gemini token-számát.
    Gyorsítótárazza az eredményt (_cached_context_tokens), és a Vertex AI count_tokens API-t
    használja a felhős AI Studio-val 100%-os egyezés biztosítására.
    """
    # Ha a csevegéshez elérhető a Google AI Studio által rögzített hivatalos token-statisztika:
    ai_st = sess.get("aistudio_stats")
    if ai_st and ai_st.get("total_tokens"):
        return int(ai_st["total_tokens"])

    msgs = sess.get("messages", [])
    if not msgs:
        return 0

    up_at = sess.get("updated_at")
    if up_at and sess.get("_cached_context_tokens") and sess.get("_cached_updated_at") == up_at:
        return int(sess["_cached_context_tokens"])

    contents = []
    custom_sys = (sess.get("custom_system_prompt") or "").strip()
    if custom_sys:
        contents.append({"role": "user", "parts": [{"text": custom_sys}]})

    att_tokens = 0
    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
    for m in msgs:
        role = "user" if m.get("role") == "user" else "model"
        txt = _get_effective_message_text(m)
        th_txt = (m.get("thought_text") or "").strip() if role == "model" else ""
        full_m_txt = f"{th_txt}\n{txt}".strip() if th_txt else txt
        if full_m_txt:
            contents.append({"role": role, "parts": [{"text": full_m_txt}]})
        for att in (m.get("attachments") or []):
            if att and os.path.splitext(str(att).strip())[1].lower() in image_exts:
                att_tokens += 258
        for da in (m.get("drive_attachments") or []):
            att_tokens += int(da.get("token_count") or 0)

    if not contents and att_tokens == 0:
        return 0

    model = sess.get("current_model") or "gemini-4-neon"
    try:
        import VertexAiMcpBridge as bridge
        client = bridge.get_client()
        res = client.models.count_tokens(model=model, contents=contents) if contents else None
        cnt = int(res.total_tokens if res else 0) + att_tokens
        sess["_cached_context_tokens"] = cnt
        sess["_cached_updated_at"] = up_at
        return cnt
    except Exception:
        total_chars = sum(len(p["parts"][0]["text"]) for p in contents)
        fallback_cnt = _approx_tokens(total_chars) + att_tokens
        sess["_cached_context_tokens"] = fallback_cnt
        sess["_cached_updated_at"] = up_at
        return fallback_cnt

_CONSOLE_LIST_META_CACHE_LOCK = threading.Lock()
_CONSOLE_LIST_META_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def list_sessions(limit: int = 100) -> List[Dict[str, Any]]:
    """Listázza a mentett web konzolos csevegéseket időrendben csökkenően (mtime-alapú gyorsítótárral)."""
    _migrate_legacy_sessions()
    sessions = []
    if not os.path.exists(SESSIONS_DIR):
        return []

    for fname in os.listdir(SESSIONS_DIR):
        if fname.endswith(".json") and not fname.endswith(".tmp"):
            fp = os.path.join(SESSIONS_DIR, fname)
            try:
                mtime = os.path.getmtime(fp)
                cached_entry = None
                with _CONSOLE_LIST_META_CACHE_LOCK:
                    cached = _CONSOLE_LIST_META_CACHE.get(fp)
                    if cached and cached[0] == mtime:
                        cached_entry = dict(cached[1])

                if cached_entry is not None:
                    sess_id_val = cached_entry["session_id"]
                    active_job = get_active_chat_job(sess_id_val)
                    cached_entry["async_running"] = bool(cached_entry.get("_file_async_running")) or bool(active_job)
                    cached_entry["swarm_session_id"] = cached_entry.get("_file_swarm_session_id") or (active_job.get("swarm_session_id") if active_job else None)
                    sessions.append(cached_entry)
                    continue

                with open(fp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    msgs = data.get("messages", [])
                    tot_tok = (
                        data.get("aggregated_stats", {}).get("total_tokens")
                        or data.get("_cached_context_tokens")
                        or sum(m.get("tokens", {}).get("total", 0) for m in msgs)
                        or _approx_tokens(sum(len((m.get("text") or m.get("answer_text") or "")) for m in msgs))
                    )
                    diags = data.get("diagnostics", [])
                    has_err = any(d.get("severity") == "error" for d in diags) or bool(data.get("last_error"))
                    warn_cnt = sum(1 for d in diags if d.get("severity") == "warning")
                    err_cnt = sum(1 for d in diags if d.get("severity") == "error")

                    att_count = 0
                    att_tokens = 0
                    att_names = []
                    for m in msgs:
                        for a in (m.get("attachments") or []):
                            if a and str(a).strip():
                                att_count += 1
                                aname = os.path.basename(str(a))
                                if aname not in att_names:
                                    att_names.append(aname)
                                ap = str(a).strip()
                                if os.path.exists(ap):
                                    att_tokens += _approx_tokens(os.path.getsize(ap))
                                else:
                                    att_tokens += 500
                        for da in (m.get("drive_attachments") or []):
                            att_count += 1
                            daname = str(da.get("name") or "Drive file")
                            if daname not in att_names:
                                att_names.append(daname)
                            att_tokens += _reconcile_drive_attachment_tokens(da)

                    sess_id_val = data.get("session_id", fname.replace(".json", ""))
                    base_meta = {
                        "session_id": sess_id_val,
                        "title": data.get("title", "Untitled chat"),
                        "created_at": data.get("created_at", ""),
                        "updated_at": data.get("updated_at", ""),
                        "message_count": len(msgs),
                        "total_tokens": tot_tok,
                        "attachment_count": att_count,
                        "attachment_tokens": att_tokens,
                        "attachment_names": att_names[:5],
                        "current_model": data.get("current_model", "gemini-4-neon"),
                        "current_thinking_level": data.get("current_thinking_level", "HIGH"),
                        "custom_system_prompt": data.get("custom_system_prompt", None),
                        "source": data.get("source", None),
                        "imported_from": data.get("imported_from", None),
                        "imported_vertex_dataset": data.get("imported_vertex_dataset", None),
                        "_file_async_running": bool(data.get("async_running")),
                        "_file_swarm_session_id": data.get("swarm_session_id"),
                        "has_error": has_err,
                        "error_count": err_cnt,
                        "warning_count": warn_cnt,
                        "last_error": data.get("last_error", None)
                    }
                    with _CONSOLE_LIST_META_CACHE_LOCK:
                        _CONSOLE_LIST_META_CACHE[fp] = (mtime, base_meta)
                        if len(_CONSOLE_LIST_META_CACHE) > 500:
                            for k in list(_CONSOLE_LIST_META_CACHE.keys())[:100]:
                                _CONSOLE_LIST_META_CACHE.pop(k, None)

                    active_job = get_active_chat_job(sess_id_val)
                    entry = dict(base_meta)
                    entry["async_running"] = bool(base_meta["_file_async_running"]) or bool(active_job)
                    entry["swarm_session_id"] = base_meta["_file_swarm_session_id"] or (active_job.get("swarm_session_id") if active_job else None)
                    sessions.append(entry)
            except Exception as e:
                print(f"[VertexWebConsole] Error reading session file ({fname}): {e}")

    sessions.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
    return sessions[:limit]

def _load_swarm_state_json(sw_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Betölt egy SwarmSession JSON-t a SWARM_SESSIONS_DIR vagy swarm_live_state.json fájlból."""
    if not sw_id:
        return None
    sw_fp = os.path.join(SWARM_SESSIONS_DIR, f"{sw_id}.json")
    if os.path.exists(sw_fp):
        try:
            with open(sw_fp, "r", encoding="utf-8") as sf:
                return json.load(sf)
        except Exception:
            pass
    live_fp = os.path.join(CONFIG_DIR, "swarm_live_state.json")
    if os.path.exists(live_fp):
        try:
            with open(live_fp, "r", encoding="utf-8") as lf:
                ldata = json.load(lf)
                if ldata.get("session_id") == sw_id:
                    return ldata
        except Exception:
            pass
    return None


def _format_swarm_thoughts(thoughts_list: Any) -> str:
    """Egységesen formázza a Swarm gondolatnaplót a chat buborékhoz."""
    if not isinstance(thoughts_list, list):
        return ""
    parts = []
    for t in thoughts_list:
        if isinstance(t, dict) and (t.get("text") or t.get("agent")):
            parts.append(f"[{t.get('agent', 'Ágens')}]: {t.get('text', '')}")
    return "\n\n".join(parts)


def _find_unlinked_swarm_for_session(session_id: str, sess: Dict[str, Any]) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Megkeresi az utolsó user-üzenethez tartozó, de a chatbe még be nem emelt kész Swarm futást."""
    msgs = sess.get("messages") or []
    if not msgs or msgs[-1].get("role") != "user" or not os.path.exists(SWARM_SESSIONS_DIR):
        return None, None

    last_user = msgs[-1]
    last_user_ts = str(last_user.get("timestamp") or "")
    last_user_goal = (last_user.get("text") or "").strip()
    linked_ids = {m.get("swarm_session_id") for m in msgs if m.get("swarm_session_id")}
    deleted_ids = set(sess.get("deleted_swarm_ids") or [])

    last_epoch = 0.0
    if last_user_ts:
        try:
            last_epoch = datetime.strptime(last_user_ts, "%Y-%m-%d %H:%M:%S").timestamp()
        except Exception:
            last_epoch = 0.0

    best_match: Tuple[float, Optional[str], Optional[Dict[str, Any]]] = (-1.0, None, None)
    for fname in os.listdir(SWARM_SESSIONS_DIR):
        if not fname.endswith(".json") or fname.endswith(".tmp"):
            continue
        sw_id = fname[:-5]
        if sw_id in linked_ids or sw_id in deleted_ids:
            continue
        if f"_{session_id}_" not in sw_id and not sw_id.endswith(f"_{session_id}"):
            # Engedélyezzük conversation_id alapú egyezést is gyors fájlnév-előszűrés helyett csak ha szükséges
            pass
        fp_sw = os.path.join(SWARM_SESSIONS_DIR, fname)
        try:
            with open(fp_sw, "r", encoding="utf-8") as sf:
                sw_data = json.load(sf)
        except Exception:
            continue

        if sw_data.get("conversation_id") != session_id:
            continue
        if sw_data.get("active") is not False:
            continue

        sw_goal = (sw_data.get("goal") or "").strip()
        sw_start = str(sw_data.get("start_time") or "")
        sw_epoch = 0.0
        if sw_start:
            try:
                sw_epoch = datetime.strptime(sw_start, "%Y-%m-%d %H:%M:%S").timestamp()
            except Exception:
                sw_epoch = 0.0
        if sw_epoch <= 0.0:
            try:
                sw_epoch = float(sw_id.rsplit("_", 1)[-1])
            except Exception:
                sw_epoch = os.path.getmtime(fp_sw)

        time_ok = (last_epoch <= 0.0) or (sw_epoch >= last_epoch - 10.0)
        goal_ok = bool(last_user_goal and sw_goal and sw_goal == last_user_goal)
        if not (time_ok and (goal_ok or sw_epoch >= last_epoch - 10.0)):
            continue
        if sw_epoch > best_match[0]:
            best_match = (sw_epoch, sw_id, sw_data)

    return best_match[1], best_match[2]


def _build_recovered_swarm_ai_msg(sw_id: str, sw_data: Dict[str, Any]) -> Tuple[Dict[str, Any], bool, str]:
    """Összeállítja a chatbe menthető AI üzenetet egy lefutott/megszakadt SwarmSession adataiból."""
    raw_mode = str(sw_data.get("mode") or sw_id.split("_", 1)[0] or "swarm").lower()
    if raw_mode == "patch" and sw_id.startswith("coding_v2_"):
        raw_mode = "coding_v2"
    elif sw_id.startswith("auto_orchestrator_"):
        raw_mode = "auto_orchestrator"
    elif sw_id.startswith("ensemble_audit_"):
        raw_mode = "ensemble_audit"
    elif sw_id.startswith("pa_yaml_audit_"):
        raw_mode = "pa_yaml_audit"
    elif raw_mode == "patch" and sw_id.startswith("coding_"):
        raw_mode = "coding"
    run_ctx = sw_data.get("run_context") or {}
    if run_ctx.get("mode") and raw_mode == "swarm":
        raw_mode = str(run_ctx.get("mode")).lower()

    nodes = sw_data.get("nodes") or []
    best_output = (sw_data.get("final_blueprint") or sw_data.get("patched_code") or "").strip()
    if not best_output and nodes:
        for n in reversed(nodes):
            out = str(n.get("output") or "").strip()
            if out and n.get("status") == "COMPLETED":
                best_output = out
                break

    has_failed = (
        any(n.get("status") in ("FAILED", "RUNNING") for n in nodes)
        or "Megszak" in str(sw_data.get("current_phase_name", ""))
        or (bool(sw_data.get("error")) and not best_output)
    )

    tot_tok = int(sw_data.get("total_tokens") or 0) or sum(int(n.get("tokens") or 0) for n in nodes)
    tot_cost = float(sw_data.get("total_cost_usd") or 0.0) or round(sum(float(n.get("cost_usd") or 0.0) for n in nodes), 6)
    thoughts_txt = _format_swarm_thoughts(sw_data.get("thoughts_log"))

    if has_failed and not best_output:
        phase_err = sw_data.get("last_error") or sw_data.get("error") or sw_data.get("current_phase_name") or "Hiba történt a generálás során"
        answer_text = f"⚠️ **A Swarm futás leállt:** {phase_err}."
        if not thoughts_txt:
            thoughts_txt = f"Swarm állapot: {sw_data.get('current_phase_name', phase_err)}"
    else:
        answer_text = best_output or f"⚠️ **A Swarm futás lezárult, de nem generált kimenetet ({sw_id}).**"

    ai_msg: Dict[str, Any] = {
        "id": f"msg_{int(time.time()*1000)+1}_{uuid.uuid4().hex[:4]}",
        "role": "model",
        "model": f"swarm-{raw_mode}",
        "thinking_level": str((nodes[-1].get("thinking_level") if nodes else None) or "HIGH"),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "thought_text": thoughts_txt,
        "answer_text": answer_text,
        "tokens": {"prompt": 0, "candidate": tot_tok, "total": tot_tok},
        "cost_usd": tot_cost,
        "execution_mode": raw_mode,
        "debate_rounds": sw_data.get("debate_rounds") or [],
        "swarm_session_id": sw_id,
    }
    return ai_msg, has_failed, str(sw_data.get("current_phase_name", "Ismeretlen megszakadás"))


def get_session(session_id: str) -> Dict[str, Any]:
    """Betölt egy adott csevegési session-t annak üzeneteivel és aggregált statisztikáival."""
    fp = os.path.join(SESSIONS_DIR, f"{session_id}.json")
    if not os.path.exists(fp) and os.path.exists(LEGACY_SESSIONS_DIR):
        leg_fp = os.path.join(LEGACY_SESSIONS_DIR, f"{session_id}.json")
        if os.path.exists(leg_fp):
            shutil.copy2(leg_fp, fp)

    if not os.path.exists(fp) and state_manager:
        sql_sess = state_manager.load_session_state(session_id)
        if sql_sess:
            return sql_sess

    if os.path.exists(fp):
        try:
            with _get_session_lock(session_id):
                with open(fp, "r", encoding="utf-8") as f:
                    sess = json.load(f)
                msgs = sess.get("messages", [])
                active_job = get_active_chat_job(session_id)

                if active_job:
                    # A háttérszál még dolgozik (pl. épp zárja le a kimenetet és menti a chatet) — NE írjuk felül korán!
                    is_async_swarm_job = (active_job.get("kind") == "swarm") or bool(active_job.get("swarm_session_id"))
                    sess["async_running"] = is_async_swarm_job
                    if is_async_swarm_job and active_job.get("swarm_session_id"):
                        sess["swarm_session_id"] = active_job.get("swarm_session_id")
                else:
                    sw_id = sess.get("swarm_session_id") if sess.get("async_running") else None
                    sw_data = _load_swarm_state_json(sw_id) if sw_id else None

                    if not sw_id and msgs and msgs[-1].get("role") == "user":
                        sw_id, sw_data = _find_unlinked_swarm_for_session(session_id, sess)

                    if sw_id and sw_data and sw_data.get("active") is False:
                        deleted_ids = set(sess.get("deleted_swarm_ids") or [])
                        if sw_id not in deleted_ids:
                            recovered_msg, has_failed, phase_label = _build_recovered_swarm_ai_msg(sw_id, sw_data)
                            last_user_idx = -1
                            for idx in range(len(msgs) - 1, -1, -1):
                                if msgs[idx].get("role") == "user":
                                    last_user_idx = idx
                                    break

                            target_m = None
                            for m in reversed(msgs[last_user_idx + 1:] if last_user_idx >= 0 else msgs):
                                if m.get("role") == "model" and (m.get("swarm_session_id") == sw_id or not (m.get("answer_text") or "").strip()):
                                    target_m = m
                                    break

                            already_linked_elsewhere = (
                                any(m.get("swarm_session_id") == sw_id for m in msgs)
                                or any((m.get("compare_data") or {}).get("swarm_session_id") == sw_id for m in msgs)
                            )
                            is_compare_swarm = str(sw_id or "").startswith("sw_cmp_")
                            if target_m is not None and not is_compare_swarm:
                                existing_ans = str(target_m.get("answer_text") or "").strip()
                                if not existing_ans or existing_ans.startswith("⚠️"):
                                    target_m["answer_text"] = recovered_msg["answer_text"]
                                if not str(target_m.get("thought_text") or "").strip():
                                    target_m["thought_text"] = recovered_msg["thought_text"]
                                if not target_m.get("tokens", {}).get("total"):
                                    target_m["tokens"] = recovered_msg["tokens"]
                                if not target_m.get("cost_usd"):
                                    target_m["cost_usd"] = recovered_msg["cost_usd"]
                                if not target_m.get("debate_rounds") and recovered_msg["debate_rounds"]:
                                    target_m["debate_rounds"] = recovered_msg["debate_rounds"]
                                target_m["swarm_session_id"] = sw_id
                                diag_target_id = target_m.get("id")
                                if has_failed and not any(d.get("details", "").endswith(sw_id) for d in (sess.get("diagnostics") or [])):
                                    add_session_diagnostic(
                                        sess,
                                        severity="error",
                                        source="swarm_orchestrator",
                                        title="Swarm folyamat megszakadt",
                                        message=phase_label,
                                        details=f"A swarm folyamat ({sw_id}) leállt: {sw_id}",
                                        target_msg_id=diag_target_id,
                                        recoverable=True
                                    )
                            elif not already_linked_elsewhere and not is_compare_swarm:
                                msgs.append(recovered_msg)
                                sess["messages"] = msgs
                                diag_target_id = recovered_msg["id"]
                                if has_failed and not any(d.get("details", "").endswith(sw_id) for d in (sess.get("diagnostics") or [])):
                                    add_session_diagnostic(
                                        sess,
                                        severity="error",
                                        source="swarm_orchestrator",
                                        title="Swarm folyamat megszakadt",
                                        message=phase_label,
                                        details=f"A swarm folyamat ({sw_id}) leállt: {sw_id}",
                                        target_msg_id=diag_target_id,
                                        recoverable=True
                                    )

                            sess["async_running"] = False
                            sess["swarm_session_id"] = None if already_linked_elsewhere and target_m is None else sw_id
                            sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            _save_session_atomic(session_id, sess)
                        elif sess.get("async_running"):
                            sess["async_running"] = False
                            sess["swarm_session_id"] = None
                            _save_session_atomic(session_id, sess)
                    elif sess.get("async_running") and not sw_data:
                        # Árva async_running jelző, amihez nincs futó job sem Swarm fájl
                        sess["async_running"] = False
                        _save_session_atomic(session_id, sess)

                # Token aggregáció
                p_tok = sum(m.get("tokens", {}).get("prompt", 0) or m.get("aistudio_token_count", 0) for m in msgs)
                c_tok = sum(m.get("tokens", {}).get("candidate", 0) for m in msgs)
                th_tok = sum(m.get("tokens", {}).get("thoughts", 0) for m in msgs)
                cost = sum(m.get("cost_usd", 0.0) for m in msgs)

                # Compare tokenek hozzáadása ha vannak
                for m in msgs:
                    cmp = m.get("compare_data")
                    if cmp:
                        p_tok += cmp.get("tokens", {}).get("prompt", 0)
                        c_tok += cmp.get("tokens", {}).get("candidate", 0)
                        th_tok += cmp.get("tokens", {}).get("thoughts", 0)
                        cost += cmp.get("cost_usd", 0.0)

                # Valós kontextus méret (megegyezik a Google AI Studio-val és a token lebontóval!)
                context_tokens = _calculate_session_context_tokens(sess)

                # Üzenet- és csatolmány-szintű token részletezés gazdagítása a timeline felülethez
                total_att_count = 0
                total_att_tokens = 0
                for m in msgs:
                    txt = (m.get("text") or m.get("answer_text") or "").strip()
                    th_txt = (m.get("thought_text") or "").strip()
                    m_tok = m.get("tokens", {}).get("total") or (_approx_tokens(len(txt)) + _approx_tokens(len(th_txt)))
                    m["approx_tokens"] = m_tok

                    att_list = []
                    for att in (m.get("attachments") or []):
                        if att and str(att).strip():
                            att_path = str(att).strip()
                            att_name = os.path.basename(att_path)
                            att_exists = os.path.exists(att_path)
                            att_size = os.path.getsize(att_path) if att_exists else 0
                            att_tok = _approx_tokens(att_size) if att_exists else 500
                            att_list.append({
                                "name": att_name,
                                "path": att_path,
                                "is_drive": False,
                                "size_kb": round(att_size / 1024, 1) if att_exists else 0,
                                "tokens": att_tok,
                                "exists": att_exists
                            })
                            total_att_count += 1
                            total_att_tokens += att_tok
                    for da in (m.get("drive_attachments") or []):
                        d_name = str(da.get("name") or f"Drive_{da.get('id', '')}")
                        d_tok = _reconcile_drive_attachment_tokens(da)
                        sz_bytes = int(da.get("size_bytes") or 0)
                        att_list.append({
                            "name": d_name,
                            "path": f"gdrive://{da.get('id', '')}",
                            "is_drive": True,
                            "drive_id": str(da.get("id", "")),
                            "chunk_idx": da.get("chunk_idx"),
                            "size_kb": da.get("size_kb") or round(sz_bytes / 1024, 1),
                            "tokens": d_tok,
                            "exists": True
                        })
                        total_att_count += 1
                        total_att_tokens += d_tok
                    m["attachment_details"] = att_list

                ai_st = sess.get("aistudio_stats") or {}
                sess["aggregated_stats"] = {
                    "context_tokens": context_tokens,
                    "total_tokens": context_tokens,
                    "input_tokens": ai_st.get("input_tokens", p_tok),
                    "output_tokens": ai_st.get("output_tokens", c_tok + th_tok),
                    "system_tokens": ai_st.get("system_tokens", 0),
                    "drive_attachment_tokens": ai_st.get("user_att_tok", 0),
                    "attachment_count": total_att_count,
                    "attachment_tokens": total_att_tokens,
                    "billed_tokens": p_tok + c_tok + th_tok,
                    "prompt_tokens": p_tok,
                    "candidate_tokens": c_tok,
                    "thoughts_tokens": th_tok,
                    "cost_usd": round(cost, 4),
                    "message_count": len(msgs)
                }
                sess["has_precompact_backup"] = bool(_find_latest_precompact_backup(session_id))
                return sess
        except Exception as e:
            print(f"[VertexWebConsole] Hiba a session betöltésekor: {e}")
            if 'sess' in locals() and isinstance(sess, dict) and sess.get("messages"):
                return sess
            # Zero Silent Wipe védelem: Sérült session biztonsági mentése, soha nem veszítünk adatot!
            try:
                import shutil
                corrupt_backup = f"{fp}.corrupt_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak"
                shutil.copy2(fp, corrupt_backup)
                print(f"[VertexWebConsole] [Zero-Wipe Guard] Sérült session archiválva: {corrupt_backup}")
            except Exception as b_err:
                print(f"[VertexWebConsole] Nem sikerült a sérült session mentése: {b_err}")

            # Automatikus helyreállítás a legfrissebb érvényes mentésből:
            try:
                bak_files = [f for f in os.listdir(SESSIONS_DIR) if f.startswith(f"{session_id}.json.corrupt_") and f.endswith(".bak")]
                if bak_files:
                    bak_files.sort(reverse=True)
                    latest_bak = os.path.join(SESSIONS_DIR, bak_files[0])
                    with open(latest_bak, "r", encoding="utf-8") as bf:
                        recovered = json.load(bf)
                        if recovered and recovered.get("messages"):
                            print(f"[VertexWebConsole] Sikeres automatikus helyreállítás backupból: {latest_bak}")
                            return recovered
            except Exception as rec_err:
                print(f"[VertexWebConsole] Nem sikerült az automatikus helyreállítás: {rec_err}")

    # Ha nem létezik, létrehozunk egy új üreset
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_sess = {
        "session_id": session_id,
        "title": "Új beszélgetés",
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": "gemini-4-neon",
        "current_thinking_level": "HIGH",
        "custom_system_prompt": None,
        "messages": [],
        "aggregated_stats": {
            "prompt_tokens": 0,
            "candidate_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "message_count": 0
        }
    }
    _save_session_atomic(session_id, new_sess)
    return new_sess

def create_new_session(
    title: Optional[str] = None,
    model: str = "gemini-4-neon",
    thinking_level: str = "HIGH",
    custom_system_prompt: Optional[str] = None,
    session_id: Optional[str] = None,
    initial_model: Optional[str] = None,
    **kwargs
) -> Dict[str, Any]:
    """Új üres beszélgetést hoz létre egyedi azonosítóval."""
    now = datetime.now()
    sid = session_id or f"web_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    chosen_model = initial_model or model or "gemini-4-neon"

    sess = {
        "session_id": sid,
        "title": title or "Új beszélgetés",
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": chosen_model,
        "current_thinking_level": thinking_level,
        "custom_system_prompt": custom_system_prompt,
        "messages": [],
        "aggregated_stats": {
            "prompt_tokens": 0,
            "candidate_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "message_count": 0
        }
    }
    _save_session_atomic(sid, sess)
    return sess

def clear_all_sessions() -> int:
    r"""
    Biztonságosan törli az összes mentett web konzolos csevegést a ConsoleSessions és WebChatSessions mappákból.
    SZIGORÚ BIZTONSÁGI VÉDELEM:
    - Nem töröl semmit a C:\Users\User\.gemini\antigravity\brain könyvtárból!
    - Nem töröl semmit a Google Drive felhőből vagy a helyi Drive mappákból!
    - Előtte automatikus zip biztonsági másolatot készít a Config/Backups mappába!
    """
    del_count = 0
    backup_dir = os.path.join(CONFIG_DIR, "Backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = os.path.join(backup_dir, f"ConsoleSessions_auto_backup_{ts}.zip")

    target_dirs = [SESSIONS_DIR, LEGACY_SESSIONS_DIR]
    try:
        import zipfile
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for d in target_dirs:
                if os.path.exists(d):
                    for fn in os.listdir(d):
                        if fn.endswith(".json"):
                            fp_sub = os.path.join(d, fn)
                            z.write(fp_sub, arcname=f"{os.path.basename(d)}/{fn}")
    except Exception as e:
        print(f"[VertexWebConsole] Backup warning before clear_all: {e}")

    for d in target_dirs:
        if os.path.exists(d):
            for fn in os.listdir(d):
                if fn.endswith(".json") or ".json.tmp" in fn:
                    fp_sub = os.path.join(d, fn)
                    try:
                        os.remove(fp_sub)
                        del_count += 1
                    except Exception as e:
                        print(f"[VertexWebConsole] Hiba a csevegés törlésekor ({fp_sub}): {e}")
    return del_count

def delete_session(session_id: str) -> bool:
    """Töröl egy csevegési munkamenetet lemezről mind a ConsoleSessions, mind a WebChatSessions könyvtárakból."""
    clean_id = session_id.replace(".json", "")
    deleted = False
    candidate_dirs = [
        SESSIONS_DIR,
        LEGACY_SESSIONS_DIR,
        r"C:\Workspace\Config\ConsoleSessions",
        r"C:\Workspace\Config\WebChatSessions"
    ]
    for d in candidate_dirs:
        if os.path.exists(d):
            for fname in [f"{clean_id}.json", f"{session_id}.json", session_id]:
                fp = os.path.join(d, fname)
                if os.path.exists(fp):
                    try:
                        os.remove(fp)
                        deleted = True
                        print(f"[VertexWebConsole] Törölve: {fp}")
                    except Exception as e:
                        print(f"[VertexWebConsole] Hiba a törléskor ({fp}): {e}")
    return deleted

def rename_session(session_id: str, new_title: str) -> Dict[str, Any]:
    """Átnevezi az adott csevegési munkamenetet."""
    sess = get_session(session_id)
    clean_title = new_title.strip() if new_title and new_title.strip() else "Új beszélgetés"
    sess["title"] = clean_title
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)
    return get_session(session_id)

def generate_session_title(session_id: str, prompt: Optional[str] = None) -> Dict[str, Any]:
    """
    Intelligens, kontextus-alapú címet generál a csevegéshez Vertex AI (Gemini) segítségével.
    Ha a cím sikeresen elkészült, elmenti a sessionbe és frissített session adatokkal tér vissza.
    """
    sess = get_session(session_id)
    msgs = sess.get("messages", [])

    sample_text = (prompt or "").strip()
    first_model_text = ""
    att_names = []

    if not sample_text and msgs:
        for m in msgs:
            if m.get("role") == "user" and not sample_text:
                sample_text = (m.get("text") or "").strip()
                for a in (m.get("attachments") or []):
                    att_names.append(os.path.basename(str(a)))
                for da in (m.get("drive_attachments") or []):
                    att_names.append(str(da.get("name") or "Drive fájl"))
            elif m.get("role") == "model" and not first_model_text:
                first_model_text = (m.get("answer_text") or m.get("text") or "").strip()[:400]

    if not sample_text:
        return sess

    context_str = f"Felhasználó kérdése / feladata: {sample_text[:500]}"
    if att_names:
        context_str += f"\nCsatolt dokumentumok: {', '.join(att_names[:3])}"
    if first_model_text:
        context_str += f"\nKezdő válasz részlet: {first_model_text[:300]}"

    generated_title = None
    try:
        import VertexAiMcpBridge as bridge
        client = bridge.get_client()
        title_prompt = (
            "Feladatod, hogy a megadott beszélgetési kontextus alapján generálj egy rendkívül tömör, kifejező, "
            "lényegretörő magyar nyelvű címet (maximum 3-6 szó, legfeljebb 40 karakter).\n"
            "Kizárólag a tiszta címet add vissza! Tilos idézőjelet, pontot a végén, markdown csillagokat vagy bevezető szöveget tenned hozzá!\n\n"
            f"Kontextus:\n{context_str}\n\nCím:"
        )
        target_model = bridge.resolve_model_name("gemini-3.5-flash-lite")
        try:
            res = client.models.generate_content(
                model=target_model,
                contents=title_prompt
            )
            raw_text = res.text.strip() if res and res.text else ""
        except Exception:
            target_model = sess.get("current_model") or "gemini-3.8-flash"
            res = client.models.generate_content(
                model=target_model,
                contents=title_prompt
            )
            raw_text = res.text.strip() if res and res.text else ""

        if raw_text:
            clean = raw_text.replace('"', '').replace("'", '').replace("`", "").replace("*", "").strip().rstrip(".!?")
            if "\n" in clean:
                clean = clean.split("\n")[0].strip()
            if len(clean) > 48:
                clean = clean[:45] + "..."
            if len(clean) >= 3:
                generated_title = clean
    except Exception as e:
        print(f"[VertexWebConsole] Címgenerálás Vertex API hiba: {e}")

    if not generated_title:
        clean_p = sample_text.split("\n")[0].strip().rstrip(".!?")
        clean_p = " ".join(clean_p.split())
        if len(clean_p) > 38:
            cut = clean_p[:38]
            last_space = cut.rfind(" ")
            if last_space > 15:
                generated_title = cut[:last_space] + "..."
            else:
                generated_title = cut + "..."
        else:
            generated_title = clean_p if clean_p else "Új beszélgetés"

    if generated_title and generated_title not in ("Új beszélgetés", "New conversation"):
        sess["title"] = generated_title
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
        print(f"[VertexWebConsole] Sikeres kontextus-alapú címgenerálás ({session_id}): {generated_title}")

    return get_session(session_id)

def set_session_system_prompt(session_id: str, custom_system_prompt: Optional[str]) -> Dict[str, Any]:
    """Beállítja vagy törli a csevegéshez tartozó egyedi system promptot."""
    sess = get_session(session_id)
    sess["custom_system_prompt"] = custom_system_prompt.strip() if custom_system_prompt and custom_system_prompt.strip() else None
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)
    return get_session(session_id)

def branch_session(session_id: str, message_id: str, new_title: Optional[str] = None) -> Dict[str, Any]:
    """
    Branch mód: Létrehoz egy új független session-t, amely a megadott üzenetig
    tartalmazza az összes korábbi üzenetet és beállítást.
    """
    source_sess = get_session(session_id)
    source_msgs = source_sess.get("messages", [])

    cut_idx = -1
    for idx, m in enumerate(source_msgs):
        if m.get("id") == message_id:
            cut_idx = idx
            break

    if cut_idx == -1:
        branched_msgs = list(source_msgs)
    else:
        branched_msgs = list(source_msgs[:cut_idx + 1])

    now = datetime.now()
    new_sess_id = f"web_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    title_base = new_title or (source_sess.get("title", "Csevegés") + " (Ág)")

    new_sess = {
        "session_id": new_sess_id,
        "title": title_base,
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": source_sess.get("current_model", "gemini-4-neon"),
        "current_thinking_level": source_sess.get("current_thinking_level", "HIGH"),
        "custom_system_prompt": source_sess.get("custom_system_prompt"),
        "branched_from": {
            "session_id": session_id,
            "message_id": message_id
        },
        "messages": branched_msgs
    }

    _save_session_atomic(new_sess_id, new_sess)
    return get_session(new_sess_id)

def _execute_model_call(
    prompt: str,
    model: str,
    thinking_level: str,
    context_files: List[str],
    conversation_history: List[Dict[str, str]],
    system_instruction: Optional[str] = None,
    referenced_sessions: Optional[List[str]] = None,
    web_search: bool = True,
    session_id: Optional[str] = None,
    excluded_files: Optional[List[str]] = None,
    excluded_skills: Optional[List[str]] = None,
    auto_inject: bool = False,
    sdk_options: Optional[Dict[str, Any]] = None,
    previous_interaction_id: Optional[str] = None,
    on_stream_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Meghívja a modellt Interactions API-n (alapértelmezett Gemini 4 állapottartó láncon) vagy a helyi Vertex AI MCP hídon keresztül."""
    import VertexAiMcpBridge as bridge
    try:
        import VertexModelRegistry as _reg
    except Exception:
        _reg = None

    ref_lines = []
    # 1. Ha vannak hivatkozott korábbi csevegések, azokat struktúrált kontextusként injektáljuk
    if referenced_sessions:
        for ref_id in referenced_sessions:
            try:
                if ref_id.startswith("antigravity:") or (len(ref_id) == 36 and "-" in ref_id and os.path.exists(os.path.join(r"C:\Users\User\.gemini\antigravity\brain", ref_id))):
                    clean_cid = ref_id.replace("antigravity:", "")
                    import VertexSessionCache as vsc
                    ag_turns = vsc.extract_transcript_history(clean_cid, max_turns=None)
                    db_titles = get_all_antigravity_titles()
                    ag_title = db_titles.get(clean_cid) or clean_cid[:8]
                    ref_lines.append(f"=== ATTACHED ANTIGRAVITY CHAT: {ag_title} (ID: {clean_cid}) ===")
                    for at in ag_turns:
                        r_label = "User" if at["role"] == "user" else "Antigravity Assistant"
                        ref_lines.append(f"[{r_label}]:\n{at['text']}")
                    ref_lines.append("=== END ATTACHED ANTIGRAVITY CHAT ===\n")
                else:
                    ref_sess = get_session(ref_id)
                    ref_title = ref_sess.get("title", ref_id)
                    ref_lines.append(f"=== ATTACHED CHAT HISTORY: {ref_title} (Session ID: {ref_id}) ===")
                    for rm in ref_sess.get("messages", []):
                        r_label = "User" if rm.get("role") == "user" else f"AI Model ({rm.get('model', 'gemini')})"
                        t_val = rm.get("text") or rm.get("answer_text", "")
                        ref_lines.append(f"[{r_label}]:\n{t_val}")
                    ref_lines.append("=== END ATTACHED CHAT HISTORY ===\n")
            except Exception as e:
                print(f"[VertexWebConsole] Error loading referenced session ({ref_id}): {e}")

    ref_ctx = "\n\n---\n\n".join(ref_lines) if ref_lines else ""
    opts = sdk_options if isinstance(sdk_options, dict) else {}

    def _emit_thought(delta: str) -> None:
        if on_stream_event and delta:
            try:
                on_stream_event({"type": "thought", "delta": delta})
            except Exception:
                pass

    def _emit_answer(delta: str) -> None:
        if on_stream_event and delta:
            try:
                on_stream_event({"type": "answer", "delta": delta})
            except Exception:
                pass

    # 2. Interactions API fast-path for stateful thought_signature & KV-cache continuity
    spec = _reg.get_model_spec(model) if _reg else None
    has_images = any(bridge.is_image_file(f) for f in (context_files or []))
    enable_local_tools = bool(opts.get("enable_local_tools"))
    if enable_local_tools and not has_images:
        lt_call_id = f"call_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
        lt_start = time.time()
        lt_act_logger = None
        try:
            import VertexActivityLogger as _val
            lt_act_logger = _val
        except Exception:
            pass
        try:
            import VertexSwarm as vswarm
            import VertexLocalTools as vlt
            local_tools = list(vlt.get_local_tools(allow_file_edits=False))
            use_ask_q = bool(opts.get("enable_ask_question") and on_stream_event and session_id)
            if use_ask_q:
                local_tools.append(make_ask_question_tool(session_id, on_stream_event))
            eff_sys = (
                f"{bridge.ENTERPRISE_INVARIANTS_BASE}\n\nCUSTOM SYSTEM INSTRUCTION:\n{system_instruction.strip()}"
                if (system_instruction and system_instruction.strip())
                else bridge.ENTERPRISE_INVARIANTS_BASE
            )
            if lt_act_logger:
                try:
                    lt_act_logger.start_direct_call(
                        call_id=lt_call_id,
                        model=bridge.resolve_model_name(model),
                        thinking_level=thinking_level,
                        prompt=prompt,
                        system_instruction=eff_sys,
                        injected_skills=[],
                        grounding_files=list(context_files or []),
                        conversation_id=session_id,
                        turns_count=len(conversation_history or []),
                    )
                except Exception:
                    pass
            streamed_ans = {"count": 0}
            def _emit_thought_logged(delta: str) -> None:
                if delta:
                    _emit_thought(delta)
                    if lt_act_logger:
                        try:
                            lt_act_logger.update_live_thought(lt_call_id, thought_chunk=delta)
                        except Exception:
                            pass
            def _emit_answer_tracked(delta: str) -> None:
                if delta:
                    streamed_ans["count"] += 1
                    _emit_answer(delta)
                    if lt_act_logger:
                        try:
                            lt_act_logger.update_live_thought(lt_call_id, answer_chunk=delta)
                        except Exception:
                            pass
            lt_parts = []
            if ref_ctx:
                lt_parts.append(ref_ctx)
            if context_files:
                grounding_xml = bridge.load_grounding_files(context_files, excluded_files=excluded_files)
                if grounding_xml:
                    lt_parts.append(f"<grounding_files>\n{grounding_xml}\n</grounding_files>")
            if conversation_history:
                hist_lines = []
                for h in conversation_history:
                    r_lbl = "User" if h.get("role") == "user" else "Assistant"
                    hist_lines.append(f"[{r_lbl}]:\n{h.get('text', '')}")
                if hist_lines:
                    lt_parts.append("<conversation_history>\n" + "\n\n".join(hist_lines) + "\n</conversation_history>")
            lt_parts.append(prompt.strip())
            lt_prompt = "\n\n".join(lt_parts)
            try:
                lt_res = vswarm.call_model_with_thinking(
                    model=bridge.resolve_model_name(model),
                    prompt=lt_prompt,
                    location=bridge.resolve_location(model),
                    system_instruction=eff_sys,
                    thinking_level=thinking_level,
                    temperature=float(opts["temperature"]) if opts.get("temperature") is not None and str(opts.get("temperature")).strip() != "" else None,
                    max_output_tokens=int(opts["max_output_tokens"]) if opts.get("max_output_tokens") else (spec.default_output_tokens if spec else 65536),
                    enable_search=bool(web_search),
                    conversation_id=session_id,
                    on_thought_chunk=_emit_thought_logged,
                    on_answer_chunk=_emit_answer_tracked,
                    custom_tools=local_tools,
                )
            finally:
                if use_ask_q:
                    cancel_pending_interactions(session_id)
            ans_text = lt_res.get("text", "")
            if ans_text and on_stream_event and streamed_ans["count"] == 0:
                _emit_answer(ans_text)
            p_tok = int(lt_res.get("prompt_tokens", 0) or 0)
            c_tok = int(lt_res.get("candidate_tokens", 0) or 0)
            th_tok = int(lt_res.get("thoughts_tokens", 0) or 0)
            ca_tok = int(lt_res.get("cached_tokens", 0) or 0)
            t_tok = int(lt_res.get("total_tokens", 0) or (p_tok + c_tok + th_tok))
            cost_val = round(float(lt_res.get("call_cost_usd", 0.0) or 0.0), 6)
            if lt_act_logger:
                try:
                    lt_act_logger.finish_direct_call(
                        lt_call_id,
                        round(time.time() - lt_start, 2),
                        lt_res.get("thought_text", ""),
                        ans_text if str(ans_text).strip() else f"EMPTY ({lt_res.get('error', 'EMPTY')})",
                        p_tok,
                        c_tok,
                        t_tok,
                        cost_val,
                        "COMPLETED" if str(ans_text).strip() else "FAILED",
                    )
                except Exception:
                    pass
            if not str(ans_text).strip():
                return {
                    "success": False,
                    "model": lt_res.get("model", model),
                    "thinking_level": thinking_level,
                    "thought_text": lt_res.get("thought_text", ""),
                    "answer_text": f"Model returned an empty response ({lt_res.get('error', 'EMPTY')}).",
                    "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
                    "cost_usd": cost_val,
                    "injected_skills": [],
                    "grounding_files": list(context_files or []),
                    "mcp_calls": [],
                }
            return {
                "success": True,
                "model": lt_res.get("model", model),
                "thinking_level": thinking_level,
                "thought_text": lt_res.get("thought_text", ""),
                "answer_text": ans_text,
                "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
                "cost_usd": cost_val,
                "injected_skills": [],
                "grounding_files": list(context_files or []),
                "mcp_calls": [],
            }
        except Exception as lt_err:
            if lt_act_logger:
                try:
                    lt_act_logger.finish_direct_call(lt_call_id, round(time.time() - lt_start, 2), "", f"Fallback: {lt_err}", 0, 0, 0, 0.0, "FAILED")
                except Exception:
                    pass
            print(f"[VertexWebConsole] Local tools path fallback to standard call: {lt_err}")

    has_advanced_gc_only = bool(
        opts.get("mcp_servers")
        or opts.get("explicit_skills")
        or opts.get("enable_url_context")
        or opts.get("enable_code_execution")
        or opts.get("response_mime_type")
        or opts.get("seed") is not None
        or opts.get("top_p") is not None
        or opts.get("top_k") is not None
        or opts.get("service_tier")
        or opts.get("media_resolution")
        or opts.get("stop_sequences")
        or opts.get("presence_penalty") is not None
        or opts.get("frequency_penalty") is not None
    )
    allow_interactions = (
        opts.get("use_interactions", True) is not False
        and spec is not None
        and spec.family in ("gemini-4", "gemini-3")
        and not has_images
        and not has_advanced_gc_only
        and not ref_ctx
        and not auto_inject
        and (bool(previous_interaction_id) or not conversation_history)
    )

    if allow_interactions:
        ix_call_id = f"call_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
        ix_start = time.time()
        ix_act_logger = None
        try:
            import VertexActivityLogger as _val2
            ix_act_logger = _val2
        except Exception:
            pass
        try:
            import VertexSwarm as vswarm
            eff_sys = (
                f"{bridge.ENTERPRISE_INVARIANTS_BASE}\n\nCUSTOM SYSTEM INSTRUCTION:\n{system_instruction.strip()}"
                if (system_instruction and system_instruction.strip())
                else bridge.ENTERPRISE_INVARIANTS_BASE
            )
            ix_input = prompt.strip()
            if context_files:
                grounding_xml = bridge.load_grounding_files(context_files, excluded_files=excluded_files)
                if grounding_xml:
                    ix_input = f"<grounding_files>\n{grounding_xml}\n</grounding_files>\n\n{ix_input}"

            if ix_act_logger:
                try:
                    ix_act_logger.start_direct_call(
                        call_id=ix_call_id,
                        model=bridge.resolve_model_name(model),
                        thinking_level=thinking_level,
                        prompt=prompt,
                        system_instruction=eff_sys,
                        injected_skills=[],
                        grounding_files=list(context_files or []),
                        conversation_id=session_id,
                        turns_count=len(conversation_history or []),
                    )
                except Exception:
                    pass
            def _ix_thought(delta: str) -> None:
                if delta:
                    _emit_thought(delta)
                    if ix_act_logger:
                        try:
                            ix_act_logger.update_live_thought(ix_call_id, thought_chunk=delta)
                        except Exception:
                            pass
            def _ix_answer(delta: str) -> None:
                if delta:
                    _emit_answer(delta)
                    if ix_act_logger:
                        try:
                            ix_act_logger.update_live_thought(ix_call_id, answer_chunk=delta)
                        except Exception:
                            pass

            ix_loc = bridge.resolve_location(model)
            ix_res = vswarm.call_interactions_with_thinking(
                model=bridge.resolve_model_name(model),
                input_text=ix_input,
                location=ix_loc,
                system_instruction=eff_sys,
                previous_interaction_id=previous_interaction_id,
                thinking_level=thinking_level,
                temperature=float(opts["temperature"]) if opts.get("temperature") is not None and str(opts.get("temperature")).strip() != "" else None,
                max_output_tokens=int(opts["max_output_tokens"]) if opts.get("max_output_tokens") else (spec.default_output_tokens if spec else 65536),
                enable_search=bool(web_search),
                on_thought_chunk=_ix_thought,
                on_answer_chunk=_ix_answer,
            )
            p_tok = int(ix_res.get("prompt_tokens", 0) or 0)
            c_tok = int(ix_res.get("candidate_tokens", 0) or 0)
            th_tok = int(ix_res.get("thoughts_tokens", 0) or 0)
            ca_tok = int(ix_res.get("cached_tokens", 0) or 0)
            t_tok = int(ix_res.get("total_tokens", 0) or (p_tok + c_tok + th_tok))
            ix_cost = round(float(ix_res.get("call_cost_usd", 0.0) or 0.0), 6)
            if ix_act_logger:
                try:
                    ix_act_logger.finish_direct_call(
                        ix_call_id,
                        round(time.time() - ix_start, 2),
                        ix_res.get("thought_text", ""),
                        ix_res.get("text", ""),
                        p_tok,
                        c_tok,
                        t_tok,
                        ix_cost,
                        "COMPLETED",
                    )
                except Exception:
                    pass
            return {
                "success": True,
                "model": ix_res.get("model", model),
                "thinking_level": thinking_level,
                "thought_text": ix_res.get("thought_text", ""),
                "answer_text": ix_res.get("text", ""),
                "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
                "cost_usd": ix_cost,
                "injected_skills": [],
                "grounding_files": list(context_files or []),
                "mcp_calls": [],
                "interaction_id": ix_res.get("interaction_id"),
            }
        except Exception as ix_err:
            if ix_act_logger:
                try:
                    ix_act_logger.finish_direct_call(ix_call_id, round(time.time() - ix_start, 2), "", f"Fallback: {ix_err}", 0, 0, 0, 0.0, "FAILED")
                except Exception:
                    pass
            print(f"[VertexWebConsole] Interactions fast-path fallback to generate_content_stream: {ix_err}")

    args = {
        "prompt": prompt,
        "model": model,
        "thinking_level": thinking_level,
        "context_files": context_files,
        "context": ref_ctx if ref_ctx else None,
        "conversation_history": conversation_history,
        "google_search": web_search,
        "conversation_id": session_id or "isolated_console_session",
        "session_id": session_id,
        "excluded_files": excluded_files or [],
        "excluded_skills": excluded_skills or [],
        "auto_inject": bool(auto_inject),
    }
    if on_stream_event:
        args["_on_thought_chunk"] = _emit_thought
        args["_on_answer_chunk"] = _emit_answer
    for opt_k in (
        "temperature", "top_p", "top_k", "seed", "presence_penalty", "frequency_penalty",
        "stop_sequences", "max_output_tokens", "enable_url_context", "enable_code_execution",
        "media_resolution", "service_tier", "response_mime_type", "automatic_continuation",
        "include_thoughts",
    ):
        if opt_k in opts and opts[opt_k] is not None and str(opts[opt_k]).strip() != "":
            args[opt_k] = opts[opt_k]
    if isinstance(opts.get("mcp_servers"), list) and opts["mcp_servers"]:
        args["mcp_servers"] = [str(x).strip() for x in opts["mcp_servers"] if str(x).strip()]
    if isinstance(opts.get("explicit_skills"), list) and opts["explicit_skills"]:
        args["explicit_skills"] = [str(x).strip() for x in opts["explicit_skills"] if str(x).strip()]
    if system_instruction and system_instruction.strip():
        args["system_instruction"] = system_instruction.strip()

    # 3. Explicit Context Caching ONLY for models that support it (Gemini 4 uses native Implicit / Interactions caching)
    if not args.get("mcp_servers") and (spec is None or spec.supports_explicit_cache):
        try:
            import VertexSessionCache as vsc
            prefix_payload = []
            if system_instruction:
                prefix_payload.append(system_instruction.strip())
            if ref_ctx:
                prefix_payload.append(ref_ctx)
            for h in (conversation_history or []):
                prefix_payload.append(f"[{h.get('role', 'user')}]:\n{h.get('text', '')}")
            cached_name = vsc.get_or_create_context_cache(
                model=model,
                prefix_contents=prefix_payload,
                ttl_seconds=3600,
                session_id=session_id
            )
            if cached_name:
                args["cached_content"] = cached_name
        except Exception:
            pass

    try:
        raw_res = bridge.tool_gemini_generate(args)
        parsed = json.loads(raw_res)

        usage = parsed.get("usage") or parsed.get("tokens") or {}
        p_tok = usage.get("prompt_tokens") or usage.get("prompt", 0)
        c_tok = usage.get("candidate_tokens") or usage.get("candidate", 0)
        th_tok = usage.get("thoughts_tokens", 0) or 0
        ca_tok = usage.get("cached_tokens", 0) or 0
        t_tok = usage.get("total_tokens") or usage.get("total", 0) or (p_tok + c_tok + th_tok)
        billing = parsed.get("billing") or {}
        cost = billing.get("call_cost_usd") or parsed.get("cost_usd", 0.0)

        ans_text = parsed.get("answer_text", "")
        if not str(ans_text).strip():
            fr = parsed.get("finish_reason") or "UNKNOWN"
            return {
                "success": False,
                "model": parsed.get("model", model),
                "thinking_level": parsed.get("thinking_level", thinking_level),
                "thought_text": parsed.get("thought_text", ""),
                "answer_text": f"Model returned an empty response (finish_reason: {fr}). Please try regenerating.",
                "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
                "cost_usd": round(cost, 6),
                "injected_skills": parsed.get("injected_skills", []),
                "grounding_files": parsed.get("grounding_files", [])
            }

        return {
            "success": True,
            "model": parsed.get("model", model),
            "thinking_level": parsed.get("thinking_level", thinking_level),
            "thought_text": parsed.get("thought_text", ""),
            "answer_text": ans_text,
            "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
            "cost_usd": round(cost, 6),
            "injected_skills": parsed.get("injected_skills", []),
            "grounding_files": parsed.get("grounding_files", []),
            "mcp_calls": parsed.get("mcp_calls", []),
        }
    except Exception as e:
        return {
            "success": False,
            "model": model,
            "thinking_level": thinking_level,
            "thought_text": "",
            "answer_text": f"Hiba történt a hívás során: {str(e)}",
            "tokens": {"prompt": 0, "candidate": 0, "total": 0},
            "cost_usd": 0.0,
            "injected_skills": []
        }

_DIRECT_STEERS_LOCK = threading.Lock()
_DIRECT_STEERS: Dict[str, List[Dict[str, str]]] = {}

_PENDING_INTERACTIONS_LOCK = threading.Lock()
_PENDING_INTERACTIONS: Dict[str, Dict[str, Any]] = {}


def submit_interaction_reply(
    session_id: str,
    interaction_id: str,
    selected_options: Optional[List[str]] = None,
    freeform_response: str = "",
    skipped: bool = False,
) -> Dict[str, Any]:
    """Resolve a pending interactive ask_question tool call waiting for user input."""
    if not interaction_id:
        return {"error": "Missing interaction_id"}
    with _PENDING_INTERACTIONS_LOCK:
        entry = _PENDING_INTERACTIONS.get(interaction_id)
        if not entry:
            return {"error": "Interaction not found or already resolved", "interaction_id": interaction_id}
        if session_id and entry.get("session_id") and entry.get("session_id") != session_id:
            return {"error": "Session mismatch", "interaction_id": interaction_id}
        entry["response"] = {
            "selected_options": [str(x) for x in (selected_options or []) if str(x).strip()],
            "freeform_response": str(freeform_response or "").strip(),
            "skipped": bool(skipped),
            "cancelled": False,
        }
        entry["event"].set()
    return {"status": "RESOLVED", "interaction_id": interaction_id}


def cancel_pending_interactions(session_id: str) -> int:
    """Cancel and unblock all pending ask_question interactions for a session."""
    if not session_id:
        return 0
    cancelled = 0
    with _PENDING_INTERACTIONS_LOCK:
        for ix_id, entry in list(_PENDING_INTERACTIONS.items()):
            if entry.get("session_id") == session_id:
                entry["response"] = {
                    "selected_options": [],
                    "freeform_response": "",
                    "skipped": True,
                    "cancelled": True,
                }
                entry["event"].set()
                cancelled += 1
    return cancelled


def make_ask_question_tool(
    session_id: str,
    on_stream_event: Optional[Callable[[Dict[str, Any]], None]],
) -> Callable[..., str]:
    """Create a per-turn interactive ask_question tool bound to the SSE stream."""

    def ask_question(
        question: str,
        options: List[str],
        allow_multi_select: bool = False,
        recommended_index: int = 0,
    ) -> str:
        """Pause and ask the user one focused decision question with clickable options in the UI.

        Use this during interactive Grill-Me design interviews so the user can answer directly
        within the same turn without losing reasoning context.

        Args:
            question: One clear, focused decision question in the user's language.
            options: 2 to 4 concise answer choices. Place the recommended option first.
            allow_multi_select: Set True only if multiple options can be selected together.
            recommended_index: 0-based index of the recommended option (default 0).
        """
        clean_opts = [str(o).strip() for o in (options or []) if str(o).strip()][:5]
        if not clean_opts:
            clean_opts = ["(Recommended) Proceed with default", "Cancel / Skip"]
        rec_idx = max(0, min(int(recommended_index or 0), len(clean_opts) - 1))
        ix_id = f"ix_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        with _PENDING_INTERACTIONS_LOCK:
            _PENDING_INTERACTIONS[ix_id] = {
                "interaction_id": ix_id,
                "session_id": session_id,
                "question": str(question or "").strip(),
                "options": clean_opts,
                "allow_multi_select": bool(allow_multi_select),
                "recommended_index": rec_idx,
                "event": ev,
                "response": None,
                "created_at": time.time(),
            }
        try:
            if on_stream_event:
                on_stream_event({
                    "type": "interaction_request",
                    "interaction_id": ix_id,
                    "session_id": session_id,
                    "question": str(question or "").strip(),
                    "options": clean_opts,
                    "allow_multi_select": bool(allow_multi_select),
                    "recommended_index": rec_idx,
                })
            signaled = ev.wait(timeout=300.0)
            with _PENDING_INTERACTIONS_LOCK:
                entry = _PENDING_INTERACTIONS.pop(ix_id, None)
            resp = (entry or {}).get("response") or {
                "selected_options": [],
                "freeform_response": "",
                "skipped": True,
                "timed_out": not signaled,
            }
            if on_stream_event:
                try:
                    on_stream_event({
                        "type": "interaction_resolved",
                        "interaction_id": ix_id,
                        "session_id": session_id,
                        "response": resp,
                    })
                except Exception:
                    pass
            return json.dumps(resp, ensure_ascii=False)
        except Exception as ix_ex:
            with _PENDING_INTERACTIONS_LOCK:
                _PENDING_INTERACTIONS.pop(ix_id, None)
            return json.dumps({"skipped": True, "error": str(ix_ex)}, ensure_ascii=False)

    return ask_question


def queue_direct_steer(session_id: str, text: str) -> Dict[str, Any]:
    if not session_id or not text or not text.strip():
        return {"error": "Missing session_id or text"}
    with _DIRECT_STEERS_LOCK:
        _DIRECT_STEERS.setdefault(session_id, []).append({
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "text": text.strip()
        })
        cnt = len(_DIRECT_STEERS[session_id])
    return {"status": "QUEUED", "session_id": session_id, "steer_count": cnt}


def _pop_direct_steers(session_id: str) -> List[Dict[str, str]]:
    with _DIRECT_STEERS_LOCK:
        return _DIRECT_STEERS.pop(session_id, [])


def pin_to_knowledge(session_id: str, topic: str, content: str, source_url: str = "") -> Dict[str, Any]:
    if not session_id or not content or not content.strip():
        return {"error": "Missing session_id or content"}
    import VertexSessionCache as vsc
    path = vsc.record_session_knowledge(
        conv_id=session_id,
        topic=topic or "Rögzített Megállapítás",
        content=content.strip(),
        source_url=source_url or None
    )
    return {"status": "PINNED", "path": path, "session_id": session_id}


def _resolve_drive_attachment_path(da: Dict[str, Any], sess: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Feloldja egy AI Studio / Drive csatolmány helyi gyorsítótárazott útvonalát (ha létezik a lemezen)."""
    if not isinstance(da, dict):
        return None
    d_id = str(da.get("id") or "").strip()
    name = str(da.get("name") or "").strip()
    parent_gdrive_id = str((sess or {}).get("imported_gdrive_id") or "").strip()

    candidates: List[str] = []
    for k in ("local_path", "path"):
        val = str(da.get(k) or "").strip()
        if val and not val.startswith("gdrive://"):
            candidates.append(val)

    safe_name = os.path.basename(name) if name and not any(ch in name for ch in ('/', '\\', ':')) else ""
    if safe_name:
        candidates.append(os.path.join(CONFIG_DIR, "Attachments", safe_name))
        candidates.append(os.path.join(CONFIG_DIR, "AiStudioCache", safe_name))

    if d_id and not d_id.startswith("inline_") and d_id != parent_gdrive_id:
        if safe_name:
            candidates.append(os.path.join(CONFIG_DIR, "Attachments", f"{d_id}_{safe_name}"))
        for ext in ("", ".txt", ".json", ".yaml", ".pa.yaml", ".ps1", ".md"):
            candidates.append(os.path.join(CONFIG_DIR, "AiStudioCache", f"{d_id}{ext}"))
            candidates.append(os.path.join(CONFIG_DIR, "Attachments", f"{d_id}{ext}"))

    for cand in candidates:
        try:
            norm = os.path.normpath(cand)
            if os.path.isfile(norm):
                return norm
        except Exception:
            continue
    return None


def get_all_session_attachments(
    sess: Dict[str, Any],
    extra_attachments: Optional[List[str]] = None,
    excluded_files: Optional[List[str]] = None
) -> List[str]:
    """Összegyűjti és normalizálja a teljes beszélgetésben előforduló érvényes helyi és gyorsítótárazott Drive csatolmányokat."""
    files: List[str] = []
    seen_norm = set()

    raw_excl = sess.get("excluded_context_files", []) if excluded_files is None else excluded_files
    excl_norm = {os.path.normpath(str(x).strip()).lower() for x in (raw_excl or []) if x and str(x).strip()}
    excl_drive = {str(x).strip() for x in (sess.get("excluded_drive_attachments") or []) if x and str(x).strip()}

    def _add_if_valid(path_str: Optional[str]) -> None:
        if not path_str or not str(path_str).strip():
            return
        norm = os.path.normpath(str(path_str).strip().strip('"').strip("'"))
        norm_key = norm.lower()
        if norm_key in excl_norm or norm_key in seen_norm:
            return
        if os.path.exists(norm) and os.path.isfile(norm):
            seen_norm.add(norm_key)
            files.append(norm)

    if extra_attachments:
        for p in extra_attachments:
            _add_if_valid(p)

    for m in sess.get("messages", []):
        for att in (m.get("attachments") or []):
            _add_if_valid(att)
        for da in (m.get("drive_attachments") or []):
            if not isinstance(da, dict):
                continue
            d_id = str(da.get("id") or "").strip()
            c_idx = da.get("chunk_idx")
            if (d_id and d_id in excl_drive) or (c_idx is not None and str(c_idx) in excl_drive):
                continue
            _add_if_valid(_resolve_drive_attachment_path(da, sess))

    return files


def _launch_or_run_swarm_chat_job(
    *,
    session_id: str,
    sw_session_id: str,
    user_prompt: str,
    hist_ctx: str,
    context_files: List[str],
    execution_mode: str,
    thinking_level: str,
    enable_checkpoints: bool,
    use_rag: bool,
    circuit_breaker_usd: float,
    auto_inject: bool,
    web_search: bool,
    custom_sys: Optional[str],
    sess: Dict[str, Any],
    async_swarm: bool,
    target_msg_id: Optional[str] = None,
    err_prefix: str = "⚠️ **Swarm futás megszakadt:**",
    err_title: str = "Swarm futás megszakadt",
    custom_swarm_config: Optional[Dict[str, Any]] = None,
    compare_target: bool = False,
    review_plan: bool = False,
    allow_file_edits: bool = False,
    orchestrator_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Egységes, szálbiztos Swarm háttér-indító és eredmény-visszaíró send/edit/regenerate hívásokhoz."""
    import traceback
    import VertexSwarm as swarm_engine

    job_id = getattr(_CURRENT_JOB_CTX, "job_id", None)
    with _ACTIVE_CHAT_JOBS_LOCK:
        active_entry = _ACTIVE_CHAT_JOBS.get(session_id)
        if active_entry and (job_id is None or active_entry.get("job_id") == job_id):
            active_entry["swarm_session_id"] = sw_session_id

    if isinstance(sess.get("deleted_swarm_ids"), list) and sw_session_id in sess["deleted_swarm_ids"]:
        sess["deleted_swarm_ids"] = [x for x in sess["deleted_swarm_ids"] if x != sw_session_id]

    sess["async_running"] = bool(async_swarm)
    sess["swarm_session_id"] = sw_session_id
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)

    def _run_inner():
        res_swarm: Optional[Dict[str, Any]] = None
        run_exc: Optional[Exception] = None
        try:
            if execution_mode == "custom_swarm" and isinstance(custom_swarm_config, dict):
                import VertexSwarmBuilder as vsb
                wf_payload = dict(custom_swarm_config)
                wf_payload["user_goal"] = user_prompt
                wf_payload["context_files"] = context_files
                if hist_ctx:
                    wf_payload["chat_history"] = hist_ctx
                if custom_sys:
                    wf_payload["system_instruction"] = custom_sys
                wf_payload["enable_checkpoints"] = enable_checkpoints
                wf_payload["circuit_breaker_usd"] = circuit_breaker_usd
                res_swarm = vsb.orchestrate_custom_swarm(wf_payload, session_id=sw_session_id)
            else:
                res_swarm = swarm_engine.orchestrate_swarm(
                    user_goal=user_prompt,
                    context=hist_ctx if hist_ctx else None,
                    session_id=sw_session_id,
                    context_files=context_files,
                    mode=execution_mode,
                    enable_checkpoints=enable_checkpoints,
                    use_rag=use_rag,
                    circuit_breaker_usd=circuit_breaker_usd,
                    auto_inject=auto_inject,
                    web_search=web_search,
                    thinking_level=thinking_level,
                    custom_system_prompt=custom_sys,
                    review_plan=review_plan,
                    allow_file_edits=allow_file_edits,
                    orchestrator_model=orchestrator_model,
                )
        except Exception as exc:
            run_exc = exc

        try:
            with _get_session_lock(session_id):
                latest_s = get_session(session_id)
                msgs_list = latest_s.setdefault("messages", [])
                sw_disk = _load_swarm_state_json(sw_session_id) or {}

                if run_exc is None and isinstance(res_swarm, dict):
                    thoughts_txt = _format_swarm_thoughts(res_swarm.get("thoughts_log"))
                    if not thoughts_txt and sw_disk.get("thoughts_log"):
                        thoughts_txt = _format_swarm_thoughts(sw_disk.get("thoughts_log"))

                    ans_txt = (res_swarm.get("final_blueprint") or "").strip()
                    if not ans_txt:
                        recovered_msg, _, _ = _build_recovered_swarm_ai_msg(sw_session_id, sw_disk)
                        ans_txt = recovered_msg.get("answer_text", "")
                        if not thoughts_txt:
                            thoughts_txt = recovered_msg.get("thought_text", "")

                    tot_tok = int(res_swarm.get("total_tokens") or 0) or int(sw_disk.get("total_tokens") or 0)
                    p_tok = int(res_swarm.get("prompt_tokens") or 0) or int(sw_disk.get("total_prompt_tokens") or 0)
                    c_tok = int(res_swarm.get("candidate_tokens") or 0) or int(sw_disk.get("total_candidate_tokens") or 0)
                    th_tok = int(res_swarm.get("total_thoughts_tokens") or 0) or int(sw_disk.get("total_thoughts_tokens") or 0)
                    ca_tok = int(res_swarm.get("total_cached_tokens") or 0) or int(sw_disk.get("total_cached_tokens") or 0)
                    if p_tok == 0 and c_tok == 0 and tot_tok > 0:
                        c_tok = max(0, tot_tok - th_tok)
                    tot_cost = float(res_swarm.get("total_cost_usd") or 0.0) or float(sw_disk.get("total_cost_usd") or 0.0)
                    deb_rounds = res_swarm.get("debate_rounds") or sw_disk.get("debate_rounds") or []
                    msg_payload = {
                        "id": target_msg_id or f"msg_{int(time.time()*1000)+1}_{uuid.uuid4().hex[:4]}",
                        "role": "model",
                        "model": f"swarm-{execution_mode}",
                        "thinking_level": thinking_level,
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "thought_text": thoughts_txt,
                        "answer_text": ans_txt,
                        "tokens": {
                            "prompt": p_tok,
                            "candidate": c_tok,
                            "thoughts": th_tok,
                            "cached": ca_tok,
                            "total": tot_tok,
                        },
                        "cost_usd": tot_cost,
                        "execution_mode": execution_mode,
                        "debate_rounds": deb_rounds,
                        "swarm_session_id": sw_session_id,
                        "custom_swarm_config": custom_swarm_config if execution_mode == "custom_swarm" else None,
                    }
                else:
                    err_str = str(run_exc or "Ismeretlen Swarm hiba")
                    msg_payload = {
                        "id": target_msg_id or f"msg_{int(time.time()*1000)+1}_{uuid.uuid4().hex[:4]}",
                        "role": "model",
                        "model": f"swarm-{execution_mode}",
                        "thinking_level": thinking_level,
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "thought_text": _format_swarm_thoughts(sw_disk.get("thoughts_log")) or f"Swarm hiba: {err_str}",
                        "answer_text": f"{err_prefix} {err_str}",
                        "tokens": {"prompt": 0, "candidate": 0, "total": 0},
                        "cost_usd": 0.0,
                        "execution_mode": execution_mode,
                        "swarm_session_id": sw_session_id,
                        "custom_swarm_config": custom_swarm_config if execution_mode == "custom_swarm" else None,
                    }

                matched_idx = -1
                for idx, m in enumerate(msgs_list):
                    if target_msg_id and m.get("id") == target_msg_id:
                        matched_idx = idx
                        break
                    if m.get("role") == "model" and m.get("swarm_session_id") == sw_session_id:
                        matched_idx = idx
                        break

                if matched_idx >= 0:
                    if compare_target:
                        msgs_list[matched_idx]["compare_data"] = {
                            "model": msg_payload["model"],
                            "thinking_level": msg_payload["thinking_level"],
                            "thought_text": msg_payload["thought_text"],
                            "answer_text": msg_payload["answer_text"],
                            "tokens": msg_payload["tokens"],
                            "cost_usd": msg_payload["cost_usd"],
                            "execution_mode": execution_mode,
                            "debate_rounds": msg_payload.get("debate_rounds") or [],
                            "swarm_session_id": sw_session_id,
                            "custom_swarm_config": msg_payload.get("custom_swarm_config"),
                            "injected_skills": [],
                        }
                        msgs_list[matched_idx]["compare_regenerated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    else:
                        msgs_list[matched_idx].update(msg_payload)
                elif not compare_target:
                    msgs_list.append(msg_payload)

                if run_exc is not None:
                    add_session_diagnostic(
                        latest_s,
                        severity="error",
                        source="swarm_orchestrator",
                        title=err_title,
                        message=str(run_exc),
                        details=f"Swarm ID: {sw_session_id}",
                        target_msg_id=msg_payload["id"],
                        recoverable=True,
                    )

                latest_s["async_running"] = False
                latest_s["swarm_session_id"] = sw_session_id
                latest_s["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                agg = latest_s.setdefault("aggregated_stats", {})
                p_agg = sum(int(m.get("tokens", {}).get("prompt", 0) or 0) for m in msgs_list if m.get("role") == "model")
                c_agg = sum(int(m.get("tokens", {}).get("candidate", 0) or 0) for m in msgs_list if m.get("role") == "model")
                th_agg = sum(int(m.get("tokens", {}).get("thoughts", 0) or 0) for m in msgs_list if m.get("role") == "model")
                cost_agg = round(sum(float(m.get("cost_usd", 0.0) or 0.0) for m in msgs_list), 4)
                agg["prompt_tokens"] = p_agg
                agg["input_tokens"] = p_agg
                agg["output_tokens"] = c_agg
                agg["candidate_tokens"] = c_agg
                agg["thoughts_tokens"] = th_agg
                agg["cost_usd"] = cost_agg
                agg["message_count"] = len(msgs_list)
                latest_s["total_cost_usd"] = cost_agg
                _save_session_atomic(session_id, latest_s)

            if not compare_target:
                try:
                    cur_title = latest_s.get("title") or ""
                    clean_p = (user_prompt or "").strip()
                    is_sw_untitled = (
                        not cur_title
                        or cur_title in ("Új beszélgetés", "New conversation", "Névtelen csevegés")
                        or cur_title == clean_p[:45] + ("..." if len(clean_p) > 45 else "")
                        or cur_title.startswith("Új beszélgetés")
                    )
                    if is_sw_untitled and clean_p:
                        generate_session_title(session_id, user_prompt)
                except Exception:
                    pass
        except Exception as finalize_err:
            sys.stderr.write(f"[VertexWebConsole] Swarm finalization error ({session_id} / {sw_session_id}): {finalize_err}\n{traceback.format_exc()}\n")
            sys.stderr.flush()
            try:
                with _get_session_lock(session_id):
                    fallback_s = get_session(session_id)
                    fallback_s["async_running"] = False
                    fallback_s["swarm_session_id"] = sw_session_id
                    _save_session_atomic(session_id, fallback_s)
            except Exception:
                pass

    def _run_job():
        try:
            _run_inner()
        finally:
            _release_chat_job(session_id, job_id)

    if async_swarm:
        _handoff_chat_job()
        t = threading.Thread(target=_run_job, daemon=True)
        t.start()
        return get_session(session_id)
    _run_job()
    return get_session(session_id)


_GRILL_ME_SYSTEM_PROTOCOL = """
[ACTIVE MODE: GRILL-ME INTERACTIVE INTERVIEW]
You are running an interactive Grill-Me design interview before implementation.
Rules:
1. Reply in the same language as the user's message.
2. If the user references any local file path or directory, ALWAYS inspect it first using your read-only local file tools (`list_directory`, `inspect_file_outline`, `search_in_file`, `read_file_lines`) before asking questions, so you never ask about facts already visible in the files.
3. Ask ONLY ONE focused decision question at a time! Never dump multiple questions at once.
4. When the `ask_question` tool is available, ALWAYS call `ask_question(question=..., options=[...], allow_multi_select=..., recommended_index=0)` to present your question and 2 to 4 concrete choices interactively in the UI, placing the best option first (prefixed with `(Recommended)`). Continue calling `ask_question` across decisions within this turn until all critical ambiguities are resolved.
5. If `ask_question` is not available, provide 2 to 4 concrete answer options as a markdown bullet list, ALWAYS placing the best option first prefixed with `(Recommended)` (e.g., `- **(Recommended)** Option A — brief rationale`).
6. As soon as all critical decisions and ambiguities are resolved (or if the task is already unambiguous), stop asking questions and output a clear `## Locked Spec` summary containing:
   - Goal & Scope
   - Key Decisions
   - Constraints & Inspected Files
   - `### Ready Execution Prompt` (a concise, self-contained prompt that can be executed directly in Standard Chat or Auto-Orchestrator).
""".strip()

_PLAN_MODE_SYSTEM_PROTOCOL = """
[ACTIVE MODE: ARCHITECTURAL PLAN MODE]
You are in read-only Plan Mode. Do NOT write full production code dumps or claim files were edited.
Rules:
1. Reply in the same language as the user's message.
2. If the user references any local file path or directory, inspect it first using your read-only local file tools (`list_directory`, `inspect_file_outline`, `search_in_file`, `read_file_lines`) to cite real paths, symbols, and constraints.
3. Structure your response clearly with these sections:
   - `## Goal & Scope`
   - `## Files & Components Inspected`
   - `## Step-by-Step Implementation Plan` (numbered phases, exact deliverables, dependencies)
   - `## Verification & Risk Checklist`
   - `### Ready Execution Prompt` (a concise, self-contained prompt to execute this plan in Standard Chat or Auto-Orchestrator).
""".strip()


@_single_chat_job("standalone")
def send_message(
    session_id: str,
    prompt: str,
    model: str = "gemini-4-neon",
    thinking_level: str = "HIGH",
    attachments: Optional[List[str]] = None,
    compare_model: Optional[str] = None,
    compare_thinking_level: str = "HIGH",
    referenced_sessions: Optional[List[str]] = None,
    web_search: bool = True,
    execution_mode: str = "standard",
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    async_swarm: bool = True,
    auto_inject: bool = False,
    custom_swarm_config: Optional[Dict[str, Any]] = None,
    sdk_options: Optional[Dict[str, Any]] = None,
    include_history: bool = True,
    include_system_prompt: bool = True,
    included_message_ids: Optional[List[str]] = None,
    included_files: Optional[List[str]] = None,
    on_stream_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Új üzenet küldése a sessionbe, modell válaszának legenerálása vagy Swarm raj futtatása."""
    raw_prompt = (prompt or "").strip()
    slash_review_plan = False
    slash_allow_edits = False
    if raw_prompt.lower().startswith("/orchestrator"):
        rest = raw_prompt[len("/orchestrator"):].strip()
        while rest.startswith("--"):
            parts_flag = rest.split(None, 1)
            flag = parts_flag[0].lower()
            rest = parts_flag[1].strip() if len(parts_flag) > 1 else ""
            if flag == "--review":
                slash_review_plan = True
            elif flag in ("--edit", "--edits", "--write"):
                slash_allow_edits = True
            else:
                rest = (flag + (" " + rest if rest else "")).strip()
                break
        prompt = rest or raw_prompt
        execution_mode = "auto_orchestrator"
    elif raw_prompt.lower().startswith("/grill-me") or raw_prompt.lower() == "/grill" or raw_prompt.lower().startswith("/grill "):
        prefix_len = len("/grill-me") if raw_prompt.lower().startswith("/grill-me") else len("/grill")
        rest = raw_prompt[prefix_len:].strip()
        prompt = rest or "Start or continue the Grill-Me interactive interview based on our conversation so far."
        execution_mode = "grill_me"
    elif raw_prompt.lower() == "/plan" or raw_prompt.lower().startswith("/plan "):
        rest = raw_prompt[len("/plan"):].strip()
        prompt = rest or "Create a structured step-by-step implementation plan for our conversation so far."
        execution_mode = "plan"

    sess = get_session(session_id)
    sess["auto_inject"] = bool(auto_inject)
    msgs = sess.setdefault("messages", [])

    clean_attachments = [os.path.normpath(str(p).strip().strip('"').strip("'")) for p in (attachments or []) if p and str(p).strip()]

    # 1. User üzenet hozzáadása
    user_msg_id = f"msg_{int(time.time()*1000)}_{uuid.uuid4().hex[:4]}"
    user_msg = {
        "id": user_msg_id,
        "role": "user",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "text": prompt.strip(),
        "attachments": clean_attachments,
        "referenced_sessions": referenced_sessions or [],
        "web_search": web_search,
        "execution_mode": execution_mode,
        "auto_inject": bool(auto_inject),
        "enable_checkpoints": bool(enable_checkpoints),
        "use_rag": bool(use_rag),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0)
    }
    custom_scope_active = (
        not include_history
        or not include_system_prompt
        or included_message_ids is not None
        or included_files is not None
    )
    if execution_mode == "custom_swarm" and isinstance(custom_swarm_config, dict):
        user_msg["custom_swarm_config"] = custom_swarm_config
    if isinstance(sdk_options, dict) and sdk_options:
        user_msg["sdk_options"] = sdk_options
    if custom_scope_active:
        user_msg["context_scope"] = {
            "include_history": bool(include_history),
            "include_system_prompt": bool(include_system_prompt),
            "included_message_ids": included_message_ids,
            "included_files": included_files,
        }
    msgs.append(user_msg)

    # Biztonsági mentés azonnal a lemezre, hogy a felhasználó promptja és csatolt fájljai
    # SOHA ne vesszenek el, még hálózati megszakadás vagy timeout esetén sem!
    is_untitled = not sess.get("title") or sess.get("title") in ("Új beszélgetés", "New conversation", "Névtelen csevegés") or sess.get("title").startswith("Új beszélgetés")
    if is_untitled and prompt.strip():
        sess["title"] = prompt.strip()[:45] + ("..." if len(prompt.strip()) > 45 else "")
    if execution_mode not in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm"):
        sess["async_running"] = False
        sess["swarm_session_id"] = None
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)

    # 2. Beszélgetési előzmények összeállítása a modell számára
    history_turns = []
    if include_history:
        allowed_msg_ids = {str(x) for x in included_message_ids} if included_message_ids is not None else None
        for m in msgs[:-1]:
            if allowed_msg_ids is not None and str(m.get("id") or "") not in allowed_msg_ids:
                continue
            history_turns.append({"role": m["role"], "text": _get_effective_message_text(m)})

    custom_sys = sess.get("custom_system_prompt") if include_system_prompt else None
    excl_files = sess.get("excluded_context_files", [])

    def _resolve_scoped_attachments() -> List[str]:
        if included_files is not None:
            drive_map: Dict[str, Dict[str, Any]] = {}
            for m in sess.get("messages", []):
                for da in (m.get("drive_attachments") or []):
                    if isinstance(da, dict):
                        did = str(da.get("id") or "").strip()
                        if did:
                            drive_map[f"gdrive://{did}".lower()] = da
                            drive_map[did.lower()] = da
            seen_inc = set()
            scoped: List[str] = []
            for p in included_files:
                if not p or not str(p).strip():
                    continue
                raw_p = str(p).strip().strip('"').strip("'")
                if raw_p.lower().startswith("gdrive://") or raw_p.lower() in drive_map:
                    da = drive_map.get(raw_p.lower())
                    resolved = _resolve_drive_attachment_path(da, sess) if da else None
                    if resolved:
                        norm_p = os.path.normpath(resolved)
                        key_p = norm_p.lower()
                        if key_p not in seen_inc and os.path.isfile(norm_p):
                            seen_inc.add(key_p)
                            scoped.append(norm_p)
                    continue
                norm_p = os.path.normpath(raw_p)
                key_p = norm_p.lower()
                if key_p not in seen_inc and os.path.exists(norm_p) and os.path.isfile(norm_p):
                    seen_inc.add(key_p)
                    scoped.append(norm_p)
            return scoped
        return get_all_session_attachments(sess, clean_attachments, excluded_files=excl_files)

    # 3. Aktív Multi-Agent Swarm üzemmódok lekezelése
    if execution_mode in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm"):
        history_lines = []
        for h in history_turns:
            r_str = "Felhasználó" if h.get("role") == "user" else "AI"
            history_lines.append(f"[{r_str}]: {h.get('text', '')}")
        hist_ctx = "\n\n".join(history_lines)

        sw_session_id = f"{execution_mode}_{session_id}_{int(time.time())}"
        combined_context_files = _resolve_scoped_attachments()
        opts_dict = sdk_options if isinstance(sdk_options, dict) else {}
        eff_review_plan = bool(slash_review_plan or opts_dict.get("review_plan", False))
        eff_allow_edits = bool(slash_allow_edits or opts_dict.get("allow_file_edits", False))
        eff_orch_model = opts_dict.get("orchestrator_model") or (model if execution_mode == "auto_orchestrator" else None)

        return _launch_or_run_swarm_chat_job(
            session_id=session_id,
            sw_session_id=sw_session_id,
            user_prompt=prompt,
            hist_ctx=hist_ctx,
            context_files=combined_context_files,
            execution_mode=execution_mode,
            thinking_level=thinking_level,
            enable_checkpoints=enable_checkpoints,
            use_rag=use_rag,
            circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject,
            web_search=web_search,
            custom_sys=custom_sys,
            sess=sess,
            async_swarm=async_swarm,
            target_msg_id=None,
            err_prefix="⚠️ **Swarm futás megszakadt:**",
            err_title="Swarm futás megszakadt",
            custom_swarm_config=custom_swarm_config,
            review_plan=eff_review_plan,
            allow_file_edits=eff_allow_edits,
            orchestrator_model=eff_orch_model,
        )

    excl_skills = sess.get("excluded_skills", [])

    # 4. Standard egyedi modell hívás (opcionális RAG támogatással nagy szöveges fájlokra)
    effective_prompt = prompt.strip() or "Elemezd és értelmezd a csatolt képeket / fájlokat."
    rag_notes = []
    effective_attachments = _resolve_scoped_attachments()
    if use_rag and clean_attachments:
        try:
            import VertexVectorRag as vrag
            image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
            rag_targets = [p for p in clean_attachments if os.path.splitext(p)[1].lower() not in image_exts]
            if rag_targets:
                rag_ctx, rag_stats = vrag.retrieve_relevant_chunks(effective_prompt, rag_targets, top_k=6, min_file_kb=28.0)
                if rag_ctx:
                    effective_prompt = f"{rag_ctx}\n\n{effective_prompt}"
                    rag_targets_low = {os.path.normpath(p).lower() for p in rag_targets}
                    effective_attachments = [p for p in effective_attachments if os.path.normpath(p).lower() not in rag_targets_low]
                    rag_notes = rag_stats
        except Exception:
            pass

    import hashlib as _hl
    eff_custom_sys = custom_sys
    eff_sdk_options = dict(sdk_options) if isinstance(sdk_options, dict) else {}
    if execution_mode == "grill_me":
        eff_custom_sys = f"{custom_sys.strip()}\n\n{_GRILL_ME_SYSTEM_PROTOCOL}" if (custom_sys and custom_sys.strip()) else _GRILL_ME_SYSTEM_PROTOCOL
        eff_sdk_options["enable_local_tools"] = True
        eff_sdk_options["enable_ask_question"] = True
    elif execution_mode == "plan":
        eff_custom_sys = f"{custom_sys.strip()}\n\n{_PLAN_MODE_SYSTEM_PROTOCOL}" if (custom_sys and custom_sys.strip()) else _PLAN_MODE_SYSTEM_PROTOCOL
        eff_sdk_options["enable_local_tools"] = True

    sys_hash = _hl.sha256((eff_custom_sys or "").encode("utf-8")).hexdigest()[:16]
    prev_ix_id = None
    if (
        not custom_scope_active
        and execution_mode == "standard"
        and sess.get("last_interaction_id")
        and sess.get("last_interaction_model") == model
        and sess.get("last_interaction_sys_hash") == sys_hash
        and not referenced_sessions
        and not use_rag
    ):
        prev_ix_id = sess.get("last_interaction_id")

    res1 = _execute_model_call(
        prompt=effective_prompt,
        model=model,
        thinking_level=thinking_level,
        context_files=(clean_attachments if prev_ix_id else effective_attachments),
        conversation_history=history_turns,
        system_instruction=eff_custom_sys,
        referenced_sessions=referenced_sessions,
        web_search=web_search,
        session_id=session_id,
        excluded_files=excl_files,
        excluded_skills=excl_skills,
        auto_inject=auto_inject,
        sdk_options=eff_sdk_options,
        previous_interaction_id=prev_ix_id,
        on_stream_event=on_stream_event,
    )

    # Ha a gondolkodás közben a felhasználó hozzáfűzött valamit (Non-Destructive Mid-Flight Steer),
    # NE dobjuk el res1-et, hanem folytassuk/finomítsuk vele!
    queued_steers = _pop_direct_steers(session_id)
    if queued_steers and res1.get("success"):
        steer_text = "\n".join([f"- [{s['timestamp']}]: {s['text']}" for s in queued_steers])
        steer_prompt = (
            f"Az alábbi előzetes választ már elkészítetted az eredeti kérdésre:\n\n"
            f"<draft_answer>\n{res1['answer_text']}\n</draft_answer>\n\n"
            f"<user_mid_flight_clarifications>\n{steer_text}\n</user_mid_flight_clarifications>\n\n"
            f"A felhasználó menet közben a fenti kiegészítést fűzte hozzá. Tartsd meg az eddigi helyes részeket, "
            f"és egészítsd ki / pontosítsd a választ ezen új szempontok alapján!"
        )
        res_refined = _execute_model_call(
            prompt=steer_prompt,
            model=model,
            thinking_level=thinking_level,
            context_files=[],
            conversation_history=[],
            system_instruction=custom_sys,
            referenced_sessions=[],
            web_search=web_search,
            session_id=session_id,
            excluded_files=excl_files,
            excluded_skills=excl_skills,
            auto_inject=auto_inject,
            sdk_options=sdk_options,
        )
        if res_refined.get("success"):
            res1["answer_text"] = res_refined["answer_text"]
            res1["thought_text"] = (res1["thought_text"] + "\n\n--- Mid-Flight Steer Refinement ---\n" + res_refined["thought_text"]).strip()
            res1["tokens"]["total"] += res_refined["tokens"]["total"]
            res1["cost_usd"] = round(res1["cost_usd"] + res_refined["cost_usd"], 6)

    ai_msg_id = f"msg_{int(time.time()*1000)+1}_{uuid.uuid4().hex[:4]}"
    ai_msg = {
        "id": ai_msg_id,
        "role": "model",
        "execution_mode": execution_mode,
        "model": res1["model"],
        "thinking_level": res1["thinking_level"],
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "thought_text": res1["thought_text"],
        "answer_text": res1["answer_text"],
        "tokens": res1["tokens"],
        "cost_usd": res1["cost_usd"],
        "injected_skills": res1.get("injected_skills", []),
        "grounding_files": res1.get("grounding_files", []),
        "mcp_calls": res1.get("mcp_calls", []),
        "rag_stats": rag_notes,
        "interaction_id": res1.get("interaction_id"),
    }
    if not res1.get("success"):
        ai_msg["error"] = res1.get("answer_text")
        add_session_diagnostic(
            sess,
            severity="error",
            source="vertex_api",
            title="Modell hívási hiba",
            message=res1.get("answer_text", "Hiba történt a modell hívása során"),
            target_msg_id=ai_msg_id,
            recoverable=True
        )

    # 4. Ha be van kapcsolva a COMPARE mód (második modell összehasonlítása)
    if compare_model and compare_model != model:
        res2 = _execute_model_call(
            prompt=prompt,
            model=compare_model,
            thinking_level=compare_thinking_level,
            context_files=effective_attachments if included_files is not None else clean_attachments,
            conversation_history=history_turns,
            system_instruction=custom_sys,
            referenced_sessions=referenced_sessions,
            web_search=web_search,
            session_id=session_id,
            excluded_files=excl_files,
            excluded_skills=excl_skills,
            auto_inject=auto_inject,
            sdk_options=sdk_options,
        )
        ai_msg["compare_data"] = {
            "model": res2["model"],
            "thinking_level": res2["thinking_level"],
            "thought_text": res2["thought_text"],
            "answer_text": res2["answer_text"],
            "tokens": res2["tokens"],
            "cost_usd": res2["cost_usd"],
            "injected_skills": res2.get("injected_skills", [])
        }

    msgs.append(ai_msg)

    sess["async_running"] = False
    sess["swarm_session_id"] = None
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sess["current_model"] = model
    sess["current_thinking_level"] = thinking_level
    if res1.get("interaction_id") and not custom_scope_active:
        sess["last_interaction_id"] = res1["interaction_id"]
        sess["last_interaction_model"] = model
        sess["last_interaction_sys_hash"] = sys_hash
    else:
        sess["last_interaction_id"] = None

    _save_session_atomic(session_id, sess)

    # Cím auto-generálása a kontextus alapján ha még új / alapértelmezett csevegés (mentés UTÁN, különben a lemezről visszaolvasva felülírná az ai_msg-t)
    is_untitled = not sess.get("title") or sess.get("title") in ("Új beszélgetés", "New conversation", "Névtelen csevegés") or sess.get("title") == prompt.strip()[:45] + ("..." if len(prompt.strip()) > 45 else "") or sess.get("title").startswith("Új beszélgetés")
    if is_untitled and prompt.strip():
        try:
            sess = generate_session_title(session_id, prompt)
        except Exception as e:
            print(f"[VertexWebConsole] Címgenerálás hiba a válasz után: {e}")

    return get_session(session_id)

def save_message_edit_only(
    session_id: str,
    message_id: str,
    new_text: str,
    attachments: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Módosítja egy üzenet szövegét és csatolmányait újragenerálás nélkül."""
    with _get_session_lock(session_id):
        sess = get_session(session_id)
        msgs = sess.get("messages", [])
        target_msg = None
        for m in msgs:
            if m.get("id") == message_id:
                target_msg = m
                break
        if target_msg is None:
            return sess
        target_msg["text"] = (new_text or "").strip()
        target_msg["edited_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if attachments is not None:
            clean_att = [os.path.normpath(str(p).strip().strip('"').strip("'")) for p in attachments if p and str(p).strip()]
            target_msg["attachments"] = clean_att
        sess["last_interaction_id"] = None
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
    return get_session(session_id)


def save_user_message_draft(
    session_id: str,
    prompt: str,
    attachments: Optional[List[str]] = None,
    referenced_sessions: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Új user üzenet mentése a sessionbe AI-válasz generálása nélkül."""
    clean_prompt = (prompt or "").strip()
    clean_attachments = [
        os.path.normpath(str(p).strip().strip('"').strip("'"))
        for p in (attachments or [])
        if p and str(p).strip()
    ]
    clean_refs = list(referenced_sessions or [])
    if not clean_prompt and not clean_attachments and not clean_refs:
        return {"error": "Üres üzenet nem menthető."}
    with _get_session_lock(session_id):
        sess = get_session(session_id)
        if not sess or sess.get("error"):
            return sess or {"error": "Session not found"}
        user_msg_id = f"msg_{int(time.time()*1000)}_{uuid.uuid4().hex[:4]}"
        user_msg = {
            "id": user_msg_id,
            "role": "user",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "text": clean_prompt,
            "attachments": clean_attachments,
            "referenced_sessions": clean_refs,
            "saved_draft": True,
        }
        sess.setdefault("messages", []).append(user_msg)
        sess["last_interaction_id"] = None
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
    updated_sess = get_session(session_id)
    return {
        "success": True,
        "message_id": user_msg_id,
        "session": updated_sess,
    }


@_single_chat_job("standalone")
def edit_message(
    session_id: str,
    message_id: str,
    new_text: str,
    model: Optional[str] = None,
    thinking_level: Optional[str] = None,
    attachments: Optional[List[str]] = None,
    execution_mode: Optional[str] = None,
    async_swarm: bool = True,
    enable_checkpoints: Optional[bool] = None,
    use_rag: Optional[bool] = None,
    circuit_breaker_usd: Optional[float] = None,
    custom_swarm_config: Optional[Dict[str, Any]] = None,
    sdk_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Szerkeszt egy korábbi felhasználói üzenetet és újragenerálja a válaszokat az eredeti vagy a választott modellel/swarmmal."""
    sess = get_session(session_id)
    msgs = sess.get("messages", [])

    target_idx = -1
    for idx, m in enumerate(msgs):
        if m.get("id") == message_id and m.get("role") == "user":
            target_idx = idx
            break

    if target_idx == -1:
        return sess

    # Megvizsgáljuk a közvetlenül utána következő AI válaszüzenetet (ha létezik)
    following_ai_msg = msgs[target_idx + 1] if (target_idx + 1 < len(msgs) and msgs[target_idx + 1].get("role") == "model") else None

    # Eredeti vagy explicit kért execution_mode feloldása
    if execution_mode:
        target_mode = execution_mode
    elif model and model.startswith("swarm-"):
        target_mode = model.replace("swarm-", "")
    elif following_ai_msg and following_ai_msg.get("execution_mode"):
        target_mode = following_ai_msg.get("execution_mode")
    elif following_ai_msg and following_ai_msg.get("model", "").startswith("swarm-"):
        target_mode = following_ai_msg.get("model").replace("swarm-", "")
    elif msgs[target_idx].get("execution_mode"):
        target_mode = msgs[target_idx].get("execution_mode")
    else:
        target_mode = "standard"

    eff_custom_swarm = custom_swarm_config
    if eff_custom_swarm is None and target_mode == "custom_swarm":
        eff_custom_swarm = (
            msgs[target_idx].get("custom_swarm_config")
            or (following_ai_msg.get("custom_swarm_config") if following_ai_msg else None)
        )
    eff_sdk_opts = sdk_options if sdk_options is not None else msgs[target_idx].get("sdk_options")

    is_swarm = target_mode in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm")

    # Modell név meghatározása
    if model and not model.startswith("swarm-"):
        use_model = model
    elif is_swarm:
        use_model = f"swarm-{target_mode}"
    elif following_ai_msg and following_ai_msg.get("model") and not following_ai_msg.get("model").startswith("swarm-"):
        use_model = following_ai_msg.get("model")
    else:
        use_model = sess.get("current_model", "gemini-4-neon")

    use_thinking = thinking_level or (following_ai_msg.get("thinking_level") if following_ai_msg else None) or sess.get("current_thinking_level") or "HIGH"

    # Felhasználói üzenet frissítése (szöveg, időbélyeg, mód, opcionális új csatolmányok)
    edit_prompt = new_text.strip()
    msgs[target_idx]["text"] = edit_prompt
    msgs[target_idx]["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    msgs[target_idx]["execution_mode"] = target_mode
    if target_mode == "custom_swarm" and isinstance(eff_custom_swarm, dict):
        msgs[target_idx]["custom_swarm_config"] = eff_custom_swarm
    if isinstance(eff_sdk_opts, dict) and eff_sdk_opts:
        msgs[target_idx]["sdk_options"] = eff_sdk_opts
    if attachments is not None:
        clean_att = [os.path.normpath(str(p).strip().strip('"').strip("'")) for p in attachments if p and str(p).strip()]
        msgs[target_idx]["attachments"] = clean_att

    active_attachments = msgs[target_idx].get("attachments", [])
    ref_sessions = msgs[target_idx].get("referenced_sessions", [])
    web_search = msgs[target_idx].get("web_search", True)
    use_checkpoints = bool(enable_checkpoints) if enable_checkpoints is not None else bool(msgs[target_idx].get("enable_checkpoints", sess.get("enable_checkpoints", False)))
    use_rag_val = bool(use_rag) if use_rag is not None else bool(msgs[target_idx].get("use_rag", sess.get("use_rag", False)))
    use_cb_usd = float(circuit_breaker_usd) if circuit_breaker_usd is not None else float(msgs[target_idx].get("circuit_breaker_usd", sess.get("circuit_breaker_usd", 0.0)) or 0.0)
    custom_sys = sess.get("custom_system_prompt")
    excl_files = sess.get("excluded_context_files", [])

    # Az ezt követő összes korábbi választ eldobjuk
    msgs = msgs[:target_idx + 1]
    sess["messages"] = msgs
    sess["last_interaction_id"] = None

    if is_swarm:
        history_lines = []
        for m in msgs[:-1]:
            r_str = "Felhasználó" if m.get("role") == "user" else "AI"
            history_lines.append(f"[{r_str}]: {m.get('text', '') or m.get('answer_text', '')}")
        hist_ctx = "\n\n".join(history_lines)

        sw_session_id = f"{target_mode}_{session_id}_{int(time.time())}"
        combined_context_files = get_all_session_attachments(sess, active_attachments, excluded_files=excl_files)

        return _launch_or_run_swarm_chat_job(
            session_id=session_id,
            sw_session_id=sw_session_id,
            user_prompt=edit_prompt,
            hist_ctx=hist_ctx,
            context_files=combined_context_files,
            execution_mode=target_mode,
            thinking_level=use_thinking,
            enable_checkpoints=use_checkpoints,
            use_rag=use_rag_val,
            circuit_breaker_usd=use_cb_usd,
            auto_inject=bool(sess.get("auto_inject", False)),
            web_search=web_search,
            custom_sys=custom_sys,
            sess=sess,
            async_swarm=async_swarm,
            target_msg_id=None,
            err_prefix="⚠️ **Hiba történt a Swarm futtatása során:**",
            err_title="Swarm szerkesztési futás megszakadt",
            custom_swarm_config=eff_custom_swarm,
        )

    else:
        history_turns = []
        for m in msgs[:-1]:
            history_turns.append({"role": m["role"], "text": _get_effective_message_text(m)})

        res = _execute_model_call(
            prompt=new_text.strip(),
            model=use_model,
            thinking_level=use_thinking,
            context_files=active_attachments,
            conversation_history=history_turns,
            system_instruction=custom_sys,
            referenced_sessions=ref_sessions,
            web_search=web_search,
            session_id=session_id,
            excluded_files=sess.get("excluded_context_files", []),
            excluded_skills=sess.get("excluded_skills", []),
            auto_inject=bool(sess.get("auto_inject", False)),
            sdk_options=eff_sdk_opts,
        )

        ai_msg = {
            "id": f"msg_{int(time.time()*1000)+1}_{uuid.uuid4().hex[:4]}",
            "role": "model",
            "model": res["model"],
            "thinking_level": res["thinking_level"],
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "thought_text": res["thought_text"],
            "answer_text": res["answer_text"],
            "tokens": res["tokens"],
            "cost_usd": res["cost_usd"],
            "execution_mode": "standard",
            "injected_skills": res.get("injected_skills", [])
        }
        msgs.append(ai_msg)

        sess["async_running"] = False
        sess["swarm_session_id"] = None
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
        return get_session(session_id)

def delete_message(session_id: str, message_id: str) -> Dict[str, Any]:
    """Töröl egy adott üzenetet a sessionből (és naplózza a törölt swarm_session_id-t, hogy az öngyógyítás ne hozza vissza)."""
    with _get_session_lock(session_id):
        sess = get_session(session_id)
        msgs = sess.get("messages", [])
        deleted_sw = [m.get("swarm_session_id") for m in msgs if m.get("id") == message_id and m.get("swarm_session_id")]
        if deleted_sw:
            existing_del = list(sess.get("deleted_swarm_ids") or [])
            for sid in deleted_sw:
                if sid not in existing_del:
                    existing_del.append(sid)
            sess["deleted_swarm_ids"] = existing_del[-50:]
        sess["messages"] = [m for m in msgs if m.get("id") != message_id]
        sess["last_interaction_id"] = None
        if deleted_sw and sess.get("swarm_session_id") in deleted_sw and not get_active_chat_job(session_id):
            sess["async_running"] = False
            sess["swarm_session_id"] = None
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
    return get_session(session_id)


def abort_session_run(session_id: str) -> Dict[str, Any]:
    """Kézi megállítás: törli a beragadt async_running jelzőt, felszabadítja az aktív job slotot és lezárja az esetleges futó swarm állapotot."""
    cancel_pending_interactions(session_id)
    _release_chat_job(session_id)
    with _get_session_lock(session_id):
        fp = os.path.join(SESSIONS_DIR, f"{session_id}.json")
        if os.path.exists(fp):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    sess = json.load(f)
                sw_ids = set()
                if sess.get("swarm_session_id"):
                    sw_ids.add(sess.get("swarm_session_id"))
                if os.path.isdir(SWARM_SESSIONS_DIR):
                    for fn in os.listdir(SWARM_SESSIONS_DIR):
                        if fn.endswith(".json") and f"_{session_id}_" in fn:
                            sw_ids.add(fn[:-5])
                for sw_id in sw_ids:
                    try:
                        import VertexSwarm as _vswarm
                        _vswarm.resume_swarm_session(sw_id, abort=True)
                    except Exception:
                        pass
                    sw_fp = os.path.join(SWARM_SESSIONS_DIR, f"{sw_id}.json")
                    if os.path.exists(sw_fp):
                        try:
                            with open(sw_fp, "r", encoding="utf-8") as sf:
                                sw_data = json.load(sf)
                            if sw_data.get("active") is True:
                                sw_data["active"] = False
                                sw_data["paused"] = False
                                sw_data["status"] = "ABORTED"
                                sw_data["current_phase_name"] = "Felhasználó által megszakítva"
                                with open(sw_fp, "w", encoding="utf-8") as sf:
                                    json.dump(sw_data, sf, ensure_ascii=False, indent=2)
                        except Exception:
                            pass
                sess["async_running"] = False
                sess["swarm_session_id"] = None
                sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _save_session_atomic(session_id, sess)
            except Exception:
                pass
    return get_session(session_id)

def toggle_bookmark(session_id: str, message_id: str, bookmarked: Optional[bool] = None) -> Dict[str, Any]:
    """Könyvjelző állapotának ki/be kapcsolása egy üzeneten."""
    sess = get_session(session_id)
    found = False
    new_state = False
    for m in sess.get("messages", []):
        if m.get("id") == message_id:
            curr = m.get("bookmarked", False)
            new_state = not curr if bookmarked is None else bool(bookmarked)
            m["bookmarked"] = new_state
            found = True
            break
    if found:
        _save_session_atomic(session_id, sess)
        return {"status": "OK", "session_id": session_id, "message_id": message_id, "bookmarked": new_state}
    return {"error": "Message not found"}

@_single_chat_job("standalone")
def regenerate_message(
    session_id: str,
    message_id: str,
    model: Optional[str] = None,
    thinking_level: Optional[str] = None,
    execution_mode: Optional[str] = None,
    async_swarm: bool = True,
    enable_checkpoints: Optional[bool] = None,
    use_rag: Optional[bool] = None,
    circuit_breaker_usd: Optional[float] = None,
    custom_swarm_config: Optional[Dict[str, Any]] = None,
    sdk_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Újragenerálja a megadott AI válaszüzenetet az eredeti vagy a választott modellel/swarmmal."""
    sess = get_session(session_id)
    msgs = sess.get("messages", [])

    target_idx = -1
    for idx, m in enumerate(msgs):
        if m.get("id") == message_id and m.get("role") == "model":
            target_idx = idx
            break

    if target_idx == -1:
        return sess

    prev_user_msg = None
    prev_user_idx = -1
    for idx in range(target_idx - 1, -1, -1):
        if msgs[idx].get("role") == "user":
            prev_user_msg = msgs[idx]
            prev_user_idx = idx
            break

    if not prev_user_msg:
        return sess

    orig_model = msgs[target_idx].get("model") or ""
    orig_exec_mode = msgs[target_idx].get("execution_mode") or prev_user_msg.get("execution_mode") or "standard"
    if orig_model.startswith("swarm-"):
        orig_exec_mode = orig_model.replace("swarm-", "")

    if execution_mode:
        target_exec_mode = execution_mode
    elif model and model.startswith("swarm-"):
        target_exec_mode = model.replace("swarm-", "")
    elif model and not model.startswith("swarm-"):
        target_exec_mode = "standard"
    else:
        target_exec_mode = orig_exec_mode

    eff_custom_swarm = custom_swarm_config
    if eff_custom_swarm is None and target_exec_mode == "custom_swarm":
        eff_custom_swarm = (
            msgs[target_idx].get("custom_swarm_config")
            or prev_user_msg.get("custom_swarm_config")
        )
    eff_sdk_opts = sdk_options if sdk_options is not None else prev_user_msg.get("sdk_options")

    is_swarm = target_exec_mode in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm")

    if model and not model.startswith("swarm-"):
        target_model = model
    elif is_swarm:
        target_model = f"swarm-{target_exec_mode}"
    elif orig_model and not orig_model.startswith("swarm-"):
        target_model = orig_model
    else:
        target_model = sess.get("current_model", "gemini-4-neon")

    use_thinking = thinking_level or msgs[target_idx].get("thinking_level") or sess.get("current_thinking_level") or "HIGH"
    custom_sys = sess.get("custom_system_prompt")
    excl_files = sess.get("excluded_context_files", [])
    ref_sessions = prev_user_msg.get("referenced_sessions", [])
    active_attachments = prev_user_msg.get("attachments", [])
    web_search = prev_user_msg.get("web_search", True)
    use_checkpoints = bool(enable_checkpoints) if enable_checkpoints is not None else bool(prev_user_msg.get("enable_checkpoints", sess.get("enable_checkpoints", False)))
    use_rag_val = bool(use_rag) if use_rag is not None else bool(prev_user_msg.get("use_rag", sess.get("use_rag", False)))
    use_cb_usd = float(circuit_breaker_usd) if circuit_breaker_usd is not None else float(prev_user_msg.get("circuit_breaker_usd", sess.get("circuit_breaker_usd", 0.0)) or 0.0)

    # Az aktuális AI üzenet utáni esetleges ágat levágjuk
    msgs = msgs[:target_idx + 1]
    sess["messages"] = msgs

    if is_swarm:
        history_lines = []
        if prev_user_idx > 0:
            for m in msgs[:prev_user_idx]:
                r_str = "Felhasználó" if m.get("role") == "user" else "AI"
                history_lines.append(f"[{r_str}]: {m.get('text', '') or m.get('answer_text', '')}")
        hist_ctx = "\n\n".join(history_lines)

        sw_session_id = f"{target_exec_mode}_{session_id}_{int(time.time())}"
        regen_prompt = prev_user_msg.get("text", "")

        msgs[target_idx]["model"] = target_model
        msgs[target_idx]["thinking_level"] = use_thinking
        msgs[target_idx]["execution_mode"] = target_exec_mode
        msgs[target_idx]["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msgs[target_idx]["thought_text"] = "Swarm újragenerálás folyamatban..."
        msgs[target_idx]["answer_text"] = ""
        msgs[target_idx]["swarm_session_id"] = sw_session_id

        combined_context_files = get_all_session_attachments(sess, active_attachments, excluded_files=excl_files)

        return _launch_or_run_swarm_chat_job(
            session_id=session_id,
            sw_session_id=sw_session_id,
            user_prompt=regen_prompt,
            hist_ctx=hist_ctx,
            context_files=combined_context_files,
            execution_mode=target_exec_mode,
            thinking_level=use_thinking,
            enable_checkpoints=use_checkpoints,
            use_rag=use_rag_val,
            circuit_breaker_usd=use_cb_usd,
            auto_inject=bool(sess.get("auto_inject", False)),
            web_search=web_search,
            custom_sys=custom_sys,
            sess=sess,
            async_swarm=async_swarm,
            target_msg_id=message_id,
            err_prefix="⚠️ Hiba történt a Swarm újragenerálása során:",
            err_title="Swarm újragenerálási hiba",
            custom_swarm_config=eff_custom_swarm,
        )

    else:
        history_turns = []
        if prev_user_idx > 0:
            for m in msgs[:prev_user_idx]:
                history_turns.append({"role": m["role"], "text": _get_effective_message_text(m)})

        res = _execute_model_call(
            prompt=prev_user_msg.get("text", ""),
            model=target_model,
            thinking_level=use_thinking,
            context_files=active_attachments,
            conversation_history=history_turns,
            system_instruction=custom_sys,
            referenced_sessions=ref_sessions,
            web_search=web_search,
            session_id=session_id,
            excluded_files=sess.get("excluded_context_files", []),
            excluded_skills=sess.get("excluded_skills", []),
            auto_inject=bool(sess.get("auto_inject", False)),
            sdk_options=eff_sdk_opts,
        )

        msgs[target_idx]["model"] = res["model"]
        msgs[target_idx]["thinking_level"] = res["thinking_level"]
        msgs[target_idx]["execution_mode"] = "standard"
        msgs[target_idx]["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msgs[target_idx]["thought_text"] = res["thought_text"]
        msgs[target_idx]["answer_text"] = res["answer_text"]
        msgs[target_idx]["tokens"] = res["tokens"]
        msgs[target_idx]["cost_usd"] = res["cost_usd"]
        msgs[target_idx]["injected_skills"] = res.get("injected_skills", [])
        msgs[target_idx]["mcp_calls"] = res.get("mcp_calls", [])
        if not res.get("success"):
            msgs[target_idx]["error"] = res.get("answer_text")
            add_session_diagnostic(
                sess,
                severity="error",
                source="vertex_api",
                title="Modell újragenerálási hiba",
                message=res.get("answer_text", "Hiba történt a modell hívása során"),
                target_msg_id=message_id,
                recoverable=True
            )

        sess["async_running"] = False
        sess["swarm_session_id"] = None
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
        return get_session(session_id)

@_single_chat_job("standalone")
def compare_regenerate_message(
    session_id: str,
    message_id: str,
    compare_model: str,
    compare_thinking_level: str = "HIGH",
    execution_mode: Optional[str] = None,
    custom_swarm_config: Optional[Dict[str, Any]] = None,
    async_swarm: bool = True,
    sdk_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compare újraírás: Egy meglévő AI válaszhoz generál egy összehasonlító választ (egyedi modellel vagy Swarm/Quick Swarm módban)."""
    sess = get_session(session_id)
    msgs = sess.get("messages", [])

    target_idx = -1
    for idx, m in enumerate(msgs):
        if m.get("id") == message_id:
            target_idx = idx
            break

    if target_idx == -1:
        sys.stderr.write(f"[VertexWebConsole] compare_regenerate_message: target_idx==-1 (session={session_id}, message={message_id})\n")
        sys.stderr.flush()
        return {"error": f"Target message '{message_id}' not found in session '{session_id}'.", "session_id": session_id}

    prev_user_msg = None
    prev_user_idx = -1
    for idx in range(target_idx - 1, -1, -1):
        if msgs[idx].get("role") == "user":
            prev_user_msg = msgs[idx]
            prev_user_idx = idx
            break

    if not prev_user_msg:
        sys.stderr.write(f"[VertexWebConsole] compare_regenerate_message: no prev_user_msg (session={session_id}, message={message_id})\n")
        sys.stderr.flush()
        return {"error": "No preceding user prompt found for the selected message.", "session_id": session_id}

    custom_sys = sess.get("custom_system_prompt")
    ref_sessions = prev_user_msg.get("referenced_sessions", [])

    eff_mode = execution_mode
    if not eff_mode and isinstance(compare_model, str) and compare_model.startswith("swarm-"):
        eff_mode = compare_model.replace("swarm-", "", 1)

    is_swarm = eff_mode in ("auto_orchestrator", "debate_v2", "ensemble_audit", "patch_v2", "coding_v2", "pa_yaml_audit", "custom_swarm")
    if is_swarm:
        if eff_mode == "custom_swarm":
            if not (isinstance(custom_swarm_config, dict) and isinstance(custom_swarm_config.get("stages"), list) and custom_swarm_config.get("stages")):
                fallback_cfg = msgs[target_idx].get("custom_swarm_config") or prev_user_msg.get("custom_swarm_config")
                if isinstance(fallback_cfg, dict) and isinstance(fallback_cfg.get("stages"), list) and fallback_cfg.get("stages"):
                    custom_swarm_config = fallback_cfg
                else:
                    return {"error": "Missing Custom Swarm pipeline configuration (stages) for comparison.", "session_id": session_id}
        active_attachments = get_all_session_attachments(
            sess,
            prev_user_msg.get("attachments", []),
            excluded_files=sess.get("excluded_context_files", []),
        )
        hist_lines = []
        if prev_user_idx > 0:
            for m in msgs[:prev_user_idx]:
                role_lbl = "USER" if m.get("role") == "user" else "ASSISTANT"
                content_txt = (m.get("text") or m.get("answer_text") or "").strip()
                if content_txt:
                    hist_lines.append(f"[{role_lbl}]: {content_txt}")
        hist_ctx = "\n\n".join(hist_lines)
        sw_session_id = f"sw_cmp_{int(time.time()*1000)}_{uuid.uuid4().hex[:6]}"
        return _launch_or_run_swarm_chat_job(
            session_id=session_id,
            sw_session_id=sw_session_id,
            user_prompt=prev_user_msg.get("text", ""),
            hist_ctx=hist_ctx,
            context_files=active_attachments,
            execution_mode=eff_mode,
            thinking_level=compare_thinking_level or "HIGH",
            enable_checkpoints=bool(sess.get("enable_checkpoints", False)),
            use_rag=bool(sess.get("use_rag", False)),
            circuit_breaker_usd=float(sess.get("circuit_breaker_usd", 5.0) or 5.0),
            auto_inject=bool(sess.get("auto_inject", False)),
            web_search=prev_user_msg.get("web_search", True),
            custom_sys=custom_sys,
            sess=sess,
            async_swarm=async_swarm,
            target_msg_id=message_id,
            err_prefix="⚠️ Comparison Swarm execution failed:",
            err_title="Comparison Swarm error",
            custom_swarm_config=custom_swarm_config if eff_mode == "custom_swarm" else None,
            compare_target=True,
        )

    history_turns = []
    if prev_user_idx > 0:
        for m in msgs[:prev_user_idx]:
            history_turns.append({"role": m["role"], "text": _get_effective_message_text(m)})

    res2 = _execute_model_call(
        prompt=prev_user_msg.get("text", ""),
        model=compare_model,
        thinking_level=compare_thinking_level,
        context_files=prev_user_msg.get("attachments", []),
        conversation_history=history_turns,
        system_instruction=custom_sys,
        referenced_sessions=ref_sessions,
        web_search=prev_user_msg.get("web_search", True),
        session_id=session_id,
        excluded_files=sess.get("excluded_context_files", []),
        excluded_skills=sess.get("excluded_skills", []),
        auto_inject=bool(sess.get("auto_inject", False)),
        sdk_options=sdk_options if sdk_options is not None else prev_user_msg.get("sdk_options"),
    )

    msgs[target_idx]["compare_data"] = {
        "model": res2["model"],
        "thinking_level": res2["thinking_level"],
        "thought_text": res2["thought_text"],
        "answer_text": res2["answer_text"],
        "tokens": res2["tokens"],
        "cost_usd": res2["cost_usd"],
        "injected_skills": res2.get("injected_skills", []),
        "mcp_calls": res2.get("mcp_calls", []),
    }
    msgs[target_idx]["compare_regenerated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)
    return get_session(session_id)

def _normalize_zs_model_name(raw_name: str) -> Tuple[str, str]:
    raw = str(raw_name or "").strip()
    norm = re.sub(r"\s+", "-", raw.lower()).replace("models/", "")
    supported = {
        "gemini-4-carbon", "gemini-4-argon", "gemini-4-neon", "gemini-4-hydrogen",
        "gemini-3.8-flash", "gemini-3.1-pro-preview", "gemini-2.5-pro",
        "gemini-2.0-flash", "gemini-1.5-pro",
    }
    if norm in supported:
        return norm, (raw or norm)
    return "gemini-4-neon", (raw or "gemini-4-neon")


def _parse_zs_chat_markdown(
    clean_path: str,
    raw_text: str,
    use_system_prompt: bool = False,
    max_turns: Optional[int] = None,
) -> Tuple[str, str, str, List[Dict[str, Any]], str, str, Dict[str, Any]]:
    """Parses a Zone Studio (zs-chat) Markdown export with <!-- ais-turn: {...} --> metadata."""
    import GDriveCliBridge as gdrive_cli

    file_title = os.path.basename(clean_path)
    zs_meta: Dict[str, Any] = {}
    m_zs = re.search(r"<!--\s*zs-chat:\s*(\{.*?\})\s*-->", raw_text[:4096])
    if m_zs:
        try:
            zs_meta = json.loads(m_zs.group(1))
            if zs_meta.get("title"):
                file_title = str(zs_meta["title"]).strip()
        except Exception:
            pass

    turn_pattern = re.compile(r"^<!--\s*ais-turn:\s*(\{.*?\})\s*-->\s*$", re.MULTILINE)
    matches = list(turn_pattern.finditer(raw_text))

    # Extract system instruction before first turn
    ai_sys_text = ""
    header_part = raw_text[:matches[0].start()] if matches else raw_text
    m_sys_hdr = re.search(r"^##\s*System Instructions[^\n]*\n", header_part, re.MULTILINE)
    if m_sys_hdr:
        ai_sys_text = header_part[m_sys_hdr.end():].strip()

    cache_dir = os.path.join(CONFIG_DIR, "AiStudioCache")
    os.makedirs(cache_dir, exist_ok=True)

    # Pre-collect Drive IDs for batch metadata + caching
    all_drive_ids: List[str] = []
    parsed_turn_metas: List[Dict[str, Any]] = []
    for m in matches:
        try:
            tmeta = json.loads(m.group(1))
        except Exception:
            tmeta = {}
        parsed_turn_metas.append(tmeta)
        for att in (tmeta.get("attachments") or []):
            if isinstance(att, dict) and att.get("driveId"):
                all_drive_ids.append(str(att["driveId"]).strip())

    drive_available = bool(all_drive_ids and gdrive_cli.is_available())
    drive_meta = gdrive_cli.get_files_metadata_batch(all_drive_ids) if drive_available else {}

    messages: List[Dict[str, Any]] = []
    detected_models: List[str] = []
    u_att_tok = 0
    u_txt_tok = 0
    m_ans_tok = 0

    for idx, m in enumerate(matches):
        tmeta = parsed_turn_metas[idx]
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
        body = raw_text[start:end].strip()

        role = str(tmeta.get("role") or "user").lower()
        turn_model_raw = str(tmeta.get("model") or "")

        # Strip leading ## User / ## Model (...) heading
        m_head = re.match(r"^##\s*(User|Model(?:\s*\(([^)]+)\))?)\s*(?:\r?\n|$)", body, re.IGNORECASE)
        if m_head:
            if m_head.group(2) and not turn_model_raw:
                turn_model_raw = m_head.group(2).strip()
            body = body[m_head.end():].strip()

        if turn_model_raw:
            detected_models.append(turn_model_raw)

        ts_str = ""
        raw_ts = tmeta.get("timestamp")
        if isinstance(raw_ts, (int, float)) and raw_ts > 0:
            try:
                ts_val = raw_ts / 1000.0 if raw_ts > 1e11 else float(raw_ts)
                ts_str = datetime.fromtimestamp(ts_val).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                ts_str = ""
        if not ts_str:
            ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if role == "user":
            local_atts: List[str] = []
            drive_atts: List[Dict[str, Any]] = []
            turn_att_tok = 0

            for a_idx, att in enumerate(tmeta.get("attachments") or []):
                if not isinstance(att, dict):
                    continue
                att_id = str(att.get("id") or f"att_{idx}_{a_idx}").strip()
                att_name = str(att.get("name") or f"attachment_{a_idx}").strip()
                att_kind = str(att.get("kind") or "text").lower()
                att_mime = str(att.get("mimeType") or "").strip()
                att_size = int(att.get("size") or 0)
                att_tok = int(att.get("tokenCount") or 0)

                if "text" in att and isinstance(att.get("text"), str) and att.get("text"):
                    safe_fn = re.sub(r'[<>:"/\\|?*]', "_", att_name)
                    dest_path = os.path.join(cache_dir, f"{att_id}_{safe_fn}")
                    if not os.path.exists(dest_path):
                        with open(dest_path, "w", encoding="utf-8", newline="\n") as af:
                            af.write(att["text"])
                    local_atts.append(dest_path)
                    if att_tok <= 0:
                        att_tok = _approx_tokens(len(att["text"]))
                    turn_att_tok += att_tok
                elif att.get("driveId"):
                    fid = str(att["driveId"]).strip()
                    meta = drive_meta.get(fid, {})
                    ext = os.path.splitext(att_name)[1].lower()
                    if not ext:
                        if "pdf" in att_mime:
                            ext = ".pdf"
                        elif "png" in att_mime:
                            ext = ".png"
                        elif "jpeg" in att_mime or "jpg" in att_mime:
                            ext = ".jpg"
                        else:
                            ext = ".pdf"
                    cache_fp = os.path.join(cache_dir, f"{fid}{ext}")
                    if drive_available:
                        if "application/vnd.google-apps." in (att_mime or meta.get("mime_type", "")):
                            try:
                                exp = gdrive_cli.download_or_export(fid, att_name, att_mime or meta.get("mime_type", ""))
                                if exp.get("success") and exp.get("local_path") and os.path.isfile(exp["local_path"]):
                                    cache_fp = exp["local_path"]
                            except Exception:
                                pass
                        elif not os.path.exists(cache_fp):
                            try:
                                gdrive_cli.download_to_path(fid, cache_fp)
                            except Exception:
                                pass
                    if att_tok <= 0:
                        att_tok = _estimate_attachment_tokens(
                            local_path=cache_fp if os.path.isfile(cache_fp) else None,
                            mime_type=att_mime or meta.get("mime_type", ""),
                            size_bytes=att_size or meta.get("size_bytes", 0),
                            filename=att_name,
                        )
                    turn_att_tok += att_tok
                    drive_atts.append({
                        "kind": "driveImage" if att_kind == "image" else "driveDocument",
                        "id": fid,
                        "name": att_name or meta.get("name") or f"Drive_{fid}",
                        "size_bytes": att_size or meta.get("size_bytes", 0),
                        "size_kb": round((att_size or meta.get("size_bytes", 0)) / 1024, 1),
                        "mime_type": att_mime or meta.get("mime_type", ""),
                        "chunk_idx": idx,
                        "token_count": att_tok,
                        "local_path": cache_fp if os.path.isfile(cache_fp) else "",
                    })

            if not body and (local_atts or drive_atts):
                names = [os.path.basename(p) for p in local_atts] + [d["name"] for d in drive_atts]
                body = "\n".join(f"[Csatolt fájl: {n}]" for n in names)

            if body or local_atts or drive_atts:
                body_tok = int(tmeta.get("tokenCount") or 0) or _approx_tokens(len(body))
                u_txt_tok += body_tok
                u_att_tok += turn_att_tok
                u_tot = body_tok + turn_att_tok
                messages.append({
                    "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                    "role": "user",
                    "timestamp": ts_str,
                    "text": body,
                    "attachments": local_atts,
                    "drive_attachments": drive_atts,
                    "aistudio_token_count": u_tot,
                    "tokens": {"prompt": u_tot, "candidate": 0, "total": u_tot},
                })
        else:
            if body:
                m_norm, _ = _normalize_zs_model_name(turn_model_raw)
                c_tok = int(tmeta.get("tokenCount") or 0) or _approx_tokens(len(body))
                m_ans_tok += c_tok
                messages.append({
                    "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                    "role": "model",
                    "model": m_norm,
                    "thinking_level": "HIGH",
                    "timestamp": ts_str,
                    "thought_text": "",
                    "answer_text": body,
                    "tokens": {"prompt": 0, "candidate": c_tok, "total": c_tok},
                    "cost_usd": 0.0,
                })

    if max_turns and max_turns > 0:
        user_indices = [i for i, msg in enumerate(messages) if msg.get("role") == "user"]
        if len(user_indices) > max_turns:
            messages = messages[user_indices[-max_turns]:]

    last_raw_model = detected_models[-1] if detected_models else "gemini-4-neon"
    model, raw_model = _normalize_zs_model_name(last_raw_model)
    thinking_level = "HIGH"

    sys_tok = _approx_tokens(len(ai_sys_text)) if ai_sys_text else 0
    u_tot_tok = u_att_tok + u_txt_tok
    inp_tok = sys_tok + u_tot_tok
    out_tok = m_ans_tok
    tot_tok = inp_tok + out_tok

    aistudio_stats = {
        "system_tokens": sys_tok,
        "user_att_tok": u_att_tok,
        "user_text_tok": u_txt_tok,
        "user_total_tok": u_tot_tok,
        "model_ans_tok": m_ans_tok,
        "model_thought_tok": 0,
        "output_tokens": out_tok,
        "input_tokens": inp_tok,
        "total_tokens": tot_tok,
    }
    return model, raw_model, ai_sys_text, messages, file_title, thinking_level, aistudio_stats


def _parse_gemini_web_markdown(
    clean_path: str,
    raw_text: str,
    use_system_prompt: bool = False,
    max_turns: Optional[int] = None,
) -> Tuple[str, str, str, List[Dict[str, Any]], str, str, Dict[str, Any]]:
    """Parses a Gemini Web Markdown export (# you asked / # gemini response)."""
    file_title = os.path.basename(clean_path)
    lines = raw_text.splitlines()

    turns: List[Tuple[str, List[str]]] = []
    cur_role: Optional[str] = None
    cur_lines: List[str] = []
    fence_char = ""
    fence_len = 0

    for line in lines:
        stripped = line.lstrip()
        if fence_char:
            if stripped.startswith(fence_char * fence_len) and stripped.strip(fence_char).strip() == "":
                fence_char = ""
                fence_len = 0
        else:
            m_fence = re.match(r"^(```+|~~~+)", stripped)
            if m_fence:
                fence_char = m_fence.group(1)[0]
                fence_len = len(m_fence.group(1))
            elif re.match(r"^#\s*you asked\s*$", line, re.IGNORECASE):
                if cur_role is not None:
                    turns.append((cur_role, cur_lines))
                cur_role = "user"
                cur_lines = []
                continue
            elif re.match(r"^#\s*gemini response\s*$", line, re.IGNORECASE):
                if cur_role is not None:
                    turns.append((cur_role, cur_lines))
                cur_role = "model"
                cur_lines = []
                continue

        if cur_role is not None:
            cur_lines.append(line)

    if cur_role is not None:
        turns.append((cur_role, cur_lines))

    messages: List[Dict[str, Any]] = []
    u_txt_tok = 0
    m_ans_tok = 0
    last_ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for role, t_lines in turns:
        body = "\n".join(t_lines).strip()
        body = re.sub(r"(?:\r?\n)+\s*---\s*$", "", body).strip()
        if not body:
            continue

        ts_str = last_ts_str
        if role == "user":
            m_ts = re.match(r"^message time:\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s*(?:\r?\n|$)", body, re.IGNORECASE)
            if m_ts:
                ts_str = m_ts.group(1).strip()
                last_ts_str = ts_str
                body = body[m_ts.end():].strip()

            if not body:
                continue

            u_tok = _approx_tokens(len(body))
            u_txt_tok += u_tok
            messages.append({
                "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                "role": "user",
                "timestamp": ts_str,
                "text": body,
                "attachments": [],
                "drive_attachments": [],
                "aistudio_token_count": u_tok,
                "tokens": {"prompt": u_tok, "candidate": 0, "total": u_tok},
            })
        else:
            c_tok = _approx_tokens(len(body))
            m_ans_tok += c_tok
            messages.append({
                "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                "role": "model",
                "model": "gemini-4-neon",
                "thinking_level": "HIGH",
                "timestamp": ts_str,
                "thought_text": "",
                "answer_text": body,
                "tokens": {"prompt": 0, "candidate": c_tok, "total": c_tok},
                "cost_usd": 0.0,
            })

    if max_turns and max_turns > 0:
        user_indices = [i for i, msg in enumerate(messages) if msg.get("role") == "user"]
        if len(user_indices) > max_turns:
            messages = messages[user_indices[-max_turns]:]

    tot_tok = u_txt_tok + m_ans_tok
    aistudio_stats = {
        "system_tokens": 0,
        "user_att_tok": 0,
        "user_text_tok": u_txt_tok,
        "user_total_tok": u_txt_tok,
        "model_ans_tok": m_ans_tok,
        "model_thought_tok": 0,
        "output_tokens": m_ans_tok,
        "input_tokens": u_txt_tok,
        "total_tokens": tot_tok,
    }
    return "gemini-4-neon", "gemini-4-neon", "", messages, file_title, "HIGH", aistudio_stats


def _parse_ai_studio_file(
    clean_path: str,
    use_system_prompt: bool = False,
    max_turns: Optional[int] = None
) -> Tuple[str, str, str, List[Dict[str, Any]], str, str, Dict[str, Any]]:
    """
    Kiolvassa és feldolgozza egy Google AI Studio JSON, .prompt vagy Zone Studio (zs-chat) / Gemini Web .md fájl tartalmát.
    Visszatér: (model, raw_model, ai_sys_text, messages, file_title, thinking_level, aistudio_stats)
    """
    import GDriveCliBridge as gdrive_cli

    if not os.path.exists(clean_path):
        raise FileNotFoundError(f"Nem található fájl: {clean_path}")

    file_title = os.path.basename(clean_path)

    with open(clean_path, "r", encoding="utf-8", errors="ignore") as f:
        raw_text = f.read()

    if not raw_text.lstrip().startswith("{"):
        head_sample = raw_text[:65536]
        if "<!-- zs-chat:" in head_sample or "<!-- ais-turn:" in head_sample:
            return _parse_zs_chat_markdown(clean_path, raw_text, use_system_prompt=use_system_prompt, max_turns=max_turns)
        if re.search(r"^#\s*(?:you asked|gemini response)\s*$", head_sample, re.IGNORECASE | re.MULTILINE):
            return _parse_gemini_web_markdown(clean_path, raw_text, use_system_prompt=use_system_prompt, max_turns=max_turns)

    data = json.loads(raw_text)

    run_settings = data.get("runSettings") or data.get("generationConfig") or data.get("generation_config") or {}
    raw_model = str(run_settings.get("model") or data.get("model") or data.get("model_name") or "gemini-4-neon").replace("models/", "")
    model = raw_model if raw_model in ["gemini-4-carbon", "gemini-4-argon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.1-pro-preview", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-1.5-pro"] else "gemini-4-neon"

    # Thinking configuration extraction from AI Studio runSettings/generationConfig
    thinking_cfg = run_settings.get("thinkingConfig") or run_settings.get("thinking_config") or data.get("thinkingConfig") or {}
    raw_th = str(
        thinking_cfg.get("thinkingLevel") or
        thinking_cfg.get("thinking_level") or
        run_settings.get("thinkingLevel") or
        run_settings.get("thinking_level") or
        data.get("thinkingLevel") or
        ""
    ).upper().strip().replace("THINKING_", "")
    if raw_th in ["EXTRA_HIGH", "X_HIGH", "EXTRAHIGH"]:
        raw_th = "XHIGH"
    if not raw_th and ("thinkingBudget" in thinking_cfg or "thinkingBudget" in run_settings):
        try:
            b_val = int(thinking_cfg.get("thinkingBudget") or run_settings.get("thinkingBudget") or 0)
            if b_val == -1:
                raw_th = "HIGH"
            elif b_val <= 0:
                raw_th = "MINIMAL"
            elif b_val <= 2048:
                raw_th = "LOW"
            elif b_val <= 4096:
                raw_th = "MEDIUM"
            else:
                raw_th = "HIGH"
        except Exception:
            raw_th = "HIGH"
    thinking_level = raw_th if raw_th in ["LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"] else "HIGH"

    sys_raw = data.get("systemInstruction") or data.get("system_instruction") or data.get("prompt_message", {}).get("system_instruction") or {}
    ai_sys_text = ""
    if isinstance(sys_raw, dict):
        ai_sys_text = (sys_raw.get("text") or "").strip()
        if not ai_sys_text and isinstance(sys_raw.get("parts"), list):
            part_texts = []
            for p in sys_raw["parts"]:
                if isinstance(p, dict):
                    if "text" in p:
                        part_texts.append(str(p.get("text", "")))
                    elif "inline_data" in p:
                        import base64
                        try:
                            b64 = p["inline_data"].get("data", "")
                            part_texts.append(base64.b64decode(b64).decode("utf-8", errors="replace"))
                        except Exception:
                            pass
            ai_sys_text = "\n".join(part_texts).strip()
    elif isinstance(sys_raw, str):
        ai_sys_text = sys_raw.strip()

    raw_cp = data.get("chunkedPrompt") or {}
    chunks = list(raw_cp.get("chunks", []))
    pending = raw_cp.get("pendingInputs", [])
    if isinstance(pending, list):
        for pi in pending:
            if not isinstance(pi, dict):
                continue
            has_content = bool(
                (pi.get("text") or "").strip() or
                pi.get("driveDocument") or
                pi.get("driveImage") or
                pi.get("inlineData") or
                pi.get("inlineFile") or
                pi.get("file_data")
            )
            if has_content:
                chunks.append(pi)

    if not chunks:
        raw_contents = data.get("contents")
        if not raw_contents and "prompt_message" in data:
            raw_contents = data.get("prompt_message", {}).get("contents")
        if not raw_contents and "structured_prompt" in data:
            raw_contents = data.get("structured_prompt", {}).get("prompt_message", {}).get("contents")
        if not raw_contents and "metadata" in data and isinstance(data.get("metadata"), dict):
            meta_txt = data["metadata"].get("text", "")
            if meta_txt and meta_txt.strip().startswith("{"):
                try:
                    meta_json = json.loads(meta_txt)
                    raw_contents = meta_json.get("structured_prompt", {}).get("prompt_message", {}).get("contents")
                except Exception:
                    pass
        if raw_contents and isinstance(raw_contents, list):
            synth_chunks = []
            for item in raw_contents:
                i_role = str(item.get("role", "user")).lower()
                for p in item.get("parts", []):
                    c_dict = {"role": i_role}
                    if "text" in p:
                        c_dict["text"] = p["text"]
                        if p.get("thought") or p.get("isThought"):
                            c_dict["isThought"] = True
                    elif "inline_data" in p:
                        c_dict["inlineData"] = p["inline_data"]
                    elif "file_data" in p:
                        c_dict["driveDocument"] = {"id": p["file_data"].get("file_uri", ""), "title": os.path.basename(p["file_data"].get("file_uri", ""))}
                    synth_chunks.append(c_dict)
            chunks = synth_chunks

    drive_ids = []
    for c in chunks:
        for dk in ("driveDocument", "driveImage"):
            dv = c.get(dk)
            if isinstance(dv, dict) and dv.get("id"):
                drive_ids.append(dv["id"])
    drive_meta = gdrive_cli.get_files_metadata_batch(drive_ids) if (drive_ids and gdrive_cli.is_available()) else {}

    messages = []
    cur_user_texts: List[str] = []
    cur_user_indices: List[int] = []
    cur_user_drive_atts: List[Dict[str, Any]] = []
    cur_user_ts, cur_user_tok = "", 0
    cur_model_thoughts: List[str] = []
    cur_model_answers: List[str] = []
    cur_model_indices: List[int] = []
    cur_model_ts, cur_model_tok = "", 0

    def _flush_user():
        nonlocal cur_user_texts, cur_user_indices, cur_user_drive_atts, cur_user_ts, cur_user_tok
        if cur_user_texts or cur_user_drive_atts:
            att_lines = [f"[Csatolt fájl: {da['name']} ({da.get('size_kb', 0)} KB)]" for da in cur_user_drive_atts]
            body_txt = "\n\n".join(cur_user_texts).strip() or "\n".join(att_lines)
            u_tok_calc = cur_user_tok if cur_user_tok > 0 else _approx_tokens(len(body_txt))
            messages.append({
                "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                "role": "user",
                "timestamp": cur_user_ts or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "text": body_txt,
                "attachments": [],
                "drive_attachments": cur_user_drive_atts,
                "aistudio_chunk_indices": cur_user_indices,
                "aistudio_token_count": u_tok_calc,
                "tokens": {"prompt": u_tok_calc, "candidate": 0, "total": u_tok_calc}
            })
        cur_user_texts, cur_user_indices, cur_user_drive_atts, cur_user_ts, cur_user_tok = [], [], [], "", 0

    def _flush_model():
        nonlocal cur_model_thoughts, cur_model_answers, cur_model_indices, cur_model_ts, cur_model_tok
        if cur_model_answers or cur_model_thoughts:
            ans_str = "\n\n".join(cur_model_answers).strip()
            th_str = "\n".join(cur_model_thoughts).strip()
            c_tok_calc = cur_model_tok if cur_model_tok > 0 else _approx_tokens(len(ans_str) + len(th_str))
            messages.append({
                "id": f"msg_{len(messages)+1}_{uuid.uuid4().hex[:4]}",
                "role": "model",
                "model": model,
                "thinking_level": thinking_level,
                "timestamp": cur_model_ts or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "thought_text": th_str,
                "answer_text": ans_str,
                "tokens": {"prompt": 0, "candidate": c_tok_calc, "total": c_tok_calc},
                "cost_usd": 0.0,
                "aistudio_chunk_indices": cur_model_indices
            })
        cur_model_thoughts, cur_model_answers, cur_model_indices, cur_model_ts, cur_model_tok = [], [], [], "", 0

    for c_idx, c in enumerate(chunks):
        role = c.get("role", "user")
        text = c.get("text", "")
        is_thought = c.get("isThought", False)
        ctime = (c.get("createTime") or "")[:19].replace("T", " ")
        ctok = int(c.get("tokenCount") or 0)

        chunk_atts = []
        for dk in ("driveDocument", "driveImage"):
            dv = c.get(dk)
            if isinstance(dv, dict) and dv.get("id"):
                fid = dv["id"]
                meta = drive_meta.get(fid, {})
                chunk_atts.append({
                    "kind": dk, "id": fid,
                    "name": dv.get("title") or meta.get("name") or f"Drive_{fid}",
                    "size_bytes": meta.get("size_bytes", 0), "size_kb": meta.get("size_kb", 0),
                    "mime_type": meta.get("mime_type", ""), "chunk_idx": c_idx, "token_count": ctok
                })
        for ik in ("inlineFile", "inlineImage", "inlineData"):
            iv = c.get(ik)
            if isinstance(iv, dict):
                b_len = len(str(iv.get("data", "")))
                chunk_atts.append({
                    "kind": ik, "id": f"inline_{c_idx}",
                    "name": iv.get("displayName") or iv.get("mimeType") or f"Inline_{c_idx}",
                    "size_bytes": b_len, "size_kb": round(b_len / 1024, 1),
                    "mime_type": iv.get("mimeType", ""), "chunk_idx": c_idx, "token_count": ctok
                })

        if role == "user":
            _flush_model()
            cur_user_indices.append(c_idx)
            if not cur_user_ts and ctime:
                cur_user_ts = ctime
            cur_user_tok += ctok
            cur_user_drive_atts.extend(chunk_atts)
            if text:
                cur_user_texts.append(text)
        elif role == "model":
            _flush_user()
            cur_model_indices.append(c_idx)
            if not cur_model_ts and ctime:
                cur_model_ts = ctime
            cur_model_tok += ctok
            if is_thought:
                if text:
                    cur_model_thoughts.append(text)
            else:
                if text:
                    cur_model_answers.append(text)

    _flush_user()
    _flush_model()

    if max_turns and max_turns > 0:
        user_indices = [idx for idx, m in enumerate(messages) if m.get("role") == "user"]
        if len(user_indices) > max_turns:
            start_idx = user_indices[-max_turns]
            messages = messages[start_idx:]

    # Pontos AI Studio token-statisztikák számítása a chunk metaadatok és a rendszerutasítás alapján
    u_att_tok = 0
    u_txt_tok = 0
    m_ans_tok = 0
    m_th_tok = 0

    for c in chunks:
        c_role = c.get("role", "user")
        ctok = int(c.get("tokenCount") or 0)
        is_th = bool(c.get("isThought") or c.get("thought"))
        is_att = bool(any(k in c for k in ("driveDocument", "driveImage", "inlineData", "inlineFile", "file_data")))

        if c_role == "user":
            if is_att:
                u_att_tok += ctok
            else:
                u_txt_tok += ctok
        elif c_role == "model":
            if is_th:
                m_th_tok += ctok
            else:
                m_ans_tok += ctok

    u_tot_tok = u_att_tok + u_txt_tok
    m_tot_tok = m_ans_tok + m_th_tok

    sys_tok = 0
    if ai_sys_text:
        try:
            import VertexAiMcpBridge as bridge
            client = bridge.get_client()
            res = client.models.count_tokens(model=model, contents=[{"role": "user", "parts": [{"text": ai_sys_text}]}])
            sys_tok = max(1, int(res.total_tokens) - 80)
        except Exception:
            sys_tok = max(1, round(len(ai_sys_text) / 3.072))

    inp_tok = sys_tok + u_tot_tok
    out_tok = m_tot_tok
    tot_tok = inp_tok + out_tok

    aistudio_stats = {
        "system_tokens": sys_tok,
        "user_att_tok": u_att_tok,
        "user_text_tok": u_txt_tok,
        "user_total_tok": u_tot_tok,
        "model_ans_tok": m_ans_tok,
        "model_thought_tok": m_th_tok,
        "output_tokens": out_tok,
        "input_tokens": inp_tok,
        "total_tokens": tot_tok
    }

    return model, raw_model, ai_sys_text, messages, file_title, thinking_level, aistudio_stats


def import_ai_studio_chat(
    file_path: Optional[str] = None,
    gdrive_file_id: Optional[str] = None,
    gdrive_name: Optional[str] = None,
    use_system_prompt: bool = False,
    max_turns: Optional[int] = None,
    auto_compact: bool = False
) -> Dict[str, Any]:
    """
    Importál egy Google AI Studio JSON csevegést (helyi fájlból vagy közvetlenül Google Drive ID-ból),
    feloldva a csatolt Drive dokumentumokat/képeket, a System Instructiont és a chunk-indexeket a visszaszinkronizáláshoz.
    Támogatja a fordulatszám korlátozást (max_turns) és az automatikus Gemini tömörítést (auto_compact).
    """
    import GDriveCliBridge as gdrive_cli

    clean_path = ""
    if gdrive_file_id:
        cache_dir = os.path.join(CONFIG_DIR, "AiStudioCache")
        os.makedirs(cache_dir, exist_ok=True)
        clean_path = os.path.join(cache_dir, f"{gdrive_file_id}.prompt")
        dl = gdrive_cli.download_to_path(gdrive_file_id, clean_path)
        if not dl.get("success"):
            clean_path_json = os.path.join(cache_dir, f"{gdrive_file_id}.json")
            dl = gdrive_cli.download_to_path(gdrive_file_id, clean_path_json)
            if not dl.get("success"):
                raise RuntimeError(dl.get("error") or f"Nem sikerült letölteni a Drive fájlt ({gdrive_file_id}).")
            clean_path = clean_path_json
        try:
            mirror_json = os.path.join(cache_dir, f"{gdrive_file_id}.json")
            if clean_path.endswith(".prompt") and not os.path.exists(mirror_json):
                shutil.copy2(clean_path, mirror_json)
        except Exception:
            pass
        file_title = gdrive_name or gdrive_file_id
    else:
        clean_path = os.path.normpath(str(file_path or "").strip().strip('"').strip("'"))
        if not clean_path or not os.path.exists(clean_path):
            base_fn = os.path.basename(clean_path)
            candidates = [
                os.path.join(r"G:\My Drive\Google AI Studio", base_fn),
                os.path.join(r"G:\My Drive\Google AI Studio", base_fn + ".prompt"),
                os.path.join(r"G:\My Drive\Google AI Studio", base_fn + ".json"),
                os.path.join(r"G:\My Drive", base_fn),
                os.path.join(r"G:\My Drive", base_fn + ".prompt"),
                os.path.join(r"G:\My Drive", base_fn + ".json"),
            ]
            found = None
            for cand in candidates:
                if os.path.exists(cand):
                    found = cand
                    break
            if found:
                clean_path = found
            else:
                raise FileNotFoundError(f"Nem található fájl: {clean_path}")
        file_title = os.path.basename(clean_path)

    model, raw_model, ai_sys_text, messages, parsed_title, parsed_th, aistudio_stats = _parse_ai_studio_file(clean_path, use_system_prompt=use_system_prompt, max_turns=max_turns)
    if not file_title:
        file_title = parsed_title

    now = datetime.now()
    session_id = f"aistudio_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    tot_tok = aistudio_stats.get("total_tokens", 0)
    sess = {
        "session_id": session_id,
        "title": f"AI Studio: {file_title}",
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": model,
        "current_thinking_level": parsed_th or "HIGH",
        "custom_system_prompt": ai_sys_text if (use_system_prompt and ai_sys_text) else None,
        "ai_studio_system_prompt": ai_sys_text,
        "imported_from": clean_path,
        "imported_gdrive_id": gdrive_file_id or "",
        "imported_aistudio_model": raw_model,
        "aistudio_stats": aistudio_stats,
        "messages": messages,
        "aggregated_stats": {
            "context_tokens": tot_tok,
            "total_tokens": tot_tok,
            "input_tokens": aistudio_stats.get("input_tokens", 0),
            "output_tokens": aistudio_stats.get("output_tokens", 0),
            "system_tokens": aistudio_stats.get("system_tokens", 0),
            "user_tokens": aistudio_stats.get("user_total_tok", 0),
            "drive_attachment_tokens": aistudio_stats.get("user_att_tok", 0),
            "candidate_tokens": aistudio_stats.get("model_ans_tok", 0),
            "thoughts_tokens": aistudio_stats.get("model_thought_tok", 0),
            "billed_tokens": tot_tok,
            "prompt_tokens": aistudio_stats.get("input_tokens", 0),
            "cost_usd": 0.0,
            "message_count": len(messages)
        },
        "_cached_context_tokens": tot_tok,
        "_cached_updated_at": now_str
    }

    _save_session_atomic(session_id, sess)

    if auto_compact and len(messages) >= 4:
        try:
            compact_res = compact_session_with_gemini(session_id, model=model, preserve_last_n=2)
            if compact_res.get("success"):
                sess = get_session(session_id)
        except Exception as e:
            print(f"[VertexWebConsole] Auto-compact hiba AI Studio import után: {e}")

    return get_session(session_id)

def _sync_chunk_text_and_parts(chunk_obj: Dict[str, Any], new_text: str, is_thought: bool = False) -> bool:
    """
    Frissíti a chunk 'text' és 'parts' mezőit úgy, hogy az AI Studio formátummal
    kompatibilis maradjon és ne maradjon benne törölt vagy kizárt tartalom.
    Visszatér: True, ha a szöveg megváltozott az eredeti chunkhoz képest.
    """
    orig_text = (chunk_obj.get("text") or "").strip()
    orig_parts = chunk_obj.get("parts")
    orig_parts_text = ""
    if isinstance(orig_parts, list):
        orig_parts_text = "".join(
            str(p.get("text") or "") for p in orig_parts if isinstance(p, dict)
        ).strip()

    text_changed = (new_text != orig_text) or (bool(orig_parts) and new_text != orig_parts_text)
    chunk_obj["text"] = new_text

    if isinstance(orig_parts, list) and text_changed:
        new_parts: List[Dict[str, Any]] = []
        if is_thought:
            new_parts.append({"text": new_text, "thought": True})
        else:
            new_parts.append({"text": new_text})
        for p in orig_parts:
            if isinstance(p, dict) and p.get("thoughtSignature"):
                sig_part = dict(p)
                sig_part["text"] = ""
                new_parts.append(sig_part)
        chunk_obj["parts"] = new_parts

    return text_changed


def build_ai_studio_prompt_payload(
    session: Dict[str, Any],
    title: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int]:
    """Builds a native Google AI Studio prompt file from a local ConsoleSession."""
    import base64
    import mimetypes

    messages = session.get("messages") or []
    excluded_paths = {
        os.path.normpath(str(path).strip()).lower()
        for path in (session.get("excluded_context_files") or [])
        if path and str(path).strip()
    }
    excluded_drive = {
        str(value).strip()
        for value in (session.get("excluded_drive_attachments") or [])
        if value and str(value).strip()
    }
    source_chunks = []
    source_path = str(session.get("imported_from") or "").strip()
    if source_path and os.path.isfile(source_path):
        try:
            with open(source_path, "r", encoding="utf-8", errors="replace") as source_file:
                source_data = json.load(source_file)
            source_chunks = list((source_data.get("chunkedPrompt") or {}).get("chunks") or [])
        except (OSError, ValueError, TypeError):
            source_chunks = []

    chunks: List[Dict[str, Any]] = []
    updated_messages: List[Dict[str, Any]] = []
    attachments_uploaded = 0

    def append_chunk(chunk: Dict[str, Any], indices: List[int]) -> None:
        chunk["role"] = "user"
        indices.append(len(chunks))
        chunks.append(chunk)

    for message in messages:
        if not isinstance(message, dict):
            continue
        role = "model" if str(message.get("role") or "user").lower() == "model" else "user"
        message_copy = dict(message)
        message_indices: List[int] = []

        if role == "user":
            active_attachments = []
            drive_attachment_indices: List[Optional[int]] = []
            for attachment in message.get("drive_attachments") or []:
                if not isinstance(attachment, dict):
                    drive_attachment_indices.append(None)
                    continue
                drive_id = str(attachment.get("id") or "").strip()
                chunk_idx = attachment.get("chunk_idx")
                if (drive_id and drive_id in excluded_drive) or (
                    chunk_idx is not None and str(chunk_idx) in excluded_drive
                ):
                    drive_attachment_indices.append(None)
                    continue

                source_chunk = None
                try:
                    if chunk_idx is not None and 0 <= int(chunk_idx) < len(source_chunks):
                        candidate = source_chunks[int(chunk_idx)]
                        if any(key in candidate for key in ("driveDocument", "driveImage", "inlineData", "inlineFile", "inlineImage")):
                            source_chunk = dict(candidate)
                except (TypeError, ValueError):
                    pass

                local_path = _resolve_drive_attachment_path(attachment, session)
                kind = str(attachment.get("kind") or "")
                if local_path:
                    resolved = os.path.normpath(local_path)
                    if resolved.lower() in excluded_paths:
                        drive_attachment_indices.append(None)
                        continue
                    mime_type = str(attachment.get("mime_type") or mimetypes.guess_type(resolved)[0] or "application/octet-stream")
                    with open(resolved, "rb") as attachment_file:
                        raw_data = attachment_file.read()
                    append_chunk({
                        "inlineData": {
                            "mimeType": mime_type,
                            "data": base64.b64encode(raw_data).decode("ascii"),
                            "displayName": str(attachment.get("name") or os.path.basename(resolved)),
                        }
                    }, message_indices)
                    attachments_uploaded += 1
                elif source_chunk:
                    source_chunk.pop("tokenCount", None)
                    append_chunk(source_chunk, message_indices)
                    attachments_uploaded += 1
                elif kind in ("driveDocument", "driveImage") and drive_id:
                    key = "driveImage" if kind == "driveImage" else "driveDocument"
                    append_chunk({
                        key: {
                            "id": drive_id,
                            "title": str(attachment.get("name") or drive_id),
                        }
                    }, message_indices)
                    attachments_uploaded += 1
                else:
                    name = str(attachment.get("name") or drive_id or "attachment")
                    raise ValueError(
                        f"Cannot export attachment '{name}' to AI Studio: its source file or Drive reference is unavailable."
                    )
                drive_attachment_indices.append(message_indices[-1])
                active_attachments.append(attachment)

            for attachment_path in message.get("attachments") or []:
                path = os.path.normpath(str(attachment_path).strip().strip('"').strip("'"))
                if not path or path.lower() in excluded_paths:
                    continue
                if not os.path.isfile(path):
                    raise ValueError(
                        f"Cannot export attachment '{os.path.basename(path)}' to AI Studio: the local file is unavailable."
                    )
                mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
                with open(path, "rb") as attachment_file:
                    raw_data = attachment_file.read()
                append_chunk({
                    "inlineData": {
                        "mimeType": mime_type,
                        "data": base64.b64encode(raw_data).decode("ascii"),
                        "displayName": os.path.basename(path),
                    }
                }, message_indices)
                attachments_uploaded += 1
                active_attachments.append(attachment_path)

            text = _get_effective_message_text(message)
            if active_attachments and text.startswith(("[Csatolt fájl:", "[Attached file:")):
                text = ""
            if text:
                append_chunk({
                    "text": text,
                    "tokenCount": int(message.get("aistudio_token_count") or _approx_tokens(len(text))),
                }, message_indices)
        else:
            if message.get("aborted"):
                continue
            thought = str(message.get("thought_text") or "").strip()
            answer = _get_effective_message_text(message, prefer_answer=True)
            if thought:
                message_indices.append(len(chunks))
                chunks.append({"role": "model", "text": thought, "isThought": True, "tokenCount": _approx_tokens(len(thought))})
            if answer:
                message_indices.append(len(chunks))
                chunks.append({"role": "model", "text": answer, "tokenCount": _approx_tokens(len(answer))})

        message_copy["aistudio_chunk_indices"] = message_indices
        if role == "user":
            updated_attachments = []
            for attachment_index, attachment in enumerate(message.get("drive_attachments") or []):
                if not isinstance(attachment, dict):
                    continue
                copy_attachment = dict(attachment)
                copy_attachment["chunk_idx"] = (
                    drive_attachment_indices[attachment_index]
                    if attachment_index < len(drive_attachment_indices)
                    else None
                )
                updated_attachments.append(copy_attachment)
            if "drive_attachments" in message:
                message_copy["drive_attachments"] = updated_attachments
        updated_messages.append(message_copy)

    if not chunks:
        raise ValueError("Session has no non-empty messages to publish.")

    model_id = str(session.get("current_model") or "gemini-4-neon").strip()
    if model_id.startswith("swarm-"):
        model_id = "gemini-4-neon"
    thinking_level = str(session.get("current_thinking_level") or "HIGH").upper()
    if thinking_level not in {"MINIMAL", "LOW", "MEDIUM", "HIGH", "XHIGH"}:
        thinking_level = "HIGH"
    system_instruction = str(
        session.get("custom_system_prompt") or session.get("ai_studio_system_prompt") or ""
    ).strip()
    payload: Dict[str, Any] = {
        "title": title,
        "model": model_id,
        "runSettings": {
            "model": model_id,
            "thinkingConfig": {"thinkingLevel": thinking_level},
        },
        "generationConfig": {"thinkingConfig": {"thinkingLevel": thinking_level}},
        "chunkedPrompt": {
            "chunks": chunks,
            "pendingInputs": [{"text": "", "role": "user"}],
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"text": system_instruction}
    return payload, updated_messages, attachments_uploaded


def sync_session_to_ai_studio(session_id: str, update_system_prompt: bool = False) -> Dict[str, Any]:
    """
    A lokális sessionben végzett üzenet-törlések, artifact-törlések/kizárások, csatolmány-inaktiválások
    és eltávolítások alapján módosítja az AI Studio .prompt / JSON fájlt (biztonsági mentés + ha van Drive ID,
    in-place frissítés a felhőben gdrive mutate update segítségével, garantálva a
    hivatalos 'application/vnd.google-makersuite.prompt' MIME-típust).
    """
    import GDriveCliBridge as gdrive_cli
    import tempfile
    from concurrent.futures import ThreadPoolExecutor

    sess = get_session(session_id)
    src_path = sess.get("imported_from") or ""
    gdrive_id = sess.get("imported_gdrive_id") or ""
    if not src_path or not os.path.exists(src_path):
        return {"success": False, "error": "Nincs elérhető forrás AI Studio fájl ehhez a munkamenethez."}

    with open(src_path, "r", encoding="utf-8", errors="ignore") as f:
        data = json.load(f)

    bkp_dir = os.path.join(CONFIG_DIR, "Backups", "AiStudio")
    os.makedirs(bkp_dir, exist_ok=True)
    bkp_file = os.path.join(bkp_dir, f"{session_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    shutil.copy2(src_path, bkp_file)

    orig_chunks = list(data.get("chunkedPrompt", {}).get("chunks", []))
    orig_pending = data.get("chunkedPrompt", {}).get("pendingInputs", [])
    merged_pending = False
    if isinstance(orig_pending, list):
        for pi in orig_pending:
            if isinstance(pi, dict) and bool((pi.get("text") or "").strip() or pi.get("driveDocument") or pi.get("driveImage") or pi.get("inlineData") or pi.get("inlineFile") or pi.get("file_data")):
                orig_chunks.append(pi)
                merged_pending = True
    excl_drive_atts = set(str(x).strip() for x in sess.get("excluded_drive_attachments", []))

    new_chunks = []
    updated_msgs = []
    chunks_needing_tok_count: List[Tuple[int, str, str]] = []

    for m in sess.get("messages", []):
        m_copy = dict(m)
        m_new_indices = []

        if m.get("role") == "user":
            active_atts = []
            all_atts = []
            for da in (m.get("drive_attachments") or []):
                d_id = str(da.get("id", "")).strip()
                c_idx = da.get("chunk_idx")
                is_excl = (d_id in excl_drive_atts) or (c_idx is not None and str(c_idx) in excl_drive_atts)
                da_copy = dict(da)
                if not is_excl:
                    chunk_obj = None
                    if c_idx is not None and 0 <= int(c_idx) < len(orig_chunks):
                        oc = orig_chunks[int(c_idx)]
                        if any(k in oc for k in ("driveDocument", "driveImage", "inlineFile", "inlineImage", "inlineData")):
                            chunk_obj = dict(oc)
                    if not chunk_obj:
                        chunk_obj = {
                            "role": "user",
                            da.get("kind", "driveDocument"): {"id": d_id, "title": da.get("name", "")}
                        }
                    new_idx = len(new_chunks)
                    new_chunks.append(chunk_obj)
                    m_new_indices.append(new_idx)
                    da_copy["chunk_idx"] = new_idx
                    active_atts.append(da_copy)
                else:
                    da_copy["chunk_idx"] = None
                all_atts.append(da_copy)
            m_copy["drive_attachments"] = all_atts

            txt = _get_effective_message_text(m)
            if txt.startswith("[Csatolt fájl:") and active_atts:
                txt = ""

            if txt:
                text_chunk = None
                for idx in (m.get("aistudio_chunk_indices") or []):
                    if 0 <= int(idx) < len(orig_chunks):
                        oc = orig_chunks[int(idx)]
                        if "text" in oc and not oc.get("isThought"):
                            text_chunk = dict(oc)
                            break
                is_new_chunk = text_chunk is None
                if is_new_chunk:
                    text_chunk = {"role": "user", "text": txt}
                changed = _sync_chunk_text_and_parts(text_chunk, txt, is_thought=False)
                new_idx = len(new_chunks)
                new_chunks.append(text_chunk)
                m_new_indices.append(new_idx)
                if is_new_chunk or changed or not text_chunk.get("tokenCount"):
                    chunks_needing_tok_count.append((new_idx, "user", txt))
            elif not active_atts:
                new_idx = len(new_chunks)
                inact_txt = "[Inaktivált csatolmány]"
                new_chunks.append({"role": "user", "text": inact_txt, "tokenCount": _approx_tokens(len(inact_txt))})
                m_new_indices.append(new_idx)

        elif m.get("role") == "model":
            thought = (m.get("thought_text") or "").strip()
            if thought:
                th_chunk = None
                for idx in (m.get("aistudio_chunk_indices") or []):
                    if 0 <= int(idx) < len(orig_chunks):
                        oc = orig_chunks[int(idx)]
                        if oc.get("isThought"):
                            th_chunk = dict(oc)
                            break
                is_new_th = th_chunk is None
                if is_new_th:
                    th_chunk = {"role": "model", "text": thought, "isThought": True}
                th_changed = _sync_chunk_text_and_parts(th_chunk, thought, is_thought=True)
                new_idx = len(new_chunks)
                new_chunks.append(th_chunk)
                m_new_indices.append(new_idx)
                if is_new_th or th_changed or not th_chunk.get("tokenCount"):
                    chunks_needing_tok_count.append((new_idx, "model", thought))

            answer = _get_effective_message_text(m, prefer_answer=True)
            if answer:
                ans_chunk = None
                for idx in (m.get("aistudio_chunk_indices") or []):
                    if 0 <= int(idx) < len(orig_chunks):
                        oc = orig_chunks[int(idx)]
                        if "text" in oc and not oc.get("isThought"):
                            ans_chunk = dict(oc)
                            break
                is_new_ans = ans_chunk is None
                if is_new_ans:
                    ans_chunk = {"role": "model", "text": answer}
                ans_changed = _sync_chunk_text_and_parts(ans_chunk, answer, is_thought=False)
                new_idx = len(new_chunks)
                new_chunks.append(ans_chunk)
                m_new_indices.append(new_idx)
                if is_new_ans or ans_changed or not ans_chunk.get("tokenCount"):
                    chunks_needing_tok_count.append((new_idx, "model", answer))

        m_copy["aistudio_chunk_indices"] = m_new_indices
        updated_msgs.append(m_copy)

    # Módosított vagy új chunkok tokenCount mezőjének hiteles újraszámolása
    cur_mod = sess.get("current_model", "gemini-4-neon")
    if chunks_needing_tok_count:
        client = None
        try:
            import VertexAiMcpBridge as bridge
            client = bridge.get_client()
        except Exception:
            client = None

        def _count_one(item: Tuple[int, str, str]) -> Tuple[int, int]:
            c_idx, c_role, c_txt = item
            if client is not None:
                try:
                    res = client.models.count_tokens(
                        model=cur_mod,
                        contents=[{"role": c_role, "parts": [{"text": c_txt}]}]
                    )
                    if res and res.total_tokens is not None:
                        return c_idx, int(res.total_tokens)
                except Exception:
                    pass
            return c_idx, _approx_tokens(len(c_txt))

        with ThreadPoolExecutor(max_workers=6) as pool:
            for c_idx, tok_val in pool.map(_count_one, chunks_needing_tok_count):
                new_chunks[c_idx]["tokenCount"] = tok_val

    # Frissítsük a munkamenet üzeneteit az új chunk-indexekkel
    sess["messages"] = updated_msgs
    _save_session_atomic(session_id, sess)

    if "chunkedPrompt" not in data:
        data["chunkedPrompt"] = {}
    data["chunkedPrompt"]["chunks"] = new_chunks
    if merged_pending:
        data["chunkedPrompt"]["pendingInputs"] = [{"text": "", "role": "user"}]

    if update_system_prompt and sess.get("custom_system_prompt") is not None:
        data["systemInstruction"] = {"text": sess.get("custom_system_prompt") or ""}

    # Gondolkodási beállítások és modell szinkronizálása a fájl gyökerébe
    cur_th = sess.get("current_thinking_level", "HIGH")
    gen_cfg = data.setdefault("generationConfig", {})
    gen_cfg["thinkingConfig"] = {"thinkingLevel": cur_th}
    if "runSettings" in data:
        data["runSettings"].setdefault("thinkingConfig", {})["thinkingLevel"] = cur_th
        data["runSettings"]["model"] = cur_mod
    data["model"] = cur_mod

    # Mentés az eredeti helyi fájlba
    tmp_out = f"{src_path}.sync_tmp"
    with open(tmp_out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_out, src_path)

    cloud_res = None
    if gdrive_id and gdrive_cli.is_available():
        upload_file = src_path
        temp_prompt_mirror = None
        if not src_path.endswith(".prompt"):
            temp_prompt_mirror = os.path.join(
                tempfile.gettempdir(),
                f"{os.path.splitext(os.path.basename(src_path))[0]}_{session_id}.prompt"
            )
            try:
                shutil.copy2(src_path, temp_prompt_mirror)
                upload_file = temp_prompt_mirror
            except Exception:
                upload_file = src_path
                temp_prompt_mirror = None
        try:
            cloud_res = gdrive_cli.update_drive_file_content(
                gdrive_id,
                upload_file,
                mime_type="application/vnd.google-makersuite.prompt"
            )
        finally:
            if temp_prompt_mirror and os.path.exists(temp_prompt_mirror):
                try:
                    os.remove(temp_prompt_mirror)
                except Exception:
                    pass
        if not cloud_res.get("success"):
            return {
                "success": False,
                "error": f"Helyi fájl frissítve, de a felhős feltöltés sikertelen: {cloud_res.get('error')}",
                "backup_path": bkp_file
            }

    return {
        "success": True,
        "backup_path": bkp_file,
        "orig_chunks": len(orig_chunks),
        "new_chunks": len(new_chunks),
        "recounted_chunks": len(chunks_needing_tok_count),
        "cloud_synced": bool(cloud_res and cloud_res.get("success")),
        "mime_type": "application/vnd.google-makersuite.prompt",
        "gdrive_id": gdrive_id
    }


def publish_session_to_ai_studio(
    session_id: str,
    title_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Uploads a local ConsoleSession as a native, editable Google AI Studio chat."""
    import GDriveCliBridge as gdrive_cli
    import tempfile

    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Session not found: {session_id}"}

    existing_gdrive_id = str(sess.get("imported_gdrive_id") or "").strip()
    if existing_gdrive_id:
        result = sync_session_to_ai_studio(session_id, update_system_prompt=True)
        if result.get("success"):
            if not result.get("cloud_synced"):
                return {
                    "success": False,
                    "error": "The local AI Studio prompt was updated, but the Google Drive upload did not complete.",
                    "backup_path": result.get("backup_path"),
                }
            result["updated"] = True
            result["display_name"] = str(title_override or sess.get("title") or "PythonVertex Chat")
            result["messages_uploaded"] = len(sess.get("messages") or [])
            result["session"] = get_session(session_id)
            result["web_link"] = (
                f"https://aistudio.google.com/app/prompts?state=%7B%22ids%22%3A%5B%22{existing_gdrive_id}%22%5D%7D"
            )
        return result

    if not gdrive_cli.is_available():
        return {"success": False, "error": "Google Drive CLI is unavailable; cannot upload the AI Studio prompt."}

    display_title = (
        str(title_override or "").strip()
        or str(sess.get("title") or "").strip()
        or "PythonVertex Chat"
    )
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", display_title).strip(" ._") or "PythonVertex Chat"
    if safe_stem.lower().endswith(".prompt"):
        safe_stem = safe_stem[:-len(".prompt")].strip(" ._") or "PythonVertex Chat"
    safe_session_id = re.sub(r'[^A-Za-z0-9_-]+', "_", str(session_id))
    cache_dir = os.path.join(CONFIG_DIR, "AiStudioCache")
    os.makedirs(cache_dir, exist_ok=True)
    prompt_path = os.path.join(cache_dir, f"{safe_stem}_{safe_session_id}.prompt")

    try:
        prompt_payload, updated_messages, attachments_uploaded = build_ai_studio_prompt_payload(
            sess, display_title
        )
        temp_path = f"{prompt_path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as prompt_file:
            json.dump(prompt_payload, prompt_file, ensure_ascii=False, indent=2)
        os.replace(temp_path, prompt_path)
    except (OSError, ValueError, TypeError) as e:
        return {"success": False, "error": str(e)}

    upload_dir = None
    try:
        upload_dir = tempfile.mkdtemp(prefix="aistudio_upload_", dir=cache_dir)
        upload_path = os.path.join(upload_dir, f"{safe_stem}.prompt")
        shutil.copy2(prompt_path, upload_path)
        upload = gdrive_cli.upload_ai_studio_prompt(upload_path)
    except OSError as e:
        upload = {"success": False, "error": str(e)}
    finally:
        if upload_dir:
            shutil.rmtree(upload_dir, ignore_errors=True)
    if not upload.get("success"):
        return {
            "success": False,
            "error": f"AI Studio prompt was prepared locally, but Drive upload failed: {upload.get('error') or 'unknown error'}",
            "local_path": prompt_path,
        }

    now_iso = datetime.now().isoformat()
    sess["messages"] = updated_messages
    sess["imported_from"] = prompt_path
    sess["imported_gdrive_id"] = str(upload.get("file_id") or "")
    sess["imported_aistudio_model"] = prompt_payload.get("model")
    sess["ai_studio_system_prompt"] = (
        prompt_payload.get("systemInstruction", {}).get("text", "")
    )
    sess["aistudio_published_at"] = now_iso
    _save_session_atomic(session_id, sess)

    file_id = str(upload.get("file_id") or "")
    web_link = str(upload.get("web_link") or "") or (
        f"https://aistudio.google.com/app/prompts?state=%7B%22ids%22%3A%5B%22{file_id}%22%5D%7D"
    )
    return {
        "success": True,
        "updated": False,
        "file_id": file_id,
        "gdrive_id": file_id,
        "display_name": display_title,
        "messages_uploaded": len(updated_messages),
        "chunks_uploaded": len(prompt_payload["chunkedPrompt"]["chunks"]),
        "attachments_uploaded": attachments_uploaded,
        "mime_type": "application/vnd.google-makersuite.prompt",
        "local_path": prompt_path,
        "web_link": web_link,
        "session": sess,
    }


def _parse_vertex_studio_url(
    url_or_id: str,
    default_project: Optional[str] = None,
    default_location: str = "us-central1"
) -> Tuple[str, str, str]:
    """
    Kibontja a (project_id, location, dataset_id) hármast egy Cloud Console Vertex Studio URL-ből,
    resource path-ból vagy nyers dataset ID-ból.
    """
    import urllib.parse
    raw = str(url_or_id or "").strip()
    if not raw:
        raise ValueError("Hiányzik a Vertex Studio URL vagy Prompt ID.")

    proj = (default_project or "").strip()
    loc = (default_location or "us-central1").strip() or "us-central1"
    ds_id = ""

    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("project") and qs["project"][0].strip():
            proj = qs["project"][0].strip()
        m_loc = re.search(r"/locations/([^/]+)/([^/?#]+)", parsed.path)
        if m_loc:
            loc = m_loc.group(1).strip()
            ds_id = m_loc.group(2).strip()
    else:
        m_res = re.search(r"projects/([^/]+)/locations/([^/]+)/datasets/([^/?#\s]+)", raw)
        if m_res:
            proj = m_res.group(1).strip()
            loc = m_res.group(2).strip()
            ds_id = m_res.group(3).strip()
        else:
            ds_id = raw.strip("/")

    if not proj:
        try:
            import VertexAiMcpBridge as bridge
            proj = bridge.get_active_project_id()
        except Exception:
            proj = "your-gcp-project-id"
    if not ds_id:
        raise ValueError(f"Nem sikerült kiolvasni a Prompt/Dataset ID-t ebből: {raw}")
    return proj, loc, ds_id


def _get_vertex_studio_credentials(service_account_path: Optional[str] = None) -> Tuple[Any, str, str]:
    """
    Betölti és frissíti a Google Cloud Vertex AI credentials objektumot a megadott Service Account JSON fájlból,
    vagy az alapértelmezett Config/gcp_vertex_sa.json / ADC útvonalról.
    """
    import google.auth
    import google.auth.transport.requests
    from google.oauth2 import service_account

    sa_path = str(service_account_path or "").strip()
    if not sa_path:
        cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as cf:
                    cfg_data = json.load(cf)
                sa_path = str(cfg_data.get("service_account_path") or "").strip()
            except Exception:
                pass
    if not sa_path:
        sa_path = os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")

    scopes = ["https://www.googleapis.com/auth/cloud-platform"]
    if sa_path and os.path.exists(sa_path):
        creds = service_account.Credentials.from_service_account_file(sa_path, scopes=scopes)
        sa_email = getattr(creds, "service_account_email", "") or ""
    else:
        creds, _ = google.auth.default(scopes=scopes)
        sa_email = getattr(creds, "service_account_email", "default-adc") or "default-adc"
        sa_path = sa_path or "(ADC)"

    creds.refresh(google.auth.transport.requests.Request())
    return creds, sa_email, sa_path


def _vertex_studio_http_json(
    url: str,
    creds: Any,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    import urllib.request
    import urllib.error
    headers = {"Authorization": f"Bearer {creds.token}"}
    data_bytes = None
    if body is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as he:
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {he.code} {he.reason}: {err_body[:600]}")


def list_vertex_studio_prompts(
    project_id: Optional[str] = None,
    location: str = "us-central1",
    service_account_path: Optional[str] = None
) -> Dict[str, Any]:
    """
    Listázza a Google Cloud Vertex AI Studio mentett promptjait (datasets text_prompt_1.0.0.yaml)
    a megadott projektben és régióban.
    """
    proj = (project_id or "").strip()
    if not proj:
        cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as cf:
                    cfg = json.load(cf)
                proj = str(cfg.get("default_vertex_studio_project") or cfg.get("project_id") or "").strip()
            except Exception:
                pass
    if not proj:
        proj = "your-gcp-project-id"
    loc = (location or "us-central1").strip() or "us-central1"

    creds, sa_email, sa_path = _get_vertex_studio_credentials(service_account_path)
    url = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/datasets?pageSize=100"
    data = _vertex_studio_http_json(url, creds, method="GET")
    prompts = []
    for d in data.get("datasets", []):
        schema = str(d.get("metadataSchemaUri") or "")
        meta_text = str((d.get("metadata") or {}).get("text") or "")
        if "text_prompt" not in schema and "structured_prompt" not in meta_text and "multimodal_prompt" not in meta_text:
            continue
        ds_id = str(d.get("name", "")).split("/")[-1]
        model_short = ""
        turns_cnt = 0
        try:
            meta_obj = json.loads(meta_text) if meta_text else {}
            pm = (meta_obj.get("structured_prompt") or meta_obj.get("multimodal_prompt") or {}).get("prompt_message") or {}
            if not pm:
                pm = ((d.get("metadata") or {}).get("promptApiSchema") or {}).get("multimodalPrompt", {}).get("promptMessage", {})
            raw_m = str(pm.get("model") or "")
            model_short = raw_m.split("/")[-1] if raw_m else ""
            turns_cnt = len(pm.get("contents") or [])
        except Exception:
            pass
        prompts.append({
            "dataset_id": ds_id,
            "name": d.get("name", ""),
            "display_name": d.get("displayName") or ds_id,
            "project_id": proj,
            "location": loc,
            "model": model_short,
            "turns_count": turns_cnt,
            "create_time": d.get("createTime", ""),
            "update_time": d.get("updateTime", ""),
            "console_url": f"https://console.cloud.google.com/agent-platform/studio/saved-prompts/locations/{loc}/{ds_id}?project={proj}"
        })
    prompts.sort(key=lambda x: x.get("update_time", ""), reverse=True)
    return {
        "success": True,
        "project_id": proj,
        "location": loc,
        "service_account": sa_email,
        "service_account_path": sa_path,
        "prompts": prompts
    }


def _resolve_vertex_studio_attachment_name(
    raw_meta: Dict[str, Any],
    mime_t: str,
    decoded_preview: str,
    c_idx: int,
    p_idx: int,
    is_file_data: bool = False,
    used_names: Optional[set] = None
) -> str:
    """Feloldja a Vertex Studio csatolmány valódi fájlnevét displayName, URI vagy tartalom alapján."""
    import urllib.parse
    mime_l = (mime_t or "").lower()
    ext = ".txt"
    if "png" in mime_l:
        ext = ".png"
    elif "jpeg" in mime_l or "jpg" in mime_l:
        ext = ".jpg"
    elif "webp" in mime_l:
        ext = ".webp"
    elif "gif" in mime_l:
        ext = ".gif"
    elif "pdf" in mime_l:
        ext = ".pdf"
    elif "json" in mime_l:
        ext = ".json"
    elif "yaml" in mime_l or "yml" in mime_l:
        ext = ".yaml"
    elif "csv" in mime_l:
        ext = ".csv"
    elif "markdown" in mime_l:
        ext = ".md"
    elif "html" in mime_l:
        ext = ".html"

    name = str(raw_meta.get("displayName") or raw_meta.get("display_name") or "").strip()
    if not name and is_file_data:
        f_uri = str(raw_meta.get("file_uri") or raw_meta.get("fileUri") or "").strip()
        if f_uri:
            name = os.path.basename(urllib.parse.unquote(f_uri.split("?")[0]))

    if not name and decoded_preview:
        first_lines = decoded_preview.splitlines()[:8]
        # 1. Kifejezett Forrás / File fejléc keresése (pl. "# Forrás: F:\...\scrTreasury.pa.yaml")
        for fl in first_lines:
            fl_s = fl.strip()
            m_src = re.match(
                r"^(?:#|//)\s*(?:Forrás|Source|File|Fájl)\s*:\s*(.+?\.[A-Za-z0-9_.\-]+)",
                fl_s,
                re.IGNORECASE
            )
            if m_src:
                cand = m_src.group(1).strip().strip('"\'`')
                cand = cand.replace("\\", "/").split("/")[-1].strip()
                if cand:
                    name = cand
                    break
        # 2. Fejlécben szereplő fájlnév (pl. "# SCRTREASURY.PA.YAML ULTRA-KOMPAKT...")
        if not name:
            for fl in first_lines:
                fl_s = fl.strip()
                m_hdr = re.match(
                    r"^#\s*([A-Za-z0-9_.\-]+\.(?:pa\.yaml|yaml|yml|json|txt|md|py|ps1|csv|xml|sql))",
                    fl_s,
                    re.IGNORECASE
                )
                if m_hdr:
                    name = m_hdr.group(1).strip()
                    if name.upper().endswith(".PA.YAML"):
                        name = name[:-8] + ".pa.yaml"
                    break
        # 3. Power Apps YAML struktúra felismerése (Screens: / ComponentDefinitions:)
        if not name:
            m_scr = re.search(r"(?:^|\n)Screens:\s*\n\s{2}([A-Za-z0-9_]+):", decoded_preview)
            if m_scr:
                name = f"{m_scr.group(1)}.pa.yaml"
            else:
                m_cmp = re.search(r"(?:^|\n)ComponentDefinitions:\s*\n\s{2}([A-Za-z0-9_]+):", decoded_preview)
                if m_cmp:
                    name = f"{m_cmp.group(1)}.pa.yaml"
        # 4. Általános komment fejléc (pl. "# VERTEXSTUDIO ERP DATAVERSE KOMPAKT SÉMA")
        if not name and first_lines:
            fl0 = first_lines[0].strip()
            if fl0.startswith("#"):
                hdr_txt = re.sub(r"\([^)]*\)", "", fl0.lstrip("#").strip()).strip()
                tr_map = str.maketrans("áéíóöőúüűÁÉÍÓÖŐÚÜŰ", "aeiooouuuAEIOOOUUU")
                hdr_ascii = hdr_txt.translate(tr_map)
                slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", hdr_ascii).strip("_")
                if len(slug) >= 4:
                    name = f"{slug[:48]}{ext}"

    if not name:
        prefix = "vertex_image" if ext in (".png", ".jpg", ".webp", ".gif") else ("vertex_file" if is_file_data else "vertex_inline")
        name = f"{prefix}_{c_idx}_{p_idx}{ext}"

    if used_names is not None:
        base_n, ext_n = os.path.splitext(name)
        cand = name
        counter = 2
        while cand.lower() in used_names:
            cand = f"{base_n}_{counter}{ext_n}"
            counter += 1
        used_names.add(cand.lower())
        name = cand
    return name


def _parse_vertex_studio_dataset(
    dataset_json: Dict[str, Any],
    project_id: str,
    location: str,
    use_system_prompt: bool = False,
    max_turns: Optional[int] = None
) -> Tuple[str, str, str, List[Dict[str, Any]], str, str, Dict[str, Any]]:
    """
    Feldolgozza a Vertex AI Dataset (text_prompt_1.0.0.yaml) JSON szerkezetét konzol üzenetekre,
    inline csatolmányokra, gondolkodási szintre és statisztikára.
    """
    import base64
    display_name = str(dataset_json.get("displayName") or dataset_json.get("name", "").split("/")[-1] or "Vertex Prompt")
    ds_meta = dataset_json.get("metadata") or {}
    meta_raw = ""
    gcs_uri = str(ds_meta.get("gcsUri") or "").strip()
    if gcs_uri:
        try:
            if gcs_uri.startswith("http://") or gcs_uri.startswith("https://"):
                import urllib.request
                with urllib.request.urlopen(gcs_uri, timeout=25) as resp:
                    meta_raw = resp.read().decode("utf-8", errors="replace")
            elif gcs_uri.startswith("gs://"):
                from google.cloud import storage as _gcs_mod
                bkt_n, blob_p = gcs_uri[5:].split("/", 1)
                meta_raw = _gcs_mod.Client().bucket(bkt_n).blob(blob_p).download_as_text()
        except Exception:
            meta_raw = ""
    if not meta_raw:
        meta_raw = str(ds_meta.get("text") or "{}")
    try:
        meta_obj = json.loads(meta_raw)
    except Exception:
        meta_obj = json.loads(str(ds_meta.get("text") or "{}"))
    sp = meta_obj.get("structured_prompt") or meta_obj.get("multimodal_prompt") or {}
    pm = sp.get("prompt_message") or {}
    if not pm:
        pm_camel = (((dataset_json.get("metadata") or {}).get("promptApiSchema") or {}).get("multimodalPrompt") or {}).get("promptMessage") or {}
        if pm_camel:
            pm = {
                "model": pm_camel.get("model", ""),
                "system_instruction": pm_camel.get("systemInstruction", {}),
                "generation_config": {
                    "thinking_config": {
                        "thinking_level": ((pm_camel.get("generationConfig") or {}).get("thinkingConfig") or {}).get("thinkingLevel", "HIGH")
                    }
                },
                "contents": pm_camel.get("contents", [])
            }

    raw_model = str(pm.get("model") or "gemini-4-carbon")
    short_model = raw_model.split("/")[-1] if "/" in raw_model else raw_model
    model = short_model
    for allowed in ["gemini-4-neon", "gemini-4-carbon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-pro-preview"]:
        if allowed in short_model:
            model = allowed
            break

    sys_parts = (pm.get("system_instruction") or {}).get("parts") or []
    ai_sys_text = "\n".join(str(p.get("text") or "") for p in sys_parts if isinstance(p, dict) and p.get("text")).strip()
    if not ai_sys_text:
        sys_gcs = str(ds_meta.get("systemInstructionGcsUri") or "").strip()
        if sys_gcs.startswith("gs://"):
            try:
                from google.cloud import storage as _gcs_mod
                bkt_n, blob_p = sys_gcs[5:].split("/", 1)
                ai_sys_text = _gcs_mod.Client().bucket(bkt_n).blob(blob_p).download_as_text().strip()
            except Exception:
                pass
        elif sys_gcs.startswith("http://") or sys_gcs.startswith("https://"):
            try:
                import urllib.request
                with urllib.request.urlopen(sys_gcs, timeout=15) as resp:
                    ai_sys_text = resp.read().decode("utf-8", errors="replace").strip()
            except Exception:
                pass

    gen_cfg = pm.get("generation_config") or {}
    th_cfg = gen_cfg.get("thinking_config") or {}
    thinking_level = str(th_cfg.get("thinking_level") or th_cfg.get("thinkingLevel") or "HIGH").upper()

    contents = pm.get("contents") or []
    messages: List[Dict[str, Any]] = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    tot_user_txt_tok = 0
    tot_user_att_tok = 0
    tot_model_ans_tok = 0
    tot_model_th_tok = 0

    for c_idx, content in enumerate(contents):
        if not isinstance(content, dict):
            continue
        role = content.get("role") or "user"
        if role not in ("user", "model"):
            role = "user"
        parts = content.get("parts") or []
        text_chunks = []
        thought_chunks = []
        drive_atts = []
        used_att_names: set = set()

        for p_idx, part in enumerate(parts):
            if not isinstance(part, dict):
                continue
            if "text" in part and part["text"] is not None:
                t_val = str(part["text"])
                if part.get("thought") or part.get("isThought"):
                    thought_chunks.append(t_val)
                else:
                    text_chunks.append(t_val)
            elif "inline_data" in part or "inlineData" in part:
                idata = part.get("inline_data") or part.get("inlineData") or {}
                mime_t = str(idata.get("mime_type") or idata.get("mimeType") or "text/plain")
                b64_str = str(idata.get("data") or "")
                raw_bytes = b""
                decoded_preview = ""
                try:
                    raw_bytes = base64.b64decode(b64_str)
                    if mime_t.startswith("text/") or "json" in mime_t or "xml" in mime_t or "yaml" in mime_t:
                        decoded_preview = raw_bytes.decode("utf-8", errors="replace")
                except Exception:
                    pass
                size_bytes = len(raw_bytes) if raw_bytes else int(len(b64_str) * 3 / 4)
                guessed_name = _resolve_vertex_studio_attachment_name(
                    idata, mime_t, decoded_preview, c_idx, p_idx, is_file_data=False, used_names=used_att_names
                )

                tok_est = _estimate_attachment_tokens(
                    raw_bytes=raw_bytes or None,
                    mime_type=mime_t,
                    size_bytes=size_bytes,
                    decoded_text=decoded_preview,
                    filename=guessed_name,
                )
                tot_user_att_tok += tok_est
                local_att_path = ""
                if raw_bytes:
                    try:
                        att_cache_dir = os.path.join(CONFIG_DIR, "VertexStudioCache", "InlineFiles")
                        os.makedirs(att_cache_dir, exist_ok=True)
                        safe_fname = re.sub(r'[^a-zA-Z0-9._-]', '_', guessed_name)[:80] or f"att_{c_idx}_{p_idx}"
                        ds_short = str(dataset_json.get("name", "")).split("/")[-1] or "ds"
                        local_att_path = os.path.join(att_cache_dir, f"{ds_short}_{c_idx}_{p_idx}_{safe_fname}")
                        with open(local_att_path, "wb") as af:
                            af.write(raw_bytes)
                    except Exception:
                        local_att_path = ""
                att_entry = {
                    "id": f"vs_inline_{c_idx}_{p_idx}",
                    "name": guessed_name,
                    "kind": "inlineData",
                    "mime_type": mime_t,
                    "size_bytes": size_bytes,
                    "token_count": tok_est,
                    "chunk_idx": c_idx,
                    "part_idx": p_idx
                }
                if local_att_path:
                    att_entry["local_path"] = local_att_path
                drive_atts.append(att_entry)
            elif "file_data" in part or "fileData" in part:
                fdata = part.get("file_data") or part.get("fileData") or {}
                f_uri = str(fdata.get("file_uri") or fdata.get("fileUri") or "")
                f_mime = str(fdata.get("mime_type") or fdata.get("mimeType") or "application/octet-stream")
                fname = _resolve_vertex_studio_attachment_name(
                    fdata, f_mime, "", c_idx, p_idx, is_file_data=True, used_names=used_att_names
                )
                drive_atts.append({
                    "id": f_uri or f"vs_file_{c_idx}_{p_idx}",
                    "name": fname,
                    "kind": "fileData",
                    "mime_type": f_mime,
                    "size_bytes": 0,
                    "token_count": 500,
                    "chunk_idx": c_idx,
                    "part_idx": p_idx
                })
                tot_user_att_tok += 500

        full_text = "\n\n".join([t for t in text_chunks if t.strip()]).strip()
        full_thought = "\n\n".join([t for t in thought_chunks if t.strip()]).strip()
        if not full_text and not full_thought and not drive_atts:
            continue

        if role == "user":
            if not full_text and drive_atts:
                full_text = "[Csatolt fájl: " + ", ".join(a["name"] for a in drive_atts) + "]"
            u_tok = _approx_tokens(len(full_text))
            tot_user_txt_tok += u_tok
            messages.append({
                "id": f"vs_u_{c_idx}_{uuid.uuid4().hex[:6]}",
                "role": "user",
                "text": full_text,
                "timestamp": now_str,
                "drive_attachments": drive_atts,
                "vertex_content_idx": c_idx,
                "tokens": {"prompt": u_tok + sum(a.get("token_count", 0) for a in drive_atts)}
            })
        else:
            ans_tok = _approx_tokens(len(full_text))
            th_tok = _approx_tokens(len(full_thought))
            tot_model_ans_tok += ans_tok
            tot_model_th_tok += th_tok
            messages.append({
                "id": f"vs_m_{c_idx}_{uuid.uuid4().hex[:6]}",
                "role": "model",
                "text": full_text,
                "answer_text": full_text,
                "thought_text": full_thought,
                "model": model,
                "thinking_level": thinking_level,
                "timestamp": now_str,
                "vertex_content_idx": c_idx,
                "tokens": {
                    "prompt": tot_user_txt_tok + tot_user_att_tok,
                    "candidate": ans_tok + th_tok,
                    "answer": ans_tok,
                    "thoughts": th_tok
                },
                "cost_usd": 0.0
            })

    if messages and messages[-1].get("role") == "model" and str(messages[-1].get("text") or "").strip() == "(Mentett felhasználói üzenet — még nincs AI válasz)":
        messages.pop()

    if max_turns and int(max_turns) > 0:
        limit_msgs = int(max_turns) * 2
        if len(messages) > limit_msgs:
            messages = messages[-limit_msgs:]

    sys_tok = _approx_tokens(len(ai_sys_text)) if (use_system_prompt and ai_sys_text) else 0
    in_tok = tot_user_txt_tok + tot_user_att_tok + sys_tok
    out_tok = tot_model_ans_tok + tot_model_th_tok
    stats = {
        "total_tokens": in_tok + out_tok,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "system_tokens": sys_tok,
        "user_total_tok": tot_user_txt_tok,
        "user_att_tok": tot_user_att_tok,
        "model_ans_tok": tot_model_ans_tok,
        "model_thought_tok": tot_model_th_tok,
    }
    return model, raw_model, ai_sys_text, messages, display_name, thinking_level, stats


def import_vertex_studio_chat(
    url_or_id: str,
    project_id: Optional[str] = None,
    location: str = "us-central1",
    service_account_path: Optional[str] = None,
    use_system_prompt: bool = True,
    max_turns: Optional[int] = None,
    auto_compact: bool = False
) -> Dict[str, Any]:
    """
    Importál egy Google Cloud Vertex AI Studio mentett promptot (Saved Prompt / Dataset)
    URL vagy Dataset ID alapján, lokális gyorsítótárral a gyors előnézethez és visszaszinkronhoz.
    """
    proj, loc, ds_id = _parse_vertex_studio_url(url_or_id, default_project=project_id, default_location=location)
    creds, sa_email, sa_path = _get_vertex_studio_credentials(service_account_path)

    url = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/datasets/{ds_id}"
    dataset_json = _vertex_studio_http_json(url, creds, method="GET")

    cache_dir = os.path.join(CONFIG_DIR, "VertexStudioCache")
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"{proj}_{loc}_{ds_id}.json")
    with open(cache_path, "w", encoding="utf-8") as cf:
        json.dump(dataset_json, cf, ensure_ascii=False, indent=2)

    model, raw_model, ai_sys_text, messages, display_name, parsed_th, vs_stats = _parse_vertex_studio_dataset(
        dataset_json,
        project_id=proj,
        location=loc,
        use_system_prompt=use_system_prompt,
        max_turns=max_turns
    )

    now = datetime.now()
    session_id = f"vertexstudio_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    tot_tok = vs_stats.get("total_tokens", 0)

    sess = {
        "session_id": session_id,
        "title": f"Vertex Studio: {display_name}",
        "source": "vertex_studio",
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": model,
        "current_thinking_level": parsed_th or "HIGH",
        "custom_system_prompt": ai_sys_text if (use_system_prompt and ai_sys_text) else None,
        "ai_studio_system_prompt": ai_sys_text,
        "imported_from": cache_path,
        "imported_vertex_dataset": {
            "project_id": proj,
            "location": loc,
            "dataset_id": ds_id,
            "resource_name": dataset_json.get("name", f"projects/{proj}/locations/{loc}/datasets/{ds_id}"),
            "display_name": display_name,
            "service_account_path": sa_path,
            "service_account_email": sa_email,
            "raw_model": raw_model,
            "console_url": f"https://console.cloud.google.com/agent-platform/studio/saved-prompts/locations/{loc}/{ds_id}?project={proj}"
        },
        "messages": messages,
        "aggregated_stats": {
            "context_tokens": tot_tok,
            "total_tokens": tot_tok,
            "input_tokens": vs_stats.get("input_tokens", 0),
            "output_tokens": vs_stats.get("output_tokens", 0),
            "system_tokens": vs_stats.get("system_tokens", 0),
            "user_tokens": vs_stats.get("user_total_tok", 0),
            "drive_attachment_tokens": vs_stats.get("user_att_tok", 0),
            "candidate_tokens": vs_stats.get("model_ans_tok", 0),
            "thoughts_tokens": vs_stats.get("model_thought_tok", 0),
            "billed_tokens": tot_tok,
            "prompt_tokens": vs_stats.get("input_tokens", 0),
            "cost_usd": 0.0,
            "message_count": len(messages)
        },
        "_cached_context_tokens": tot_tok,
        "_cached_updated_at": now_str
    }
    _save_session_atomic(session_id, sess)

    if auto_compact and len(messages) >= 4:
        try:
            compact_res = compact_session_with_gemini(session_id, model=model, preserve_last_n=2)
            if compact_res.get("success"):
                sess = get_session(session_id)
        except Exception as e:
            print(f"[VertexWebConsole] Auto-compact hiba Vertex Studio import után: {e}")

    return get_session(session_id)


def sync_session_to_vertex_studio(session_id: str, update_system_prompt: bool = True) -> Dict[str, Any]:
    """
    Visszaszinkronizálja a helyi session módosításait (törölt/szerkesztett üzenetek,
    kizárt inline mellékletek, system prompt, modell/thinking) a Google Cloud Vertex AI Studio
    Saved Prompt (Dataset) erőforrásba PATCH kéréssel.
    """
    sess = get_session(session_id)
    vmeta = sess.get("imported_vertex_dataset") or sess.get("published_vertex_dataset") or {}
    proj = str(vmeta.get("project_id") or "").strip()
    loc = str(vmeta.get("location") or "us-central1").strip()
    ds_id = str(vmeta.get("dataset_id") or "").strip()
    sa_path = str(vmeta.get("service_account_path") or "").strip() or None
    if not proj or not ds_id:
        return {"success": False, "error": "Nincs Vertex AI Studio dataset metaadat ehhez a munkamenethez."}

    has_file_data = any(
        da.get("kind") == "fileData"
        for m in (sess.get("messages") or [])
        for da in (m.get("drive_attachments") or [])
        if isinstance(da, dict)
    )
    if not has_file_data:
        orig_turns = len(sess.get("messages") or [])
        bkp_file = ""
        try:
            creds, _, _ = _get_vertex_studio_credentials(sa_path)
            api_url = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/datasets/{ds_id}"
            dataset_json = _vertex_studio_http_json(api_url, creds, method="GET")
            bkp_dir = os.path.join(CONFIG_DIR, "Backups", "VertexStudio")
            os.makedirs(bkp_dir, exist_ok=True)
            bkp_file = os.path.join(bkp_dir, f"{session_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
            with open(bkp_file, "w", encoding="utf-8") as bf:
                json.dump(dataset_json, bf, ensure_ascii=False, indent=2)
        except Exception:
            pass
        res = publish_session_to_vertex_studio(session_id=session_id, location=loc, force_new=False)
        if not res.get("success"):
            return res
        res["backup_path"] = bkp_file
        res["orig_turns"] = orig_turns
        res["new_turns"] = res.get("messages_uploaded", orig_turns)
        res["cloud_synced"] = True
        return res

    cache_path = sess.get("imported_from") or ""
    creds, sa_email, _ = _get_vertex_studio_credentials(sa_path)
    api_url = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/datasets/{ds_id}"

    # Mindig töltsük le a friss felhő állapotot biztonsági mentéshez + eredeti part-ok megőrzéséhez
    dataset_json = _vertex_studio_http_json(api_url, creds, method="GET")
    bkp_dir = os.path.join(CONFIG_DIR, "Backups", "VertexStudio")
    os.makedirs(bkp_dir, exist_ok=True)
    bkp_file = os.path.join(bkp_dir, f"{session_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    with open(bkp_file, "w", encoding="utf-8") as bf:
        json.dump(dataset_json, bf, ensure_ascii=False, indent=2)

    meta_obj = json.loads(str((dataset_json.get("metadata") or {}).get("text") or "{}"))
    sp_key = "multimodal_prompt" if "multimodal_prompt" in meta_obj else "structured_prompt"
    sp = meta_obj.setdefault(sp_key, {})
    pm = sp.setdefault("prompt_message", {})
    orig_contents = list(pm.get("contents") or [])
    if not orig_contents:
        pas_contents = (((dataset_json.get("metadata") or {}).get("promptApiSchema") or {}).get("multimodalPrompt") or {}).get("promptMessage", {}).get("contents") or []
        orig_contents = list(pas_contents)
    excl_atts = set(str(x).strip() for x in sess.get("excluded_drive_attachments", []))

    new_contents = []
    updated_msgs = []
    for m in sess.get("messages", []):
        m_copy = dict(m)
        role = m.get("role") or "user"
        orig_c_idx = m.get("vertex_content_idx")
        orig_parts = []
        if orig_c_idx is not None and 0 <= int(orig_c_idx) < len(orig_contents):
            orig_parts = list(orig_contents[int(orig_c_idx)].get("parts") or [])

        new_parts = []
        if role == "user":
            all_atts = []
            for da in (m.get("drive_attachments") or []):
                da_copy = dict(da)
                d_id = str(da.get("id", "")).strip()
                c_idx = da.get("chunk_idx")
                p_idx = da.get("part_idx")
                is_excl = (d_id in excl_atts) or (c_idx is not None and str(c_idx) in excl_atts)
                if not is_excl:
                    part_obj = None
                    if p_idx is not None and 0 <= int(p_idx) < len(orig_parts):
                        op = orig_parts[int(p_idx)]
                        if any(k in op for k in ("inline_data", "inlineData", "file_data", "fileData")):
                            part_obj = dict(op)
                    elif c_idx is not None and p_idx is not None:
                        if 0 <= int(c_idx) < len(orig_contents):
                            oc_parts = orig_contents[int(c_idx)].get("parts") or []
                            if 0 <= int(p_idx) < len(oc_parts):
                                part_obj = dict(oc_parts[int(p_idx)])
                    if part_obj:
                        da_copy["chunk_idx"] = len(new_contents)
                        da_copy["part_idx"] = len(new_parts)
                        da_copy["id"] = f"vs_inline_{len(new_contents)}_{len(new_parts)}"
                        new_parts.append(part_obj)
                else:
                    da_copy["chunk_idx"] = None
                all_atts.append(da_copy)
            m_copy["drive_attachments"] = all_atts

            txt = (m.get("text") or "").strip()
            if txt.startswith("[Csatolt fájl:") and new_parts:
                txt = ""
            if txt:
                new_parts.append({"text": txt})
            elif not new_parts:
                new_parts.append({"text": "[Inaktivált csatolmány]"})
        else:
            thought = (m.get("thought_text") or "").strip()
            answer = (m.get("answer_text") or m.get("text") or "").strip()
            if thought:
                new_parts.append({"text": thought, "thought": True})
            if answer:
                new_parts.append({"text": answer})

        if new_parts:
            m_copy["vertex_content_idx"] = len(new_contents)
            new_contents.append({"role": role, "parts": new_parts})
        updated_msgs.append(m_copy)

    if new_contents and new_contents[-1].get("role") == "user":
        new_contents.append({
            "role": "model",
            "parts": [{"text": "(Mentett felhasználói üzenet — még nincs AI válasz)"}],
        })

    pm["contents"] = new_contents
    if update_system_prompt and sess.get("custom_system_prompt") is not None:
        pm["system_instruction"] = {"parts": [{"text": sess.get("custom_system_prompt") or ""}]}

    cur_th = str(sess.get("current_thinking_level") or "HIGH").upper()
    pm.setdefault("generation_config", {}).setdefault("thinking_config", {})["thinking_level"] = cur_th
    cur_mod = str(sess.get("current_model") or "gemini-4-carbon")
    if cur_mod:
        pm["model"] = f"projects/{proj}/locations/global/publishers/google/models/{cur_mod}"

    patch_meta = dict(dataset_json.get("metadata") or {})
    patch_meta["text"] = json.dumps(meta_obj, ensure_ascii=False)

    # Szinkronizáljuk a promptApiSchema.multimodalPrompt.promptMessage mezőt is (camelCase)
    if isinstance(patch_meta.get("promptApiSchema"), dict):
        mm = patch_meta["promptApiSchema"].setdefault("multimodalPrompt", {})
        pm_camel = mm.setdefault("promptMessage", {})
        if cur_mod:
            pm_camel["model"] = pm["model"]
        camel_contents = []
        for c in new_contents:
            c_parts = []
            for p in c.get("parts", []):
                if "inline_data" in p:
                    idata = p["inline_data"]
                    c_parts.append({"inlineData": {"mimeType": idata.get("mime_type", "text/plain"), "data": idata.get("data", "")}})
                elif "file_data" in p:
                    fdata = p["file_data"]
                    c_parts.append({"fileData": {"mimeType": fdata.get("mime_type", ""), "fileUri": fdata.get("file_uri", "")}})
                else:
                    c_parts.append(dict(p))
            camel_contents.append({"role": c.get("role", "user"), "parts": c_parts})
        pm_camel["contents"] = camel_contents
        if update_system_prompt and sess.get("custom_system_prompt") is not None:
            pm_camel["systemInstruction"] = {"parts": [{"text": sess.get("custom_system_prompt") or ""}]}
        pm_camel.setdefault("generationConfig", {}).setdefault("thinkingConfig", {})["thinkingLevel"] = cur_th

    patch_url = f"{api_url}?updateMask=metadata"
    patch_body = {"metadata": patch_meta}
    if dataset_json.get("etag"):
        patch_body["etag"] = dataset_json["etag"]
    try:
        _vertex_studio_http_json(patch_url, creds, method="PATCH", body=patch_body)
        # PATCH válasz nem mindig tartalmazza a teljes promptApiSchema-t, ezért frissítsük GET-tel
        patched = _vertex_studio_http_json(api_url, creds, method="GET")
    except Exception as e:
        err_msg = str(e)
        hint = ""
        if "403" in err_msg or "PERMISSION_DENIED" in err_msg:
            hint = f" (Hiányzó jogosultság: adj 'Vertex AI User' / roles/aiplatform.user szerepkört a(z) {sa_email} fióknak a(z) {proj} projekten!)"
        return {
            "success": False,
            "error": f"Vertex AI Studio PATCH hiba: {err_msg}{hint}",
            "backup_path": bkp_file
        }

    # Frissítsük a helyi cache-t és a sessiont
    if cache_path:
        try:
            with open(cache_path, "w", encoding="utf-8") as cf:
                json.dump(patched, cf, ensure_ascii=False, indent=2)
        except Exception:
            pass

    sess["messages"] = updated_msgs
    _save_session_atomic(session_id, sess)

    return {
        "success": True,
        "backup_path": bkp_file,
        "orig_turns": len(orig_contents),
        "new_turns": len(new_contents),
        "project_id": proj,
        "location": loc,
        "dataset_id": ds_id,
        "service_account": sa_email,
        "cloud_synced": True
    }


def publish_session_to_vertex_studio(
    session_id: str,
    title_override: Optional[str] = None,
    location: str = "us-central1",
    force_new: bool = False,
) -> Dict[str, Any]:
    """Publishes or overwrites a local ConsoleSession as a Saved Prompt Dataset in Vertex AI Studio Library."""
    from VertexStudioPublisher import publish_session_to_studio

    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Session not found: {session_id}"}

    existing_meta = sess.get("published_vertex_dataset") or sess.get("imported_vertex_dataset") or {}
    target_proj = str(existing_meta.get("project_id") or "").strip() or None
    target_loc = str(existing_meta.get("location") or location or "us-central1").strip()
    target_ds_id = None if force_new else (str(existing_meta.get("dataset_id") or "").strip() or None)
    target_sa = str(existing_meta.get("service_account_path") or "").strip() or None

    res = publish_session_to_studio(
        session=sess,
        title_override=title_override,
        project_id=target_proj,
        location=target_loc,
        sa_path=target_sa,
        existing_dataset_id=target_ds_id,
        force_new=force_new,
    )
    if res.get("success"):
        now_iso = datetime.now().isoformat()
        sess["published_vertex_dataset"] = {
            "project_id": res.get("project_id"),
            "location": res.get("location"),
            "dataset_id": res.get("dataset_id"),
            "console_url": res.get("console_url"),
            "published_at": now_iso,
        }
        if sess.get("imported_vertex_dataset"):
            sess["imported_vertex_dataset"]["dataset_id"] = res.get("dataset_id")
            sess["imported_vertex_dataset"]["project_id"] = res.get("project_id")
            sess["imported_vertex_dataset"]["location"] = res.get("location")
            sess["imported_vertex_dataset"]["synced_at"] = now_iso
        _save_session_atomic(session_id, sess)
        res["session"] = sess
    return res

def browse_workspace_files(folder_path: Optional[str] = None) -> Dict[str, Any]:
    """Böngészési fát szolgáltat a Google Drive és a helyi kódok csatolásához és AI Studio fájlokhoz."""
    root_dir = folder_path or r"G:\My Drive\vertexstudio"
    if not os.path.exists(root_dir):
        root_dir = r"C:\Workspace"

    items = []
    parent_dir = os.path.dirname(os.path.abspath(root_dir)) if os.path.dirname(os.path.abspath(root_dir)) != root_dir else None

    # Gyors-elérési gyökerek a fejlécben
    quick_roots = [
        {"label": "📁 VertexStudio", "path": r"G:\My Drive\vertexstudio"},
        {"label": "🤖 AI Studio Chatek", "path": r"G:\My Drive\Google AI Studio"},
        {"label": "💻 Pharma Scripts", "path": r"C:\Workspace\scripts"},
        {"label": "📄 Google Drive", "path": r"G:\My Drive"}
    ]

    try:
        entries = sorted(os.listdir(root_dir))
        # 1. Mappák listázása (rejtett és temp mappák kiszűrésével)
        ignored_folders = {".git", ".gemini", ".agents", "node_modules", "__pycache__", ".vs", "bin", "obj", ".idea"}
        for e in entries:
            if e in ignored_folders or e.startswith("."):
                continue
            fp = os.path.join(root_dir, e)
            if os.path.isdir(fp):
                items.append({
                    "name": e,
                    "path": fp,
                    "is_dir": True,
                    "size_kb": 0
                })

        # 2. Fájlok listázása
        allowed_exts = {".prompt", ".yaml", ".fx.yaml", ".pa.yaml", ".json", ".sql", ".ps1", ".py", ".md", ".txt", ".csv", ".tsv", ".docx", ".doc", ".xlsx", ".xls", ".pdf", ".gdoc", ".gsheet", ".gslides", ".pptx", ".ppt", ".png", ".jpg", ".jpeg", ".webp"}
        is_ai_studio_dir = "ai studio" in root_dir.lower()

        for e in entries:
            if e.startswith("."):
                continue
            fp = os.path.join(root_dir, e)
            if os.path.isfile(fp):
                ext = os.path.splitext(e)[1].lower()
                sz = os.path.getsize(fp)
                
                # AI Studio / Zone Studio chat felismerés
                is_ai_studio_file = False
                if is_ai_studio_dir or ext in ("", ".prompt", ".json", ".md"):
                    try:
                        with open(fp, "r", encoding="utf-8", errors="ignore") as tf:
                            snip = tf.read(600)
                            if "chunkedPrompt" in snip or "runSettings" in snip or "<!-- zs-chat:" in snip or "<!-- ais-turn:" in snip:
                                is_ai_studio_file = True
                    except Exception:
                        pass

                if is_ai_studio_file or ext in allowed_exts or e.endswith(".pa.yaml") or e.endswith(".fx.yaml"):
                    items.append({
                        "name": e,
                        "path": fp,
                        "is_dir": False,
                        "size_kb": max(1, round(sz / 1024)),
                        "is_ai_studio": is_ai_studio_file
                    })

    except Exception as e:
        print(f"[VertexWebConsole] Hiba a mappa böngészésekor: {e}")

    return {
        "current_dir": root_dir,
        "parent_dir": parent_dir,
        "quick_roots": quick_roots,
        "items": items
    }

def get_all_antigravity_titles() -> Dict[str, str]:
    """Lekérdezi az Antigravity belső adatbázisából (conversation_summaries.db) a felhasználó által adott pontos címeket."""
    db_path = r"C:\Users\User\.gemini\antigravity\conversation_summaries.db"
    titles = {}
    if not os.path.exists(db_path):
        return titles
    try:
        import sqlite3
        conn = sqlite3.connect(db_path, timeout=2.0)
        c = conn.cursor()
        c.execute("SELECT conversation_id, title FROM conversation_summaries WHERE title != '';")
        for cid, t in c.fetchall():
            if t and str(t).strip():
                titles[cid] = str(t).strip()
        conn.close()
    except Exception as e:
        print(f"[VertexWebConsole] Hiba az Antigravity címek beolvasásakor: {e}")
    return titles

def list_antigravity_conversations() -> List[Dict[str, Any]]:
    r"""
    Feltérképezi a C:\Users\User\.gemini\antigravity\brain könyvtárban található összes
    Antigravity beszélgetést, és visszaadja azok metaadatait, sorszámát és címét.
    """
    brain_dir = r"C:\Users\User\.gemini\antigravity\brain"
    if not os.path.exists(brain_dir):
        return []

    db_titles = get_all_antigravity_titles()
    convs = []
    for cid in os.listdir(brain_dir):
        conv_dir = os.path.join(brain_dir, cid)
        if not os.path.isdir(conv_dir):
            continue
        t_path = os.path.join(conv_dir, ".system_generated", "logs", "transcript.jsonl")
        t_full = os.path.join(conv_dir, ".system_generated", "logs", "transcript_full.jsonl")
        target_path = t_full if os.path.exists(t_full) else t_path
        if not os.path.exists(target_path):
            continue

        sz = os.path.getsize(target_path)
        mtime = os.path.getmtime(target_path)
        dt = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")

        first_prompt = ""
        user_msgs = 0
        total_steps = 0
        try:
            with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    total_steps += 1
                    try:
                        obj = json.loads(line)
                        if obj.get("type") == "USER_INPUT":
                            user_msgs += 1
                            if not first_prompt:
                                c = obj.get("content") or ""
                                clean = re.sub(r"<[^>]+>", "", c).strip()
                                first_prompt = clean[:80].replace("\n", " ")
                    except Exception:
                        pass
        except Exception:
            pass

        exact_title = db_titles.get(cid)
        title = exact_title if exact_title else (first_prompt if first_prompt else f"Munkamenet {cid[:8]}")
        turns_count = user_msgs if user_msgs > 0 else max(1, total_steps // 2)
        convs.append({
            "conv_id": cid,
            "title": title,
            "updated_at": dt,
            "size_kb": round(sz / 1024, 1),
            "total_steps": total_steps,
            "user_messages": user_msgs,
            "turns_count": turns_count,
            "turns": turns_count
        })

    convs.sort(key=lambda x: x["updated_at"], reverse=True)
    return convs


def _estimate_cost(model: str, prompt_tokens: int, candidate_tokens: int) -> float:
    """Kiszámítja az adott modellhez és tokenekhez tartozó becsült költséget USD-ben (Single Source of Truth)."""
    try:
        import VertexBillingTracker as tracker
        m_clean = tracker.normalize_model_name(model)
        rates = tracker._get_effective_rates(m_clean, prompt_tokens=int(prompt_tokens or 0))
        cost_p = (float(prompt_tokens) / 1_000_000.0) * float(rates["prompt"])
        cost_c = (float(candidate_tokens) / 1_000_000.0) * float(rates["candidate"])
        return round(cost_p + cost_c, 6)
    except Exception:
        return round((prompt_tokens * 0.000003) + (candidate_tokens * 0.000015), 6)


def _parse_antigravity_transcript(
    conv_id: str,
    max_turns: Optional[int] = None
) -> Tuple[List[Dict[str, Any]], Set[str], str]:
    """
    Kiolvassa és feldolgozza egy Antigravity csevegés naplóját (transcript_full.jsonl vagy transcript.jsonl).
    Visszatér: (messages, file_references, title)
    """
    brain_dir = r"C:\Users\User\.gemini\antigravity\brain"
    conv_dir = os.path.join(brain_dir, conv_id)
    t_full = os.path.join(conv_dir, ".system_generated", "logs", "transcript_full.jsonl")
    t_compact = os.path.join(conv_dir, ".system_generated", "logs", "transcript.jsonl")

    path_to_read = t_full if os.path.exists(t_full) else t_compact
    if not os.path.exists(path_to_read):
        raise FileNotFoundError(f"Nem található Antigravity napló: {conv_id}")

    messages = []
    file_references = set()
    first_user_title = ""

    pending_model_thoughts: List[str] = []
    pending_model_contents: List[str] = []
    pending_model_tools: List[str] = []
    pending_model_ts = ""

    def flush_pending_model():
        nonlocal pending_model_thoughts, pending_model_contents, pending_model_ts, pending_model_tools
        if pending_model_contents or pending_model_thoughts or pending_model_tools:
            full_thought = "\n\n".join(t for t in pending_model_thoughts if t).strip()
            full_content = "\n\n".join(c for c in pending_model_contents if c).strip()

            if not full_content and full_thought:
                full_content = "*[A modell elmentette a belső gondolatmenetét, de a szöveges válasz generálása megszakadt.]*"
            elif not full_content and pending_model_tools:
                full_content = f"*[Hátterbeli műveletek / eszközhívások lefutottak: {', '.join(pending_model_tools[:5])}]*"

            th_tok = _approx_tokens(len(full_thought))
            ans_tok = _approx_tokens(len(full_content))
            cand_tok = th_tok + ans_tok
            p_tok = sum(m.get("tokens", {}).get("total", 0) for m in messages if m.get("role") == "user")
            tot_m_tok = p_tok + cand_tok
            cost = _estimate_cost("gemini-4-neon", p_tok, cand_tok)

            messages.append({
                "id": f"msg_model_{len(messages)+1}",
                "role": "model",
                "model": "gemini-4-neon",
                "thinking_level": "HIGH",
                "timestamp": pending_model_ts or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "thought_text": full_thought,
                "answer_text": full_content,
                "tokens": {
                    "prompt": p_tok,
                    "candidate": cand_tok,
                    "thoughts": th_tok,
                    "answer": ans_tok,
                    "total": tot_m_tok
                },
                "cost_usd": cost
            })
            pending_model_thoughts = []
            pending_model_contents = []
            pending_model_tools = []
            pending_model_ts = ""

    with open(path_to_read, "r", encoding="utf-8", errors="ignore") as f:
        for idx, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                step = json.loads(line)
            except Exception:
                continue

            stype = step.get("type")
            content = step.get("content") or ""
            thinking = step.get("thinking") or ""
            created_at = step.get("created_at", "")
            ts = created_at[:19].replace("T", " ") if created_at else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # Extract referenced files and media
            matches = re.findall(r'(?:file:///[A-Za-z]:/[^\s"\'<>]+|[A-Za-z]:\\[^\s"\'<>]+\.[a-zA-Z0-9]{2,5})', content)
            for m in matches:
                clean_m = m.replace("file:///", "").replace("/", "\\")
                if os.path.exists(clean_m):
                    file_references.add(clean_m)
            for med in (step.get("media") or []):
                uri = med.get("uri")
                if uri and os.path.exists(uri):
                    file_references.add(uri)

            if stype == "USER_INPUT":
                flush_pending_model()

                req_match = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", content, re.DOTALL)
                clean_text = req_match.group(1).strip() if req_match else content.strip()
                clean_text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", clean_text, flags=re.DOTALL).strip()
                clean_text = re.sub(r"<CONTEXT_SUMMARY>.*?</CONTEXT_SUMMARY>", "", clean_text, flags=re.DOTALL).strip()
                if "<slash_commands>" in clean_text:
                    clean_text = clean_text.split("<slash_commands>")[0].strip()

                if not first_user_title and clean_text:
                    first_user_title = clean_text[:60].replace("\n", " ")

                if clean_text:
                    u_tok = _approx_tokens(len(clean_text))
                    messages.append({
                        "id": f"msg_user_{len(messages)+1}",
                        "role": "user",
                        "timestamp": ts,
                        "text": clean_text,
                        "attachments": [],
                        "tokens": {
                            "prompt": u_tok,
                            "candidate": 0,
                            "total": u_tok
                        }
                    })
            elif stype == "PLANNER_RESPONSE":
                if not pending_model_ts and ts:
                    pending_model_ts = ts
                if thinking and str(thinking).strip():
                    pending_model_thoughts.append(str(thinking).strip())
                if content and str(content).strip():
                    pending_model_contents.append(str(content).strip())
                for tc in (step.get("tool_calls") or []):
                    sum_tc = tc.get("toolSummary") or tc.get("function", {}).get("name") or tc.get("id") or ""
                    if sum_tc:
                        pending_model_tools.append(str(sum_tc))

    flush_pending_model()

    if max_turns and max_turns > 0 and len(messages) > (max_turns * 2):
        messages = messages[-(max_turns * 2):]

    db_titles = get_all_antigravity_titles()
    exact_title = db_titles.get(conv_id)
    title = f"Antigravity: {exact_title}" if exact_title else (f"Antigravity: {first_user_title}" if first_user_title else f"Antigravity ({conv_id[:8]})")

    return messages, file_references, title


def import_antigravity_conversation(conv_id: str, max_turns: Optional[int] = None) -> Dict[str, Any]:
    r"""
    Importál egy meglévő Antigravity csevegést a C:\Users\User\.gemini\antigravity\brain\<conv_id>
    könyvtárból a Web Prompt Konzolba önálló munkamenetként (vagy elágazásként),
    kinyerve az összes üzenetet, belső gondolatot és hivatkozott fájlt!
    """
    messages, file_references, title = _parse_antigravity_transcript(conv_id, max_turns=max_turns)

    now = datetime.now()
    session_id = f"agy_{conv_id[:8]}_{now.strftime('%Y%m%d_%H%M%S')}"
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    sess = {
        "session_id": session_id,
        "title": title,
        "created_at": now_str,
        "updated_at": now_str,
        "current_model": "gemini-4-neon",
        "current_thinking_level": "HIGH",
        "custom_system_prompt": None,
        "compare_mode": False,
        "compare_model": "gemini-4-carbon",
        "source": "antigravity",
        "source_conv_id": conv_id,
        "referenced_files": list(file_references)[:50],
        "messages": messages
    }

    ctx_tok = _calculate_session_context_tokens(sess)
    sess["_cached_context_tokens"] = ctx_tok
    sess["_cached_updated_at"] = now_str
    p_tot = sum(m.get("tokens", {}).get("prompt", 0) for m in messages if m.get("role") == "model")
    c_tot = sum(m.get("tokens", {}).get("candidate", 0) for m in messages if m.get("role") == "model")
    ans_tot = sum(m.get("tokens", {}).get("answer", 0) for m in messages if m.get("role") == "model")
    th_tot = sum(m.get("tokens", {}).get("thoughts", 0) for m in messages if m.get("role") == "model")
    cost_tot = round(sum(m.get("cost_usd", 0.0) for m in messages), 4)

    sess["aggregated_stats"] = {
        "context_tokens": ctx_tok,
        "total_tokens": ctx_tok,
        "input_tokens": p_tot,
        "output_tokens": c_tot,
        "candidate_tokens": ans_tot,
        "thoughts_tokens": th_tot,
        "billed_tokens": ctx_tok,
        "prompt_tokens": p_tot,
        "cost_usd": cost_tot,
        "message_count": len(messages)
    }
    sess["total_tokens_used"] = ctx_tok
    sess["total_cost_usd"] = cost_tot

    _save_session_atomic(session_id, sess)
    return sess


def reload_imported_session(session_id: str) -> Dict[str, Any]:
    """
    Újratölti / befrissíti az importált Antigravity vagy Google AI Studio csevegést
    közvetlenül a legfrissebb forrásból (Google Drive letöltés / helyi lemez / Antigravity transcript),
    felülírva az időközben helyileg végzett módosításokat (kvázi reload parancs).
    """
    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Nem található session: {session_id}"}

    # 1. Antigravity csevegés újratöltése
    source_conv_id = sess.get("source_conv_id")
    is_ag = (sess.get("source") == "antigravity") or bool(source_conv_id) or session_id.startswith("agy_")
    if is_ag:
        conv_id = source_conv_id
        if not conv_id and session_id.startswith("agy_"):
            parts = session_id.split("_")
            if len(parts) >= 2:
                prefix = parts[1]
                brain_dir = r"C:\Users\User\.gemini\antigravity\brain"
                if os.path.exists(brain_dir):
                    for d in os.listdir(brain_dir):
                        if d.startswith(prefix) and os.path.isdir(os.path.join(brain_dir, d)):
                            conv_id = d
                            break
        if not conv_id:
            return {"success": False, "error": "Nem azonosítható az Antigravity forrás azonosítója (conv_id)."}

        try:
            messages, file_references, title = _parse_antigravity_transcript(conv_id)
            sess["messages"] = messages
            sess["referenced_files"] = list(file_references)[:50]
            if title and (not sess.get("title") or sess["title"].startswith("Antigravity")):
                sess["title"] = title
            if sess.get("current_model") in (None, "gemini-4-argon"):
                sess["current_model"] = "gemini-4-neon"

            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            sess["updated_at"] = now_str
            sess["reloaded_at"] = now_str

            ctx_tok = _calculate_session_context_tokens(sess)
            sess["_cached_context_tokens"] = ctx_tok
            sess["_cached_updated_at"] = now_str
            p_tot = sum(m.get("tokens", {}).get("prompt", 0) for m in messages if m.get("role") == "model")
            c_tot = sum(m.get("tokens", {}).get("candidate", 0) for m in messages if m.get("role") == "model")
            ans_tot = sum(m.get("tokens", {}).get("answer", 0) for m in messages if m.get("role") == "model")
            th_tot = sum(m.get("tokens", {}).get("thoughts", 0) for m in messages if m.get("role") == "model")
            cost_tot = round(sum(m.get("cost_usd", 0.0) for m in messages), 4)

            sess["aggregated_stats"] = {
                "context_tokens": ctx_tok,
                "total_tokens": ctx_tok,
                "input_tokens": p_tot,
                "output_tokens": c_tot,
                "candidate_tokens": ans_tot,
                "thoughts_tokens": th_tot,
                "billed_tokens": ctx_tok,
                "prompt_tokens": p_tot,
                "cost_usd": cost_tot,
                "message_count": len(messages)
            }
            sess["total_tokens_used"] = ctx_tok
            sess["total_cost_usd"] = cost_tot

            _save_session_atomic(session_id, sess)
            return {
                "success": True,
                "session": sess,
                "message": f"Antigravity csevegés sikeresen újratöltve a legfrissebb forrásból ({len(messages)} üzenet, {ctx_tok:,} token)."
            }
        except Exception as e:
            return {"success": False, "error": f"Hiba az Antigravity napló beolvasásakor: {e}"}


    # 1b. Vertex AI Studio Saved Prompt újratöltése (importált vagy felhőbe feltöltött chat)
    vmeta = sess.get("imported_vertex_dataset") or sess.get("published_vertex_dataset") or {}
    is_vertex_studio = (sess.get("source") == "vertex_studio") or bool(vmeta.get("dataset_id")) or session_id.startswith("vertexstudio_")
    if is_vertex_studio:
        proj = str(vmeta.get("project_id") or "").strip()
        loc = str(vmeta.get("location") or "us-central1").strip()
        ds_id = str(vmeta.get("dataset_id") or "").strip()
        sa_path = str(vmeta.get("service_account_path") or "").strip() or None
        if not proj or not ds_id:
            return {"success": False, "error": "Hiányzó Vertex AI Studio projekt/dataset metaadat az újratöltéshez."}
        try:
            creds, _, _ = _get_vertex_studio_credentials(sa_path)
            url = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/datasets/{ds_id}"
            dataset_json = _vertex_studio_http_json(url, creds, method="GET")
            try:
                ver_url = f"{url}/datasetVersions"
                ver_resp = _vertex_studio_http_json(ver_url, creds, method="GET")
                vers = ver_resp.get("datasetVersions") or []
                if vers:
                    vers.sort(key=lambda x: str(x.get("updateTime") or x.get("createTime") or ""), reverse=True)
                    latest_v = vers[0]
                    lv_meta = latest_v.get("metadata") or {}
                    ds_meta = dataset_json.setdefault("metadata", {})
                    if str(latest_v.get("updateTime") or "") >= str(dataset_json.get("updateTime") or ""):
                        if lv_meta.get("gcsUri"):
                            ds_meta["gcsUri"] = lv_meta["gcsUri"]
                        if lv_meta.get("systemInstructionGcsUri"):
                            ds_meta["systemInstructionGcsUri"] = lv_meta["systemInstructionGcsUri"]
                        if lv_meta.get("text"):
                            ds_meta["text"] = lv_meta["text"]
            except Exception:
                pass
            cache_dir = os.path.join(CONFIG_DIR, "VertexStudioCache")
            os.makedirs(cache_dir, exist_ok=True)
            cache_path = os.path.join(cache_dir, f"{proj}_{loc}_{ds_id}.json")
            with open(cache_path, "w", encoding="utf-8") as cf:
                json.dump(dataset_json, cf, ensure_ascii=False, indent=2)

            model, raw_model, ai_sys_text, messages, display_name, parsed_th, vs_stats = _parse_vertex_studio_dataset(
                dataset_json,
                project_id=proj,
                location=loc,
                use_system_prompt=bool(sess.get("custom_system_prompt"))
            )
            sess["messages"] = messages
            sess["ai_studio_system_prompt"] = ai_sys_text
            tot_tok = vs_stats.get("total_tokens", 0)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            sess["aggregated_stats"] = {
                "context_tokens": tot_tok,
                "total_tokens": tot_tok,
                "input_tokens": vs_stats.get("input_tokens", 0),
                "output_tokens": vs_stats.get("output_tokens", 0),
                "system_tokens": vs_stats.get("system_tokens", 0),
                "user_tokens": vs_stats.get("user_total_tok", 0),
                "drive_attachment_tokens": vs_stats.get("user_att_tok", 0),
                "candidate_tokens": vs_stats.get("model_ans_tok", 0),
                "thoughts_tokens": vs_stats.get("model_thought_tok", 0),
                "billed_tokens": tot_tok,
                "prompt_tokens": vs_stats.get("input_tokens", 0),
                "cost_usd": 0.0,
                "message_count": len(messages)
            }
            sess["_cached_context_tokens"] = tot_tok
            sess["_cached_updated_at"] = now_str
            if parsed_th:
                sess["current_thinking_level"] = parsed_th
            if sess.get("custom_system_prompt") and ai_sys_text:
                sess["custom_system_prompt"] = ai_sys_text
            sess["imported_from"] = cache_path
            sess["updated_at"] = now_str
            sess["reloaded_at"] = now_str
            _save_session_atomic(session_id, sess)
            return {
                "success": True,
                "session": sess,
                "message": f"Vertex AI Studio csevegés sikeresen újratöltve a felhőből ({len(messages)} üzenet, {tot_tok:,} token)."
            }
        except Exception as e:
            return {"success": False, "error": f"Hiba a Vertex AI Studio újratöltésekor: {e}"}

    # 2. Google AI Studio csevegés újratöltése
    is_aistudio = bool(sess.get("imported_from")) or bool(sess.get("imported_gdrive_id")) or session_id.startswith("aistudio_")
    if is_aistudio:
        gdrive_id = sess.get("imported_gdrive_id")
        src_path = sess.get("imported_from", "")

        # Ha felhős Google Drive fájlból származik, töltsük le a legfrissebb változatot!
        if gdrive_id:
            import GDriveCliBridge as gdrive_cli
            cache_dir = os.path.join(CONFIG_DIR, "AiStudioCache")
            os.makedirs(cache_dir, exist_ok=True)
            target_path = os.path.join(cache_dir, f"{gdrive_id}.prompt")
            dl = gdrive_cli.download_to_path(gdrive_id, target_path)
            if dl.get("success"):
                src_path = target_path
            else:
                target_json = os.path.join(cache_dir, f"{gdrive_id}.json")
                dl2 = gdrive_cli.download_to_path(gdrive_id, target_json)
                if dl2.get("success"):
                    src_path = target_json
                elif not os.path.exists(src_path):
                    return {"success": False, "error": f"Nem sikerült frissíteni a Drive fájlt: {dl.get('error')}"}

        if not src_path or not os.path.exists(src_path):
            return {"success": False, "error": f"Nem található a forrás AI Studio fájl: {src_path}"}

        try:
            model, raw_model, ai_sys_text, messages, file_title, parsed_th, aistudio_stats = _parse_ai_studio_file(
                src_path,
                use_system_prompt=bool(sess.get("custom_system_prompt"))
            )
            sess["messages"] = messages
            sess["ai_studio_system_prompt"] = ai_sys_text
            sess["aistudio_stats"] = aistudio_stats
            tot_tok = aistudio_stats.get("total_tokens", 0)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            sess["aggregated_stats"] = {
                "context_tokens": tot_tok,
                "total_tokens": tot_tok,
                "input_tokens": aistudio_stats.get("input_tokens", 0),
                "output_tokens": aistudio_stats.get("output_tokens", 0),
                "system_tokens": aistudio_stats.get("system_tokens", 0),
                "user_tokens": aistudio_stats.get("user_total_tok", 0),
                "drive_attachment_tokens": aistudio_stats.get("user_att_tok", 0),
                "candidate_tokens": aistudio_stats.get("model_ans_tok", 0),
                "thoughts_tokens": aistudio_stats.get("model_thought_tok", 0),
                "billed_tokens": tot_tok,
                "prompt_tokens": aistudio_stats.get("input_tokens", 0),
                "cost_usd": 0.0,
                "message_count": len(messages)
            }
            sess["_cached_context_tokens"] = tot_tok
            sess["_cached_updated_at"] = now_str
            if parsed_th:
                sess["current_thinking_level"] = parsed_th
            if sess.get("custom_system_prompt") and ai_sys_text:
                sess["custom_system_prompt"] = ai_sys_text
            sess["imported_from"] = src_path
            sess["updated_at"] = now_str
            sess["reloaded_at"] = now_str
            _save_session_atomic(session_id, sess)
            return {
                "success": True,
                "session": sess,
                "message": f"Google AI Studio csevegés sikeresen frissítve a legfrissebb forrásból ({len(messages)} üzenet, {tot_tok:,} token)."
            }
        except Exception as e:
            return {"success": False, "error": f"Hiba az AI Studio fájl feldolgozásakor: {e}"}

    return {"success": False, "error": "Ez a csevegés nem importált forrásból származik."}

def _format_markdown_in_docx(doc, text: str):
    import docx
    from docx.shared import Pt, Inches, RGBColor
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    def add_formatted_runs(p, raw_text: str):
        tokens = re.split(r'(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)', raw_text)
        for tok in tokens:
            if not tok:
                continue
            if tok.startswith('`') and tok.endswith('`') and len(tok) >= 2:
                run = p.add_run(tok[1:-1])
                run.font.name = 'Consolas'
                run.font.size = Pt(9.5)
                run.font.color.rgb = RGBColor(3, 105, 161)
            elif tok.startswith('**') and tok.endswith('**') and len(tok) >= 4:
                run = p.add_run(tok[2:-2])
                run.bold = True
            elif tok.startswith('*') and tok.endswith('*') and len(tok) >= 2:
                run = p.add_run(tok[1:-1])
                run.italic = True
            else:
                p.add_run(tok)

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        trimmed = line.strip()

        # Code block
        if trimmed.startswith('```'):
            lang = trimmed[3:].strip()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines) and lines[i].strip().startswith('```'):
                i += 1

            code_text = '\n'.join(code_lines)
            if code_text.strip():
                tbl = doc.add_table(rows=1, cols=1)
                tbl.autofit = False
                tbl.columns[0].width = Inches(6.5)
                cell = tbl.cell(0, 0)
                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="0F172A"/>')
                cell._tc.get_or_add_tcPr().append(shading)
                cp = cell.paragraphs[0]
                cp.paragraph_format.space_before = Pt(4)
                cp.paragraph_format.space_after = Pt(4)
                if lang:
                    lbl_run = cp.add_run(f"[{lang.upper()}]\n")
                    lbl_run.font.name = 'Consolas'
                    lbl_run.font.size = Pt(8)
                    lbl_run.font.color.rgb = RGBColor(251, 191, 36)
                    lbl_run.bold = True
                c_run = cp.add_run(code_text)
                c_run.font.name = 'Consolas'
                c_run.font.size = Pt(8.5)
                c_run.font.color.rgb = RGBColor(241, 245, 249)
                doc.add_paragraph().paragraph_format.space_after = Pt(4)
            continue

        # Markdown Table
        if trimmed.startswith('|') and trimmed.endswith('|') and '|' in trimmed[1:-1]:
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith('|') and lines[i].strip().endswith('|'):
                table_lines.append(lines[i].strip())
                i += 1

            raw_rows = []
            for tl in table_lines:
                cells = [c.strip() for c in tl.split('|')[1:-1]]
                if all(re.match(r'^:?-+:?$', c) for c in cells if c):
                    continue
                raw_rows.append(cells)

            if raw_rows:
                num_cols = max(len(r) for r in raw_rows)
                tbl = doc.add_table(rows=len(raw_rows), cols=num_cols)
                tbl.style = 'Table Grid'
                for r_idx, row_data in enumerate(raw_rows):
                    for c_idx, cell_value in enumerate(row_data):
                        if c_idx < num_cols:
                            c = tbl.cell(r_idx, c_idx)
                            cp = c.paragraphs[0]
                            cp.paragraph_format.space_before = Pt(2)
                            cp.paragraph_format.space_after = Pt(2)
                            add_formatted_runs(cp, cell_value)
                            if r_idx == 0:
                                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>')
                                c._tc.get_or_add_tcPr().append(shading)
                                for run in cp.runs:
                                    run.bold = True
                doc.add_paragraph().paragraph_format.space_after = Pt(4)
            continue

        # Headings
        if trimmed.startswith('#### '):
            doc.add_heading(trimmed[5:], level=4)
        elif trimmed.startswith('### '):
            doc.add_heading(trimmed[4:], level=3)
        elif trimmed.startswith('## '):
            doc.add_heading(trimmed[3:], level=2)
        elif trimmed.startswith('# '):
            doc.add_heading(trimmed[2:], level=1)
        elif trimmed.startswith('- ') or trimmed.startswith('* '):
            p = doc.add_paragraph(style='List Bullet')
            add_formatted_runs(p, trimmed[2:])
        elif re.match(r'^\d+\.\s+', trimmed):
            num_match = re.match(r'^\d+\.\s+', trimmed)
            p = doc.add_paragraph(style='List Number')
            add_formatted_runs(p, trimmed[num_match.end():])
        elif trimmed in ('---', '***', '___'):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(6)
            p_border = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="6" w:space="1" w:color="CBD5E1"/></w:pBdr>')
            p._p.get_or_add_pPr().append(p_border)
        elif trimmed:
            p = doc.add_paragraph()
            add_formatted_runs(p, line)

        i += 1

def export_session_to_docx(session_id: str) -> str:
    """Exportálja a megadott csevegést prémium formázott Word (.docx) dokumentumba."""
    import docx
    from docx.shared import Pt, Inches

    sess = get_session(session_id)
    title = sess.get("title", "Csevegés export")
    safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:45].strip() or "cseveges_export"

    export_dir = os.path.join(CONFIG_DIR, "Exports")
    os.makedirs(export_dir, exist_ok=True)
    out_file = os.path.join(export_dir, f"{safe_title}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.docx")

    doc = docx.Document()
    doc.add_heading(title, level=0)
    meta_p = doc.add_paragraph()
    meta_p.add_run(f"Készült: {sess.get('created_at', '')} | Frissítve: {sess.get('updated_at', '')}\n").font.size = Pt(9)
    meta_p.add_run(f"Modell: {sess.get('current_model', '')} ({sess.get('current_thinking_level', '')})\n").font.size = Pt(9)
    stats = sess.get("aggregated_stats", {})
    meta_p.add_run(f"Összes token: {stats.get('total_tokens', 0):,} | Becsült költség: ${stats.get('cost_usd', 0.0):.4f} USD\n").font.size = Pt(9)

    for idx, msg in enumerate(sess.get("messages", [])):
        role = msg.get("role")
        ts = msg.get("timestamp", "")
        if role == "user":
            doc.add_heading(f"👤 Felhasználó ({ts})", level=2)
            p = doc.add_paragraph(msg.get("text", ""))
            p.paragraph_format.left_indent = Inches(0.2)
        else:
            m_name = msg.get("model", "AI Modell")
            m_th = msg.get("thinking_level", "HIGH")
            doc.add_heading(f"🤖 {m_name} [{m_th}] ({ts})", level=2)

            ans = msg.get("answer_text", "")
            rounds = msg.get("debate_rounds", [])
            if ans and rounds:
                rounds = [r for r in rounds if "független döntőbíró" not in str(r.get("role", "")).lower()]
            if rounds:
                doc.add_heading("⚖️ Dialektikus Vita Menete", level=3)
                for r in rounds:
                    p_r = doc.add_paragraph()
                    run_r = p_r.add_run(f"[{r.get('role', 'Forduló')}]:\n")
                    run_r.bold = True
                    _format_markdown_in_docx(doc, r.get("text", ""))

            if ans:
                _format_markdown_in_docx(doc, ans)

            cmp_data = msg.get("compare_data")
            if cmp_data:
                cmp_m = cmp_data.get("model", "A/B Modell")
                cmp_tok = cmp_data.get("tokens", {}).get("total", 0)
                doc.add_heading(f"⚔️ Összehasonlító Válasz: {cmp_m} ({cmp_tok} tok)", level=3)
                if cmp_data.get("answer_text"):
                    _format_markdown_in_docx(doc, cmp_data.get("answer_text"))

    doc.save(out_file)
    return out_file

def export_blueprint_to_docx(title: str, blueprint_text: str, session_id: str = "") -> str:
    """Exportál egy tetszőleges Markdown Blueprintet prémium Word (.docx) dokumentumba."""
    import docx
    from docx.shared import Pt

    safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:45].strip() or "blueprint_export"
    export_dir = os.path.join(CONFIG_DIR, "Exports")
    os.makedirs(export_dir, exist_ok=True)
    out_file = os.path.join(export_dir, f"{safe_title}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.docx")

    doc = docx.Document()
    doc.add_heading(title, level=0)
    meta_p = doc.add_paragraph()
    meta_p.add_run(f"Készült: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | VertexStudio Swarm Blueprint\n").font.size = Pt(9)
    if session_id:
        meta_p.add_run(f"Session ID: {session_id}\n").font.size = Pt(8.5)

    _format_markdown_in_docx(doc, blueprint_text)
    doc.save(out_file)
    return out_file

def _convert_html_to_pdf(html_file: str, pdf_file: str):
    import subprocess
    import time
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
    ]
    browser_exe = next((p for p in edge_paths if os.path.exists(p)), None)
    if browser_exe:
        file_url = "file:///" + html_file.replace("\\", "/")
        cmd = [
            browser_exe,
            "--headless",
            "--disable-gpu",
            "--run-all-compositor-stages-before-draw",
            f"--print-to-pdf={pdf_file}",
            "--no-pdf-header-footer",
            file_url
        ]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.communicate(timeout=25)
        time.sleep(0.5)
        if os.path.exists(pdf_file) and os.path.getsize(pdf_file) > 0:
            return

    try:
        import fitz
        doc = fitz.open(html_file)
        pdf_bytes = doc.convert_to_pdf()
        with open(pdf_file, "wb") as pf:
            pf.write(pdf_bytes)
        return
    except Exception as e:
        raise RuntimeError(f"Nem sikerült PDF-et generálni (Edge/Chrome/PyMuPDF hiba): {e}")

def _markdown_to_simple_html(md_text: str) -> str:
    import html as htmllib
    if not md_text:
        return ""
    lines = md_text.splitlines()
    out = []
    i = 0
    in_code = False
    code_lang = ""
    code_lines = []

    while i < len(lines):
        line = lines[i]
        trimmed = line.strip()

        if trimmed.startswith("```"):
            if not in_code:
                in_code = True
                code_lang = trimmed[3:].strip()
                code_lines = []
            else:
                in_code = False
                c_html = htmllib.escape("\n".join(code_lines))
                lang_badge = f'<div style="font-size: 8pt; font-weight: bold; color: #fbbf24; margin-bottom: 4px;">[{code_lang.upper() or "KÓD"}]</div>' if code_lang else ""
                out.append(f'<div style="background: #0f172a; border: 1px solid #1e293b; border-radius: 6px; padding: 10px 14px; margin: 10px 0; page-break-inside: avoid;">{lang_badge}<pre style="margin: 0; color: #f8fafc; font-family: Consolas, monospace; font-size: 8pt; line-height: 1.4; overflow-x: auto; white-space: pre-wrap;"><code>{c_html}</code></pre></div>')
            i += 1
            continue

        if in_code:
            code_lines.append(line)
            i += 1
            continue

        if trimmed.startswith("|") and trimmed.endswith("|") and "|" in trimmed[1:-1]:
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                table_lines.append(lines[i].strip())
                i += 1

            rows = []
            for tl in table_lines:
                cells = [c.strip() for c in tl.split("|")[1:-1]]
                if all(re.match(r"^:?-+:?$", c) for c in cells if c):
                    continue
                rows.append(cells)

            if rows:
                t_html = ['<table style="width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 8.5pt; page-break-inside: avoid;">']
                for r_idx, row in enumerate(rows):
                    t_html.append("<tr>")
                    tag = "th" if r_idx == 0 else "td"
                    bg = "background: #f1f5f9; font-weight: 600; color: #0f172a;" if r_idx == 0 else ("background: #f8fafc;" if r_idx % 2 == 1 else "background: #ffffff;")
                    for c in row:
                        c_fmt = htmllib.escape(c)
                        c_fmt = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', c_fmt)
                        c_fmt = re.sub(r'`([^`]+)`', r'<code style="background: #e2e8f0; color: #0369a1; padding: 1px 4px; border-radius: 3px; font-family: Consolas, monospace; font-size: 8pt;">\1</code>', c_fmt)
                        t_html.append(f'<{tag} style="border: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; {bg}">{c_fmt}</{tag}>')
                    t_html.append("</tr>")
                t_html.append("</table>")
                out.append("".join(t_html))
            continue

        if trimmed.startswith("#### "):
            h = htmllib.escape(trimmed[5:])
            out.append(f'<h4 style="font-size: 10pt; color: #0369a1; margin: 10px 0 4px 0; font-weight: 700;">{h}</h4>')
        elif trimmed.startswith("### "):
            h = htmllib.escape(trimmed[4:])
            out.append(f'<h3 style="font-size: 11pt; color: #0f172a; margin: 14px 0 6px 0; font-weight: 700; border-bottom: 1px solid #e2e8f0; padding-bottom: 2px;">{h}</h3>')
        elif trimmed.startswith("## "):
            h = htmllib.escape(trimmed[3:])
            out.append(f'<h2 style="font-size: 13pt; color: #0f172a; margin: 18px 0 8px 0; font-weight: 700; border-bottom: 1.5px solid #cbd5e1; padding-bottom: 3px;">{h}</h2>')
        elif trimmed.startswith("# "):
            h = htmllib.escape(trimmed[2:])
            out.append(f'<h1 style="font-size: 16pt; color: #0284c7; margin: 22px 0 10px 0; font-weight: 700; border-bottom: 2px solid #0284c7; padding-bottom: 4px;">{h}</h1>')
        elif trimmed.startswith("- ") or trimmed.startswith("* "):
            c_fmt = htmllib.escape(trimmed[2:])
            c_fmt = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', c_fmt)
            c_fmt = re.sub(r'`([^`]+)`', r'<code style="background: #f1f5f9; color: #0369a1; padding: 1px 4px; border-radius: 3px; font-family: Consolas, monospace; font-size: 8pt;">\1</code>', c_fmt)
            out.append(f'<li style="margin-left: 18px; margin-bottom: 3px;">{c_fmt}</li>')
        elif trimmed in ("---", "***"):
            out.append('<hr style="border: none; border-top: 1px solid #e2e8f0; margin: 16px 0;">')
        elif trimmed:
            c_fmt = htmllib.escape(line)
            c_fmt = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', c_fmt)
            c_fmt = re.sub(r'`([^`]+)`', r'<code style="background: #f1f5f9; color: #0369a1; padding: 1px 4px; border-radius: 3px; font-family: Consolas, monospace; font-size: 8pt;">\1</code>', c_fmt)
            out.append(f'<p style="margin: 0 0 6px 0; line-height: 1.5;">{c_fmt}</p>')

        i += 1

    return "\n".join(out)

def export_session_to_pdf(session_id: str) -> str:
    """Exportálja a megadott csevegést prémium minőségű natív PDF dokumentumba."""
    import html as htmllib

    sess = get_session(session_id)
    title = sess.get("title", "Csevegés export")
    safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:45].strip() or "cseveges_export"

    export_dir = os.path.join(CONFIG_DIR, "Exports")
    os.makedirs(export_dir, exist_ok=True)
    ts_str = datetime.now().strftime('%Y%m%d_%H%M%S')
    html_file = os.path.join(export_dir, f"{safe_title}_{ts_str}.html")
    pdf_file = os.path.join(export_dir, f"{safe_title}_{ts_str}.pdf")

    body_parts = [f"""
    <div style="margin-bottom: 20px;">
      <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #0284c7; padding-bottom: 8px;">
        <div>
          <div style="font-size: 8pt; font-weight: bold; color: #0284c7; text-transform: uppercase; letter-spacing: 0.05em;">VertexStudio Enterprise Architect • Csevegés Export</div>
          <div style="font-size: 15pt; font-weight: bold; color: #0f172a; margin-top: 4px;">{htmllib.escape(title)}</div>
        </div>
        <div style="text-align: right; font-size: 8pt; color: #64748b; font-family: Consolas, monospace;">
          <div>{sess.get('created_at', '')}</div>
          <div style="color: #0284c7; font-weight: bold; margin-top: 2px;">{sess.get('current_model', 'gemini-4-neon')}</div>
        </div>
      </div>
    </div>
    """]

    for idx, m in enumerate(sess.get("messages", [])):
        role = m.get("role")
        ts = m.get("timestamp", "")
        if role == "user":
            u_text = htmllib.escape(m.get("text", ""))
            body_parts.append(f"""
            <div style="background: #f8fafc; border-left: 4px solid #0284c7; border: 1px solid #e2e8f0; border-left-width: 4px; border-left-color: #0284c7; padding: 10px 14px; border-radius: 0 8px 8px 0; margin-bottom: 16px; page-break-inside: avoid;">
              <div style="font-size: 9pt; font-weight: bold; color: #0284c7; margin-bottom: 4px;">👤 Felhasználó <span style="font-size: 8pt; font-weight: normal; color: #64748b; font-family: Consolas, monospace;">({ts})</span></div>
              <div style="font-size: 9.5pt; color: #1e293b; white-space: pre-wrap;">{u_text}</div>
            </div>
            """)
        else:
            m_name = m.get("model", "AI Modell")
            m_th = m.get("thinking_level", "HIGH")

            ans_txt = m.get("answer_text", "")
            rounds_html = ""
            rounds = m.get("debate_rounds", [])
            if ans_txt and rounds:
                rounds = [r for r in rounds if "független döntőbíró" not in str(r.get("role", "")).lower()]
            if rounds:
                rounds_inner = []
                for r in rounds:
                    r_role = htmllib.escape(r.get("role", "Forduló"))
                    r_text = _markdown_to_simple_html(r.get("text", ""))
                    rounds_inner.append(f'<div style="margin-bottom: 10px; padding: 8px 12px; background: #f8fafc; border-radius: 6px; border: 1px solid #e2e8f0;"><div style="font-weight: bold; font-size: 8.5pt; color: #e11d48; margin-bottom: 4px;">{r_role}</div><div>{r_text}</div></div>')
                rounds_html = f'<div style="background: #fff1f2; border: 1px solid #fecdd3; border-radius: 8px; padding: 12px; margin-bottom: 16px;"><div style="font-size: 9.5pt; font-weight: bold; color: #be123c; margin-bottom: 8px;">⚖️ Dialektikus Vita Menete</div>{"".join(rounds_inner)}</div>'

            m_body = _markdown_to_simple_html(ans_txt)
            cmp_data = m.get("compare_data")
            cmp_html = ""
            if cmp_data:
                cmp_m = htmllib.escape(cmp_data.get("model", "A/B Modell"))
                cmp_tok = cmp_data.get("tokens", {}).get("total", 0)
                cmp_body = _markdown_to_simple_html(cmp_data.get("answer_text", ""))
                cmp_html = f'''<div style="background: #f8fafc; border: 1px solid #cbd5e1; border-left: 4px solid #6366f1; padding: 12px 16px; border-radius: 0 8px 8px 0; margin-top: 14px;"><div style="font-size: 9pt; font-weight: bold; color: #4338ca; margin-bottom: 6px;">⚔️ Összehasonlító Válasz: {cmp_m} ({cmp_tok} tok)</div><div style="font-size: 9pt; color: #1e293b;">{cmp_body}</div></div>'''

            body_parts.append(f"""
            <div style="background: #ffffff; border: 1px solid #e2e8f0; border-left: 4px solid #10b981; padding: 14px 18px; border-radius: 0 8px 8px 0; margin-bottom: 20px;">
              <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; margin-bottom: 12px;">
                <div style="font-size: 9.5pt; font-weight: bold; color: #059669;">🤖 {htmllib.escape(m_name)} <span style="font-size: 8pt; font-family: Consolas, monospace; background: #ecfdf5; color: #059669; border: 1px solid #a7f3d0; padding: 1px 5px; border-radius: 4px; margin-left: 6px;">{m_th} Thinking</span></div>
                <div style="font-size: 8pt; color: #94a3b8; font-family: Consolas, monospace;">{ts}</div>
              </div>
              {rounds_html}
              <div style="font-size: 9.5pt; color: #1e293b;">
                {m_body}
              </div>
              {cmp_html}
            </div>
            """)

    full_html = f"""<!DOCTYPE html>
<html lang="hu">
<head>
<meta charset="utf-8">
<title>{htmllib.escape(title)}</title>
<style>
  @page {{ margin: 16mm 14mm; size: A4; }}
  body {{ font-family: 'Segoe UI', -apple-system, Arial, sans-serif; font-size: 9.5pt; line-height: 1.5; color: #1e293b; background: #ffffff; margin: 0; padding: 0; }}
</style>
</head>
<body>
{"".join(body_parts)}
</body>
</html>"""

    with open(html_file, "w", encoding="utf-8") as f:
        f.write(full_html)

    _convert_html_to_pdf(html_file, pdf_file)
    try:
        os.remove(html_file)
    except Exception:
        pass

    return pdf_file


def export_blueprint_to_pdf(title: str, blueprint_text: str, session_id: str = "") -> str:
    """Exportálja a Swarm Final Blueprintet prémium minőségű natív PDF dokumentumba."""
    import html as htmllib

    safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:45].strip() or "blueprint_export"
    export_dir = os.path.join(CONFIG_DIR, "Exports")
    os.makedirs(export_dir, exist_ok=True)
    ts_str = datetime.now().strftime('%Y%m%d_%H%M%S')
    html_file = os.path.join(export_dir, f"{safe_title}_{ts_str}.html")
    pdf_file = os.path.join(export_dir, f"{safe_title}_{ts_str}.pdf")

    bp_html = _markdown_to_simple_html(blueprint_text)
    full_html = f"""<!DOCTYPE html>
<html lang="hu">
<head>
<meta charset="utf-8">
<title>{htmllib.escape(title)}</title>
<style>
  @page {{ margin: 16mm 14mm; size: A4; }}
  body {{ font-family: 'Segoe UI', -apple-system, Arial, sans-serif; font-size: 9.5pt; line-height: 1.5; color: #1e293b; background: #ffffff; margin: 0; padding: 0; }}
</style>
</head>
<body>
  <div style="border-bottom: 2px solid #f59e0b; padding-bottom: 8px; margin-bottom: 18px;">
    <div style="font-size: 8pt; font-weight: bold; color: #d97706; text-transform: uppercase; letter-spacing: 0.05em;">VertexStudio PharmaSwarm • Master Blueprint</div>
    <div style="font-size: 15pt; font-weight: bold; color: #0f172a; margin-top: 4px;">{htmllib.escape(title)}</div>
    <div style="font-size: 8pt; color: #64748b; font-family: Consolas, monospace; margin-top: 4px;">Generálva: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {f'| Session: {session_id}' if session_id else ''}</div>
  </div>
  <div style="font-size: 9.5pt; color: #1e293b;">
    {bp_html}
  </div>
</body>
</html>"""

    with open(html_file, "w", encoding="utf-8") as f:
        f.write(full_html)

    _convert_html_to_pdf(html_file, pdf_file)
    try:
        os.remove(html_file)
    except Exception:
        pass

    return pdf_file


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
_DOC_EXTRACTOR_EXTS = {".docx", ".doc", ".xlsx", ".xls", ".pdf", ".gdoc", ".gsheet", ".gslides"}
_MAX_GROUNDING_FILE_BYTES = 2_500_000
_MAX_GROUNDING_CHARS = 1_500_000


def _estimate_file_content_tokens(fp: str) -> Dict[str, Any]:
    """Kiszámítja egy csatolt fájl valós kinyerhető szöveg- és tokenszámát (képeknél 258 token)."""
    clean_fp = os.path.normpath(str(fp or "").strip())
    exists = bool(clean_fp) and os.path.exists(clean_fp) and os.path.isfile(clean_fp)
    sz = os.path.getsize(clean_fp) if exists else 0
    ext = os.path.splitext(clean_fp)[1].lower()
    is_img = ext in _IMAGE_EXTS

    if is_img:
        return {
            "path": clean_fp,
            "name": os.path.basename(clean_fp),
            "exists": exists,
            "size_kb": round(sz / 1024, 1),
            "chars": 0,
            "approx_tokens": 258 if exists else 0,
            "is_image": True,
            "skipped_too_large": False,
        }

    char_len = 0
    skipped_too_large = False
    if exists:
        if sz > _MAX_GROUNDING_FILE_BYTES:
            skipped_too_large = True
        elif ext == ".pdf":
            tok_pdf = _estimate_attachment_tokens(local_path=clean_fp, mime_type="application/pdf", size_bytes=sz, filename=os.path.basename(clean_fp))
            return {
                "path": clean_fp,
                "name": os.path.basename(clean_fp),
                "exists": exists,
                "size_kb": round(sz / 1024, 1),
                "chars": round(tok_pdf * 3.8),
                "approx_tokens": tok_pdf,
                "is_image": False,
                "skipped_too_large": False,
            }
        elif ext in _DOC_EXTRACTOR_EXTS:
            try:
                import DocumentExtractor as doc_ext
                extracted = doc_ext.extract_document_text(clean_fp, max_chars=_MAX_GROUNDING_CHARS)
                char_len = len(extracted or "")
            except Exception:
                char_len = min(sz, _MAX_GROUNDING_CHARS)
        else:
            try:
                with open(clean_fp, "r", encoding="utf-8", errors="replace") as ff:
                    char_len = len(ff.read(_MAX_GROUNDING_CHARS))
            except Exception:
                char_len = min(sz, _MAX_GROUNDING_CHARS)

    return {
        "path": clean_fp,
        "name": os.path.basename(clean_fp),
        "exists": exists,
        "size_kb": round(sz / 1024, 1),
        "chars": char_len,
        "approx_tokens": _approx_tokens(char_len),
        "is_image": False,
        "skipped_too_large": skipped_too_large,
    }


def get_session_context_breakdown(session_id: str, model: Optional[str] = None) -> Dict[str, Any]:
    """Kiszámítja a chat következő körében ténylegesen elküldendő kontextus pontos token-lebontását."""
    import VertexAiMcpBridge as bridge
    import VertexSessionCache as vsc

    sess = get_session(session_id)
    msgs = sess.get("messages", [])
    use_model = (model or sess.get("current_model") or "gemini-4-neon").lower()
    ctx_limit = 1_000_000 if ("3.1-pro" in use_model or "neon" in use_model) else 2_000_000

    excl_files = {os.path.normpath(str(x).strip()).lower() for x in sess.get("excluded_context_files", []) if x}
    excl_skills = {str(x).strip().lower() for x in sess.get("excluded_skills", []) if x}

    base_sys_chars = len(getattr(bridge, "ENTERPRISE_INVARIANTS_BASE", "") or "")
    custom_sys = (sess.get("custom_system_prompt") or "").strip()
    custom_sys_chars = (len(custom_sys) + len("\n\nSZEREPKÖRI / EGYEDI IRÁNYELV:\n")) if custom_sys else 0
    sys_chars = base_sys_chars + custom_sys_chars
    base_sys_tokens = _approx_tokens(base_sys_chars)
    sys_tokens = _approx_tokens(sys_chars)
    custom_sys_tokens = max(0, sys_tokens - base_sys_tokens)

    msg_items = []
    all_text_parts = []
    explicit_attachments = []
    msg_chars_total = 0
    file_turn_occurrences: Dict[str, List[Dict[str, Any]]] = {}

    for idx, m in enumerate(msgs):
        txt = _get_effective_message_text(m)
        all_text_parts.append(txt)
        mc = len(txt)
        msg_chars_total += mc
        for att in (m.get("attachments") or []):
            if att and str(att).strip():
                norm_att = os.path.normpath(str(att).strip())
                explicit_attachments.append((norm_att, f"Message #{idx+1} attachment", idx + 1, m.get("id", "")))
                fn_k = os.path.basename(norm_att).lower()
                file_turn_occurrences.setdefault(fn_k, []).append({
                    "path": norm_att,
                    "name": os.path.basename(norm_att),
                    "turn": idx + 1,
                    "msg_id": m.get("id", ""),
                    "is_drive": False
                })
        for da in (m.get("drive_attachments") or []):
            da_id = str(da.get("id") or "").strip()
            da_name = str(da.get("name") or f"Drive_{da_id}").strip()
            da_k = da_name.lower() if da_name else da_id.lower()
            file_turn_occurrences.setdefault(da_k, []).append({
                "path": f"gdrive://{da_id}",
                "name": da_name,
                "turn": idx + 1,
                "msg_id": m.get("id", ""),
                "is_drive": True,
                "drive_id": da_id,
                "chunk_idx": da.get("chunk_idx")
            })
        msg_items.append({
            "id": m.get("id", ""),
            "turn": idx + 1,
            "role": m.get("role", "user"),
            "model": m.get("model", ""),
            "timestamp": m.get("timestamp", ""),
            "chars": mc,
            "approx_tokens": _approx_tokens(mc),
            "preview": (txt[:140] + "...") if len(txt) > 140 else txt,
            "attachments": m.get("attachments") or [],
            "is_compacted_message": bool(m.get("is_compacted_message"))
        })

    combined_text = "\n\n".join(all_text_parts)
    # Üzenet-szöveg (+ thinking) tokenszám csatolmányok nélkül (a fájlok külön files_tokens-ban szerepelnek)
    msg_tokens = 0
    for m in msgs:
        if m.get("role") == "user" and m.get("excluded_artifacts"):
            msg_tokens += _approx_tokens(len(_get_effective_message_text(m)))
            continue
        msg_tokens += (
            (m.get("tokens", {}).get("candidate", 0) if m.get("role") == "model" else 0)
            or int(m.get("approx_tokens") or 0)
            or _approx_tokens(len(_get_effective_message_text(m)))
        )
    auto_inject = bool(sess.get("auto_inject", False))

    file_candidates: Dict[str, Dict[str, Any]] = {}
    for att_item in explicit_attachments:
        fp, src = att_item[0], att_item[1]
        turn_num = att_item[2] if len(att_item) > 2 else None
        m_id = att_item[3] if len(att_item) > 3 else ""
        k = fp.lower()
        if k not in file_candidates:
            file_candidates[k] = {"path": fp, "source": src, "turn": turn_num, "msg_id": m_id}

    combined_lower = combined_text.lower()
    is_erp = any(kw in combined_lower for kw in ["dataverse", "vállalatirányítás", "vallalatiranyitas", "mc_", "számla", "szamla", "ajánlat", "timesheet", "munkaidő", "erp", "pa.yaml", "power apps"])
    if auto_inject and is_erp:
        for mf in ["dataverse_19_tables_manifest.json", "dataverse_optionsets_registry.json"]:
            mp = os.path.normpath(os.path.join(CONFIG_DIR, mf))
            if os.path.exists(mp) and mp.lower() not in file_candidates:
                file_candidates[mp.lower()] = {"path": mp, "source": "ERP Schema Auto-Inject", "turn": None, "msg_id": ""}

    if auto_inject:
        for ap in bridge.auto_detect_file_paths(combined_text):
            nap = os.path.normpath(ap)
            if nap.lower() not in file_candidates:
                file_candidates[nap.lower()] = {"path": nap, "source": "Auto-detected from history", "turn": None, "msg_id": ""}

    file_items = []
    files_tokens = 0
    for k, info in file_candidates.items():
        fp = info["path"]
        est = _estimate_file_content_tokens(fp)
        exists = est["exists"]
        char_len = est["chars"]
        tok = est["approx_tokens"]
        is_excl = k in excl_files
        if not is_excl:
            files_tokens += tok

        fn = os.path.basename(fp)
        fn_k = fn.lower()
        occs = file_turn_occurrences.get(fn_k, [])
        is_dup = len(occs) > 1
        latest_turn = max((o["turn"] for o in occs), default=info.get("turn") or 1)
        item_turn = info.get("turn") or latest_turn
        is_latest = (item_turn >= latest_turn)

        file_items.append({
            "path": fp,
            "name": fn,
            "source": info["source"],
            "exists": exists,
            "size_kb": est["size_kb"],
            "chars": char_len,
            "approx_tokens": tok,
            "skipped_too_large": est["skipped_too_large"],
            "excluded": is_excl,
            "turn": item_turn,
            "msg_id": info.get("msg_id", ""),
            "is_duplicate": is_dup,
            "is_latest": is_latest,
            "duplicate_count": len(occs),
            "latest_turn": latest_turn,
            "all_turns": [o["turn"] for o in occs]
        })

    # AI Studio Drive / inline csatolmányok felvétele a fájl-lebontásba
    excl_drive_atts = set(str(x).strip() for x in sess.get("excluded_drive_attachments", []))
    for idx, m in enumerate(msgs):
        for da in (m.get("drive_attachments") or []):
            sz_b = int(da.get("size_bytes") or 0)
            tok_est = _reconcile_drive_attachment_tokens(da)
            d_id = str(da.get("id", "")).strip()
            c_idx = da.get("chunk_idx")
            is_excl = (d_id in excl_drive_atts) or (c_idx is not None and str(c_idx) in excl_drive_atts)
            if not is_excl:
                files_tokens += tok_est

            da_name = da.get("name") or f"Drive_{d_id}"
            da_k = da_name.lower() if da_name else d_id.lower()
            occs = file_turn_occurrences.get(da_k, [])
            is_dup = len(occs) > 1
            latest_turn = max((o["turn"] for o in occs), default=idx + 1)
            is_latest = ((idx + 1) >= latest_turn)

            file_items.append({
                "path": f"gdrive://{da.get('id', '')}",
                "name": da_name,
                "source": f"AI Studio attachment (Msg #{idx+1})",
                "exists": True,
                "size_kb": da.get("size_kb") or round(sz_b / 1024, 1),
                "chars": sz_b,
                "approx_tokens": tok_est,
                "excluded": is_excl,
                "is_drive_att": True,
                "drive_id": da.get("id", ""),
                "mime_type": da.get("mime_type", ""),
                "message_id": m.get("id", ""),
                "chunk_idx": c_idx,
                "turn": idx + 1,
                "is_duplicate": is_dup,
                "is_latest": is_latest,
                "duplicate_count": len(occs),
                "latest_turn": latest_turn,
                "all_turns": [o["turn"] for o in occs]
            })

    detected_skills = vsc.detect_specialized_skills(combined_text + " " + " ".join(v["path"] for v in file_items if not v["excluded"])) if auto_inject else []
    skill_items = []
    skills_tokens = 0
    for sk in detected_skills:
        sc = len(sk.get("content") or "")
        st = _approx_tokens(sc)
        is_excl = sk.get("id", "").lower() in excl_skills
        if not is_excl:
            skills_tokens += st
        skill_items.append({
            "id": sk.get("id"),
            "name": sk.get("name"),
            "category": sk.get("category"),
            "chars": sc,
            "approx_tokens": st,
            "excluded": is_excl
        })

    k_str = (vsc.load_session_knowledge(session_id) if os.path.exists(os.path.join(vsc.SESSION_KNOWLEDGE_DIR, session_id)) else "") if auto_inject else ""
    k_chars = len(k_str or "")
    k_tokens = _approx_tokens(k_chars)

    ai_st = sess.get("aistudio_stats")
    if ai_st:
        sys_tokens = int(ai_st.get("system_tokens") or sys_tokens)
        files_tokens = int(ai_st.get("user_att_tok") or files_tokens)
        msg_tokens = int(ai_st.get("user_text_tok") or 0) + int(ai_st.get("output_tokens") or 0)
        total_tokens = sys_tokens + files_tokens + msg_tokens
    else:
        total_tokens = sys_tokens + msg_tokens + files_tokens + skills_tokens + k_tokens

    usage_pct = round(min(100.0, (total_tokens / ctx_limit) * 100), 2)

    # Cache & Duplikátum Statisztika
    total_cached = sum(m.get("tokens", {}).get("cached", 0) for m in msgs)
    total_prompt = sum(m.get("tokens", {}).get("prompt", 0) for m in msgs)

    import VertexBillingTracker as tracker
    m_clean = tracker.normalize_model_name(use_model)
    rates = tracker.PRICING_PER_MILLION.get(m_clean, tracker.DEFAULT_PRICING)
    prompt_rate = rates.get("prompt", Decimal("0.50"))
    cached_rate = rates.get("cached", prompt_rate * Decimal("0.25"))
    rate_diff = max(Decimal("0"), prompt_rate - cached_rate)
    est_savings_usd = float((Decimal(total_cached) / tracker.ONE_MILLION) * rate_diff)

    prefix_cacheable_tokens = sys_tokens + files_tokens
    cache_stats = {
        "total_cached_tokens": total_cached,
        "total_prompt_tokens": total_prompt,
        "cache_hit_rate_pct": round((total_cached / max(1, total_prompt)) * 100, 1) if total_prompt > 0 else 0.0,
        "estimated_savings_usd": round(est_savings_usd, 6),
        "prefix_cacheable_tokens": prefix_cacheable_tokens,
        "meets_explicit_threshold_4k": prefix_cacheable_tokens >= 4096,
        "meets_explicit_threshold_32k": prefix_cacheable_tokens >= 32768
    }

    duplicate_names = [k for k, occs in file_turn_occurrences.items() if len(occs) > 1]
    duplicate_stats = {
        "has_duplicates": len(duplicate_names) > 0,
        "duplicate_files_count": len(duplicate_names),
        "redundant_count": sum(len(occs) - 1 for occs in file_turn_occurrences.values() if len(occs) > 1),
        "details": [
            {
                "name": occs[0]["name"],
                "count": len(occs),
                "latest_turn": max(o["turn"] for o in occs),
                "turns": [o["turn"] for o in occs]
            }
            for k, occs in file_turn_occurrences.items() if len(occs) > 1
        ]
    }

    return {
        "session_id": session_id,
        "auto_inject": auto_inject,
        "model": use_model,
        "context_window_limit": ctx_limit,
        "total_tokens_est": total_tokens,
        "usage_percent": usage_pct,
        "remaining_tokens_est": max(0, ctx_limit - total_tokens),
        "cache_stats": cache_stats,
        "duplicate_stats": duplicate_stats,
        "categories": {
            "system": {
                "tokens": sys_tokens,
                "base_tokens": base_sys_tokens,
                "custom_tokens": custom_sys_tokens,
                "chars": sys_chars,
                "has_custom": bool(custom_sys)
            },
            "messages": {"tokens": msg_tokens, "chars": msg_chars_total, "count": len(msg_items)},
            "files": {"tokens": files_tokens, "count": len([f for f in file_items if not f["excluded"]])},
            "skills": {"tokens": skills_tokens, "count": len([s for s in skill_items if not s["excluded"]])},
            "knowledge": {"tokens": k_tokens, "chars": k_chars}
        },
        "messages_breakdown": msg_items,
        "files_breakdown": file_items,
        "skills_breakdown": skill_items,
        "ai_studio_meta": {
            "is_ai_studio": bool(sess.get("imported_from") or sess.get("imported_gdrive_id") or sess.get("ai_studio_system_prompt")),
            "imported_gdrive_id": sess.get("imported_gdrive_id", ""),
            "imported_from": sess.get("imported_from", ""),
            "ai_studio_system_prompt": sess.get("ai_studio_system_prompt", ""),
            "ai_studio_sys_active": bool(sess.get("ai_studio_system_prompt") and (sess.get("custom_system_prompt") or "").strip() == (sess.get("ai_studio_system_prompt") or "").strip()),
            "input_tokens": ai_st.get("input_tokens") if ai_st else None,
            "output_tokens": ai_st.get("output_tokens") if ai_st else None,
            "total_tokens": ai_st.get("total_tokens") if ai_st else None,
            "system_tokens": ai_st.get("system_tokens") if ai_st else None,
            "drive_attachment_tokens": ai_st.get("user_att_tok") if ai_st else None,
            "user_text_tokens": ai_st.get("user_text_tok") if ai_st else None,
            "model_thought_tokens": ai_st.get("model_thought_tok") if ai_st else None,
            "model_answer_tokens": ai_st.get("model_ans_tok") if ai_st else None
        },
        "is_compacted": bool(sess.get("is_compacted")),
        "has_precompact_backup": bool(_find_latest_precompact_backup(session_id))
    }


def _find_latest_precompact_backup(session_id: str) -> Optional[str]:
    """Returns the newest session-level PreCompact backup path for session_id, if any."""
    import glob
    backup_dir = os.path.join(CONFIG_DIR, "Backups", "PreCompact")
    if not os.path.isdir(backup_dir):
        return None
    pattern = os.path.join(backup_dir, f"precompact_{session_id}_*.json")
    matches = [p for p in glob.glob(pattern) if not os.path.basename(p).startswith("precompact_msg_")]
    if not matches:
        return None
    matches.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return matches[0]


def _extract_preserved_artifacts(text: str) -> tuple[str, List[str]]:
    """
    Extracts fenced code blocks / deployable artifacts (>= 3 lines or >= 80 chars)
    and replaces them with [[ARTIFACT_BLOCK_i]] placeholders so compression preserves them verbatim.
    """
    if not text or "```" not in text:
        return text, []

    artifacts: List[str] = []
    pattern = re.compile(r"```[^\n]*\n[\s\S]*?\n```", re.MULTILINE)

    def _repl(match: re.Match) -> str:
        block = match.group(0)
        if block.count("\n") >= 3 or len(block) >= 80:
            idx = len(artifacts)
            artifacts.append(block)
            first_line = block.split("\n", 1)[0].strip()
            return f"[[ARTIFACT_BLOCK_{idx}]] ({first_line}, {block.count(chr(10)) + 1} lines)"
        return block

    masked = pattern.sub(_repl, text)
    return masked, artifacts


def _restore_preserved_artifacts(summary_text: str, artifacts: List[str]) -> str:
    """Restores [[ARTIFACT_BLOCK_i]] placeholders in summary_text, appending any omitted blocks."""
    if not artifacts:
        return summary_text
    result = summary_text
    missing: List[str] = []
    for idx, block in enumerate(artifacts):
        placeholder_re = re.compile(rf"\[\[ARTIFACT_BLOCK_{idx}\]\](\s*\([^\)]*\))?")
        if placeholder_re.search(result):
            result = placeholder_re.sub(lambda _m, b=block: b, result)
        else:
            missing.append(block)
    if missing:
        result = result.rstrip() + "\n\n### Preserved Artifacts & Code Blocks\n\n" + "\n\n".join(missing)
    return result


def compact_session_with_gemini(
    session_id: str,
    model: Optional[str] = None,
    preserve_last_n: int = 2,
    compact_mode: str = "keep_last",
    compact_first_n: Optional[int] = None,
    preserve_attachments: bool = True,
    dedup_attachments: bool = True,
    preserve_user_messages: bool = True,
    preserve_artifacts: bool = True
) -> Dict[str, Any]:
    """
    Gemini-alapú intelligens kontextus tömörítés (/compact).
    1. Biztonsági mentést készít az eredeti csevegésről a Config/Backups/PreCompact alá.
    2. A célzott üzeneteket egy strukturált <CONTEXT_SUMMARY> formátumú összefoglalóvá tömöríti a Geminivel.
    3. Támogatja az utolsó N megtartását (preserve_last_n) VAGY az első N tömörítését (compact_first_n).
    4. preserve_user_messages=True esetén a felhasználói üzenetek (és csatolmányaik) érintetlenül megmaradnak.
    5. preserve_attachments=True esetén a tömörített üzenetek csatolt fájljait átmenti a generált összefoglalóhoz.
    6. preserve_artifacts=True esetén a kódblokkok / artifactok szó szerint megmaradnak.
    7. Frissíti a session token statisztikáit és atomikusan menti az új állapotot.
    """
    import VertexAiMcpBridge as bridge

    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Nem található session: {session_id}"}

    msgs = sess.get("messages", [])
    if len(msgs) < 3:
        return {
            "success": False,
            "error": f"A csevegés túl rövid a tömörítéshez ({len(msgs)} üzenet; legalább 3 szükséges)."
        }

    # 1. Automatikus biztonsági mentés
    backup_dir = os.path.join(CONFIG_DIR, "Backups", "PreCompact")
    os.makedirs(backup_dir, exist_ok=True)
    ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"precompact_{session_id}_{ts_str}.json")
    try:
        with open(backup_path, "w", encoding="utf-8") as bf:
            json.dump(sess, bf, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[VertexWebConsole] Figyelmeztetés: Nem sikerült a pre-compact mentés: {e}")

    pre_tokens = sess.get("aggregated_stats", {}).get("total_tokens", 0)
    if not pre_tokens:
        pre_tokens = sum(m.get("tokens", {}).get("total", 0) or m.get("aistudio_token_count", 0) for m in msgs)

    # 2. Üzenetek szétválasztása az opciók szerint
    if compact_mode == "first_n" and compact_first_n is not None and int(compact_first_n) > 0:
        first_n = max(1, min(len(msgs) - 1, int(compact_first_n)))
        to_compact = msgs[:first_n]
        to_preserve = msgs[first_n:]
    else:
        preserve_n = max(1, int(preserve_last_n))
        if len(msgs) > preserve_n:
            to_compact = msgs[:-preserve_n]
            to_preserve = msgs[-preserve_n:]
        else:
            to_compact = msgs[:-1]
            to_preserve = msgs[-1:]

    preserved_user_msgs = [m for m in to_compact if m.get("role") == "user"] if preserve_user_messages else []
    att_source_msgs = [m for m in to_compact if m.get("role") != "user"] if preserve_user_messages else to_compact

    # 3. Csatolt fájlok összegyűjtése a megőrzéshez (ha preserve_attachments aktív)
    compacted_local_atts: List[str] = []
    compacted_drive_atts: List[Dict[str, Any]] = []
    if preserve_attachments:
        for m in att_source_msgs:
            for a in (m.get("attachments") or []):
                if a and str(a).strip():
                    compacted_local_atts.append(os.path.normpath(str(a).strip()))
            for da in (m.get("drive_attachments") or []):
                if da:
                    compacted_drive_atts.append(da)

        if dedup_attachments:
            seen_local: Dict[str, str] = {}
            for a in compacted_local_atts:
                seen_local[os.path.basename(a).lower()] = a
            compacted_local_atts = list(seen_local.values())

            seen_drive: Dict[str, Dict[str, Any]] = {}
            for da in compacted_drive_atts:
                k = str(da.get("id") or da.get("name") or "").lower()
                seen_drive[k] = da
            compacted_drive_atts = list(seen_drive.values())

        existing_preserved_msgs = preserved_user_msgs + to_preserve
        preserved_local_basenames = {
            os.path.basename(str(a)).lower()
            for m in existing_preserved_msgs
            for a in (m.get("attachments") or [])
        }
        compacted_local_atts = [
            a for a in compacted_local_atts
            if os.path.basename(a).lower() not in preserved_local_basenames
        ]

        preserved_drive_keys = {
            str(da.get("id") or da.get("name") or "").lower()
            for m in existing_preserved_msgs
            for da in (m.get("drive_attachments") or [])
        }
        compacted_drive_atts = [
            da for da in compacted_drive_atts
            if str(da.get("id") or da.get("name") or "").lower() not in preserved_drive_keys
        ]

    # 4. Előzmények szöveges transzkriptje (+ artifact megőrzés)
    transcript_blocks = []
    all_preserved_artifacts: List[str] = []
    for m in to_compact:
        r = "Felhasználó" if m.get("role") == "user" else f"AI ({m.get('model', 'gemini')})"
        t = (m.get("text") or m.get("answer_text", "")).strip()
        if preserve_artifacts and m.get("role") != "user" and "```" in t:
            t_masked, arts = _extract_preserved_artifacts(t)
            if arts:
                base_idx = len(all_preserved_artifacts)
                for local_i in range(len(arts)):
                    t_masked = t_masked.replace(f"[[ARTIFACT_BLOCK_{local_i}]]", f"[[ARTIFACT_BLOCK_{base_idx + local_i}]]")
                all_preserved_artifacts.extend(arts)
                t = t_masked
        atts = [os.path.basename(str(a)) for a in (m.get("attachments") or []) if a]
        d_atts = [a.get("name") for a in (m.get("drive_attachments") or []) if a.get("name")]
        att_str = f" [Csatolt fájlok: {', '.join(atts + d_atts)}]" if (atts or d_atts) else ""
        transcript_blocks.append(f"[{r}]{att_str}:\n{t}")

    raw_transcript = "\n\n---\n\n".join(transcript_blocks)

    # 5. Tömörítő Prompt
    artifact_note = (
        "\nFONTOS: A szövegben található [[ARTIFACT_BLOCK_i]] jelöléseket pontosan tartsd meg a megfelelő helyen, ne írd át őket!\n"
        if all_preserved_artifacts else ""
    )
    compact_prompt = (
        "Készíts egy rendkívül tömör, de szakmailag precíz, strukturált összefoglalót az alábbi csevegési előzményről.\n"
        "Cél a kontextus drasztikus mértékű optimalizálása és redukálása (token tömörítés), miközben minden kritikus döntés, séma, fájlnév és szabály megmarad.\n"
        f"{artifact_note}\n"
        "A kimenetet PONTOSAN az alábbi Markdown struktúrában add meg:\n"
        "# <CONTEXT_SUMMARY>\n"
        "## 1. Célkitűzések és Felhasználói Kérések (Objectives & Scope)\n"
        "- Röviden, bullet pontokban.\n\n"
        "## 2. Megvalósított Döntések és Kész Elemek (Decisions & Milestones)\n"
        "- Konkrét fájlnevekkel, módosításokkal, sémákkal és megoldásokkal.\n\n"
        "## 3. Aktuális Állapot és Folyamatban Lévő Teendők (Current State & Next Steps)\n"
        "- Mi a legfrissebb állapot, mik a közvetlen következő lépések.\n\n"
        "## 4. Szabályok és Korlátok (Constraints & Rules)\n"
        "- Fontos megkötések, kódolási elvek, biztonsági és üzleti szabályok.\n"
        "</CONTEXT_SUMMARY>\n\n"
        "Kifejezetten tilos udvariassági szövegeket, felesleges fecsegést, sikertelen kísérleteket vagy nyers nagyméretű fájltartalmakat bemásolni!"
    )

    use_model = model or "gemini-3.8-flash"
    args = {
        "prompt": compact_prompt,
        "model": use_model,
        "thinking_level": "LOW",
        "context": raw_transcript,
        "temperature": 0.2,
        "conversation_id": session_id or "isolated_console_session",
        "session_id": session_id,
        "google_search": False
    }

    try:
        raw_res = bridge.tool_gemini_generate(args)
        parsed = json.loads(raw_res)
        summary_text = parsed.get("answer_text", "").strip()
        usage = parsed.get("usage") or parsed.get("tokens") or {}
        call_total_tokens = usage.get("total_tokens") or usage.get("total", 0) or 0
    except Exception as e:
        return {
            "success": False,
            "error": f"Nem sikerült a Gemini hívás a tömörítéshez: {e}"
        }

    if not summary_text:
        return {
            "success": False,
            "error": "A modell üres választ adott a tömörítésre."
        }

    if preserve_artifacts and all_preserved_artifacts:
        summary_text = _restore_preserved_artifacts(summary_text, all_preserved_artifacts)

    # Ha megőriztünk csatolmányokat, fűzzünk hozzá tájékoztató jelzést
    all_preserved_names = [os.path.basename(a) for a in compacted_local_atts] + [da.get("name") or "Drive fájl" for da in compacted_drive_atts]
    if all_preserved_names:
        summary_text += f"\n\n> [!NOTE]\n> **Megőrzött és aktív csatolmányok ({len(all_preserved_names)} db):**\n> " + ", ".join(f"`{n}`" for n in all_preserved_names)

    # A tömörített üzenet saját tényleges mérete (NEM a hívás teljes prompt+output tokenje!)
    post_summary_tokens = _approx_tokens(len(summary_text))

    # 6. Összefoglaló üzenet összeállítása
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    summary_msg: Dict[str, Any] = {
        "id": f"msg_compact_{uuid.uuid4().hex[:8]}",
        "role": "model",
        "model": use_model,
        "thinking_level": "LOW",
        "timestamp": now_str,
        "thought_text": "Compressed context summary generated with Gemini.",
        "text": summary_text,
        "answer_text": summary_text,
        "is_compact_summary": True,
        "attachments": compacted_local_atts,
        "drive_attachments": compacted_drive_atts,
        "approx_tokens": post_summary_tokens,
        "tokens": {
            "prompt": 0,
            "candidate": post_summary_tokens,
            "thoughts": 0,
            "cached": 0,
            "total": post_summary_tokens
        },
        "cost_usd": 0.0,
        "compact_meta": {
            "compacted_turns": len(to_compact),
            "preserved_turns": len(to_preserve),
            "preserved_user_turns": len(preserved_user_msgs),
            "preserved_artifacts_count": len(all_preserved_artifacts),
            "pre_tokens": pre_tokens,
            "post_summary_tokens": post_summary_tokens,
            "compression_call_tokens": call_total_tokens,
            "compact_mode": compact_mode,
            "compact_first_n": compact_first_n,
            "preserved_attachments_count": len(all_preserved_names),
            "backup_file": backup_path
        }
    }

    # 7. Session frissítése és mentése
    if preserved_user_msgs:
        sess["messages"] = preserved_user_msgs + [summary_msg] + to_preserve
    else:
        sess["messages"] = [summary_msg] + to_preserve
    sess["updated_at"] = now_str
    sess["is_compacted"] = True
    sess["last_interaction_id"] = None
    sess["_cached_context_tokens"] = None
    if sess.get("aistudio_stats") and not sess.get("pre_compact_aistudio_stats"):
        sess["pre_compact_aistudio_stats"] = sess.pop("aistudio_stats")

    post_tokens = sum((m.get("tokens", {}).get("total", 0) or m.get("approx_tokens", 0)) for m in sess["messages"])
    sess.setdefault("aggregated_stats", {})["total_tokens"] = post_tokens
    sess["aggregated_stats"]["context_tokens"] = post_tokens

    _save_session_atomic(session_id, sess)

    saved_tokens = max(0, pre_tokens - post_tokens)
    red_pct = round((saved_tokens / pre_tokens * 100), 1) if pre_tokens > 0 else 0.0

    return {
        "success": True,
        "session_id": session_id,
        "pre_tokens": pre_tokens,
        "post_tokens": post_tokens,
        "saved_tokens": saved_tokens,
        "reduction_pct": red_pct,
        "compacted_turns": len(to_compact),
        "preserved_turns": len(to_preserve),
        "preserved_user_turns": len(preserved_user_msgs),
        "preserved_artifacts": len(all_preserved_artifacts),
        "compact_mode": compact_mode,
        "preserved_attachments": all_preserved_names,
        "backup_path": backup_path,
        "session": get_session(session_id)
    }


def restore_session_precompact(session_id: str) -> Dict[str, Any]:
    """Restores a compacted session from its latest PreCompact backup file."""
    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Session not found: {session_id}"}

    backup_path = None
    for m in sess.get("messages", []):
        if m.get("is_compact_summary") and isinstance(m.get("compact_meta"), dict):
            cand = m["compact_meta"].get("backup_file")
            if cand and os.path.exists(cand):
                backup_path = cand
                break

    if not backup_path:
        backup_path = _find_latest_precompact_backup(session_id)

    if not backup_path or not os.path.exists(backup_path):
        return {"success": False, "error": "No PreCompact backup found for this session."}

    try:
        with open(backup_path, "r", encoding="utf-8") as bf:
            restored_sess = json.load(bf)
    except Exception as e:
        return {"success": False, "error": f"Failed to read PreCompact backup: {e}"}

    restored_sess["id"] = session_id
    restored_sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    restored_sess["_cached_context_tokens"] = None
    restored_sess.pop("is_compacted", None)

    _save_session_atomic(session_id, restored_sess)
    fresh_sess = get_session(session_id)
    restored_tokens = fresh_sess.get("aggregated_stats", {}).get("total_tokens", 0)
    return {
        "success": True,
        "session_id": session_id,
        "backup_path": backup_path,
        "restored_tokens": restored_tokens,
        "session": fresh_sess
    }


def compact_single_message_with_gemini(
    session_id: str,
    message_id: str,
    model: Optional[str] = None,
    preserve_attachments: bool = True,
    preserve_artifacts: bool = True
) -> Dict[str, Any]:
    """
    Compresses a single message within a session using a selected Gemini model,
    optionally preserving attachments and AI-generated artifacts/code blocks while backing up the original session.
    """
    import VertexAiMcpBridge as bridge

    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Session not found: {session_id}"}

    msgs = sess.get("messages", [])
    target_idx = next((i for i, m in enumerate(msgs) if m.get("id") == message_id), -1)
    if target_idx < 0:
        return {"success": False, "error": f"Message not found: {message_id}"}

    target_msg = msgs[target_idx]
    is_user = target_msg.get("role") == "user"
    raw_text = (target_msg.get("text") or "" if is_user else (target_msg.get("answer_text") or target_msg.get("text") or "")).strip()
    if len(raw_text) < 120:
        return {"success": False, "error": "Message is already too short to compress."}

    backup_dir = os.path.join(CONFIG_DIR, "Backups", "PreCompact")
    os.makedirs(backup_dir, exist_ok=True)
    ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"precompact_msg_{session_id}_{message_id}_{ts_str}.json")
    try:
        with open(backup_path, "w", encoding="utf-8") as bf:
            json.dump(sess, bf, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[VertexWebConsole] Warning: Failed to write single-message pre-compact backup: {e}")

    pre_tokens = (
        target_msg.get("tokens", {}).get("total", 0)
        or target_msg.get("aistudio_token_count", 0)
        or target_msg.get("approx_tokens", 0)
        or _approx_tokens(len(raw_text))
    )

    masked_text, preserved_artifacts = _extract_preserved_artifacts(raw_text) if preserve_artifacts else (raw_text, [])
    artifact_instruction = (
        "\nIMPORTANT: Preserve all [[ARTIFACT_BLOCK_i]] placeholders verbatim in their appropriate positions.\n"
        if preserved_artifacts else ""
    )

    compact_prompt = (
        "Compress the following single chat message into a dense, accurate, structured summary.\n"
        "Preserve all concrete file paths, symbol names, schemas, decisions, numbers, commands, and constraints.\n"
        "Remove filler, repetition, and verbose prose. Use concise Markdown bullets or headings.\n"
        f"{artifact_instruction}"
        "Do NOT invent any information not present in the original message."
    )

    use_model = model or "gemini-3.8-flash"
    args = {
        "prompt": compact_prompt,
        "model": use_model,
        "thinking_level": "LOW",
        "context": masked_text,
        "temperature": 0.2,
        "conversation_id": session_id or "isolated_console_session",
        "session_id": session_id,
        "google_search": False
    }

    try:
        raw_res = bridge.tool_gemini_generate(args)
        parsed = json.loads(raw_res)
        summary_text = parsed.get("answer_text", "").strip()
    except Exception as e:
        return {"success": False, "error": f"Gemini call failed during compression: {e}"}

    if not summary_text:
        return {"success": False, "error": "Model returned an empty summary."}

    if preserve_artifacts and preserved_artifacts:
        summary_text = _restore_preserved_artifacts(summary_text, preserved_artifacts)

    post_tokens = _approx_tokens(len(summary_text))
    if "pre_compact_text" not in target_msg:
        target_msg["pre_compact_text"] = raw_text
    if "pre_compact_tokens" not in target_msg:
        target_msg["pre_compact_tokens"] = pre_tokens
    if "aistudio_token_count" in target_msg and "pre_compact_aistudio_token_count" not in target_msg:
        target_msg["pre_compact_aistudio_token_count"] = target_msg.pop("aistudio_token_count")
    if isinstance(target_msg.get("tokens"), dict) and "pre_compact_tokens_dict" not in target_msg:
        target_msg["pre_compact_tokens_dict"] = dict(target_msg["tokens"])

    if not preserve_attachments:
        if "pre_compact_attachments" not in target_msg:
            target_msg["pre_compact_attachments"] = list(target_msg.get("attachments") or [])
        if "pre_compact_drive_attachments" not in target_msg:
            target_msg["pre_compact_drive_attachments"] = list(target_msg.get("drive_attachments") or [])
        target_msg["attachments"] = []
        target_msg["drive_attachments"] = []

    if is_user:
        target_msg["text"] = summary_text
    else:
        target_msg["text"] = summary_text
        target_msg["answer_text"] = summary_text

    target_msg["is_compacted_message"] = True
    target_msg["compacted_by_model"] = use_model
    target_msg["approx_tokens"] = post_tokens
    target_msg["tokens"] = {
        "prompt": 0,
        "candidate": post_tokens,
        "thoughts": 0,
        "cached": 0,
        "total": post_tokens
    }

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sess["updated_at"] = now_str
    sess["_cached_context_tokens"] = None
    if sess.get("aistudio_stats") and not sess.get("pre_compact_aistudio_stats"):
        sess["pre_compact_aistudio_stats"] = sess.pop("aistudio_stats")

    total_session_tokens = sum((m.get("tokens", {}).get("total", 0) or m.get("approx_tokens", 0)) for m in msgs)
    sess.setdefault("aggregated_stats", {})["total_tokens"] = total_session_tokens
    sess["aggregated_stats"]["context_tokens"] = total_session_tokens

    _save_session_atomic(session_id, sess)

    saved_tokens = max(0, pre_tokens - post_tokens)
    red_pct = round((saved_tokens / pre_tokens * 100), 1) if pre_tokens > 0 else 0.0

    return {
        "success": True,
        "session_id": session_id,
        "message_id": message_id,
        "pre_tokens": pre_tokens,
        "post_tokens": post_tokens,
        "saved_tokens": saved_tokens,
        "reduction_pct": red_pct,
        "preserved_attachments": preserve_attachments,
        "preserved_artifacts": len(preserved_artifacts),
        "backup_path": backup_path,
        "session": get_session(session_id)
    }


def restore_single_message_precompact(session_id: str, message_id: str) -> Dict[str, Any]:
    """Restores a single compacted message to its original pre-compact text, attachments, and token stats."""
    sess = get_session(session_id)
    if not sess:
        return {"success": False, "error": f"Session not found: {session_id}"}

    msgs = sess.get("messages", [])
    target_msg = next((m for m in msgs if m.get("id") == message_id), None)
    if not target_msg:
        return {"success": False, "error": f"Message not found: {message_id}"}

    orig_text = target_msg.get("pre_compact_text")
    if orig_text is None:
        return {"success": False, "error": "No pre-compact original text stored for this message."}

    is_user = target_msg.get("role") == "user"
    restored_tokens = target_msg.get("pre_compact_tokens") or _approx_tokens(len(orig_text))

    if is_user:
        target_msg["text"] = orig_text
    else:
        target_msg["text"] = orig_text
        target_msg["answer_text"] = orig_text

    if "pre_compact_aistudio_token_count" in target_msg:
        target_msg["aistudio_token_count"] = target_msg.pop("pre_compact_aistudio_token_count")
    if "pre_compact_tokens_dict" in target_msg:
        target_msg["tokens"] = target_msg.pop("pre_compact_tokens_dict")
    elif isinstance(target_msg.get("tokens"), dict):
        target_msg["tokens"]["total"] = restored_tokens
        target_msg["tokens"]["candidate"] = restored_tokens
    target_msg["approx_tokens"] = restored_tokens

    if "pre_compact_attachments" in target_msg:
        target_msg["attachments"] = target_msg.pop("pre_compact_attachments")
    if "pre_compact_drive_attachments" in target_msg:
        target_msg["drive_attachments"] = target_msg.pop("pre_compact_drive_attachments")

    target_msg.pop("is_compacted_message", None)
    target_msg.pop("compacted_by_model", None)
    target_msg.pop("pre_compact_text", None)
    target_msg.pop("pre_compact_tokens", None)

    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sess["_cached_context_tokens"] = None
    if sess.get("pre_compact_aistudio_stats") and not any(m.get("is_compacted_message") for m in msgs) and not sess.get("is_compacted"):
        sess["aistudio_stats"] = sess.pop("pre_compact_aistudio_stats")

    total_session_tokens = sum((m.get("tokens", {}).get("total", 0) or m.get("approx_tokens", 0)) for m in msgs)
    sess.setdefault("aggregated_stats", {})["total_tokens"] = total_session_tokens
    sess["aggregated_stats"]["context_tokens"] = total_session_tokens

    _save_session_atomic(session_id, sess)

    return {
        "success": True,
        "session_id": session_id,
        "message_id": message_id,
        "restored_tokens": restored_tokens,
        "session": get_session(session_id)
    }


def prune_session_context(session_id: str, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Szelektíven törli vagy kizárja egy chat kontextus-elemeit (üzenet, régi fordulatok, fájl, skill, csatolmány, duplikátum)."""
    sess = get_session(session_id)
    msgs = sess.get("messages", [])

    if action == "compact_with_gemini":
        model = payload.get("model")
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
        return compact_session_with_gemini(
            session_id,
            model=model,
            preserve_last_n=preserve_n,
            compact_mode=compact_mode,
            compact_first_n=compact_first_n,
            preserve_attachments=preserve_attachments,
            dedup_attachments=dedup_attachments,
            preserve_user_messages=preserve_user_messages,
            preserve_artifacts=preserve_artifacts
        )

    if action == "deduplicate_attachments":
        # Megkeresi az összes csatolt fájl legfrissebb (legkésőbbi) előfordulását
        # A kulcsnak pontosan egyeznie kell a get_session_context_breakdown() névalapú duplikátum-detektálásával!
        latest_local: Dict[str, tuple] = {}
        latest_drive: Dict[str, tuple] = {}
        for idx, m in enumerate(msgs):
            for s_idx, a in enumerate(m.get("attachments") or []):
                latest_local[os.path.basename(str(a)).lower()] = (idx, s_idx)
            for s_idx, da in enumerate(m.get("drive_attachments") or []):
                da_name = str(da.get("name") or "").strip()
                k = da_name.lower() if da_name else str(da.get("id") or "").strip().lower()
                if k:
                    latest_drive[k] = (idx, s_idx)

        removed_count = 0
        removed_names = []
        for idx, m in enumerate(msgs):
            cur_atts = m.get("attachments") or []
            new_atts = []
            for s_idx, a in enumerate(cur_atts):
                fn = os.path.basename(str(a)).lower()
                if latest_local.get(fn) == (idx, s_idx):
                    new_atts.append(a)
                else:
                    removed_count += 1
                    removed_names.append(os.path.basename(str(a)))
            m["attachments"] = new_atts

            cur_datts = m.get("drive_attachments") or []
            new_datts = []
            for s_idx, da in enumerate(cur_datts):
                da_name = str(da.get("name") or "").strip()
                k = da_name.lower() if da_name else str(da.get("id") or "").strip().lower()
                if not k or latest_drive.get(k) == (idx, s_idx):
                    new_datts.append(da)
                else:
                    removed_count += 1
                    removed_names.append(da_name or str(da.get("id")))
            m["drive_attachments"] = new_datts

        if removed_count > 0:
            sess.pop("aistudio_stats", None)
            sess["_cached_context_tokens"] = None
            if isinstance(sess.get("aggregated_stats"), dict):
                sess["aggregated_stats"]["context_tokens"] = None
                sess["aggregated_stats"]["total_tokens"] = None

        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
        bd = get_session_context_breakdown(session_id, payload.get("model"))
        if removed_count > 0:
            new_total = int(bd.get("total_tokens_est") or 0)
            sess["_cached_context_tokens"] = new_total
            sess.setdefault("aggregated_stats", {})["context_tokens"] = new_total
            sess["aggregated_stats"]["total_tokens"] = new_total
            _save_session_atomic(session_id, sess)

        return {
            "success": True,
            "session_id": session_id,
            "removed_count": removed_count,
            "removed_files": removed_names,
            "message": f"{removed_count} régebbi fájlduplikátum sikeresen eltávolítva." if removed_count > 0 else "Nem található felesleges duplikátum a csevegésben.",
            "session": get_session(session_id),
            "breakdown": bd
        }

    if action == "delete_message":
        mid = payload.get("message_id", "")
        sess["messages"] = [m for m in msgs if m.get("id") != mid]
    elif action == "keep_last_n_messages":
        keep_n = max(1, int(payload.get("keep_n", 6)))
        if len(msgs) > keep_n:
            sess["messages"] = msgs[-keep_n:]
    elif action == "delete_oldest_n_messages":
        del_n = max(1, int(payload.get("oldest_n", 4)))
        sess["messages"] = msgs[del_n:] if del_n < len(msgs) else []
    elif action == "exclude_drive_attachment":
        did = str(payload.get("drive_id", "")).strip()
        cidx = payload.get("chunk_idx")
        excl = sess.setdefault("excluded_drive_attachments", [])
        if did and did not in excl:
            excl.append(did)
        if cidx is not None and str(cidx) not in excl:
            excl.append(str(cidx))
    elif action == "include_drive_attachment":
        did = str(payload.get("drive_id", "")).strip()
        cidx = payload.get("chunk_idx")
        excl = sess.get("excluded_drive_attachments", [])
        sess["excluded_drive_attachments"] = [
            x for x in excl if x != did and (cidx is None or x != str(cidx))
        ]
    elif action == "remove_drive_attachment":
        mid = payload.get("message_id", "")
        did = str(payload.get("drive_id", "")).strip()
        cidx = payload.get("chunk_idx")
        new_msgs = []
        for m in msgs:
            if (not mid or m.get("id") == mid) and m.get("drive_attachments"):
                removed_names = []
                remaining_atts = []
                for da in m["drive_attachments"]:
                    if (did and str(da.get("id", "")) == did) and (cidx is None or da.get("chunk_idx") == cidx):
                        removed_names.append(da.get("name") or "fájl")
                    else:
                        remaining_atts.append(da)
                m["drive_attachments"] = remaining_atts
                if not remaining_atts and (m.get("text") or "").startswith("[Csatolt "):
                    m["text"] = f"[Eltávolított csatolmány: {', '.join(removed_names)}]"
            new_msgs.append(m)
        sess["messages"] = new_msgs
    elif action == "activate_aistudio_system_prompt":
        asp = sess.get("ai_studio_system_prompt") or ""
        if asp:
            sess["custom_system_prompt"] = asp
    elif action == "deactivate_aistudio_system_prompt":
        sess["custom_system_prompt"] = None
    elif action == "exclude_file":
        fp = os.path.normpath(str(payload.get("file_path", "")).strip())
        excl = sess.setdefault("excluded_context_files", [])
        if fp and not any(os.path.normpath(x).lower() == fp.lower() for x in excl):
            excl.append(fp)
    elif action == "include_file":
        fp = os.path.normpath(str(payload.get("file_path", "")).strip()).lower()
        sess["excluded_context_files"] = [x for x in sess.get("excluded_context_files", []) if os.path.normpath(x).lower() != fp]
    elif action == "remove_attachment":
        mid = payload.get("message_id", "")
        fp = os.path.normpath(str(payload.get("file_path", "")).strip()).lower()
        for m in msgs:
            if m.get("id") == mid and m.get("attachments"):
                m["attachments"] = [a for a in m["attachments"] if os.path.normpath(str(a)).lower() != fp]
    elif action == "exclude_skill":
        sid = str(payload.get("skill_id", "")).strip()
        excl = sess.setdefault("excluded_skills", [])
        if sid and sid.lower() not in [x.lower() for x in excl]:
            excl.append(sid)
    elif action == "include_skill":
        sid = str(payload.get("skill_id", "")).strip().lower()
        sess["excluded_skills"] = [x for x in sess.get("excluded_skills", []) if x.lower() != sid]
    elif action in ("exclude_artifact", "include_artifact"):
        mid = str(payload.get("message_id", "")).strip()
        try:
            bidx = int(payload.get("block_idx"))
        except Exception:
            bidx = -1
        if mid and bidx >= 0:
            for m in msgs:
                if m.get("id") == mid:
                    cur = []
                    for x in (m.get("excluded_artifacts") or []):
                        try:
                            cur.append(int(x))
                        except Exception:
                            pass
                    if action == "exclude_artifact":
                        if bidx not in cur:
                            cur.append(bidx)
                    else:
                        cur = [x for x in cur if x != bidx]
                    m["excluded_artifacts"] = sorted(cur)
                    break
            sess.pop("aistudio_stats", None)
            sess["_cached_context_tokens"] = None
            if isinstance(sess.get("aggregated_stats"), dict):
                sess["aggregated_stats"]["context_tokens"] = None
    elif action == "delete_artifact":
        mid = str(payload.get("message_id", "")).strip()
        try:
            bidx = int(payload.get("block_idx"))
        except Exception:
            bidx = -1
        if mid and bidx >= 0:
            for m in msgs:
                if m.get("id") == mid:
                    raw_ans = m.get("answer_text")
                    raw_txt = m.get("text")
                    src = raw_ans if (raw_ans is not None and str(raw_ans).strip()) else (raw_txt or "")
                    blocks = _extract_fenced_blocks(src)
                    target = next((b for b in blocks if b["block_idx"] == bidx), None)
                    if target:
                        new_src = src[:target["start_pos"]] + "*[Deleted artifact]*\n" + src[target["end_pos"]:]
                        if raw_ans is not None and str(raw_ans).strip():
                            m["answer_text"] = new_src
                            if raw_txt is not None and str(raw_txt).strip() == str(raw_ans).strip():
                                m["text"] = new_src
                        else:
                            m["text"] = new_src
                        new_excl = []
                        for x in (m.get("excluded_artifacts") or []):
                            try:
                                xi = int(x)
                            except Exception:
                                continue
                            if xi < bidx:
                                new_excl.append(xi)
                            elif xi > bidx:
                                new_excl.append(xi - 1)
                        m["excluded_artifacts"] = sorted(new_excl)
                        # Keep artifact_names keys aligned after deletion
                        art_names = sess.get("artifact_names")
                        if isinstance(art_names, dict):
                            prefix = f"{mid}_"
                            updated_names = {}
                            for k, v in art_names.items():
                                if k.startswith(prefix):
                                    try:
                                        ki = int(k[len(prefix):])
                                    except Exception:
                                        continue
                                    if ki < bidx:
                                        updated_names[k] = v
                                    elif ki > bidx:
                                        updated_names[f"{prefix}{ki - 1}"] = v
                                else:
                                    updated_names[k] = v
                            sess["artifact_names"] = updated_names
                    break
            sess.pop("aistudio_stats", None)
            sess["_cached_context_tokens"] = None
            if isinstance(sess.get("aggregated_stats"), dict):
                sess["aggregated_stats"]["context_tokens"] = None
    elif action == "rename_artifact":
        mid = str(payload.get("message_id", "")).strip()
        try:
            bidx = int(payload.get("block_idx"))
        except Exception:
            bidx = -1
        raw_name = str(payload.get("name", "")).strip()
        clean = _sanitize_artifact_filename(raw_name)
        if mid and bidx >= 0 and clean:
            sess.setdefault("artifact_names", {})[f"{mid}_{bidx}"] = clean
    elif action == "smart_name_artifacts":
        only_missing = bool(payload.get("only_missing", False))
        smart_res = _smart_name_session_artifacts(sess, only_missing=only_missing)
        sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_session_atomic(session_id, sess)
        return {
            "named_count": smart_res.get("named_count", 0),
            "total_blocks": smart_res.get("total_blocks", 0),
            "model_used": smart_res.get("model_used", ""),
            "artifact_names": sess.get("artifact_names", {}),
            "error": smart_res.get("error"),
            "session": get_session(session_id),
            "breakdown": get_session_context_breakdown(session_id, payload.get("model"))
        }
    elif action == "clear_system_prompt":
        sess["custom_system_prompt"] = None

    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)
    return {
        "session": get_session(session_id),
        "breakdown": get_session_context_breakdown(session_id, payload.get("model"))
    }


_LANG_DEFAULT_EXT = {
    "powershell": "ps1", "ps1": "ps1", "pwsh": "ps1",
    "python": "py", "py": "py",
    "javascript": "js", "js": "js", "jsx": "jsx",
    "typescript": "ts", "ts": "ts", "tsx": "tsx",
    "json": "json", "jsonc": "json",
    "yaml": "yaml", "yml": "yaml", "fx": "pa.yaml", "powerfx": "fx",
    "sql": "sql", "tsql": "sql",
    "html": "html", "htm": "html",
    "css": "css", "scss": "scss",
    "markdown": "md", "md": "md",
    "bash": "sh", "sh": "sh", "shell": "sh",
    "xml": "xml", "csv": "csv", "txt": "txt",
}


def _sanitize_artifact_filename(raw: str, fallback_ext: str = "txt") -> str:
    s = str(raw or "").strip().strip("'\"`*<>[]")
    s = s.replace("\\", "/").split("/")[-1].strip()
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", s)
    s = re.sub(r'\s+', "_", s).strip("._ ")
    if not s:
        return ""
    if "." not in s or s.startswith("."):
        stem = s.lstrip(".") or "script"
        ext = (fallback_ext or "txt").lstrip(".")
        s = f"{stem}.{ext}"
    return s


def _smart_name_session_artifacts(sess: Dict[str, Any], only_missing: bool = False) -> Dict[str, Any]:
    """Use a fast Gemini model to assign clean, idiomatic filenames to all model code artifacts in a session."""
    msgs = sess.get("messages", []) or []
    existing_names = sess.setdefault("artifact_names", {})
    if not isinstance(existing_names, dict):
        existing_names = {}
        sess["artifact_names"] = existing_names

    items = []
    for t_idx, m in enumerate(msgs, start=1):
        if m.get("role") != "model":
            continue
        mid = str(m.get("id") or f"t{t_idx}")
        raw_ans = m.get("answer_text")
        raw_txt = m.get("text")
        src = raw_ans if (raw_ans is not None and str(raw_ans).strip()) else (raw_txt or "")
        if not src.strip() or "```" not in src:
            continue
        blocks = _extract_fenced_blocks(src)
        for b in blocks:
            bidx = b["block_idx"]
            key = f"{mid}_{bidx}"
            if only_missing and key in existing_names and existing_names[key]:
                continue
            start_pos = b.get("start_pos", 0)
            ctx_before = src[max(0, start_pos - 400):start_pos].strip()
            block_text = src[b.get("start_pos", 0):b.get("end_pos", 0)]
            lines = block_text.splitlines()
            lang = ""
            if lines:
                lm = re.match(r'^\s*`{3,}\s*([A-Za-z0-9_.+\-]*)', lines[0])
                if lm:
                    lang = lm.group(1).strip().lower()
            inner = "\n".join(lines[1:-1] if len(lines) > 2 else lines[1:]).strip()
            preview = inner[:750]
            if len(inner) > 950:
                preview += "\n...\n" + inner[-180:]
            items.append({
                "key": key,
                "lang": lang or "text",
                "ctx_before": ctx_before[-350:],
                "code_preview": preview,
            })

    if not items:
        return {"named_count": 0, "total_blocks": 0, "model_used": ""}

    try:
        import VertexAiMcpBridge as bridge
        from google.genai import types as genai_types
        client = bridge.get_client()
    except Exception as e:
        return {"named_count": 0, "total_blocks": len(items), "error": f"Client init failed: {e}"}

    # Batch up to 25 blocks per call so prompt stays compact and reliable
    used_lower = set()
    named_count = 0
    model_used = ""
    last_err = None

    for i in range(0, len(items), 25):
        batch = items[i:i + 25]
        prompt_parts = [
            "You are a senior developer naming code/config/markdown artifacts extracted from an AI chat.",
            "For EACH item below, choose the exact, idiomatic, concise filename with the proper extension.",
            "Rules:",
            "1. If the surrounding context or code comments already mention a real script/spec/YAML filename (e.g. Deploy-Package1.ps1, spec_4e_reports.json, ScrOffers.pa.yaml, Update-App.ps1), USE THAT EXACT FILENAME (basename only, no folder path).",
            "2. NEVER return bare extensions like '.json' or '.ps1' or generic names like 'artifact_1.ps1' or 'script.ps1'.",
            "3. If no explicit name is given, infer a descriptive filename from `.SYNOPSIS`, `function` names, JSON top-level keys (`formulas`, `controls`, `audit`), YAML `Screens:`, or markdown `# Title` (e.g. `Audit-OffersDataverse.ps1`, `scrOffers_patch.json`, `Offers_Audit_Report.md`).",
            "4. Extension MUST match the block language (`ps1` for powershell, `json` for json, `pa.yaml` or `yaml` for yaml, `py` for python, `sql` for sql, `md` for markdown).",
            "5. Return ONLY a JSON object mapping each item's `key` to its filename string.",
            "",
            "Items JSON:",
            json.dumps(batch, ensure_ascii=False)
        ]
        prompt_str = "\n".join(prompt_parts)

        raw_json = None
        for cand_model in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"]:
            try:
                resolved = bridge.resolve_model_name(cand_model)
                res = client.models.generate_content(
                    model=resolved,
                    contents=prompt_str,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.1,
                        response_mime_type="application/json",
                    ),
                )
                raw_json = (res.text or "").strip()
                if raw_json:
                    model_used = resolved
                    break
            except Exception as e:
                last_err = str(e)
                continue

        if not raw_json:
            continue

        try:
            # Strip possible markdown fences if model wrapped JSON
            if raw_json.startswith("```"):
                raw_json = re.sub(r'^```[a-zA-Z]*\s*', '', raw_json)
                raw_json = re.sub(r'\s*```$', '', raw_json)
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                item_map = {it["key"]: it for it in batch}
                for k, v in parsed.items():
                    if k not in item_map or not isinstance(v, str):
                        continue
                    ext_hint = _LANG_DEFAULT_EXT.get(item_map[k]["lang"], "txt")
                    clean = _sanitize_artifact_filename(v, fallback_ext=ext_hint)
                    if not clean:
                        continue
                    # Ensure unique name across session
                    dot_idx = clean.rfind(".")
                    stem = clean[:dot_idx] if dot_idx > 0 else clean
                    ext = clean[dot_idx:] if dot_idx > 0 else ""
                    cand = clean
                    c = 2
                    while cand.lower() in used_lower:
                        cand = f"{stem}_{c}{ext}"
                        c += 1
                    used_lower.add(cand.lower())
                    existing_names[k] = cand
                    named_count += 1
        except Exception as e:
            last_err = f"JSON parse error: {e}"

    res_out: Dict[str, Any] = {
        "named_count": named_count,
        "total_blocks": len(items),
        "model_used": model_used,
    }
    if last_err and named_count == 0:
        res_out["error"] = last_err
    return res_out


def set_session_autoinject(session_id: str, auto_inject: bool) -> Dict[str, Any]:
    """Beállítja a munkamenet automatikus injektálási (skillek & detektált fájlok) állapotát."""
    sess = get_session(session_id)
    sess["auto_inject"] = bool(auto_inject)
    sess["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_session_atomic(session_id, sess)
    return {
        "success": True,
        "auto_inject": bool(auto_inject),
        "session": sess,
        "breakdown": get_session_context_breakdown(session_id)
    }


def inspect_live_meta(session_id: str, question: str, lang: str = "hu") -> Dict[str, Any]:
    """
    Live Meta-Copilot (Thought Inspector):
    Non-blocking lekérdezés a folyamatban lévő vagy legutóbbi gondolatfolyamról (CoT/Thoughts) és
    architekturális döntésekről Gemini 2.5 Flash segítségével (0-thinking, ultra-alacsony latencia).
    """
    import VertexAiMcpBridge as bridge
    import VertexActivityLogger as act_logger
    import json
    import time

    clean_lang = "en" if str(lang).strip().lower() in ("en", "english", "angol") else "hu"

    # 1. Konkrét adatok felkutatása az aktív folyamatról
    target_status = "idle"
    target_model = "Ismeretlen modell"
    target_phase = "Standard konzol csevegés"
    target_elapsed = 0.0
    thoughts_sample = ""
    answers_sample = ""
    prompt_sample = ""

    # 1.1 Aktív direct / konzol hívás ellenőrzése
    try:
        act_data = act_logger.get_activity_data()
        active_calls = act_data.get("active_calls", {})
        active_call = act_data.get("active_call")
        matched_call = None

        if active_call and (active_call.get("conversation_id") == session_id or not session_id):
            matched_call = active_call
        elif active_calls:
            for cid, cm in active_calls.items():
                if cm.get("conversation_id") == session_id:
                    matched_call = cm
                    break
            if not matched_call and not session_id and active_calls:
                matched_call = next(iter(active_calls.values()))

        if matched_call:
            target_model = matched_call.get("model", "Gemini")
            target_status = "thinking" if matched_call.get("live_thought") and not matched_call.get("live_answer") else "generating"
            start_t = matched_call.get("timestamp_epoch") or time.time()
            target_elapsed = round(time.time() - start_t, 1) if matched_call.get("timestamp_epoch") else matched_call.get("elapsed_sec", 0.0)
            thoughts_sample = matched_call.get("live_thought", "")
            answers_sample = matched_call.get("live_answer", "")
            prompt_sample = matched_call.get("prompt_preview", "")
    except Exception as e:
        print(f"[inspect_live_meta] Hiba az aktív hívás olvasásakor: {e}")

    # 1.2 Ha nincs aktív direct hívás, ellenőrizzük a futó Swarm raj állapotát
    if target_status == "idle":
        try:
            swarm_fp = os.path.join(CONFIG_DIR, "swarm_live_state.json")
            if os.path.exists(swarm_fp):
                with open(swarm_fp, "r", encoding="utf-8") as sf:
                    sw_data = json.load(sf)
                if sw_data.get("active") or (session_id and sw_data.get("conversation_id") == session_id):
                    target_status = "swarm_active" if sw_data.get("active") else "swarm_completed"
                    target_model = "Multi-Agent Swarm (Gemini 4 Carbon/Neon)"
                    cur_p = sw_data.get("current_phase", 1)
                    cur_p_name = sw_data.get("current_phase_name", "Végrehajtás")
                    mode = sw_data.get("mode", "Swarm")
                    target_phase = f"{mode.upper()} • {cur_p}. Fázis: {cur_p_name}"
                    target_elapsed = sw_data.get("elapsed_sec", 0.0)
                    prompt_sample = sw_data.get("goal", "")

                    logs = sw_data.get("thoughts_log", [])
                    if logs:
                        t_parts = []
                        for l in logs[-4:]:
                            t_parts.append(f"[{l.get('agent', 'Ágens')} ({l.get('phase', '')})]:\n{l.get('text', '')}")
                        thoughts_sample = "\n\n---\n\n".join(t_parts)

                    running_nodes = [n for n in sw_data.get("nodes", []) if n.get("status") == "RUNNING"]
                    if running_nodes:
                        target_model = running_nodes[0].get("model") or target_model
                        target_phase += f" (Aktív ágens: {running_nodes[0].get('role', 'Szakértő')})"
        except Exception as e:
            print(f"[inspect_live_meta] Hiba a Swarm állapot olvasásakor: {e}")

    # 1.3 Ha semmi sem fut éppen, a session utolsó üzenetéből olvassuk ki a lezajlott gondolatokat
    history_snippet = ""
    if session_id:
        try:
            sess = get_session(session_id)
            msgs = sess.get("messages", [])
            if msgs:
                recent_turns = []
                for m in msgs[-3:]:
                    r = "Felhasználó" if m.get("role") == "user" else f"AI ({m.get('model', 'gemini')})"
                    t = m.get("text") or m.get("answer_text", "")
                    recent_turns.append(f"[{r}]: {t[:800]}" + ("... [UI előnézet vége; a teljes szöveg megvan a fő modellnél]" if len(t) > 800 else ""))
                history_snippet = "\n".join(recent_turns)

                if target_status in ("idle", "swarm_completed"):
                    last_m = msgs[-1]
                    if last_m.get("role") == "model":
                        target_status = "completed"
                        target_model = last_m.get("model", "Gemini")
                        if last_m.get("thought_text"):
                            thoughts_sample = last_m.get("thought_text", "")
                        answers_sample = (last_m.get("answer_text", "") or "")[:1500]
                    elif last_m.get("role") == "user" and target_status == "idle":
                        target_status = "queued_or_thinking"
                        prompt_sample = last_m.get("text", "")
        except Exception as e:
            print(f"[inspect_live_meta] Hiba a session üzenetek olvasásakor: {e}")

    # Gondolatok vágása a legfrissebb ~12,000 karakterre
    if thoughts_sample and len(thoughts_sample) > 12000:
        thoughts_sample = "... [korábbi gondolatok levágva] ...\n\n" + thoughts_sample[-12000:]

    # 2. Rendszerutasítás és Prompt összeállítása a Gemini 2.5 Flash számára
    if clean_lang == "hu":
        sys_instruction = (
            "A VertexStudio Vertex AI Web Konzol beépített élő Gondolat-felügyelője és Meta-Asszisztense (Meta-Copilot) vagy.\n"
            "Feladatod: Az éppen futó vagy a csevegéshez kapcsolódó AI modell belső gondolatmenetének (Chain of Thought / Thoughts), "
            "architekturális megfontolásainak, fázisának és döntési folyamatának lényegretörő, pontos és érthető magyarázata a felhasználónak.\n\n"
            "Szabályok:\n"
            "1. Nyelv: Válaszolj professzionális, tiszta, folyékony MAGYAR nyelven.\n"
            "2. Hossz és stílus: Tömör, azonnal átlátható válasz (2-4 mondat vagy lényegre törő pontok). Ne szaporítsd feleslegesen a szót!\n"
            "3. Hitelesség: Kizárólag az alább megadott tényleges belső gondolatokra és státuszra támaszkodj. Ne találj ki nem létező lépéseket!\n"
            "4. Érték: Ha az AI épp sokat gondolkodik vagy elakadt, világíts rá, hogy milyen dilemmán, sémakonflikton, AST szabályon vagy alternatíván mérlegel.\n"
            "5. Fontos: A 'Target Prompt / Goal' és a 'RECENT CHAT TURNS' csak rövidített UI kivonatok számodra — a fő AI ágensek a TELJES promptot kapják meg, ezért SOHA ne állítsd azt, hogy a felhasználó promptja csonkolva van csak azért, mert a kivonat véget ér!"
        )
    else:
        sys_instruction = (
            "You are the embedded Live Thought Inspector and Meta-Copilot of the VertexStudio Vertex AI Web Console.\n"
            "Your task: Observe, summarize, and explain the active AI model's internal reasoning (Chain of Thought / thoughts), "
            "architectural trade-offs, execution phase, and progress in real time to the user.\n\n"
            "Rules:\n"
            "1. Language: Answer in concise, professional, clear ENGLISH.\n"
            "2. Length & style: Keep it brief and insightful (2-4 sentences or sharp bullet points). No fluff.\n"
            "3. Factuality: Strictly base your response on the provided internal reasoning tokens and phase details. Do not fabricate.\n"
            "4. Value: Explain *why* the AI takes time, what specific schema constraints, AST checks, or architectural choices it is pondering.\n"
            "5. Important: 'Target Prompt / Goal' and 'RECENT CHAT TURNS' below are intentionally shortened UI excerpts; the main AI agents always receive the FULL prompt, so NEVER claim the user's input prompt is truncated just because the excerpt ends."
        )

    prompt_excerpt = f"{prompt_sample[:1200]}... [UI kivonat vége]" if len(prompt_sample or "") > 1200 else (prompt_sample or "N/A")
    meta_prompt = (
        f"=== CURRENT WORKFLOW & REASONING STATE ===\n"
        f"- Status: {target_status.upper()}\n"
        f"- Target Model: {target_model}\n"
        f"- Workflow / Phase: {target_phase}\n"
        f"- Elapsed Seconds: {target_elapsed}s\n"
        f"- Target Prompt / Goal (UI preview excerpt): {prompt_excerpt}\n\n"
        f"=== RECENT RAW INTERNAL THOUGHTS (CHAIN OF THOUGHT) ===\n"
        f"{thoughts_sample if thoughts_sample.strip() else '(No explicit raw thought tokens logged yet or model thinking is minimal.)'}\n\n"
        f"=== PARTIAL / RECENT RESPONSE OUTPUT ===\n"
        f"{answers_sample if answers_sample.strip() else '(Output not yet finalized)'}\n\n"
        f"=== RECENT CHAT TURNS ===\n"
        f"{history_snippet if history_snippet else 'None'}\n\n"
        f"=== USER INQUIRY ===\n"
        f"Question: {question.strip()}\n\n"
        f"Please provide an instant, helpful, and transparent explanation answering the user's question directly."
    )

    meta_args = {
        "prompt": meta_prompt,
        "model": "gemini-3.5-flash-lite",
        "thinking_level": "off",
        "temperature": 0.2,
        "system_instruction": sys_instruction,
        "google_search": False,
        "auto_inject": False,
        "conversation_id": "isolated_console_session"
    }

    try:
        raw_res = bridge.tool_gemini_generate(meta_args)
        parsed = json.loads(raw_res)
        answer_text = parsed.get("answer_text", "").strip()
        used_model = parsed.get("model", "gemini-3.5-flash-lite")
    except Exception as exc1:
        try:
            meta_args["model"] = "gemini-3.8-flash"
            raw_res = bridge.tool_gemini_generate(meta_args)
            parsed = json.loads(raw_res)
            answer_text = parsed.get("answer_text", "").strip()
            used_model = parsed.get("model", "gemini-3.8-flash")
        except Exception as exc2:
            try:
                meta_args["model"] = "gemini-4-hydrogen"
                meta_args["thinking_level"] = "low"
                raw_res = bridge.tool_gemini_generate(meta_args)
                parsed = json.loads(raw_res)
                answer_text = parsed.get("answer_text", "").strip()
                used_model = parsed.get("model", "gemini-4-hydrogen")
            except Exception as exc3:
                used_model = "error"
                if clean_lang == "hu":
                    answer_text = f"A Chat Agent jelenleg nem érhető el: {str(exc3)}"
                else:
                    answer_text = f"Chat Agent is temporarily unavailable: {str(exc3)}"

    est_tokens = len(thoughts_sample.split()) if thoughts_sample else 0
    return {
        "success": True,
        "question": question,
        "answer": answer_text,
        "model": used_model,
        "active_model": target_model,
        "status": target_status,
        "phase": target_phase,
        "elapsed_sec": target_elapsed,
        "thought_tokens_est": est_tokens,
        "lang": clean_lang
    }


def estimate_console_input_tokens(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Gyors, valós idejű bemeneti tokenbecslés a konzol alsó sávjához:
    számolja a piszkozat promptot, a csatolt (staged) fájlokat, a hivatkozott csevegéseket,
    a teljes system promptot (alap + egyedi), valamint a meglévő beszélgetési előzményt.
    """
    import VertexAiMcpBridge as bridge
    import VertexSessionCache as vsc

    session_id = str(payload.get("session_id") or "").strip() or None
    prompt_text = str(payload.get("prompt") or "")
    attachments = payload.get("attachments") or []
    referenced_sessions = payload.get("referenced_sessions") or []
    model = str(payload.get("model") or "").strip() or None

    sess = None
    if session_id:
        try:
            sess = get_session(session_id)
        except Exception:
            sess = None

    base_sys_text = getattr(bridge, "ENTERPRISE_INVARIANTS_BASE", "") or ""
    if payload.get("system_prompt") is not None:
        custom_sys_text = str(payload.get("system_prompt") or "").strip()
    elif sess is not None:
        custom_sys_text = str(sess.get("custom_system_prompt") or "").strip()
    else:
        custom_sys_text = ""

    base_sys_chars = len(base_sys_text)
    custom_sys_chars = (len(custom_sys_text) + len("\n\nSZEREPKÖRI / EGYEDI IRÁNYELV:\n")) if custom_sys_text else 0
    base_system_tokens = _approx_tokens(base_sys_chars)
    system_tokens = _approx_tokens(base_sys_chars + custom_sys_chars)
    custom_system_tokens = max(0, system_tokens - base_system_tokens)

    prompt_tokens = _approx_tokens(len(prompt_text))

    existing_file_keys = set()
    session_history_tokens = 0
    if sess and session_id and sess.get("messages"):
        try:
            bd = get_session_context_breakdown(session_id, model)
            cats = bd.get("categories") or {}
            session_history_tokens = (
                int(cats.get("messages", {}).get("tokens", 0) or 0)
                + int(cats.get("files", {}).get("tokens", 0) or 0)
                + int(cats.get("skills", {}).get("tokens", 0) or 0)
                + int(cats.get("knowledge", {}).get("tokens", 0) or 0)
            )
            for fi in (bd.get("files_breakdown") or []):
                if not fi.get("excluded") and fi.get("path"):
                    existing_file_keys.add(os.path.normpath(str(fi["path"])).lower())
        except Exception:
            session_history_tokens = 0

    staged_files_details = []
    staged_files_tokens = 0
    new_staged_files_tokens = 0
    seen_staged = set()
    for raw_att in attachments:
        if not raw_att or not str(raw_att).strip():
            continue
        norm_p = os.path.normpath(str(raw_att).strip())
        k = norm_p.lower()
        if k in seen_staged:
            continue
        seen_staged.add(k)
        est = _estimate_file_content_tokens(norm_p)
        staged_files_details.append(est)
        staged_files_tokens += est["approx_tokens"]
        if k not in existing_file_keys:
            new_staged_files_tokens += est["approx_tokens"]

    referenced_tokens = 0
    for raw_ref in referenced_sessions:
        ref_id = str(raw_ref or "").strip()
        if not ref_id:
            continue
        try:
            if ref_id.startswith("antigravity:") or (len(ref_id) == 36 and "-" in ref_id and os.path.exists(os.path.join(r"C:\Users\User\.gemini\antigravity\brain", ref_id))):
                clean_cid = ref_id.replace("antigravity:", "")
                ag_turns = vsc.extract_transcript_history(clean_cid, max_turns=None)
                ref_chars = sum(len(str(t.get("text") or "")) for t in ag_turns)
                referenced_tokens += _approx_tokens(ref_chars)
            else:
                ref_sess = get_session(ref_id)
                ref_chars = sum(len(str(m.get("text") or m.get("answer_text") or "")) for m in (ref_sess.get("messages") or []))
                referenced_tokens += _approx_tokens(ref_chars)
        except Exception:
            pass

    total_input_tokens = (
        prompt_tokens
        + new_staged_files_tokens
        + referenced_tokens
        + system_tokens
        + session_history_tokens
    )

    return {
        "session_id": session_id,
        "prompt_tokens": prompt_tokens,
        "staged_files_tokens": staged_files_tokens,
        "new_staged_files_tokens": new_staged_files_tokens,
        "staged_files_details": staged_files_details,
        "referenced_tokens": referenced_tokens,
        "system_tokens": system_tokens,
        "base_system_tokens": base_system_tokens,
        "custom_system_tokens": custom_system_tokens,
        "session_history_tokens": session_history_tokens,
        "total_input_tokens": total_input_tokens,
    }




