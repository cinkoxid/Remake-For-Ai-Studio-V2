# -*- coding: utf-8 -*-
"""
McpClientManager.py - Machine-wide MCP Server Discovery, Tool Introspection & Execution.
Uses the official `mcp` Python SDK (v2.3.0: ClientSession, stdio_client, streamable_http_client)
and `MicrosoftLearnMcpClient` for Microsoft Learn Streamable HTTP MCP.
Also builds sanitized `google.genai.types.FunctionDeclaration` tool bindings for Gemini 3/4.
"""

import asyncio
import glob
import json
import os
import re
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexAtomicStore as vas
import McpSecretVault as msv

CONFIG_DIR = vas.resolve_config_dir(__file__)
MCP_TOOLS_CACHE_FILE = os.path.join(CONFIG_DIR, "mcp_tools_cache.json")
CUSTOM_SERVERS_FILE = os.path.join(CONFIG_DIR, "mcp_custom_servers.json")
MCP_AUDIT_FILE = os.path.join(CONFIG_DIR, "mcp_tools_audit.jsonl")
MCP_AUDIT_MAX_BYTES = 2 * 1024 * 1024
_tools_cache_store = vas.get_store(MCP_TOOLS_CACHE_FILE)
_custom_servers_store = vas.get_store(CUSTOM_SERVERS_FILE)
_MCP_AUDIT_LOCK = threading.Lock()
_SERVER_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$")
_VALID_AUTH_MODES = {"none", "bearer", "api_key_header", "custom_headers"}
_VALID_PERM_MODES = {"global", "readonly", "review", "allowlist", "turbo"}
_PRESET_ORDER = {"off": 0, "readonly": 1, "review": 2, "allowlist": 3, "turbo": 4}
_READONLY_BUILTIN_IDS = {"microsoft-learn", "gemini-docs"}

BUILTIN_MCP_SERVERS: Dict[str, Dict[str, Any]] = {
    "microsoft-learn": {
        "id": "microsoft-learn",
        "name": "Microsoft Learn MCP",
        "description": "Official Microsoft & Azure documentation, code samples, and best practices (https://learn.microsoft.com/api/mcp)",
        "transport": "streamable_http",
        "url": "https://learn.microsoft.com/api/mcp",
        "source": "builtin",
        "enabled": True,
        "self_bridge": False,
        "default_tools": [
            {
                "name": "microsoft_docs_search",
                "description": "Search official Microsoft Learn documentation for Azure, Power Platform, PowerShell, SQL Server, .NET, and M365.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"query": {"type": "string", "description": "Search query"}},
                    "required": ["query"],
                },
            },
            {
                "name": "microsoft_code_sample_search",
                "description": "Search official Microsoft Learn runnable code samples and snippets.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Code sample query"},
                        "language": {"type": "string", "description": "Optional language filter (powershell, python, csharp, yaml, etc.)"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "microsoft_docs_fetch",
                "description": "Fetch a complete Microsoft Learn article as Markdown by URL.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"url": {"type": "string", "description": "Microsoft Learn URL"}},
                    "required": ["url"],
                },
            },
        ],
    },
    "gemini-docs": {
        "id": "gemini-docs",
        "name": "Google Gemini API Docs MCP",
        "description": "Official Google Gemini API, Interactions API, and current SDK documentation (https://gemini-api-docs-mcp.dev)",
        "transport": "streamable_http",
        "url": "https://gemini-api-docs-mcp.dev",
        "source": "builtin",
        "enabled": True,
        "self_bridge": False,
        "default_tools": [
            {
                "name": "gemini_search_docs",
                "description": "Search current upstream Google Gemini API and SDK documentation (Interactions API, generate-content, Python/JS/Go/Java/.NET SDKs).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query (method names, class names, error types, or topic)"},
                        "limit": {"type": "integer", "description": "Maximum results to return (1-50, default 10)"},
                        "cursor": {"type": "string", "description": "Opaque pagination token from a previous search"},
                        "scope": {
                            "type": "string",
                            "description": "Filter results by scope",
                            "enum": ["api-reference", "deprecated", "guide", "migration", "sdk", "type-reference"],
                        },
                        "source": {
                            "type": "string",
                            "description": "Filter results by source",
                            "enum": ["dotnet-sdk", "gemini-api-guides", "gemini-api-reference", "gemini-api-schema", "go-sdk", "java-sdk", "javascript-sdk", "python-sdk"],
                        },
                        "language": {
                            "type": "string",
                            "description": "Filter results by SDK language",
                            "enum": ["dotnet", "go", "java", "javascript", "python"],
                        },
                        "api": {
                            "type": "string",
                            "description": "Generation API: interactions (modern API) or generate-content (classic API)",
                            "enum": ["generate-content", "interactions"],
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "gemini_get_doc",
                "description": "Retrieve the full content of a Gemini documentation page by its chunk_id returned by gemini_search_docs.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "chunk_id": {"type": "string", "description": "Exact chunk_id from gemini_search_docs (e.g. 'guides/retries.md#backoff-strategy')"},
                        "context": {"type": "integer", "description": "Number of adjacent chunks before/after target chunk (0-5, default 0)"},
                    },
                    "required": ["chunk_id"],
                },
            },
        ],
    },
}

FRIENDLY_DESCRIPTIONS: Dict[str, str] = {
    "microsoft-learn": "Official Microsoft Learn documentation, Power Platform, PowerShell & Azure code samples",
    "gemini-docs": "Official Google Gemini API, Interactions API & current SDK documentation (https://gemini-api-docs-mcp.dev)",
    "powerplatform-pac": "Power Platform CLI (PAC) MCP bridge for environments, solutions & Canvas apps",
    "powerplatform-canvas": "Microsoft Power Apps Canvas Authoring MCP Server (local .exe)",
    "canvas-authoring": "Microsoft Power Apps Canvas Authoring MCP Server (Copilot plugin)",
    "dataverse-bridge": "VertexStudio Dataverse MCP Bridge (schema, tables & records)",
    "vertex-ai-bridge": "Local PythonVertex MCP Bridge (self-reference; disabled by default in Swarm Builder)",
}


def _candidate_config_paths() -> List[Tuple[str, str]]:
    user_home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    appdata = os.environ.get("APPDATA") or os.path.join(user_home, "AppData", "Roaming")
    candidates: List[Tuple[str, str]] = [
        ("antigravity", os.path.join(user_home, ".gemini", "config", "mcp_config.json")),
        ("cline", os.path.join(appdata, "Code", "User", "globalStorage", "saoudrizwan.claude-dev", "settings", "cline_mcp_settings.json")),
        ("copilot-user", os.path.join(user_home, ".copilot", "mcp-config.json")),
        ("vscode-user", os.path.join(appdata, "Code", "User", "mcp.json")),
        ("workspace", r"C:\Workspace\.mcp.json"),
        ("workspace-vscode", r"C:\Workspace\.vscode\mcp.json"),
        ("pythonvertex", r"C:\Workspace\PythonVertex\.mcp.json"),
    ]
    plugin_root = os.path.join(user_home, ".copilot", "installed-plugins")
    if os.path.exists(plugin_root):
        for p in glob.glob(os.path.join(plugin_root, "**", ".mcp.json"), recursive=True):
            candidates.append(("copilot-plugin", p))
    return candidates


def _infer_transport(raw_cfg: Dict[str, Any]) -> str:
    t = str(raw_cfg.get("transport") or raw_cfg.get("type") or "").strip().lower()
    if t == "sse":
        return "sse"
    if t in ("http", "streamable_http", "streamable-http"):
        return "streamable_http"
    if raw_cfg.get("url") or raw_cfg.get("serverUrl"):
        return "streamable_http"
    return "stdio"


def _is_self_bridge(server_id: str, raw_cfg: Dict[str, Any]) -> bool:
    sid = (server_id or "").lower()
    args_str = " ".join(str(a) for a in (raw_cfg.get("args") or [])).lower()
    return sid == "vertex-ai-bridge" or "vertexaimcpbridge.py" in args_str


def _load_tools_cache() -> Dict[str, Any]:
    return _tools_cache_store.read(lambda: {"servers": {}})


def _save_server_tools_cache(server_id: str, tools: List[Dict[str, Any]], error: Optional[str] = None) -> None:
    def _mutate(data: Dict[str, Any]) -> bool:
        srv_map = data.setdefault("servers", {})
        srv_map[server_id] = {
            "tools": tools,
            "updated_at": time.time(),
            "error": error,
        }
        return True
    _tools_cache_store.transact(_mutate, lambda: {"servers": {}})


def _load_custom_servers_map() -> Dict[str, Dict[str, Any]]:
    data = _custom_servers_store.read(lambda: {"version": 1, "servers": {}})
    srvs = data.get("servers") if isinstance(data, dict) else {}
    return dict(srvs) if isinstance(srvs, dict) else {}


def _build_auth_summary(sid: str, auth_cfg: Optional[Dict[str, Any]], secret_env_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    ac = auth_cfg if isinstance(auth_cfg, dict) else {}
    mode = str(ac.get("mode") or "none").strip().lower()
    if mode not in _VALID_AUTH_MODES:
        mode = "none"
    header_name = str(ac.get("header_name") or "X-API-Key").strip() or "X-API-Key"
    bearer_meta = msv.get_secret_meta(f"mcp:{sid}:bearer")
    apikey_meta = msv.get_secret_meta(f"mcp:{sid}:api_key")
    sec_hdrs_out = []
    for hn in (ac.get("secret_header_names") or []):
        hns = str(hn or "").strip()
        if not hns:
            continue
        meta = msv.get_secret_meta(f"mcp:{sid}:hdr:{hns}")
        sec_hdrs_out.append({"name": hns, "has_secret": meta["has_secret"], "hint": meta["hint"]})
    sec_env_out = []
    for ek in (secret_env_keys or []):
        eks = str(ek or "").strip()
        if not eks:
            continue
        meta = msv.get_secret_meta(f"mcp:{sid}:env:{eks}")
        sec_env_out.append({"name": eks, "has_secret": meta["has_secret"], "hint": meta["hint"]})
    plain_hdrs = {str(k): str(v) for k, v in (ac.get("plain_headers") or {}).items() if str(k).strip()}
    return {
        "mode": mode,
        "header_name": header_name,
        "has_bearer": bool(bearer_meta.get("has_secret")),
        "bearer_hint": bearer_meta.get("hint") or "",
        "has_api_key": bool(apikey_meta.get("has_secret")),
        "api_key_hint": apikey_meta.get("hint") or "",
        "secret_headers": sec_hdrs_out,
        "plain_headers": plain_hdrs,
        "secret_env_keys": sec_env_out,
    }


def _resolve_runtime_headers(sid: str, srv_cfg: Dict[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """Decrypt HTTP auth headers strictly in memory for outbound MCP calls."""
    headers: Dict[str, str] = {}
    secrets_used: List[str] = []
    ac = srv_cfg.get("auth") if isinstance(srv_cfg.get("auth"), dict) else {}
    mode = str(ac.get("mode") or "none").strip().lower()
    for k, v in (ac.get("plain_headers") or {}).items():
        if str(k).strip():
            headers[str(k).strip()] = str(v)
    if mode == "bearer":
        tok = msv.get_secret(f"mcp:{sid}:bearer")
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
            secrets_used.append(tok)
    elif mode == "api_key_header":
        hn = str(ac.get("header_name") or "X-API-Key").strip() or "X-API-Key"
        val = msv.get_secret(f"mcp:{sid}:api_key")
        if val:
            headers[hn] = val
            secrets_used.append(val)
    elif mode == "custom_headers":
        for hn in (ac.get("secret_header_names") or []):
            hns = str(hn or "").strip()
            if not hns:
                continue
            val = msv.get_secret(f"mcp:{sid}:hdr:{hns}")
            if val:
                headers[hns] = val
                secrets_used.append(val)
    return headers, secrets_used


def _resolve_runtime_env(sid: str, srv_cfg: Dict[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """Merge plain env + DPAPI secret env vars strictly in memory for stdio spawn."""
    env_out = {str(k): str(v) for k, v in (srv_cfg.get("env") or {}).items() if str(k).strip()}
    secrets_used: List[str] = []
    for ek in (srv_cfg.get("secret_env_keys") or []):
        eks = str(ek or "").strip()
        if not eks:
            continue
        val = msv.get_secret(f"mcp:{sid}:env:{eks}")
        if val is not None:
            env_out[eks] = val
            secrets_used.append(val)
    return env_out, secrets_used


def _mask_env_for_display(env_map: Optional[Dict[str, Any]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (env_map or {}).items():
        ks = str(k)
        if msv.is_secret_like_name(ks) and str(v or ""):
            out[ks] = msv.make_hint(str(v))
        else:
            out[ks] = str(v)
    return out


def _append_mcp_audit(server_id: str, tool_name: str, status: str, decision: str, duration_ms: int, extra: Optional[Dict[str, Any]] = None, secrets_to_scrub: Optional[List[str]] = None) -> None:
    try:
        with _MCP_AUDIT_LOCK:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if os.path.exists(MCP_AUDIT_FILE) and os.path.getsize(MCP_AUDIT_FILE) >= MCP_AUDIT_MAX_BYTES:
                rot = MCP_AUDIT_FILE + ".1"
                try:
                    if os.path.exists(rot):
                        os.remove(rot)
                    os.replace(MCP_AUDIT_FILE, rot)
                except Exception:
                    pass
            entry: Dict[str, Any] = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "server_id": str(server_id)[:64],
                "tool": str(tool_name)[:80],
                "status": str(status)[:48],
                "decision": str(decision)[:48],
                "duration_ms": int(max(0, duration_ms)),
            }
            if isinstance(extra, dict):
                safe = {}
                for k, v in extra.items():
                    if any(w in str(k).lower() for w in ("token", "secret", "auth", "key", "password")):
                        continue
                    sval = v if isinstance(v, (int, float, bool, type(None))) else str(v)[:180]
                    if isinstance(sval, str) and secrets_to_scrub:
                        sval = msv.mask_secrets_in_text(sval, secrets_to_scrub)
                    safe[str(k)[:32]] = sval
                if safe:
                    entry["extra"] = safe
            with open(MCP_AUDIT_FILE, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_mcp_audit(limit: int = 80) -> List[Dict[str, Any]]:
    cap = max(1, min(int(limit or 80), 300))
    if not os.path.exists(MCP_AUDIT_FILE):
        return []
    try:
        with _MCP_AUDIT_LOCK:
            with open(MCP_AUDIT_FILE, "r", encoding="utf-8", errors="replace") as f:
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


def _get_internal_server_cfg(server_id: str) -> Optional[Dict[str, Any]]:
    """Internal server config with unmasked env (still keeps DPAPI secrets out of dict until spawn/connect)."""
    if server_id in BUILTIN_MCP_SERVERS:
        b = BUILTIN_MCP_SERVERS[server_id]
        return {
            "id": server_id,
            "name": b["name"],
            "transport": b["transport"],
            "url": b["url"],
            "command": None,
            "args": [],
            "env": {},
            "secret_env_keys": [],
            "auth": {"mode": "none"},
            "permission_mode": "readonly",
            "enabled": True,
            "self_bridge": False,
            "is_custom": False,
            "timeout_sec": 25,
        }
    custom = _load_custom_servers_map().get(server_id)
    if isinstance(custom, dict):
        return dict(custom, id=server_id, is_custom=True)
    # Fallback to machine-discovered servers (raw env needed internally for stdio spawn)
    for source_label, cfg_path in _candidate_config_paths():
        if not os.path.exists(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="replace") as f:
                raw = json.load(f)
        except Exception:
            continue
        servers_map = raw.get("mcpServers") or raw.get("servers") or {}
        if isinstance(servers_map, dict) and server_id in servers_map and isinstance(servers_map[server_id], dict):
            scfg = servers_map[server_id]
            return {
                "id": server_id,
                "name": server_id,
                "transport": _infer_transport(scfg),
                "url": scfg.get("url") or scfg.get("serverUrl"),
                "command": scfg.get("command"),
                "args": list(scfg.get("args") or []),
                "env": dict(scfg.get("env") or {}),
                "secret_env_keys": [],
                "auth": {"mode": "none"},
                "permission_mode": "global",
                "enabled": not bool(scfg.get("disabled", False)),
                "self_bridge": _is_self_bridge(server_id, scfg),
                "is_custom": False,
                "timeout_sec": 25,
            }
    return None


def save_custom_server(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Create or update a custom MCP server with DPAPI-protected secrets."""
    if not isinstance(spec, dict):
        return {"success": False, "error": "JSON object required."}
    sid = str(spec.get("id") or "").strip()
    if not _SERVER_ID_RE.match(sid):
        return {"success": False, "error": "Server ID must match ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$."}
    if sid in BUILTIN_MCP_SERVERS:
        return {"success": False, "error": f"Cannot overwrite built-in server '{sid}'."}

    transport = str(spec.get("transport") or _infer_transport(spec)).strip().lower()
    if transport in ("http", "streamable-http"):
        transport = "streamable_http"
    if transport not in ("streamable_http", "sse", "stdio"):
        return {"success": False, "error": f"Unsupported transport: {transport}"}

    url = str(spec.get("url") or "").strip() or None
    command = str(spec.get("command") or "").strip() or None
    if transport in ("streamable_http", "sse"):
        if not url or not url.lower().startswith(("http://", "https://")):
            return {"success": False, "error": "HTTP/SSE server requires an http:// or https:// URL."}
        command = None
    else:
        if not command:
            return {"success": False, "error": "stdio server requires a command."}
        url = None

    args = spec.get("args")
    if isinstance(args, str):
        args = [ln.strip() for ln in args.splitlines() if ln.strip()]
    args = [str(a) for a in (args or [])]

    existing = _load_custom_servers_map().get(sid) or {}
    existing_auth = dict(existing.get("auth") or {}) if isinstance(existing.get("auth"), dict) else {}

    raw_auth = spec.get("auth") if isinstance(spec.get("auth"), dict) else {}
    auth_mode = str(raw_auth.get("mode") or existing_auth.get("mode") or "none").strip().lower()
    if auth_mode not in _VALID_AUTH_MODES:
        auth_mode = "none"

    clear_keys = {str(k).strip() for k in (spec.get("clear_secrets") or []) if str(k).strip()}
    for ck in clear_keys:
        if ck == "bearer":
            msv.delete_secret(f"mcp:{sid}:bearer")
        elif ck == "api_key":
            msv.delete_secret(f"mcp:{sid}:api_key")
        elif ck.startswith("hdr:"):
            msv.delete_secret(f"mcp:{sid}:hdr:{ck[4:]}")
        elif ck.startswith("env:"):
            msv.delete_secret(f"mcp:{sid}:env:{ck[4:]}")

    # Store secrets in DPAPI only when a non-empty value is supplied (omitting keeps existing secret!)
    if raw_auth.get("bearer_token"):
        msv.set_secret(f"mcp:{sid}:bearer", str(raw_auth["bearer_token"]).strip())
    if raw_auth.get("api_key"):
        msv.set_secret(f"mcp:{sid}:api_key", str(raw_auth["api_key"]).strip())

    secret_header_names = set(str(x).strip() for x in (existing_auth.get("secret_header_names") or []) if str(x).strip())
    for ck in clear_keys:
        if ck.startswith("hdr:"):
            secret_header_names.discard(ck[4:])
    if isinstance(raw_auth.get("secret_headers"), dict):
        for hn, hv in raw_auth["secret_headers"].items():
            hns = str(hn or "").strip()
            if not hns:
                continue
            secret_header_names.add(hns)
            if hv is not None and str(hv) != "":
                msv.set_secret(f"mcp:{sid}:hdr:{hns}", str(hv))

    plain_headers = dict(existing_auth.get("plain_headers") or {})
    if isinstance(raw_auth.get("plain_headers"), dict):
        plain_headers = {str(k).strip(): str(v) for k, v in raw_auth["plain_headers"].items() if str(k).strip()}

    header_name = str(raw_auth.get("header_name") or existing_auth.get("header_name") or "X-API-Key").strip() or "X-API-Key"

    plain_env = dict(existing.get("env") or {})
    if isinstance(spec.get("env"), dict):
        plain_env = {}
        for k, v in spec["env"].items():
            ks = str(k or "").strip()
            if ks:
                plain_env[ks] = str(v if v is not None else "")

    secret_env_keys = set(str(x).strip() for x in (existing.get("secret_env_keys") or []) if str(x).strip())
    for ck in clear_keys:
        if ck.startswith("env:"):
            secret_env_keys.discard(ck[4:])
    if isinstance(spec.get("secret_env"), dict):
        for ek, ev in spec["secret_env"].items():
            eks = str(ek or "").strip()
            if not eks:
                continue
            secret_env_keys.add(eks)
            if ev is not None and str(ev) != "":
                msv.set_secret(f"mcp:{sid}:env:{eks}", str(ev))

    perm_mode = str(spec.get("permission_mode") or existing.get("permission_mode") or "global").strip().lower()
    if perm_mode not in _VALID_PERM_MODES:
        perm_mode = "global"

    try:
        timeout_sec = max(5, min(int(spec.get("timeout_sec") or existing.get("timeout_sec") or 25), 120))
    except Exception:
        timeout_sec = 25

    allowlist = [str(x).strip() for x in (spec.get("tool_allowlist") if isinstance(spec.get("tool_allowlist"), list) else (existing.get("tool_allowlist") or [])) if str(x).strip()]
    denylist = [str(x).strip() for x in (spec.get("tool_denylist") if isinstance(spec.get("tool_denylist"), list) else (existing.get("tool_denylist") or [])) if str(x).strip()]

    record = {
        "id": sid,
        "name": str(spec.get("name") or existing.get("name") or sid).strip() or sid,
        "description": str(spec.get("description") if spec.get("description") is not None else (existing.get("description") or "Custom MCP server")).strip(),
        "transport": transport,
        "url": url,
        "command": command,
        "args": args,
        "env": plain_env,
        "secret_env_keys": sorted(secret_env_keys),
        "auth": {
            "mode": auth_mode,
            "header_name": header_name,
            "secret_header_names": sorted(secret_header_names),
            "plain_headers": plain_headers,
        },
        "permission_mode": perm_mode,
        "tool_allowlist": allowlist,
        "tool_denylist": denylist,
        "timeout_sec": timeout_sec,
        "enabled": bool(spec.get("enabled") if "enabled" in spec else existing.get("enabled", True)),
        "updated_at": time.time(),
    }

    def _mutate(data: Dict[str, Any]) -> bool:
        data.setdefault("servers", {})[sid] = record
        return True

    _custom_servers_store.transact(_mutate, lambda: {"version": 1, "servers": {}})
    close_pooled_sessions(sid)
    _append_mcp_audit(sid, "__config__", "ok", "save_server", 0, {"transport": transport, "auth_mode": auth_mode})
    return {"success": True, "server": get_server_by_id(sid)}


def delete_custom_server(server_id: str) -> Dict[str, Any]:
    sid = str(server_id or "").strip()
    if not sid:
        return {"success": False, "error": "server_id is required."}
    if sid in BUILTIN_MCP_SERVERS:
        return {"success": False, "error": "Built-in servers cannot be deleted."}
    removed = {"flag": False}

    def _mutate(data: Dict[str, Any]) -> bool:
        srvs = data.setdefault("servers", {})
        if sid in srvs:
            del srvs[sid]
            removed["flag"] = True
            return True
        return False

    _custom_servers_store.transact(_mutate, lambda: {"version": 1, "servers": {}})
    if not removed["flag"]:
        return {"success": False, "error": f"Custom server '{sid}' not found."}
    close_pooled_sessions(sid)
    msv.delete_server_secrets(sid)

    def _drop_cache(cdata: Dict[str, Any]) -> bool:
        smap = cdata.setdefault("servers", {})
        if sid in smap:
            del smap[sid]
            return True
        return False

    _tools_cache_store.transact(_drop_cache, lambda: {"servers": {}})
    _append_mcp_audit(sid, "__config__", "ok", "delete_server", 0)
    return {"success": True, "deleted": sid}


def import_mcp_servers_json(raw_obj: Dict[str, Any]) -> Dict[str, Any]:
    """Import servers from a pasted Antigravity/Claude/Cline {mcpServers: {...}} JSON snippet."""
    if not isinstance(raw_obj, dict):
        return {"success": False, "error": "JSON object required."}
    smap = raw_obj.get("mcpServers") or raw_obj.get("servers") or raw_obj
    if not isinstance(smap, dict):
        return {"success": False, "error": "Expected mcpServers object."}
    imported, errors = [], []
    for sid, scfg in smap.items():
        if not isinstance(scfg, dict):
            continue
        transport = _infer_transport(scfg)
        raw_env = dict(scfg.get("env") or {}) if isinstance(scfg.get("env"), dict) else {}
        plain_env, secret_env = {}, {}
        for k, v in raw_env.items():
            if msv.is_secret_like_name(str(k)):
                secret_env[str(k)] = str(v)
            else:
                plain_env[str(k)] = str(v)
        raw_hdrs = dict(scfg.get("headers") or {}) if isinstance(scfg.get("headers"), dict) else {}
        plain_hdrs, secret_hdrs = {}, {}
        auth_cfg: Dict[str, Any] = {"mode": "none"}
        for hk, hv in raw_hdrs.items():
            if msv.is_secret_like_name(str(hk)):
                secret_hdrs[str(hk)] = str(hv)
            else:
                plain_hdrs[str(hk)] = str(hv)
        if secret_hdrs or plain_hdrs:
            auth_cfg = {"mode": "custom_headers", "plain_headers": plain_hdrs, "secret_headers": secret_hdrs}
        spec = {
            "id": str(sid).strip(),
            "name": str(scfg.get("name") or sid).strip(),
            "description": str(scfg.get("description") or "Imported MCP server").strip(),
            "transport": transport,
            "url": scfg.get("url") or scfg.get("serverUrl"),
            "command": scfg.get("command"),
            "args": list(scfg.get("args") or []),
            "env": plain_env,
            "secret_env": secret_env,
            "auth": auth_cfg,
            "enabled": not bool(scfg.get("disabled", False)),
        }
        res = save_custom_server(spec)
        if res.get("success"):
            imported.append(spec["id"])
        else:
            errors.append({"id": spec["id"], "error": res.get("error")})
    return {"success": bool(imported) or not errors, "imported": imported, "errors": errors, "servers": discover_mcp_servers(include_tools=True)}


def discover_mcp_servers(include_tools: bool = True) -> List[Dict[str, Any]]:
    """Discovers all MCP servers configured on this machine plus built-in Microsoft Learn MCP."""
    discovered: Dict[str, Dict[str, Any]] = {}

    for sid, bcfg in BUILTIN_MCP_SERVERS.items():
        discovered[sid] = {
            "id": sid,
            "name": bcfg["name"],
            "description": bcfg["description"],
            "transport": bcfg["transport"],
            "url": bcfg["url"],
            "command": None,
            "args": [],
            "env": {},
            "sources": ["builtin"],
            "enabled": True,
            "self_bridge": False,
            "is_custom": False,
            "permission_mode": "readonly",
            "tool_allowlist": [],
            "tool_denylist": [],
            "timeout_sec": 25,
            "auth_summary": {"mode": "none", "has_bearer": False, "has_api_key": False, "secret_headers": [], "plain_headers": {}, "secret_env_keys": []},
        }

    for sid, ccfg in _load_custom_servers_map().items():
        if not isinstance(ccfg, dict) or sid in discovered:
            continue
        discovered[sid] = {
            "id": sid,
            "name": str(ccfg.get("name") or sid),
            "description": str(ccfg.get("description") or "Custom MCP server"),
            "transport": str(ccfg.get("transport") or "streamable_http"),
            "url": ccfg.get("url"),
            "command": ccfg.get("command"),
            "args": list(ccfg.get("args") or []),
            "env": _mask_env_for_display(ccfg.get("env")),
            "sources": ["custom"],
            "enabled": bool(ccfg.get("enabled", True)),
            "self_bridge": _is_self_bridge(sid, ccfg),
            "is_custom": True,
            "permission_mode": str(ccfg.get("permission_mode") or "global"),
            "tool_allowlist": list(ccfg.get("tool_allowlist") or []),
            "tool_denylist": list(ccfg.get("tool_denylist") or []),
            "timeout_sec": int(ccfg.get("timeout_sec") or 25),
            "auth_summary": _build_auth_summary(sid, ccfg.get("auth"), ccfg.get("secret_env_keys")),
        }

    for source_label, cfg_path in _candidate_config_paths():
        if not os.path.exists(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="replace") as f:
                raw = json.load(f)
        except Exception:
            continue

        servers_map = raw.get("mcpServers") or raw.get("servers") or {}
        if not isinstance(servers_map, dict):
            continue

        for sid, scfg in servers_map.items():
            if not isinstance(scfg, dict):
                continue
            sid_clean = str(sid).strip()
            if not sid_clean:
                continue
            transport = _infer_transport(scfg)
            is_disabled = bool(scfg.get("disabled", False))
            self_bridge = _is_self_bridge(sid_clean, scfg)

            if sid_clean in discovered:
                if source_label not in discovered[sid_clean]["sources"]:
                    discovered[sid_clean]["sources"].append(source_label)
                continue

            discovered[sid_clean] = {
                "id": sid_clean,
                "name": sid_clean,
                "description": scfg.get("description") or FRIENDLY_DESCRIPTIONS.get(sid_clean, f"MCP Server ({source_label})"),
                "transport": transport,
                "url": scfg.get("url") or scfg.get("serverUrl"),
                "command": scfg.get("command"),
                "args": list(scfg.get("args") or []),
                "env": _mask_env_for_display(scfg.get("env")),
                "sources": [source_label],
                "enabled": not is_disabled,
                "self_bridge": self_bridge,
                "is_custom": False,
                "permission_mode": "global",
                "tool_allowlist": [],
                "tool_denylist": [],
                "timeout_sec": 25,
                "auth_summary": {"mode": "none", "has_bearer": False, "has_api_key": False, "secret_headers": [], "plain_headers": {}, "secret_env_keys": []},
                "config_path": cfg_path,
            }

    if include_tools:
        cache = _load_tools_cache().get("servers", {})
        for sid, info in discovered.items():
            cached_entry = cache.get(sid)
            if cached_entry and isinstance(cached_entry.get("tools"), list):
                info["tools"] = cached_entry["tools"]
                info["tools_cached_at"] = cached_entry.get("updated_at")
                info["probe_error"] = cached_entry.get("error")
            elif sid in BUILTIN_MCP_SERVERS:
                info["tools"] = list(BUILTIN_MCP_SERVERS[sid].get("default_tools", []))
                info["tools_cached_at"] = None
                info["probe_error"] = None
            else:
                info["tools"] = []
                info["tools_cached_at"] = None
                info["probe_error"] = None
            info["tool_count"] = len(info.get("tools") or [])

    return sorted(
        discovered.values(),
        key=lambda item: (
            0 if item["id"] in ("microsoft-learn", "gemini-docs") else (2 if item.get("self_bridge") else 1),
            item["id"].lower(),
        ),
    )


def get_server_by_id(server_id: str) -> Optional[Dict[str, Any]]:
    for s in discover_mcp_servers(include_tools=True):
        if s["id"] == server_id:
            return s
    return None


def _run_coro_sync(coro, timeout_sec: float = 20.0):
    result_box: Dict[str, Any] = {}
    err_box: List[BaseException] = []

    def _runner():
        try:
            result_box["value"] = asyncio.run(asyncio.wait_for(coro, timeout=timeout_sec))
        except BaseException as exc:
            err_box.append(exc)

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=timeout_sec + 2.0)
    if t.is_alive():
        raise TimeoutError(f"MCP operation timed out after {timeout_sec}s")
    if err_box:
        raise err_box[0]
    return result_box.get("value")


def _extract_tool_schema(tool_obj: Any) -> Dict[str, Any]:
    """Extracts JSON input schema across mcp SDK versions (input_schema vs inputSchema)."""
    schema = getattr(tool_obj, "inputSchema", None)
    if not isinstance(schema, dict):
        schema = getattr(tool_obj, "input_schema", None)
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    return schema


def _format_mcp_tool_result(res: Any) -> str:
    parts = []
    for item in (getattr(res, "content", None) or []):
        txt = getattr(item, "text", None)
        if txt is not None:
            parts.append(str(txt))
        elif hasattr(item, "model_dump"):
            parts.append(json.dumps(item.model_dump(), ensure_ascii=False))
        else:
            parts.append(str(item))
    return "\n".join(parts).strip()


class _PersistentMcpSession:
    """Thread-safe persistent MCP ClientSession running on a dedicated asyncio event-loop thread."""

    def __init__(self, server_id: str, srv_cfg: Dict[str, Any], idle_ttl_sec: float = 180.0):
        self.server_id = server_id
        self.srv_cfg = srv_cfg
        self.idle_ttl_sec = float(idle_ttl_sec)
        self._lock = threading.Lock()
        self._call_lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._session: Any = None
        self._stop_event: Any = None
        self._ready_event = threading.Event()
        self._init_error: Optional[BaseException] = None
        self._last_used = time.monotonic()

    def _signature(self) -> Tuple[Any, ...]:
        ac = self.srv_cfg.get("auth") if isinstance(self.srv_cfg.get("auth"), dict) else {}
        return (
            self.srv_cfg.get("transport"),
            self.srv_cfg.get("url"),
            self.srv_cfg.get("command"),
            tuple(self.srv_cfg.get("args") or []),
            tuple(sorted((self.srv_cfg.get("env") or {}).items())),
            tuple(sorted(self.srv_cfg.get("secret_env_keys") or [])),
            str(ac.get("mode") or "none"),
            str(ac.get("header_name") or ""),
            tuple(sorted((ac.get("plain_headers") or {}).items())),
            msv.secret_fingerprint(self.server_id),
        )

    def matches(self, srv_cfg: Dict[str, Any]) -> bool:
        other = _PersistentMcpSession(self.server_id, srv_cfg)
        return self._signature() == other._signature()

    def is_alive(self) -> bool:
        return bool(
            self._thread
            and self._thread.is_alive()
            and self._loop is not None
            and self._session is not None
            and (time.monotonic() - self._last_used) < self.idle_ttl_sec
        )

    def _start(self) -> None:
        self._ready_event.clear()
        self._init_error = None

        def _worker():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            try:
                loop.run_until_complete(self._session_lifecycle())
            except BaseException as exc:
                self._init_error = exc
                self._ready_event.set()
            finally:
                try:
                    loop.close()
                except Exception:
                    pass
                self._loop = None
                self._session = None

        self._thread = threading.Thread(target=_worker, name=f"mcp-pool-{self.server_id}", daemon=True)
        self._thread.start()
        if not self._ready_event.wait(timeout=20.0):
            self.close()
            raise TimeoutError(f"Persistent MCP session startup timed out for '{self.server_id}'")
        if self._init_error is not None:
            err = self._init_error
            self.close()
            raise err

    async def _session_lifecycle(self) -> None:
        from contextlib import AsyncExitStack
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import streamable_http_client

        self._stop_event = asyncio.Event()
        stack = AsyncExitStack()
        devnull = None
        try:
            async with stack:
                transport = self.srv_cfg.get("transport")
                if transport == "streamable_http" and self.srv_cfg.get("url"):
                    import httpx2
                    headers, _secs = _resolve_runtime_headers(self.server_id, self.srv_cfg)
                    to = float(self.srv_cfg.get("timeout_sec") or 25.0)
                    http_client = await stack.enter_async_context(
                        httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(to, read=max(to, 60.0)), follow_redirects=True)
                    )
                    conn = await stack.enter_async_context(streamable_http_client(self.srv_cfg["url"], http_client=http_client))
                    read, write = conn[0], conn[1]
                elif transport == "sse" and self.srv_cfg.get("url"):
                    from mcp.client.sse import sse_client
                    headers, _secs = _resolve_runtime_headers(self.server_id, self.srv_cfg)
                    to = float(self.srv_cfg.get("timeout_sec") or 25.0)
                    conn = await stack.enter_async_context(
                        sse_client(self.srv_cfg["url"], headers=headers, timeout=min(15.0, to), sse_read_timeout=max(to, 60.0))
                    )
                    read, write = conn[0], conn[1]
                elif transport == "stdio" and self.srv_cfg.get("command"):
                    merged_env = os.environ.copy()
                    rt_env, _secs = _resolve_runtime_env(self.server_id, self.srv_cfg)
                    if rt_env:
                        merged_env.update(rt_env)
                    params = StdioServerParameters(
                        command=self.srv_cfg["command"],
                        args=[str(a) for a in (self.srv_cfg.get("args") or [])],
                        env=merged_env,
                    )
                    devnull = open(os.devnull, "w", encoding="utf-8")
                    read, write = await stack.enter_async_context(stdio_client(params, errlog=devnull))
                else:
                    raise RuntimeError(f"Unsupported transport for pooled MCP session: {self.server_id}")

                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                self._session = session
                self._ready_event.set()
                await self._stop_event.wait()
        finally:
            self._session = None
            if devnull is not None:
                try:
                    devnull.close()
                except Exception:
                    pass

    def call_tool(self, tool_name: str, arguments: Dict[str, Any], timeout_sec: float = 25.0) -> str:
        with self._call_lock:
            with self._lock:
                if not self.is_alive():
                    self.close()
                    self._start()
                loop = self._loop
                session = self._session
            if loop is None or session is None:
                raise RuntimeError(f"MCP pooled session unavailable for {self.server_id}")
            self._last_used = time.monotonic()
            fut = asyncio.run_coroutine_threadsafe(
                asyncio.wait_for(session.call_tool(tool_name, arguments=arguments or {}), timeout=timeout_sec),
                loop,
            )
            res = fut.result(timeout=timeout_sec + 2.0)
            self._last_used = time.monotonic()
            return _format_mcp_tool_result(res)

    def list_tools(self, timeout_sec: float = 15.0) -> List[Dict[str, Any]]:
        with self._call_lock:
            with self._lock:
                if not self.is_alive():
                    self.close()
                    self._start()
                loop = self._loop
                session = self._session
            if loop is None or session is None:
                raise RuntimeError(f"MCP pooled session unavailable for {self.server_id}")
            self._last_used = time.monotonic()
            fut = asyncio.run_coroutine_threadsafe(
                asyncio.wait_for(session.list_tools(), timeout=timeout_sec),
                loop,
            )
            resp = fut.result(timeout=timeout_sec + 2.0)
            self._last_used = time.monotonic()
            return [
                {
                    "name": t.name,
                    "description": getattr(t, "description", "") or "",
                    "inputSchema": _extract_tool_schema(t),
                }
                for t in (getattr(resp, "tools", None) or [])
            ]

    def close(self) -> None:
        loop = self._loop
        stop_ev = self._stop_event
        if loop and stop_ev and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(stop_ev.set)
            except Exception:
                pass
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        self._thread = None
        self._loop = None
        self._session = None
        self._stop_event = None


_SESSION_POOL_LOCK = threading.Lock()
_SESSION_POOL: Dict[str, _PersistentMcpSession] = {}


def _get_pooled_session(server_id: str, srv_cfg: Dict[str, Any]) -> _PersistentMcpSession:
    with _SESSION_POOL_LOCK:
        existing = _SESSION_POOL.get(server_id)
        if existing and existing.matches(srv_cfg):
            return existing
        if existing:
            existing.close()
        sess = _PersistentMcpSession(server_id, srv_cfg)
        _SESSION_POOL[server_id] = sess
        return sess


def close_pooled_sessions(server_id: Optional[str] = None) -> None:
    with _SESSION_POOL_LOCK:
        if server_id:
            sess = _SESSION_POOL.pop(server_id, None)
            if sess:
                sess.close()
        else:
            for sess in list(_SESSION_POOL.values()):
                sess.close()
            _SESSION_POOL.clear()


async def _stdio_list_tools_async(command: str, args: List[str], env: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    merged_env = os.environ.copy()
    if env:
        merged_env.update({str(k): str(v) for k, v in env.items()})
    params = StdioServerParameters(command=command, args=[str(a) for a in args], env=merged_env)
    with open(os.devnull, "w", encoding="utf-8") as devnull:
        async with stdio_client(params, errlog=devnull) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                resp = await session.list_tools()
                tools_out = []
                for t in (getattr(resp, "tools", None) or []):
                    tools_out.append({
                        "name": t.name,
                        "description": getattr(t, "description", "") or "",
                        "inputSchema": _extract_tool_schema(t),
                    })
                return tools_out


async def _stdio_call_tool_async(command: str, args: List[str], env: Optional[Dict[str, str]], tool_name: str, arguments: Dict[str, Any]) -> str:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    merged_env = os.environ.copy()
    if env:
        merged_env.update({str(k): str(v) for k, v in env.items()})
    params = StdioServerParameters(command=command, args=[str(a) for a in args], env=merged_env)
    with open(os.devnull, "w", encoding="utf-8") as devnull:
        async with stdio_client(params, errlog=devnull) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments=arguments or {})
                return _format_mcp_tool_result(res)


async def _http_list_tools_async(url: str, headers: Optional[Dict[str, str]] = None, transport: str = "streamable_http", timeout_sec: float = 25.0) -> List[Dict[str, Any]]:
    from mcp import ClientSession
    if transport == "sse":
        from mcp.client.sse import sse_client
        async with sse_client(url, headers=headers or {}, timeout=min(15.0, timeout_sec), sse_read_timeout=max(timeout_sec, 60.0)) as conn:
            read, write = conn[0], conn[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                resp = await session.list_tools()
                return [
                    {"name": t.name, "description": getattr(t, "description", "") or "", "inputSchema": _extract_tool_schema(t)}
                    for t in (getattr(resp, "tools", None) or [])
                ]
    import httpx2
    from mcp.client.streamable_http import streamable_http_client
    async with httpx2.AsyncClient(headers=headers or {}, timeout=httpx2.Timeout(timeout_sec, read=max(timeout_sec, 60.0)), follow_redirects=True) as http_client:
        async with streamable_http_client(url, http_client=http_client) as conn:
            read, write = conn[0], conn[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                resp = await session.list_tools()
                return [
                    {"name": t.name, "description": getattr(t, "description", "") or "", "inputSchema": _extract_tool_schema(t)}
                    for t in (getattr(resp, "tools", None) or [])
                ]


async def _http_call_tool_async(url: str, tool_name: str, arguments: Dict[str, Any], headers: Optional[Dict[str, str]] = None, transport: str = "streamable_http", timeout_sec: float = 25.0) -> str:
    from mcp import ClientSession
    if transport == "sse":
        from mcp.client.sse import sse_client
        async with sse_client(url, headers=headers or {}, timeout=min(15.0, timeout_sec), sse_read_timeout=max(timeout_sec, 60.0)) as conn:
            read, write = conn[0], conn[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments=arguments or {})
                return _format_mcp_tool_result(res)
    import httpx2
    from mcp.client.streamable_http import streamable_http_client
    async with httpx2.AsyncClient(headers=headers or {}, timeout=httpx2.Timeout(timeout_sec, read=max(timeout_sec, 60.0)), follow_redirects=True) as http_client:
        async with streamable_http_client(url, http_client=http_client) as conn:
            read, write = conn[0], conn[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments=arguments or {})
                return _format_mcp_tool_result(res)


def probe_server_tools(server_id: str, timeout_sec: float = 15.0) -> Dict[str, Any]:
    """Connects to an MCP server via official `mcp` SDK and refreshes its live tools list."""
    t0 = time.time()
    srv_pub = get_server_by_id(server_id)
    srv = _get_internal_server_cfg(server_id)
    if not srv or not srv_pub:
        return {"success": False, "server_id": server_id, "error": f"Unknown MCP server '{server_id}'", "tools": []}

    secrets_used: List[str] = []
    try:
        eff_timeout = float(timeout_sec or srv.get("timeout_sec") or 15.0)
        if server_id == "microsoft-learn":
            from MicrosoftLearnMcpClient import get_learn_client
            tools = get_learn_client().list_tools(force_refresh=True)
            norm_tools = [
                {
                    "name": t.get("name", ""),
                    "description": t.get("description", "") or t.get("title", ""),
                    "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
                }
                for t in (tools or []) if t.get("name")
            ]
        elif srv["transport"] in ("streamable_http", "sse", "stdio"):
            if srv["transport"] in ("streamable_http", "sse"):
                hdrs, secrets_used = _resolve_runtime_headers(server_id, srv)
            else:
                rt_env, secrets_used = _resolve_runtime_env(server_id, srv)
            pooled = _get_pooled_session(server_id, srv)
            try:
                norm_tools = pooled.list_tools(timeout_sec=eff_timeout) or []
            except Exception:
                close_pooled_sessions(server_id)
                if srv["transport"] in ("streamable_http", "sse") and srv.get("url"):
                    norm_tools = _run_coro_sync(
                        _http_list_tools_async(srv["url"], headers=hdrs, transport=srv["transport"], timeout_sec=eff_timeout),
                        timeout_sec=eff_timeout + 5.0,
                    ) or []
                elif srv["transport"] == "stdio" and srv.get("command"):
                    norm_tools = _run_coro_sync(
                        _stdio_list_tools_async(srv["command"], srv.get("args") or [], rt_env),
                        timeout_sec=eff_timeout + 5.0,
                    ) or []
                else:
                    raise
        else:
            raise RuntimeError(f"Unsupported transport or missing command/url for {server_id}")

        _save_server_tools_cache(server_id, norm_tools, error=None)
        elapsed_ms = round((time.time() - t0) * 1000)
        _append_mcp_audit(server_id, "tools/list", "ok", "probe", elapsed_ms, {"tool_count": len(norm_tools)}, secrets_to_scrub=secrets_used)
        return {"success": True, "server_id": server_id, "tools": norm_tools, "tool_count": len(norm_tools), "elapsed_ms": elapsed_ms}
    except Exception as exc:
        err_msg = msv.mask_secrets_in_text(f"{type(exc).__name__}: {exc}", secrets_used)
        elapsed_ms = round((time.time() - t0) * 1000)
        existing_tools = srv_pub.get("tools") or []
        _save_server_tools_cache(server_id, existing_tools, error=err_msg)
        _append_mcp_audit(server_id, "tools/list", "error", "probe", elapsed_ms, {"error": err_msg}, secrets_to_scrub=secrets_used)
        return {"success": False, "server_id": server_id, "error": err_msg, "tools": existing_tools, "elapsed_ms": elapsed_ms}


def refresh_all_servers(server_ids: Optional[List[str]] = None, skip_self_bridge: bool = True) -> Dict[str, Any]:
    servers = discover_mcp_servers(include_tools=False)
    targets = [
        s for s in servers
        if (not server_ids or s["id"] in server_ids)
        and s.get("enabled", True)
        and not (skip_self_bridge and s.get("self_bridge"))
    ]
    results = []
    for s in targets:
        results.append(probe_server_tools(s["id"]))
    return {"refreshed": len(results), "results": results, "servers": discover_mcp_servers(include_tools=True)}


def call_tool(server_id: str, tool_name: str, arguments: Dict[str, Any], timeout_sec: float = 25.0) -> Dict[str, Any]:
    """Executes a tool on a discovered or custom MCP server and returns text + latency (secrets scrubbed)."""
    t0 = time.time()
    srv = _get_internal_server_cfg(server_id)
    if not srv:
        return {"success": False, "error": f"Unknown MCP server '{server_id}'", "text": "", "elapsed_ms": 0}

    secrets_used: List[str] = []
    eff_timeout = float(timeout_sec or srv.get("timeout_sec") or 25.0)
    try:
        if server_id == "microsoft-learn":
            from MicrosoftLearnMcpClient import get_learn_client
            client = get_learn_client()
            if tool_name == "microsoft_docs_search":
                res = client.search_docs(str(arguments.get("query") or ""), token_budget=2000)
                text = res.get("raw_text") or json.dumps(res, ensure_ascii=False)
            elif tool_name == "microsoft_code_sample_search":
                res = client.search_code_samples(str(arguments.get("query") or ""), language=arguments.get("language"), token_budget=2000)
                text = res.get("raw_text") or json.dumps(res, ensure_ascii=False)
            elif tool_name == "microsoft_docs_fetch":
                text = client.fetch_doc(str(arguments.get("url") or ""))
            else:
                raw = client.call_tool(tool_name, arguments or {}, token_budget=2000)
                text = client._extract_tool_text(raw)
        elif srv["transport"] in ("streamable_http", "sse", "stdio"):
            if srv["transport"] in ("streamable_http", "sse"):
                hdrs, secrets_used = _resolve_runtime_headers(server_id, srv)
            else:
                rt_env, secrets_used = _resolve_runtime_env(server_id, srv)
            pooled = _get_pooled_session(server_id, srv)
            try:
                text = pooled.call_tool(tool_name, arguments or {}, timeout_sec=eff_timeout) or ""
            except Exception:
                close_pooled_sessions(server_id)
                if srv["transport"] in ("streamable_http", "sse") and srv.get("url"):
                    text = _run_coro_sync(
                        _http_call_tool_async(srv["url"], tool_name, arguments or {}, headers=hdrs, transport=srv["transport"], timeout_sec=eff_timeout),
                        timeout_sec=eff_timeout + 5.0,
                    ) or ""
                elif srv["transport"] == "stdio" and srv.get("command"):
                    text = _run_coro_sync(
                        _stdio_call_tool_async(srv["command"], srv.get("args") or [], rt_env, tool_name, arguments or {}),
                        timeout_sec=eff_timeout + 5.0,
                    ) or ""
                else:
                    raise
        else:
            raise RuntimeError(f"Unsupported transport for {server_id}")

        text = msv.mask_secrets_in_text(text or "", secrets_used)
        if len(text) > 32000:
            text = text[:32000] + "\n...[TRUNCATED AT 32,000 CHARS]..."
        return {
            "success": True,
            "server_id": server_id,
            "tool": tool_name,
            "text": text or "(empty response)",
            "elapsed_ms": round((time.time() - t0) * 1000),
        }
    except Exception as exc:
        err_clean = msv.mask_secrets_in_text(f"{type(exc).__name__}: {exc}", secrets_used)
        return {
            "success": False,
            "server_id": server_id,
            "tool": tool_name,
            "error": err_clean,
            "text": f"MCP error ({server_id}/{tool_name}): {err_clean}",
            "elapsed_ms": round((time.time() - t0) * 1000),
        }


def execute_mcp_call_guarded(payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    """Permission-gated MCP tool execution for /api/mcp/call with audit logging."""
    t0 = time.monotonic()
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "JSON object payload required."}
    sid = str(payload.get("server_id") or "").strip()
    tool_name = str(payload.get("tool_name") or payload.get("tool") or "").strip()
    arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
    global_preset = str(payload.get("preset") or "review").strip().lower()
    if global_preset not in _PRESET_ORDER:
        global_preset = "review"
    user_approved = bool(payload.get("user_approved", False))

    if not sid or not tool_name:
        return 400, {"ok": False, "error": "server_id and tool_name are required."}

    srv = _get_internal_server_cfg(sid)
    if not srv:
        return 404, {"ok": False, "error": f"Unknown MCP server '{sid}'."}
    if not srv.get("enabled", True):
        _append_mcp_audit(sid, tool_name, "denied", "server_disabled", 0)
        return 403, {"ok": False, "status": "server_disabled", "error": f"MCP server '{sid}' is disabled."}
    if srv.get("self_bridge"):
        return 403, {"ok": False, "status": "self_bridge_blocked", "error": "Calling vertex-ai-bridge recursively is blocked."}

    denylist = [str(x).strip().lower() for x in (srv.get("tool_denylist") or []) if str(x).strip()]
    allowlist = [str(x).strip().lower() for x in (srv.get("tool_allowlist") or []) if str(x).strip()]
    tl = tool_name.lower()
    if tl in denylist:
        _append_mcp_audit(sid, tool_name, "denied", "tool_denylist", 0)
        return 403, {"ok": False, "status": "tool_denied", "error": f"Tool '{tool_name}' is blocked by server denylist."}

    srv_perm = str(srv.get("permission_mode") or "global").strip().lower()
    eff_preset = global_preset if srv_perm == "global" else srv_perm
    if eff_preset == "off":
        _append_mcp_audit(sid, tool_name, "denied", "preset_off", 0)
        return 403, {"ok": False, "status": "denied_by_policy", "error": f"MCP calls disabled for '{sid}' (preset=off)."}

    is_builtin_ro = sid in _READONLY_BUILTIN_IDS
    if not is_builtin_ro:
        if eff_preset == "readonly" and tl not in allowlist:
            _append_mcp_audit(sid, tool_name, "denied", "readonly", 0)
            return 403, {"ok": False, "status": "denied_by_policy", "error": f"Tool '{sid}/{tool_name}' blocked in readonly mode (add to tool allowlist or switch preset)."}
        if eff_preset == "review" and not user_approved:
            _append_mcp_audit(sid, tool_name, "denied", "approval_required", 0)
            return 403, {"ok": False, "status": "approval_required", "server_id": sid, "tool_name": tool_name, "error": f"MCP tool '{sid}/{tool_name}' requires user approval in review mode."}
        if eff_preset == "allowlist" and tl not in allowlist and not user_approved:
            _append_mcp_audit(sid, tool_name, "denied", "not_in_allowlist", 0)
            return 403, {"ok": False, "status": "approval_required", "server_id": sid, "tool_name": tool_name, "error": f"MCP tool '{sid}/{tool_name}' is not in server allowlist."}

    res = call_tool(sid, tool_name, arguments, timeout_sec=float(srv.get("timeout_sec") or 25.0))
    dur = int((time.monotonic() - t0) * 1000)
    decision = "builtin_readonly" if is_builtin_ro else ("turbo" if eff_preset == "turbo" else ("user_approved" if user_approved else eff_preset))
    _append_mcp_audit(sid, tool_name, "ok" if res.get("success") else "error", decision, dur, {"arg_keys": list(arguments.keys())[:10]})
    return (200 if res.get("success") else 502), {
        "ok": bool(res.get("success")),
        "server_id": sid,
        "tool_name": tool_name,
        "result": res.get("text") or "",
        "elapsed_ms": dur,
        **({} if res.get("success") else {"error": res.get("error") or "MCP call failed"}),
    }


def _resolve_json_ref(ref_str: str, root_schema: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(ref_str, str) or not ref_str.startswith("#/"):
        return None
    node: Any = root_schema
    for part in ref_str[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node if isinstance(node, dict) else None


def _sanitize_schema_for_gemini(
    schema: Any,
    root_schema: Optional[Dict[str, Any]] = None,
    visited_refs: Optional[set] = None,
) -> Dict[str, Any]:
    """Sanitizes JSON Schema (including $ref/$defs, anyOf/oneOf/allOf, const) so google.genai.types.FunctionDeclaration accepts it cleanly."""
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}
    root = root_schema if isinstance(root_schema, dict) else schema
    visited = set(visited_refs) if visited_refs else set()

    if "$ref" in schema:
        ref = schema["$ref"]
        if ref in visited:
            return {"type": "OBJECT", "description": str(schema.get("description") or f"Recursive ref {ref}")}
        target = _resolve_json_ref(ref, root)
        if target is not None:
            merged = dict(target)
            for k in ("description", "title"):
                if k in schema and k not in merged:
                    merged[k] = schema[k]
            return _sanitize_schema_for_gemini(merged, root_schema=root, visited_refs=visited | {ref})

    # Flatten anyOf / oneOf (pick first non-null branch, preserving description/enum)
    for union_key in ("anyOf", "oneOf"):
        variants = schema.get(union_key)
        if isinstance(variants, list) and variants:
            non_null = [v for v in variants if isinstance(v, dict) and str(v.get("type", "")).lower() != "null"]
            chosen = dict(non_null[0] if non_null else variants[0])
            if "description" in schema and "description" not in chosen:
                chosen["description"] = schema["description"]
            return _sanitize_schema_for_gemini(chosen, root_schema=root, visited_refs=visited)

    # Merge allOf branches
    if isinstance(schema.get("allOf"), list) and schema["allOf"]:
        merged_all: Dict[str, Any] = {"type": "object", "properties": {}, "required": []}
        if "description" in schema:
            merged_all["description"] = schema["description"]
        for sub in schema["allOf"]:
            if not isinstance(sub, dict):
                continue
            sub_clean = _sanitize_schema_for_gemini(sub, root_schema=root, visited_refs=visited)
            if isinstance(sub_clean.get("properties"), dict):
                merged_all["properties"].update(sub_clean["properties"])
            if isinstance(sub_clean.get("required"), list):
                merged_all["required"].extend(sub_clean["required"])
            if sub_clean.get("type") and sub_clean["type"] != "OBJECT":
                merged_all["type"] = sub_clean["type"]
        if not merged_all["properties"] and merged_all["type"] == "OBJECT":
            merged_all.pop("properties", None)
        return _sanitize_schema_for_gemini(merged_all, root_schema=root, visited_refs=visited)

    out: Dict[str, Any] = {}
    allowed_keys = {"type", "description", "properties", "required", "items", "enum", "format"}
    for k, v in schema.items():
        if k not in allowed_keys:
            continue
        if k == "type":
            if isinstance(v, list):
                non_null = [str(x).upper() for x in v if str(x).lower() != "null"]
                out["type"] = non_null[0] if non_null else "STRING"
            elif isinstance(v, str):
                out["type"] = v.upper()
        elif k == "properties" and isinstance(v, dict):
            out["properties"] = {
                str(pk): _sanitize_schema_for_gemini(pv, root_schema=root, visited_refs=visited)
                for pk, pv in v.items()
            }
        elif k == "items":
            out["items"] = _sanitize_schema_for_gemini(v, root_schema=root, visited_refs=visited)
        elif k == "required" and isinstance(v, list):
            out["required"] = [str(x) for x in v]
        elif k == "enum" and isinstance(v, list):
            out["enum"] = [str(x) for x in v]
        else:
            out[k] = v

    if "const" in schema and "enum" not in out:
        out["enum"] = [str(schema["const"])]
        if "type" not in out:
            out["type"] = "STRING"

    if "type" not in out:
        out["type"] = "OBJECT" if "properties" in out else "STRING"
    if out.get("type") == "ARRAY" and "items" not in out:
        out["items"] = {"type": "STRING"}
    if "required" in out and isinstance(out.get("properties"), dict):
        out["required"] = [r for r in out["required"] if r in out["properties"]]
    return out


def build_gemini_function_declarations(
    server_ids: List[str],
    auto_probe_missing: bool = True,
    max_tools: int = 128,
) -> Tuple[List[Any], Dict[str, Tuple[str, str]], int]:
    """
    Returns (function_declarations, tool_dispatch_map, approx_schema_tokens)
    for the requested MCP server IDs. Uses fair round-robin capping when total > max_tools.
    """
    from google.genai import types

    all_servers = {s["id"]: s for s in discover_mcp_servers(include_tools=True)}
    per_server_tools: List[Tuple[str, List[Dict[str, Any]]]] = []

    for sid in (server_ids or []):
        srv = all_servers.get(sid)
        if not srv:
            continue
        tools = list(srv.get("tools") or [])
        if not tools and auto_probe_missing and srv.get("enabled", True):
            probe = probe_server_tools(sid, timeout_sec=12.0)
            tools = list(probe.get("tools") or [])
        if tools:
            per_server_tools.append((sid, tools))

    selected_pairs: List[Tuple[str, Dict[str, Any]]] = []
    if max_tools > 0 and sum(len(tl) for _, tl in per_server_tools) > max_tools:
        # Round-robin across servers so no selected MCP server is starved by a huge catalog
        idx = 0
        while len(selected_pairs) < max_tools:
            added_any = False
            for sid, tl in per_server_tools:
                if idx < len(tl):
                    selected_pairs.append((sid, tl[idx]))
                    added_any = True
                    if len(selected_pairs) >= max_tools:
                        break
            if not added_any:
                break
            idx += 1
    else:
        for sid, tl in per_server_tools:
            for t in tl:
                selected_pairs.append((sid, t))

    decls: List[Any] = []
    dispatch_map: Dict[str, Tuple[str, str]] = {}
    schema_chars = 0

    for sid, t in selected_pairs:
        raw_name = str(t.get("name") or "").strip()
        if not raw_name:
            continue
        fn_name = raw_name
        if fn_name in dispatch_map:
            safe_sid = re.sub(r"[^a-zA-Z0-9_]", "_", sid)[:18]
            fn_name = f"{safe_sid}__{raw_name}"
        fn_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", fn_name)[:64]
        if not fn_name or not fn_name[0].isalpha():
            fn_name = "mcp_" + fn_name[:60]

        raw_schema = t.get("inputSchema") or {"type": "object", "properties": {}}
        clean_schema = _sanitize_schema_for_gemini(raw_schema)
        desc = f"[{sid}] {t.get('description') or raw_name}"[:512]
        schema_chars += len(desc) + len(json.dumps(clean_schema))

        try:
            schema_obj = types.Schema.model_validate(clean_schema)
            decls.append(types.FunctionDeclaration(
                name=fn_name,
                description=desc,
                parameters=schema_obj,
            ))
            dispatch_map[fn_name] = (sid, raw_name)
        except Exception:
            # Minimal fallback schema if complex JSON schema cannot validate directly
            decls.append(types.FunctionDeclaration(
                name=fn_name,
                description=desc,
                parameters=types.Schema(type="OBJECT", properties={}),
            ))
            dispatch_map[fn_name] = (sid, raw_name)

    approx_tokens = max(0, schema_chars // 4)
    return decls, dispatch_map, approx_tokens
