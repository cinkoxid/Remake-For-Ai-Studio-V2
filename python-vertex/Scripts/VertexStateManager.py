# -*- coding: utf-8 -*-
"""
VertexStateManager.py - Tranzakcionális SQLite WAL Állapotgép és Konkurens Zároláskezelő.
Biztosítja a munkamenetek, aktív feladatok és telemetriai adatok párhuzamos,
szál- és folyamatbiztos írását-olvasását SQLite WAL (Write-Ahead Logging) módban.
"""

import os
import sys
import json
import time
import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config") if os.path.exists(os.path.join(PACKAGE_ROOT, "Config")) else r"C:\Workspace\Config"
DB_PATH = os.path.join(CONFIG_DIR, "vertex_state.db")

_thread_local = threading.local()
_init_lock = threading.Lock()
_db_initialized = False


def _get_connection() -> sqlite3.Connection:
    """Returns a thread-local SQLite connection configured with WAL and busy timeout."""
    conn = getattr(_thread_local, "conn", None)
    if conn is None:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        # Enable WAL mode for zero-lock concurrency (readers do not block writers)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        _thread_local.conn = conn
    return conn


def init_db():
    """Initializes SQLite schema for sessions, jobs, activity, and swarm live state."""
    global _db_initialized
    with _init_lock:
        if _db_initialized:
            return
        conn = _get_connection()
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS console_sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT,
                    model TEXT,
                    updated_at TEXT,
                    created_at TEXT,
                    async_running INTEGER DEFAULT 0,
                    swarm_session_id TEXT,
                    cached_tokens INTEGER DEFAULT 0,
                    total_cost_usd REAL DEFAULT 0.0,
                    message_count INTEGER DEFAULT 0,
                    session_data TEXT
                );
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_updated ON console_sessions (updated_at DESC);
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS active_jobs (
                    session_id TEXT PRIMARY KEY,
                    job_type TEXT,
                    pid INTEGER,
                    started_at REAL,
                    updated_at REAL,
                    metadata_json TEXT
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS direct_activity (
                    call_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    model TEXT,
                    thinking_level TEXT,
                    status TEXT,
                    prompt_preview TEXT,
                    started_at REAL,
                    finished_at REAL,
                    prompt_tokens INTEGER DEFAULT 0,
                    candidate_tokens INTEGER DEFAULT 0,
                    thoughts_tokens INTEGER DEFAULT 0,
                    cached_tokens INTEGER DEFAULT 0,
                    total_tokens INTEGER DEFAULT 0,
                    cost_usd REAL DEFAULT 0.0,
                    data_json TEXT
                );
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_activity_started ON direct_activity (started_at DESC);
            """)
        _db_initialized = True


# Initialize DB immediately on module load
try:
    init_db()
except Exception as _e:
    sys.stderr.write(f"[VertexStateManager] DB init warning: {_e}\n")


# ---------------------------------------------------------------------------
# Session Storage (Dual-Write with JSON compatibility)
# ---------------------------------------------------------------------------

def save_session_state(session_id: str, sess: Dict[str, Any]) -> None:
    """Atomically writes session to SQLite with metadata extraction."""
    init_db()
    conn = _get_connection()
    title = str(sess.get("title") or "Új beszélgetés")
    model = str(sess.get("model") or "gemini-4-neon")
    updated_at = str(sess.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    created_at = str(sess.get("created_at") or updated_at)
    async_running = 1 if sess.get("async_running") else 0
    swarm_session_id = str(sess.get("swarm_session_id") or "") or None
    cached_tokens = int(sess.get("_cached_context_tokens", 0) or 0)
    total_cost_usd = float(sess.get("total_cost_usd", 0.0) or 0.0)
    msgs = sess.get("messages", [])
    msg_count = len(msgs) if isinstance(msgs, list) else 0
    session_json = json.dumps(sess, ensure_ascii=False)

    with conn:
        conn.execute("""
            INSERT INTO console_sessions (
                session_id, title, model, updated_at, created_at,
                async_running, swarm_session_id, cached_tokens,
                total_cost_usd, message_count, session_data
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                title = excluded.title,
                model = excluded.model,
                updated_at = excluded.updated_at,
                async_running = excluded.async_running,
                swarm_session_id = excluded.swarm_session_id,
                cached_tokens = excluded.cached_tokens,
                total_cost_usd = excluded.total_cost_usd,
                message_count = excluded.message_count,
                session_data = excluded.session_data;
        """, (
            session_id, title, model, updated_at, created_at,
            async_running, swarm_session_id, cached_tokens,
            total_cost_usd, msg_count, session_json
        ))


def load_session_state(session_id: str) -> Optional[Dict[str, Any]]:
    """Loads session from SQLite; if missing, returns None."""
    init_db()
    conn = _get_connection()
    cur = conn.execute("SELECT session_data FROM console_sessions WHERE session_id = ?", (session_id,))
    row = cur.fetchone()
    if row and row["session_data"]:
        try:
            return json.loads(row["session_data"])
        except Exception:
            pass
    return None


def delete_session_state(session_id: str) -> bool:
    """Deletes session from SQLite and active jobs."""
    init_db()
    conn = _get_connection()
    with conn:
        cur = conn.execute("DELETE FROM console_sessions WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM active_jobs WHERE session_id = ?", (session_id,))
        return cur.rowcount > 0


def list_sessions_summary() -> List[Dict[str, Any]]:
    """Fast listing of all sessions directly from indexed SQLite columns."""
    init_db()
    conn = _get_connection()
    cur = conn.execute("""
        SELECT session_id, title, model, updated_at, created_at,
               async_running, swarm_session_id, cached_tokens,
               total_cost_usd, message_count
        FROM console_sessions
        ORDER BY updated_at DESC
    """)
    rows = cur.fetchall()
    results = []
    for r in rows:
        results.append({
            "session_id": r["session_id"],
            "title": r["title"],
            "model": r["model"],
            "updated_at": r["updated_at"],
            "created_at": r["created_at"],
            "async_running": bool(r["async_running"]),
            "swarm_session_id": r["swarm_session_id"],
            "_cached_context_tokens": r["cached_tokens"],
            "total_cost_usd": r["total_cost_usd"],
            "message_count": r["message_count"]
        })
    return results


# ---------------------------------------------------------------------------
# Transactional Distributed Active Job Lock (Anti-Duplicate Guarantee)
# ---------------------------------------------------------------------------

def acquire_job_lock(
    session_id: str,
    job_type: str = "chat",
    pid: Optional[int] = None,
    timeout_sec: float = 3600.0,
    metadata: Optional[Dict[str, Any]] = None
) -> Tuple[bool, Optional[str]]:
    """
    Atomically acquires an exclusive lock for session_id in SQLite.
    Returns (True, None) on success.
    Returns (False, reason) if another active job holds the lock.
    """
    init_db()
    conn = _get_connection()
    now = time.time()
    cur_pid = pid or os.getpid()
    meta_str = json.dumps(metadata or {}, ensure_ascii=False)

    with conn:
        # Check existing job
        cur = conn.execute("SELECT session_id, job_type, pid, started_at, updated_at FROM active_jobs WHERE session_id = ?", (session_id,))
        existing = cur.fetchone()

        if existing:
            elapsed = now - existing["started_at"]
            # If expired (e.g. crashed process after 60 min), allow reclaiming
            if elapsed > timeout_sec:
                conn.execute("""
                    UPDATE active_jobs
                    SET job_type = ?, pid = ?, started_at = ?, updated_at = ?, metadata_json = ?
                    WHERE session_id = ?
                """, (job_type, cur_pid, now, now, meta_str, session_id))
                return True, None
            
            # Still active and within timeout
            return False, f"Job already running (type={existing['job_type']}, pid={existing['pid']}, elapsed={int(elapsed)}s)"

        # No existing job -> atomic insert
        try:
            conn.execute("""
                INSERT INTO active_jobs (session_id, job_type, pid, started_at, updated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (session_id, job_type, cur_pid, now, now, meta_str))
            return True, None
        except sqlite3.IntegrityError:
            return False, "Job lock conflict (concurrent insertion)"


def release_job_lock(session_id: str) -> bool:
    """Releases the job lock for session_id."""
    init_db()
    conn = _get_connection()
    with conn:
        cur = conn.execute("DELETE FROM active_jobs WHERE session_id = ?", (session_id,))
        return cur.rowcount > 0


def is_job_active(session_id: str, timeout_sec: float = 3600.0) -> bool:
    """Checks whether an active job is registered for session_id in SQLite."""
    init_db()
    conn = _get_connection()
    cur = conn.execute("SELECT started_at FROM active_jobs WHERE session_id = ?", (session_id,))
    row = cur.fetchone()
    if not row:
        return False
    return (time.time() - row["started_at"]) <= timeout_sec


def get_all_active_jobs() -> List[Dict[str, Any]]:
    """Returns all currently registered active jobs."""
    init_db()
    conn = _get_connection()
    cur = conn.execute("SELECT session_id, job_type, pid, started_at, updated_at, metadata_json FROM active_jobs")
    jobs = []
    now = time.time()
    for r in cur.fetchall():
        jobs.append({
            "session_id": r["session_id"],
            "job_type": r["job_type"],
            "pid": r["pid"],
            "started_at": r["started_at"],
            "elapsed_sec": round(now - r["started_at"], 1),
            "metadata": json.loads(r["metadata_json"] or "{}")
        })
    return jobs


# ---------------------------------------------------------------------------
# Direct Activity Telemetry Logging
# ---------------------------------------------------------------------------

def log_direct_activity_start(
    call_id: str,
    session_id: Optional[str],
    model: str,
    thinking_level: str,
    prompt: str,
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Logs the start of an API call in SQLite."""
    init_db()
    conn = _get_connection()
    now = time.time()
    prompt_prev = (prompt or "")[:200]
    data_str = json.dumps(metadata or {}, ensure_ascii=False)

    with conn:
        conn.execute("""
            INSERT INTO direct_activity (
                call_id, session_id, model, thinking_level, status,
                prompt_preview, started_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(call_id) DO UPDATE SET
                status = excluded.status,
                started_at = excluded.started_at;
        """, (call_id, session_id, model, thinking_level, "RUNNING", prompt_prev, now, data_str))


def log_direct_activity_finish(
    call_id: str,
    status: str,
    prompt_tokens: int = 0,
    candidate_tokens: int = 0,
    thoughts_tokens: int = 0,
    cached_tokens: int = 0,
    total_tokens: int = 0,
    cost_usd: float = 0.0,
    extra_data: Optional[Dict[str, Any]] = None
) -> None:
    """Logs completion of an API call with token and cost breakdown in SQLite."""
    init_db()
    conn = _get_connection()
    now = time.time()
    extra_str = json.dumps(extra_data or {}, ensure_ascii=False)

    with conn:
        conn.execute("""
            UPDATE direct_activity
            SET status = ?, finished_at = ?, prompt_tokens = ?, candidate_tokens = ?,
                thoughts_tokens = ?, cached_tokens = ?, total_tokens = ?, cost_usd = ?,
                data_json = ?
            WHERE call_id = ?
        """, (
            status, now, prompt_tokens, candidate_tokens,
            thoughts_tokens, cached_tokens, total_tokens, cost_usd,
            extra_str, call_id
        ))
