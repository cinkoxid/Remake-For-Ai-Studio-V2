"""
VertexBillingTracker.py - Magas precizit?s? GCP $300 keret- ?s tokenk?vet? motor.
K?tszint? tranzakci?s z?rol?ssal (VertexAtomicStore), Decimal pontoss?ggal,
Thoughts ?s Cache kedvezm?ny kezel?ssel.
"""

import os
import sys
import copy
import json
import time
import sqlite3
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexAtomicStore as vas
try:
    import VertexModelRegistry as registry
except ImportError:
    registry = None
try:
    import VertexCacheLog as cache_log
except ImportError:
    cache_log = None

CONFIG_DIR = vas.resolve_config_dir(__file__)
TRACKER_FILE = os.path.join(CONFIG_DIR, "vertex_billing_tracker.json")
CACHE_INDEX_FILE = os.path.join(CONFIG_DIR, "vertex_call_cache_index.json")
STUDIO_QUOTA_FILE = os.path.join(CONFIG_DIR, "ai_studio_quota.json")
_store = vas.get_store(TRACKER_FILE)
_cache_index_store = vas.get_store(CACHE_INDEX_FILE)
_quota_store = vas.get_store(STUDIO_QUOTA_FILE)

# AI Studio limits vary by project and usage tier; only locally observed usage is authoritative here.
STUDIO_TRACKED_MODELS = (
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-argon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
)


def _pacific_now(utc_now: Optional[datetime] = None) -> datetime:
    current = utc_now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)

    def _nth_sunday(year: int, month: int, nth: int) -> datetime:
        first = datetime(year, month, 1)
        first_sunday = 1 + ((6 - first.weekday()) % 7)
        return datetime(year, month, first_sunday + (nth - 1) * 7)

    dst_start = _nth_sunday(current.year, 3, 2).replace(hour=10, tzinfo=timezone.utc)
    dst_end = _nth_sunday(current.year, 11, 1).replace(hour=9, tzinfo=timezone.utc)
    is_dst = dst_start <= current < dst_end
    pacific_tz = timezone(timedelta(hours=-7 if is_dst else -8), "PDT" if is_dst else "PST")
    return current.astimezone(pacific_tz)


def _default_quota_state() -> Dict[str, Any]:
    today_pt = _pacific_now().strftime("%Y-%m-%d")
    return {
        "date_pt": today_pt,
        "models": {
            model: {"calls_today": 0, "recent_calls_timestamps": []}
            for model in STUDIO_TRACKED_MODELS
        },
        "total_calls_today": 0,
        "rate_limit_exceeded": False,
        "last_rate_limit_model": None,
        "last_rate_limit_at_pt": None,
    }


def get_studio_quota_status() -> Dict[str, Any]:
    state = _quota_store.read(_default_quota_state)
    now_pt = _pacific_now()
    today_pt = now_pt.strftime("%Y-%m-%d")
    if state.get("date_pt") != today_pt:
        def _reset(s: Dict[str, Any]) -> bool:
            s.clear()
            s.update(_default_quota_state())
            return True
        _quota_store.transact(_reset, _default_quota_state)
        state = _quota_store.read(_default_quota_state)

    now_ts = time.time()
    models_data = state.get("models", {})
    res_models = {}
    for model in STUDIO_TRACKED_MODELS:
        model_info = models_data.get(model, {})
        recent_ts = [
            stamp for stamp in model_info.get("recent_calls_timestamps", [])
            if (now_ts - stamp) < 60.0
        ]
        res_models[model] = {
            "used_today": int(model_info.get("calls_today", 0)),
            "remaining_today": None,
            "limit_rpd": None,
            "percent_used": None,
            "current_rpm": len(recent_ts),
            "limit_rpm": None,
        }

    tomorrow_pt = (now_pt + timedelta(days=1)).strftime("%Y-%m-%d")
    return {
        "date_pt": today_pt,
        "next_reset_pt": f"{tomorrow_pt} 00:00 PT",
        "models": res_models,
        "total_calls_today": int(state.get("total_calls_today", 0)),
        "rate_limit_exceeded": bool(state.get("rate_limit_exceeded", False)),
        "last_rate_limit_model": state.get("last_rate_limit_model"),
        "last_rate_limit_at_pt": state.get("last_rate_limit_at_pt"),
        "limits_source": "AI Studio rate limits page",
        "limits_note": "Limits vary by project and usage tier; this counter tracks only calls made through PythonVertex.",
    }


def is_studio_quota_exhausted(model: Optional[str] = None) -> bool:
    # Project-specific limits are unavailable here; local counts cannot establish exhaustion.
    return False


def record_studio_call(model: str, prompt_tokens: int = 0, candidate_tokens: int = 0) -> Dict[str, Any]:
    m_clean = normalize_model_name(model)
    tracked_model = m_clean if m_clean in STUDIO_TRACKED_MODELS else model

    def _update_quota(state: Dict[str, Any]) -> bool:
        today_pt = _pacific_now().strftime("%Y-%m-%d")
        if state.get("date_pt") != today_pt:
            state.clear()
            state.update(_default_quota_state())

        now_ts = time.time()
        models = state.setdefault("models", {})
        model_entry = models.setdefault(tracked_model, {"calls_today": 0, "recent_calls_timestamps": []})
        model_entry["calls_today"] = int(model_entry.get("calls_today", 0)) + 1
        state["total_calls_today"] = int(state.get("total_calls_today", 0)) + 1
        recent = [
            stamp for stamp in model_entry.get("recent_calls_timestamps", [])
            if (now_ts - stamp) < 60.0
        ]
        recent.append(now_ts)
        model_entry["recent_calls_timestamps"] = recent
        return True

    _quota_store.transact(_update_quota, _default_quota_state)
    return get_studio_quota_status()


def record_studio_rate_limit_error(model: str) -> Dict[str, Any]:
    def _record(state: Dict[str, Any]) -> bool:
        now_pt = _pacific_now()
        if state.get("date_pt") != now_pt.strftime("%Y-%m-%d"):
            state.clear()
            state.update(_default_quota_state())
        state["rate_limit_exceeded"] = True
        state["last_rate_limit_model"] = normalize_model_name(model)
        state["last_rate_limit_at_pt"] = now_pt.strftime("%Y-%m-%d %H:%M:%S PT")
        return True

    _quota_store.transact(_record, _default_quota_state)
    return get_studio_quota_status()

# Official Vertex AI Model Garden Global pricing (USD per 1M tokens) - bridged from VertexModelRegistry
PRICING_PER_MILLION: Dict[str, Dict[str, Decimal]] = {
    "gemini-4-carbon": {"prompt": Decimal("4.00"), "candidate": Decimal("20.00"), "cached": Decimal("0.20")},
    "gemini-4-argon": {"prompt": Decimal("4.00"), "candidate": Decimal("20.00"), "cached": Decimal("0.20")},
    "gemini-4-neon": {"prompt": Decimal("3.00"), "candidate": Decimal("15.00"), "cached": Decimal("0.15")},
    "gemini-4-hydrogen": {"prompt": Decimal("1.50"), "candidate": Decimal("7.50"), "cached": Decimal("0.075")},
    "gemini-3.8-flash": {"prompt": Decimal("0.75"), "candidate": Decimal("3.75"), "cached": Decimal("0.075")},
    "gemini-3.7-flash": {"prompt": Decimal("0.75"), "candidate": Decimal("3.75"), "cached": Decimal("0.075")},
    "gemini-3.6-flash": {"prompt": Decimal("0.75"), "candidate": Decimal("3.75"), "cached": Decimal("0.075")},
    "gemini-3.5-flash": {"prompt": Decimal("0.75"), "candidate": Decimal("3.75"), "cached": Decimal("0.075")},
    "gemini-3.5-flash-lite": {"prompt": Decimal("0.30"), "candidate": Decimal("2.50"), "cached": Decimal("0.03")},
    "gemini-3.1-flash-lite": {"prompt": Decimal("0.25"), "candidate": Decimal("1.50"), "cached": Decimal("0.025")},
    "gemma-4-26b-a4b-it": {"prompt": Decimal("0.20"), "candidate": Decimal("0.60"), "cached": Decimal("0.20")},
    "gemini-3.1-pro-preview": {"prompt": Decimal("2.00"), "candidate": Decimal("12.00"), "cached": Decimal("0.20")},
    "gemini-decision-1": {"prompt": Decimal("0.10"), "candidate": Decimal("0.00"), "cached": Decimal("0.00")},
    "gemini-embedding-2": {"prompt": Decimal("0.20"), "candidate": Decimal("0.20"), "cached": Decimal("0.04")},
    "gemini-2.5-flash-image": {"prompt": Decimal("0.30"), "candidate": Decimal("2.50"), "cached": Decimal("0.03")},
    "gemini-2.5-flash": {"prompt": Decimal("0.30"), "candidate": Decimal("2.50"), "cached": Decimal("0.03")},
    "gemini-2.5-pro": {"prompt": Decimal("1.25"), "candidate": Decimal("10.00"), "cached": Decimal("0.125")},
    "text-embedding-004": {"prompt": Decimal("0.025"), "candidate": Decimal("0.025"), "cached": Decimal("0.005")},
    "gemini-embedding-001": {"prompt": Decimal("0.15"), "candidate": Decimal("0.15"), "cached": Decimal("0.03")},
}

DEFAULT_PRICING = {"prompt": Decimal("0.50"), "candidate": Decimal("2.00"), "cached": Decimal("0.125")}
ONE_MILLION = Decimal("1000000")
D_ZERO = Decimal("0")


def _get_effective_rates(m_clean: str, prompt_tokens: int = 0) -> Dict[str, Decimal]:
    if registry:
        return registry.get_pricing_rates(m_clean, prompt_tokens=prompt_tokens)
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    rates = PRICING_PER_MILLION.get(m_clean, DEFAULT_PRICING)
    if m_clean in ("gemini-4-carbon", "gemini-4-argon") and today_str >= "2026-12-01":
        return {"prompt": Decimal("4.00"), "candidate": Decimal("20.00"), "cached": Decimal("0.20")}
    if m_clean in ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash") and today_str >= "2027-01-01":
        return {"prompt": Decimal("1.50"), "candidate": Decimal("7.50"), "cached": Decimal("0.15")}
    if m_clean == "gemini-3.1-pro-preview" and prompt_tokens > 200000:
        return {"prompt": Decimal("4.00"), "candidate": Decimal("18.00"), "cached": Decimal("0.40")}
    if m_clean == "gemini-2.5-pro" and prompt_tokens > 200000:
        return {"prompt": Decimal("2.50"), "candidate": Decimal("15.00"), "cached": Decimal("0.25")}
    return rates


def _default_ledger() -> Dict[str, Any]:
    now = datetime.now()
    expiration = now + timedelta(days=90)
    return {
        "initial_credit_usd": 300.00,
        "current_balance_usd": 300.00,
        "total_spend_usd": 0.00,
        "total_spend_precise_usd": "0.00000000",
        "percent_remaining": 100.00,
        "activation_date": now.strftime("%Y-%m-%d"),
        "expiration_date": expiration.strftime("%Y-%m-%d"),
        "total_calls": 0,
        "model_stats": {},
        "recent_history": []
    }


def normalize_model_name(model: str) -> str:
    m = (model or "").lower().strip()
    m = m.replace("publishers/google/models/", "").replace("models/", "")
    for known in PRICING_PER_MILLION.keys():
        if m == known or m.startswith(known):
            return known
    return m or "unknown"


def get_or_create_ledger() -> Dict[str, Any]:
    return _store.read(_default_ledger)


def save_ledger(ledger: Dict[str, Any]) -> None:
    def _overwrite(state: Dict[str, Any]) -> bool:
        state.clear()
        state.update(copy.deepcopy(ledger))
        return True
    _store.transact(_overwrite, _default_ledger)


def estimate_call_cost_usd(
    model: str,
    prompt_tokens: int,
    candidate_tokens: int,
    thoughts_tokens: int = 0,
    cached_tokens: int = 0,
    engine: Optional[str] = None,
    service_tier: Optional[str] = None,
) -> float:
    """Pure read-only cost estimator for live intermediate turn pricing (does not mutate the ledger)."""
    if str(engine).lower().strip() == "studio":
        return 0.0
    m_clean = normalize_model_name(model)
    p_tok = max(0, int(prompt_tokens or 0))
    rates = _get_effective_rates(m_clean, prompt_tokens=p_tok)
    c_tok = max(0, int(candidate_tokens or 0))
    th_tok = max(0, int(thoughts_tokens or 0))
    ca_tok = min(p_tok, max(0, int(cached_tokens or 0)))
    uncached_p = max(0, p_tok - ca_tok)
    billable_output = c_tok + th_tok
    cached_rate = rates.get("cached", rates["prompt"] * Decimal("0.25"))

    cost_prompt_uncached = (Decimal(uncached_p) / ONE_MILLION) * rates["prompt"]
    cost_prompt_cached = (Decimal(ca_tok) / ONE_MILLION) * cached_rate
    cost_output = (Decimal(billable_output) / ONE_MILLION) * rates["candidate"]

    call_cost_dec = cost_prompt_uncached + cost_prompt_cached + cost_output
    if str(service_tier or "").strip().upper() == "FLEX":
        call_cost_dec = call_cost_dec * Decimal("0.5")
    if call_cost_dec == D_ZERO and (p_tok > 0 or c_tok > 0 or th_tok > 0):
        call_cost_dec = Decimal("0.000001")
    return float(call_cost_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def record_usage(
    model: str,
    prompt_tokens: int,
    candidate_tokens: int,
    total_tokens: int,
    thoughts_tokens: int = 0,
    cached_tokens: int = 0,
    engine: Optional[str] = None,
    process_id: Optional[str] = None,
    step_name: Optional[str] = None,
    service_tier: Optional[str] = None,
) -> Dict[str, Any]:
    m_clean = normalize_model_name(model)
    p_tok = max(0, int(prompt_tokens or 0))
    rates = _get_effective_rates(m_clean, prompt_tokens=p_tok)
    c_tok = max(0, int(candidate_tokens or 0))
    th_tok = max(0, int(thoughts_tokens or 0))
    ca_tok = min(p_tok, max(0, int(cached_tokens or 0)))
    uncached_p = max(0, p_tok - ca_tok)

    billable_output = c_tok + th_tok
    cached_rate = rates.get("cached", rates["prompt"] * Decimal("0.25"))
    uncached_cost_dec = (
        (Decimal(p_tok) / ONE_MILLION) * rates["prompt"]
        + (Decimal(billable_output) / ONE_MILLION) * rates["candidate"]
    )
    uncached_cost_float = float(uncached_cost_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))

    is_studio = (str(engine).lower().strip() == "studio")
    if is_studio:
        call_cost_dec = D_ZERO
        call_cost_float = 0.0
        saved_cost_float = 0.0
        record_studio_call(m_clean, p_tok, c_tok)
    else:
        # Context Caching díjszabás (modellszintű cached ár, vagy 75% kedvezmény)
        cost_prompt_uncached = (Decimal(uncached_p) / ONE_MILLION) * rates["prompt"]
        cost_prompt_cached = (Decimal(ca_tok) / ONE_MILLION) * cached_rate
        cost_output = (Decimal(billable_output) / ONE_MILLION) * rates["candidate"]

        call_cost_dec = cost_prompt_uncached + cost_prompt_cached + cost_output
        if str(service_tier or "").strip().upper() == "FLEX":
            call_cost_dec = call_cost_dec * Decimal("0.5")

        if call_cost_dec == D_ZERO and (p_tok > 0 or c_tok > 0 or th_tok > 0):
            call_cost_dec = Decimal("0.000001")

        call_cost_float = float(call_cost_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
        saved_dec = max(D_ZERO, uncached_cost_dec - call_cost_dec)
        saved_cost_float = float(saved_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))

    result_payload: Dict[str, Any] = {}

    def _mutate(ledger: Dict[str, Any]) -> bool:
        total_calls = int(ledger.get("total_calls", 0)) + 1
        ledger["total_calls"] = total_calls

        # High-precision accumulator
        cur_spend_dec = Decimal(str(ledger.get("total_spend_precise_usd", ledger.get("total_spend_usd", 0.0))))
        new_spend_dec = cur_spend_dec + call_cost_dec
        ledger["total_spend_precise_usd"] = str(new_spend_dec.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP))

        initial_credit_dec = Decimal(str(ledger.get("initial_credit_usd", 300.0)))
        new_balance_dec = max(D_ZERO, initial_credit_dec - new_spend_dec)

        spend_disp = float(new_spend_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        balance_disp = float(new_balance_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        pct_disp = float(((new_balance_dec / initial_credit_dec) * Decimal("100")).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)) if initial_credit_dec > D_ZERO else 0.0

        ledger["total_spend_usd"] = spend_disp
        ledger["current_balance_usd"] = balance_disp
        ledger["percent_remaining"] = pct_disp

        # Model stats
        mstats = ledger.setdefault("model_stats", {})
        st = mstats.setdefault(m_clean, {"calls": 0, "prompt_tokens": 0, "candidate_tokens": 0, "thoughts_tokens": 0, "cached_tokens": 0, "total_tokens": 0, "cost_usd": 0.0})
        st["calls"] = int(st.get("calls", 0)) + 1
        st["prompt_tokens"] = int(st.get("prompt_tokens", 0)) + p_tok
        st["candidate_tokens"] = int(st.get("candidate_tokens", 0)) + c_tok
        st["thoughts_tokens"] = int(st.get("thoughts_tokens", 0)) + th_tok
        st["cached_tokens"] = int(st.get("cached_tokens", 0)) + ca_tok
        st["total_tokens"] = int(st.get("total_tokens", 0)) + (p_tok + c_tok + th_tok)
        cur_mod_cost = Decimal(str(st.get("cost_usd", 0.0))) + call_cost_dec
        st["cost_usd"] = float(cur_mod_cost.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))

        # Recent history
        history = ledger.setdefault("recent_history", [])
        history.append({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "model": m_clean,
            "engine": "studio" if is_studio else "vertex",
            "prompt_tokens": p_tok,
            "candidate_tokens": c_tok,
            "thoughts_tokens": th_tok,
            "cached_tokens": ca_tok,
            "total_tokens": (p_tok + c_tok + th_tok),
            "call_cost_usd": call_cost_float,
            "uncached_cost_usd": uncached_cost_float if not is_studio else 0.0,
            "cache_savings_usd": saved_cost_float,
            "balance_after": balance_disp
        })
        if len(history) > 50:
            history.pop(0)

        # Update cache index for VS Code Copilot lookup
        try:
            def _append_cache_idx(idx_d):
                entries = idx_d.setdefault("entries", [])
                entries.append({
                    "ts": time.time(),
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "model": m_clean,
                    "engine": "studio" if is_studio else "vertex",
                    "input": p_tok,
                    "prompt_tokens": p_tok,
                    "output": c_tok + th_tok,
                    "output_tokens": c_tok + th_tok,
                    "cached": ca_tok,
                    "cached_tokens": ca_tok,
                    "call_cost_usd": call_cost_float
                })
                if len(entries) > 2000:
                    idx_d["entries"] = entries[-2000:]
                return True
            _cache_index_store.transact(_append_cache_idx, lambda: {"entries": []})
        except Exception:
            pass

        days_left = 85
        try:
            exp_dt = datetime.strptime(str(ledger.get("expiration_date", "")), "%Y-%m-%d")
            days_left = max(0, (exp_dt - datetime.now()).days)
        except Exception:
            pass

        if is_studio:
            banner = (
                f"⚡ [Google AI Studio Free Tier (0 USD)]\n"
                f"• Model: {m_clean}\n"
                f"• Call tokens: {(p_tok + c_tok + th_tok):,} (Prompt: {p_tok:,} | Cached: {ca_tok:,} | Candidate: {c_tok:,} | Thoughts: {th_tok:,})\n"
                f"• Call cost: $0.000000 USD (Free Tier - 0 USD)\n"
                f"• GCP $300 Balance preserved: ${balance_disp:.2f} USD ({pct_disp:.2f}%)"
            )
        else:
            cache_note = f" | Saved: ${saved_cost_float:.6f}" if saved_cost_float > 0 else ""
            banner = (
                f"☁️ [GCP $300 Keret- és Tokenkövető]\n"
                f"• Modell: {m_clean}\n"
                f"• Hívás tokenjei: {(p_tok + c_tok + th_tok):,} db (Prompt: {p_tok:,} | Cached: {ca_tok:,} | Válasz: {c_tok:,} | Gondolat: {th_tok:,})\n"
                f"• Hívás becsült költsége: ${call_cost_float:.6f} USD{cache_note}\n"
                f"• Hátramaradt keret: ${balance_disp:.2f} USD ({pct_disp:.2f}%)\n"
                f"• Kredit lejárata: {ledger.get('expiration_date', 'N/A')} (~{days_left} nap van hátra)"
            )

        result_payload.update({
            "engine": "studio" if is_studio else "vertex",
            "cached_tokens": ca_tok,
            "uncached_prompt_tokens": uncached_p,
            "call_cost_usd": call_cost_float,
            "uncached_cost_usd": uncached_cost_float if not is_studio else 0.0,
            "cache_savings_usd": saved_cost_float,
            "current_balance_usd": balance_disp,
            "percent_remaining": pct_disp,
            "expiration_date": ledger.get("expiration_date", "N/A"),
            "days_left": days_left,
            "total_spend_usd": spend_disp,
            "summary_banner": banner
        })
        return True

    _store.transact(_mutate, _default_ledger)

    # Append to 512 KB circular VS Code-style cache log
    if cache_log is not None:
        try:
            default_norm = os.path.normcase(os.path.abspath(TRACKER_FILE))
            store_norm = getattr(_store, "target_path", default_norm)
            custom_log = None
            if store_norm != default_norm:
                custom_log = os.path.join(os.path.dirname(store_norm), "vertex_cache_usage.log")
            cache_log.append_cache_log(
                model=m_clean,
                prompt_tokens=p_tok,
                cached_tokens=ca_tok,
                completion_tokens=billable_output,
                process_id=process_id,
                step_name=step_name,
                engine="studio" if is_studio else "vertex",
                cost_usd=call_cost_float,
                uncached_cost_usd=uncached_cost_float if not is_studio else 0.0,
                saved_usd=saved_cost_float,
                log_file=custom_log,
            )
        except Exception:
            pass

    return result_payload


def get_billing_status_banner() -> str:
    ledger = get_or_create_ledger()
    days_left = 85
    try:
        exp_dt = datetime.strptime(str(ledger.get("expiration_date", "")), "%Y-%m-%d")
        days_left = max(0, (exp_dt - datetime.now()).days)
    except Exception:
        pass

    lines = [
        "?? [Google Cloud $300 Kredit ?llapot]",
        f"? Kezd? keret: ${float(ledger.get('initial_credit_usd', 300.0)):.2f} USD",
        f"? Eddigi ?sszes k?lt?s: ${float(ledger.get('total_spend_usd', 0.0)):.4f} USD",
        f"? Aktu?lis egyenleg: ${float(ledger.get('current_balance_usd', 300.0)):.2f} USD ({float(ledger.get('percent_remaining', 100.0)):.2f}%)",
        f"? Lej?rat d?tuma: {ledger.get('expiration_date', 'N/A')} (~{days_left} nap)",
        f"? ?sszes v?grehajtott modellh?v?s: {ledger.get('total_calls', 0)} db",
        "? Modellek szerinti bont?s:"
    ]
    for m, st in ledger.get("model_stats", {}).items():
        lines.append(f"   - {m}: {st.get('calls', 0)} h?v?s | {st.get('total_tokens', 0):,} token | ${float(st.get('cost_usd', 0.0)):.4f}")

    return "\n".join(lines)


def update_balance_baseline(actual_balance_usd: float, expiration_date: Optional[str] = None) -> Dict[str, Any]:
    actual_dec = Decimal(str(actual_balance_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    result_payload: Dict[str, Any] = {}

    def _mutate(ledger: Dict[str, Any]) -> bool:
        initial_dec = Decimal(str(ledger.get("initial_credit_usd", 300.0)))
        spend_dec = max(D_ZERO, initial_dec - actual_dec)
        pct_dec = ((actual_dec / initial_dec) * Decimal("100")).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP) if initial_dec > D_ZERO else D_ZERO

        ledger["current_balance_usd"] = float(actual_dec)
        ledger["total_spend_usd"] = float(spend_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        ledger["total_spend_precise_usd"] = str(spend_dec.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP))
        ledger["percent_remaining"] = float(pct_dec)
        if expiration_date:
            ledger["expiration_date"] = str(expiration_date).strip()

        result_payload.update({
            "current_balance_usd": ledger["current_balance_usd"],
            "total_spend_usd": ledger["total_spend_usd"],
            "percent_remaining": ledger["percent_remaining"],
            "expiration_date": ledger["expiration_date"],
            "status_banner": get_billing_status_banner()
        })
        return True

    _store.transact(_mutate, _default_ledger)
    return result_payload


def reset_for_new_project(initial_credit_usd: float = 300.0, days_valid: int = 90, clear_stats: bool = False) -> Dict[str, Any]:
    """
    Újracalibrálja a számlázási főkönyvet egy új GCP projekt / új $300 kredit bekötésekor.
    """
    init_dec = Decimal(str(initial_credit_usd)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    now = datetime.now()
    act_str = now.strftime("%Y-%m-%d")
    exp_str = (now + timedelta(days=days_valid)).strftime("%Y-%m-%d")
    result_payload: Dict[str, Any] = {}

    def _mutate(ledger: Dict[str, Any]) -> bool:
        ledger["initial_credit_usd"] = float(init_dec)
        ledger["current_balance_usd"] = float(init_dec)
        ledger["total_spend_usd"] = 0.0
        ledger["total_spend_precise_usd"] = "0.00000000"
        ledger["percent_remaining"] = 100.0
        ledger["activation_date"] = act_str
        ledger["expiration_date"] = exp_str
        if clear_stats:
            ledger["total_calls"] = 0
            ledger["model_stats"] = {}
            ledger["history"] = []

        result_payload.update({
            "initial_credit_usd": ledger["initial_credit_usd"],
            "current_balance_usd": ledger["current_balance_usd"],
            "total_spend_usd": ledger["total_spend_usd"],
            "percent_remaining": ledger["percent_remaining"],
            "activation_date": ledger["activation_date"],
            "expiration_date": ledger["expiration_date"],
            "status_banner": get_billing_status_banner()
        })
        return True

    _store.transact(_mutate, _default_ledger)
    return result_payload


# API-equivalent pricing (USD per 1M tokens) for non-Vertex models used in VS Code Copilot SDK
VSCODE_EXTRA_PRICING_PER_MILLION: Dict[str, Dict[str, Decimal]] = {
    "gpt-6-luna": {"prompt": Decimal("2.50"), "candidate": Decimal("10.00"), "cached": Decimal("0.25")},
    "gpt-5": {"prompt": Decimal("1.25"), "candidate": Decimal("10.00"), "cached": Decimal("0.125")},
    "gpt-4.1": {"prompt": Decimal("2.00"), "candidate": Decimal("8.00"), "cached": Decimal("0.50")},
    "claude-sonnet-4": {"prompt": Decimal("3.00"), "candidate": Decimal("15.00"), "cached": Decimal("0.30")},
    "claude-opus-4": {"prompt": Decimal("15.00"), "candidate": Decimal("75.00"), "cached": Decimal("1.50")},
}


def _resolve_vscode_rates(model: str, prompt_tokens: int = 0) -> Dict[str, Decimal]:
    m_clean = normalize_model_name(model)
    if m_clean in PRICING_PER_MILLION:
        return _get_effective_rates(m_clean, prompt_tokens=prompt_tokens)
    for known, rates in VSCODE_EXTRA_PRICING_PER_MILLION.items():
        if m_clean == known or m_clean.startswith(known):
            return rates
    return DEFAULT_PRICING


def _compute_call_cost_dec(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> Decimal:
    p_tok = max(0, int(input_tokens or 0))
    rates = _resolve_vscode_rates(model, prompt_tokens=p_tok)
    c_tok = max(0, int(output_tokens or 0))
    th_tok = max(0, int(reasoning_tokens or 0))
    ca_tok = min(p_tok, max(0, int(cache_read_tokens or 0)))
    uncached_p = max(0, p_tok - ca_tok)
    cached_rate = rates.get("cached", rates["prompt"] * Decimal("0.25"))
    billable_out = c_tok + th_tok
    return (
        (Decimal(uncached_p) / ONE_MILLION) * rates["prompt"]
        + (Decimal(ca_tok) / ONE_MILLION) * cached_rate
        + (Decimal(billable_out) / ONE_MILLION) * rates["candidate"]
    )


def _build_vertex_cache_lookup() -> Dict[tuple, List[Dict[str, Any]]]:
    """Build a FIFO lookup from Vertex AI call logs to recover cached_tokens omitted by VS Code session-store.db."""
    lookup: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    seen = set()

    def _add_item(model_name: str, p_tok: int, out_tok: int, ca_tok: int, ts: str, cost_val: Any) -> None:
        m_clean = normalize_model_name(model_name)
        key = (m_clean, p_tok, out_tok)
        dedup_key = (m_clean, p_tok, out_tok, ca_tok, ts)
        if dedup_key in seen:
            return
        seen.add(dedup_key)
        lookup[key].append({"cached_tokens": ca_tok, "call_cost_usd": cost_val, "timestamp": ts})

    try:
        idx_data = _cache_index_store.read(lambda: {"entries": []})
        for e in idx_data.get("entries", []):
            _add_item(
                str(e.get("model") or ""),
                int(e.get("prompt_tokens") or 0),
                int(e.get("output_tokens") or 0),
                int(e.get("cached_tokens") or 0),
                str(e.get("timestamp") or ""),
                e.get("call_cost_usd"),
            )
    except Exception:
        pass

    try:
        ledger = get_or_create_ledger()
        for h in ledger.get("recent_history", []):
            out_sum = int(h.get("candidate_tokens") or 0) + int(h.get("thoughts_tokens") or 0)
            _add_item(
                str(h.get("model") or ""),
                int(h.get("prompt_tokens") or 0),
                out_sum,
                int(h.get("cached_tokens") or 0),
                str(h.get("timestamp") or ""),
                h.get("call_cost_usd"),
            )
    except Exception:
        pass

    return lookup


def get_vscode_copilot_usage(limit_sessions: int = 15) -> Dict[str, Any]:
    db_path = os.path.join(os.path.expanduser("~"), ".copilot", "session-store.db")
    empty: Dict[str, Any] = {
        "available": False,
        "db_path": db_path,
        "total_calls": 0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_cache_read_tokens": 0,
        "total_reasoning_tokens": 0,
        "total_tokens": 0,
        "total_cost_usd": 0.0,
        "today_calls": 0,
        "today_tokens": 0,
        "today_cost_usd": 0.0,
        "model_stats": {},
        "recent_sessions": [],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if not os.path.exists(db_path):
        return empty

    conn = None
    try:
        uri = "file:///" + db_path.replace("\\", "/") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        today_prefix = datetime.utcnow().strftime("%Y-%m-%d")

        cur.execute(
            """
            SELECT
                a.session_id,
                COALESCE(a.model, 'unknown') AS model,
                COALESCE(a.input_tokens, 0) AS input_tokens,
                COALESCE(a.output_tokens, 0) AS output_tokens,
                COALESCE(a.cache_read_tokens, 0) AS cache_read_tokens,
                COALESCE(a.reasoning_tokens, 0) AS reasoning_tokens,
                COALESCE(a.created_at, '') AS created_at,
                COALESCE(s.summary, '') AS summary,
                COALESCE(s.cwd, '') AS cwd
            FROM assistant_usage_events a
            LEFT JOIN sessions s ON s.id = a.session_id
            """
        )

        total_calls = 0
        total_in = 0
        total_out = 0
        total_cache = 0
        total_reason = 0
        total_cost_dec = D_ZERO

        today_calls = 0
        today_tokens = 0
        today_cost_dec = D_ZERO

        model_acc: Dict[str, Dict[str, Any]] = {}
        sess_acc: Dict[str, Dict[str, Any]] = {}
        cache_lookup = _build_vertex_cache_lookup()

        for row in cur.fetchall():
            model = str(row["model"] or "unknown").strip()
            in_tok = max(0, int(row["input_tokens"] or 0))
            out_tok = max(0, int(row["output_tokens"] or 0))
            ca_tok = max(0, int(row["cache_read_tokens"] or 0))
            re_tok = max(0, int(row["reasoning_tokens"] or 0))
            row_tot = in_tok + out_tok + re_tok
            created_at = str(row["created_at"] or "")
            sid = str(row["session_id"] or "")

            # VS Code session-store.db records cache_read_tokens=0 for custom Vertex/Gemini models;
            # recover actual cached_tokens from Vertex AI call logs when available.
            if ca_tok == 0 and normalize_model_name(model) in PRICING_PER_MILLION:
                bucket = cache_lookup.get((normalize_model_name(model), in_tok, out_tok + re_tok))
                if not bucket:
                    bucket = cache_lookup.get((normalize_model_name(model), in_tok, out_tok))
                if bucket:
                    matched = bucket.pop(0)
                    ca_tok = min(in_tok, max(0, int(matched.get("cached_tokens") or 0)))

            cost_dec = _compute_call_cost_dec(model, in_tok, out_tok, ca_tok, re_tok)

            total_calls += 1
            total_in += in_tok
            total_out += out_tok
            total_cache += ca_tok
            total_reason += re_tok
            total_cost_dec += cost_dec

            if created_at.startswith(today_prefix):
                today_calls += 1
                today_tokens += row_tot
                today_cost_dec += cost_dec

            ms = model_acc.setdefault(
                model,
                {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cache_read_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_tokens": 0,
                    "_cost_dec": D_ZERO,
                    "last_at": "",
                },
            )
            ms["calls"] += 1
            ms["input_tokens"] += in_tok
            ms["output_tokens"] += out_tok
            ms["cache_read_tokens"] += ca_tok
            ms["reasoning_tokens"] += re_tok
            ms["total_tokens"] += row_tot
            ms["_cost_dec"] += cost_dec
            if created_at > ms["last_at"]:
                ms["last_at"] = created_at

            if sid:
                ss = sess_acc.setdefault(
                    sid,
                    {
                        "session_id": sid,
                        "summary": str(row["summary"] or "").strip(),
                        "cwd": str(row["cwd"] or "").strip(),
                        "models": set(),
                        "calls": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cache_read_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                        "_cost_dec": D_ZERO,
                        "last_at": "",
                    },
                )
                ss["models"].add(model)
                ss["calls"] += 1
                ss["input_tokens"] += in_tok
                ss["output_tokens"] += out_tok
                ss["cache_read_tokens"] += ca_tok
                ss["reasoning_tokens"] += re_tok
                ss["total_tokens"] += row_tot
                ss["_cost_dec"] += cost_dec
                if created_at > ss["last_at"]:
                    ss["last_at"] = created_at

        model_stats: Dict[str, Any] = {}
        for m, st in sorted(model_acc.items(), key=lambda kv: kv[1]["_cost_dec"], reverse=True):
            model_stats[m] = {
                "calls": st["calls"],
                "input_tokens": st["input_tokens"],
                "output_tokens": st["output_tokens"],
                "cache_read_tokens": st["cache_read_tokens"],
                "reasoning_tokens": st["reasoning_tokens"],
                "total_tokens": st["total_tokens"],
                "cost_usd": float(st["_cost_dec"].quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
                "last_at": st["last_at"],
            }

        recent_sessions = []
        for ss in sorted(sess_acc.values(), key=lambda x: x["last_at"], reverse=True)[:max(1, int(limit_sessions))]:
            recent_sessions.append({
                "session_id": ss["session_id"],
                "summary": (ss["summary"][:110] + "...") if len(ss["summary"]) > 110 else ss["summary"],
                "cwd": ss["cwd"],
                "models": sorted(ss["models"]),
                "calls": ss["calls"],
                "input_tokens": ss["input_tokens"],
                "output_tokens": ss["output_tokens"],
                "cache_read_tokens": ss["cache_read_tokens"],
                "reasoning_tokens": ss["reasoning_tokens"],
                "total_tokens": ss["total_tokens"],
                "cost_usd": float(ss["_cost_dec"].quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
                "last_at": ss["last_at"],
            })

        return {
            "available": True,
            "db_path": db_path,
            "total_calls": total_calls,
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_cache_read_tokens": total_cache,
            "total_reasoning_tokens": total_reason,
            "total_tokens": total_in + total_out + total_reason,
            "total_cost_usd": float(total_cost_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
            "today_calls": today_calls,
            "today_tokens": today_tokens,
            "today_cost_usd": float(today_cost_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
            "model_stats": model_stats,
            "recent_sessions": recent_sessions,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    except Exception as e:
        empty["error"] = str(e)
        return empty
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

