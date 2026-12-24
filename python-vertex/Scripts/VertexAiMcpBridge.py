import sys
import os
import json
import time
import threading
import traceback
from typing import Any, Dict, List, Optional, Callable
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config") if os.path.exists(os.path.join(PACKAGE_ROOT, "Config")) else r"C:\Workspace\Config"

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
sys.path.append(r"C:\Workspace\scripts")

import VertexBillingTracker as tracker
import VertexSwarm as swarm_engine
import VertexActivityLogger as act_logger
import VertexSessionCache as vsc
try:
    import VertexModelRegistry as registry
except ImportError:
    registry = None
import uuid

BRAIN_DIR = getattr(vsc, "BRAIN_DIR", os.path.join(os.environ.get("ANTIGRAVITY_APP_DATA_DIR", r"C:\Users\User\.gemini\antigravity"), "brain"))


# Default configuration

ENTERPRISE_INVARIANTS_BASE = (
    registry.ENTERPRISE_INVARIANTS_BASE
    if (registry and hasattr(registry, "ENTERPRISE_INVARIANTS_BASE"))
    else ""
)


DEFAULT_PROJECT_ID = "your-gcp-project-id"
DEFAULT_LOCATION = "global"
DEFAULT_CREDENTIALS_PATH = os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")

GLOBAL_MODELS = {
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-4-argon",
    "gemini-4-carbon",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-2.5-flash",
    "gemini-2.0-flash"
}

REGIONAL_MODELS = {
    "text-embedding-004": "us-central1",
    "gemini-embedding-001": "us-central1",
    "gemini-2.5-flash-image": "us-central1"
}

def log_debug(msg: str):
    sys.stderr.write(f"[VertexAiBridge] {msg}\n")
    sys.stderr.flush()


def _is_rate_limit_error(error: Exception) -> bool:
    status_code = getattr(error, "code", None)
    if status_code == 429:
        return True
    response = getattr(error, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    message = str(error).upper()
    return "RESOURCE_EXHAUSTED" in message or "429" in message

def get_project_id_from_creds(cred_path: str) -> Optional[str]:
    try:
        if os.path.exists(cred_path):
            with open(cred_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("project_id")
    except Exception:
        pass
    return None

def get_active_project_id(credentials_path: Optional[str] = None, requested_project: Optional[str] = None) -> str:
    """
    Egyetlen univerzális feloldó a Google Cloud Vertex AI projekt azonosítóhoz (Single Source of Truth).
    Feloldási prioritás:
    1. Kifejezetten átadott requested_project (ha nem üres)
    2. Környezeti változó: VERTEX_PROJECT_ID vagy GCP_PROJECT_ID
    3. Központi felülbíráló konfigurációs fájl: Config/gcp_config.json (ha létezik és van benne "project_id")
    4. Service Account JSON kulcs: Config/gcp_vertex_sa.json ("project_id" mező)
    5. Végső fallback: DEFAULT_PROJECT_ID
    """
    if requested_project and str(requested_project).strip():
        return str(requested_project).strip()

    env_proj = os.environ.get("VERTEX_PROJECT_ID") or os.environ.get("GCP_PROJECT_ID")
    if env_proj and env_proj.strip():
        return env_proj.strip()

    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                if cfg and cfg.get("project_id") and str(cfg["project_id"]).strip():
                    return str(cfg["project_id"]).strip()
        except Exception:
            pass

    cred_path = credentials_path or DEFAULT_CREDENTIALS_PATH
    sa_proj = get_project_id_from_creds(cred_path)
    if sa_proj and str(sa_proj).strip():
        return str(sa_proj).strip()

    return DEFAULT_PROJECT_ID


# In-memory runtime override for engine mode
_RUNTIME_AUTH_MODE: Optional[str] = None


def get_active_auth_mode() -> str:
    """
    Visszaadja az aktív hitelesítési módot: 'studio', 'vertex', vagy 'auto'.
    """
    global _RUNTIME_AUTH_MODE
    if _RUNTIME_AUTH_MODE and _RUNTIME_AUTH_MODE in ("studio", "vertex", "auto"):
        return _RUNTIME_AUTH_MODE
    env_mode = (os.environ.get("VERTEX_AUTH_MODE") or os.environ.get("GEMINI_AUTH_MODE") or "").strip().lower()
    if env_mode in ("studio", "vertex", "auto"):
        return env_mode
    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                val = (cfg.get("auth_mode") or "").strip().lower()
                if val in ("studio", "vertex", "auto"):
                    return val
        except Exception:
            pass
    return "auto"


def get_active_gemini_api_key() -> str:
    """
    Keresi a Google AI Studio API kulcsot (környezeti változó vagy Config/gcp_config.json).
    """
    env_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if env_key:
        return env_key
    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                val = (cfg.get("gemini_api_key") or "").strip()
                if val:
                    return val
        except Exception:
            pass
    return ""


def get_effective_engine(requested_mode: Optional[str] = None) -> str:
    """
    Visszaadja a ténylegesen használt motort: 'studio' vagy 'vertex'.
    Auto módban a konfigurált preferencia alapján választ; a project-specifikus Studio limiteket nem becsüli.
    """
    mode = (requested_mode or get_active_auth_mode()).lower().strip()
    api_key = get_active_gemini_api_key()

    if mode == "studio":
        return "studio"
    elif mode == "vertex":
        return "vertex"
    else:  # "auto"
        prefer_free = True
        cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    if "prefer_free_tier" in cfg:
                        prefer_free = bool(cfg["prefer_free_tier"])
            except Exception:
                pass
        if api_key and prefer_free:
            return "studio"
        return "vertex"


def set_active_auth_mode(mode: str) -> str:
    """
    Átállítja az aktív hitelesítési módot futásidőben és perzisztálja a Config/gcp_config.json-ba.
    """
    global _RUNTIME_AUTH_MODE
    clean_mode = str(mode).strip().lower()
    if clean_mode not in ("studio", "vertex", "auto"):
        raise ValueError(f"Érvénytelen auth_mode: '{mode}'. Engedélyezett: 'studio', 'vertex', 'auto'")
    _RUNTIME_AUTH_MODE = clean_mode
    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
    try:
        cfg = {}
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        cfg["auth_mode"] = clean_mode
        if clean_mode == "studio":
            cfg["prefer_free_tier"] = True
        elif clean_mode == "vertex":
            cfg["prefer_free_tier"] = False
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log_debug(f"Hiba a gcp_config.json mentésekor: {e}")
    return clean_mode


# Studio Model Aliases for Gemini Developer API
STUDIO_MODEL_MAPPING = {
    "gemini-4-carbon": "gemini-4-carbon",
    "gemini-4-carbon-preview": "gemini-4-carbon",
    "carbon": "gemini-4-carbon",
    "gemini-4-argon": "gemini-4-argon",
    "gemini-4-argon-preview": "gemini-4-argon",
    "argon": "gemini-4-argon",
    "gemini-4-neon": "gemini-4-neon",
    "gemini-4-neon-preview": "gemini-4-neon",
    "neon": "gemini-4-neon",
    "gemini-3.1-pro-preview": "gemini-4-carbon",
    "gemini-2.5-pro": "gemini-3.8-flash",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "gemini-4-hydrogen-preview": "gemini-4-hydrogen",
    "hydrogen": "gemini-4-hydrogen",
    "gemini-3.8-flash": "gemini-3.8-flash",
    "gemini-3.7-flash": "gemini-3.7-flash",
    "gemini-3.6-flash": "gemini-3.6-flash",
    "gemini-3.5-flash": "gemini-3.5-flash",
    "gemini-3.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
}


def resolve_model_name(model: str, engine: Optional[str] = None) -> str:
    """
    Feloldja a belső modellt a célmotor által támogatott formátumra.
    Google AI Studio esetén a Vertex belső előzetes neveket átfordítja a hivatalos Studio nevekre.
    """
    eng = engine or get_effective_engine()
    m_clean = (model or "").strip()
    if eng == "studio":
        m_lower = m_clean.lower()
        if m_lower == "gemini-2.5-flash-image":
            raise ValueError("Gemini 2.5 Flash Image is not available through this Google AI Studio API key; use Vertex AI.")
        if m_lower in STUDIO_MODEL_MAPPING:
            return STUDIO_MODEL_MAPPING[m_lower]
        return m_clean
    return m_clean


def resolve_location(model: str, requested_location: Optional[str] = None) -> str:
    if requested_location:
        return requested_location
    if registry:
        return registry.resolve_location(model)
    m = model.strip().lower()
    if m in REGIONAL_MODELS:
        return REGIONAL_MODELS[m]
    if m in GLOBAL_MODELS or m.startswith("gemini-4-") or m.startswith("gemini-3.") or m.startswith("gemini-2."):
        return "global"
    return "global"


def get_client(
    credentials_path: Optional[str] = None,
    project_id: Optional[str] = None,
    location: Optional[str] = None,
    auth_mode: Optional[str] = None,
    timeout_ms: int = 1200000,
    api_version: Optional[str] = None,
):
    """
    Központi kettős-motoros kliens inicializáló (Dual-Engine: Vertex AI vs Google AI Studio).
    Uses official google-genai 3.6.1 defaults: 20-min timeout (1,200,000 ms) for Gemini 4 long decode,
    Vertex AI v1beta1 default (unless api_version overridden), and Developer API v1/v1beta.
    """
    effective = get_effective_engine(requested_mode=auth_mode)

    if effective == "studio":
        api_key = get_active_gemini_api_key()
        if not api_key:
            raise ValueError(
                "Google AI Studio mód van kiválasztva, de nincs megadva GEMINI_API_KEY! "
                "Add meg a Config/gcp_config.json fájlban ('gemini_api_key') vagy a GEMINI_API_KEY környezeti változóban!"
            )
        from google import genai
        from google.genai import types
        http_kwargs: Dict[str, Any] = {"timeout": timeout_ms}
        if api_version:
            http_kwargs["api_version"] = api_version
        client = genai.Client(
            api_key=api_key,
            vertexai=False,
            http_options=types.HttpOptions(**http_kwargs)
        )
        client._active_engine = "studio"
        return client
    else:
        cred_path = credentials_path or DEFAULT_CREDENTIALS_PATH
        proj = get_active_project_id(credentials_path=cred_path, requested_project=project_id)
        loc = location or DEFAULT_LOCATION

        if not os.path.exists(cred_path):
            raise FileNotFoundError(
                f"GCP Service Account JSON kulcs nem található itt: '{cred_path}'. "
                "Kérlek töltsd le a Google Cloud Console-ból és helyezd el a megadott útvonalon!"
            )

        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = cred_path

        from google import genai
        from google.genai import types
        http_kwargs = {"timeout": timeout_ms}
        if api_version:
            http_kwargs["api_version"] = api_version
        client = genai.Client(
            vertexai=True,
            project=proj,
            location=loc,
            http_options=types.HttpOptions(**http_kwargs)
        )
        client._active_engine = "vertex"
        return client


def list_studio_models() -> List[Dict[str, Any]]:
    """Returns models the configured AI Studio key advertises for generateContent."""
    client = get_client(auth_mode="studio", timeout_ms=30000)
    try:
        models = []
        for model in client.models.list():
            supported_actions = list(getattr(model, "supported_actions", None) or [])
            if "generateContent" not in supported_actions:
                continue

            resource_name = str(getattr(model, "name", "") or "").strip()
            model_id = resource_name.rsplit("/", 1)[-1]
            if not model_id:
                continue

            display_name = str(getattr(model, "display_name", "") or "").strip()
            description = str(getattr(model, "description", "") or "").strip()
            models.append({
                "id": model_id,
                "object": "model",
                "created": 0,
                "owned_by": "google-ai-studio",
                "display_name": display_name or model_id,
                "description": description or display_name or model_id,
                "supported_actions": supported_actions,
                "input_token_limit": getattr(model, "input_token_limit", None),
                "output_token_limit": getattr(model, "output_token_limit", None),
            })

        return sorted(models, key=lambda item: item["id"].lower())
    finally:
        client.close()


async def async_generate_content_stream(
    model: str,
    contents: Any,
    config: Optional[Any] = None,
    location: Optional[str] = None,
    on_chunk: Optional[Callable[[str], None]] = None,
    on_thought: Optional[Callable[[str], None]] = None,
    abort_event: Optional[Any] = None
) -> Dict[str, Any]:
    """
    Non-blocking aszinkron streamelés client.aio.models.generate_content_stream használatával.
    Valós idejű megszakítási (abort) támogatást és közvetlen callback hívásokat biztosít.
    """
    loc = location or resolve_location(model)
    client = get_client(location=loc)
    effective_engine = getattr(client, "_active_engine", "vertex")
    target_model = resolve_model_name(model, engine=effective_engine)

    thoughts = []
    answers = []
    last_chunk = None
    aborted = False

    response_stream = await client.aio.models.generate_content_stream(
        model=target_model,
        contents=contents,
        config=config
    )

    async for chunk in response_stream:
        if abort_event and getattr(abort_event, "is_set", lambda: False)():
            aborted = True
            break
        last_chunk = chunk
        if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
            for part in chunk.candidates[0].content.parts:
                is_thought = getattr(part, "thought", False)
                p_text = getattr(part, "text", "") or ""
                if p_text:
                    if is_thought:
                        thoughts.append(p_text)
                        if on_thought:
                            on_thought(p_text)
                    else:
                        answers.append(p_text)
                        if on_chunk:
                            on_chunk(p_text)

    usage = getattr(last_chunk, "usage_metadata", None) if last_chunk else None
    p_tok = getattr(usage, "prompt_token_count", 0) or 0
    c_tok = getattr(usage, "candidates_token_count", 0) or 0
    th_tok = getattr(usage, "thoughts_token_count", 0) or 0
    ca_tok = getattr(usage, "cached_content_token_count", 0) or 0
    t_tok = getattr(usage, "total_token_count", 0) or (p_tok + c_tok + th_tok)

    billing = tracker.record_usage(
        model=target_model,
        prompt_tokens=p_tok,
        candidate_tokens=c_tok,
        total_tokens=t_tok,
        thoughts_tokens=th_tok,
        cached_tokens=ca_tok,
        engine=effective_engine
    )

    return {
        "success": not aborted,
        "aborted": aborted,
        "model": target_model,
        "engine": effective_engine,
        "thought_text": "".join(thoughts),
        "answer_text": "".join(answers),
        "tokens": {"prompt": p_tok, "candidate": c_tok, "thoughts": th_tok, "cached": ca_tok, "total": t_tok},
        "billing": billing
    }


def tool_health_check(args: Dict[str, Any]) -> str:
    cred_path = args.get("credentials_path", DEFAULT_CREDENTIALS_PATH)
    proj = get_active_project_id(credentials_path=cred_path, requested_project=args.get("project_id"))
    test_model = args.get("model", "gemini-4-hydrogen")
    loc = args.get("location") or resolve_location(test_model)
    auth_mode = args.get("auth_mode")
    effective_engine = get_effective_engine(requested_mode=auth_mode)
    target_model = resolve_model_name(test_model, engine=effective_engine)

    start_time = time.time()
    try:
        client = get_client(cred_path, proj, loc, auth_mode=auth_mode)
        effective_engine = getattr(client, "_active_engine", "vertex")
        target_model = resolve_model_name(test_model, engine=effective_engine)

        response = client.models.generate_content(
            model=target_model,
            contents="Respond strictly with: PONG"
        )
        elapsed = round((time.time() - start_time) * 1000, 2)
        usage = response.usage_metadata
        p_tok = getattr(usage, "prompt_token_count", 0) or 0
        c_tok = getattr(usage, "candidates_token_count", 0) or 0
        th_tok = getattr(usage, "thoughts_token_count", 0) or 0
        ca_tok = getattr(usage, "cached_content_token_count", 0) or 0
        t_tok = getattr(usage, "total_token_count", 0) or (p_tok + c_tok + th_tok)
        billing_info = tracker.record_usage(target_model, p_tok, c_tok, t_tok, thoughts_tokens=th_tok, cached_tokens=ca_tok, engine=effective_engine)

        return json.dumps({
            "status": "SUCCESS",
            "engine": effective_engine,
            "project_id": proj if effective_engine == "vertex" else "google-ai-studio",
            "location": loc if effective_engine == "vertex" else "global",
            "model_tested": target_model,
            "response_text": (response.text or "").strip(),
            "latency_ms": elapsed,
            "billing": billing_info
        }, indent=2, ensure_ascii=False)
    except Exception as e:
        elapsed = round((time.time() - start_time) * 1000, 2)
        if effective_engine == "studio" and _is_rate_limit_error(e):
            tracker.record_studio_rate_limit_error(target_model)
        log_debug(f"Health check error: {traceback.format_exc()}")
        return json.dumps({
            "status": "ERROR",
            "error_type": type(e).__name__,
            "error_message": str(e),
            "project_id": proj,
            "location": loc,
            "latency_ms": elapsed
        }, indent=2, ensure_ascii=False)

def tool_list_models(args: Dict[str, Any]) -> str:
    effective_engine = get_effective_engine(requested_mode=args.get("auth_mode"))
    if effective_engine == "studio":
        verified_models = [
            {
                "name": model["id"],
                "type": model.get("display_name") or model.get("description") or model["id"],
                "location": "global",
                "supported_actions": model["supported_actions"],
            }
            for model in list_studio_models()
        ]
        note = (
            "Models are taken from the active AI Studio key's generateContent catalog. "
            "Listing does not guarantee free-tier quota or current serving capacity."
        )
    elif registry:
        verified_models = [
            {"name": m["id"], "type": m["description"], "location": m["location"]}
            for m in registry.list_available_models()
        ]
        proj = get_active_project_id(requested_project=args.get("project_id"))
        note = f"A fenti modellek mindegyike azonnal elérhető és a $300-os GCP keretet fogyasztja a(z) {proj} projektben."
    else:
        verified_models = [
            {"name": "gemini-4-neon", "type": "Frontier Multimodal Deep Reasoning & Implementation", "location": "global"},
            {"name": "gemini-4-carbon", "type": "Chief Director / Master Reasoner (Flagship)", "location": "global"},
            {"name": "gemini-4-argon", "type": "Enterprise Architect / Compliance Auditor (Heavy-duty)", "location": "global"},
            {"name": "gemini-4-hydrogen", "type": "Agile High-Speed Worker / Specialist (Fast & Efficient)", "location": "global"},
            {"name": "gemini-3.8-flash", "type": "High-Efficiency Multimodal Reasoning", "location": "global"},
            {"name": "gemini-3.5-flash-lite", "type": "Ultra-Low Cost & Fast Chat Copilot / Inspector", "location": "global"},
            {"name": "gemini-3.1-pro-preview", "type": "Deep Analytical Pro Reasoning", "location": "global"},
            {"name": "gemini-2.5-flash-image", "type": "Vision & Multimodal Image / Scan OCR", "location": "us-central1 / europe-west1"},
            {"name": "text-embedding-004", "type": "Text Embeddings (768-dim) for RAG", "location": "us-central1"},
            {"name": "gemini-embedding-001", "type": "High-Dim Multimodal Embeddings (3072-dim)", "location": "us-central1"}
        ]
        proj = get_active_project_id(requested_project=args.get("project_id"))
        note = f"A fenti modellek mindegyike azonnal elérhető és a $300-os GCP keretet fogyasztja a(z) {proj} projektben."

    return json.dumps({
        "status": "SUCCESS",
        "engine": effective_engine,
        "verified_models": verified_models,
        "note": note
    }, indent=2, ensure_ascii=False)

def tool_get_billing_status(args: Dict[str, Any]) -> str:
    if args.get("reset_new_project"):
        cred = float(args.get("initial_credit_usd", 300.0))
        days = int(args.get("days_valid", 90))
        clear_st = bool(args.get("clear_stats", False))
        updated = tracker.reset_for_new_project(cred, days, clear_st)
        return json.dumps({
            "status": "RESET_FOR_NEW_PROJECT",
            "message": f"A számlázási keret sikeresen inicializálva az új GCP projekthez: ${cred:.2f} USD ({days} nap).",
            "formatted_status": updated["status_banner"],
            "current_balance_usd": updated["current_balance_usd"],
            "percent_remaining": updated["percent_remaining"],
            "expiration_date": updated["expiration_date"]
        }, indent=2, ensure_ascii=False)

    if "set_balance_usd" in args and args["set_balance_usd"] is not None:
        actual_bal = float(args["set_balance_usd"])
        exp = args.get("expiration_date")
        updated = tracker.update_balance_baseline(actual_bal, exp)
        return json.dumps({
            "status": "CALIBRATED",
            "message": f"A keret sikeresen újrakalibrálva a valós GCP egyenleg alapján: ${actual_bal:.2f} USD.",
            "formatted_status": updated["status_banner"],
            "current_balance_usd": updated["current_balance_usd"],
            "percent_remaining": updated["percent_remaining"],
            "expiration_date": updated["expiration_date"]
        }, indent=2, ensure_ascii=False)

    status_text = tracker.get_billing_status_banner()
    ledger = tracker.get_or_create_ledger()
    quota_status = tracker.get_studio_quota_status() if hasattr(tracker, "get_studio_quota_status") else {}
    effective_engine = get_effective_engine()
    return json.dumps({
        "formatted_status": status_text,
        "engine": effective_engine,
        "auth_mode": get_active_auth_mode(),
        "current_balance_usd": ledger["current_balance_usd"],
        "percent_remaining": ledger["percent_remaining"],
        "expiration_date": ledger["expiration_date"],
        "total_spend_usd": ledger["total_spend_usd"],
        "total_calls": ledger["total_calls"],
        "studio_quota": quota_status
    }, indent=2, ensure_ascii=False)

def auto_detect_file_paths(text: str) -> List[str]:
    """Delegates file path detection to the canonical VertexSwarm helper."""
    return swarm_engine.auto_detect_file_paths(text)

IMAGE_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def is_image_file(file_path: str) -> bool:
    return os.path.splitext(str(file_path or "").strip())[1].lower() in IMAGE_MIME_MAP


def load_grounding_files(files_arg: Any, extra_text: Optional[str] = None, excluded_files: Optional[List[str]] = None) -> str:
    """Delegates grounding file packaging (including DocumentExtractor for .docx/.xlsx/.pdf & compact Dataverse DSL) to VertexSwarm."""
    return swarm_engine.load_grounding_files(
        files_arg=files_arg,
        extra_text=extra_text,
        compact_schema=True,
        include_symbol_table=True,
        excluded_files=excluded_files,
        skip_images=True,
    )

def tool_gemini_generate(args: Dict[str, Any]) -> str:
    raw_prompt = (args.get("prompt") or "").strip()
    context_files = args.get("context_files")
    if not raw_prompt and not context_files:
        raise ValueError("A 'prompt' paraméter megadása kötelező.")
    prompt = raw_prompt or "Elemezd és értelmezd a csatolt képeket / fájlokat."

    model = args.get("model", "gemini-4-carbon")
    auth_mode = args.get("auth_mode")
    effective_engine = get_effective_engine(requested_mode=auth_mode)
    target_model = resolve_model_name(model, engine=effective_engine)

    system_instruction = args.get("system_instruction")
    spec = registry.get_model_spec(target_model) if registry else None
    temperature = args.get("temperature")

    tm_lower = target_model.lower()
    is_gemini_4 = (spec.family == "gemini-4") if spec else any(k in tm_lower for k in ("gemini-4", "neon", "carbon", "hydrogen", "argon"))
    default_max = spec.default_output_tokens if spec else 65536
    max_cap = spec.max_output_tokens if spec else (1048576 if is_gemini_4 else 65536)
    raw_max_tok = args.get("max_output_tokens")
    max_tokens = min(int(raw_max_tok), max_cap) if (raw_max_tok is not None and int(raw_max_tok) > 0) else default_max

    top_p = args.get("top_p")
    top_k = args.get("top_k")
    seed = args.get("seed")
    presence_penalty = args.get("presence_penalty")
    frequency_penalty = args.get("frequency_penalty")
    stop_sequences = args.get("stop_sequences")
    enable_url_context = bool(args.get("enable_url_context", args.get("url_context", False)))
    enable_code_execution = bool(args.get("enable_code_execution", args.get("code_execution", False)))
    media_resolution = args.get("media_resolution")
    service_tier = args.get("service_tier")
    response_mime_type = args.get("response_mime_type")
    automatic_continuation = args.get("automatic_continuation")
    include_thoughts = bool(args.get("include_thoughts", True))
    loc = args.get("location") or resolve_location(target_model)
    proj = get_active_project_id(DEFAULT_CREDENTIALS_PATH, args.get("project_id"))
    context = args.get("context")
    context_files = args.get("context_files")
    raw_cid = args.get("conversation_id")
    conv_id = None
    if (
        raw_cid
        and raw_cid not in ("isolated_console_session", "none", "standalone", "isolated")
        and not any(str(raw_cid).startswith(p) for p in ("web_", "console_", "agy_", "aistudio_"))
    ):
        # Csak akkor engedélyezzük a transzkript beolvasást, ha létező Antigravity mappára hivatkozik expliciten
        try:
            target_brain_folder = os.path.join(BRAIN_DIR, str(raw_cid))
            if os.path.exists(target_brain_folder):
                conv_id = str(raw_cid)
        except Exception as e:
            log_debug(f"Hiba a brain mappa ellenőrzésekor ({raw_cid}): {e}")

    auto_inject = bool(args.get("auto_inject", False))

    # Determine domain & auto-inject dataverse manifest and optionsets if ERP (only when auto_inject is True)
    combined_check = (prompt + " " + (context or "")).lower()
    is_erp = any(k in combined_check for k in ["dataverse", "vállalatirányítás", "vallalatiranyitas", "mc_", "számla", "szamla", "ajánlat", "timesheet", "munkaidő", "erp", "pa.yaml", "power apps"])
    auto_manifest = []
    if auto_inject and is_erp:
        manifest_p = os.path.join(CONFIG_DIR, "dataverse_19_tables_manifest.json")
        if os.path.exists(manifest_p):
            auto_manifest.append(manifest_p)
        optionsets_p = os.path.join(CONFIG_DIR, "dataverse_optionsets_registry.json")
        if os.path.exists(optionsets_p):
            auto_manifest.append(optionsets_p)

    explicit_files = []
    if context_files:
        if isinstance(context_files, str):
            explicit_files = [f.strip() for f in context_files.split(",") if f.strip()]
        elif isinstance(context_files, list):
            explicit_files = [str(f).strip() for f in context_files if str(f).strip()]

    excluded_files_norm = {os.path.normpath(str(x).strip()).lower() for x in (args.get("excluded_files") or []) if x}
    excluded_skills_set = {str(x).strip().lower() for x in (args.get("excluded_skills") or []) if x}

    auto_prompt_files = auto_detect_file_paths(prompt + " " + (context or "")) if auto_inject else []
    all_context_files = [
        f for f in list(dict.fromkeys(explicit_files + auto_manifest + auto_prompt_files))
        if os.path.normpath(f).lower() not in excluded_files_norm
    ]

    if system_instruction and str(system_instruction).strip():
        system_instruction = f"{ENTERPRISE_INVARIANTS_BASE}\n\nSZEREPKÖRI / EGYEDI IRÁNYELV:\n{str(system_instruction).strip()}"
    else:
        system_instruction = ENTERPRISE_INVARIANTS_BASE

    text_context_files = [f for f in all_context_files if not is_image_file(f)]
    image_context_files = [f for f in all_context_files if is_image_file(f) and os.path.isfile(f)]

    # Build rich multi-turn contents with session transcript + knowledge base + grounding files + specialized skills
    contents = None
    injected_skills = []
    
    # KIZÁRÓLAG akkor töltünk be Antigravity brain transzkriptet, ha valódi Antigravity conv_id van megadva!
    # Standalone és Web Konzol hívásoknál conv_id=None, így 0 idegen fordulat kerül be!
    raw_explicit_skills = args.get("explicit_skills")
    explicit_skills: List[str] = [str(x).strip() for x in raw_explicit_skills if str(x).strip()] if isinstance(raw_explicit_skills, list) else []

    if conv_id:
        try:
            contents, injected_skills = vsc.build_multiturn_contents(
                conv_id=conv_id,
                current_prompt=prompt,
                context_files=text_context_files,
                extra_context=context,
                system_rules_prefix=system_instruction,
                explicit_skills=explicit_skills,
                return_skills=True,
                auto_inject=auto_inject
            )
            logger_prompt = f"[Antigravity Multi-Turn: {conv_id} ({len(contents)} fordulat)]\n" + prompt.strip()
        except Exception as e:
            log_debug(f"Hiba az Antigravity multi-turn lánc építésekor, visszaesés tiszta promptra: {e}")
            contents = None
            injected_skills = []

    on_thought_chunk = args.get("_on_thought_chunk")
    on_answer_chunk = args.get("_on_answer_chunk")
    conv_history = args.get("conversation_history")
    from google.genai import types

    if contents is None:
        detected_skills = []
        if auto_inject or explicit_skills:
            detected_skills = [
                sk for sk in vsc.detect_specialized_skills(prompt + " " + (context or "") + " " + " ".join(all_context_files), explicit_skills=explicit_skills)
                if sk.get("id", "").lower() not in excluded_skills_set
            ]
        injected_skills = detected_skills
        extra_t = (prompt + " " + (context or "")) if auto_inject else None
        grounding_str = load_grounding_files(text_context_files, extra_text=extra_t, excluded_files=args.get("excluded_files"))
        
        skills_blocks = []
        for sk in detected_skills:
            c = sk.get("content", "").strip()
            if c:
                skills_blocks.append(f'<!-- SPECIALIZÁLT SKILL: {sk["id"]} ({sk["name"]}) -->\n{c}')

        # Static prefix first for Gemini 4 implicit context caching (95% discount above 4,096 prefix tokens)
        prefix_sections = []
        if skills_blocks:
            prefix_sections.append("<injected_specialized_skills>\n" + "\n\n".join(skills_blocks) + "\n</injected_specialized_skills>")
        if grounding_str:
            prefix_sections.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")

        if isinstance(conv_history, list) and conv_history:
            # Structured multi-turn Content list preserving user/model turn roles
            turn_contents: List[Any] = []
            if prefix_sections:
                turn_contents.append(types.Content(role="user", parts=[types.Part.from_text(text="\n\n".join(prefix_sections))]))
                turn_contents.append(types.Content(role="model", parts=[types.Part.from_text(text="Understood. Grounding files and context loaded.")]))
            if context and str(context).strip():
                turn_contents.append(types.Content(role="user", parts=[types.Part.from_text(text=f"<referenced_context>\n{str(context).strip()}\n</referenced_context>")]))
                turn_contents.append(types.Content(role="model", parts=[types.Part.from_text(text="Referenced context acknowledged.")]))
            for h in conv_history:
                if not isinstance(h, dict):
                    continue
                htxt = str(h.get("text") or "").strip()
                if not htxt:
                    continue
                hrole = "model" if h.get("role") in ("model", "assistant") else "user"
                if turn_contents and turn_contents[-1].role == hrole:
                    turn_contents[-1].parts.append(types.Part.from_text(text=htxt))
                else:
                    turn_contents.append(types.Content(role=hrole, parts=[types.Part.from_text(text=htxt)]))
            cur_prompt_text = prompt.strip()
            if image_context_files:
                img_tags = "\n".join(f'<attached_image name="{os.path.basename(p)}" path="{p}" />' for p in image_context_files)
                cur_prompt_text = f"<attached_images>\n{img_tags}\n</attached_images>\n\n{cur_prompt_text}"
            if turn_contents and turn_contents[-1].role == "user":
                turn_contents[-1].parts.append(types.Part.from_text(text=cur_prompt_text))
            else:
                turn_contents.append(types.Content(role="user", parts=[types.Part.from_text(text=cur_prompt_text)]))
            contents = turn_contents
            logger_prompt = prompt.strip()
        else:
            prompt_sections = list(prefix_sections)
            if context and str(context).strip():
                prompt_sections.append(f"<project_context>\n{str(context).strip()}\n</project_context>")
            if image_context_files:
                img_tags = "\n".join(f'<attached_image name="{os.path.basename(p)}" path="{p}" />' for p in image_context_files)
                prompt_sections.append(f"<attached_images>\n{img_tags}\n</attached_images>")
            prompt_sections.append(f"<task_directive>\n{prompt.strip()}\n</task_directive>")
            final_prompt = "\n\n".join(prompt_sections)
            contents = final_prompt
            logger_prompt = prompt.strip()

    if image_context_files:
        image_parts = []
        for img_fp in image_context_files:
            try:
                sz = os.path.getsize(img_fp)
                if sz > 20 * 1024 * 1024:
                    log_debug(f"Kép kihagyva (>20MB): {img_fp}")
                    continue
                ext = os.path.splitext(img_fp)[1].lower()
                mime = IMAGE_MIME_MAP.get(ext, "image/png")
                with open(img_fp, "rb") as img_f:
                    img_bytes = img_f.read()
                image_parts.append(types.Part.from_text(text=f"[Csatolt kép: {os.path.basename(img_fp)}]"))
                image_parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))
            except Exception as img_e:
                log_debug(f"Kép betöltési hiba ({img_fp}): {img_e}")
        if image_parts:
            if isinstance(contents, str):
                contents = [types.Content(role="user", parts=[types.Part.from_text(text=contents), *image_parts])]
            elif isinstance(contents, list) and contents:
                last_item = contents[-1]
                if hasattr(last_item, "parts") and last_item.parts is not None:
                    last_item.parts.extend(image_parts)
                else:
                    contents.append(types.Content(role="user", parts=image_parts))
    # Thinking mode and configuration via centralized ModelRegistry (Vertex AI & AI Studio unified)
    raw_tl = args.get("thinking_level")
    thinking_level = (
        registry.clamp_thinking_level(target_model, raw_tl)
        if registry
        else (raw_tl or "HIGH")
    )
    raw_search = args.get("google_search", args.get("web_search", args.get("search", True)))
    if isinstance(raw_search, str):
        enable_search = raw_search.strip().lower() not in ("false", "0", "off", "no")
    else:
        enable_search = bool(raw_search)

    cached_content_name = args.get("cached_content") or args.get("cached_content_name")

    # Optional MCP server tool bindings for standard chat
    raw_mcp = args.get("mcp_servers")
    mcp_servers: List[str] = []
    if isinstance(raw_mcp, list):
        mcp_servers = [str(x).strip() for x in raw_mcp if str(x).strip()]
    elif isinstance(raw_mcp, str) and raw_mcp.strip():
        mcp_servers = [x.strip() for x in raw_mcp.split(",") if x.strip()]

    mcp_decls: List[Any] = []
    mcp_dispatch_map: Dict[str, Tuple[str, str]] = {}
    if mcp_servers:
        try:
            import McpClientManager as mcm
            mcp_decls, mcp_dispatch_map, _ = mcm.build_gemini_function_declarations(
                mcp_servers, auto_probe_missing=True, max_tools=128
            )
            if mcp_decls:
                # Explicit cached_content cannot be combined with dynamic FunctionDeclarations
                cached_content_name = None
        except Exception as mcp_init_err:
            log_debug(f"MCP tool binding warning ({mcp_servers}): {mcp_init_err}")

    custom_mcp_tools = [types.Tool(function_declarations=mcp_decls)] if mcp_decls else None

    def _build_bridge_cfg(override_thinking: Optional[str] = None, override_temp: Optional[float] = None) -> Any:
        if registry:
            return registry.build_generate_content_config(
                model_name=target_model,
                system_instruction=system_instruction,
                thinking_level=override_thinking or thinking_level,
                temperature=(override_temp if override_temp is not None else (float(temperature) if temperature is not None else None)),
                max_output_tokens=int(max_tokens) if max_tokens is not None else None,
                enable_search=enable_search,
                response_mime_type=response_mime_type,
                tools=custom_mcp_tools,
                cached_content_name=cached_content_name,
                engine=effective_engine,
                top_p=float(top_p) if top_p is not None else None,
                top_k=float(top_k) if top_k is not None else None,
                seed=int(seed) if seed is not None and str(seed).strip() != "" else None,
                presence_penalty=float(presence_penalty) if presence_penalty is not None else None,
                frequency_penalty=float(frequency_penalty) if frequency_penalty is not None else None,
                stop_sequences=stop_sequences if isinstance(stop_sequences, list) else None,
                enable_url_context=enable_url_context,
                enable_code_execution=enable_code_execution,
                media_resolution=media_resolution,
                service_tier=service_tier,
                automatic_continuation=automatic_continuation,
                include_thoughts=include_thoughts,
            )
        cfg_a: Dict[str, Any] = {"system_instruction": system_instruction}
        if max_tokens is not None:
            cfg_a["max_output_tokens"] = int(max_tokens)
        tools_a: List[Any] = list(custom_mcp_tools) if custom_mcp_tools else []
        if enable_search:
            tools_a.append(types.Tool(google_search=types.GoogleSearch()))
        if tools_a:
            cfg_a["tools"] = tools_a
        return types.GenerateContentConfig(**cfg_a)

    config = _build_bridge_cfg()
    tl_str = str(thinking_level).lower().strip()

    call_id = f"call_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    start_time = time.time()
    act_logger.start_direct_call(
        call_id=call_id,
        model=target_model,
        thinking_level=thinking_level,
        prompt=logger_prompt,
        system_instruction=system_instruction,
        grounding_files=all_context_files,
        conversation_id=conv_id or args.get("session_id") or raw_cid,
        turns_count=len(contents) if isinstance(contents, list) else 1,
        injected_skills=injected_skills
    )

    stream_thoughts = []
    stream_answers = []
    last_chunk = None
    last_finish_reason = None
    last_finish_message = None
    last_grounding_metadata = None
    last_usage = None
    extra_p_tok = 0
    extra_c_tok = 0
    extra_th_tok = 0
    extra_ca_tok = 0
    extra_t_tok = 0

    def _extract_response_data(resp_obj):
        r_thoughts, r_answers = [], []
        r_fr, r_fm, r_gm = None, None, None
        r_usage = getattr(resp_obj, "usage_metadata", None)
        if hasattr(resp_obj, "candidates") and resp_obj.candidates:
            c0 = resp_obj.candidates[0]
            r_fr = getattr(c0, "finish_reason", None)
            r_fm = getattr(c0, "finish_message", None)
            r_gm = getattr(c0, "grounding_metadata", None)
            if getattr(c0, "content", None) and getattr(c0.content, "parts", None):
                for part in c0.content.parts:
                    if getattr(part, "thought", False):
                        r_thoughts.append(part.text or "")
                    elif getattr(part, "text", None):
                        r_answers.append(part.text or "")
            if not r_answers and hasattr(resp_obj, "text"):
                try:
                    t = resp_obj.text
                    if t and str(t).strip():
                        r_answers.append(str(t).strip())
                except Exception:
                    pass
        return r_thoughts, r_answers, r_fr, r_fm, r_gm, r_usage

    def _accumulate_usage(u_obj):
        nonlocal extra_p_tok, extra_c_tok, extra_th_tok, extra_ca_tok, extra_t_tok
        if not u_obj:
            return
        up = getattr(u_obj, "prompt_token_count", 0) or 0
        uc = getattr(u_obj, "candidates_token_count", 0) or 0
        uth = getattr(u_obj, "thoughts_token_count", 0) or 0
        uca = getattr(u_obj, "cached_content_token_count", 0) or 0
        ut = getattr(u_obj, "total_token_count", 0) or (up + uc + uth)
        extra_p_tok += up
        extra_c_tok += uc
        extra_th_tok += uth
        extra_ca_tok += uca
        extra_t_tok += ut

    mcp_calls_log: List[Dict[str, Any]] = []

    class _DirectCallKilledError(Exception):
        pass

    def _abort_if_killed(stream_obj=None) -> None:
        if hasattr(act_logger, "is_call_killed") and act_logger.is_call_killed(call_id):
            if stream_obj is not None:
                try:
                    stream_obj.close()
                except Exception:
                    pass
            raise _DirectCallKilledError(f"Call {call_id} force-killed by user.")

    try:
        client = get_client(project_id=proj, location=loc, auth_mode=auth_mode)
        last_live_sync = time.time()

        if mcp_decls:
            import McpClientManager as mcm
            max_tool_rounds = int(args.get("max_tool_rounds") or 8)
            if isinstance(contents, str):
                loop_contents: List[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=contents)])]
            elif isinstance(contents, list):
                loop_contents = list(contents)
            else:
                loop_contents = [contents]
            mcp_result_cache: Dict[str, Dict[str, Any]] = {}

            for round_idx in range(1, max_tool_rounds + 2):
                _abort_if_killed()
                is_final_forced_round = bool(round_idx > max_tool_rounds)
                if is_final_forced_round:
                    synth_part = types.Part.from_text(
                        text="\n\n[System Note: Tool-call limit reached. Do NOT call any more tools. Synthesize your complete final answer now based on all gathered information.]"
                    )
                    if loop_contents and getattr(loop_contents[-1], "role", None) == "user" and getattr(loop_contents[-1], "parts", None) is not None:
                        loop_contents[-1].parts.append(synth_part)
                    else:
                        loop_contents.append(types.Content(role="user", parts=[synth_part]))

                round_parts: List[Any] = []
                round_fn_calls: List[Any] = []
                round_texts: List[str] = []
                round_usage = None

                try:
                    response_stream = client.models.generate_content_stream(
                        model=target_model,
                        contents=loop_contents,
                        config=config,
                    )
                    for chunk in response_stream:
                        _abort_if_killed(response_stream)
                        last_chunk = chunk
                        if getattr(chunk, "usage_metadata", None):
                            round_usage = chunk.usage_metadata
                        if chunk.candidates:
                            c0 = chunk.candidates[0]
                            if getattr(c0, "finish_reason", None) is not None:
                                last_finish_reason = c0.finish_reason
                            if getattr(c0, "finish_message", None):
                                last_finish_message = c0.finish_message
                            if getattr(c0, "grounding_metadata", None):
                                last_grounding_metadata = c0.grounding_metadata
                            if c0.content and c0.content.parts:
                                for part in c0.content.parts:
                                    round_parts.append(part)
                                    if getattr(part, "thought", False) and getattr(part, "text", None):
                                        stream_thoughts.append(part.text)
                                    elif getattr(part, "function_call", None):
                                        round_fn_calls.append(part.function_call)
                                    elif getattr(part, "text", None):
                                        round_texts.append(part.text)
                        if time.time() - last_live_sync > 0.5:
                            act_logger.update_live_thought(
                                call_id,
                                live_thought="".join(stream_thoughts),
                                live_answer="".join(stream_answers + round_texts),
                            )
                            last_live_sync = time.time()
                except _DirectCallKilledError:
                    raise
                except Exception as stream_e:
                    log_debug(f"MCP chat streaming fallback to generate_content ({stream_e})...")
                    response = client.models.generate_content(
                        model=target_model,
                        contents=loop_contents,
                        config=config,
                    )
                    last_chunk = response
                    round_usage = getattr(response, "usage_metadata", None)
                    c0 = response.candidates[0] if getattr(response, "candidates", None) else None
                    if c0:
                        last_finish_reason = getattr(c0, "finish_reason", None) or last_finish_reason
                        last_finish_message = getattr(c0, "finish_message", None) or last_finish_message
                        last_grounding_metadata = getattr(c0, "grounding_metadata", None) or last_grounding_metadata
                        for part in (getattr(getattr(c0, "content", None), "parts", None) or []):
                            round_parts.append(part)
                            if getattr(part, "thought", False) and getattr(part, "text", None):
                                stream_thoughts.append(part.text)
                            elif getattr(part, "function_call", None):
                                round_fn_calls.append(part.function_call)
                            elif getattr(part, "text", None):
                                round_texts.append(part.text)

                if not round_fn_calls or is_final_forced_round:
                    stream_answers.extend(round_texts)
                    last_usage = round_usage
                    act_logger.update_live_thought(
                        call_id,
                        live_thought="".join(stream_thoughts),
                        live_answer="".join(stream_answers),
                    )
                    break

                _accumulate_usage(round_usage)
                if round_parts:
                    loop_contents.append(types.Content(role="model", parts=round_parts))

                fn_response_parts = []
                # Separate cached hits from uncached MCP calls and run uncached calls in parallel
                pending_exec = []
                resolved_results: Dict[int, tuple] = {}
                for idx_fc, fc in enumerate(round_fn_calls):
                    _abort_if_killed()
                    fn_name = getattr(fc, "name", "") or ""
                    fn_id = getattr(fc, "id", None)
                    fn_args = dict(getattr(fc, "args", None) or {})
                    srv_id, orig_tool = mcp_dispatch_map.get(fn_name, (mcp_servers[0] if mcp_servers else "", fn_name))
                    cache_key = f"{srv_id}::{orig_tool}::{json.dumps(fn_args, sort_keys=True, ensure_ascii=False)}"
                    if cache_key in mcp_result_cache:
                        call_res = mcp_result_cache[cache_key]
                        msg_line = f"\n[MCP CACHE HIT {srv_id}/{orig_tool}] args={json.dumps(fn_args, ensure_ascii=False)[:160]}\n"
                        stream_thoughts.append(msg_line)
                        resolved_results[idx_fc] = (fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key, call_res, True)
                    else:
                        msg_line = f"\n[MCP {srv_id}/{orig_tool}] args={json.dumps(fn_args, ensure_ascii=False)[:180]}\n"
                        stream_thoughts.append(msg_line)
                        pending_exec.append((idx_fc, fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key))

                if pending_exec:
                    act_logger.update_live_thought(
                        call_id,
                        live_thought="".join(stream_thoughts),
                        live_answer="".join(stream_answers),
                    )
                    last_live_sync = time.time()
                    if len(pending_exec) == 1:
                        idx_fc, fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key = pending_exec[0]
                        call_res = mcm.call_tool(srv_id, orig_tool, fn_args, timeout_sec=25.0)
                        if call_res.get("success", False):
                            mcp_result_cache[cache_key] = call_res
                        resolved_results[idx_fc] = (fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key, call_res, False)
                    else:
                        import concurrent.futures as _cf
                        with _cf.ThreadPoolExecutor(max_workers=min(4, len(pending_exec))) as tpool:
                            fut_map = {
                                tpool.submit(mcm.call_tool, item[4], item[5], item[3], 25.0): item
                                for item in pending_exec
                            }
                            for fut in _cf.as_completed(fut_map):
                                _abort_if_killed()
                                idx_fc, fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key = fut_map[fut]
                                try:
                                    call_res = fut.result()
                                except Exception as ex:
                                    call_res = {"success": False, "text": f"MCP error: {ex}", "elapsed_ms": 0}
                                if call_res.get("success", False):
                                    mcp_result_cache[cache_key] = call_res
                                resolved_results[idx_fc] = (fn_name, fn_id, fn_args, srv_id, orig_tool, cache_key, call_res, False)

                for idx_fc in range(len(round_fn_calls)):
                    fn_name, fn_id, fn_args, srv_id, orig_tool, _ck, call_res, dedup_hit = resolved_results[idx_fc]
                    mcp_calls_log.append({
                        "round": round_idx,
                        "server_id": srv_id,
                        "tool": orig_tool,
                        "arguments": fn_args,
                        "elapsed_ms": 0 if dedup_hit else call_res.get("elapsed_ms", 0),
                        "success": call_res.get("success", False),
                        "result_chars": len(call_res.get("text", "")),
                        "dedup_hit": dedup_hit,
                    })
                    fr_kwargs: Dict[str, Any] = {
                        "name": fn_name,
                        "response": {"result": call_res.get("text", "")},
                    }
                    if fn_id:
                        fr_kwargs["id"] = fn_id
                    fn_response_parts.append(types.Part(function_response=types.FunctionResponse(**fr_kwargs)))

                loop_contents.append(types.Content(role="user", parts=fn_response_parts))

        if not mcp_decls:
            try:
                response_stream = client.models.generate_content_stream(
                    model=target_model,
                    contents=contents,
                    config=config
                )
                for chunk in response_stream:
                    _abort_if_killed(response_stream)
                    last_chunk = chunk
                    if getattr(chunk, "usage_metadata", None):
                        last_usage = chunk.usage_metadata
                    if chunk.candidates:
                        c0 = chunk.candidates[0]
                        if getattr(c0, "finish_reason", None) is not None:
                            last_finish_reason = c0.finish_reason
                        if getattr(c0, "finish_message", None):
                            last_finish_message = c0.finish_message
                        if getattr(c0, "grounding_metadata", None):
                            last_grounding_metadata = c0.grounding_metadata
                        if c0.content and c0.content.parts:
                            for part in c0.content.parts:
                                if getattr(part, "thought", False):
                                    pt = part.text or ""
                                    stream_thoughts.append(pt)
                                    if pt and callable(on_thought_chunk):
                                        try:
                                            on_thought_chunk(pt)
                                        except Exception:
                                            pass
                                elif part.text:
                                    pt = part.text or ""
                                    stream_answers.append(pt)
                                    if pt and callable(on_answer_chunk):
                                        try:
                                            on_answer_chunk(pt)
                                        except Exception:
                                            pass
                    
                    # Live streaming throttle to dashboard every 0.5s
                    if time.time() - last_live_sync > 0.5:
                        act_logger.update_live_thought(
                            call_id, 
                            live_thought="".join(stream_thoughts), 
                            live_answer="".join(stream_answers)
                        )
                        last_live_sync = time.time()
                        
                act_logger.update_live_thought(
                    call_id, 
                    live_thought="".join(stream_thoughts), 
                    live_answer="".join(stream_answers)
                )
            except _DirectCallKilledError:
                raise
            except Exception as stream_e:
                log_debug(f"Streaming fallback to generate_content ({stream_e})...")
                response = client.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=config
                )
                last_chunk = response
                stream_thoughts, stream_answers, last_finish_reason, last_finish_message, last_grounding_metadata, last_usage = _extract_response_data(response)

        # 1. Helyreállítás: ha a stream nem hozott szöveges választ (pl. streaming anomália), non-stream generate_content (Google Search 100%-ban megtartva)
        if not "".join(stream_answers).strip():
            log_debug(f"Empty answer after stream on {target_model} (finish_reason={last_finish_reason}), trying non-stream generate_content with Google Search...")
            _accumulate_usage(last_usage)
            response = client.models.generate_content(
                model=target_model,
                contents=contents,
                config=config
            )
            last_chunk = response
            rt, ra, r_fr, r_fm, r_gm, r_u = _extract_response_data(response)
            if rt and not stream_thoughts:
                stream_thoughts = rt
            stream_answers = ra
            last_finish_reason = r_fr or last_finish_reason
            last_finish_message = r_fm or last_finish_message
            last_grounding_metadata = r_gm or last_grounding_metadata
            last_usage = r_u

        # 2. Helyreállítás: Gemini 3/2.5 esetén a hivatalos Google Search grounding hőmérsékletre (1.0) állítva
        # (Gemini 4 & 3.6+ figyelmen kívül hagyja a temperature-t, így ott ezt a felesleges/dupla kört kihagyjuk)
        sampling_pol = spec.sampling_policy if spec else ("deprecated_omit" if is_gemini_4 else "configurable")
        if not "".join(stream_answers).strip() and enable_search and sampling_pol != "deprecated_omit":
            log_debug(f"Still empty answer on {target_model} (finish_reason={last_finish_reason}), retrying with official Grounding temperature (1.0) with Google Search...")
            _accumulate_usage(last_usage)
            retry_cfg = _build_bridge_cfg(override_temp=1.0)
            response = client.models.generate_content(
                model=target_model,
                contents=contents,
                config=retry_cfg
            )
            last_chunk = response
            rt, ra, r_fr, r_fm, r_gm, r_u = _extract_response_data(response)
            if rt and not stream_thoughts:
                stream_thoughts = rt
            stream_answers = ra
            last_finish_reason = r_fr or last_finish_reason
            last_finish_message = r_fm or last_finish_message
            last_grounding_metadata = r_gm or last_grounding_metadata
            last_usage = r_u

        # 3. Helyreállítás: ha XHIGH mellett akadt el a modell, HIGH gondolkodási szintre váltva kíséreljük meg (Google Search szigorúan 100%-ban bekapcsolva marad)
        if not "".join(stream_answers).strip() and tl_str == "xhigh":
            log_debug(f"Still empty answer on {target_model} with XHIGH thinking (finish_reason={last_finish_reason}), retrying with HIGH thinking and Google Search preserved...")
            _accumulate_usage(last_usage)
            high_cfg = _build_bridge_cfg(override_thinking="HIGH")
            response = client.models.generate_content(
                model=target_model,
                contents=contents,
                config=high_cfg
            )
            last_chunk = response
            rt, ra, r_fr, r_fm, r_gm, r_u = _extract_response_data(response)
            if rt and not stream_thoughts:
                stream_thoughts = rt
            stream_answers = ra
            last_finish_reason = r_fr or last_finish_reason
            last_finish_message = r_fm or last_finish_message
            last_grounding_metadata = r_gm or last_grounding_metadata
            last_usage = r_u

    except _DirectCallKilledError as killed_e:
        raise RuntimeError(str(killed_e))
    except Exception as e:
        if effective_engine == "studio" and _is_rate_limit_error(e):
            tracker.record_studio_rate_limit_error(target_model)
        if "404" in str(e) and effective_engine == "vertex":
            fallback_loc = "us-central1" if loc == "global" else "global"
            log_debug(f"Retrying model {target_model} in fallback location {fallback_loc}...")
            try:
                client = get_client(project_id=proj, location=fallback_loc, auth_mode=auth_mode)
                response = client.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=config
                )
                last_chunk = response
                loc = fallback_loc
                stream_thoughts, stream_answers, last_finish_reason, last_finish_message, last_grounding_metadata, last_usage = _extract_response_data(response)
            except Exception as e2:
                elapsed = round(time.time() - start_time, 2)
                act_logger.finish_direct_call(call_id, elapsed, "", f"Hiba: {e2}", 0, 0, 0, 0.0, "FAILED")
                raise e2
        else:
            elapsed = round(time.time() - start_time, 2)
            act_logger.finish_direct_call(call_id, elapsed, "", f"Hiba: {e}", 0, 0, 0, 0.0, "FAILED")
            raise e

    elapsed = round(time.time() - start_time, 2)
    usage = last_usage or getattr(last_chunk, "usage_metadata", None)
    p_tok = (getattr(usage, "prompt_token_count", 0) or 0) + extra_p_tok
    c_tok = (getattr(usage, "candidates_token_count", 0) or 0) + extra_c_tok
    th_tok = (getattr(usage, "thoughts_token_count", 0) or 0) + extra_th_tok
    ca_tok = (getattr(usage, "cached_content_token_count", 0) or 0) + extra_ca_tok
    t_tok = ((getattr(usage, "total_token_count", 0) or 0) + extra_t_tok) or (p_tok + c_tok + th_tok)

    billing_info = tracker.record_usage(
        model=target_model,
        prompt_tokens=p_tok,
        candidate_tokens=c_tok,
        total_tokens=t_tok,
        thoughts_tokens=th_tok,
        cached_tokens=ca_tok,
        engine=effective_engine,
        process_id=args.get("session_id") or conv_id or call_id,
        step_name="console-chat"
    )

    thought_text = "".join(stream_thoughts).strip()
    final_text = "".join(stream_answers).strip()
    if not final_text and last_chunk is not None:
        try:
            final_text = (getattr(last_chunk, "text", "") or "").strip()
        except Exception:
            final_text = ""

    fr_str = str(last_finish_reason or "UNKNOWN")
    if not final_text:
        err_msg = f"Model {target_model} returned an empty response (finish_reason={fr_str})"
        if last_finish_message:
            err_msg += f": {last_finish_message}"
        act_logger.finish_direct_call(call_id, elapsed, thought_text, err_msg, p_tok, c_tok, t_tok, billing_info["call_cost_usd"], "FAILED")
        raise RuntimeError(err_msg)

    # Grounding metadata (Google Search) feldolgozása
    gm = last_grounding_metadata
    if not gm and hasattr(last_chunk, "candidates") and last_chunk.candidates:
        gm = getattr(last_chunk.candidates[0], "grounding_metadata", None)
    if gm:
        queries = getattr(gm, "web_search_queries", None) or []
        chunks = getattr(gm, "grounding_chunks", None) or []
        sources = []
        for c in chunks:
            if hasattr(c, "web") and c.web:
                title = getattr(c.web, "title", "Forrás") or "Forrás"
                uri = getattr(c.web, "uri", "") or ""
                if uri:
                    sources.append(f"- [{title}]({uri})")
        if sources or queries:
            q_md = ", ".join(f"`{q}`" for q in queries) if queries else ""
            sources_md = "\n".join(dict.fromkeys(sources))
            grounding_sec = "\n\n---\n**🌐 Google Keresési Találatok & Források:**\n"
            if q_md:
                grounding_sec += f"- **Keresőkifejezések:** {q_md}\n"
            if sources_md:
                grounding_sec += f"- **Hivatkozott Források:**\n{sources_md}\n"
            final_text += grounding_sec

    act_logger.finish_direct_call(call_id, elapsed, thought_text, final_text, p_tok, c_tok, t_tok, billing_info["call_cost_usd"], "COMPLETED")

    if thought_text:
        full_text = f"<details>\n<summary>🧠 [Internal Thoughts ({thinking_level.upper()}) - Expand to view reasoning]</summary>\n\n{thought_text}\n\n</details>\n\n{final_text}\n\n{billing_info['summary_banner']}"
    else:
        full_text = f"{final_text}\n\n{billing_info['summary_banner']}"

    return json.dumps({
        "engine": effective_engine,
        "model": target_model,
        "original_model": model,
        "thinking_level": str(thinking_level).upper(),
        "finish_reason": fr_str,
        "project": proj if effective_engine == "vertex" else "google-ai-studio",
        "location": loc if effective_engine == "vertex" else "global",
        "thought_text": thought_text,
        "answer_text": final_text,
        "text": full_text,
        "usage": {
            "prompt_tokens": p_tok,
            "candidate_tokens": c_tok,
            "thoughts_tokens": th_tok,
            "cached_tokens": ca_tok,
            "total_tokens": t_tok
        },
        "billing": billing_info,
        "injected_skills": injected_skills,
        "grounding_files": all_context_files,
        "mcp_calls": mcp_calls_log,
    }, indent=2, ensure_ascii=False)

def tool_embed_text(args: Dict[str, Any]) -> str:
    text = args.get("text")
    if not text:
        raise ValueError("A 'text' paraméter megadása kötelező.")

    from google.genai import types
    model = args.get("model", "gemini-embedding-2")
    loc = args.get("location") or resolve_location(model, "global")
    proj = get_active_project_id(DEFAULT_CREDENTIALS_PATH, args.get("project_id"))

    client = get_client(project_id=proj, location=loc, auth_mode=args.get("auth_mode"))
    effective_engine = getattr(client, "_active_engine", "vertex")
    target_model = resolve_model_name(model, engine=effective_engine)
    cfg_kwargs: Dict[str, Any] = {}
    if args.get("task_type"):
        cfg_kwargs["task_type"] = str(args["task_type"])
    if args.get("output_dimensionality"):
        cfg_kwargs["output_dimensionality"] = int(args["output_dimensionality"])
    if args.get("title"):
        cfg_kwargs["title"] = str(args["title"])
    cfg = types.EmbedContentConfig(**cfg_kwargs) if cfg_kwargs else None
    res = client.models.embed_content(
        model=target_model,
        contents=text,
        config=cfg,
    )

    vector = res.embeddings[0].values if res.embeddings else []
    # Embeddings token estimate (chars / 4)
    est_tokens = max(1, len(text) // 4)
    billing_info = tracker.record_usage(target_model, est_tokens, 0, est_tokens, engine=effective_engine)

    return json.dumps({
        "engine": effective_engine,
        "model": target_model,
        "project": proj if effective_engine == "vertex" else "google-ai-studio",
        "location": loc if effective_engine == "vertex" else "global",
        "dimensions": len(vector),
        "embedding_preview": vector[:8],
        "status": "SUCCESS",
        "billing": billing_info
    }, indent=2, ensure_ascii=False)

def tool_gemini_decide(args: Dict[str, Any]) -> str:
    """Evaluates structured calibrated decisions (noul, choice, score) via client.decisions.create (gemini-decision-1)."""
    input_data = args.get("input")
    questions = args.get("questions")
    if not input_data or not isinstance(questions, dict) or not questions:
        raise ValueError("'input' and non-empty 'questions' dict are required for vertex_gemini_decide.")

    raw_model = str(args.get("model") or "gemini-decision-1").strip()
    sdk_model = raw_model if raw_model.startswith("models/") else f"models/{raw_model}"
    loc = args.get("location") or resolve_location(raw_model, "global")
    proj = get_active_project_id(DEFAULT_CREDENTIALS_PATH, args.get("project_id"))

    client = get_client(project_id=proj, location=loc, auth_mode=args.get("auth_mode"))
    effective_engine = getattr(client, "_active_engine", "vertex")
    resp = client.decisions.create(
        model=sdk_model,
        input=input_data,
        questions=questions,
    )

    answers_out: Dict[str, Any] = {}
    for qid, ans in (getattr(resp, "answers", None) or {}).items():
        if hasattr(ans, "model_dump"):
            answers_out[qid] = ans.model_dump(mode="json", exclude_none=True)
        else:
            answers_out[qid] = str(ans)

    u = getattr(resp, "usage", None)
    p_tok = int(getattr(u, "total_input_tokens", 0) or 0) if u else max(1, len(str(input_data)) // 4)
    billing_info = tracker.record_usage(
        "gemini-decision-1",
        prompt_tokens=p_tok,
        candidate_tokens=0,
        total_tokens=p_tok,
        engine=effective_engine,
        process_id="decisions-api",
    )

    return json.dumps({
        "status": "SUCCESS",
        "model": "gemini-decision-1",
        "engine": effective_engine,
        "answers": answers_out,
        "usage": {"prompt_tokens": p_tok, "output_tokens": 0, "total_tokens": p_tok},
        "billing": billing_info,
    }, indent=2, ensure_ascii=False)


def tool_managed_agent(args: Dict[str, Any]) -> str:
    """Runs a Google GenAI Managed Agent (deep-research-preview-04-2026 or antigravity-preview-09-2026)."""
    agent = str(args.get("agent") or "deep-research-preview-04-2026").strip()
    input_text = str(args.get("input") or args.get("prompt") or "").strip()
    if not input_text:
        raise ValueError("'input' (or 'prompt') is required for vertex_managed_agent.")
    res = swarm_engine.call_managed_agent(
        agent=agent,
        input_text=input_text,
        location=args.get("location") or "global",
        system_instruction=args.get("system_instruction"),
        previous_interaction_id=args.get("previous_interaction_id"),
        agent_config=args.get("agent_config"),
        timeout_sec=float(args.get("timeout_sec") or 1800.0),
    )
    return json.dumps(res, indent=2, ensure_ascii=False)


def tool_analyze_document(args: Dict[str, Any]) -> str:
    file_path = args.get("file_path")
    instruction = args.get("instruction", "Foglald össze és vizsgáld át ezt a dokumentumot részletesen!")
    model = args.get("model", "gemini-4-carbon")
    loc = args.get("location") or resolve_location(model)
    proj = get_active_project_id(DEFAULT_CREDENTIALS_PATH, args.get("project_id"))

    if not file_path or not os.path.exists(file_path):
        raise FileNotFoundError(f"A dokumentum nem található: '{file_path}'")

    ext = os.path.splitext(file_path)[1].lower()
    from google.genai import types

    mime_map = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".txt": "text/plain",
        ".csv": "text/csv",
        ".json": "application/json"
    }

    if ext in mime_map:
        with open(file_path, "rb") as f:
            file_bytes = f.read()
        part = types.Part.from_bytes(data=file_bytes, mime_type=mime_map[ext])
        contents = [part, instruction]
    elif ext in (".docx", ".doc", ".xlsx", ".xls", ".gdoc", ".gsheet", ".gslides"):
        try:
            import DocumentExtractor as doc_ext
            full_text = doc_ext.extract_document_text(file_path)
            contents = [f"Dokumentum tartalma ({os.path.basename(file_path)}):\n{full_text}\n\nUtasítás:\n{instruction}"]
        except Exception as e:
            raise RuntimeError(f"Hiba a dokumentum olvasása közben: {e}")
    else:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            full_text = f.read()
        contents = [f"Dokumentum tartalma ({os.path.basename(file_path)}):\n{full_text}\n\nUtasítás:\n{instruction}"]

    client = get_client(project_id=proj, location=loc, auth_mode=args.get("auth_mode"))
    effective_engine = getattr(client, "_active_engine", "vertex")
    target_model = resolve_model_name(model, engine=effective_engine)
    response = client.models.generate_content(
        model=target_model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=ENTERPRISE_INVARIANTS_BASE
        ),
    )

    usage = response.usage_metadata
    p_tok = getattr(usage, "prompt_token_count", 0) or 0
    c_tok = getattr(usage, "candidates_token_count", 0) or 0
    th_tok = getattr(usage, "thoughts_token_count", 0) or 0
    ca_tok = getattr(usage, "cached_content_token_count", 0) or 0
    t_tok = getattr(usage, "total_token_count", 0) or (p_tok + c_tok + th_tok)

    billing_info = tracker.record_usage(
        model=target_model,
        prompt_tokens=p_tok,
        candidate_tokens=c_tok,
        total_tokens=t_tok,
        thoughts_tokens=th_tok,
        cached_tokens=ca_tok,
        engine=effective_engine
    )
    full_text = response.text + "\n\n" + billing_info["summary_banner"]

    return json.dumps({
        "file": os.path.basename(file_path),
        "engine": effective_engine,
        "model": target_model,
        "original_model": model,
        "project": proj if effective_engine == "vertex" else "google-ai-studio",
        "location": loc if effective_engine == "vertex" else "global",
        "text": full_text,
        "usage": {
            "prompt_tokens": p_tok,
            "candidate_tokens": c_tok,
            "thoughts_tokens": th_tok,
            "cached_tokens": ca_tok,
            "total_tokens": t_tok
        },
        "billing": billing_info
    }, indent=2, ensure_ascii=False)

def tool_record_knowledge(args: Dict[str, Any]) -> str:
    topic = args.get("topic")
    content = args.get("content")
    if not topic or not content:
        raise ValueError("A 'topic' és a 'content' paraméterek megadása kötelező.")

    source_url = args.get("source_url")
    conv_id = args.get("conversation_id") or vsc.resolve_active_conversation_id()
    if not conv_id:
        conv_id = "global"

    saved_path = vsc.record_session_knowledge(conv_id, topic, content, source_url)
    return json.dumps({
        "status": "SAVED",
        "conversation_id": conv_id,
        "topic": topic,
        "saved_path": saved_path,
        "message": f"A tudásbázis sikeresen rögzítve a munkamenethez ({conv_id}). Mostantól minden Vertex AI modell (Argon, Carbon, Hydrogen, Swarm) automatikusan látni fogja ezt a forrást és szabályrendszert a válaszaiban."
    }, indent=2, ensure_ascii=False)

def tool_microsoft_learn_search(args: Dict[str, Any]) -> str:
    """Invokes official Microsoft Learn MCP server for semantic doc search, code sample retrieval, or page markdown fetch."""
    try:
        import MicrosoftLearnMcpClient as ms_learn
        client = ms_learn.get_learn_client()
        action = str(args.get("action", "search")).lower().strip()
        query = str(args.get("query", "")).strip()
        budget = int(args.get("token_budget", 2000) or 2000)

        if action == "fetch" or "url" in args:
            url = args.get("url", query)
            markdown_text = client.fetch_doc(url)
            return json.dumps({
                "status": "SUCCESS",
                "action": "fetch",
                "url": url,
                "markdown": markdown_text
            }, indent=2, ensure_ascii=False)

        if action == "code" or "language" in args:
            lang = args.get("language")
            res = client.search_code_samples(query, language=lang, token_budget=budget)
            return json.dumps({
                "status": "SUCCESS",
                "action": "code_sample_search",
                "query": query,
                "language": lang,
                "results": res.get("parsed") or res.get("raw_text")
            }, indent=2, ensure_ascii=False)

        res = client.search_docs(query, token_budget=budget)
        return json.dumps({
            "status": "SUCCESS",
            "action": "docs_search",
            "query": query,
            "results": res.get("parsed") or res.get("raw_text")
        }, indent=2, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "ERROR", "message": str(e)}, indent=2, ensure_ascii=False)

def tool_audit_code_best_practices(args: Dict[str, Any]) -> str:
    """Audits PowerShell and YAML code against official Microsoft best practices using local static analysis and Learn MCP grounding."""
    try:
        import MicrosoftBestPracticeAuditor as ms_auditor
        auditor = ms_auditor.get_auditor()

        code = args.get("code", "")
        file_path = args.get("file_path")
        language = args.get("language")
        enrich = bool(args.get("enrich_with_learn_mcp", True))

        if not code and file_path and os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    code = f.read()
            except Exception as e:
                return json.dumps({"status": "ERROR", "message": f"Failed to read file '{file_path}': {e}"}, ensure_ascii=False)

        if not code:
            return json.dumps({"status": "ERROR", "message": "Neither 'code' nor a valid existing 'file_path' was provided."}, ensure_ascii=False)

        audit_res = auditor.audit_code(code_text=code, file_path=file_path, language=language, enrich_with_mcp=enrich)
        markdown_report = auditor.generate_markdown_report(audit_res)
        audit_res["markdown_report"] = markdown_report
        return json.dumps(audit_res, indent=2, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "ERROR", "message": str(e)}, indent=2, ensure_ascii=False)

def tool_swarm_orchestrate(args: Dict[str, Any]) -> str:
    action = args.get("action", "start")
    session_id = args.get("session_id")

    # 1. Action: Status polling
    if action == "status":
        if not session_id:
            raise ValueError("Status lekérdezéshez a 'session_id' megadása kötelező.")
        sess_file = os.path.join(CONFIG_DIR, "SwarmSessions", f"{session_id}.json")
        if not os.path.exists(sess_file):
            return json.dumps({
                "status": "NOT_FOUND",
                "session_id": session_id,
                "message": "A megadott munkamenet nem található."
            }, ensure_ascii=False)
        try:
            with open(sess_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return json.dumps({
                "session_id": session_id,
                "active": data.get("active", False),
                "current_phase": data.get("current_phase"),
                "current_phase_name": data.get("current_phase_name"),
                "elapsed_sec": data.get("elapsed_sec"),
                "nodes": [{"id": n.get("id"), "name": n.get("name"), "status": n.get("status")} for n in data.get("nodes", [])],
                "has_blueprint": bool(data.get("final_blueprint")),
                "final_blueprint_preview": (data.get("final_blueprint") or "")[:600] if data.get("final_blueprint") else None
            }, indent=2, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "ERROR", "message": str(e)}, ensure_ascii=False)

    # 2. Action: Start Swarm
    goal = args.get("goal")
    if not goal:
        raise ValueError("A 'goal' paraméter megadása kötelező.")
    context = args.get("context")
    context_files = args.get("context_files")
    sync = args.get("sync", False)
    mode = args.get("mode", "ensemble_audit")
    auto_inject = bool(args.get("auto_inject", True))
    web_search = args.get("web_search", None)
    thinking_level = args.get("thinking_level") or "HIGH"

    if not session_id:
        pfx_map = {
            "debate_v2": "debate_v2",
            "ensemble_audit": "ensemble_audit",
            "pa_yaml_audit": "pa_yaml_audit",
            "coding_v2": "coding_v2",
            "patch_v2": "coding_v2",
        }
        pfx = pfx_map.get(mode, "swarm")
        session_id = f"{pfx}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    if sync:
        res = swarm_engine.orchestrate_swarm(
            user_goal=goal,
            context=context,
            session_id=session_id,
            context_files=context_files,
            mode=mode,
            auto_inject=auto_inject,
            web_search=web_search,
            thinking_level=thinking_level
        )
        return json.dumps(res, indent=2, ensure_ascii=False)
    else:
        # Asynchronous Job Submission: return in < 0.5s to completely eliminate Antigravity 3-minute MCP timeouts!
        def run_in_background():
            try:
                swarm_engine.orchestrate_swarm(
                    user_goal=goal,
                    context=context,
                    session_id=session_id,
                    context_files=context_files,
                    mode=mode,
                    auto_inject=auto_inject,
                    web_search=web_search,
                    thinking_level=thinking_level
                )
            except Exception as e:
                tb = traceback.format_exc()
                log_debug(f"Background Swarm execution error for {session_id}: {e}\n{tb}")
                try:
                    sess_file = os.path.join(CONFIG_DIR, "SwarmSessions", f"{session_id}.json")
                    error_state = {
                        "session_id": session_id,
                        "active": False,
                        "current_phase": -1,
                        "current_phase_name": f"Hiba a Swarm végrehajtása közben: {str(e)}",
                        "error": str(e),
                        "traceback": tb,
                        "nodes": []
                    }
                    if os.path.exists(sess_file):
                        try:
                            with open(sess_file, "r", encoding="utf-8") as sf:
                                existing = json.load(sf)
                                existing["active"] = False
                                existing["current_phase_name"] = f"Swarm Hiba: {str(e)}"
                                existing["error"] = str(e)
                                existing["traceback"] = tb
                                for n in existing.get("nodes", []):
                                    if n.get("status") == "RUNNING":
                                        n["status"] = "FAILED"
                                error_state = existing
                        except Exception:
                            pass
                    swarm_engine.save_live_state(error_state)
                except Exception as save_err:
                    log_debug(f"Failed to record swarm error state: {save_err}")

        bg_thread = threading.Thread(target=run_in_background, daemon=True)
        bg_thread.start()

        return json.dumps({
            "status": "SUBMITTED",
            "session_id": session_id,
            "message": "A PharmaSwarm multi-ágens motor aszinkron elindult a Google Cloud Vertex AI-on. Zéró 3 perces MCP timeout; a feladat párhuzamosan fut.",
            "dashboard_url": "http://127.0.0.1:8090",
            "active": True,
            "goal": goal
        }, indent=2, ensure_ascii=False)

TOOLS_METADATA = [
    {
        "name": "vertex_health_check",
        "description": "Ellenőrzi a kapcsolatot a Google Cloud Vertex AI-hoz (Medi projekt), tesztelve pl. a gemini-4-hydrogen modellt a global végponton.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "location": {
                    "type": "string",
                    "description": "GCP régió (pl. global, us-central1)"
                },
                "model": {
                    "type": "string",
                    "description": "Teszthez használt modell (alapértelmezett: gemini-4-hydrogen)"
                }
            }
        }
    },
    {
        "name": "vertex_list_models",
        "description": "Kilistázza a Medi projektben ($300 keretből) igazoltan és azonnal elérhető Vertex AI modelleket.",
        "inputSchema": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "name": "vertex_get_billing_status",
        "description": "Kiolvassa és megjeleníti a $300 USD Google Cloud keret aktuális költését, hátramaradt összegét és %-át, valamint a kredit lejárati idejét. Opcionálisan lehetővé teszi a bázis egyenleg újrakalibrálását (set_balance_usd), ha a Google Cloud Console-ban vagy Agent Studioban végzett webes használat miatt eltérés keletkezett.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "set_balance_usd": {
                    "type": "number",
                    "description": "Opcionális: a GCP Console-on leolvasott pontos valós egyenleg (pl. 296.50), amire a helyi követőt szinkronizálni kell."
                },
                "expiration_date": {
                    "type": "string",
                    "description": "Opcionális: a lejárati dátum felülírása (YYYY-MM-DD)"
                }
            }
        }
    },
    {
        "name": "vertex_gemini_generate",
        "description": "Szöveggenerálás és mély érvelés végrehajtása a Google Cloud Vertex AI legújabb modelljeivel (alapértelmezett: gemini-4-carbon, vagy argon, hydrogen) a 300 USD keret terhére, automatikus token-, költéskövetéssel és gazdag forráskód-földeléssel (<grounding_files>).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "A modellnek küldendő prompt vagy konkrét feladat"
                },
                "context": {
                    "type": "string",
                    "description": "Bővített háttérkontextus, projektkövetelmények, hibalogok vagy specifikáció (<project_context>)"
                },
                "context_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Fájlok abszolút vagy relatív elérési útjai, amelyek tartalmát a modell automatikusan megkapja a kontextusban (<grounding_files>). Emellett a promptban vagy kontextusban szereplő létező fájlútvonalakat a rendszer automatikusan is felismeri és betölti."
                },
                "model": {
                    "type": "string",
                    "description": "Vertex AI modell azonosító (pl. gemini-4-neon, gemini-4-carbon, gemini-4-argon, gemini-4-hydrogen, gemini-3.8-flash)"
                },
                "system_instruction": {
                    "type": "string",
                    "description": "Rendszerutasítás a modell viselkedésének meghatározásához (alapértelmezetten a VertexStudio Enterprise Architect rendszerutasítás lép életbe)"
                },
                "temperature": {
                    "type": "number",
                    "description": "Kreativitási fok (0.0 - 2.0). Alapértelmezett: 0.2 a maximális mérnöki pontosságért és zéró hallucinációért."
                },
                "thinking_level": {
                    "type": "string",
                    "description": "Gondolkodási mélység: 'LOW', 'MEDIUM', 'HIGH', 'MINIMAL', 'XHIGH'. Alapértelmezett: Carbon és Argon esetén HIGH, Hydrogen esetén LOW.",
                    "enum": ["LOW", "MEDIUM", "HIGH", "MINIMAL", "XHIGH", "low", "medium", "high", "minimal", "xhigh"]
                },
                "max_output_tokens": {
                    "type": "integer",
                    "description": "Maximális kimeneti tokenek száma (Gemini 4 modelleknél: 300000, régebbi modelleknél max: 65536)"
                },
                "location": {
                    "type": "string",
                    "description": "GCP régió (alapértelmezetten automatikusan felismeri)"
                }
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "vertex_analyze_document",
        "description": "Hosszú vagy szkennelt dokumentumok (szerződések, árajánlatok, szakvélemények PDF, DOCX, TXT vagy kép) mélyelemzése a Gemini 4 Carbon vagy Gemini 2.5 Flash modellekkel, költéskövetéssel.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "A dokumentum abszolút elérési útja a helyi lemezen"
                },
                "instruction": {
                    "type": "string",
                    "description": "Konkrét elemzési utasítás vagy elvárt JSON mezőséma"
                },
                "model": {
                    "type": "string",
                    "description": "Vertex AI modell azonosító (alapértelmezett: gemini-4-carbon)"
                },
                "location": {
                    "type": "string",
                    "description": "GCP régió (alapértelmezetten automatikus)"
                }
            },
            "required": ["file_path", "instruction"]
        }
    },
    {
        "name": "vertex_embed_text",
        "description": "Vektoros beágyazás (embeddings) generálása szövegekből a Vertex AI-on (text-embedding-004 vagy gemini-embedding-001) RAG kereséshez.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "A beágyazandó szöveg"
                },
                "model": {
                    "type": "string",
                    "description": "Embedding modell (alapértelmezett: text-embedding-004)"
                },
                "location": {
                    "type": "string",
                    "description": "GCP régió (alapértelmezett: us-central1)"
                }
            },
            "required": ["text"]
        }
    },
    {
        "name": "vertex_record_knowledge",
        "description": "Elmenti az internetes keresésekből, Microsoft Learn dokumentációból vagy jogszabályokból származó szabályokat, kódolási mintákat és megállapításokat az aktív beszélgetés tartós session tudástárába (SessionKnowledge). Ettől kezdve minden Vertex AI modell (Argon, Carbon, Hydrogen és a Swarm munkások) automatikusan és tartósan látja ezeket a háttérismereteket az egész csevegés során.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "A rögzítendő téma címe (pl. 'Power Apps AST Parser v3.24 szabályok', 'Sztv. 60. § devizaárfolyam elszámolás')"
                },
                "content": {
                    "type": "string",
                    "description": "A részletes technikai tartalom, kódrészlet, szabályrendszer vagy dokumentációs kivonat"
                },
                "source_url": {
                    "type": "string",
                    "description": "Opcionális forrás webcím / URL (pl. Microsoft Learn, GitHub, jogszabály link)"
                },
                "conversation_id": {
                    "type": "string",
                    "description": "Opcionális munkamenet azonosító (alapértelmezetten automatikusan felismeri az aktív csevegést)"
                }
            },
            "required": ["topic", "content"]
        }
    },
    {
        "name": "vertex_swarm_orchestrate",
        "description": "Aszinkron Multi-Agent Swarm futtatása gazdag forráskód-földeléssel (<grounding_files>) és EU KV-cache láncolással (Interactions API) a VertexStudio ERP céljaira: 4-fázisú Ensemble Audit ('ensemble_audit'), Dialectic Debate V2 ('debate_v2') vagy Closed-Loop Coding V2 ('coding_v2').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["start", "status"],
                    "description": "Művelet: 'start' (alapértelmezett, új aszinkron swarm indítása) vagy 'status' (folyamatban lévő session állapotának lekérdezése)"
                },
                "session_id": {
                    "type": "string",
                    "description": "Munkamenet azonosító (status lekérdezéshez kötelező, start esetén opcionális)"
                },
                "goal": {
                    "type": "string",
                    "description": "Az átfogó üzleti vagy architektúrális feladat (start esetén kötelező)"
                },
                "context": {
                    "type": "string",
                    "description": "Bővített specifikáció, háttéradat, hibalog vagy szabályrendszer (<project_context>)"
                },
                "context_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Fájlok abszolút vagy relatív elérési útjai, amelyeket a Swarm minden fázisa és munkása (Director, Workers, Audit, Aggregator) megkap a kontextusában a nulla hallucináció érdekében"
                },
                "sync": {
                    "type": "boolean",
                    "description": "Szinkron blokkoló futtatás (alapértelmezett: false, azaz azonnali aszinkron indítás 3 perces MCP timeout nélkül)"
                },
                "mode": {
                    "type": "string",
                    "enum": ["ensemble_audit", "debate_v2", "coding_v2", "pa_yaml_audit"],
                    "description": "Swarm futtatási mód ('ensemble_audit', 'debate_v2', 'coding_v2', vagy 'pa_yaml_audit' a Power Apps YAML + Microsoft Learn MCP alapú mélyaudithoz)"
                },
                "thinking_level": {
                    "type": "string",
                    "enum": ["LOW", "MEDIUM", "HIGH", "XHIGH"],
                    "description": "Gondolkodási mélység (alapértelmezett: 'HIGH'; coding_v2/debate_v2/ensemble_audit módban 'XHIGH' opcionális plafonként)"
                }
            }
        }
    },
    {
        "name": "vertex_microsoft_learn_search",
        "description": "Közvetlen keresés, kódminta-lekérés vagy cikkletöltés a hivatalos Microsoft Learn MCP szerverről (https://learn.microsoft.com/api/mcp). Hiteles Microsoft dokumentáció, Azure SDK, PowerShell és Power Platform architektúra irányelvek lehívására.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keresési kifejezés, téma vagy URL (pl. 'PSScriptAnalyzer PSAvoidUsingWriteHost', 'Power Apps YAML source code', 'https://learn.microsoft.com/...')"
                },
                "action": {
                    "type": "string",
                    "enum": ["search", "code", "fetch"],
                    "description": "Művelet: 'search' (dokumentáció keresés), 'code' (ellenőrzött kódminták keresése), 'fetch' (teljes cikk Markdown formátumban)"
                },
                "language": {
                    "type": "string",
                    "description": "Opcionális programozási nyelv kódmintákhoz (pl. powershell, csharp, python, yaml, typescript)"
                },
                "token_budget": {
                    "type": "integer",
                    "description": "Opcionális kontextus token korlát (alapértelmezett: 2000)"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "vertex_audit_best_practices",
        "description": "Feltöltött vagy megadott PowerShell és Power Apps/Azure YAML forráskódok teljes körű auditálása a hivatalos Microsoft Best Practice és kódolási szabályok szerint. Lokális determinisztikus statikus kódellenőrzést (PSScriptAnalyzer, Modern Controls PA2108/PA2109/PA1001) kombinál a Microsoft Learn MCP szerver élő referenciáival és kódmintáival.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Az auditálandó forráskód szövege"
                },
                "file_path": {
                    "type": "string",
                    "description": "Opcionális fájl elérési út (ha a lemezről kell beolvasni, pl. .ps1 vagy .pa.yaml)"
                },
                "language": {
                    "type": "string",
                    "enum": ["powershell", "yaml", "payaml", "fxyaml"],
                    "description": "Opcionális nyelv megjelölés (alapértelmezetten automatikusan felismeri)"
                },
                "enrich_with_learn_mcp": {
                    "type": "boolean",
                    "description": "Hivatalos Microsoft Learn MCP dokumentáció és javítási minta automatikus lehívása a feltárt szabályokhoz (alapértelmezett: true)"
                }
            }
        }
    },
    {
        "name": "vertex_gemini_decide",
        "description": "Calibrated Decisions API (gemini-decision-1) for fast yes/no (noul), multi-choice (choice), and rubric scoring (score) evaluations across shared input with zero output tokens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {
                    "type": "string",
                    "description": "Shared context text or prompt prefix evaluated across all decision questions."
                },
                "questions": {
                    "type": "object",
                    "description": "Map of question_id -> {type: 'noul'|'choice'|'score', instructions: '...', criteria: ...}"
                },
                "model": {
                    "type": "string",
                    "description": "Decision model ID (default: gemini-decision-1)"
                }
            },
            "required": ["input", "questions"]
        }
    },
    {
        "name": "vertex_managed_agent",
        "description": "Runs a Google GenAI Managed Agent (deep-research-preview-04-2026 or antigravity-preview-09-2026) asynchronously via Interactions API background polling.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {
                    "type": "string",
                    "enum": ["deep-research-preview-04-2026", "deep-research-max-preview-04-2026", "antigravity-preview-09-2026"],
                    "description": "Managed agent identifier"
                },
                "input": {
                    "type": "string",
                    "description": "Task or research prompt"
                },
                "previous_interaction_id": {
                    "type": "string",
                    "description": "Optional previous interaction ID for multi-turn continuation"
                },
                "system_instruction": {
                    "type": "string",
                    "description": "Optional system instruction override"
                }
            },
            "required": ["input"]
        }
    }
]

def main():
    if sys.platform == "win32":
        import io
        sys.stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

    # Isolate real stdout for MCP JSON-RPC protocol framing; redirect sys.stdout to sys.stderr
    # so stray prints from any library never corrupt MCP communication.
    _mcp_stdout = sys.stdout
    sys.stdout = sys.stderr

    def send_mcp_response(payload: dict):
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        _mcp_stdout.write(line)
        _mcp_stdout.flush()

    log_debug("Starting Vertex AI MCP Stdio Server (with Swarm & Billing Tracker)...")
    for line in sys.stdin:
        line = line.strip().lstrip('\ufeff')
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as e:
            log_debug(f"JSON parse error: {e}")
            continue

        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params", {})

        if method == "initialize":
            res = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {
                        "tools": {}
                    },
                    "serverInfo": {
                        "name": "vertex-ai-bridge",
                        "version": "2.0.0"
                    }
                }
            }
            send_mcp_response(res)

        elif method == "notifications/initialized":
            log_debug("Client initialized.")

        elif method == "ping":
            res = {"jsonrpc": "2.0", "id": req_id, "result": {}}
            send_mcp_response(res)

        elif method == "tools/list":
            res = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": TOOLS_METADATA
                }
            }
            send_mcp_response(res)

        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments", {})
            try:
                if tool_name == "vertex_health_check":
                    output = tool_health_check(tool_args)
                elif tool_name == "vertex_list_models":
                    output = tool_list_models(tool_args)
                elif tool_name == "vertex_get_billing_status":
                    output = tool_get_billing_status(tool_args)
                elif tool_name == "vertex_gemini_generate":
                    output = tool_gemini_generate(tool_args)
                elif tool_name == "vertex_analyze_document":
                    output = tool_analyze_document(tool_args)
                elif tool_name == "vertex_embed_text":
                    output = tool_embed_text(tool_args)
                elif tool_name == "vertex_record_knowledge":
                    output = tool_record_knowledge(tool_args)
                elif tool_name == "vertex_swarm_orchestrate":
                    output = tool_swarm_orchestrate(tool_args)
                elif tool_name == "vertex_microsoft_learn_search":
                    output = tool_microsoft_learn_search(tool_args)
                elif tool_name == "vertex_audit_best_practices":
                    output = tool_audit_code_best_practices(tool_args)
                elif tool_name == "vertex_gemini_decide":
                    output = tool_gemini_decide(tool_args)
                elif tool_name == "vertex_managed_agent":
                    output = tool_managed_agent(tool_args)
                else:
                    raise ValueError(f"Ismeretlen eszköz: {tool_name}")

                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": output
                            }
                        ]
                    }
                }
            except Exception as e:
                log_debug(f"Tool execution error: {traceback.format_exc()}")
                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32603,
                        "message": str(e)
                    }
                }
            send_mcp_response(res)

        else:
            if req_id is not None:
                res = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32601,
                        "message": f"Method '{method}' not found."
                    }
                }
                send_mcp_response(res)

if __name__ == "__main__":
    main()
