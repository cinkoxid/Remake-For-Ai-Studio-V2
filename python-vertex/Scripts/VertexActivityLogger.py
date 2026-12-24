"""
VertexActivityLogger.py - Val?s idej? telemetria ?s aktivit?snapl?z? motor.
Tranzakci?s z?rol?ssal (VertexAtomicStore), 300 ms debounced streaming aggreg?ci?val,
psutil alap? ?rva-folyamat detekt?l?ssal ?s Hot/Cold adatt?rol?s sz?tv?laszt?ssal.
"""

import os
import sys
import copy
import time
import threading
from datetime import datetime
from typing import Dict, Any, Optional, List

try:
    import psutil
except Exception:
    psutil = None

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexAtomicStore as vas
try:
    import VertexStateManager as state_manager
except ImportError:
    state_manager = None

CONFIG_DIR = vas.resolve_config_dir(__file__)
ACTIVITY_FILE = os.path.join(CONFIG_DIR, "vertex_direct_activity.json")
_store = vas.get_store(ACTIVITY_FILE)

DIRECT_CALL_TIMEOUT_SEC = 2700  # 45 perc
CHAINED_CALL_MAX_TIMEOUT_SEC = 5400  # 90 perc
ACTIVE_PROMPT_MAX_CHARS = 8000
RECENT_TEXT_MAX_CHARS = 12000

# Mem?riabeli metaadat-t?rol? a teljes v?gatlan promptokhoz a Cold Storage archiv?l?sig
_LOCAL_META_LOCK = threading.Lock()
_LOCAL_CALL_META: Dict[str, Dict[str, Any]] = {}

_KILLED_CALL_IDS_LOCK = threading.Lock()
_KILLED_CALL_IDS: set = set()


def mark_call_killed(call_id: str) -> None:
    if not call_id:
        return
    with _KILLED_CALL_IDS_LOCK:
        if len(_KILLED_CALL_IDS) > 500:
            _KILLED_CALL_IDS.clear()
        _KILLED_CALL_IDS.add(str(call_id))


def is_call_killed(call_id: str) -> bool:
    if not call_id:
        return False
    with _KILLED_CALL_IDS_LOCK:
        return str(call_id) in _KILLED_CALL_IDS


def _default_activity() -> Dict[str, Any]:
    return {
        "active_call": None,
        "active_calls": {},
        "recent_calls": []
    }


def _is_owner_process_dead(call_meta: Dict[str, Any]) -> bool:
    if not psutil:
        return False
    pid = call_meta.get("pid")
    if not pid or not isinstance(pid, int):
        return False
    saved_ctime = call_meta.get("pid_create_time")
    try:
        proc = psutil.Process(pid)
        if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
            return True
        if saved_ctime and abs(proc.create_time() - float(saved_ctime)) > 2.0:
            return True  # A PID ?jrahasznos?t?sra ker?lt egy m?sik folyamat ?ltal
        return False
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return True


def _sweep_stale_calls_in_place(d: Dict[str, Any]) -> bool:
    active_calls = d.setdefault("active_calls", {})
    if not active_calls and d.get("active_call"):
        cid = d["active_call"].get("call_id", "default")
        active_calls[cid] = d["active_call"]

    now_ts = time.time()
    modified = False

    for cid, c in list(active_calls.items()):
        start_ts = c.get("start_timestamp", 0)
        if not start_ts:
            continue

        elapsed = now_ts - start_ts
        is_waiting = c.get("is_waiting", False) or bool(c.get("waiting_for"))

        has_active_peer = any(
            other_cid != cid and
            other_c.get("status") == "RUNNING" and
            (now_ts - other_c.get("start_timestamp", 0) < DIRECT_CALL_TIMEOUT_SEC)
            for other_cid, other_c in active_calls.items()
        )

        effective_timeout = CHAINED_CALL_MAX_TIMEOUT_SEC if (is_waiting or has_active_peer) else DIRECT_CALL_TIMEOUT_SEC

        # 1. Ellen?rizz?k, hogy a h?v? folyamat id?k?zben ?sszeomlott-e
        if _is_owner_process_dead(c):
            c["status"] = "ORPHANED_CRASH"
            c["elapsed_sec"] = round(elapsed, 2)
            c["answer_text"] = "[MEGSZAKADT: A h?v? folyamat v?ratlanul le?llt vagy ?sszeomlott.]"
            d.setdefault("recent_calls", []).insert(0, copy.deepcopy(c))
            del active_calls[cid]
            modified = True
            continue

        # 2. Id?t?ll?p?s ellen?rz?se
        if elapsed > effective_timeout:
            c["status"] = "TIMEOUT"
            c["elapsed_sec"] = round(elapsed, 2)
            reason = "90 perces kooperativ lanc timeout" if (is_waiting or has_active_peer) else "45 perces inaktivitasi timeout"
            c["answer_text"] = f"[IDOTULLEPES: A hivas {reason} miatt lezarasra kerult.]"
            d.setdefault("recent_calls", []).insert(0, copy.deepcopy(c))
            del active_calls[cid]
            modified = True

    if len(d.get("recent_calls", [])) > 40:
        d["recent_calls"] = d["recent_calls"][:40]

    d["active_call"] = list(active_calls.values())[-1] if active_calls else None
    return modified


def get_activity_data() -> Dict[str, Any]:
    def _read_and_sweep(d: Dict[str, Any]) -> bool:
        return _sweep_stale_calls_in_place(d)
    return _store.transact(_read_and_sweep, _default_activity)


def save_activity_data(data: Dict[str, Any]) -> None:
    def _overwrite(state: Dict[str, Any]) -> bool:
        state.clear()
        state.update(copy.deepcopy(data))
        return True
    _store.transact(_overwrite, _default_activity)


def start_direct_call(
    call_id: str,
    model: str,
    thinking_level: str,
    prompt: str,
    system_instruction: str = "",
    injected_skills: Optional[List[Dict[str, Any]]] = None,
    grounding_files: Optional[List[str]] = None,
    conversation_id: Optional[str] = None,
    turns_count: int = 0
) -> None:
    now_dt = datetime.now()
    prompt_str = str(prompt or "")
    preview = prompt_str[:300] + ("..." if len(prompt_str) > 300 else "")

    pid = os.getpid()
    pid_ctime = None
    if psutil:
        try:
            pid_ctime = psutil.Process(pid).create_time()
        except Exception:
            pass

    # Mentj?k a teljes v?gatlan promptot a mem?riabeli meta-t?rol?ba a Cold Storage archiv?l?sig
    with _LOCAL_META_LOCK:
        _LOCAL_CALL_META[call_id] = {
            "prompt_full": prompt_str,
            "system_instruction": str(system_instruction or ""),
            "created_at": time.time()
        }
        # Tiszti?s ha t?l nagyra n?ne
        if len(_LOCAL_CALL_META) > 60:
            oldest_key = min(_LOCAL_CALL_META.keys(), key=lambda k: _LOCAL_CALL_META[k].get("created_at", 0))
            del _LOCAL_CALL_META[oldest_key]

    clean_files = []
    for gf in (grounding_files or []):
        if gf and str(gf).strip():
            clean_files.append(os.path.normpath(str(gf).strip().strip('"').strip("'")))

    call_record = {
        "call_id": call_id,
        "pid": pid,
        "pid_create_time": pid_ctime,
        "timestamp": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "start_timestamp": time.time(),
        "last_heartbeat": time.time(),
        "model": model,
        "thinking_level": thinking_level,
        "status": "RUNNING",
        "is_waiting": False,
        "waiting_for": None,
        "prompt_preview": preview,
        "prompt_full": prompt_str[:ACTIVE_PROMPT_MAX_CHARS],
        "system_instruction": (system_instruction or "")[:ACTIVE_PROMPT_MAX_CHARS],
        "injected_skills": copy.deepcopy(injected_skills or []),
        "grounding_files": clean_files,
        "conversation_id": conversation_id or "unknown",
        "turns_count": turns_count,
        "live_thought": "",
        "live_answer": ""
    }

    def _mutate(d: Dict[str, Any]) -> bool:
        _sweep_stale_calls_in_place(d)
        active_calls = d.setdefault("active_calls", {})
        active_calls[call_id] = call_record
        d["active_call"] = call_record
        return True

    _store.transact(_mutate, _default_activity)

    if state_manager:
        try:
            state_manager.log_direct_activity_start(
                call_id=call_id,
                session_id=conversation_id,
                model=model,
                thinking_level=thinking_level,
                prompt=prompt,
                metadata={"grounding_files": clean_files, "turns_count": turns_count}
            )
        except Exception:
            pass


def set_call_waiting(call_id: str, is_waiting: bool = True, waiting_for: Optional[str] = None) -> None:
    def _mutate(d: Dict[str, Any]) -> bool:
        active_calls = d.setdefault("active_calls", {})
        target = active_calls.get(call_id) or (d.get("active_call") if d.get("active_call", {}).get("call_id") == call_id else None)
        if target:
            target["is_waiting"] = bool(is_waiting)
            target["waiting_for"] = str(waiting_for).strip() if (is_waiting and waiting_for) else None
            target["last_heartbeat"] = time.time()
            return True
        return False
    _store.transact(_mutate, _default_activity)


def update_live_thought(
    call_id: str,
    thought_chunk: str = "",
    answer_chunk: str = "",
    live_thought: Optional[str] = None,
    live_answer: Optional[str] = None
) -> None:
    def _mutate(d: Dict[str, Any]) -> bool:
        active_calls = d.setdefault("active_calls", {})
        target = active_calls.get(call_id) or (d.get("active_call") if d.get("active_call", {}).get("call_id") == call_id else None)
        if target:
            target["last_heartbeat"] = time.time()
            if live_thought is not None:
                target["live_thought"] = str(live_thought)[-RECENT_TEXT_MAX_CHARS:]
            elif thought_chunk:
                cur_th = target.get("live_thought", "")
                target["live_thought"] = (cur_th + str(thought_chunk))[-RECENT_TEXT_MAX_CHARS:]

            if live_answer is not None:
                target["live_answer"] = str(live_answer)[-RECENT_TEXT_MAX_CHARS:]
            elif answer_chunk:
                cur_ans = target.get("live_answer", "")
                target["live_answer"] = (cur_ans + str(answer_chunk))[-RECENT_TEXT_MAX_CHARS:]
            return True
        return False
    _store.transact(_mutate, _default_activity)


class StreamThoughtAggregator:
    """
    300 ms debounced streaming aggreg?tor:
    Megakad?lyozza az O(N^2) lemez-I/O vihart streaming h?v?sok alatt.
    A mem?ri?ban gy?jti a chunkokat, ?s csak id?k?z?nk?nt vagy force_flush-ra ?r lemezre.
    """
    def __init__(self, call_id: str, debounce_ms: float = 300.0, auto_flush: bool = True):
        self.call_id = call_id
        self.debounce_sec = max(0.05, debounce_ms / 1000.0)
        self.auto_flush = auto_flush
        self._lock = threading.Lock()
        self._thought_chunks: List[str] = []
        self._answer_chunks: List[str] = []
        self._pending_thought_delta: List[str] = []
        self._pending_answer_delta: List[str] = []
        self._last_flush_ts = time.time()

    def append_thought(self, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            self._thought_chunks.append(delta)
            self._pending_thought_delta.append(delta)
        if self.auto_flush and self.should_flush():
            self.flush(force=False)

    def append_answer(self, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            self._answer_chunks.append(delta)
            self._pending_answer_delta.append(delta)
        if self.auto_flush and self.should_flush():
            self.flush(force=False)

    def should_flush(self) -> bool:
        with self._lock:
            if not self._pending_thought_delta and not self._pending_answer_delta:
                return False
            return (time.time() - self._last_flush_ts) >= self.debounce_sec

    @property
    def thought_text(self) -> str:
        with self._lock:
            return "".join(self._thought_chunks).strip()

    @property
    def answer_text(self) -> str:
        with self._lock:
            return "".join(self._answer_chunks).strip()

    def flush(self, force: bool = False) -> None:
        with self._lock:
            now = time.time()
            if not force and (now - self._last_flush_ts) < self.debounce_sec:
                return
            if not self._pending_thought_delta and not self._pending_answer_delta and not force:
                return

            th_delta = "".join(self._pending_thought_delta)
            ans_delta = "".join(self._pending_answer_delta)
            self._pending_thought_delta.clear()
            self._pending_answer_delta.clear()
            self._last_flush_ts = now

        if th_delta or ans_delta:
            update_live_thought(self.call_id, th_delta, ans_delta)


def finish_direct_call(
    call_id: str,
    elapsed_sec: float,
    thought_text: str,
    answer_text: str,
    prompt_tokens: int,
    candidate_tokens: int,
    total_tokens: int,
    cost_usd: float,
    status: str = "COMPLETED"
) -> None:
    now_dt = datetime.now()
    saved_meta = {}
    with _LOCAL_META_LOCK:
        saved_meta = _LOCAL_CALL_META.pop(call_id, {})

    completed_record: Dict[str, Any] = {}

    def _mutate(d: Dict[str, Any]) -> bool:
        _sweep_stale_calls_in_place(d)
        active_calls = d.setdefault("active_calls", {})
        active = active_calls.pop(call_id, None) or d.get("active_call") or {}

        prompt_full = saved_meta.get("prompt_full") or active.get("prompt_full", "")
        system_instruction = saved_meta.get("system_instruction") or active.get("system_instruction", "")

        record = {
            "call_id": call_id,
            "timestamp": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "model": active.get("model", "unknown"),
            "thinking_level": active.get("thinking_level", "HIGH"),
            "elapsed_sec": round(float(elapsed_sec or 0.0), 2),
            "status": status,
            "prompt_preview": active.get("prompt_preview", ""),
            "prompt_full": prompt_full[:RECENT_TEXT_MAX_CHARS],
            "system_instruction": system_instruction[:RECENT_TEXT_MAX_CHARS],
            "injected_skills": active.get("injected_skills", []),
            "injected_skills_count": len(active.get("injected_skills", [])),
            "thought_text": (thought_text or "")[:RECENT_TEXT_MAX_CHARS],
            "answer_text": (answer_text or "")[:RECENT_TEXT_MAX_CHARS],
            "tokens": {
                "prompt": int(prompt_tokens or 0),
                "candidate": int(candidate_tokens or 0),
                "total": int(total_tokens or 0)
            },
            "cost_usd": round(float(cost_usd or 0.0), 6),
            "conversation_id": active.get("conversation_id", "unknown"),
            "grounding_files": active.get("grounding_files", []),
            "grounding_files_count": len(active.get("grounding_files", [])),
            "turns_count": active.get("turns_count", 0),
            "context_window_max": 2_000_000,
            "context_window_pct": round((total_tokens / 2_000_000) * 100, 3) if total_tokens else 0.0
        }

        recent = d.setdefault("recent_calls", [])
        recent.insert(0, record)
        if len(recent) > 40:
            d["recent_calls"] = recent[:40]

        d["active_call"] = list(active_calls.values())[-1] if active_calls else None
        completed_record.update(record)
        completed_record["_full_prompt"] = prompt_full
        completed_record["_full_sys"] = system_instruction
        completed_record["_full_thought"] = thought_text or ""
        completed_record["_full_answer"] = answer_text or ""
        return True

    _store.transact(_mutate, _default_activity)

    if state_manager:
        try:
            state_manager.log_direct_activity_finish(
                call_id=call_id,
                status=status,
                prompt_tokens=int(prompt_tokens or 0),
                candidate_tokens=int(candidate_tokens or 0),
                total_tokens=int(total_tokens or 0),
                cost_usd=float(cost_usd or 0.0)
            )
        except Exception:
            pass

    # 2. Cold Storage: Lass? VertexSessionCache payload ment?s a z?ron K?V?L
    try:
        import VertexSessionCache as vsc
        vsc.save_call_context_payload(
            call_id=call_id,
            conversation_id=completed_record.get("conversation_id", "unknown"),
            model=completed_record.get("model", "unknown"),
            thinking_level=completed_record.get("thinking_level", "HIGH"),
            system_instruction=completed_record.get("_full_sys", ""),
            injected_skills=completed_record.get("injected_skills", []),
            grounding_files=completed_record.get("grounding_files", []),
            session_knowledge=vsc.load_session_knowledge(completed_record.get("conversation_id", "unknown")),
            chat_history_turns=vsc.extract_transcript_history(completed_record.get("conversation_id", "unknown")),
            current_prompt=completed_record.get("_full_prompt", ""),
            thought_text=completed_record.get("_full_thought", ""),
            answer_text=completed_record.get("_full_answer", ""),
            tokens=completed_record.get("tokens"),
            cost_usd=completed_record.get("cost_usd", 0.0),
            status=status
        )
    except Exception as e:
        sys.stderr.write(f"[VertexActivityLogger] Cold Storage mentesi figyelmeztetes: {e}\n")
        sys.stderr.flush()


# Visszafel? kompatibilit?si modul-alias
act_logger = sys.modules[__name__]
