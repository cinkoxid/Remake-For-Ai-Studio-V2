# -*- coding: utf-8 -*-
"""
VertexCacheLog.py - 512 KB circular token & context caching usage logger.
Emits VS Code Vertex AI extension-style log lines:
  YYYY-MM-DD HH:MM:SS.mmm [info] <model>: <prompt> prompt (<cached> cached), <completion> completion | ...
Automatically trims oldest lines from the top once the log exceeds 512 KB (524,288 bytes).
"""

import os
import re
import sys
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexAtomicStore as vas

CONFIG_DIR = vas.resolve_config_dir(__file__)
CACHE_LOG_FILE = os.path.join(CONFIG_DIR, "vertex_cache_usage.log")
MAX_LOG_BYTES = 512 * 1024  # 512 KB hard cap

_LOG_LOCK = threading.Lock()

_LINE_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\s+"
    r"\[(?P<level>[^\]]+)\]\s+"
    r"(?P<model>[^:]+):\s+"
    r"(?P<prompt>\d+)\s+prompt\s+\((?P<cached>\d+)\s+cached\),\s+"
    r"(?P<completion>\d+)\s+completion"
    r"(?:\s*\|\s*(?P<meta>.*))?$"
)


def _sanitize_meta_val(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[\r\n|]+", " ", str(val)).strip()[:120]


def _trim_to_max_bytes(raw_bytes: bytes, max_bytes: int = MAX_LOG_BYTES) -> bytes:
    if len(raw_bytes) <= max_bytes:
        return raw_bytes
    tail = raw_bytes[-max_bytes:]
    nl_idx = tail.find(b"\n")
    if nl_idx != -1 and nl_idx + 1 < len(tail):
        return tail[nl_idx + 1:]
    # Single line larger than max_bytes fallback: decode safely from UTF-8 boundary
    return tail.decode("utf-8", errors="ignore").encode("utf-8")


def append_cache_log(
    model: str,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    process_id: Optional[str] = None,
    step_name: Optional[str] = None,
    engine: str = "vertex",
    cost_usd: float = 0.0,
    uncached_cost_usd: float = 0.0,
    saved_usd: float = 0.0,
    log_file: Optional[str] = None,
    max_bytes: int = MAX_LOG_BYTES,
) -> str:
    target_file = log_file or CACHE_LOG_FILE
    os.makedirs(os.path.dirname(target_file), exist_ok=True)

    now = datetime.now()
    ts_str = now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"
    p_tok = max(0, int(prompt_tokens or 0))
    ca_tok = min(p_tok, max(0, int(cached_tokens or 0)))
    comp_tok = max(0, int(completion_tokens or 0))
    m_clean = _sanitize_meta_val(model) or "unknown"

    core_line = f"{ts_str} [info] {m_clean}: {p_tok} prompt ({ca_tok} cached), {comp_tok} completion"
    meta_parts = []
    proc_clean = _sanitize_meta_val(process_id)
    step_clean = _sanitize_meta_val(step_name)
    eng_clean = _sanitize_meta_val(engine) or "vertex"
    if proc_clean:
        meta_parts.append(f"proc={proc_clean}")
    if step_clean:
        meta_parts.append(f"step={step_clean}")
    meta_parts.append(f"engine={eng_clean}")
    meta_parts.append(f"cost=${float(cost_usd or 0.0):.6f}")
    meta_parts.append(f"uncached=${float(uncached_cost_usd or 0.0):.6f}")
    meta_parts.append(f"saved=${float(saved_usd or 0.0):.6f}")

    full_line = f"{core_line} | {' | '.join(meta_parts)}\n"
    new_bytes = full_line.encode("utf-8")

    with _LOG_LOCK:
        existing = b""
        if os.path.exists(target_file):
            try:
                with open(target_file, "rb") as f:
                    existing = f.read()
            except Exception:
                existing = b""

        combined = existing + new_bytes
        if len(combined) > max_bytes:
            trimmed = _trim_to_max_bytes(combined, max_bytes=max_bytes)
            tmp_path = f"{target_file}.tmp_{os.getpid()}_{threading.get_ident()}"
            with open(tmp_path, "wb") as tf:
                tf.write(trimmed)
            os.replace(tmp_path, target_file)
        else:
            with open(target_file, "ab") as f:
                f.write(new_bytes)

    return full_line.rstrip("\n")


def _parse_log_line(raw_line: str) -> Optional[Dict[str, Any]]:
    line = raw_line.strip()
    if not line:
        return None
    m = _LINE_RE.match(line)
    if not m:
        return None
    meta_dict: Dict[str, str] = {}
    meta_str = m.group("meta") or ""
    for part in meta_str.split("|"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            meta_dict[k.strip()] = v.strip()

    def _parse_usd(val: Optional[str]) -> float:
        if not val:
            return 0.0
        try:
            return float(val.replace("$", "").strip())
        except Exception:
            return 0.0

    prompt_t = int(m.group("prompt"))
    cached_t = int(m.group("cached"))
    completion_t = int(m.group("completion"))
    hit_pct = round((cached_t / prompt_t) * 100.0, 1) if prompt_t > 0 else 0.0

    core_display = (
        f"{m.group('timestamp')} [{m.group('level')}] {m.group('model')}: "
        f"{prompt_t} prompt ({cached_t} cached), {completion_t} completion"
    )

    return {
        "timestamp": m.group("timestamp"),
        "level": m.group("level"),
        "model": m.group("model").strip(),
        "prompt_tokens": prompt_t,
        "cached_tokens": cached_t,
        "completion_tokens": completion_t,
        "cache_hit_pct": hit_pct,
        "process_id": meta_dict.get("proc", "general"),
        "step_name": meta_dict.get("step", ""),
        "engine": meta_dict.get("engine", "vertex"),
        "cost_usd": _parse_usd(meta_dict.get("cost")),
        "uncached_cost_usd": _parse_usd(meta_dict.get("uncached")),
        "saved_usd": _parse_usd(meta_dict.get("saved")),
        "display_line": core_display,
        "raw_line": line,
    }


def read_cache_log(
    process_id: Optional[str] = None,
    limit: int = 300,
    log_file: Optional[str] = None,
    max_bytes: int = MAX_LOG_BYTES,
) -> Dict[str, Any]:
    target_file = log_file or CACHE_LOG_FILE
    entries: List[Dict[str, Any]] = []
    file_size = 0
    processes_seen: Dict[str, int] = {}

    with _LOG_LOCK:
        if os.path.exists(target_file):
            try:
                file_size = os.path.getsize(target_file)
                with open(target_file, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
            except Exception:
                lines = []
        else:
            lines = []

    for ln in lines:
        parsed = _parse_log_line(ln)
        if not parsed:
            continue
        pid = parsed["process_id"] or "general"
        processes_seen[pid] = processes_seen.get(pid, 0) + 1
        if process_id and process_id not in ("all", "") and pid != process_id:
            continue
        entries.append(parsed)

    total_prompt = sum(e["prompt_tokens"] for e in entries)
    total_cached = sum(e["cached_tokens"] for e in entries)
    total_completion = sum(e["completion_tokens"] for e in entries)
    actual_cost = round(sum(e["cost_usd"] for e in entries), 6)
    uncached_cost = round(sum(e["uncached_cost_usd"] for e in entries), 6)
    savings = round(sum(e["saved_usd"] for e in entries), 6)
    hit_pct = round((total_cached / total_prompt) * 100.0, 1) if total_prompt > 0 else 0.0

    bounded = entries[-max(1, int(limit or 300)):] if entries else []
    proc_list = [
        {"process_id": k, "calls": v}
        for k, v in sorted(processes_seen.items(), key=lambda kv: kv[0])
    ]

    return {
        "entries": bounded,
        "total_matching": len(entries),
        "summary": {
            "calls": len(entries),
            "prompt_tokens": total_prompt,
            "cached_tokens": total_cached,
            "completion_tokens": total_completion,
            "cache_hit_pct": hit_pct,
            "actual_cost_usd": actual_cost,
            "uncached_cost_usd": uncached_cost,
            "savings_usd": savings,
        },
        "file_size_bytes": file_size,
        "file_size_kb": round(file_size / 1024.0, 2),
        "max_size_bytes": max_bytes,
        "max_size_kb": round(max_bytes / 1024.0, 1),
        "usage_pct": round((file_size / max_bytes) * 100.0, 1) if max_bytes > 0 else 0.0,
        "processes": proc_list,
    }


def clear_cache_log(log_file: Optional[str] = None) -> Dict[str, Any]:
    target_file = log_file or CACHE_LOG_FILE
    with _LOG_LOCK:
        if os.path.exists(target_file):
            with open(target_file, "wb") as f:
                f.write(b"")
    return {"success": True, "file_size_bytes": 0}
