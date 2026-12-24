# -*- coding: utf-8 -*-
"""
VertexOpenAiProxy.py
OpenAI-kompatibilis API végpont Cline és OmniRoute, valamint natív Gemini-kérésű VS Code Copilot integrációhoz.
Kiszolgálja a /v1/models és /v1/chat/completions hívásokat a Google Cloud Vertex AI-n keresztül.
"""

import os
import sys
import json
import hashlib
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.dirname(SCRIPT_DIR)
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexAiMcpBridge as bridge
import VertexBillingTracker as tracker
try:
    import VertexModelRegistry as registry
except ImportError:
    registry = None

AVAILABLE_MODELS = [
    {
        "id": "gemini-4-neon",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Frontier Multimodal Deep Reasoning & Implementation (Gemini 4 Neon)"
    },
    {
        "id": "gemini-4-carbon",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Frontier Reasoning & Architecture Director (Gemini 4 Carbon)"
    },
    {
        "id": "gemini-4-argon",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Enterprise Engineering & Compliance Auditor (Gemini 4 Argon)"
    },
    {
        "id": "gemini-4-hydrogen",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Agile Speed Worker & Power Fx Code Generator (Gemini 4 Hydrogen)"
    },
    {
        "id": "gemini-3.8-flash",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "High-Efficiency Multimodal Reasoning (Gemini 3.8 Flash)"
    },
    {
        "id": "gemini-3.1-pro-preview",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Creative GUI/UX Layout Brainstorming (Gemini 3.1 Pro Preview)"
    },
    {
        "id": "gemini-2.5-pro",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Gemini 2.5 Pro Foundation Model"
    },
    {
        "id": "gemini-2.5-flash",
        "object": "model",
        "created": 1700000000,
        "owned_by": "google-vertex-ai",
        "description": "Gemini 2.5 Flash High-Speed Model"
    }
]

_MODEL_CACHE_TTL_SECONDS = 300
_MODEL_CACHE: Dict[tuple, tuple] = {}
_MODEL_CACHE_LOCK = threading.Lock()
# These models returned meaningful generateContent responses through this proxy
# with the configured AI Studio key. Discovery alone does not prove usability.
_STUDIO_VERIFIED_CHAT_MODEL_IDS = {
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemma-4-26b-a4b-it",
}


def _is_proxy_chat_model(model: Dict[str, Any]) -> bool:
    if model.get("deprecated"):
        return False
    model_id = str(model.get("id") or "").lower()
    return bool(model_id) and not any(
        marker in model_id
        for marker in (
            "embedding", "image", "banana", "deep-research",
            "decision", "antigravity", "lyria", "robotics", "veo", "imagen",
        )
    )


def _get_studio_verified_chat_model_ids() -> set:
    ids = set(_STUDIO_VERIFIED_CHAT_MODEL_IDS) | {
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-argon",
        "gemini-3.5-flash",
    }
    cfg_path = os.path.join(CONFIG_DIR, "gcp_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
            extra = cfg.get("studio_verified_models")
            if isinstance(extra, list):
                ids.update(str(x).strip() for x in extra if str(x).strip())
        except Exception:
            pass
    return ids


def get_available_models(force_refresh: bool = False) -> List[Dict[str, Any]]:
    engine = bridge.get_effective_engine()
    key_fingerprint = ""
    if engine == "studio":
        api_key = bridge.get_active_gemini_api_key()
        key_fingerprint = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    cache_key = (engine, key_fingerprint)
    now = time.monotonic()

    with _MODEL_CACHE_LOCK:
        cached = _MODEL_CACHE.get(cache_key)
        if not force_refresh and cached and cached[0] > now:
            return [dict(model) for model in cached[1]]

    if engine == "studio":
        models = bridge.list_studio_models()
        verified_ids = _get_studio_verified_chat_model_ids()
        models = [
            model for model in models
            if model.get("id") in verified_ids
        ]
    elif registry:
        models = registry.list_available_models()
    else:
        models = AVAILABLE_MODELS

    models = [dict(model) for model in models if _is_proxy_chat_model(model)]
    if not models:
        raise RuntimeError(f"No chat-compatible models are available for the {engine} engine.")

    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE[cache_key] = (
            time.monotonic() + _MODEL_CACHE_TTL_SECONDS,
            [dict(model) for model in models],
        )
    return models


def get_models_list_response(force_refresh: bool = False) -> Dict[str, Any]:
    return {
        "object": "list",
        "data": get_available_models(force_refresh=force_refresh),
    }


def _resolve_requested_model(model_id: str, models: List[Dict[str, Any]], engine: str) -> Optional[str]:
    available_ids = {item["id"] for item in models}
    if model_id in available_ids:
        return model_id
    try:
        resolved = bridge.resolve_model_name(model_id, engine=engine)
    except ValueError:
        return None
    return resolved if resolved in available_ids else None


def _build_thinking_config(model_id: str, level: str):
    if registry:
        return registry.build_thinking_config(model_id, thinking_level=level, include_thoughts=True)
    from google.genai import types

    normalized_model = model_id.lower()
    normalized_level = level.lower().strip()
    if normalized_model.startswith("gemma-"):
        return None
    if "2.5" in normalized_model:
        budget_map = {
            "low": 1024,
            "medium": 4096,
            "high": 8192,
            "xhigh": 16384,
            "minimal": 0,
            "off": 0,
        }
        return types.ThinkingConfig(
            thinking_budget=budget_map.get(normalized_level, -1),
            include_thoughts=True,
        )
    if not normalized_model.startswith("gemini-"):
        return None

    thinking_map = {
        "low": types.ThinkingLevel.LOW,
        "medium": types.ThinkingLevel.MEDIUM,
        "high": types.ThinkingLevel.HIGH,
        "minimal": types.ThinkingLevel.MINIMAL,
        "xhigh": "XHIGH",
    }
    return types.ThinkingConfig(
        thinking_level=thinking_map.get(
            normalized_level, types.ThinkingLevel.HIGH
        ),
        include_thoughts=True,
    )


def _ensure_final_user_turn(contents):
    from google.genai import types

    if not contents or contents[-1].role != "user":
        contents.append(types.Content(
            role="user",
            parts=[types.Part.from_text(text="Continue.")],
        ))
    return contents


def _split_function_response_parts(contents):
    from google.genai import types

    normalized = []
    for content in contents:
        parts = content.parts or []
        function_responses = [part for part in parts if part.function_response is not None]
        other_parts = [part for part in parts if part.function_response is None]
        if content.role == "user" and function_responses and other_parts:
            normalized.append(types.Content(role="user", parts=function_responses))
            normalized.append(types.Content(role="user", parts=other_parts))
        else:
            normalized.append(content)
    return normalized


def handle_copilot_generate_content(body: Dict[str, Any], handler) -> None:
    """Streams a native Gemini request for the local VS Code Copilot provider."""
    from google.genai import types

    model = body.get("model")
    if not isinstance(model, str):
        handler.send_json_response({
            "error": {
                "message": "A valid model ID is required.",
                "type": "invalid_request_error"
            }
        }, status_code=400)
        return

    engine = bridge.get_effective_engine()
    try:
        available_models = get_available_models()
    except Exception as exc:
        handler.send_json_response({
            "error": {
                "message": f"Could not load models for the active engine: {exc}",
                "type": "model_catalog_error"
            }
        }, status_code=502)
        return

    resolved_model = _resolve_requested_model(model, available_models, engine)
    if not resolved_model:
        handler.send_json_response({
            "error": {
                "message": f"Unsupported {engine.capitalize()} model '{model}' (not available for the active {engine} engine).",
                "type": "invalid_request_error"
            }
        }, status_code=400)
        return
    model = resolved_model

    try:
        raw_contents = body.get("contents", [])
        if not isinstance(raw_contents, list):
            raise ValueError("contents must be a list")
        contents = [types.Content.model_validate(item) for item in raw_contents]
        contents = _split_function_response_parts(contents)
        _ensure_final_user_turn(contents)

        config_data = body.get("generationConfig") or {}
        if not isinstance(config_data, dict):
            raise ValueError("generationConfig must be an object")
        config_data = dict(config_data)
        for key in ("systemInstruction", "tools", "toolConfig"):
            if key in body:
                config_data[key] = body[key]
        config = types.GenerateContentConfig.model_validate(config_data)
    except (TypeError, ValueError) as exc:
        handler.send_json_response({
            "error": {
                "message": str(exc),
                "type": "invalid_request_error"
            }
        }, status_code=400)
        return

    try:
        client = bridge.get_client(location=bridge.resolve_location(model))
        response_stream = iter(client.models.generate_content_stream(
            model=model,
            contents=contents,
            config=config
        ))
        first_chunk = next(response_stream, None)
    except Exception as exc:
        status_code = getattr(exc, "code", None)
        if not isinstance(status_code, int) or not 400 <= status_code < 500:
            status_code = 502
        handler.send_json_response({
            "error": {
                "message": f"Vertex AI request failed: {exc}",
                "type": "vertex_ai_error"
            }
        }, status_code=status_code)
        return

    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "close")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
    handler.end_headers()
    handler.close_connection = True

    latest_usage = None

    def write_chunk(chunk) -> None:
        nonlocal latest_usage
        payload = chunk.model_dump(mode="json", by_alias=True, exclude_none=True)
        handler.wfile.write(
            f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        )
        handler.wfile.flush()
        latest_usage = getattr(chunk, "usage_metadata", None) or latest_usage

    try:
        if first_chunk is not None:
            write_chunk(first_chunk)
        for chunk in response_stream:
            write_chunk(chunk)

        if latest_usage:
            prompt_tokens = getattr(latest_usage, "prompt_token_count", 0) or 0
            candidate_tokens = getattr(latest_usage, "candidates_token_count", 0) or 0
            thoughts_tokens = getattr(latest_usage, "thoughts_token_count", 0) or 0
            cached_tokens = getattr(latest_usage, "cached_content_token_count", 0) or 0
            tracker.record_usage(
                model=model,
                prompt_tokens=prompt_tokens,
                candidate_tokens=candidate_tokens,
                total_tokens=prompt_tokens + candidate_tokens + thoughts_tokens,
                thoughts_tokens=thoughts_tokens,
                cached_tokens=cached_tokens,
                engine=engine,
                process_id="vscode-proxy"
            )
    except Exception as exc:
        error = {"error": {"message": f"Vertex AI stream failed: {exc}"}}
        handler.wfile.write(
            f"data: {json.dumps(error, ensure_ascii=False)}\n\n".encode("utf-8")
        )
        handler.wfile.flush()

def handle_chat_completion(body: Dict[str, Any], handler) -> None:
    """
    Kezeli az OpenAI-kompatibilis chat completions kérést.
    Támogatja mind a streaming (text/event-stream), mind a standard JSON választ.
    """
    if "contents" in body:
        handle_copilot_generate_content(body, handler)
        return

    req_model = body.get("model", "gemini-4-argon")
    if not isinstance(req_model, str):
        handler.send_json_response({
            "error": {
                "message": "A valid model ID is required.",
                "type": "invalid_request_error"
            }
        }, status_code=400)
        return

    # Clean model name if passed with prefixes or suffixes like :high, :xhigh, :low, :medium
    model_clean = req_model.lower().strip()
    thinking_level = "HIGH"
    if ":xhigh" in model_clean:
        thinking_level = "XHIGH"
        model_clean = model_clean.replace(":xhigh", "")
    elif ":low" in model_clean:
        thinking_level = "LOW"
        model_clean = model_clean.replace(":low", "")
    elif ":medium" in model_clean or ":med" in model_clean:
        thinking_level = "MEDIUM"
        model_clean = model_clean.replace(":medium", "").replace(":med", "")
    elif ":high" in model_clean:
        thinking_level = "HIGH"
        model_clean = model_clean.replace(":high", "")

    engine = bridge.get_effective_engine()
    try:
        available_models = get_available_models()
    except Exception as exc:
        handler.send_json_response({
            "error": {
                "message": f"Could not load models for the active engine: {exc}",
                "type": "model_catalog_error"
            }
        }, status_code=502)
        return
    canonical_model = _resolve_requested_model(model_clean, available_models, engine)
    if not canonical_model:
        handler.send_json_response({
            "error": {
                "message": f"Unsupported {engine.capitalize()} model '{model_clean}' (not available for the active {engine} engine).",
                "type": "invalid_request_error"
            }
        }, status_code=400)
        return

    messages = body.get("messages", [])
    stream = body.get("stream", False)
    raw_temp = body.get("temperature")
    raw_top_p = body.get("top_p")
    raw_top_k = body.get("top_k")
    raw_seed = body.get("seed")
    raw_stop = body.get("stop")
    raw_max_tokens = body.get("max_tokens") or body.get("max_completion_tokens")
    raw_tools = body.get("tools") or []

    # Parse messages into system instruction and contents (with OpenAI tool_calls, tool responses, and image_url support)
    import base64 as _b64
    from google.genai import types
    system_parts = []
    contents = []
    tool_call_names: Dict[str, str] = {}

    def _openai_content_to_parts(raw_content: Any) -> List[Any]:
        parts_out: List[Any] = []
        if isinstance(raw_content, list):
            for p in raw_content:
                if not isinstance(p, dict):
                    continue
                ptype = p.get("type")
                if ptype == "text" and p.get("text"):
                    parts_out.append(types.Part.from_text(text=str(p["text"])))
                elif ptype == "image_url":
                    url_val = p.get("image_url")
                    if isinstance(url_val, dict):
                        url_val = url_val.get("url", "")
                    url_str = str(url_val or "").strip()
                    if url_str.startswith("data:") and ";base64," in url_str:
                        header, b64_data = url_str.split(";base64,", 1)
                        mime_t = header[5:] or "image/png"
                        try:
                            parts_out.append(types.Part.from_bytes(data=_b64.b64decode(b64_data), mime_type=mime_t))
                        except Exception:
                            pass
                    elif url_str.startswith(("http://", "https://")):
                        parts_out.append(types.Part.from_uri(file_uri=url_str, mime_type="image/jpeg"))
        elif raw_content is not None and str(raw_content) != "":
            parts_out.append(types.Part.from_text(text=str(raw_content)))
        return parts_out

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")

        if role == "system":
            if isinstance(content, list):
                system_parts.append(" ".join(str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") == "text"))
            elif content:
                system_parts.append(str(content))
        elif role == "user":
            u_parts = _openai_content_to_parts(content)
            if u_parts:
                contents.append(types.Content(role="user", parts=u_parts))
        elif role in ("assistant", "model"):
            m_parts = _openai_content_to_parts(content)
            for tc in (msg.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                tc_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}")
                tc_name = str(fn.get("name") or "")
                if tc_name:
                    tool_call_names[tc_id] = tc_name
                    raw_args = fn.get("arguments")
                    parsed_args: Dict[str, Any] = {}
                    if isinstance(raw_args, dict):
                        parsed_args = raw_args
                    elif isinstance(raw_args, str) and raw_args.strip():
                        try:
                            parsed_args = json.loads(raw_args)
                        except Exception:
                            parsed_args = {}
                    m_parts.append(types.Part.from_function_call(name=tc_name, args=parsed_args))
            if m_parts:
                contents.append(types.Content(role="model", parts=m_parts))
        elif role == "tool":
            tc_id = str(msg.get("tool_call_id") or "")
            fn_name = str(msg.get("name") or tool_call_names.get(tc_id) or "tool")
            res_text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            try:
                res_obj = json.loads(res_text) if isinstance(res_text, str) and res_text.strip().startswith("{") else {"result": res_text}
            except Exception:
                res_obj = {"result": res_text}
            if not isinstance(res_obj, dict):
                res_obj = {"result": res_obj}
            contents.append(types.Content(
                role="user",
                parts=[types.Part.from_function_response(name=fn_name, response=res_obj)]
            ))

    if not contents:
        contents.append(types.Content(
            role="user",
            parts=[types.Part.from_text(text="Hello!")]
        ))
    contents = _split_function_response_parts(contents)
    _ensure_final_user_turn(contents)

    gemini_tools: Optional[List[Any]] = None
    if isinstance(raw_tools, list) and raw_tools:
        fn_decls = []
        try:
            import McpClientManager as mcm
        except Exception:
            mcm = None
        for t in raw_tools:
            if not isinstance(t, dict) or t.get("type") != "function":
                continue
            fn = t.get("function") or {}
            fname = str(fn.get("name") or "").strip()
            if not fname:
                continue
            params = fn.get("parameters") or {"type": "object", "properties": {}}
            if mcm and hasattr(mcm, "_sanitize_schema_for_gemini"):
                params = mcm._sanitize_schema_for_gemini(params)
            fn_decls.append(types.FunctionDeclaration(
                name=fname,
                description=str(fn.get("description") or ""),
                parameters=params,
            ))
        if fn_decls:
            gemini_tools = [types.Tool(function_declarations=fn_decls)]

    system_instruction = "\n\n".join(system_parts) if system_parts else None

    # Determine domain & auto-inject dataverse manifest if ERP
    combined_check = (str(system_instruction or "") + " " + " ".join([m.get("content", "") for m in messages if isinstance(m.get("content"), str)])).lower()
    is_erp = any(k in combined_check for k in ["dataverse", "vállalatirányítás", "mc_", "számla", "ajánlat", "timesheet", "erp", "pa.yaml", "power apps"])

    grounding_rules = []
    if is_erp:
        manifest_p = os.path.join(CONFIG_DIR, "dataverse_19_tables_manifest.json")
        if os.path.exists(manifest_p):
            try:
                with open(manifest_p, "r", encoding="utf-8") as mf:
                    grounding_rules.append(f"<file path=\"Config/dataverse_19_tables_manifest.json\">\n{mf.read()}\n</file>")
            except Exception:
                pass
        optionsets_p = os.path.join(CONFIG_DIR, "dataverse_optionsets_registry.json")
        if os.path.exists(optionsets_p):
            try:
                with open(optionsets_p, "r", encoding="utf-8") as of:
                    grounding_rules.append(f"<file path=\"Config/dataverse_optionsets_registry.json\">\n{of.read()}\n</file>")
            except Exception:
                pass

    if grounding_rules:
        grounding_prefix = "\n\nDATAVERSE SÉMA ÉS OPCIÓSKÉSZLET REKORDOK:\n" + "\n\n".join(grounding_rules)
        system_instruction = (system_instruction or "") + grounding_prefix

    # Call Vertex AI client
    client = bridge.get_client(location=bridge.resolve_location(canonical_model))
    from google.genai import types

    tl_str = str(thinking_level).lower().strip()
    m_clean = canonical_model.lower()

    if registry:
        stop_list = [raw_stop] if isinstance(raw_stop, str) else (list(raw_stop) if isinstance(raw_stop, list) else None)
        config = registry.build_generate_content_config(
            model_name=canonical_model,
            system_instruction=system_instruction,
            thinking_level=tl_str.upper(),
            temperature=float(raw_temp) if raw_temp is not None else None,
            max_output_tokens=int(raw_max_tokens) if raw_max_tokens is not None else None,
            tools=gemini_tools,
            engine=engine,
            top_p=float(raw_top_p) if raw_top_p is not None else None,
            top_k=float(raw_top_k) if raw_top_k is not None else None,
            seed=int(raw_seed) if raw_seed is not None else None,
            stop_sequences=stop_list,
        )
    else:
        max_tokens = int(raw_max_tokens) if raw_max_tokens is not None else 65536
        th_config = _build_thinking_config(m_clean, tl_str)
        config_kwargs: Dict[str, Any] = {
            "max_output_tokens": int(max_tokens),
        }
        if raw_temp is not None and not any(k in m_clean for k in ("gemini-4", "neon", "carbon", "hydrogen", "argon")):
            config_kwargs["temperature"] = float(raw_temp)
        if th_config is not None:
            config_kwargs["thinking_config"] = th_config
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        config = types.GenerateContentConfig(**config_kwargs)

    cmpl_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created_ts = int(time.time())

    if stream:
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "keep-alive")
        handler.send_header("Access-Control-Allow-Origin", "*")
        handler.send_header("Access-Control-Allow-Headers", "*")
        handler.end_headers()

        accumulated_text = []
        accumulated_thoughts = []
        accumulated_tool_calls = []
        prompt_tokens = 0
        candidate_tokens = 0
        thoughts_tokens = 0
        cached_tokens = 0

        try:
            response_stream = client.models.generate_content_stream(
                model=canonical_model,
                contents=contents,
                config=config
            )

            for chunk in response_stream:
                if hasattr(chunk, "candidates") and chunk.candidates:
                    cand = chunk.candidates[0]
                    if cand.content and cand.content.parts:
                        for part in cand.content.parts:
                            fc = getattr(part, "function_call", None)
                            if fc and getattr(fc, "name", None):
                                tc_idx = len(accumulated_tool_calls)
                                tc_id = getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:8]}"
                                tc_args = json.dumps(dict(getattr(fc, "args", None) or {}), ensure_ascii=False)
                                accumulated_tool_calls.append({
                                    "index": tc_idx,
                                    "id": tc_id,
                                    "type": "function",
                                    "function": {"name": fc.name, "arguments": tc_args},
                                })
                                sse_chunk = {
                                    "id": cmpl_id,
                                    "object": "chat.completion.chunk",
                                    "created": created_ts,
                                    "model": canonical_model,
                                    "choices": [{
                                        "index": 0,
                                        "delta": {
                                            "tool_calls": [{
                                                "index": tc_idx,
                                                "id": tc_id,
                                                "type": "function",
                                                "function": {"name": fc.name, "arguments": tc_args},
                                            }]
                                        },
                                        "finish_reason": None
                                    }]
                                }
                                handler.wfile.write(f"data: {json.dumps(sse_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                                handler.wfile.flush()
                                continue
                            is_thought = getattr(part, "thought", False)
                            p_text = getattr(part, "text", "") or ""
                            if p_text:
                                if is_thought:
                                    accumulated_thoughts.append(p_text)
                                    sse_chunk = {
                                        "id": cmpl_id,
                                        "object": "chat.completion.chunk",
                                        "created": created_ts,
                                        "model": canonical_model,
                                        "choices": [
                                            {
                                                "index": 0,
                                                "delta": {"reasoning_content": p_text},
                                                "finish_reason": None
                                            }
                                        ]
                                    }
                                    handler.wfile.write(f"data: {json.dumps(sse_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                                    handler.wfile.flush()
                                else:
                                    accumulated_text.append(p_text)
                                    sse_chunk = {
                                        "id": cmpl_id,
                                        "object": "chat.completion.chunk",
                                        "created": created_ts,
                                        "model": canonical_model,
                                        "choices": [
                                            {
                                                "index": 0,
                                                "delta": {"content": p_text},
                                                "finish_reason": None
                                            }
                                        ]
                                    }
                                    handler.wfile.write(f"data: {json.dumps(sse_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                                    handler.wfile.flush()

                if hasattr(chunk, "usage_metadata") and chunk.usage_metadata:
                    um = chunk.usage_metadata
                    prompt_tokens = getattr(um, "prompt_token_count", prompt_tokens) or prompt_tokens
                    candidate_tokens = getattr(um, "candidates_token_count", candidate_tokens) or candidate_tokens
                    thoughts_tokens = getattr(um, "thoughts_token_count", thoughts_tokens) or thoughts_tokens
                    cached_tokens = getattr(um, "cached_content_token_count", cached_tokens) or cached_tokens

            # Finish chunk
            final_chunk = {
                "id": cmpl_id,
                "object": "chat.completion.chunk",
                "created": created_ts,
                "model": canonical_model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {},
                        "finish_reason": "tool_calls" if accumulated_tool_calls else "stop"
                    }
                ]
            }
            handler.wfile.write(f"data: {json.dumps(final_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()

            # Record usage
            full_ans = "".join(accumulated_text)
            if not candidate_tokens:
                candidate_tokens = max(1, len(full_ans) // 4)
            if not prompt_tokens:
                prompt_tokens = 500
            total_tokens = prompt_tokens + candidate_tokens + thoughts_tokens
            tracker.record_usage(
                model=canonical_model,
                prompt_tokens=prompt_tokens,
                candidate_tokens=candidate_tokens,
                total_tokens=total_tokens,
                thoughts_tokens=thoughts_tokens,
                cached_tokens=cached_tokens,
                engine=engine,
                process_id="vscode-proxy"
            )

        except Exception as e:
            err_chunk = {
                "error": {
                    "message": f"Vertex AI API Hiba: {str(e)}",
                    "type": "vertex_ai_error",
                    "code": 500
                }
            }
            handler.wfile.write(f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()

    else:
        # Non-streaming response
        try:
            resp = client.models.generate_content(
                model=canonical_model,
                contents=contents,
                config=config
            )
            thought_parts = []
            answer_parts = []
            tool_calls_out = []
            if hasattr(resp, "candidates") and resp.candidates and resp.candidates[0].content:
                for part in resp.candidates[0].content.parts:
                    fc = getattr(part, "function_call", None)
                    if fc and getattr(fc, "name", None):
                        tool_calls_out.append({
                            "id": getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:8]}",
                            "type": "function",
                            "function": {
                                "name": fc.name,
                                "arguments": json.dumps(dict(getattr(fc, "args", None) or {}), ensure_ascii=False),
                            },
                        })
                    elif getattr(part, "thought", False):
                        thought_parts.append(getattr(part, "text", "") or "")
                    elif getattr(part, "text", None):
                        answer_parts.append(part.text)

            ans_text = "".join(answer_parts).strip() or ("" if tool_calls_out else (resp.text or ""))
            reasoning_text = "".join(thought_parts).strip()

            prompt_tokens = 0
            candidate_tokens = 0
            thoughts_tokens = 0
            cached_tokens = 0
            if hasattr(resp, "usage_metadata") and resp.usage_metadata:
                prompt_tokens = getattr(resp.usage_metadata, "prompt_token_count", 0) or 0
                candidate_tokens = getattr(resp.usage_metadata, "candidates_token_count", 0) or 0
                thoughts_tokens = getattr(resp.usage_metadata, "thoughts_token_count", 0) or 0
                cached_tokens = getattr(resp.usage_metadata, "cached_content_token_count", 0) or 0

            total_tokens = prompt_tokens + candidate_tokens + thoughts_tokens
            tracker.record_usage(
                model=canonical_model,
                prompt_tokens=prompt_tokens,
                candidate_tokens=candidate_tokens,
                total_tokens=total_tokens,
                thoughts_tokens=thoughts_tokens,
                cached_tokens=cached_tokens,
                engine=engine,
                process_id="vscode-proxy"
            )

            msg_res: Dict[str, Any] = {
                "role": "assistant",
                "content": ans_text if (ans_text or not tool_calls_out) else None
            }
            if tool_calls_out:
                msg_res["tool_calls"] = tool_calls_out
            if reasoning_text:
                msg_res["reasoning_content"] = reasoning_text

            res_obj = {
                "id": cmpl_id,
                "object": "chat.completion",
                "created": created_ts,
                "model": canonical_model,
                "choices": [
                    {
                        "index": 0,
                        "message": msg_res,
                        "finish_reason": "tool_calls" if tool_calls_out else "stop"
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": candidate_tokens + thoughts_tokens,
                    "total_tokens": total_tokens,
                    "completion_tokens_details": {
                        "reasoning_tokens": thoughts_tokens
                    },
                    "prompt_tokens_details": {
                        "cached_tokens": cached_tokens
                    }
                }
            }
            handler.send_json_response(res_obj, status_code=200)
        except Exception as e:
            handler.send_json_response({
                "error": {
                    "message": f"Vertex AI API Hiba: {str(e)}",
                    "type": "vertex_ai_error",
                    "code": 500
                }
            }, status_code=500)
